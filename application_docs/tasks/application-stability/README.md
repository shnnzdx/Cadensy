# Application Stability — Task 01

**Status: CLOSED — implementation merged, technical acceptance complete.**

Task 01 is the first bounded application bug-fix maintenance cycle (AS-01–04), not a feature roadmap. Its scope is existing application correctness, authorization, transaction integrity, lifecycle consistency and runtime recovery. The parallel Planner Agent line was intentionally excluded.

| Phase | Delivery | Outcome |
| --- | --- | --- |
| AS-01 — Authorization & Transaction Integrity | [#138](https://github.com/shnnzdx/Cadensy/pull/138) | BUG-01, BUG-02, BUG-04 |
| AS-02 — State & Lifecycle Consistency | [#141](https://github.com/shnnzdx/Cadensy/pull/141) | BUG-03, BUG-05 |
| AS-03 — Application Runtime Bug Hunt | [#142](https://github.com/shnnzdx/Cadensy/pull/142) | BUG-07, BUG-08, BUG-09 and related edge cases |
| AS-04 — Regression & Closeout | [#143](https://github.com/shnnzdx/Cadensy/pull/143) | Consolidated regression, mandatory touch assertions, final presence ownership fix |

- **8 numbered bugs fixed and verified; 1 deferred (BUG-06).** See the [final bug register](#final-bug-register-bug-01-through-bug-09).
- **Implementation merge baseline:** [`f382aa2a`](https://github.com/shnnzdx/Cadensy/commit/f382aa2adc7894648db6bf02f56c952953dbc62c).
- **Final integration CI:** [50197958893](https://github.com/shnnzdx/Cadensy/actions/runs/50197958893), 6/6 gates passed; backend 1,508 passed, no skips; frontend 368 passed, 1 opt-in skip. Local operator reports: PostgreSQL targeted regression 99/99, Chromium Canvas 12/12 and Product-wide 2/2. See [final regression record](#final-regression-record-as-04-re-execution-on-08460ce0).
- **Limits:** BUG-06 remains deferred to a separately scoped Planning Evidence investigation. Physical handset testing is NOT RUN. No production deployment or live acceptance is established by this record. Unmerged Planner code was not part of the integration tests.
- **Maintenance rule:** No AS-05 for this cycle. Reopen only for a confirmed defect under a new bounded task. Preserve the original evidence and pins below.

Historical phase records follow; they document the state at the time of execution, with explicit closure updates where necessary.

---

## Application Stability — AS-01: Authorization & Transaction Integrity

### Scope

Maintenance task **AS-01** investigates, reproduces on real disposable PostgreSQL, and minimally fixes three authorization and transaction-integrity bugs in the preference and constraint mutation paths:

- **BUG-01** — Membership Resurrection Race (`save_mine()`)
- **BUG-02** — Constraint Authorization Race (`add_constraint()`, `update_constraint()`, `delete_constraint()`)
- **BUG-04** — Concurrent First Preference Submission (`save_mine()`)

No product features, schema/Alembic migrations, lockfile updates, CI changes, or Agent/Planner modifications are included.

### Baseline, Branch & PR Provenance

- **Initial Base SHA:** `3e97893b7c097946fcbca6358872b4cba51831a3` (`origin/main`)
- **Final PR HEAD:** `771d75b4c8b4cff3911cf993edcc0619522d7b89`; [final integration CI 50176343826](https://github.com/shnnzdx/Cadensy/actions/runs/50176343826) passed 6/6, backend 1,500/1,500.
- **Latest Main Integration Baseline:** `1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22` (`origin/main`, includes merged Planner PR #136)
- **Branch:** `fix/as01-authorization-transaction-integrity`
- **Code & Test Commit SHA:** `fd6982a0ddb09aefa24af9d1238a2f73d26951c7` (`fix(preferences): revalidate membership and serialize first submission (AS-01)`)
- **PR:** [#138](https://github.com/shnnzdx/Cadensy/pull/138) (**merged** into `main` at `9b32a2df3841e4afede1493e4132741ffe3d65a2`; **not deployed**)
- **Isolated Worktree:** `C:/Users/zdxzh/Desktop/capstone/worktrees/as01-authorization-transaction-integrity`
- **Local Disposable Test DB:** Local PostgreSQL 18.4 (`localhost:5432`, database `tripsync_as01_test`, isolated from `tripsync` and `tripsync_test`)
- **Engineering Harness:** `node harness/cli.mjs validate` passed (7 features valid)

### Evidence Status & Root Cause

| Bug | Evidence Status | Root Cause | Minimal Fix |
| --- | --- | --- | --- |
| **BUG-01** | **VERIFIED** (reproduced before fix, passed locally and in Linux CI) | `save_mine()` acquired `Trip FOR KEY SHARE` but did not re-read or authorize `TripMembership` in-transaction (`populate_existing=True`). A delayed save holding a pre-lock ORM `TripMembership` overwrote `status = "preferences_submitted"`, resurrecting a removed member or writing for a quarantined member. | Added `_lock_and_revalidate_membership(db, membership, serialize_member_writes=True)` inside `with db.no_autoflush:` following the canonical `Trip (FOR KEY SHARE) -> TripMembership (FOR NO KEY UPDATE)` lock order with `populate_existing=True`, checking `is_membership_access_authorized(current)` and raising `MembershipNotAuthorized` (mapped to HTTP `403` with `db.rollback()` in `api/main.py`). |
| **BUG-02** | **VERIFIED** (reproduced before fix, passed locally and in Linux CI) | `add_constraint()`, `update_constraint()`, and `delete_constraint()` acquired `Trip FOR KEY SHARE` via `_lock_trip_before_fact_write()` without re-reading or re-authorizing `TripMembership` under lock. | Replaced `_lock_trip_before_fact_write()` with `_lock_and_revalidate_membership(db, membership)` (`Trip FOR KEY SHARE -> TripMembership FOR SHARE` with `populate_existing=True` and `is_membership_access_authorized(current)`). Mapped `MembershipNotAuthorized` to HTTP `403` with `db.rollback()` in the three constraint endpoints in `api/main.py`. |
| **BUG-04** | **VERIFIED** (reproduced before fix, passed locally and in Linux CI) | `save_mine()` performed `SELECT Preference` followed by `INSERT Preference` without per-membership serialization. Two concurrent first submissions for the same membership both observed `None` and collided on `preference_trip_membership_id_key` (`psycopg.errors.UniqueViolation`). | Serialized per-membership preference writes via `TripMembership FOR NO KEY UPDATE` in `_lock_and_revalidate_membership(..., serialize_member_writes=True)` and refreshed `select(Preference)` with `populate_existing=True`. Preserves `first_submitted_at` and single `preferences_submitted` analytics event without serializing different members of the same trip. |

### Before / After Regression Evidence

#### Local Before-Fix Reproduction (`3e97893b7c097946fcbca6358872b4cba51831a3`)
- Command: `pytest tests/test_as01_authorization_transaction_integrity.py -v --tb=short` on `tripsync_as01_test`
- Result: **7 failed, 2 passed** (`4.51s`)
  - BUG-01: `test_bug01_removed_member_delayed_save_does_not_resurrect_membership` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_quarantined_member_delayed_save_is_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_both_commit_orders_prevent_resurrection` (`save_outcome == ['committed']`).
  - BUG-02: `test_bug02_removed_member_delayed_constraint_mutations_are_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug02_quarantined_member_delayed_constraint_mutations_are_rejected` (`DID NOT RAISE MembershipNotAuthorized`), `test_bug01_bug02_http_endpoints_map_membership_not_authorized_to_403` (`200 == 403`).
  - BUG-04: `test_bug04_concurrent_first_preference_submission_is_race_safe` (`IntegrityError: psycopg.errors.UniqueViolation` on `preference_trip_membership_id_key`).

#### Local After-Fix & Teardown Remediation History
- **AS-01 + core auth/preference/membership regressions:** **44 passed** (`7.76s`) — **EXECUTED-PASS**.
- **Initial local full backend regression (before adding `autouse` cleanup fixture):** **1428 passed, 33 failed, 10 warnings** (`265.48s`):
  - 31 failures were caused by leftover rows committed by `test_as01_authorization_transaction_integrity.py` prior to adding its `autouse` teardown cleanup fixture.
  - 1 failure (`test_planner_agent_pa03b.py::test_cross_day_heuristic_and_solver_keep_selected_candidates`) was a CPU-load-sensitive OR-Tools solver timeout (`UNKNOWN`).
  - 1 failure (`test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head`) was a local Windows environment missing `jq` on `PATH` (`FileNotFoundError: [WinError 2]`).
- **Post-cleanup local rerun across all 32 non-`jq` affected suites + core regressions:** **191 passed, 0 failed** (`23.78s`) — **EXECUTED-PASS**.

#### Linux CI Integration Evidence
- **Push CI (pre-PR #136 base):** [Run 50174469183](https://github.com/shnnzdx/Cadensy/actions/runs/50174469183) on `fd6982a0ddb09aefa24af9d1238a2f73d26951c7`:
  - `CI — Classify Documentation or Code Change`: **success**
  - `Backend — Migration Runner Image Proof`: **success**
  - `Backend — Production Pydantic Image Proof`: **success**
  - `Frontend — Regression and Builds`: **success**
  - `Backend — Full Regression`: **failure** (`1456 passed, 1 failed, 10 warnings` in `185.37s`). Single failure was `tests/test_agent_execution_lifecycle.py::test_cooperative_async_worker_receives_local_cancellation_after_request_timeout` (async cancellation timing failure; subsequent integration runs passed, root cause not independently established). All 9 AS-01 tests passed.
- **PR #138 Full Integration CI (latest `main` + AS-01):** [Run 50175174717](https://github.com/shnnzdx/Cadensy/actions/runs/50175174717) on synthetic merge SHA `6abe178` (`Merge fd6982a0ddb09aefa24af9d1238a2f73d26951c7 into 1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22`) — **6/6 jobs PASSED**:
  - `CI — Classify Documentation or Code Change`: **success** (`11s`)
  - `Backend — Full Regression`: **success** (`4m30s`) — **1500 passed, 0 failed, 0 JUnit skips** (`206.33s`, 10 existing Alembic warnings), Golden Dataset **8/8 passed**. Includes all 9 tests in `test_as01_authorization_transaction_integrity.py`, `test_cd01_delivery_safety.py` (`jq` test verified on Linux), and all merged Planner PR #136 offline tests (`1457 + 43 = 1500`).
  - `Frontend — Regression and Builds`: **success** (`1m37s`) — Engineering Harness validation passed, Trip & Frontend builds passed, 360 tests passed.
  - `Backend — Migration Runner Image Proof`: **success** (`55s`)
  - `Backend — Production Pydantic Image Proof`: **success** (`50s`)
  - `Documentation — Relative Link Check`: **success** (`10s`)

### Planner Isolation & Scope Guard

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

### Remaining Limitations

- PR [#138](https://github.com/shnnzdx/Cadensy/pull/138) is merged at `9b32a2df3841e4afede1493e4132741ffe3d65a2` and **not deployed**; passing CI and merge prove repository integration and regression gates only, not production deployment or runtime telemetry.
- The 350ms `after_cursor_execute` barrier timeout in `test_bug04_concurrent_first_preference_submission_is_race_safe` passed cleanly in both local and Linux CI runs; it exists solely to prevent serialized post-fix runs from blocking on a barrier that the second thread cannot enter concurrently.
- `test_agent_execution_lifecycle.py::test_cooperative_async_worker_receives_local_cancellation_after_request_timeout` exhibited a timing failure in push run `50174469183` and passed in PR integration run `50175174717`; it is outside AS-01 scope and was not modified.

---

## Application Stability — AS-02: State & Lifecycle Consistency

### Scope

Maintenance task **AS-02** investigates, reproduces on real disposable PostgreSQL, and minimally fixes two state and lifecycle consistency bugs:

- **BUG-03** — Current Plan Selection Inconsistency (`workspace_presence._require_current_plan()` and `preferences.service.scan_conflicts()`)
- **BUG-05** — Invite Idempotency Replay Lifecycle (`invite_lifecycle._replay()`)

No product features, canonical selector changes (`current_plan.py`), schema/Alembic migrations, lockfile updates, CI changes, or Agent/Planner modifications are included. AS-01's in-transaction membership revalidation remains intact.

### Baseline & Isolation

- **Actual Base SHA:** `9b32a2df3841e4afede1493e4132741ffe3d65a2` (`origin/main`, includes merged AS-01 PR #138)
- **Branch:** `fix/as02-state-lifecycle-consistency`
- **Final PR HEAD:** `23d1a6e8fddcb59282cbacfe8c170126bae10966`; [final integration CI 50181100910](https://github.com/shnnzdx/Cadensy/actions/runs/50181100910) passed 6/6, backend 1,508/1,508.
- **Isolated Worktree:** `C:/Users/zdxzh/Desktop/capstone/worktrees/as02-state-lifecycle-consistency`
- **Local Disposable Test DB:** Local PostgreSQL 18.4 (`localhost:5432`, database `tripsync_as02_test`, isolated from `tripsync` and `tripsync_test`)
- **Engineering Harness:** `node harness/cli.mjs validate` passed (7 features valid)

### Evidence Status & Root Cause

| Bug | Evidence Status | Root Cause | Minimal Fix |
| --- | --- | --- | --- |
| **BUG-03A** (`workspace_presence`) | **VERIFIED** (reproduced before fix, passed after fix) | `_require_current_plan()` ordered `Plan` by `Plan.created_at.desc(), Plan.id.desc()`, opposite to the canonical selector `current_plan_for_trip()` (`created_at ASC NULLS LAST, id ASC`). With multiple historical Plans, presence rejected the canonical earliest Plan and accepted a later non-current Plan. | Switched `_require_current_plan()` in `backend/app/domain/workspace_presence.py` to call `current_plan_for_trip(db, trip_id)`, keeping all error, card, and authorization semantics unchanged. |
| **BUG-03B** (`preferences.service`) | **VERIFIED** (reproduced before fix, passed after fix) | `scan_conflicts()` executed an unordered `select(Plan).where(Plan.trip_id == membership.trip_id)`, returning whichever Plan appeared first in PostgreSQL heap order instead of the canonical Current Plan. | Switched `scan_conflicts()` in `backend/app/domain/preferences/service.py` to call `current_plan_for_trip(db, membership.trip_id)`, matching `_mark_existing_plan_for_refresh()` and leaving AS-01's `_lock_and_revalidate_membership()` untouched. |
| **BUG-05** (`invite_lifecycle`) | **VERIFIED** (reproduced before fix, passed after fix) | `_replay()` had a special branch (`if live is not None and live.id == prior.id:`) that hardcoded `"active_hmac"` and invoked `_token_for_active("active_hmac", prior)` before classifying true lifecycle state. When an unrevoked invite was `early_expired` (`final_plan_approved_at` set) or `window_expired` (past 180d window) and its HMAC key was missing, replay raised `InviteHmacUnavailable` (HTTP `503`) instead of returning the terminal lifecycle status without a token. | Removed the redundant special branch in `backend/app/domain/trips/invite_lifecycle.py` so `_replay()` always classifies `(trip, live, _now())` via `_classify()` first and calls `_token_for_active(status, live)` only for genuine `active_hmac` invites. Active invites with missing keys still fail closed (`503`); superseded-key replay retains current-snapshot behavior. |

### Before / After Regression Evidence

#### Local Before-Fix Reproduction (`9b32a2df3841e4afede1493e4132741ffe3d65a2`)
- Command: `pytest tests/test_as02_state_lifecycle_consistency.py -v --tb=short` on `tripsync_as02_test`
- Result: **5 failed, 3 passed** (`3.79s`)
  - BUG-03A: `test_bug03_workspace_presence_uses_canonical_earliest_plan_and_rejects_later_plan` and `test_bug03_same_created_at_follows_plan_id_tie_breaker` raised `WorkspacePresenceError: Presence not found` on the canonical Current Plan.
  - BUG-03B: `test_bug03_scan_conflicts_selects_canonical_plan_despite_heap_order_and_excludes_removed` scanned the later non-canonical Plan (`Later Plan Conflicting Item`).
  - BUG-05: `test_bug05_early_expired_replay_with_missing_key_returns_lifecycle_without_token` and `test_bug05_window_expired_replay_with_missing_key_returns_lifecycle_without_token` returned HTTP `503 {"detail":"invite_hmac_unavailable"}` instead of HTTP `200` with terminal lifecycle status and no token.

#### Local After-Fix & Regression Results (`tripsync_as02_test`)
- **AS-02 + AS-01 + collaboration / preferences / Option C / workspace-cards regressions:**
  - Command: `pytest tests/test_as02_state_lifecycle_consistency.py tests/test_as01_authorization_transaction_integrity.py tests/test_realtime_collaboration.py tests/test_preferences.py tests/test_option_c_invite_recovery_postgres.py tests/test_option_c_final_plan_postgres.py tests/test_workspace_cards.py -q --tb=short`
  - Result: **82 passed, 0 failed** (`39.05s`) — **EXECUTED-PASS**.
- **Full local backend regression (including offline Chat & Planner Agent compatibility):**
  - Command: `pytest -q --tb=short` on `tripsync_as02_test`
  - Result: **1511 passed, 1 failed, 10 warnings** (`259.26s`). Zero fixture pollution, zero code/test failures; the sole local failure is `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` because `jq` is not installed on Windows `PATH` (verified by Linux CI).

### Planner Isolation & Scope Guard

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

### Remaining Limitations

- Local Windows environment lacks `jq` on `PATH`, so `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` is verified on Linux CI.
- AS-02 PR [#141](https://github.com/shnnzdx/Cadensy/pull/141) is **merged** into `main` at `5e12b69563bd0a8e3612404cde7a3723d479691a` (**not deployed**); passing CI and merge verify repository integration and regression gates only.

---

## Application Stability — AS-03: Application Runtime Bug Hunt

### Investigation Scope

Maintenance task **AS-03** conducts an evidence-first runtime defect audit across four non-Agent frontend/workspace areas:

- **AS-03A — Realtime Synchronization** (`realtimeTripEvents.js`, `presenceRequestQueue.js`, `workspaceSnapshot.js`, `TripAppState.jsx`, `usePlanInteractionRuntime.js`)
- **AS-03B — Mutation & Auto Save** (`semanticMutationQueue.js`, `cardOperationContract.js`, `timeDraftContract.js`, `useItineraryCanvas.js`, `workspaceUiStore.js`, `TripAppState.jsx`)
- **AS-03C — Canvas Interaction** (`ItineraryCanvas.jsx`, `cardDragContract.js`, `PlanFeature.jsx`, `useItineraryCanvas.js`, `presenceRequestQueue.js`)
- **AS-03D — Navigation & Recovery** (`TripAppState.jsx`, `workspace-navigation-model.js`, `navigation-normalizers.js`, workspace lifecycle consumers)

No feature work, UI/UX redesign, frozen-seam edits, or Agent/Planner changes are included. `BUG-06` (walking distance / budget / planning evidence) remains **DEFERRED**.

### Baseline & Isolation

- **Actual Base SHA:** `5e12b69563bd0a8e3612404cde7a3723d479691a` (`origin/main`, includes merged AS-01 PR #138 and AS-02 PR #141)
- **Branch:** `fix/as03-application-runtime-stability`
- **Isolated Worktree:** `C:/Users/zdxzh/Desktop/capstone/worktrees/as03-application-runtime-stability`
- **Engineering Harness:** `node harness/cli.mjs validate` passed (7 features valid)

### Confirmed Bugs Fixed (3 of 3 max)

| Bug ID | Area & Severity | Root Cause | Minimal Fix |
| --- | --- | --- | --- |
| **BUG-07** | AS-03B / AS-03D — **High** | In `trip/src/final/plan-feature/useItineraryCanvas.js:801` (`commitTimeEdit`), the `outcome.outcome === 'acknowledged'` branch referenced an undeclared variable `draft` (`if (draft.operationId) app.dismissCardOperation?.(draft.operationId)`). Every acknowledged TimeCard save threw `ReferenceError: draft is not defined` as an unhandled promise rejection, preventing `writeTimeDraft(cardId, null)` and `setSavedTimeCards(...)` from running and leaving the TimeCard stuck in `status: 'sending'` / `readOnly` (also keeping `hasUnsubmittedTimeEdits === true`). | Replaced `draft.operationId` with `latest.operationId` in `commitTimeEdit`. |
| **BUG-08** | AS-03C — **High** | In `trip/src/final/plan-feature/ItineraryCanvas.jsx` (`onTouchMove` / `onTouchUp`), the touch drag adapter passed `cardTargetAtPoint(event.clientX, event.clientY)` directly without desktop drag's `isPreviewSource` guard. Once live FLIP preview moved the dragged card under the touch pointer, lifting the finger hit the source card itself; `normalizeCardDropTarget()` filtered out `source.cardId` and returned `null`, silently aborting the move even though the preview showed it moved. | Added pure helper `resolvePreviewSourceDropTarget()` in `trip/src/final/plan-feature/cardDragContract.js` and tracked `touch.lastTarget` in `ItineraryCanvas.jsx` (`onTouchDown`, `onTouchMove`, `onTouchUp`) so preview-source self-hits resolve to the last valid target while leaving all lanes still clears to `null`. |
| **BUG-09** | AS-03A / AS-03C / AS-03D — **Medium-High** | (1) `useItineraryCanvas.js` unmount cleanup called `cancelActiveGesture()` without calling `appRef.current.endWorkspacePresence?.()`, so navigating from Plan to another route in the same Trip while editing a TimeCard, replacing a place, or dragging left `TripAppState`'s 10s presence heartbeat running indefinitely. (2) `closeReplace` called `setReplaceItemId(null)` directly instead of `openReplace(null)`, leaving `"editing"` presence active after closing `ReplacePopover`. | In `useItineraryCanvas.js`, checked active presence surfaces (`cardDragRef`, `timeDraftsRef`, `replaceItemIdRef`) during unmount cleanup and called `endWorkspacePresence()`, and wired `closeReplace` to `() => openReplace(null)`. |

### Rejected Hypotheses & Deferred Findings

- **AS-03A SSE / Coalescer / Query Fencing:** `createSseEventDecoder`, `consumeTripEventStream`, `createInvalidationRefreshCoalescer`, `workspaceSnapshotKey`, `keepNewestWorkspaceRevision`, and `TripAppState` sequence/epoch fencing (`planFetchSeqRef`, `tripFetchSeqRef`, `meFetchSeqRef`, `updatesFetchSeqRef`, `finalPlanFetchSeqRef`, `sessionRequestIdentityIsCurrent`) were verified sound; no defect reproduced.
- **AS-03B SemanticMutationQueue & TimeDraftContract:** Same-card dependency serialization, version advancement from acknowledged predecessors, cross-card independence, `unknown` same-key retry + 24h retention expiry, offline rejection, and Enter+Blur dedup were verified sound; no defect reproduced beyond BUG-07 in `useItineraryCanvas.commitTimeEdit`.
- **AS-03D Navigation & Session Policy:** `workspace-navigation-model.js`, `FinalApp` route guards, and frozen `shared/trip-navigation-policy/` & `shared/session-runtime/` were verified via existing matrix tests; no consumer defect reproduced.
- **BUG-06 (Walking Distance / Budget / Planning Evidence):** Remains **DEFERRED**.

### Before / After Regression Evidence

#### Before Fix (`5e12b69563bd0a8e3612404cde7a3723d479691a`)
- Command: `node --test trip/tests/as03-runtime-stability.test.mjs`
- Result: **4 failed, 0 passed** (`116.9ms`)
  - BUG-07: `ReferenceError: draft is not defined` at `useItineraryCanvas.js:801:7`.
  - BUG-08: Touch drag adapter lacked `isPreviewSource` / `lastTarget` resolution.
  - BUG-09: `closeReplace()` and unmount while editing/dragging recorded `0` calls to `endWorkspacePresence()` (expected `1`).

#### After Fix
- **Trip build:** `cd trip && npm run build` — **EXECUTED-PASS** (`2.73s`).
- **Embedded Trip preview build & sync:** `cd frontend && npm run build:trip-preview` — **EXECUTED-PASS** (`2.67s`; generated `frontend/public/trip-app/` restored before commit so no generated artifacts enter the PR diff).
- **Full Frontend + Trip build & test suite:** `cd frontend && npm test` — **EXECUTED-PASS** (**363 passed, 0 failed, 1 expected opt-in browser skip**, including all 4 new AS-03 behavioral tests in `trip/tests/as03-runtime-stability.test.mjs`).

### Changed Files

- `trip/src/final/plan-feature/useItineraryCanvas.js`
- `trip/src/final/plan-feature/cardDragContract.js`
- `trip/src/final/plan-feature/ItineraryCanvas.jsx`
- `trip/tests/as03-runtime-stability.test.mjs`
- `application_docs/tasks/application-stability/README.md`

### Planner Isolation

- **Open parallel PR:** [PR #139](https://github.com/shnnzdx/Cadensy/pull/139) (`codex/pa05-holdout-live`, strictly in `AI_enhanced/next-generation-agent/`, `backend/evals/planner/`, `backend/evals/reports/`, `backend/tests/test_pa05_*`).
- **Frozen paths modified:** No.
- **Parallel PR #139 file overlap:** No (0 overlapping files).
- **Backend / Schema / Agent impact:** None (0 backend files modified; full backend + AS-01/AS-02 + offline Agent compatibility verified via Linux CI).

### Remaining Limitations

- Physical mobile handset touch testing remains **NOT RUN** (Chromium Touch Emulation via CDP `Input.dispatchTouchEvent` is verified and explicitly distinguished from physical handset hardware).
- **Historical status correction:** AS-03 [PR #142](https://github.com/shnnzdx/Cadensy/pull/142) was subsequently accepted and **merged to `main`** at `08460ce035767405fa79e866e087e7ce271e922c` (Linux CI [Run 50189200011](https://github.com/shnnzdx/Cadensy/actions/runs/50189200011) passed 6/6). Merged to `main` does **not** establish production deployment.

---

## AS-03 Targeted Final Verification (FIX-01, FIX-02, FIX-03)

- **Historical PR (draft at the time of verification; now merged):** [#142](https://github.com/shnnzdx/Cadensy/pull/142) (branch `fix/as03-application-runtime-stability`)
- **Final PR HEAD:** `48683df44972c78fbf6ae69f9a5c5efeabffa801`; [final integration CI 50189200011](https://github.com/shnnzdx/Cadensy/actions/runs/50189200011) passed 6/6, backend 1,508/1,508 and frontend 367 passed, 1 opt-in skip.
- **Reviewed Baseline HEAD:** `5878e3dd07f3539dcfbfea60c37555937155f830` (initial Linux CI [Run 50185443834](https://github.com/shnnzdx/Cadensy/actions/runs/50185443834) passed 6/6)

### FIX-01 — Real Chromium Browser Acceptance & Touch Emulation

Executed via the official local runtime harness (`backend/scripts/run_pr06b4_local_e2e.ps1`) using an exclusive local PostgreSQL 18.4 instance, disposable per-run databases, read-only reuse of the canonical Python venv via `-PythonPath`, and offline deterministic providers:

- **`-ProductWideAcceptance`:** **EXECUTED-PASS** (`PUBLIC-SIGNUP-CREATE-TRIP` PASS, `PRODUCT-WIDE-BROWSER` PASS across 1440px, 1280px, and 390px; 0 page errors).
- **`-CanvasAcceptance` (including targeted `exerciseAs03TargetedBrowserAcceptance`):** **EXECUTED-PASS** (12/12 journeys PASS; 0 page errors):
  - **BUG-07 (`AS03-BUG07-TIMECARD-BROWSER`):** Real TimeCard edit via Enter -> `POST /card-operations` 200 ACK -> time input detached (exited sending state) -> 0 `ReferenceError` / unhandled rejections -> edited value persisted after full page reload.
  - **BUG-08 (`AS03-BUG08-TOUCH-EMULATION` — Chromium Touch Emulation via CDP `Input.dispatchTouchEvent`, explicitly distinct from physical mobile device testing):**
    - Same-lane touch drag: verified `document.elementFromPoint` hit the FLIP-previewed source card directly under the finger (`previewMovedSourceUnderFinger: true`), `touchEnd` still committed `POST /card-operations` 200, and the new order persisted after reload (`sameLaneMovePersisted: true`).
    - Drag outside all lanes: 0 mutations submitted (`outsideLaneNoMutation: true`).
    - `touchCancel`: 0 mutations submitted, `.itineraryCanvas.isDragging` cleared (`pointerCancelClean: true`).
    - Cross-day touch drag: **real Chromium testing uncovered a second BUG-08 defect** — `handle.setPointerCapture(event.pointerId)` in `ItineraryCanvas.jsx` captured on the source card's drag handle, which unmounted when cross-day FLIP preview moved the card into another Day accordion, causing Chromium to drop the gesture (`status: null`). Switching pointer capture to the stable `.itineraryCanvas` `root` container fixed cross-day touch drag; `POST /card-operations` committed 200 and `day_date` persisted after reload (`crossDayMovePersisted: true`).
  - **BUG-09 (`AS03-BUG09-PRESENCE-BROWSER` — dual-member Chromium):**
    - Opening Replace Popover showed `is editing` presence hint on the second member's browser; closing sent `DELETE /workspace-presence` 200 and detached the hint.
    - Navigating to same-Trip `Preferences` while actively editing a TimeCard sent `DELETE /workspace-presence` 200 and detached the second member's hint.
    - Returning to `Plan` cleanly re-established new editing presence and closed it with 0 page errors.

### FIX-02 — Delayed Response & Presence Ownership

#### Reproduction Before Fix (`5878e3dd07f3539dcfbfea60c37555937155f830`)
- Command: `node --test trip/tests/as03-runtime-stability.test.mjs`
- Result: **3 failed, 5 passed**:
  - **Scenario A (Same Workspace):** FAILED (`actual: undefined`, `expected: 'act-b'`) — delayed `commitTimeEdit` ACK for TimeCard A unconditionally called `endWorkspacePresence()`, clearing active presence for Card B.
  - **Scenario B (Workspace Switch):** FAILED (`actual: undefined`, `expected: 'trip-2'`) — `endWorkspacePresence()` ran before `scopeIsCurrent(operationScope)`, sending `DELETE` against `trip-2` and clearing `trip-2`'s presence.
  - **Scenario C (Unmount & Remount):** FAILED (`actual: undefined`, `expected: 'tc-2'`) — stale `commitTimeEdit` ACK from the unmounted canvas instance cleared the newly mounted canvas's presence for TimeCard B in the same workspace.
  - **Scenario D (Duplicate Cleanup):** Checked unmount after `cancelCardDrag`; passed and further hardened by ownership tokens so either cleanup order emits at most one `DELETE`.

#### Minimal Fix
- **`trip/src/final/TripAppState.jsx`:** Added optional `owner = null` parameter to `startWorkspacePresence` (stored on `presencePayloadRef.current.owner`) and `endWorkspacePresence(owner = null)` (returns `null` without clearing state, stopping heartbeat, or enqueueing `DELETE` when `owner != null && presencePayloadRef.current?.owner !== owner`). Fully backwards-compatible when `owner` is omitted; completely isolated from Agent and Session Runtime.
- **`trip/src/final/plan-feature/useItineraryCanvas.js`:** Added per-interaction `Symbol` presence ownership (`presenceOwnerRef`, `beginOwnedPresence`, `endOwnedPresence`) across `beginTimeEdit`, `cancelTimeEdit`, `commitTimeEdit`, `beginCardDrag`, `finishCardDrag`, `cancelCardDrag`, `openReplace`, and unmount cleanup; moved `endOwnedPresence(presenceOwner)` in `commitTimeEdit` strictly after `if (!scopeIsCurrent(operationScope)) return outcome`.

#### After Fix
- `node --test trip/tests/as03-runtime-stability.test.mjs`: **8 passed, 0 failed** (BUG-07, BUG-08, BUG-09 x2, FIX-02 Scenarios A, B, C, D).
- `cd frontend && npm test`: **367 passed, 0 failed, 1 expected opt-in skip**.
- `cd trip && npm run build`: **EXECUTED-PASS** (`2.11s`).
- `node harness/cli.mjs validate`: **EXECUTED-PASS** (`Harness feature map valid (7 features)`).

### FIX-03 — Test Evidence Quality Notes

- The custom synchronous hook harness in `trip/tests/as03-runtime-stability.test.mjs` is retained for fast, deterministic behavioral coverage of `useItineraryCanvas` (including delayed-promise ownership races in FIX-02) without adding production or test dependencies, while recognizing that it does not replace real React DOM lifecycle / effect ordering.
- Real React DOM lifecycle, pointer capture, FLIP preview hit-testing, dual-member SSE presence, and PostgreSQL reload persistence are now directly proven in real Chromium via `frontend/tests/pr06b4-local-browser-e2e.mjs` (`-CanvasAcceptance` and `-ProductWideAcceptance`), complementing the unit/hook tests.
- BUG-08's failure behavior is verified directly at the behavioral level (`normalizeCardDropTarget(selfHitTarget, snapshot, source) === null` plus real Chromium FLIP self-hit `previewMovedSourceUnderFinger: true` and real Chromium cross-day unmount pointer-capture drop before switching to `root.setPointerCapture`).

### Updated Changed Files (Full AS-03 PR #142 Diff)

- `trip/src/final/TripAppState.jsx` (minimal optional `owner` token guard in `startWorkspacePresence` / `endWorkspacePresence`)
- `trip/src/final/plan-feature/useItineraryCanvas.js` (BUG-07, BUG-09, FIX-02 ownership + scope ordering)
- `trip/src/final/plan-feature/cardDragContract.js` (BUG-08 `resolvePreviewSourceDropTarget`)
- `trip/src/final/plan-feature/ItineraryCanvas.jsx` (BUG-08 `touch.lastTarget` + `root.setPointerCapture` for cross-day touch preview)
- `trip/tests/as03-runtime-stability.test.mjs` (BUG-07, BUG-08, BUG-09, FIX-02 Scenarios A–D)
- `frontend/tests/pr06b4-local-browser-e2e.mjs` (fix `gesture.cdp.send` typo in `dispatchTouchDrag` + targeted `exerciseAs03TargetedBrowserAcceptance` for BUG-07/08/09)
- `application_docs/tasks/application-stability/README.md`

---

## AS-04 — Regression & Final Closeout

- **Actual Base SHA (`origin/main`):** `08460ce035767405fa79e866e087e7ce271e922c`
- **Branch:** `fix/as04-regression-closeout`
- **Worktree:** `C:/Users/zdxzh/Desktop/capstone/worktrees/as04-regression-closeout`
- **Final HEAD SHA:** `fdc9d7fe06c40be8b4d08762b168e965a623549c`
- **PR:** [#143](https://github.com/shnnzdx/Cadensy/pull/143) (**merged** into `main` at `f382aa2adc7894648db6bf02f56c952953dbc62c`).
- **AS-04 Status:** Technical acceptance complete; maintenance cycle closed. No deployment performed or established by this task.

### AS-04B — Touch Browser Test Evidence Hardening

Hardened `exerciseAs03TargetedBrowserAcceptance()` in `frontend/tests/pr06b4-local-browser-e2e.mjs` without altering business rules or production drag logic:
- **Issue A (Self-hit Coverage):** Replaced the single sleep + unasserted flag with a bounded DOM check (up to 1,500ms) verifying `document.elementFromPoint` hits `sameSource.id` under the finger after FLIP preview, and added a mandatory `assert.equal(previewMovedSourceUnderFinger, true, ...)`.
- **Issue B (Cross-day Coverage):** Replaced the optional `if (otherDayEntry)` branch with mandatory `assert.ok(otherDayEntry, ...)` and `assert.equal(crossDayVerified, true, ...)` so cross-day touch drag and reload persistence cannot be silently skipped.

### AS-04C — Remaining Presence Ownership Boundary

- **Before Fix (`08460ce035767405fa79e866e087e7ce271e922c`):**
  - Reproduced in `trip/tests/as03-runtime-stability.test.mjs` (`AS-04C` test: **FAILED**, `actual: undefined`, `expected: 'act-b'`).
  - When a TimeCard submission settled with `conflicted` / `rejected` / `unknown`, `commitTimeEdit` ended its owned presence (`presenceOwnerRef.current = null`) while retaining the conflict `TimeDraft` in `timeDraftsRef`. If a newer interaction then acquired presence and the old canvas unmounted, `hadActivePresenceSurface` evaluated true via `Object.keys(timeDraftsRef.current).length` and fell through to the unowned `else void appRef.current.endWorkspacePresence?.()` branch, clearing the newer interaction's active presence.
- **Minimal Fix (`trip/src/final/plan-feature/useItineraryCanvas.js`):**
  - Removed the unsafe unowned unmount fallback; unmount cleanup now calls `if (activeOwner) endOwnedPresence(activeOwner)` exclusively. Because every presence-starting surface in `useItineraryCanvas.js` (`beginTimeEdit`, `beginCardDrag`, `openReplace`) mints an owner token in `presenceOwnerRef`, normal unmount cleanup (BUG-09) remains intact while unowned stale drafts can never clear another owner's presence.
- **After Fix:** `node --test trip/tests/as03-runtime-stability.test.mjs` — **9 passed, 0 failed** (BUG-07, BUG-08, BUG-09 x2, FIX-02 Scenarios A–D, AS-04C).

### BUG-06 — Explicit Deferral Record

- **Suspected Issue:** Walking distance / budget / planning evidence handling during preference constraint scanning and schedule validation.
- **Source Anchors:** `backend/app/domain/preferences/service.py` (`TRIP_LEVEL`, `scan_conflicts`, `price_per_person`, `BUDGET_CEILING`, `WALK_LIMIT`) and Planner constraint/evidence contracts.
- **Status:** **DEFERRED** (not counted among the 8 fixed bugs; no walking distance, budget evidence, routing, or constraint validation code modified).
- **Reason for Deferral & Dependencies:** Depends on Planner Evidence / Constraint Validation semantics currently evolving alongside the Planner Agent line.
- **Conditions for Future Investigation:** Address in a dedicated Planner Evidence / Constraint Validation phase once Planner evidence contracts stabilize, with explicit domain specification for unknown distance/price handling.

### Final Bug Register (BUG-01 through BUG-09)

| Bug ID | Root Cause | Minimal Fix | Relevant PR | Final Verification | Status | Remaining Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| **BUG-01** | `save_mine()` wrote `membership.status = "preferences_submitted"` using a stale ORM Membership without revalidating inside the Trip-locked transaction, allowing membership resurrection after concurrent removal/quarantine. | Revalidated authoritative Membership state inside the Trip-locked transaction via `FOR NO KEY UPDATE` membership row lock (after Trip `FOR KEY SHARE`) and `is_membership_access_authorized()`. | [PR #138](https://github.com/shnnzdx/Cadensy/pull/138) (merged `9b32a2df`) | Two-session PostgreSQL concurrency tests in `test_as01_authorization_transaction_integrity.py` + AS-04 consolidated regression (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Not deployed to production. |
| **BUG-02** | `add_constraint()`, `update_constraint()`, and `delete_constraint()` did not revalidate Membership authorization after acquiring the Trip lock. | Reused the same in-transaction locked Membership revalidation guard after acquiring the Trip lock. | [PR #138](https://github.com/shnnzdx/Cadensy/pull/138) (merged `9b32a2df`) | Two-session PostgreSQL removal/quarantine race tests in `test_as01_authorization_transaction_integrity.py` + AS-04 consolidated regression (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Not deployed to production. |
| **BUG-03** | `workspace_presence._require_current_plan()` sorted plans descending (opposite of canonical `current_plan_for_trip()`) and `preferences.service.scan_conflicts()` queried `Plan` without deterministic ordering. | Switched both consumers to canonical `current_plan_for_trip()`. | [PR #141](https://github.com/shnnzdx/Cadensy/pull/141) (merged `5e12b695`) | Multi-plan PostgreSQL tests in `test_as02_state_lifecycle_consistency.py` + AS-04 consolidated regression (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Duplicate historical plan cleanup remains out of scope; not deployed. |
| **BUG-04** | `save_mine()` used SELECT-then-INSERT on unique `trip_membership_id`, causing unhandled unique violations or duplicate first-submission analytics under concurrent first saves. | Serialized per-member preference writes via Membership `FOR NO KEY UPDATE` lock inside the Trip-first lock order. | [PR #138](https://github.com/shnnzdx/Cadensy/pull/138) (merged `9b32a2df`) | Barrier-synchronized dual-session PostgreSQL tests in `test_as01_authorization_transaction_integrity.py` + AS-04 consolidated regression (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Not deployed to production. |
| **BUG-05** | `invite_lifecycle._replay()` treated live rows as `active_hmac` before `_classify()`, causing unnecessary 503 `InviteHmacUnavailable` when replaying closed/expired invites with missing HMAC keys. | Unified `_replay()` through `_classify()` before `_token_for_active()`, never deriving tokens for terminal states. | [PR #141](https://github.com/shnnzdx/Cadensy/pull/141) (merged `5e12b695`) | PostgreSQL invite replay lifecycle tests in `test_as02_state_lifecycle_consistency.py` + AS-04 consolidated regression (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Not deployed to production. |
| **BUG-06** | Walking distance / budget / planning evidence handling during constraint scanning. | None (intentionally out of scope; depends on Planner Evidence / Constraint Validation). | N/A | N/A | **DEFERRED** | Deferred to future Planner Evidence / Constraint Validation phase. |
| **BUG-07** | `useItineraryCanvas.commitTimeEdit()` referenced undeclared `draft.operationId` on acknowledged saves, throwing `ReferenceError` and leaving TimeCards stuck in `sending`. | Replaced `draft.operationId` with `latest.operationId`. | [PR #142](https://github.com/shnnzdx/Cadensy/pull/142) (merged `08460ce0`) | Hook test in `as03-runtime-stability.test.mjs` + real Chromium `AS03-BUG07-TIMECARD-BROWSER` in AS-04 (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Not deployed to production. |
| **BUG-08** | Touch drag adapter lacked FLIP preview-source self-hit resolution (`normalizeCardDropTarget` returned `null` on self-hit) and captured pointer on the source handle, which unmounted during cross-day preview. | Added `resolvePreviewSourceDropTarget()` + `touch.lastTarget` tracking and moved touch pointer capture to stable `.itineraryCanvas` `root`. | [PR #142](https://github.com/shnnzdx/Cadensy/pull/142) (merged `08460ce0`); assertions hardened in [PR #143](https://github.com/shnnzdx/Cadensy/pull/143) (merged `f382aa2a`) | Unit/contract tests + real Chromium Touch Emulation `AS03-BUG08-TOUCH-EMULATION` with mandatory Self-hit & Cross-day assertions (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Physical mobile handset testing remains **NOT RUN** (Chromium Touch Emulation verified). |
| **BUG-09** | `closeReplace` skipped `openReplace(null)`, canvas unmount skipped presence cleanup, delayed `commitTimeEdit` ACK cleared newer/cross-scope presence, and AS-04C unowned unmount fallback cleared newer presence when a conflict draft remained. | Wired `closeReplace` -> `openReplace(null)`, added per-interaction `Symbol` presence ownership in `TripAppState` & `useItineraryCanvas`, ordered ACK cleanup after scope check, and removed unowned unmount fallback (AS-04C). | [PR #142](https://github.com/shnnzdx/Cadensy/pull/142) (merged `08460ce0`) + [PR #143](https://github.com/shnnzdx/Cadensy/pull/143) (merged `f382aa2a`) | Behavioral tests (BUG-09, FIX-02 A–D, AS-04C) + dual-member Chromium `AS03-BUG09-PRESENCE-BROWSER` (**EXECUTED-PASS**). | **FIXED / VERIFIED** | Not deployed to production. |

### Final Regression Record (AS-04 Re-execution on `08460ce0`)

- **Harness Validation:**
  - `node harness/cli.mjs list` & `node harness/cli.mjs validate`: **EXECUTED-PASS** (`7 features`).
- **Backend Consolidated Regression (disposable PostgreSQL `tripsync_as04_test`, dropped cleanly after run):**
  - Targeted AS-01 + AS-02 + core domain suites (`pytest tests/test_as01_authorization_transaction_integrity.py tests/test_as02_state_lifecycle_consistency.py tests/test_preferences.py tests/test_auth.py tests/test_pr06b1a_membership_policy.py tests/test_pr06b1a2_membership_lifecycle.py tests/test_workspace_cards.py tests/test_realtime_collaboration.py tests/test_option_c_invite_recovery_postgres.py tests/test_option_c_final_plan_postgres.py -q`): **EXECUTED-PASS** (`99 passed in 36.65s`).
  - Full Backend Regression on local Windows (`pytest -q`): `1510 passed, 2 failed` — failures classified as (1) `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` (Windows host missing `jq`), and (2) `test_planner_agent_pa03b.py::test_cross_day_heuristic_and_solver_keep_selected_candidates` (Planner CP-SAT 2s deadline under local Windows CPU load; unrelated Planner test). Both validated in full Ubuntu Linux CI on the AS-04 Draft PR.
- **Frontend & Trip Regression:**
  - `node --test trip/tests/as03-runtime-stability.test.mjs`: **EXECUTED-PASS** (`9 passed, 0 failed`).
  - `cd trip && npm run build`: **EXECUTED-PASS** (`2.13s`).
  - `cd frontend && npm test` (includes `vinext build` + all `frontend/tests/*.test.mjs` and `trip/tests/*.test.mjs`): **EXECUTED-PASS** (`368 passed, 0 failed, 1 expected opt-in browser recovery skip`).
- **Real Chromium Browser Acceptance (`backend/scripts/run_pr06b4_local_e2e.ps1` with exclusive local PostgreSQL 18.4, disposable per-run DBs, read-only `-PythonPath`, offline deterministic provider):**
  - `-CanvasAcceptance`: **EXECUTED-PASS** (`12/12` journeys PASS; `0` page errors; mandatory `previewMovedSourceUnderFinger === true` and `crossDayVerified === true` enforced; PostgreSQL reload persistence verified).
  - `-ProductWideAcceptance`: **EXECUTED-PASS** (`PUBLIC-SIGNUP-CREATE-TRIP` PASS, `PRODUCT-WIDE-BROWSER` PASS across 1440px/1280px/390px; `0` page errors).
  - Exclusive local PostgreSQL daemon stopped cleanly after runs; generated `frontend/public/trip-app/` artifacts restored before commit.
- **Final Linux CI (AS-04 PR integration):** [Run 50197958893](https://github.com/shnnzdx/Cadensy/actions/runs/50197958893) — **6/6 jobs passed**; tested synthetic merge `2ef4c50c04c43b070439ff155a194f3069e861e2` (parents `08460ce035767405fa79e866e087e7ce271e922c` and `fdc9d7fe06c40be8b4d08762b168e965a623549c`). Backend **1,508 passed, 0 failed, 0 JUnit skips** (199.45s, 10 warnings); frontend **368 passed, 0 failed, 1 expected opt-in skip**, including AS-04C. Migration Runner, Production Pydantic Image, documentation and classification gates also passed. This is PR integration evidence, not a new post-merge run.
- **Planner Isolation:** At AS-04 execution, the open parallel PR was [PR #139](https://github.com/shnnzdx/Cadensy/pull/139) (`codex/pa05-holdout-live`); `0` overlapping files, `0` frozen paths modified, `0` backend/schema/Agent/CI/dependency files modified.

### Final Maintenance Summary

- **AS-01 (Authorization & Transaction Integrity):** [PR #138](https://github.com/shnnzdx/Cadensy/pull/138) merged (`9b32a2df3841e4afede1493e4132741ffe3d65a2`) — BUG-01, BUG-02, BUG-04 fixed & verified.
- **AS-02 (State & Lifecycle Consistency):** [PR #141](https://github.com/shnnzdx/Cadensy/pull/141) merged (`5e12b69563bd0a8e3612404cde7a3723d479691a`) — BUG-03, BUG-05 fixed & verified.
- **AS-03 (Application Runtime Bug Hunt & Targeted Verification):** [PR #142](https://github.com/shnnzdx/Cadensy/pull/142) merged (`08460ce035767405fa79e866e087e7ce271e922c`) — BUG-07, BUG-08, BUG-09 fixed & verified.
- **AS-04 (Regression & Closeout):** [PR #143](https://github.com/shnnzdx/Cadensy/pull/143) merged (`f382aa2adc7894648db6bf02f56c952953dbc62c`). Consolidated regression verified, AS-04B mandatory Self-hit & Cross-day touch assertions enforced, AS-04C unowned unmount fallback removed and verified.
- **Total Fixed & Verified Bugs:** **8** (`BUG-01`, `BUG-02`, `BUG-03`, `BUG-04`, `BUG-05`, `BUG-07`, `BUG-08`, `BUG-09`).
- **Remaining Deferred Items:** **1** (`BUG-06` — Walking Distance / Budget / Planning Evidence).
- **Unverified Environments:** Physical mobile handset touch hardware (**NOT RUN**; Chromium Touch Emulation verified).
- **Production Deployment Status:** **NOT DEPLOYED by this maintenance cycle**; merged PRs #138, #141, #142 and #143 establish repository integration, not release or live production observation.
- **Maintenance Closure Status:** **CLOSED** — all four implementation PRs merged after technical acceptance. No AS-05 planned; future confirmed defects require a separately scoped maintenance task.
