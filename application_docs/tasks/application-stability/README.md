# Application Stability — AS-01: Authorization & Transaction Integrity

## Scope

Maintenance task **AS-01** investigates, reproduces on real disposable PostgreSQL, and minimally fixes three authorization and transaction-integrity bugs in the preference and constraint mutation paths:

- **BUG-01** — Membership Resurrection Race (`save_mine()`)
- **BUG-02** — Constraint Authorization Race (`add_constraint()`, `update_constraint()`, `delete_constraint()`)
- **BUG-04** — Concurrent First Preference Submission (`save_mine()`)

No product features, schema/Alembic migrations, lockfile updates, CI changes, or Agent/Planner modifications are included.

## Baseline, Branch & PR Provenance

- **Initial Base SHA:** `3e97893b7c097946fcbca6358872b4cba51831a3` (`origin/main`)
- **Latest Main Integration Baseline:** `1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22` (`origin/main`, includes merged Planner PR #136)
- **Branch:** `fix/as01-authorization-transaction-integrity`
- **Code & Test Commit SHA:** `fd6982a0ddb09aefa24af9d1238a2f73d26951c7` (`fix(preferences): revalidate membership and serialize first submission (AS-01)`)
- **Draft PR:** [#138](https://github.com/shnnzdx/Cadensy/pull/138) (targeting `main`; **not merged, not deployed**)
- **Isolated Worktree:** `C:/Users/zdxzh/Desktop/capstone/worktrees/as01-authorization-transaction-integrity`
- **Local Disposable Test DB:** Local PostgreSQL 18.4 (`localhost:5432`, database `tripsync_as01_test`, isolated from `tripsync` and `tripsync_test`)
- **Engineering Harness:** `node harness/cli.mjs validate` passed (7 features valid)

## Evidence Status & Root Cause

| Bug | Evidence Status | Root Cause | Minimal Fix |
| --- | --- | --- | --- |
| **BUG-01** | **VERIFIED** (reproduced before fix, passed locally and in Linux CI) | `save_mine()` acquired `Trip FOR KEY SHARE` but did not re-read or authorize `TripMembership` in-transaction (`populate_existing=True`). A delayed save holding a pre-lock ORM `TripMembership` overwrote `status = "preferences_submitted"`, resurrecting a removed member or writing for a quarantined member. | Added `_lock_and_revalidate_membership(db, membership, serialize_member_writes=True)` inside `with db.no_autoflush:` following the canonical `Trip (FOR KEY SHARE) -> TripMembership (FOR NO KEY UPDATE)` lock order with `populate_existing=True`, checking `is_membership_access_authorized(current)` and raising `MembershipNotAuthorized` (mapped to HTTP `403` with `db.rollback()` in `api/main.py`). |
| **BUG-02** | **VERIFIED** (reproduced before fix, passed locally and in Linux CI) | `add_constraint()`, `update_constraint()`, and `delete_constraint()` acquired `Trip FOR KEY SHARE` via `_lock_trip_before_fact_write()` without re-reading or re-authorizing `TripMembership` under lock. | Replaced `_lock_trip_before_fact_write()` with `_lock_and_revalidate_membership(db, membership)` (`Trip FOR KEY SHARE -> TripMembership FOR SHARE` with `populate_existing=True` and `is_membership_access_authorized(current)`). Mapped `MembershipNotAuthorized` to HTTP `403` with `db.rollback()` in the three constraint endpoints in `api/main.py`. |
| **BUG-04** | **VERIFIED** (reproduced before fix, passed locally and in Linux CI) | `save_mine()` performed `SELECT Preference` followed by `INSERT Preference` without per-membership serialization. Two concurrent first submissions for the same membership both observed `None` and collided on `preference_trip_membership_id_key` (`psycopg.errors.UniqueViolation`). | Serialized per-membership preference writes via `TripMembership FOR NO KEY UPDATE` in `_lock_and_revalidate_membership(..., serialize_member_writes=True)` and refreshed `select(Preference)` with `populate_existing=True`. Preserves `first_submitted_at` and single `preferences_submitted` analytics event without serializing different members of the same trip. |

## Before / After Regression Evidence

### Local Before-Fix Reproduction (`3e97893b7c097946fcbca6358872b4cba51831a3`)
- Command: `pytest tests/test_as01_authorization_transaction_integrity.py -v --tb=short` on `tripsync_as01_test`
- Result: **7 failed, 2 passed** (`4.51s`)
  - BUG-01: `test_bug01_removed_member_delayed_save_does_not_resurrect_membership` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_quarantined_member_delayed_save_is_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_both_commit_orders_prevent_resurrection` (`save_outcome == ['committed']`).
  - BUG-02: `test_bug02_removed_member_delayed_constraint_mutations_are_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug02_quarantined_member_delayed_constraint_mutations_are_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_bug02_http_endpoints_map_membership_not_authorized_to_403` (`200 == 403`).
  - BUG-04: `test_bug04_concurrent_first_preference_submission_is_race_safe` (`IntegrityError: psycopg.errors.UniqueViolation` on `preference_trip_membership_id_key`).

### Local After-Fix & Teardown Remediation History
- **AS-01 + core auth/preference/membership regressions:** **44 passed** (`7.76s`) — **EXECUTED-PASS**.
- **Initial local full backend regression (before adding `autouse` cleanup fixture):** **1428 passed, 33 failed, 10 warnings** (`265.48s`):
  - 31 failures were caused by leftover rows committed by `test_as01_authorization_transaction_integrity.py` prior to adding its `autouse` teardown cleanup fixture.
  - 1 failure (`test_planner_agent_pa03b.py::test_cross_day_heuristic_and_solver_keep_selected_candidates`) was a CPU-load-sensitive OR-Tools solver timeout (`UNKNOWN`).
  - 1 failure (`test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head`) was a local Windows environment missing `jq` on `PATH` (`FileNotFoundError: [WinError 2]`).
- **Post-cleanup local rerun across all 32 non-`jq` affected suites + core regressions:** **191 passed, 0 failed** (`23.78s`) — **EXECUTED-PASS**.

### Linux CI Integration Evidence
- **Push CI (pre-PR #136 base):** [Run 50174469183](https://github.com/shnnzdx/Cadensy/actions/runs/50174469183) on `fd6982a0ddb09aefa24af9d1238a2f73d26951c7`:
  - `CI — Classify Documentation or Code Change`: **success**
  - `Backend — Migration Runner Image Proof`: **success**
  - `Backend — Production Pydantic Image Proof`: **success**
  - `Frontend — Regression and Builds`: **success**
  - `Backend — Full Regression`: **failure** (`1456 passed, 1 failed, 10 warnings` in `185.37s`). Single failure was `tests/test_agent_execution_lifecycle.py::test_cooperative_async_worker_receives_local_cancellation_after_request_timeout` (pre-existing async cancellation timing flake unrelated to AS-01). All 9 AS-01 tests passed.
- **PR #138 Full Integration CI (latest `main` + AS-01):** [Run 50175174717](https://github.com/shnnzdx/Cadensy/actions/runs/50175174717) on synthetic merge SHA `6abe178` (`Merge fd6982a0ddb09aefa24af9d1238a2f73d26951c7 into 1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22`) — **6/6 jobs PASSED**:
  - `CI — Classify Documentation or Code Change`: **success** (`11s`)
  - `Backend — Full Regression`: **success** (`4m30s`) — **1500 passed, 0 failed, 0 JUnit skips** (`206.33s`, 10 existing Alembic warnings), Golden Dataset **8/8 passed**. Includes all 9 tests in `test_as01_authorization_transaction_integrity.py`, `test_cd01_delivery_safety.py` (`jq` test verified on Linux), and all merged Planner PR #136 offline tests (`1457 + 43 = 1500`).
  - `Frontend — Regression and Builds`: **success** (`1m37s`) — Engineering Harness validation passed, Trip & Frontend builds passed, 360 tests passed.
  - `Backend — Migration Runner Image Proof`: **success** (`55s`)
  - `Backend — Production Pydantic Image Proof`: **success** (`50s`)
  - `Documentation — Relative Link Check`: **success** (`10s`)

## Planner Isolation & Scope Guard

- **Planner PR #136:** Merged into `main` at `1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22` (60 changed files).
- **Final PR Diff (`origin/main...HEAD`):** Strictly 4 files:
  - `backend/app/domain/preferences/service.py`
  - `backend/app/api/main.py`
  - `backend/tests/test_as01_authorization_transaction_integrity.py`
  - `application_docs/tasks/application-stability/README.md`
- **Frozen paths modified:** No.
- **Shared contracts / DB models / Alembic migrations / Dependencies / CI modified:** No.
- **Parallel PR #136 file overlap:** No (0 overlapping files).
- **Offline Agent compatibility:** Verified in PR #138 Linux CI (`1500 passed, 0 failed`, including all Chat and Planner offline suites). Zero paid provider calls made.

## Remaining Limitations

- Draft PR [#138](https://github.com/shnnzdx/Cadensy/pull/138) is **not merged** and **not deployed**; passing CI proves repository integration and regression gates only, not production deployment or runtime telemetry.
- The 350ms `after_cursor_execute` barrier timeout in `test_bug04_concurrent_first_preference_submission_is_race_safe` passed cleanly in both local and Linux CI runs; it exists solely to prevent serialized post-fix runs from blocking on a barrier that the second thread cannot enter concurrently.
- `test_agent_execution_lifecycle.py::test_cooperative_async_worker_receives_local_cancellation_after_request_timeout` exhibited a pre-existing timing flake in push run `50174469183` and passed in PR integration run `50175174717`; it is outside AS-01 scope and was not modified.
