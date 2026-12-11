# Cadensy v0.4.0 — Lean Architecture

Status: V040-C in progress on the locally integrated harness baseline
Last updated: 2026-12-10  
Active local branch: `codex/v040-lean-core`

---

## V040-C implementation record (2026-12-10)

- **VERIFIED — integration baseline:** merged remote `main` at `0386394762d23284f6cf673ef4415bc66c317f0b` (including harness v1) into V040-B `5c4d506dc04dfd0a4f129886b50f2e29e557918b`; local merge commit `d23cf80a8c3501cd5020cda479769daae6bc6998` is the C starting point. The original checkout and its unrelated dirty files were not used.
- **EXECUTED-PASS — harness:** `node --test harness/harness-lib.test.mjs` -> 4 passed.
- **EXECUTED-PASS — B closeout corrections:** corrected the retained evaluation-only `respond_to_trip_chat` path to use `RuntimeResult.tool_execution_evidence`; added regression coverage. `build_chat_runtime()` now enforces the same `MOCK_AI=1` prerequisite as readiness before it permits the `APP_ENV=test` local E2E runtime. The V040 migration now permits explicit disposal of all legacy test data, including open rounds and pending proposals, while still rejecting any legacy data without `CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1`.
- **EXECUTED-PASS — focused PostgreSQL regression:** runtime composition, V040 lean core, and V040 schema migration tests -> **14 passed**. The disposable migration fixture now explicitly creates UTF-8 databases from `template0`, avoiding a Windows `template1` encoding mismatch.
- **EXECUTED-PASS — activation migration runner:** `backend/tests/test_cd01_activation_gate_postgres.py` -> **1 passed** after advancing the runner default target to `e5f6a7b8c9d0`.
- **NOT RUN — Bash delivery evidence:** Docker Desktop's daemon is unavailable, and its only WSL distro has no Bash. The Bash/JQ proof will be run by the Linux CI environment; it is not being marked passed locally.
- **REPORTED — remote AWS closeout:** remote commit `419101d28c3099c8582e258c664157377f1d22a8` records a Cost Explorer audit and idle-resource cleanup. Its claimed figures and deletions have not been independently re-queried in this integration worktree, so they are retained as upstream evidence rather than reclassified as a new local verification. Its conflicting removal of the harness, `trip.preferences_deadline`, and legacy-data opt-in guard is intentionally not adopted because it conflicts with the current V040-C assignment.

---

## 1. Objective & Scope

Simplify Cadensy's application core after v0.3.5 while preserving all accepted v0.3.5 product behavior:

1. **B1 — Historical Migration Decoupling:** Remove mutable `app.*` imports from historical Alembic revisions `c0a1e8d4b5f2`, `c0b2f9e5a6d3`, and `d4e5f6a7b8c9` without altering revision IDs, `down_revision` links, or original semantics.
2. **B2 — Retire Legacy Decisions, Historical Feature Gates & Membership HMAC Coupling:** Remove Round/Vote/Proposal/Objection/Settlement code and 13 legacy routes; retire 15 obsolete B2C/B2D/B2E/B3 gates and unused protected transaction adapters; remove `CADENSY_B2C_HMAC_KEY` dependency from active membership remove/quarantine operations; simplify the in-process scheduler to retention-only hourly `conversation_purge`.
3. **B3 — Single Official Pydantic Chat Runtime:** Make PydanticAI the single official Chat Runtime with neutral scoped read capabilities (`ScopedReadTripCapability` / `ScopedRuntimeReadTool`) and tool-evidence replacement provenance; fail closed on missing configuration; keep `planner.py` on `base.call_model()` and preserve `LocalE2ERuntime` / `FunctionModel` test seams.
4. **B4 — Forward v0.4.0 Database Schema Cleanup:** Author one forward migration (`e5f6a7b8c9d0` from `d4e5f6a7b8c9`) with fail-closed data-disposition preflight, safe trigger updates, `plan_item.settledness` normalization (`touched`/`settled` -> `loose` without touching `consensus_protected_at`), and non-`CASCADE` retirement of the 4 legacy decision tables and 5 obsolete columns.
5. **B5 — Frontend Coordination Contract:** Document the exact Backend API & response-contract retirement manifest for Frontend Section without redesigning or broadly editing frontend code.

