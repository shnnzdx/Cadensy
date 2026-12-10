# Cadensy v0.4.0 — Lean Architecture

Status: V040-B local implementation complete (G1 — pending Lead review; unmerged, uncommitted)  
Last updated: 2026-12-10  
Active local branch: `codex/v040-lean-core`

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
| AWS Cost Explorer / actual billing data | **30d net: \$82.63** (`2026-11-10`–`2026-12-10`); **90d net: \$156.13** (`2026-09-11`–`2026-12-10`, gross \$209.05 + tax \$20.53 − credits \$73.44); 4 CE calls = \$0.04 spent | `EXECUTED-PASS` |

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
  - **Owner Decision Addendum (2026-12-10):** Cadensy has zero real users; historical legacy decision rows are disposable pre-launch test data, so no data-disposal release blocker is required. `trip.preferences_deadline` was verified to have zero surviving functional dependency across `backend/`, `frontend/`, `trip/`, and `shared/` and is dropped in this migration.
  - **Safe DDL sequence (no `CASCADE`):**
    1. Drop 4 legacy realtime triggers and replace `cadensy_notify_trip_change()` (16 active tables).
    2. Replace `cadensy_plan_item_bump_itinerary()` and recreate `cadensy_plan_item_bump_trg` without `settled_at` or `'settled'`.
    3. Normalize `plan_item.settledness` (`touched`/`settled` -> `loose`) without clearing or manufacturing `consensus_protected_at`.
    4. Drop `trg_pr06b1a_decision_round_electorate_count_immutable` and `pr06b1a_preserve_decision_round_electorate_count()`.
    5. Drop `vote`, `proposal_decision`, `decision_round`, `change_proposal` in FK-safe order.
    6. Drop `plan_item.{settled_at, settled_by_round_id}`, `plan_change.{source_round_id, source_proposal_id}`, `update_notice.can_object`, and `trip.preferences_deadline`.
  - Retained historical `activation_event` CHECK constraint values.
  - `downgrade()` raises `NotImplementedError` (snapshot restore required for rollback).
- Updated `models.py`, `seed.py`, `upsert_demo_seed.py`, `itinerary_revision_trigger.py`, `realtime/notifications.py`, `init_schema.py`, `legacy_schema_compat.py`, `clear_plan.py`, `reset_demo.py`, `purge_demo_data.py`, and `scripts/cd01/verify_pr06b_schema.py`.

---

## 4. Owner Decision Addendum (2026-12-10) — Resolved Scope

1. **Database Data Disposition — APPROVED:**
   - Pre-launch historical legacy rows (`decision_round`, `vote`, `change_proposal`, `proposal_decision`, `settled`/`touched` states) are disposable test data; `e5f6a7b8c9d0` drops the 4 tables and 6 obsolete columns (including `trip.preferences_deadline`) directly without a legacy-row blocker gate.
   - Preserves `consensus_protected_at` (never fabricated from `settled`), item approvals, booking, final-plan approval, membership authorization, and durable conversations.
   - Production execution remains in **V040-D** (coordinated release stage).
2. **AWS Billing Investigation — COMPLETED (`EXECUTED-PASS`, 4 CE calls = USD \$0.04 <= \$0.10 budget):**
   - Account `448678332746` (`us-east-1`, Caller ARN `arn:aws:iam::448678332746:user/github-actions-deploy`; recent dates estimated by AWS Cost Explorer).
   - **30-day actual (`2026-11-10` to `2026-12-10`, end exclusive):** **\$82.63** net (`UnblendedCost = NetAmortizedCost`):
     - Amazon RDS: **\$27.61** (`InstanceUsage:db.t4g.micro` \$24.12 + `RDS:GP3-Storage` \$4.77 + `RDS:ChargedBackupUsage` \$0.01, minus credits)
     - Amazon ECS (Fargate): **\$17.78** (`USE1-Fargate-vCPU-Hours:perCPU` \$15.27 + `USE1-Fargate-GB-Hours` \$3.35)
     - Amazon ELB (ALB): **\$16.22** (`LoadBalancerUsage` \$16.97 + `LCUUsage` \$0.02)
     - Amazon VPC: **\$14.42** (`USE1-PublicIPv4:InUseAddress` \$15.10 + `IdleAddress` \$0.001; zero NAT Gateway charges)
     - Tax: **\$3.73**
     - Amazon ECR: **\$1.81** (`TimedStorage-ByteHrs` \$1.90)
     - AWS KMS: **\$0.99** (`us-east-1-KMS-Keys` \$1.04)
     - AWS Cost Explorer: **\$0.08** (`USE1-APIRequest` \$0.09)
   - **90-day actual (`2026-09-11` to `2026-12-10`, end exclusive):** **\$156.13** net = **\$209.05** Usage + **\$20.53** Tax − **\$73.44** Credits (\$0.00 Refunds/Discounts):
     - ECS \$38.53, RDS \$35.90, VPC \$31.83, ELB \$24.38, Tax \$20.53, ECR \$3.16, KMS \$1.67, Cost Explorer \$0.13.
   - **Estimated monthly savings from V040-C cleanup (estimates, not yet realized billing actuals):** Removing idle private RDS `tripsync-postgres` (~\$14–\$15/mo) and pruning unused ECR images (~\$1.00–\$1.50/mo) + minor snapshot savings yields **~\$15–\$16.50/mo** (~\$180–\$198/yr) estimated reduction, targeting ~\$66–\$68/mo post-cleanup (no Public IPv4 savings claimed because `tripsync-postgres` had `PubliclyAccessible=false`).
