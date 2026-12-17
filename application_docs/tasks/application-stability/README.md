# Application Stability — AS-01: Authorization & Transaction Integrity

## Scope

Maintenance task **AS-01** investigates, reproduces on real disposable PostgreSQL, and minimally fixes three authorization and transaction-integrity bugs in the preference and constraint mutation paths:

- **BUG-01** — Membership Resurrection Race (`save_mine()`)
- **BUG-02** — Constraint Authorization Race (`add_constraint()`, `update_constraint()`, `delete_constraint()`)
- **BUG-04** — Concurrent First Preference Submission (`save_mine()`)

No product features, schema/Alembic migrations, lockfile updates, CI changes, or Agent/Planner modifications are included.

## Baseline & Isolation

- **Actual Base SHA:** `3e97893b7c097946fcbca6358872b4cba51831a3` (`origin/main`)
- **Branch:** `fix/as01-authorization-transaction-integrity`
- **Isolated Worktree:** `C:/Users/zdxzh/Desktop/capstone/worktrees/as01-authorization-transaction-integrity`
- **Disposable Test DB:** Local PostgreSQL 18.4 (`localhost:5432`, database `tripsync_as01_test`, isolated from `tripsync` and `tripsync_test`)
- **Engineering Harness:** `node harness/cli.mjs validate` passed (7 features valid)

## Evidence Status & Root Cause

| Bug | Evidence Status | Root Cause | Minimal Fix |
| --- | --- | --- | --- |
| **BUG-01** | **VERIFIED** (reproduced before fix, passed after fix) | `save_mine()` acquired `Trip FOR KEY SHARE` but did not re-read or authorize `TripMembership` in-transaction (`populate_existing=True`). A delayed save holding a pre-lock ORM `TripMembership` overwrote `status = "preferences_submitted"`, resurrecting a removed member or writing for a quarantined member. | Added `_lock_and_revalidate_membership(db, membership, serialize_member_writes=True)` inside `with db.no_autoflush:` following the canonical `Trip (FOR KEY SHARE) -> TripMembership (FOR NO KEY UPDATE)` lock order with `populate_existing=True`, checking `is_membership_access_authorized(current)` and raising `MembershipNotAuthorized` (mapped to HTTP `403` with `db.rollback()` in `api/main.py`). |
| **BUG-02** | **VERIFIED** (reproduced before fix, passed after fix) | `add_constraint()`, `update_constraint()`, and `delete_constraint()` acquired `Trip FOR KEY SHARE` via `_lock_trip_before_fact_write()` without re-reading or re-authorizing `TripMembership` under lock. | Replaced `_lock_trip_before_fact_write()` with `_lock_and_revalidate_membership(db, membership)` (`Trip FOR KEY SHARE -> TripMembership FOR SHARE` with `populate_existing=True` and `is_membership_access_authorized(current)`). Mapped `MembershipNotAuthorized` to HTTP `403` with `db.rollback()` in the three constraint endpoints in `api/main.py`. |
| **BUG-04** | **VERIFIED** (reproduced before fix, passed after fix) | `save_mine()` performed `SELECT Preference` followed by `INSERT Preference` without per-membership serialization. Two concurrent first submissions for the same membership both observed `None` and collided on `preference_trip_membership_id_key` (`psycopg.errors.UniqueViolation`). | Serialized per-membership preference writes via `TripMembership FOR NO KEY UPDATE` in `_lock_and_revalidate_membership(..., serialize_member_writes=True)` and refreshed `select(Preference)` with `populate_existing=True`. Preserves `first_submitted_at` and single `preferences_submitted` analytics event without serializing different members of the same trip. |

## Before / After Regression Evidence