Out of scope under V040-B (G1): commit/push/PR/merge, CI/CD workflow consolidation (V040-C), production database migration or data deletion, AWS mutations/Cost Explorer calls, paid AI provider calls, and frontend redesign.

---

## 2. Verified Baseline

| Fact | Value | Status |
| --- | --- | --- |
| Repository | `https://github.com/shnnzdx/Cadensy` | `VERIFIED` |
| Starting `main` / `OLD` / `v0.3.5` tag SHA | `a18b47a11a0c631bc7242b9f7d433f0541b6588b` | `VERIFIED` |
| Released v0.3.5 application source SHA | `be94988705327bffd0ccfe18302bd447700e5b0e` | `VERIFIED` |
| Previous Alembic head | `d4e5f6a7b8c9` | `VERIFIED` |
| New v0.4.0 Alembic head | `e5f6a7b8c9d0` | `VERIFIED` |
| Local Python / PydanticAI environment | Python 3.13, `pydantic-ai-slim[openai]==2.54.0` in `backend/.venv` | `VERIFIED` |
| AWS Cost Explorer / actual billing data | Not queried under G0/G1; V040-A AWS resource inventory is **not** actual billing data | `NOT RUN` |

---

## 3. Implemented Changes (B1–B4)

### B1 — Historical Migration Decoupling (`EXECUTED-PASS`)
- Snapshot-inlined frozen v0.3.5 DDL/SQL into:
  - `backend/alembic/versions/c0a1e8d4b5f2_option_c_invite_schema.py`
  - `backend/alembic/versions/c0b2f9e5a6d3_option_c_invite_cleanup.py`
  - `backend/alembic/versions/d4e5f6a7b8c9_phase_b_realtime_collaboration.py`
- Fixed `backend/alembic/env.py` percent-escaping (`DATABASE_URL.replace("%", "%%")`) for URL-encoded passwords in local Alembic runs.
- Verified zero `from app.*` imports remain across all Alembic migration files.

### B2 — Legacy Decision Engine, Gates, Membership & Scheduler (`EXECUTED-PASS`)
- **Extracted surviving domain modules:**
  - `backend/app/domain/plans/helpers.py` (`json_patch`, `log_plan_change`, `day_index_for_date`, `poi_key`)
  - `backend/app/domain/plans/classification.py` (`DEFAULT_BLOCK_MINUTES = 90`, `classify_change`, constraint/overlap helpers)
  - `backend/app/domain/plans/booking.py` (organizer-only booking; unbooking transitions `booked -> loose` while retaining independent `consensus_protected_at`)
  - `backend/app/domain/preferences/reminders.py` (private organizer preference reminders with cooldown)
- **Membership HMAC decoupling:**
  - Added `backend/app/domain/transactions/_trip_idempotent.py` using `TripTransactionKernel` + canonical SHA-256 `MutationIdempotency` replay/conflict/stale/expiry/overflow checks (`aggregate_scope="trip_planning_facts"`), removing the `CADENSY_B2C_HMAC_KEY` requirement from `membership_remove.py` and `membership_quarantine.py`.
  - `membership_quarantine.reason` remains a strict 4-value allowlist (`security_incident | abuse | unauthorized_access | organizer_emergency`) and is never logged or returned in API/ledger payloads.
  - Preserved organizer authorization, trip isolation, expected revision checks, atomic rollback, guest session & invite revocation, durable majority protection, and Option C final-plan integration.
  - Note: The reported production HTTP 503 on membership remove/quarantine remains classified as `REPORTED` (source/configuration-supported by missing `CADENSY_B2C_HMAC_KEY` in ECS `tripsync-backend:41`) until verified in an authorized runtime test.
