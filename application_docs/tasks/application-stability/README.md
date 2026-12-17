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
- **PR:** [#138](https://github.com/shnnzdx/Cadensy/pull/138) (**merged** into `main` at `9b32a2df3841e4afede1493e4132741ffe3d65a2`; **not deployed**)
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

- PR [#138](https://github.com/shnnzdx/Cadensy/pull/138) is merged at `9b32a2df3841e4afede1493e4132741ffe3d65a2` and **not deployed**; passing CI and merge prove repository integration and regression gates only, not production deployment or runtime telemetry.
- The 350ms `after_cursor_execute` barrier timeout in `test_bug04_concurrent_first_preference_submission_is_race_safe` passed cleanly in both local and Linux CI runs; it exists solely to prevent serialized post-fix runs from blocking on a barrier that the second thread cannot enter concurrently.
- `test_agent_execution_lifecycle.py::test_cooperative_async_worker_receives_local_cancellation_after_request_timeout` exhibited a pre-existing timing flake in push run `50174469183` and passed in PR integration run `50175174717`; it is outside AS-01 scope and was not modified.

---

# Application Stability — AS-02: State & Lifecycle Consistency

## Scope

Maintenance task **AS-02** investigates, reproduces on real disposable PostgreSQL, and minimally fixes two state and lifecycle consistency bugs:

- **BUG-03** — Current Plan Selection Inconsistency (`workspace_presence._require_current_plan()` and `preferences.service.scan_conflicts()`)
- **BUG-05** — Invite Idempotency Replay Lifecycle (`invite_lifecycle._replay()`)

No product features, canonical selector changes (`current_plan.py`), schema/Alembic migrations, lockfile updates, CI changes, or Agent/Planner modifications are included. AS-01's in-transaction membership revalidation remains intact.

## Baseline & Isolation

- **Actual Base SHA:** `9b32a2df3841e4afede1493e4132741ffe3d65a2` (`origin/main`, includes merged AS-01 PR #138)
- **Branch:** `fix/as02-state-lifecycle-consistency`
- **Isolated Worktree:** `C:/Users/zdxzh/Desktop/capstone/worktrees/as02-state-lifecycle-consistency`
- **Local Disposable Test DB:** Local PostgreSQL 18.4 (`localhost:5432`, database `tripsync_as02_test`, isolated from `tripsync` and `tripsync_test`)
- **Engineering Harness:** `node harness/cli.mjs validate` passed (7 features valid)

## Evidence Status & Root Cause

| Bug | Evidence Status | Root Cause | Minimal Fix |
| --- | --- | --- | --- |
| **BUG-03A** (`workspace_presence`) | **VERIFIED** (reproduced before fix, passed after fix) | `_require_current_plan()` ordered `Plan` by `Plan.created_at.desc(), Plan.id.desc()`, opposite to the canonical selector `current_plan_for_trip()` (`created_at ASC NULLS LAST, id ASC`). With multiple historical Plans, presence rejected the canonical earliest Plan and accepted a later non-current Plan. | Switched `_require_current_plan()` in `backend/app/domain/workspace_presence.py` to call `current_plan_for_trip(db, trip_id)`, keeping all error, card, and authorization semantics unchanged. |
| **BUG-03B** (`preferences.service`) | **VERIFIED** (reproduced before fix, passed after fix) | `scan_conflicts()` executed an unordered `select(Plan).where(Plan.trip_id == membership.trip_id)`, returning whichever Plan appeared first in PostgreSQL heap order instead of the canonical Current Plan. | Switched `scan_conflicts()` in `backend/app/domain/preferences/service.py` to call `current_plan_for_trip(db, membership.trip_id)`, matching `_mark_existing_plan_for_refresh()` and leaving AS-01's `_lock_and_revalidate_membership()` untouched. |
| **BUG-05** (`invite_lifecycle`) | **VERIFIED** (reproduced before fix, passed after fix) | `_replay()` had a special branch (`if live is not None and live.id == prior.id:`) that hardcoded `"active_hmac"` and invoked `_token_for_active("active_hmac", prior)` before classifying true lifecycle state. When an unrevoked invite was `early_expired` (`final_plan_approved_at` set) or `window_expired` (past 180d window) and its HMAC key was missing, replay raised `InviteHmacUnavailable` (HTTP `503`) instead of returning the terminal lifecycle status without a token. | Removed the redundant special branch in `backend/app/domain/trips/invite_lifecycle.py` so `_replay()` always classifies `(trip, live, _now())` via `_classify()` first and calls `_token_for_active(status, live)` only for genuine `active_hmac` invites. Active invites with missing keys still fail closed (`503`); superseded-key replay retains current-snapshot behavior. |

## Before / After Regression Evidence

### Local Before-Fix Reproduction (`9b32a2df3841e4afede1493e4132741ffe3d65a2`)
- Command: `pytest tests/test_as02_state_lifecycle_consistency.py -v --tb=short` on `tripsync_as02_test`
- Result: **5 failed, 3 passed** (`3.79s`)
  - BUG-03A: `test_bug03_workspace_presence_uses_canonical_earliest_plan_and_rejects_later_plan` and `test_bug03_same_created_at_follows_plan_id_tie_breaker` raised `WorkspacePresenceError: Presence not found` on the canonical Current Plan.
  - BUG-03B: `test_bug03_scan_conflicts_selects_canonical_plan_despite_heap_order_and_excludes_removed` scanned the later non-canonical Plan (`Later Plan Conflicting Item`).
  - BUG-05: `test_bug05_early_expired_replay_with_missing_key_returns_lifecycle_without_token` and `test_bug05_window_expired_replay_with_missing_key_returns_lifecycle_without_token` returned HTTP `503 {"detail":"invite_hmac_unavailable"}` instead of HTTP `200` with terminal lifecycle status and no token.

### Local After-Fix & Regression Results (`tripsync_as02_test`)
- **AS-02 + AS-01 + collaboration / preferences / Option C / workspace-cards regressions:**
  - Command: `pytest tests/test_as02_state_lifecycle_consistency.py tests/test_as01_authorization_transaction_integrity.py tests/test_realtime_collaboration.py tests/test_preferences.py tests/test_option_c_invite_recovery_postgres.py tests/test_option_c_final_plan_postgres.py tests/test_workspace_cards.py -q --tb=short`
  - Result: **82 passed, 0 failed** (`39.05s`) — **EXECUTED-PASS**.
- **Full local backend regression (including offline Chat & Planner Agent compatibility):**
  - Command: `pytest -q --tb=short` on `tripsync_as02_test`
  - Result: **1511 passed, 1 failed, 10 warnings** (`259.26s`). Zero fixture pollution, zero code/test failures; the sole local failure is `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` because `jq` is not installed on Windows `PATH` (verified by Linux CI).

## Planner Isolation & Scope Guard

- **Current open parallel PR:** [PR #139](https://github.com/shnnzdx/Cadensy/pull/139) (`codex/pa05-holdout-live`, 11 files in `AI_enhanced/next-generation-agent/`, `backend/evals/planner/`, and `backend/tests/test_pa05_*`).
- **AS-02 Changed Files (strictly within allowlist):**
  - `backend/app/domain/workspace_presence.py`
  - `backend/app/domain/preferences/service.py`
  - `backend/app/domain/trips/invite_lifecycle.py`
  - `backend/tests/test_as02_state_lifecycle_consistency.py`
  - `application_docs/tasks/application-stability/README.md`
- **Frozen paths modified:** No (`current_plan.py`, `backend/app/agents/`, `backend/evals/`, `AI_enhanced/`, Models, Alembic migrations, lockfiles, CI, AWS untouched).
- **Parallel PR #139 file overlap:** No (0 overlapping files).
- **Offline Agent compatibility:** All offline Chat & Planner Agent tests passed in local full regression (`1511/1511` non-`jq` tests). Zero paid provider calls made.

## Remaining Limitations

- Local Windows environment lacks `jq` on `PATH`, so `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` is verified on Linux CI.
- AS-02 remains on a Draft PR targeting `main` (**not merged, not deployed**); passing CI verifies repository integration and regression gates only.