### Before Fix (unmodified `3e97893b7c097946fcbca6358872b4cba51831a3`)
- Command: `pytest tests/test_as01_authorization_transaction_integrity.py -v --tb=short` on `tripsync_as01_test`
- Result: **7 failed, 2 passed** (`4.51s`)
  - BUG-01: `test_bug01_removed_member_delayed_save_does_not_resurrect_membership` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_quarantined_member_delayed_save_is_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_both_commit_orders_prevent_resurrection` (`save_outcome == ['committed']`).
  - BUG-02: `test_bug02_removed_member_delayed_constraint_mutations_are_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug02_quarantined_member_delayed_constraint_mutations_are_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_bug02_http_endpoints_map_membership_not_authorized_to_403` (`200 == 403`).
  - BUG-04: `test_bug04_concurrent_first_preference_submission_is_race_safe` (`IntegrityError: psycopg.errors.UniqueViolation` on `preference_trip_membership_id_key`).

### After Fix
- **AS-01 + core auth/preference/membership regressions**:
  - Command: `pytest tests/test_as01_authorization_transaction_integrity.py tests/test_preferences.py tests/test_auth.py tests/test_pr06b1a_membership_policy.py tests/test_pr06b1a2_membership_lifecycle.py -v --tb=short`
  - Result: **44 passed** (`7.76s`) — **EXECUTED-PASS**
- **Full backend regression suite** (initial run before adding `autouse` test-row cleanup to `test_as01_authorization_transaction_integrity.py`):
  - Command: `pytest -q --tb=short` on `tripsync_as01_test`
  - Result: **1428 passed, 33 failed, 10 warnings** (`265.48s`):
    - 31 failures were caused by leftover rows committed by the new AS-01 test file prior to adding its `autouse` cleanup fixture.
    - 1 failure (`test_planner_agent_pa03b.py::test_cross_day_heuristic_and_solver_keep_selected_candidates`) was a CPU-load-sensitive OR-Tools solver timeout (`UNKNOWN`).
    - 1 failure (`test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head`) was a local Windows environment missing `jq` binary (`FileNotFoundError: [WinError 2]`).
- **Post-cleanup verification of all 31 affected suites + `pa03b` + core regressions**:
  - Command: `pytest tests/test_as01_authorization_transaction_integrity.py tests/test_durable_idempotency_kernel.py tests/test_plan_generation.py tests/test_trips.py tests/test_purge_demo_data.py tests/test_upsert_demo_login.py tests/test_upsert_demo_seed.py tests/test_upsert_fixed_accounts.py tests/test_planner_agent_pa03b.py tests/test_preferences.py tests/test_auth.py tests/test_pr06b1a_membership_policy.py tests/test_pr06b1a2_membership_lifecycle.py -q --tb=short`
  - Result: **191 passed** (`23.78s`) — **EXECUTED-PASS**

## Planner Isolation Evidence

- Checked open remote PRs (`gh pr list --state open`): only **PR #136** (`codex/pa05a-real-world-evaluation`, 59 files across `AI_enhanced/next-generation-agent/`, `backend/app/agents/planner_agent/`, `backend/evals/`, and `backend/tests/test_pa05*` / `test_planner_agent_pa02d.py`).
- **Frozen paths modified:** No.
- **Shared contracts / DB models / Alembic migrations modified:** No.
- **Parallel PR #136 file overlap:** No (0 overlapping files).
- **Offline Agent compatibility:** Covered by the full backend suite (all offline Chat and Planner tests passed; `test_planner_agent_pa03b.py` verified green in the 191-test rerun). Zero paid provider calls made.

## Remaining Limitations

- `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` requires `jq` on `PATH` and cannot execute in this Windows shell without `jq` installed (unrelated to AS-01; runs in Linux CI).
- A second full 1,461-test serial run after adding the `autouse` cleanup fixture was not repeated; instead, all 32 non-`jq` previously-failing tests plus the core preference/auth/membership/AS-01 suites were re-verified together (**191 passed, 0 failed**).
- Changes remain local in the isolated worktree (`G0 + G1` only: no commit, push, PR, merge, or deployment).