- **API & module cleanup:**
  - Reduced `backend/app/api/main.py` from 4,343 lines to 2,509 lines: removed 13 legacy routes, 15 B2C/B2D/B2E/B3 feature gates, `_B2C_HMAC_KEY`, redundant `CADENSY_DURABLE_CONVERSATION_PRODUCTION_ACTIVATION_ENABLED` second latch, and `"can_object"` from `GET /api/trips/{trip_id}/updates`.
  - Deleted `backend/app/domain/decisions/` (`orchestrator.py`, `organizer.py`, `__init__.py`), 17 retired `backend/app/domain/transactions/` adapters, and 4 retired `backend/app/domain/plans/` modules (`manual_items.py`, `generator_commit.py`, `generator_lifecycle.py`, `generator_external_work.py`).
- **Retention-only scheduler:**
  - Simplified `backend/app/jobs/scheduler.py` to run only bounded hourly `conversation_purge.run_once(db)` (`CONVERSATION_PURGE_INTERVAL_SECONDS=3600`), keeping `DISABLE_SCHEDULER=1`, `CADENSY_CONVERSATION_PURGE_ENABLED`, and CLI entrypoints (`python -m app.jobs.scheduler` / `python -m app.jobs.conversation_purge`).

### B3 — Single Official Pydantic Chat Runtime (`EXECUTED-PASS`)
- Rewrote `backend/app/agents/runtime_factory.py` so PydanticAI is the single official Chat Runtime (`CHAT_AGENT_RUNTIME` rejects `"legacy"` or unknown values fail-closed; production fails closed on missing `DEEPSEEK_API_KEY` or `MOCK_AI=1`; `LocalE2ERuntime` remains strictly gated to `APP_ENV=test` + `MOCK_AI=1` + `CADENSY_E2E_FAKE_RUNTIME=1`).
- Added neutral `ScopedRuntimeReadTool` and `ScopedReadTripCapability` in `backend/app/agents/tools.py` and wired `preview_apply.py` and `domain/chat/service.py` to them.
- Enforced replacement provenance in `domain/chat/service.py` via `_replacement_provenance_allows(patch, result.tool_evidence)` using Pydantic `ToolExecutionEvidence`.
- Kept `planner.py` on `base.call_model()` and preserved `FunctionModel` + `LocalE2ERuntime` test seams.
- Deleted `backend/app/agents/{legacy_runtime,pydantic_poc,provider_smoke_harness,explainer}.py`.
- Live paid DeepSeek API execution: `NOT RUN` (out of scope under G1; fake-runtime/FunctionModel tests are not real-provider evidence).

### B4 — Database Schema Cleanup Migration (`e5f6a7b8c9d0`) (`EXECUTED-PASS`)
- Authored `backend/alembic/versions/e5f6a7b8c9d0_v040_lean_schema_cleanup.py` (`down_revision = "d4e5f6a7b8c9"`):
  - **Fail-closed preflight:**
    1. Empty legacy data permits migration.
    2. Any legacy row, including open rounds and pending proposals, aborts unless `CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1` is explicitly set. The opt-in authorizes disposal of the complete disposable legacy dataset.
    3. Invalid or incompatible schema still rejects regardless of the disposal opt-in.
  - **Safe DDL sequence (no `CASCADE`):**
    1. Drop 4 legacy realtime triggers and replace `cadensy_notify_trip_change()` (16 active tables).
    2. Replace `cadensy_plan_item_bump_itinerary()` and recreate `cadensy_plan_item_bump_trg` without `settled_at` or `'settled'`.
    3. Normalize `plan_item.settledness` (`touched`/`settled` -> `loose`) without clearing or manufacturing `consensus_protected_at`.
    4. Drop `trg_pr06b1a_decision_round_electorate_count_immutable` and `pr06b1a_preserve_decision_round_electorate_count()`.
    5. Drop `vote`, `proposal_decision`, `decision_round`, `change_proposal` in FK-safe order.
    6. Drop `plan_item.{settled_at, settled_by_round_id}`, `plan_change.{source_round_id, source_proposal_id}`, and `update_notice.can_object`.
  - Retained `trip.preferences_deadline` and historical `activation_event` CHECK constraint values.
  - `downgrade()` raises `NotImplementedError` (snapshot restore required for rollback).