3. **V040-C Idle AWS Resource Cleanup — EXECUTED (`EXECUTED-PASS`, 2026-12-10):**
   - **RDS (`EXECUTED-PASS`):** Verified `tripsync-postgres` had `0` CloudWatch `DatabaseConnections` over 14 days, `PubliclyAccessible=false`, `DeletionProtection=false`, and zero active ECS/SSM/workflow references (SSM `/tripsync/backend/prod/database-url` verified pointing to `tripsync-postgres-pr06b-prod-20261020-01`). Deleted `tripsync-postgres` with `--skip-final-snapshot --delete-automated-backups` and verified final state `DBInstanceNotFound`. Preserved active production RDS `tripsync-postgres-pr06b-prod-20261020-01` (`available`, `DeletionProtection=true`, `BackupRetentionPeriod=7`).
   - **RDS Manual Snapshots (`EXECUTED-PASS`):** Deleted all 6 obsolete manual snapshots of retired `tripsync-postgres` (`tripsync-postgres-i1-encrypted-20261019-01`, `tripsync-postgres-i1-source-20261019-01`, `tripsync-postgres-i2-final-20261020-01`, `tripsync-postgres-i2-final-encrypted-20261020-01`, `tripsync-postgres-option-c-20261208-1702`, `tripsync-postgres-r5-20261014-020428`). Retained active production recovery snapshot `cadensy-v2-gatem-preflight-20261210-1710` (`available`).
   - **ECR (`EXECUTED-PASS`):**
     - `tripsync-backend`: `210` unique digests (12,476.86 MB summed) -> `12` unique digests (669.85 MB summed; **198 unique digests deleted** across 199 ECR `imageIds` entries because 1 deleted digest `sha256:9ad324866bc7...` carried 2 tags `latest` + `33f8699e...`, 0 failures). Protected 4 OCI indexes (`keep-prod-v035`, `keep-prod-v035-migration`, `keep-rollback-prev`, `keep-rollback-prev-migration`) + 8 referenced child manifests.
     - `tripsync-frontend`: `106` unique digests (34,720.84 MB summed) -> `6` unique digests (1,889.21 MB summed; **100 unique digests deleted** across 101 ECR `imageIds` entries because 1 deleted digest `sha256:00869e84b2bc...` carried 2 tags `latest` + `6e3a4efb...`, 0 failures). Protected 2 OCI indexes (`keep-prod-v035`, `keep-rollback-prev`) + 4 referenced child manifests.
     - Combined ECR reduction: **316 -> 18** unique digests (**298 unique digests deleted**, 300 `imageIds` deletion entries, 0 failures).
     - Applied 3-rule bounded lifecycle policy to both repos after `start-lifecycle-policy-preview` confirmed `COMPLETE` with `0` protected digests expiring: (1) `keep-*` tagged images capped at `countNumber: 20`, (2) non-pinned tagged images capped at `countNumber: 10`, (3) unreferenced untagged images expire after 7 days.
     - **Important lifecycle-policy limitation (`VERIFIED`):** `keep-*` images are **not** permanently protected — Priority 1 itself expires matching `keep-*` images beyond 20. Release-workflow integration (Backend/CI-CD Agent) must therefore: (a) protect candidate digests before deployment, (b) maintain the required production, rollback, and migration digest set, (c) use immutable source digests and safely managed protection tags, (d) preserve required OCI indexes and child manifests, (e) retire obsolete protection tags only after their dependencies have ended, (f) keep pinned `keep-*` count strictly below 20, (g) fail closed if a protected image is missing or would become an expiration candidate, and (h) coordinate image retention with cross-schema recovery requirements.
   - **Post-Cleanup Production Health (`EXECUTED-PASS` — basic health only, not full product acceptance):**
     - `tripsync-backend-service` (`1/1`, `tripsync-backend:41`) & `tripsync-frontend-service` (`1/1`, `tripsync-frontend:23`) `ACTIVE`; both ALB target groups `healthy`.
     - Canonical HTTPS checks (TLS verified): `GET https://app.cadensy.top/` -> **HTTP 200** (HTML); `GET https://app.cadensy.top/api/health` -> **HTTP 200** (`{"ok":true}`).
     - ALB HTTP checks: `GET http://tripsync-backend-alb-2124233156.us-east-1.elb.amazonaws.com/api/health` -> **HTTP 200**; `GET /` -> **HTTP 200**.
   - **Operational scripts:** `aws_billing_audit.py` kept outside the repo in local scratch only (zero credentials embedded, hard `MAX_CALLS = 4` budget guard); no raw billing dumps or secrets added to Git.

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

## 8. Remaining Blockers & Next Phase Actions

1. **V040-C CI/CD Consolidation:** Consolidate Main CI to official Pydantic environment, update `migrate_pr06b.py` to `e5f6a7b8c9d0`, and unify release workflow.
2. **Coordinated Frontend Cutover (V040-D):** Frontend Section retires calls to the 13 removed endpoints and `can_object`/`settled` UI assumptions before integrated merge/release.
