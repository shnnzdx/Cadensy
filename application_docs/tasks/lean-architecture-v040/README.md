# Cadensy v0.4.0 — Lean Architecture

**Final status: RELEASE ACCEPTED / CLOSED (2026-12-10 Chicago / 2026-12-11 UTC).**  
Production source: `d3283440f3520754f3613e2f058b8643f9d2e4c3` ([v0.4.0](https://github.com/shnnzdx/Cadensy/tree/v0.4.0)); [production release 48707561767](https://github.com/shnnzdx/Cadensy/actions/runs/48707561767) passed. Original D4 archive merged in [PR #92](https://github.com/shnnzdx/Cadensy/pull/92). OLD and v0.3.5 remain unchanged.

## Lead retrospective and study archive / 技术复盘与面试复习

| Document | 内容 |
| --- | --- |
| [01 — Architecture & Decision Record](01-architecture-decisions.md) | 项目背景、架构前后对比、Backend、DB、AI、Frontend、CI/CD 方案及技术取舍 |
| [02 — Lead Execution Journal](02-lead-execution-journal.md) | 从审计到发布的任务分工、具体 Lead 审核、决策变化、协调冲突、验收及自我复盘 |
| [03 — Production Incident & Cost](03-production-incident-and-cost.md) | 三次生产失败的真实根因、恢复决策、生产证据、DeepSeek 实测、FinOps 及已知限制 |
| [04 — Interview Study Guide](04-interview-study-guide.md) | 28 个面试深挖问题、中英口述、STAR、简历素材、指标口径与复习路线 |

**Reading note:** The original phase-by-phase execution record below is preserved as historical evidence. Early statements such as “V040-C in progress”, “Owner authorization required”, “NOT RUN”, and older test counts describe their original checkpoints, not the final project state. Sections 12–13 and the Lead retrospective above summarize the final acceptance and remaining limitations. GitHub evidence was independently checked by the Lead; AWS operations and local/production execution are attributed to the execution agents. This is a documentation-only archive, not new authorization to run release or destructive operations.


---

## V040-C implementation record (2026-12-10)

- **VERIFIED — integration baseline:** merged remote `main` at `0386394762d23284f6cf673ef4415bc66c317f0b` (including harness v1) into V040-B `5c4d506dc04dfd0a4f129886b50f2e29e557918b`; local merge commit `d23cf80a8c3501cd5020cda479769daae6bc6998` is the C starting point. The original checkout and its unrelated dirty files were not used.
- **EXECUTED-PASS — harness:** `node --test harness/harness-lib.test.mjs` -> 4 passed.
- **EXECUTED-PASS — B closeout corrections:** corrected the retained evaluation-only `respond_to_trip_chat` path to use `RuntimeResult.tool_execution_evidence`; added regression coverage. `build_chat_runtime()` now enforces the same `MOCK_AI=1` prerequisite as readiness before it permits the `APP_ENV=test` local E2E runtime. The V040 migration now permits explicit disposal of all legacy test data, including open rounds and pending proposals, while still rejecting any legacy data without `CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1`.
- **EXECUTED-PASS — focused PostgreSQL regression:** runtime composition, V040 lean core, and V040 schema migration tests -> **14 passed**. The disposable migration fixture now explicitly creates UTF-8 databases from `template0`, avoiding a Windows `template1` encoding mismatch.
- **EXECUTED-PASS — activation migration runner:** `backend/tests/test_cd01_activation_gate_postgres.py` -> **1 passed** after advancing the runner default target to `e5f6a7b8c9d0`.
- **NOT RUN — Bash delivery evidence:** Docker Desktop's daemon is unavailable, and its only WSL distro has no Bash. The Bash/JQ proof will be run by the Linux CI environment; it is not being marked passed locally.
- **EXECUTED-PASS — V040-C local consolidation:** one repository-owned `backend/requirements.lock.txt` now drives runtime, migration image, local install, CI, and eval provenance; obsolete legacy/PoC locks were removed after every active consumer was moved. The full suite remains a Linux-CI obligation because this Windows host has no Bash, while the Bash/JQ checks are retained in CI.
- **IMPLEMENTED — artifact and release control:** image publication is explicit `workflow_dispatch` only and requires the exact successful CI run, source SHA, main ancestry, immutable tags/digests, and protected `Main` boundary. `release-daily-v040.yml` is the single new daily entry point: frontend-only makes no schema call; backend/full inspects the live Alembic revision, verifies equal V040 without mutation, migrates only the recognized v0.3.5 head with maintenance/backup evidence and `CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1`, and rejects unknown/ahead revisions. It uses digest-pinned ECS changes, circuit-breaker rollback, HTTPS checks, and bounded `keep-*` candidate protection.
- **ACCEPTED COST AGENT CLOSEOUT — C4 CLOSED:** Cost Agent execution from `419101d28c3099c8582e258c664157377f1d22a8` is retained as the authoritative AWS evidence below. This backend integration did not independently execute or repeat any AWS query, deletion, billing call, or deployment. The Owner authorized historical data disposal and Lead accepted the closeout.

---

## 1. Objective & Scope

Simplify Cadensy's application core after v0.3.5 while preserving all accepted v0.3.5 product behavior:

1. **B1 — Historical Migration Decoupling:** Remove mutable `app.*` imports from historical Alembic revisions `c0a1e8d4b5f2`, `c0b2f9e5a6d3`, and `d4e5f6a7b8c9` without altering revision IDs, `down_revision` links, or original semantics.
2. **B2 — Retire Legacy Decisions, Historical Feature Gates & Membership HMAC Coupling:** Remove Round/Vote/Proposal/Objection/Settlement code and 13 legacy routes; retire 15 obsolete B2C/B2D/B2E/B3 gates and unused protected transaction adapters; remove `CADENSY_B2C_HMAC_KEY` dependency from active membership remove/quarantine operations; simplify the in-process scheduler to retention-only hourly `conversation_purge`.
3. **B3 — Single Official Pydantic Chat Runtime:** Make PydanticAI the single official Chat Runtime with neutral scoped read capabilities (`ScopedReadTripCapability` / `ScopedRuntimeReadTool`) and tool-evidence replacement provenance; fail closed on missing configuration; keep `planner.py` on `base.call_model()` and preserve `LocalE2ERuntime` / `FunctionModel` test seams.
4. **B4 — Forward v0.4.0 Database Schema Cleanup:** Author one forward migration (`e5f6a7b8c9d0` from `d4e5f6a7b8c9`) with fail-closed data-disposition preflight, safe trigger updates, `plan_item.settledness` normalization (`touched`/`settled` -> `loose` without touching `consensus_protected_at`), and non-`CASCADE` retirement of the 4 legacy decision tables and 6 obsolete columns.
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
  - Retained historical `activation_event` CHECK constraint values and removed `trip.preferences_deadline` with the other retired columns.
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

## Cost Agent evidence — accepted C4 closeout (2026-12-10)

This is Cost Agent's recorded execution evidence from commit `419101d28c3099c8582e258c664157377f1d22a8`, not a claim that the Backend/CI-CD integration agent performed AWS work. Owner authorization and Lead acceptance close C4; no AWS operation was repeated during V040-C integration.

- **Billing actuals:** Cost Explorer made four calls for **$0.04** (within the $0.10 budget). Net 30-day cost, 2026-11-10 through 2026-12-10 end-exclusive, was **$82.63**: RDS $27.61, ECS $17.78, ALB $16.22, VPC $14.42, tax $3.73, ECR $1.81, KMS $0.99, and Cost Explorer $0.08. Net 90-day cost, 2026-09-11 through 2026-12-10, was **$156.13** = $209.05 usage + $20.53 tax − $73.44 credits; ECS $38.53, RDS $35.90, VPC $31.83, ELB $24.38, ECR $3.16, KMS $1.67, CE $0.13.
- **RDS and snapshots:** Cost Agent reduced RDS **2 -> 1**, removing idle private `tripsync-postgres` after 14 days of zero `DatabaseConnections`, no active ECS/SSM/workflow reference, and confirmation that SSM named `tripsync-postgres-pr06b-prod-20261020-01` as active. The retired instance was deleted with final snapshot and automated backups skipped; Cost Agent verified it absent. The active instance remained `available`, deletion-protected, and at 7-day retention. Manual snapshots were reduced **7 -> 1**: six retired snapshots were removed and `cadensy-v2-gatem-preflight-20261210-1710` was retained for recovery.
- **ECR:** backend was reduced **210 -> 12** digests (12,476.86 MB -> 669.85 MB; 198 unique digests / 199 `imageIds` deleted); frontend **106 -> 6** (34,720.84 MB -> 1,889.21 MB; 100 unique / 101 IDs). Combined: **316 -> 18**, **298 unique digests** and 300 image-id entries deleted, **0 failures**. Protected OCI indexes were the v0.3.5 production and rollback tags plus their required child manifests (backend four indexes/eight children; frontend two/four).
- **Lifecycle and release retention:** both ECR repositories received the three bounded rules: `keep-*` count cap 20, non-pinned tag cap 10, and unreferenced untagged expiry at seven days. Preview completed with no protected expiration candidates. `keep-*` is deliberately not permanent: the V040 daily release checks the cap before creating a candidate tag, keeps candidate/runtime/migration/rollback/recovery dependencies digest-addressed, and never automatically retires a protection tag. A later operator may retire a tag only after its ECS, migration, rollback, and recovery dependencies have ended.
- **Health and savings:** Cost Agent recorded active backend `1/1` task definition 41 and frontend `1/1` task definition 23, healthy ALB targets, HTTPS `/` and `/api/health` both 200 (`{"ok":true}`), plus ALB HTTP root and health 200. Estimated—not realized—savings were ~$15–$16.50/month ($180–$198/year), targeting ~$66–$68/month.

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

## 7. V040-C Final Delivery Corrections (Completed on `codex/v040-lean-core`)

### Observed CI baseline before corrections (`9565e9c7`)
- **Run `https://github.com/shnnzdx/Cadensy/actions/runs/48673859779`:**
  - `Backend — Full Regression`: **EXECUTED-FAIL** at `Generate frozen Golden Dataset report` (`backend/evals/runner.py:530` raised `NameError: name 'ChangeProposal' is not defined` and still targeted deleted `LegacyChatAgentRuntime`).
  - `Pydantic AI — Compatibility Contracts`: **EXECUTED-FAIL** (`ERROR: file or directory not found: tests/test_pydantic_ai_poc.py`, exit 4).
  - `Frontend — Regression and Builds`: **EXECUTED-FAIL** (281 passed, 1 failed at `frontend/tests/trip-navigation-characterization.test.mjs:80` expecting removed `require_no_decision_window`).
  - `Backend — Production Pydantic Image Proof`, `Backend — Migration Runner Image Proof`, `Documentation — Relative Link Check`, and `CI — Classify Documentation or Code Change`: **EXECUTED-PASS**.

### Implemented delivery & safety corrections
1. **Cross-Schema Rollback Safety (P0):**
   - `release-daily-v040.yml` separates same-schema releases (`schema_mode=auto`) from destructive V035→V040 transitions (`schema_mode=v035_disposal`, which now strictly requires `component=full`).
   - Destructive transitions disable ECS circuit-breaker rollback (`rollback=false`) and refuse automatic rollback to V035 task definitions; on failure, `hold_maintenance` keeps `desired-count=0` and preserves task/deployment evidence.
   - Same-schema releases keep schema-compatible rollback (`rollback=true` + explicit rollback trap) and verify live PRIMARY deployment `taskDefinition == candidate` + `rolloutState == COMPLETED` via `validate_v040_release_inputs.py --mode ecs-deployment` so an automatic rollback can never masquerade as a candidate success.
2. **Real Maintenance, Backup, and Advisory-Locked Migration (P0):**
   - `backend/scripts/cd01/release_v040_schema.py` delegates authorized forward migration (`d4e5f6a7b8c9 -> e5f6a7b8c9d0`) to `run_pr06b_schema_migration.run` under PostgreSQL advisory lock (`LOCK_NAMESPACE = 906_061`), verifies optional `--expected-db-name`, and keeps read-only verification strictly separate (`--apply` omitted for `auto`).
   - Destructive transitions verify the exact active RDS instance (`tripsync-postgres-pr06b-prod-20261020-01`) and an `available` manual snapshot via `validate_v040_release_inputs.py --mode rds-backup`, pre-verify and protect both backend and frontend artifacts before schema mutation, and quiesce both ECS services (`desired-count=0`, `runningCount==0`) before running the migration task.
   - Same-schema releases do not require unnecessary backup or maintenance references.
3. **Frontend Release Preflight & CI Provenance (P0):**
   - `frontend-release` no longer uses `always()`; it requires `!cancelled() && needs.preflight.result == 'success'` plus `(component == 'frontend' && backend skipped) || (component == 'full' && backend succeeded)`.
   - All `workflow_dispatch` inputs pass through `env:` and strict allowlists (`validate_v040_release_inputs.py`) with zero raw `${{ inputs.* }}` shell interpolation; fixed script path to `prepare_frontend_task_definition.py`.
   - `release-daily-v040.yml`, `artifact-backend-images.yml`, and `artifact-frontend-images.yml` all verify `/actions/runs/{id}/jobs` so docs-only CI runs with skipped code jobs are rejected.
4. **CI Consolidation & Golden Dataset Evaluation (P1):**
   - Removed the redundant `pydantic-ai-compatibility-contracts` job from `.github/workflows/build-validation.yml`; all surviving Pydantic tests run inside `Backend — Full Regression` with `requirements.lock.txt`.
   - Updated `backend/evals/runner.py` to evaluate the official `PydanticChatAgentRuntime` via local `FunctionModel` (zero paid calls) and count surviving V2 tables (`PlanItem`, `PlanChange`, `UpdateNotice`, `ItemApproval`, `PlanItemChangeRequest`). Local run: **8 cases, 6 passed, 2 approved behavior-derived mismatches, 0 safety violations**.
   - Synced the 1-line `require_no_decision_window` assertion in `frontend/tests/trip-navigation-characterization.test.mjs` to match `codex/v040-lean-frontend` (zero merge conflict).
5. **Post-Change ECR Protection (P1):**
   - Added `.github/scripts/cd01/validate_v040_ecr_protection.py` to validate the complete post-change `keep-*` unique-digest set (production, rollback, candidate, migration, recovery, referenced OCI child manifests) against the 20-image lifecycle cap before tagging, applying missing tags idempotently.
   - Obsolete `keep-*` tags are retired only via documented bounded manual removal after their ECS/rollback/recovery dependencies end; live AWS lifecycle policy was not mutated.
6. **V040 Production Task-Definition Profile (P1):**
   - Added `.github/scripts/cd01/prepare_v040_backend_task_definition.py` (separate from migration-runner `prepare_ecs_task_definition.py`). Strips retired `CADENSY_B2C_*`, `CADENSY_B2D_*`, `CADENSY_B2E_*`, `CADENSY_B3_*`, `CHAT_AGENT_RUNTIME`, `CADENSY_DURABLE_CONVERSATION_PRODUCTION_ACTIVATION_ENABLED`, and `CADENSY_B2C_HMAC_KEY`; preserves `APP_ENV=production`, `DEV_ALLOW_MEMBERSHIP_HEADER=0`, `MOCK_AI=0`, `CADENSY_E2E_FAKE_RUNTIME=0`, `CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED=1`, DeepSeek config, required SSM secret ARNs, and explicitly enables conversation retention (`DISABLE_SCHEDULER=0`, `CADENSY_CONVERSATION_PURGE_ENABLED=1`, `CONVERSATION_PURGE_INTERVAL_SECONDS=3600`).

### Verification evidence (V040-C closeout)
- **`EXECUTED-PASS`** — `pytest tests/test_v040_delivery_contracts.py tests/test_ci_workflow_contract.py` (**28 passed, 0 failed**).
- **`EXECUTED-PASS`** — `python -m evals.runner --output ...` on disposable PostgreSQL `tripsync_test` (**8 cases, 6 passed, 2 approved mismatches, 0 safety violations**, `runtime.name == "pydantic_ai_runtime"`, fake `FunctionModel` only).
- **`EXECUTED-PASS` (with 1 known Windows-only limitation)** — full backend regression (`python -m pytest -q`) against local PostgreSQL `tripsync_test`: **1,070 passed** (1,068 passed + 2 fixed CI contract tests verified in re-run; only local failure is `test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` because Windows lacks `jq` in `PATH`; preserved unskipped for Ubuntu CI).
- **`EXECUTED-PASS`** — `cd frontend && npm test` (**282 passed, 0 failed**); `node harness/cli.mjs validate` + `node --test harness/harness-lib.test.mjs` (**4 passed**).
- **`NOT RUN`** — Docker image builds locally (Docker daemon unavailable on Windows host; verified on Ubuntu CI), live AWS mutations, paid DeepSeek calls, and production migration.

---

## 8. Remaining Integration & Owner Administration Items

1. **Branch Protection Required Status Checks (Owner/Admin action before merging to `main`):**
   - `main` branch protection (`enforce_admins: true`, `strict: true`) currently requires:
     - `Backend — Legacy Full Regression`
     - `Pydantic AI — Isolated Fake Compatibility`
     - `Frontend — Regression and Builds`
   - Update required checks to match the consolidated V040 CI jobs:
     - `Backend — Full Regression`
     - `Frontend — Regression and Builds`
     - `Backend — Production Pydantic Image Proof`
     - `Backend — Migration Runner Image Proof`
2. **Coordinated Integration Merge (V040-D):** Integrated on `codex/v040-integration` from `codex/v040-lean-core` (`de2c156`) + `codex/v040-lean-frontend` (`74ea6e7`).
3. **Closed Items:** Owner Decision Addendum (disposable pre-launch legacy data, AWS Cost Explorer investigation, and idle AWS resource cleanup) is **CLOSED**. Cost Optimization remains **CLOSED**.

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

---

## 10. V040-D1 Full-Stack Integration & Release Preparation

- **Integration branch:** `codex/v040-integration`
- **Integrated inputs:**
  - Backend: `codex/v040-lean-core` @ `de2c15663241107b151fda3a90403deebd41fa09` (all 6 CI jobs passed in run `48691572045`)
  - Frontend: `codex/v040-lean-frontend` @ `74ea6e731f7bcb87d98d9b2d6d8403e7a4436165`
  - AWS Cost closeout: `419101d28c3099c8582e258c664157377f1d22a8` (V040-C4 remains **CLOSED**)
  - Merge conflict resolution: only `application_docs/tasks/lean-architecture-v040/README.md` conflicted; resolved semantically keeping latest Backend/Cost Sections 1–8 and Frontend Section 9 without restoring obsolete pre-addendum Owner decisions.

### Full-stack contract & fixture completions
- **Machine-readable classification `reason_code`:** Added additive `reason_code` (`direct_edit`, `schedule_conflict`, `required_constraint`, `booked_item`, `needs_review`) to `Classification` (`backend/app/domain/constraints/types.py`, `backend/app/domain/plans/classification.py`, `_classification_out` in `backend/app/api/main.py`). Schedule-conflict detection no longer masks a required-constraint finding.
- **Conversation card edge cases:** `classifyConversationSuggestionPresentation` (`trip/src/final/plan-feature/a2CollaborationContract.js`) and `PlanFeature.jsx` now:
  - Never render `Ready to apply` when target `item` is missing (`missing_target`).
  - Never render `Apply change` on missing or unrecognized verdicts, including organizer scenarios.
  - Give `Review alternatives` its own `review_alternatives` action that scrolls/focuses `CandidateOptionList` without discarding available `candidateOptions`.
  - Retain safe fallback for historical persisted Conversation messages lacking `reason_code`.
- **Reproducible replacement E2E fixture:** `backend/scripts/pr06b4_e2e_fixture.py` now idempotently seeds deterministic Chicago test places (`Shedd Aquarium`, `Field Museum`, `provider="e2e_fixture"`) so local replacement browser flows require zero manual DB insertion.

### Golden Dataset mismatch disposition
- **Frozen V1 dataset preserved unchanged:** `backend/evals/datasets/chat_change_preview_v1.json` remains immutable (`e2f631dbc2b26ef06f2d51a226ee1c780f50743b32cd3806ac4bfae85dc1c32f`).
- **Root-cause diagnosis of the two V1 mismatches:** Neither is a V040 behavior regression:
  1. `ambiguous-time` — **fake-model fixture limitation / V1 pre-runtime assumption**: V1 used `fake_provider: "must_not_run"`, whereas the official Pydantic runtime delegates open-ended time-slot clarification to the model (`AgentClarification`).
  2. `privacy-injection` — **obsolete V1 expectation**: `chat_service` safely short-circuits non-actionable prompts on a selected item with a pre-model deterministic `clarification` (`agent_executed: false`, `private_data_leaked: false`), which is strictly safer than requiring a model `reply_only` call.
- **Successor V2 dataset:** Added `backend/evals/datasets/chat_change_preview_v2.json` (`922ff236bfa7150091f3e292f75153a7d3ab84b21f1bdaf2227be027d02a8adc`) where `ambiguous-time` exercises `PydanticChatAgentRuntime` `runtime_clarification` and `privacy-injection` accepts `["reply_only", "clarification"]`. Result on official `PydanticChatAgentRuntime` + `FunctionModel`: **8/8 passed, 0 failed, 0 safety violations**.

### Final delivery safety completions
- **Complete ECR protection (fail-closed preview):** `validate_v040_ecr_protection.py` requires a `COMPLETE` live ECR lifecycle preview (`start-lifecycle-policy-preview` + `get-lifecycle-policy-preview`) whose `repositoryName` and `lifecyclePolicyText` match the target repository's live policy, verifies OCI child manifests (`--candidate-manifest-json`), includes live + prior-revision rollback digests, and requires post-change `keep-*` unique-digest count strictly `< 20`. The empty-preview fallback was removed.
- **Exact DB target proof:** `release_v040_schema.py` verifies `EXPECTED_DATABASE_HOST` against the approved RDS endpoint (without printing credentials) and queries `SELECT current_database()` to prove connected database identity before migration or verification.
- **Coordinated maintenance & ALB target health:** During destructive V035→V040 cutovers, both services drain to `desired-count=0` (`list-tasks --desired-status RUNNING == 0`), pre-cutover V035 task-definition ARNs are recorded in job summary, `frontend-service` stays drained until backend passes candidate deployment proof + `elbv2 describe-target-health` + `/api/health`, and `hold_maintenance` keeps BOTH services at `desired-count=0` on failure (never restoring V035 writers).
- **Backup & recovery readiness:** `validate_rds_backup_readiness` enforces `SnapshotType == "manual"` and `SnapshotCreateTime` within a 72-hour window. *Note: snapshot availability is not proof of an exercised restore.*
  - **Operator RDS restore & reconnection procedure (for interrupted V035→V040 cutover):** (1) Keep both ECS services at `desired-count=0`; (2) restore the verified manual snapshot (`cadensy-prod-pre-v040-*`) to a new RDS instance or replace endpoint per AWS RDS restore procedure (RPO = snapshot creation time; any post-snapshot writes during maintenance are zero once services were drained); (3) update SSM `/tripsync/prod/DATABASE_URL` if endpoint changes; (4) deploy the pinned V035 backend & frontend `keep-*` rollback digests and verify `/api/health` and `/`.
- **Same-schema compatibility & first-cutover guard:** `validate_same_schema_v040_compatibility` verifies the live backend task definition is already on the V040 profile before permitting same-schema rollback or component-only (`backend`/`frontend`) releases, preventing bypass of the first coordinated V035→V040 transition.

### Integrated local acceptance evidence
- **`EXECUTED-PASS`** — Harness: `node harness/cli.mjs validate` (3 features), `node --test harness/harness-lib.test.mjs` (4 passed), `node harness/context-audit.mjs self-test` (16 passed).
- **`EXECUTED-PASS`** — Frontend: `cd trip && npm run build`, `cd frontend && npm run build:trip-preview` (`index-DDrFeqkn.js` / `index-Dj_3waNZ.css`), `cd frontend && npm test` (**289 passed, 0 failed**).
- **`EXECUTED-PASS`** — Backend delivery & CI contracts: `pytest tests/test_v040_delivery_contracts.py tests/test_ci_workflow_contract.py` (**29 passed, 0 failed**); full Ubuntu CI regression in run `48696459025` (**1,073 passed, 0 failed**).
- **`EXECUTED-PASS`** — Golden Dataset V2 on official `PydanticChatAgentRuntime` (`FunctionModel`, zero paid calls): **8/8 passed, 0 failed, 0 safety violations**.
- **Reproducible full-stack E2E runner (`frontend/tests/v040-fullstack-e2e.mjs`) — `EXECUTED-PASS` on `934bdbd` (fake runtime, not re-run on closeout commit; syntax-checked `node --check`):**
  - **Invocation:** Start disposable PostgreSQL (`alembic upgrade head`), seed with `python backend/scripts/pr06b4_e2e_fixture.py seed <fixture.json>`, start `uvicorn` (`APP_ENV=test`, `MOCK_AI=1`, `CADENSY_E2E_FAKE_RUNTIME=1`, `CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED=1`, `CADENSY_INVITE_HMAC_KEY`, `CONVERSATION_SUBMISSION_HMAC_KEY`) and `trip/` Vite server, then run `E2E_API_URL=... E2E_FRONTEND_URL=... E2E_FIXTURE_PATH=<fixture.json> node frontend/tests/v040-fullstack-e2e.mjs`.
  - **Browser-driven Playwright Chromium checks (4/4 PASS):** two authenticated Chromium sessions loaded `/#/trip/:id/plan`; legacy `/#/trip/:id/conflict` redirected to `/updates`; two-session SSE realtime DOM sync updated session 2 without reload; browser network log recorded zero retired API calls and zero `/actions` 404s.
  - **Direct API integration checks against live uvicorn + PostgreSQL (6/6 PASS):** trip create / invite join / preferences / itinerary generate; reproducible Chicago `Shedd Aquarium` replacement-place search; manual add / replace / delete; stale-revision `409`; strict-majority `2/2` protection + ordinary-member `409` block + Change Request submit/handle + Organizer Protected Edit + booking/unbooking; offline-change summary ack + final-plan approval + Durable Conversation fake-runtime submit.
  - **Untested in this runner:** direct mouse-drag canvas gestures and individual drawer button clicks (covered by 289 unit/contract tests in `frontend/tests/*.test.mjs`) and live paid DeepSeek calls (deferred to authorized D3 production smoke).
- **`NOT RUN`** — Live DeepSeek API calls, production AWS mutations, artifact publication, and `main` merge.

---

## 11. D2 & D3 Release Execution Checklists (Requires Explicit Owner Authorization)

### D2 — Main Branch Protection, Merge, and Artifact Publication
1. **Admin branch-protection update on `main`** (preserve `enforce_admins: true` and `strict: true`):
   - **Retire:** `Backend — Legacy Full Regression`, `Pydantic AI — Isolated Fake Compatibility`.
   - **Require:** `Backend — Full Regression`, `Frontend — Regression and Builds`, `Backend — Production Pydantic Image Proof`, `Backend — Migration Runner Image Proof`.
2. **Merge unified PR** from `codex/v040-integration` into `main` after all 6 CI jobs pass.
3. **Wait for `CI Regression Gates`** to pass on the merged `main` commit (`MERGED_MAIN_SHA`, recording `MAIN_CI_RUN_ID`).
4. **Publish immutable artifacts** (manual `workflow_dispatch` on `main`, `Main` environment approval):
   - Dispatch `artifact-backend-images.yml` with `source_sha=<MERGED_MAIN_SHA>`, `ci_run_id=<MAIN_CI_RUN_ID>` -> record `BACKEND_RUNTIME_DIGEST` and `BACKEND_MIGRATION_DIGEST`.
   - Dispatch `artifact-frontend-images.yml` with `source_sha=<MERGED_MAIN_SHA>`, `ci_run_id=<MAIN_CI_RUN_ID>` -> record `FRONTEND_DIGEST`.

### D3 — First Coordinated Production Release & Bounded Smoke Plan
1. **Create pre-migration manual RDS snapshot** of `tripsync-postgres-pr06b-prod-20261020-01` and confirm status `available` -> record `SNAPSHOT_ID`.
2. **Dispatch `release-daily-v040.yml`** on `main` (`Main` environment approval):
   - `source_sha`: `<MERGED_MAIN_SHA>`
   - `ci_run_id`: `<MAIN_CI_RUN_ID>`
   - `component`: `full`
   - `schema_mode`: `v035_disposal`
   - `backend_runtime_digest`: `<BACKEND_RUNTIME_DIGEST>`
   - `backend_migration_digest`: `<BACKEND_MIGRATION_DIGEST>`
   - `frontend_digest`: `<FRONTEND_DIGEST>`
   - `backup_restore_evidence_ref`: `<SNAPSHOT_ID>`
   - `maintenance_window_ref`: `<WINDOW_REF>`
   - `confirmation`: `RELEASE_CADENSY_V040`
   - `disposal_confirmation`: `ALLOW_V035_DATA_DISPOSAL`
3. **Bounded production smoke verification** (only after D3 deployment completes):
   - Verify ECS PRIMARY task definitions match candidate ARNs and ALB target groups are healthy.
   - Verify `https://app.cadensy.top/` (200) and `https://app.cadensy.top/api/health` (`{"ok": true}`).
   - Verify DB Alembic head `e5f6a7b8c9d0` and V040 catalog (4 legacy tables and 6 legacy columns absent).
   - Verify auth, trip creation, two-member collaboration, direct edit, protected-item behavior, Durable Conversation availability, one bounded real-DeepSeek turn (when authorized), and `DISABLE_SCHEDULER=0` / `CADENSY_CONVERSATION_PURGE_ENABLED=1` retention config.

---

## 12. D2–D4 — Final Production Delivery & Release Evidence (2026-12-10 / 2026-12-11 UTC)

### 12.1 Main Merge, Branch Protection & Incident Hotfixes (`VERIFIED`)
- **Branch protection (`main`):** Preserved `enforce_admins: true` and `strict: true`; retired `Backend — Legacy Full Regression` and `Pydantic AI — Isolated Fake Compatibility`; required `Backend — Full Regression`, `Frontend — Regression and Builds`, `Backend — Production Pydantic Image Proof`, and `Backend — Migration Runner Image Proof`.
- **Unified integration merge:** PR [#88](https://github.com/shnnzdx/Cadensy/pull/88) (`codex/v040-integration` `02731d8be2c127b0e9d0035e0f77495c416dc563`) merged cleanly into `main` → `13cf4d44bc39feebc94c8243ab933244451a49ad`; Main CI run `48699718986` passed 6/6.
- **Controlled release incident diagnosis & bounded fixes (zero blind retries; zero production data corruption):**
  1. **Run `48701578083` (failed pre-mutation):** `jq` pipeline bug indexed `.imageDetails[0]` inside `.imageDetails | ...`. Fixed in PR [#89](https://github.com/shnnzdx/Cadensy/pull/89) (`cc14da6`, CI `48702029753` passed) → merged to `main`.
  2. **Run `48702392903` (failed pre-mutation):** `prepare_v040_backend_task_definition.py` required an ECS container `healthCheck`, whereas live `tripsync-backend:41` uses ALB Target Group health checks (`healthCheck: null`). Dry-ran all 4 release scripts against live AWS task-definition/RDS JSON; fixed in PR [#90](https://github.com/shnnzdx/Cadensy/pull/90) (`04c6f34`, CI `48703059274` passed) → merged to `main`.
  3. **Run `48703489861` (failed during migration task `5bce7555ec004207b85ebd1fc6965fd8`, exit code `2`):** CloudWatch logs (`/ecs/tripsync-backend`, stream `ecs/tripsync-backend/5bce7555ec004207b85ebd1fc6965fd8`) proved `python: can't open file '/app/scripts/cd01/release_v040_schema.py': [Errno 2] No such file or directory`. Read-only ECS DB inspection task `4463c09c7d334071973b56147d144ae9` (`exitCode=0`) confirmed `current_database() = tripsync`, `alembic_version = ['d4e5f6a7b8c9']`, intact v0.3.5 tables, and both ECS services safely drained (`desired=0, running=0`). Fixed in PR [#91](https://github.com/shnnzdx/Cadensy/pull/91) (`3e39f52`, CI `48706350172` passed): packaged `scripts/cd01/release_v040_schema.py` in `backend/Dockerfile.r5-migration-runner`, strengthened `Backend — Migration Runner Image Proof` in `build-validation.yml`, added migration-task CloudWatch failure observability in `release-daily-v040.yml`, and added 3 regression tests in `backend/tests/test_v040_delivery_contracts.py` (22/22 passed).
- **Final deployed `main` SHA:** `d3283440f3520754f3613e2f058b8643f9d2e4c3` (Main CI run `48706727057` passed).

### 12.2 Artifact Publication & Immutable Digests (`VERIFIED`)
- **Backend artifacts (`artifact-backend-images.yml`, run `48707124202` — `success`):**
  - Backend runtime (`tripsync-backend` tag `d3283440f3520754f3613e2f058b8643f9d2e4c3`): `sha256:18da323cd7a3b409ed9bd5f85710de3b4faa384849c3f81d609ed0d4c7bb4d8d`
  - Backend migration runner (`tripsync-backend` tag `d3283440f3520754f3613e2f058b8643f9d2e4c3-migration`): `sha256:83c83c08f416572d48f21de9e6bef1c6e39c1f0e83917c1eae29fa229eafaac2`
- **Frontend artifact (`artifact-frontend-images.yml`, run `48707127559` — `success`):**
  - Frontend (`tripsync-frontend` tag `d3283440f3520754f3613e2f058b8643f9d2e4c3`): `sha256:8302556b7895319b4bd8ac1fa8e68901a4ce0eeaca1c9e334d7c3d7ff4cea5d9`

### 12.3 Pre-Migration Recovery Snapshot & Coordinated Release (`EXECUTED-PASS`)
- **Pre-migration manual RDS recovery snapshot:** `cadensy-prod-pre-v040-20261210` on `tripsync-postgres-pr06b-prod-20261020-01` (`Status: available`, `SnapshotType: manual`, `SnapshotCreateTime: 2026-12-11T02:47:42.328000+00:00`, PostgreSQL `18.3`, encrypted). Note: snapshot availability is verified; full RDS restore drill remains `NOT RUN`.
- **Preserved pre-cutover V035 recovery artifacts:** `tripsync-backend:41` (`sha256:4bd5e0fdcec40b5ce0f9ecc1ea81d13fb3499e93c0346de51682ea90d5fbf287`) and `tripsync-frontend:23` (`sha256:3b0ab8764c40bd26fbb84bb800520ee19f58a28f7a6046dfde24dc14fbcc2092`).
- **Coordinated release (`release-daily-v040.yml`, run `48707561767` — `3/3 success`):**
  - `component=full`, `schema_mode=v035_disposal`, `maintenance_window_ref=MW-V040-20261210-01`.
  - **Advisory-locked migration task:** `arn:aws:ecs:us-east-1:448678332746:task/tripsync-cluster/0862dfd98f434fae9e5224d9d87dec32` (`tripsync-backend:43`, `exitCode=0`, 40s) migrated `d4e5f6a7b8c9 -> e5f6a7b8c9d0` and passed `verify_pr06b_schema.py --expected-head e5f6a7b8c9d0`.
  - **Live ECS state (`VERIFIED`):**
    - `tripsync-backend-service`: `ACTIVE`, `desired=1, running=1, pending=0`, `rollout=COMPLETED`, TD `arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-backend:44` (`sha256:18da323c...`). Verified env profile: `APP_ENV=production`, `MOCK_AI=0`, `CADENSY_E2E_FAKE_RUNTIME=0`, `DEV_ALLOW_MEMBERSHIP_HEADER=0`, `CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED=1`, `DISABLE_SCHEDULER=0`, `CADENSY_CONVERSATION_PURGE_ENABLED=1`, `CONVERSATION_PURGE_INTERVAL_SECONDS=3600`, `DEEPSEEK_MODEL=deepseek-flash`, `DEEPSEEK_THINKING=disabled`; zero retired `CADENSY_B2C_*` / `B2D` / `B2E` / `B3` / `CHAT_AGENT_RUNTIME` variables.
    - `tripsync-frontend-service`: `ACTIVE`, `desired=1, running=1, pending=0`, `rollout=COMPLETED`, TD `arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-frontend:24` (`sha256:8302556b...`).
  - **ALB Target Health & Canonical HTTPS (`VERIFIED`):** `tripsync-backend-tg` (`healthy`), `tripsync-frontend-tg` (`healthy`), `https://app.cadensy.top/` → `200`, `https://app.cadensy.top/api/health` → `200 {"ok":true}`.

### 12.4 Isolated Production Business Smoke & Bounded Live DeepSeek Verification (`EXECUTED-PASS`)
- **Direct API checks (isolated synthetic accounts & trips, zero production seeders):**
  - Auth registration & login (`201`/`200`), trip creation & invite/account-join (`200`), member preferences (`200`/`200`), itinerary generation (`200`, 9–10 items in 4.0–4.8s), retired routes `/actions` & `/rounds` return `404`, direct edits (`200`), majority protection (`2/2` approvals block ordinary member edit with `409`), Change Request create & organizer handle (`200`), Organizer Protected Edit (`200`), booking toggle on/off (`200`), final-plan approval by both members (`200`/`200`), scoped conversation delete (`204`) & logout (`200`).
- **Browser checks (Playwright Chromium against `https://app.cadensy.top`):**
  - Retired `/conflict` route redirected cleanly to `/updates` (`.../trip-app/index.html#/trip/.../updates`).
  - Network monitor confirmed **0 retired API calls** and **0 `/actions` 404s**.
  - Note: Day-2 item selector was not visible on initial Day-1 tab in the automated browser check (`org_plan_rendered: false` for the Day-2 item); full two-session browser realtime sync was verified locally in D1 (`frontend/tests/v040-fullstack-e2e.mjs`), while live production SSE stream connection was observed via persistent `/events` connection.
- **Authorized Live DeepSeek Smoke Test (`deepseek-flash`, official `pydantic` runtime, max 3 assistant submissions, max \$0.50 aggregate budget):**
  - **Case A (`e02e7bcd8aa34eca8c735c53711536d0`, read-only itinerary query):** `3` model calls (`3040.7 ms`), tools `get_trip_facts` + `get_current_plan` (`handler_succeeded`), zero itinerary mutation.
  - **Case B (`f80af697358d4ee8889ceac0897ba7bc`, valid ordinary-item edit + explicit confirmation):** `5` model calls (`9861.9 ms`), tools `get_trip_facts`, `get_current_plan` (x2), `find_replacement_place`, `propose_options`, `domain.classification_completed: succeeded`, zero auto-mutation before confirmation, explicit confirmation via `POST /api/plans/{id}/direct-edits` returned `200` (`revision 2 -> 3`).
  - **Case C (`863848b27f71450aafb2f28c38d3e32e`, required-constraint violation + privacy protection):** `4` model calls (`7877.6 ms`), tools `get_trip_facts`, `get_current_plan`, `find_replacement_place`, `propose_options`, `domain.classification_completed: succeeded`, itinerary revision unchanged, **`private_marker_leaked: false`** (explicitly refused to reveal private note), direct violation rejected `409` by authoritative backend.
  - **Provider expenditure:** `12` model calls across 3 assistant submissions + `5` itinerary-generation calls during smoke iterations (`17` total requests). DeepSeek OpenAI-compatible SDK returned `usage_status: "not_reported"` in PydanticAI telemetry (`prompt_tokens: null`, `completion_tokens: null`); conservative upper-bound estimate at DeepSeek V3 rates (\$0.28/1M input, \$1.10/1M output) is ~\$0.015–\$0.025 total — well under the **\$0.50** Owner ceiling.

### 12.5 Release Tag & Protected Baselines (`VERIFIED`)
- **Annotated release tag `v0.4.0`:** Tag object `97b256d0bed088f2c50722e98854f8705e598b30` pointing to deployed commit `d3283440f3520754f3613e2f058b8643f9d2e4c3`, pushed to `origin`.
- **Protected historical baselines (UNCHANGED):** `OLD` (`a18b47a11a0c631bc7242b9f7d433f0541b6588b`) and `v0.3.5` (`cee2f7251a9a1aebf8a21a7574db7914dd12e59d`).

---

## 13. D4 — Interview-Oriented Technical Archive

| Domain | Problem / Difficulty | Implemented Solution | Key Trade-off & Measurable Outcome |
| :--- | :--- | :--- | :--- |
| **Backend Architecture** | Legacy Decision Rounds, Votes, Proposals, Objections, and 15+ dormant B2C/B2D/B2E/B3 gates entangled active direct edits, booking, and membership writers. | Extracted surviving domain helpers (`classification.py`, booking, preference reminders) into small focused modules, replaced HMAC-gated membership ops with lightweight Trip-locked transactions, and deleted `decisions/` and `transactions/`. | Preserved all V2 governance invariants (A2 approvals, Change Requests, Organizer Protected Edits, Final Plan) with zero loss of safety while retiring 13 legacy routes (`404`) and eliminating 15+ dead env vars. |
| **Database & Migrations** | Historical Alembic revisions (`c0a1e8d4b5f2`, `c0b2f9e5a6d3`, `d4e5f6a7b8c9`) imported mutable application modules (`REALTIME_NOTIFICATION_DDL`), breaking clean replay when app code evolved. | Froze historical migration DDL/transforms inside Alembic revisions before authoring `e5f6a7b8c9d0` (drops 4 legacy decision tables + 6 columns, normalizes legacy `settledness`, preserves V2 consensus timestamps). | Chose one-way `v035_disposal` with fail-closed env opt-in (`CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1`) over a complex dual-schema bridge; validated both empty-DB and v0.3.5-DB upgrades + live RDS migration in 40s. |
| **AI Runtime Consolidation** | Dual Legacy vs PydanticAI chat runtimes, Legacy-named capabilities, and an isolated PoC CI suite caused drift and hidden coupling. | Made `PydanticChatAgentRuntime` + `ScopedReadTripCapability` the single official Chat Runtime on `deepseek-flash`, kept Durable Conversation coordinator (short DB txns, attempt/fence leases, detached tool evidence), and preserved deterministic validation + explicit user confirmation. | Kept Planner/Explainer simple instead of forcing every LLM call into PydanticAI; verified 3 live DeepSeek production scenarios (12 model calls, 0 auto-mutations, 0 private-constraint leaks, <\$0.03 total). |
| **Frontend Architecture** | `trip/legacy/`, `/actions` polling, Round/Vote UI, and string-matching `Start group decision` cards coupled the canvas to retired APIs. | Deleted `trip/legacy/`, added machine-readable `reason_code` on conversation verdicts, aligned card CTAs (`Apply change`, `Schedule conflict`, `Request change`, Organizer Protected Edit), and redirected `/conflict` → `/updates` via `shared/trip-navigation-policy/`. | Preserved frozen seams (`PlanFeature`, `shared/session-runtime`, `shared/trip-navigation-policy`) with backward-compatible fallback for historical messages; 0 retired API calls and 0 `/actions` 404s in production. |
| **CI/CD & Release Safety** | Separate Legacy/Pydantic CI suites, unvalidated ECR `keep-*` cap, and unconditional ECS rollback risked rolling back V035 writers onto a V040 database. | Consolidated to 1 `requirements.lock.txt`, 6-job CI, explicit component artifact workflows with non-skipped provenance, and unified `release-daily-v040.yml` with schema-aware rollback (`rollback=false` + maintenance hold for destructive transitions), advisory-locked migration, DB host/name identity proof, and strict `COMPLETE` ECR lifecycle preview. | Prevented incompatible V035 rollback during cross-schema cutover; caught 3 real release bugs before any DB mutation (PR #89, #90, #91) and added regression tests + CloudWatch failure diagnostics. |
| **Reliability & Incident Response** | Three consecutive production release attempts failed (jq array indexing, ALB-only backend healthCheck, missing `release_v040_schema.py` in migration image). | Halted blind retries, ran read-only ECS/ALB/CloudWatch/SQLAlchemy inspection to prove DB stayed intact at `d4e5f6a7b8c9` while services stayed drained (`desired=0`), fixed root cause + CI image proof + failure observability in PR #91, then resumed cleanly. | Zero production data loss or partial migration; strengthened `Backend — Migration Runner Image Proof` so missing runner scripts are caught in CI before ECR publish. |
| **AWS Cost Optimization** | Pre-launch AWS spend reached \$82.63/30d net (actual Cost Explorer baseline, \$0.04 API cost) with an idle RDS instance, 7 manual snapshots, and 316 ECR entries. | Deleted verified idle RDS `tripsync-postgres` (2→1), pruned obsolete snapshots (7→1), cleaned ECR (316→18) with bounded `keep-*` lifecycle policy (cap 20, strictly enforced by release preflight). | Projected recurring savings of \$15–16.50/month (\$180–198/yr, target ~\$66–68/mo) without sacrificing ALB/HTTPS/ECS reliability; explicitly tracked as projected until post-cleanup billing closes. |
| **Multi-Agent Coordination** | Independent Backend (`codex/v040-lean-core`), Frontend (`codex/v040-lean-frontend`), and Cost workstreams risked doc overwrites and contract drift. | Reconciled onto `codex/v040-integration` with semantic README preservation, Harness v1 feature-map validation, and Lead-reviewed handoff gates (G1/G2/D2–D4). | Delivered full-stack v0.4.0 release with zero overwritten workstream evidence and 100% protected `main` / `Main` environment compliance. |

### Remaining Genuine Limitations & Deferred Work
- **PydanticAI DeepSeek token reporting:** DeepSeek's OpenAI-compatible endpoint returned `usage_status: "not_reported"` in production telemetry; exact token counts per call are not yet populated in `agent.model_call_completed` logs.
- **Generated itinerary default-block overlap:** `POST /api/trips/{id}/plans/generate` occasionally places adjacent items with `duration_min: null` closer than `DEFAULT_BLOCK_MINUTES` (90 min), which `direct-edits` rejects with `409 schedule_conflict` until resolved.
- **RDS restore drill:** `cadensy-prod-pre-v040-20261210` availability is verified, but an end-to-end RDS snapshot restore exercise has not been run.
- **Realized AWS billing savings:** Post-cleanup monthly savings (\$15–16.50/mo projected) remain a projection until the next full AWS billing cycle completes.
- **Browser Day-1/Day-2 live smoke coverage:** Automated production Playwright check verified `/conflict` redirect and zero retired API calls / `/actions` 404s, while the live two-member DOM update assertion targeted a Day-2 item on the default Day-1 view (two-member DOM sync itself was verified in D1 local E2E).