- Updated `models.py`, `itinerary_revision_trigger.py`, `realtime/notifications.py`, `init_schema.py`, `legacy_schema_compat.py`, `clear_plan.py`, `reset_demo.py`, `purge_demo_data.py`, and `scripts/cd01/verify_pr06b_schema.py`.

---

## 4. Production Data-Disposition Preflight Checks (Owner Sign-Off Required Before Prod Migration)

Before running `e5f6a7b8c9d0` against production RDS, the Owner must inspect read-only row counts:

```sql
SELECT 'open_rounds' AS check_name, COUNT(*) FROM decision_round WHERE status = 'open'
UNION ALL SELECT 'pending_proposals', COUNT(*) FROM change_proposal WHERE status IN ('waiting_affected_members', 'escalated')
UNION ALL SELECT 'vote_rows', COUNT(*) FROM vote
UNION ALL SELECT 'proposal_decision_rows', COUNT(*) FROM proposal_decision
UNION ALL SELECT 'decision_round_rows', COUNT(*) FROM decision_round
UNION ALL SELECT 'change_proposal_rows', COUNT(*) FROM change_proposal
UNION ALL SELECT 'plan_item_settled_without_v2', COUNT(*) FROM plan_item WHERE settledness = 'settled' AND consensus_protected_at IS NULL
UNION ALL SELECT 'plan_item_settled_with_v2', COUNT(*) FROM plan_item WHERE settledness = 'settled' AND consensus_protected_at IS NOT NULL;
```

- If any listed legacy row count `> 0`, including `open_rounds` or `pending_proposals`, migration requires the explicitly authorized `CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1` opt-in.
- Production migration execution remains unauthorized; a verified recovery snapshot is required by the release procedure before the authorized forward migration.

---

## 5. B5 — Backend API Retirement Manifest (For Frontend Section)

### Retired Endpoints (Now Return HTTP 404)
| Method & Path | Replaced By / Notes | Known Frontend Callers |
| --- | --- | --- |
| `GET /api/trips/{trip_id}/actions` | Retired (V2 uses SSE `/events` + `/plans/current` + `/change-requests`) | `trip/src/final/TripAppState.jsx`, `trip/src/lib/api.js` |
| `POST /api/trips/{trip_id}/chat` | Durable Conversations (`/api/trips/{trip_id}/conversations*`) | `trip/src/lib/api.js` (legacy non-durable fallback) |
| `POST /api/plans/items/{item_id}/classify` | Durable Conversation option resolution / direct edit validation | `trip/src/lib/api.js` |
| `POST /api/plans/items/{item_id}/changes` | `POST /api/plans/{plan_id}/direct-edits` & `POST /api/plans/{plan_id}/items` | `trip/src/lib/api.js`, `useAssistantChangeRequestFlow` |
| `POST /api/updates/{notice_id}/object` | Retired (A2 item approval + change requests) | `trip/src/lib/api.js`, Updates UI |
| `GET /api/rounds/{round_id}` | Retired | `trip/src/lib/api.js`, `TripAppState.jsx` |
| `POST /api/rounds/{round_id}/votes` | Retired | `trip/src/lib/api.js` |
| `POST /api/rounds/{round_id}/settle` | Retired | `trip/src/lib/api.js` |
| `POST /api/rounds/{round_id}/extend` | Retired | `trip/src/lib/api.js` |
| `GET /api/proposals/{proposal_id}` | Retired | `trip/src/lib/api.js`, `TripAppState.jsx` |
| `POST /api/proposals/{proposal_id}/decisions` | Retired | `trip/src/lib/api.js` |
| `POST /api/proposals/{proposal_id}/escalate` | Retired | `trip/src/lib/api.js` |
| `POST /api/proposals/{proposal_id}/deadlock` | Retired | `trip/src/lib/api.js` |

### Response Field & Value Changes
- `GET /api/trips/{trip_id}/updates`: removed `"can_object"` from each notice object.
- `PlanItem.settledness` (in `/plans/current`, `/direct-edits`, `/booking`): valid values are now `"loose" | "booked" | "removed"` (`"touched"` and `"settled"` retired; unbooking returns `"loose"` while preserving `protection.protected` when `consensus_protected_at` is set).
- `DELETE /api/trips/{trip_id}/members/{membership_id}` & `POST /api/trips/{trip_id}/members/{membership_id}/quarantine`: unchanged HTTP contract (`Idempotency-Key`, `X-Expected-Trip-Facts-Revision`), no longer returns 503 when `CADENSY_B2C_HMAC_KEY` is unset; `"membership_change_pending_decision"` 409 error retired.

### Preserved V2 APIs & Frozen Boundaries
- Preserved: Auth, Trips, Plans (`/plans/current`, `/plans/generate`, `/plans/{id}/items`, `/plans/{id}/direct-edits`, `/plans/{id}/changes`), Replacement places, Comments, Booking, Item Approvals, Change Requests, Offline Change Summary + Acknowledge, Updates, Preference Reminders, Preferences & 6 Constraints, Invites & Membership lifecycle, Option C Final Plan Approval, Activation Events, SSE `/events`, and Durable Conversations (`/conversations*`).
- Frozen frontend boundaries untouched: `shared/session-runtime/`, `shared/trip-navigation-policy/`, `trip/src/final/plan-feature/PlanFeature.jsx`.

---

## 6. Verification Evidence (Local Disposable PostgreSQL)

- **B1 Historical Migration Decoupling (`EXECUTED-PASS`):** Empty PostgreSQL DB -> `d4e5f6a7b8c9` (`realtime_triggers=20`, `option_c_triggers=3`).
- **B4 v0.4.0 Schema Cleanup (`EXECUTED-PASS`):** `pytest backend/tests/test_v040_schema_migration.py -v` -> **2 passed** (all 9 required checks: empty->v0.3.5, empty->v0.4.0, seeded v0.3.5->v0.4.0, fail-closed on open round & unapproved historical rows, ORM parity + `verify_pr06b_schema.verify`, triggers, Option C `itinerary_revision`, realtime `NOTIFY`, V2 row preservation).
- **Realtime SSE & Cross-Process Notification (`EXECUTED-PASS`):** `pytest backend/tests/test_realtime_collaboration.py -v` -> **7 passed**.
- **Full Backend Regression (`EXECUTED`):**
  - `DEV_ALLOW_MEMBERSHIP_HEADER=0 pytest backend/tests --ignore=backend/tests/test_realtime_collaboration.py -q --tb=no` -> **1,037 passed, 2 failed, 0 skipped, 10 warnings** (`4m00s`, Python 3.13 + `pydantic-ai-slim[openai]==2.54.0` + local disposable PostgreSQL).
  - `DEV_ALLOW_MEMBERSHIP_HEADER=0 pytest backend/tests/test_realtime_collaboration.py -v` -> **7 passed, 0 failed, 0 skipped** (`10.05s`).
  - Combined total: **1,044 passed, 2 failed, 0 skipped**. The only 2 failures are CD01 delivery-script items explicitly deferred to V040-C:
    1. `test_cd01_activation_gate_postgres.py::test_option_c_start_reaches_v2_head_and_preserves_historical_plan_rows` (`scripts/cd01/migrate_pr06b.py` still pins `d4e5f6a7b8c9` until V040-C delivery consolidation).
    2. `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` (Windows local environment lacks `bash` in PATH for shell delivery script execution).

---

## 7. CI/CD Changes Deferred to V040-C

1. Install `pydantic-ai-slim[openai]` in the official Main CI backend regression environment (retire Legacy-only vs Pydantic-isolated split).
2. Update `backend/scripts/cd01/migrate_pr06b.py` and `test_cd01_activation_gate_postgres.py` from `d4e5f6a7b8c9` to `e5f6a7b8c9d0` (and unify conditional read-only schema check vs migration path).
3. Update ECS task definitions / CD02 / CD03 release scripts to remove retired `CADENSY_DURABLE_CONVERSATION_PRODUCTION_ACTIVATION_ENABLED` and `CADENSY_B2C_HMAC_KEY` references, while keeping `CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED`, `CONVERSATION_SUBMISSION_HMAC_KEY`, and `DEEPSEEK_API_KEY`.
4. Consolidate component-specific image publication and single daily release entrypoint.

---

## 8. Remaining Owner Decisions

1. **Production Legacy Data Disposition:** Confirm production row counts in `decision_round`, `change_proposal`, `vote`, `proposal_decision`, and `plan_item (settledness='settled')` before authorizing `e5f6a7b8c9d0` with `CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1`.
2. **Coordinated Frontend Cutover:** Schedule Frontend Section retirement of the 13 removed endpoints and `"can_object"`/`"settled"` references before integrated merge/deploy.
3. **AWS Billing Baseline:** Authorize Cost Explorer read access (or console export) if actual 30/90-day AWS cost breakdown is still desired.

---

## 9. Frontend B5 cutover (Frontend Section)

Status: implemented on `codex/v040-lean-frontend` from baseline `b54e8f2411d69f380a164f41e4d4034142fca249`. Backend source, AWS, delivery workflows, `OLD`, and the `v0.3.5` tag were not changed. This section is the frontend record. Sections 1–8 remain the Backend Agent record.

### Retired on the client

- Deleted `trip/legacy/` after confirming no active imports.
- Removed Round, Proposal, Vote, Objection, Settlement, and Conflict UI/state, including `/actions` polling and the SSE refresh of that payload.
- Removed the non-durable `/chat`, `/classify`, and item `/changes` consumers, and `UpdateNotice.can_object`.
- Plan item lifecycle on the client is `loose | booked | removed`. Protection still comes from the server `protection` and `permissions` objects. `"settled"` and `"touched"` are not treated as protection.
- Updates shows A2 notices plus organizer change requests.
- `/trip/:id/conflict` still parses, and shared navigation policy redirects it to Updates. The codec comment records that this is a retired deep link, not a nav tab.
- `membership_change_pending_decision` is no longer a special join message.

### Shared contract changes for Lead / Backend coordination

- `shared/trip-navigation-policy/index.js`: retired `conflict` destinations redirect to `updates` with code `section-retired`.
- `shared/trip-navigation-route/index.js`: `conflict` remains parseable so that redirect can run.
- `frontend/tests/trip-navigation-characterization.test.mjs`: the join characterization no longer requires `require_no_decision_window`, which is already absent at this baseline.
- `harness/feature-map.json` was not changed. The direct-edit and durable-conversation anchors still match.

### Preserved

Session runtime, navigation policy ownership, PlanFeature boundary, direct edits and canvas recovery, manual add, replace, booking, item approval, change requests, offline summaries, SSE, final-plan approval, durable Conversation, membership and invite lifecycle, preference reminders, and activation surfaces.

### Conversation card semantics (V040-B5 closeout)

Removed obsolete `Start group decision`, `GROUP DECISION`, `Vote result`, and `Reopened vote` wording from active Conversation surfaces (`PlanFeature.jsx`, `ItineraryCanvas.jsx`, `a2CollaborationContract.js`). `classifyConversationSuggestionPresentation` maps each suggestion to surviving V2 behavior without using historical `verdict.path` values as authorization decisions:

- **Editable, valid item:** status `Ready to apply`, action `Apply change` via direct edits.
- **Schedule conflict:** status `Schedule conflict`, action `Review alternatives` (when candidate options exist) or `Revise suggestion` (dismisses the conflicting card and focuses the composer); never presented as directly applicable.
- **Protected item — ordinary member:** status `Protected activity`, action `Request change` opening inline `RequestChangeComposer` (`POST /api/plan-items/{item_id}/change-requests`) when `permissions.can_request_change` is true, or no action CTA when not permitted; never implies direct edit even if `verdict.path === "notice"`.
- **Protected item — organizer:** preserves Organizer Protected Edit workflow (`Protected activity · Organizer edit` / `Apply change` with approval-reset or booking warning); booked-item removal shows `Protected activity` with no apply CTA.
- **Hard constraint or uncertain classification:** `Blocked by trip constraint` or `Needs review` with `Review alternatives` / `Revise suggestion`; legacy `round` / `reopen_round` paths are never blindly renamed to `Apply change`.

### Replacement fixture handling & integration limitations

- **Replacement test place fixture:** `backend/scripts/pr06b4_e2e_fixture.py` is Backend-owned and was not modified on this frontend branch. Coordinating with Lead / Backend Agent to seed a disposable Chicago test place in the E2E fixture so local replacement E2E does not require manual DB insertion.
- **Backend overlap verdict path:** `backend/app/domain/plans/classification.py` still emits historical `path: "round"` with overlap copy for schedule conflicts; frontend distinguishes schedule conflicts from overlap wording and defaults any other unrecognized path to truthful `Needs review` rather than `Apply change`.
- **CI scope:** On baseline `6965a37ad025fc21fced6f0e1f46b58b3f8b7365`, GitHub Actions run `https://github.com/shnnzdx/Cadensy/actions/runs/48673966343` reported **EXECUTED-PASS** for `Frontend regression and builds`, `Classify change`, `Migration runner image proof`, and `Production Pydantic image proof`. The two failing backend jobs (`Backend legacy full regression` and `Pydantic isolated fake compatibility`) reflect the pre-existing V040-C backend CI gap handled independently by the Backend Agent.

### Evidence

- **EXECUTED-PASS (CI, baseline `6965a37`)** — `https://github.com/shnnzdx/Cadensy/actions/runs/48673966343` (`Frontend regression and builds` passed).
- **EXECUTED-PASS (local closeout)** — `node harness/cli.mjs validate`; `node --test harness/harness-lib.test.mjs` (4 passed); `node harness/context-audit.mjs self-test` (16 passed).
- **EXECUTED-PASS (local closeout)** — `cd trip && npm run build` and `cd frontend && npm run build:trip-preview` (regenerated embedded preview bundle `frontend/public/trip-app/assets/index-DmTutBa5.js` and `index-DxUb5I47.css`).
- **EXECUTED-PASS (local closeout)** — `cd frontend && npm test` (Vinext production build, then 288 passed, 0 failed — including 7 new tests in `frontend/tests/v040-conversation-card-semantics.test.mjs` covering valid direct edits, schedule conflicts, ordinary-member vs organizer protected items, hard constraints / uncertain paths, stale suggestion rejection, and static absence of retired routes and group-decision CTA copy).
- **EXECUTED-PASS (baseline `6965a37`)** — backend `pytest tests/test_direct_plan_edits.py` against local disposable PostgreSQL: 47 passed. `test_retired_legacy_changes_and_objection_routes_return_404`: 1 passed. These are API tests, not browser proof.
- **EXECUTED-PASS — fake runtime, not a live provider (baseline `6965a37`)** — local uvicorn with `APP_ENV=test`, `MOCK_AI=1`, `CADENSY_E2E_FAKE_RUNTIME=1` on disposable database `cadensy_pr06b4_e2e_v040b5_test`. Two authenticated browser sessions loaded the plan, a duration edit appeared in the second session without reload, manual add and replace completed, a stale edit showed review/reapply recovery, `/conflict` redirected to `/updates`, and a deterministic `[E2E-DIRECT-CANDIDATE]` suggestion was confirmed in the drawer. The browser network log recorded zero retired-endpoint calls and zero `/actions` 404s.
- **NOT RUN** — live DeepSeek or other paid provider calls. **NOT RUN** — the Windows `run_pr06b4_local_e2e.ps1` driver. **NOT RUN** — CI on the new closeout commit until after push.
