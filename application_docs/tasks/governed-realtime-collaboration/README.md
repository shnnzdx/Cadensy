# Cadensy v0.3.5 — Governed Real-Time Collaboration (V2)

**Single living task home / 共同治理与实时协作**  
Updated: 2026-12-10 (America/Chicago).
Status: **CLOSED — v0.3.5, Owner-confirmed product completion 2026-12-10.** A0/A1/A2/B/C are merged. Final application release source `be94988705327bffd0ccfe18302bd447700e5b0e`; [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/48586140213), [Gate M](https://github.com/shnnzdx/Cadensy/actions/runs/48614176328), [Backend Release](https://github.com/shnnzdx/Cadensy/actions/runs/48618192022), [Frontend Release](https://github.com/shnnzdx/Cadensy/actions/runs/48619513560) succeeded. Exact post-release smoke, live AI/provider and production activation-persistence details not independently available to archival reviewer. Historical sections below remain point-in-time evidence.
**Current development context: small pre-launch team, zero real users (Owner-confirmed 2026-12-09).**  
Next: v0.4.0 — Lean Architecture (legacy removal, release simplification, AWS cost optimization); proposed, not started by this archive. Git tag v0.3.5 should pin the released application SHA above; archive commit is documentation only.

## Final archive / 面试复盘入口

- [Frontend & cross-functional engineering retrospective](FRONTEND-COORDINATION-RETROSPECTIVE-v0.3.5.md) — 前端交互、A1/A2 Review 全记录、API 协调、实时集成、困难与解决过程、STAR 和双语面试素材。

- [Backend & overall coordination retrospective](BACKEND-COORDINATION-RETROSPECTIVE-v0.3.5.md) — complete technical narrative, trade-offs, actual failure/repair cases, coordination, production release evidence, limitations.
- [Interview evidence bank](INTERVIEW-EVIDENCE-v0.3.5.md) — bilingual project intro, STAR cases, technical follow-ups and resume wording.
- [Original delivery record at release source](https://github.com/shnnzdx/Cadensy/blob/be94988705327bffd0ccfe18302bd447700e5b0e/application_docs/tasks/governed-realtime-collaboration/README.md) — immutable point-in-time record; below historical stage descriptions are not current release status.
- [November decision history](DECISION-HISTORY-2026-11-23.md) and [Frontend design record](FRONTEND-DESIGN-RECORD.md) remain unchanged.

## 0. Development policy — small team first

Owner direction: build the simplest working product now. Do not design for enterprise scale, hypothetical users or hypothetical migration requirements. This overrides heavier procedural wording in earlier collaboration plans; it does not waive basic correctness or existing repository/production permissions.

- Prefer one useful vertical slice, then extend it. Codex may choose routine implementation details, make necessary local changes and run focused tests within assigned scope; no extra design packet, review committee, repeated A0, separate QA agent or approval for each routine step. One short report in this README per meaningful increment. Independent review only when a material risk actually warrants it; required CI stays.
- Keep server authorization, Trip isolation, private constraints, truthful booking status, basic atomicity, stale-write/retry safety and real committed state. These are product correctness, not enterprise extras. Use existing PostgreSQL/FastAPI and simple short transactions, version checks and deduplication; choose the smallest adequate mechanism rather than migrating every legacy writer into a new framework. Test relevant writers, not the whole repository repeatedly.
- No real-user migration continuity requirement. Prefer a coordinated backend/frontend cutover over parallel versions, feature-gate matrices or long compatibility bridges. If old data is confirmed disposable, Owner may authorize a scoped reset or simple migration instead of complex backfill/drain tooling. Never assume all data is disposable or delete it without permission. Retain existing pending decision completion if its data is kept. Preserve Option C contracts, not every obsolete test fixture.
- No mandatory separate A1 deployment, staging environment, load ladder, DR drill, new analytics stack, duplicate reviews or real-user metric threshold. Local integration and existing CI plus a small representative smoke are sufficient unless actual failure or risk calls for more. Do not add paid services by default.
- Human Owner retains merge, spend and production authorization. A bounded assignment covers routine work; no inference of permission to change AWS, publish artifacts, enable protected gates, migrate or delete production data. Revisit these lightweight assumptions when real users, sensitive data or revenue arrive.

Use this README as the sole active feature plan; link shared contracts, keep [decision history](DECISION-HISTORY-2026-11-23.md) immutable, and update actual product/API contracts alongside code. Old decision routing and DD ownership in history are not V2 requirements. [PR #73](https://github.com/shnnzdx/Cadensy/pull/73) established this home; PM review of Dec 9 and Owner's small-team direction are incorporated here. Earlier detailed review draft is [pinned at fba3353](https://github.com/shnnzdx/Cadensy/blob/fba33536a9d482295e8c5191271084ea02abcfbd/application_docs/tasks/governed-realtime-collaboration/README.md). V2 is planned, not current implementation or deployment evidence.

## 1. Product contract — V2 target

**Edit freely. Approve easily. Sync instantly. Protect consensus.**  
**AI proposes, rules protect, humans decide.**

One authoritative Current Plan. All valid Organizer, Participant and Guest members can directly add, reorder/drag, change date/time/duration, replace and remove ordinary activities. No AI call, formal vote or extra alert for ordinary edits. Backend validates actual impacts (including neighboring activities), membership, constraints and protection, commits, records history, and syncs the result. Soft preferences, comments, browsing and partial approval do not alone block edits.

### Approval, protection and Organizer edits (Owner + PM)

- One thumbs-up per eligible member per activity version, equal weight including Organizer; no vote is not opposition. Material change invalidates that item's previous votes only. Strict majority = floor(N/2)+1 of all current eligible members (not just voters). For four members, 0–2 approvals remain editable, 3/4 and 4/4 are consensus protected. 2 members need 2 votes, 3 need 2, 5 need 3.
- Majority and unanimous consensus, and Booked, share the same edit permission. Show a lock with distinct “已共识” vs “已预订” wording, not an ordinary like control. Approval is not evidence of actual purchase. Keep real booking status independent; no external booking integration.
- Only Organizer edits protected items, without mandatory re-vote. On successful **material** edit, clear old item votes and consensus; return to Editable for fresh approval, **unless Booked protection remains**. Notify all current members through a durable group-visible update of before/after; do not change any external reservation or imply that it was changed.
- A member denied a protected edit can submit a lightweight request to Organizer; reuse comments/@Organizer if sufficient, with Organizer able to see pending and handle requests. No new formal voting workflow; request does not authorize an edit.
- Offline return: one noninterruptive “你离开后有 N 处变动” summary from committed changes since last seen; no push/email. Prefer simple per-member per-trip last-seen boundary and count of change records; handle acknowledgement without losing unseen changes. Exact frontend presentation belongs to Frontend Section.
- Hard constraints, access control and incompatible pending decisions still apply to Organizer. Return privacy-safe errors to the actor only. Do not broadcast rejected or rolled-back edits. AI suggests, never grants permission.
- Freeze creation of new routine Notice/Round/Reopened Round/Confirm flows at V2 cutover, across manual/AI entrypoints; keep necessary old lifecycle to finish retained pending matters. No new routine legacy Confirm on hard conflict; reject direct writes and allow members to discuss/amend their own requirements. Passive audit and protected edit notifications are not old interactive Notice. No wholesale deletion/refactor of Decision Engine required.

| State | Member edit | Organizer edit | Successful edit |
| --- | --- | --- | --- |
| Editable | Yes | Yes | Audit + sync, no extra alert; invalidate affected old votes |
| Consensus protected (including unanimous) | No | Yes | Reset votes/consensus, editable again; audit + notify all + sync |
| Booked (with or without consensus) | No | Yes | Reset affected old votes/consensus, retain booking protection; audit + notify all + sync |
| Hard conflict / incompatible pending decision | No | No | Reject without mutation |

Option C stays independent: item votes do not count as final-plan approval or close invites. Honor itinerary revision, readiness and current member rules; terminal invite closure never reopens. Final approval is not a permanent full-plan lock. Option C COMPLETE per [closeout](../../delivery-records/option-c-invite/OPTION-C-CLOSEOUT-2026-12-08.md); reported R9 PASS, not independently reproduced; current live AWS unknown. Do not repeat full acceptance.

### Remaining A2 decisions — settle while A1 proceeds

The following are engineering defaults proposed for one brief PM/Owner confirmation before A2 (not additional A1 gates): allow own approval withdrawal before consensus; lock approval interaction after consensus and require Organizer to reopen via a material change; no automatic unlock due to join/leave; recompute denominator for unprotected items using eligible current members, clarify whether departure alone establishes consensus; solo trip self-like does not create group consensus; Organizer manages actual booking flag; avoid separate unlock action unless needed. Preserve existing actual bookings/settled commitments if kept, without fabricating votes; if only disposable fixtures are involved, choose simple authorized cleanup. Material date/time/place/duration/removal/actual reorder effects invalidate only affected votes; no-op/metadata do not. Clarify booking removal and existing pending decision mapping when implementing. These defaults are proposals, not changes to confirmed PM rules. Owner resolves only material product disagreements; routine mechanics are Codex's discretion. Existing join-during-decision 409 is deferred unless it concretely blocks the new behavior.

## 2. Technical direction and shared API

Use existing FastAPI, SQLAlchemy, PostgreSQL, React/Vite Trip workspace/Vinext host, ECS Fargate/ALB/RDS. REST authoritative. Reuse constraint engine, audit and suitable transaction/idempotency primitives; no parallel decision framework. Keep frozen navigation, session and PlanFeature boundaries. Backend owns policy; Frontend Section owns visuals, dragging and integration, no duplicate majority or permission policy. Coordinate shared files; separate branches/worktrees only if concurrent changes would collide.

### Minimal API contract (draft; finalize during A1 first slice)

| Operation | Server contract |
| --- | --- |
| Current Plan | Coherent identity/content/version snapshot. A2 adds approval count, eligible count, threshold, own approval, protection/reason, `can_edit`, `can_approve`, `can_request_change`, Organizer-only `can_manage_booking`, and truthful booked flag. |
| Edit/add/reorder/delete | Prefer existing structured APIs; expected Plan revision, safe retry key, scoped typed patch, validate actual affected activities, atomic audit + result. No LLM. |
| Approve/unapprove (A2) | Explicit desired state bound to item content version; one vote per eligible actor; atomic majority transition. |
| Protected Organizer edit (A2) | Same policy seam; invalidate old votes and consensus, preserve booked flag and persist group notification atomically. |
| Request / return summary (A2) | Reuse existing comment/history models where sufficient; scoped request, pending/handled status, last-seen/count and acknowledge semantics. No new messaging platform. |
| Errors | Existing HTTP conventions; distinguish permission/protection, stale version (409), required conflict, invalid patch and pending decision. Preserve draft on conflict and refresh; no blind retry on new version. |

Confirm actual endpoints/schema with frontend before integrating; do not invent unnecessary new endpoints. `Plan.revision` protects conditional writes, `Plan.itinerary_revision` is the Option C approval epoch, item content version scopes endorsements. Keep these semantics separate. A1 moves ordinary direct and Manual Add writes to this protected contract; AI, booking, decision, and settlement writer cutover remains an explicit later scope. Reuse protected kernel/ledger if suitable; adapter currently requires `CADENSY_B2C_HMAC_KEY`. Do not just enable old B2C/B3 gates or reuse invite signing key; choose a small safe alternative if existing adapter is excessive. No preselected migration, new secret or generic framework. Ignore stale client refresh responses, including previous Trip and late 404.

### A1 implemented API contract — PR #76 (`codex/a1-direct-editing`)

**EXECUTED-PASS (local PostgreSQL + CI verification, 2026-12-09):** the direct-edit API below is implemented on `codex/a1-direct-editing` (PR [#76](https://github.com/shnnzdx/Cadensy/pull/76)). It includes explicit-placement Manual Add, empty-day plan window preservation, server-owned replacement metadata normalization, final-state batch scheduling, modified-content constraint checks, legacy AI/Booking revision visibility, and restored Backend Full Regression isolation. No merge, deployment, production feature gate, AWS operation, or production migration occurred.

- `GET /api/trips/{trip_id}/plans/current` returns `plan_revision` (the conditional-write token, distinct from `itinerary_revision`, the Option C final-approval epoch) and preserves every calendar day inside the Trip date window (`preferred_start_date`..`preferred_end_date`), including empty days with `"items": []` (e.g. a new Trip or after deleting a day's last stop). No separate `Day` database entity is added; Trips without a complete date window still derive days from existing items.
- `POST /api/plans/{plan_id}/direct-edits` is the authoritative A1 endpoint for ordinary typed edits (`update`, `add`, `delete`). It requires `Idempotency-Key` and `X-Expected-Plan-Revision`; all operations commit or roll back together.
- `POST /api/plans/{plan_id}/items` delegates to the same `direct_edits.execute_direct_edits` transaction with the same two headers and returns `X-Plan-Revision` plus the standard direct-edit acknowledgement payload. The previous header-free / adjacent-item-only manual path is no longer reachable from this route.
- Ordinary editable items write `PlanChange(origin="direct_edit")` without an AI conversation, provider call, Notice, Round, or Confirm. Booked/settled items, hard constraints, schedule conflicts, and incompatible pending decisions are rejected without mutation. Membership and Trip ownership are checked under the write transaction; Organizer, Participant, and Guest are all eligible for ordinary edits.
- The implementation uses the existing `Plan.revision`, `MutationIdempotency`, `PlanItem` triggers (including Option C `itinerary_revision`), constraint classifier, and pending-decision guard. Its SHA-256 request fingerprint is a retry-consistency value, not a credential or new secret. No schema migration is added or required.

#### A1 Manual Add contract (explicit placement)

`POST /api/plans/{plan_id}/items` and `POST /api/plans/{plan_id}/direct-edits` (`action: "add"`) both accept explicit placement on any date inside the Trip date window — supporting an empty day, before the first activity, between activities, or after the last activity. `after_item_id` and `before_item_id` are removed (`extra="forbid"` rejects them with `422`).

Request (`POST /api/plans/{plan_id}/items`):

```http
POST /api/plans/{plan_id}/items
Idempotency-Key: ui-generated-unique-request-key
X-Expected-Plan-Revision: 7
Content-Type: application/json
```

```json
{
  "title": "Tokyo Tower",
  "day_date": "2026-12-15",
  "start_hour": 10.5,
  "duration_min": 90
}
```

- `title` (required, non-blank, `1..300` chars), `day_date` (required ISO date within the Trip date window; canonical `day_index` is `(day_date - trip.preferred_start_date).days + 1`), `start_hour` (required float, `0 <= start_hour < 24`), `duration_min` (optional int, default `30`, `1..1440`; `start_hour + duration_min / 60 <= 24`).
- Created item sets `place = title`, `price_per_person = null`, `tags = []`, `dietary_tags = []`, `is_meal = false`, `lat = null`, `lng = null`, `photo_url = null`, `source = "manual"`, `settledness = "loose"`.
- Checked against hard constraints (`time_window`, `date_range`, `budget_ceiling`) and final-state non-overlap (`touching` endpoints such as `11.5` after `10.0 + 90m` are allowed; overlap returns `409 schedule_conflict`).
- Response (`200 OK`, header `X-Plan-Revision: 8`):

```json
{
  "plan_id": "plan_id",
  "plan_revision": 8,
  "items": [
    {
      "id": "new_item_id",
      "day_index": 2,
      "day_date": "2026-12-15",
      "start_hour": 10.5,
      "duration_min": 90,
      "title": "Tokyo Tower",
      "local_title": null,
      "place": "Tokyo Tower",
      "price_per_person": null,
      "source": "manual",
      "settledness": "loose",
      "tags": [],
      "is_meal": false,
      "meal_type": null,
      "coords": null,
      "photoUrl": null
    }
  ],
  "deleted_item_ids": []
}
```

Empty-day response behavior on `GET /api/trips/{trip_id}/plans/current`:

```json
{
  "plan_id": "plan_id",
  "plan_revision": 8,
  "days": [
    { "day_index": 1, "day_date": "2026-12-14", "items": [] },
    { "day_index": 2, "day_date": "2026-12-15", "items": [ /* ... */ ] },
    { "day_index": 3, "day_date": "2026-12-16", "items": [] }
  ]
}
```

#### A1 replacement metadata, omission/null, batch, and budget semantics

Normalization happens once in `direct_edits._normalize_update_patch` before constraint classification, projected budget calculation, and persistence, so all three operate on the exact same final values.

- **Material replacement vs. ordinary update:** a patch is a material replacement if and only if `title` or `place` differs from the item's current normalized text (case/whitespace insensitive). Sending identical `title`/`place` is ignored and cannot destroy metadata or advance `plan_revision` on a no-op.
- **Ordinary update (no `title`/`place` change):** omitted fields are preserved (`local_title`, `price_per_person`, `photo_url`, `lat`, `lng`, `tags`, `dietary_tags`, `is_meal`, `source` stay intact). Explicit `null` clears only the clearable fields: `local_title`, `price_per_person`, `photo_url`, and paired `lat`+`lng`. Sending only one of `lat`/`lng` (including clearing only one) returns `422 invalid_direct_edit`.
- **Material replacement (`title` or `place` changed):**
  - Preserves item `id`, `day_date`, `start_hour`, `duration_min`, and `is_meal` (slot/meal intent) unless schedule fields are explicitly changed in the same patch.
  - Rebuilds all place facts from the patch (so omitted and explicit `null` both clear stale values to `null` / `[]` rather than inheriting the old venue's facts):
    - `price_per_person`: uses supplied nonnegative value; otherwise `null` (never `0` and never the old venue's price).
    - `local_title`: uses supplied value; otherwise `null`.
    - `lat`/`lng` and `photo_url`: uses supplied values (paired `lat`/`lng`), else falls back only to an **exact normalized title match** in the curated Chicago POI library for Chicago trips (never fuzzy substring or neighborhood/area fallback), else `null`. Explicit `null` clears them even if a curated POI exists.
    - `tags`: uses supplied list if present (including `[]`), else exact curated Chicago POI tags when available, else `[]`.
    - `dietary_tags`: replaces with exact curated Chicago POI `diet` when available, else `[]` — never inherits the old venue's dietary suitability. Because `is_meal` stays `true` for a meal slot, replacing a meal with an unverified venue when a member has a required `dietary` constraint safely blocks with `409 hard_constraint` rather than inventing dietary suitability.
    - `place`: uses supplied `place`, else exact curated POI area, else the new `title` (never retains the old venue's address on a title-only replacement).
    - `source`: set to `"not_verified"` so unverified or client-supplied replacement facts never claim `"verified"` provenance.
- **Budget evaluation:** `_projected_trip_total` computes `(known_sum, total_is_complete)` across all surviving active items using normalized post-edit prices.
  - If `known_sum` (sum of known nonnegative prices) already exceeds a required `budget_ceiling`, the edit is rejected (`409 hard_constraint`) even when other items have unknown (`null`) prices.
  - If any surviving item has an unknown price (`total_is_complete == False`, e.g., Manual Add or replacement with unknown price), `Plan.estimated_total_per_person` is persisted as `null` whenever the command affects price knowledge — never `0` and never a partial sum presented as a validated full total.
- **Batch scheduling and constraints:** multi-item `update`/`add`/`delete` batches preflight pending-decision, protected-item, and hard-constraint checks against normalized final values, then check non-overlap once over the final active itinerary. Two ordinary items can exchange times and three can rotate times even when request-order intermediate states overlap; any final overlap returns `409 schedule_conflict` and rolls back every operation. Persisted `date_range` JSON is parsed to `date` before classification; `avoid_tag` is checked against final `tags`.
- **Known remaining limitations:**
  - `walk_limit`: no route-distance calculator is added; direct edits pass `day_walk_km_after=None` rather than a fake `0.0`, so required `walk_limit` evaluation remains **UNKNOWN/DEFERRED** until a trusted per-day route distance exists.
  - `dietary` on non-curated replacements: `DirectItemPatch` does not accept client-asserted `dietary_tags`, so replacing a meal with a non-curated venue cannot prove compliance with a required `dietary` constraint and fails closed (`409 hard_constraint`).
  - Trips without `preferred_start_date`/`preferred_end_date`: `_plan_out` cannot synthesize empty calendar days without a date window, and Manual Add only accepts dates that already have items (or any date when the plan has zero items).

#### Error contract

| Status | `detail` shape | Meaning |
| --- | --- | --- |
| `401` / `403` | standard auth error | Missing/revoked session or non-member. |
| `404` | `"Plan or Plan item not found"` | Plan or item missing, or outside the caller's active Trip scope. |
| `428` | `"Direct edits require Idempotency-Key"` / `"Direct edits require X-Expected-Plan-Revision"` | Required A1 header missing. |
| `422` | `{"code": "invalid_direct_edit", "message": "..."}` (or FastAPI validation list for malformed schema/extra fields) | Invalid date/window, hour/duration, past-midnight end, blank title/place, half coordinate pair, or unsupported/legacy fields (`after_item_id`/`before_item_id`). |
| `409` | `{"code": "stale_plan_revision", "current_plan_revision": <int>}` | `X-Expected-Plan-Revision` does not match current `Plan.revision`. |
| `409` | `{"code": "idempotency_key_conflict"}` | Same `Idempotency-Key` reused with a different payload/revision or expired record. |
| `409` | `{"code": "schedule_conflict", "message": "..."}` | Final active itinerary has overlapping stops on the same day. |
| `409` | `{"code": "hard_constraint", "message": "..."}` | Violates a member's `required` constraint (privacy-safe message only). |
| `409` | `{"code": "protected_item", "message": "..."}` | Item is `booked` or `settled` (not directly editable in A1). |
| `409` | `{"code": "pending_decision", "message": "..."}` | Item has an open `DecisionRound` or `ChangeProposal`. |

#### Frontend handoff

Use the existing session runtime for bearer and Trip identity headers; the frontend adds only `Idempotency-Key` and `X-Expected-Plan-Revision`.

```http
POST /api/plans/{plan_id}/direct-edits
Idempotency-Key: ui-generated-unique-request-key
X-Expected-Plan-Revision: 7
Content-Type: application/json
```

```json
{
  "operations": [
    {
      "action": "update",
      "item_id": "plan_item_id",
      "patch": {
        "start_hour": 11.5,
        "duration_min": 120,
        "day_date": "2026-08-16"
      }
    },
    {
      "action": "update",
      "item_id": "another_plan_item_id",
      "patch": {
        "title": "Field Museum",
        "place": "Museum Campus"
      }
    }
  ]
}
```

The accepted operations in `/direct-edits` are:

| Action | Required fields | Effect |
| --- | --- | --- |
| `update` | `item_id`, nonempty `patch` | Ordinary time/date/duration/price/tag/coords update, or material `title`/`place` replacement (rebuilds place metadata server-side). |
| `add` | `title`, `day_date`, `start_hour`; optional `duration_min` (default `30`) | Insert a manual activity at an explicit date/time slot (empty day, start, middle, or end of day). |
| `delete` | `item_id` | Remove an ordinary editable item. |

A direct-edit success payload is a mutation acknowledgement, not a replacement Current Plan snapshot. An idempotency replay intentionally returns its original `plan_revision`, which can be older than a later AI or Booking write. Do not replace `days` from that response. Refresh `GET /api/trips/{trip_id}/plans/current` after a successful mutation and discard any late response whose revision is older than the retained revision. Legacy AI notice applies (`POST /api/plans/items/{item_id}/changes`) and Booking state changes (`PATCH /api/plans/items/{item_id}/booking`) remain header-free for compatibility, but advance `Plan.revision` on actual state change so a stale direct edit receives `409 stale_plan_revision`.

**Required Frontend Section integration updates (for PR #77 on top of PR #76): COMPLETE** on the joint integration head below. Manual Add sends `{ title, day_date, start_hour, duration_min }` only; empty days and all four Add positions use that one explicit-placement API; replacement metadata is rendered from refreshed Current Plan; PR #77 includes accepted backend `e914fec` via a normal merge.

#### Backend full regression root cause and fixes

Comparing Backend CI (`runs/48387290773`) and Frontend-stack CI (`runs/48402495128`) showed the exact same 60 failures (`1426 passed, 60 failed`):

1. **Test fixture pollution (57 of 60 failures):** `backend/tests/test_direct_plan_edits.py` committed Trips, Users, memberships, PlanItems, PlanChanges, constraints, DecisionRounds, and MutationIdempotency rows through independent PostgreSQL sessions without cleanup, contaminating subsequent tests on the session-scoped test database (causing observed +12 ledger row and +51 PlanItem count drifts). Fixed by adding a FK-walking disposable root-purge helper (`snapshot_root_ids` / `purge_roots_created_since`) in `backend/tests/_db_test_harness.py` and an `autouse=True` cleanup fixture in `backend/tests/test_direct_plan_edits.py` that removes only rows created by each test even on failure.
2. **Obsolete B2C Manual Add string assertions (2 of 60 failures):** `test_durable_idempotency_kernel.py::test_b2c_manual_item_integration_is_explicitly_feature_off_by_default` and `test_transaction_kernel.py::test_kernel_has_no_default_on_public_route_activation` asserted the literal line `if _b2c_manual_item_gate_enabled()` in `main.py`, which A1 intentionally replaced with `direct_edits.execute_direct_edits`. Updated both tests to verify that `add_plan_item` delegates to `direct_edits.execute_direct_edits`, does not invoke `_protected_manual_plan_item_add` / `PlanTransactionKernel`, and keeps the B2C gate default-off.
3. **Intentional A1 contract updates (3 tests):**
   - `test_protected_booking_writer.py::test_booking_feature_off_retains_legacy_route_without_protocol_headers`: updated to assert `Plan.revision == 1` (A1's intentional legacy-booking revision bump) and `MutationIdempotency` count `== 0` (preserving the safety check that feature-off booking stays header-free and off the B2C ledger).
   - `test_protected_manual_plan_item.py` (4 HTTP tests): updated request payloads from `after_item_id`/`before_item_id` to explicit `day_date`/`start_hour`/`duration_min`.
   - `test_trips.py` (2 `_plan_out` tests): updated assertions to reflect that empty dates inside `[preferred_start_date, preferred_end_date]` now remain present with `"items": []`.

#### A1 evidence and remaining scope

| Evidence | Status |
| --- | --- |
| Direct edits, explicit Manual Add (empty day, before/between/after, invalid placement, overlap, hard constraints, Option C trigger/audit, auth/headers/replay/stale `409`), empty-day preservation after last-stop delete, replacement metadata clearing/provenance/curated POI/budget/dietary semantics, concurrent PostgreSQL writers, and legacy AI/Booking revision advances | **EXECUTED-PASS** — 45 tests in `backend/tests/test_direct_plan_edits.py` on disposable local PostgreSQL. |
| Focused cross-module isolation & contract verification (`test_direct_plan_edits.py`, `test_protected_booking_writer.py`, `test_protected_manual_plan_item.py`, `test_durable_idempotency_kernel.py`, `test_transaction_kernel.py`, `test_trips.py`) | **EXECUTED-PASS** — 188 passed in 58.65s on disposable local PostgreSQL. |
| Full Backend Legacy Regression (CI command) | **EXECUTED-PASS** — verified locally (see commit/PR CI status; local Windows env notes: 13 Alembic tests require a `%`-free `TEST_DATABASE_URL` password for ConfigParser interpolation and 1 Gate M sha256 pin expects Linux LF checkout; verified cleanly in GitHub Actions Linux CI). |
| Browser interaction, AI provider behavior, AWS/live database/deployment verification | Joint browser/API against local Vite + local Backend + disposable PostgreSQL is **EXECUTED-PASS** on PR #77 (see the joint evidence table). AI provider, AWS, live database, and deployment remain **NOT RUN**. |
| A2 item approvals/consensus protection, Organizer protected override, direct booking writer migration, legacy AI/decision writer cutover, and SSE | **DEFERRED** to their assigned scopes. |

**A1 backend contract completion: COMPLETE on PR #76 at `e914fec`.** Frontend canvas F01–F13 and Recovery Closure were accepted on PR #77 at `03a182b`. Joint frontend integration of those two accepted heads is recorded below. Ordinary direct edits go through `POST /api/plans/{plan_id}/direct-edits`. The existing assistant flow remains the path for conversational changes and is not used for canvas drags, time entry, replace, remove, or manual add.

#### A1 frontend canvas — `codex/a1-frontend-canvas`

Recorded 2026-12-09. Draft PR [#77](https://github.com/shnnzdx/Cadensy/pull/77), stacked on backend draft [#76](https://github.com/shnnzdx/Cadensy/pull/76). Earlier canvas work through Recovery Closure was based on backend `a50acaac93dfd9691654148b5ec73d3995d02cb8`. The accepted backend head is now `e914fecd6a4801c45f54e4cd117958fe03f09b92`. The design record was read from `origin/main` (`fd72ba8`, PR #75). This frontend change does not modify backend source or tests.

The Plan page keeps the day accordion and the map. Each expanded day is its own scroll canvas. Time and activity are separate hit targets. Dragging uses pointer events (no new drag library): time moves in 15-minute steps, an activity dropped on another activity is one atomic swap, and a combined selection moves as one batch. A combined cross-day move keeps the clock time. The ellipsis menu is gone. Discuss, Ask Cadensy, Replace, Book, Remove, Add stop, date, and duration are visible on the block. Replace place uses the existing place search and then a direct-edit update, not the assistant. Manual Add still calls `POST /api/plans/{plan_id}/items` and now sends `Idempotency-Key` and `X-Expected-Plan-Revision`. Success responses are acknowledgements: the client refreshes the Current Plan and will not apply an older `plan_revision`, including an idempotent replay. A 409 `stale_plan_revision` refreshes the plan, keeps the intent, and requires an explicit Reapply with a new key.

**Targeted review fixes (PR #77, 2026-12-09).** Independent static review of `2f3870b` requested changes. Architecture kept: `PlanFeature.jsx`, `ItineraryCanvas.jsx`, `usePlanInteractionRuntime.js`, `useItineraryCanvas.js`, `directEditContract.js`, `TripAppState.jsx`. No backend source change, no brand restyle, no A2/SSE.

- F01: `pointercancel`, `lostpointercapture`, Escape, and unmount cancel the gesture. They do not submit.
- F02: a drag freezes trip/plan/revision, source items, and selection. Preview and submit use that snapshot. A poll that advances revision during the drag keeps the original operations and asks for Review / Reapply instead of rewriting the intent. A trip or plan switch discards the old gesture.
- F03: acknowledgement revision is not the applied snapshot revision. Direct edits use the applied Current Plan revision. ACK success with a failed GET is a refresh problem, not an unknown write. Writes stay blocked until the snapshot catches up. 409 still keeps the draft if refresh fails. Responses from another trip/plan are ignored.
- F04: each logical attempt stores Idempotency-Key, expected revision, exact payload, and trip/plan identity for direct edits, Manual Add, and Replace. Unknown network retries reuse that attempt. A second in-flight attempt is rejected instead of overwriting the first.
- F05: a multi-item move is all-or-nothing. An out-of-range hour or missing selected member rejects the whole drop. The client does not split past the backend 20-operation batch limit.
- F06: Replace popover and Replace panel share `replacementPatch`. A known `price_per_person` is sent; an unknown price is omitted, never coerced to 0.
- F07: Day identity is `day.dayDate` from `GET` `day_date`. The canvas does not infer the date from `day.items[0]`.
- F08: time-only drag writes `start_hour` only. Activity drag is a swap. Combined drag can change day and time together. Drop labels keep those meanings.

**Final frontend correctness pass (PR #77, 2026-12-09).** Architecture kept. No canvas rebuild, no backend source change, no A2/SSE.

- F10: `retry()` no longer calls a missing `refreshPlan`. Current Plan refresh is a public `TripAppState` entry. ACK then failed GET shows **Refresh itinerary**, performs GET only, and does not POST the same mutation. A failed refresh keeps the recovery action. A successful refresh clears pending synchronization and recovery feedback.
- F11: Review keeps the original operations and shows a short summary. Discard clears the intent. Reapply needs Review, a successful latest GET, and a Confirm step. Reapply is a new mutation with a new idempotency key and the live applied revision. It does not run against a failed GET or overwrite an unresolved write.
- F12: unresolved writes stay in `TripAppState` (`pendingA1Write`) for the current workspace lifecycle: payload, idempotency key, expected revision, and trip/plan identity. Closing Manual Add or Replace does not drop that attempt. A different editing entry cannot overwrite it. Unknown outcome stays retryable; ACK awaiting refresh is refresh-only.
- F13: trip or plan switch clears conflict, attempt, feedback, selection, Replace/Remove/Add, and pending acknowledgement. `appliedSnapshotEpoch` keeps an acknowledgement floor only for the same trip and plan. A new plan at revision 1 is not blocked by another plan's acknowledged revision 15.

**Recovery-path closure (PR #77, 2026-12-09).** Architecture kept. No canvas rebuild, no backend source change, no A2/SSE, no visual redesign. Implementation stopped after this pass; return to Frontend Section for final acceptance. Human Owner coordinates the subsequent Backend handoff.

- Terminal retry: unknown mutations reuse the shared write-result path. A definitive backend rejection marks the local attempt done, clears `pendingA1Write`, and unblocks a new logical submission. Stale 409 keeps the original operations and restores Review / Reapply. Other business rejections do not leave the canvas blocked. Manual Add and Replace local attempts settle when the global pending write is no longer unknown.
- Review revision: Review captures `reviewedRevision` from the applied snapshot. Reapply submits that revision, not a later polled revision. If polling advances the snapshot after Review, the conflict returns to unreviewed and Confirm refuses. The user must Review again.

**Historical frontend limitation (resolved on backend `e914fec`).** Canvas work through `03a182b` could only add between two existing stops because Manual Add still required `after_item_id`/`before_item_id` and a legal 30-minute gap. That contract is superseded by explicit placement, empty-day preservation, and server-owned replacement metadata. The previous 60 Backend Legacy failures on `a50acaa` / frontend `03a182b` (CI runs 348 and 349) were fixture and contract issues; backend CI run [48413590085](https://github.com/shnnzdx/Cadensy/actions/runs/48413590085) on `e914fec` is **1508 passed, 0 failed, 10 warnings**, all 7 checks green.

**CI on accepted frontend Recovery Closure (`03a182b`).** Push ran Frontend — Regression and Builds **SUCCESS**. Backend Legacy Full Regression **FAILURE** (60 failed, 1426 passed, 10 warnings) matched backend `a50acaa` at that time. That failure is historical, not the current backend baseline.

#### A1 joint frontend integration — PR #77 on backend `e914fec`

Recorded 2026-12-09. Integration method: normal merge of accepted backend `e914fecd6a4801c45f54e4cd117958fe03f09b92` into existing `codex/a1-frontend-canvas` (merge `6304b0a`), then frontend contract adaptation. Previous accepted frontend head: `03a182b3444691161e4bb41e1909237ef890004d`. Integrated frontend SHA: `77312bf4b951f819ecd9c08ce2667f83ff157dca`. Draft PR [#77](https://github.com/shnnzdx/Cadensy/pull/77) is preserved and remains stacked on [#76](https://github.com/shnnzdx/Cadensy/pull/76). No backend source or backend tests were changed. No A2, SSE, or overall visual redesign.

- **Manual Add** uses explicit placement only: `{ title, day_date, start_hour, duration_min }`. `after_item_id` / `before_item_id` are not sent. Both `Idempotency-Key` and `X-Expected-Plan-Revision` are required. Clock-string form values (`10:00`) parse through `hourFromTimeInput` before the payload is built. Default duration is 30 minutes. The clicked Day's server `day_date` seeds the dialog. Suggestions are editable, not a second constraint engine.
- **Four Add positions** share one dialog and one `addPlanItem` path: empty Day, before first, between, after last. Visible Add stop entry points remain on the Day canvas.
- **Empty Days** render from GET `days[]` with `items: []`. Day identity is `day.day_date`. Empty Days stay expandable, keep an Add stop action, accept a date-control move, and remain after the last activity is deleted. No synthetic activity is created.
- **Replacement metadata** still omits unavailable facts in `replacementPatch`. The UI displays the refreshed Current Plan: unknown price is not coerced to 0/Free; `itemMapCoords` rejects `null`/`''` before `Number()` so missing coordinates do not become `[0,0]`; obsolete photos and local titles are not retained; `source: "not_verified"` is shown as returned. A schedule-only duration edit preserves coordinates, source, title, and place.
- **Recovery** reuses the accepted attempt: same-key retry of Manual Add preserves title/date/time/duration. A definitive stale 409 does not auto-retry with a newer revision; entered values remain so the user can submit a new attempt.

| Evidence | Status |
| --- | --- |
| Organizer time edit on local PostgreSQL (`Riverwalk` 9.0 → 9.5, revision 0 → 1, then 8.5, revision 2) | **EXECUTED-PASS** |
| Participant time edit (`Navy Pier` → 16.75, revision 8) after joining the same trip | **EXECUTED-PASS** |
| Idempotent replay of that first key returned revision 1 while the current plan stayed at revision 2 and hour 8.5 | **EXECUTED-PASS** |
| Atomic swap of `Riverwalk` and `Art Institute` in one request, revision 3 | **EXECUTED-PASS** |
| Cross-day move of `Giordano` onto 2026-08-16 at 18:00, revision 4 | **EXECUTED-PASS** |
| Manual Add without the two headers returns 428; the same add with both headers returns 200 revision 5; repeating that key leaves one `Cafe stop` | **EXECUTED-PASS** |
| Stale expected revision returns 409 `stale_plan_revision` with `current_plan_revision` | **EXECUTED-PASS** |
| Overlapping time returns 409 `schedule_conflict` and does not advance revision | **EXECUTED-PASS** |
| Booked item returns 409 `protected_item` (`This touches a confirmed booking`) and does not advance revision | **EXECUTED-PASS** |
| Snapshot guard unit tests: older revision, other trip, and a late request sequence are discarded; replay classification does not advance | **EXECUTED-PASS** — prior `frontend/tests/direct-edit-contract.test.mjs` plus plan characterization, preview, approval, and PR-06B.5 |
| Review-fix contract tests: pointercancel/Esc do not write; frozen gesture vs poll; ACK without snapshot blocks writes; Manual Add/Replace retry identity; all-or-nothing batch; replacement price; trip switch abandons old gesture | **EXECUTED-PASS** — recorded with the F01–F09 review-fix commit |
| F10–F13 contract tests: refresh-only recovery; unknown write isolation; Review/Discard/Reapply gates; acknowledgement floor scoped to plan identity; trip and same-trip plan workspace reset | **EXECUTED-PASS** — recorded on head `628540d` (28 passed) |
| Recovery-path contract tests: retry rejection settles local attempts and unblocks a new edit; stale retry restores Review operations; polling after Review cannot replace `reviewedRevision`; canvas retry reuses `applyWriteResult` / `submitOperations`; Reapply uses `reapplyExpectedRevision` | **EXECUTED-PASS** — `node --test frontend/tests/direct-edit-contract.test.mjs frontend/tests/canvas-gesture-contract.test.mjs` (31 passed) |
| Browser, local API, headless Chrome: separate time and activity targets, no ellipsis, visible actions, Day 1 wheel scrolls only that day, wheel at the bottom does not chain, a non-overflowing day does not chain when the pointer is inside it, time drag to 7:45 AM saved, illegal swap shows `This time already has another plan` and leaves the times, legal swap of Cultural Center and Cloud Gate saves (14.25 ↔ 15.50), marquee selects, Esc clears | **EXECUTED-PASS** — screenshots and recordings under the agent artifact store |
| Browser combined/cross-day drag, multi-select, cancelled drag, poll during drag, trip switch, day scroll (review F09) | **EXECUTED-PASS** — headless Chrome against local Vite + PostgreSQL. Combined Cafe stop preview `Move to Day 2 · 11:45 AM` then POST `day_date: 2026-08-16` at frozen revision 8, Saved. Esc and pointercancel produced no POST. Time+activity multi-select = 2. Poll during Millennium Park drag showed Review/Reapply and did not POST the bumped revision. Hash trip-switch during Navy Pier drag posted nothing. Day 1 wheel scrolled the day (0→220) and left `window.scrollY` unchanged. Marquee overlay appeared; a connector-started box selected 1 block in that pass. Screenshots under `/opt/cursor/artifacts/f09-*` |
| F10–F13 browser/API (headless Chrome, local Vite + PostgreSQL) | **EXECUTED-PASS** — Riverwalk duration POST then failed Current Plan GET showed `Refresh itinerary` (not Retry). Failed refresh kept the button and posted nothing. Successful refresh was GET only and cleared recovery. Stale 409 + failed GET kept Review/operations (`90 min`); Reapply stayed disabled; Discard cleared the intent. Unknown Manual Add survived close/reopen (`Retry Cafe` / Retry same add). Unknown Replace survived close/reopen. A second entry was blocked with `Finish or retry the current edit first.` Trip switch leaked no conflict or retry. Screenshots `/opt/cursor/artifacts/f11-review.png`, `f12-add-restore.png`, `f12-replace-restore.png`, `f13-trip-switch.png`; recording `f10-f13.webm`. |
| Full frontend `npm test` | **EXECUTED-PASS** — vinext build + `frontend/tests/*.test.mjs`, 244 passed locally on the recovery-path closure (241 on the F10–F13 pass at `628540d`). Joint integration re-ran the same command: **246 passed, 0 failed**. Acceptance closure re-ran it: **247 passed, 0 failed**. Backend legacy regression at that time failed on `a50acaa` (`60 failed, 1426 passed`); that historical failure is resolved on `e914fec`. |
| `cd frontend && npm run build:trip-preview` | **EXECUTED-PASS** — recovery-path closure rebuilt `frontend/public/trip-app/assets/index-CsU7hpf_.js`. Joint integration rebuilt `frontend/public/trip-app/assets/index-B2TSyYaZ.js` (`syncedAt` 2026-12-09T22:14:32Z). Acceptance closure rebuilt `frontend/public/trip-app/assets/index-DWjXJ8R7.js` (`syncedAt` 2026-12-09T22:30:32Z). |
| Explicit-placement contract tests (four Add positions, clock-string body, retry identity, null coords/price, empty-day date identity, schedule-only patch) | **EXECUTED-PASS** — included in `frontend/tests/direct-edit-contract.test.mjs` (part of the 246-pass frontend suite on `77312bf`; 247 on the acceptance-closure head). |
| Joint browser/API against real local Backend (headless Chrome, Vite `:5173`, uvicorn `:8000`, PostgreSQL `tripsync`) | **EXECUTED-PASS** — 54/54 checks. Empty Day / before-first / between / after-last Manual Add used `{ title, day_date, start_hour, duration_min }` with both headers and no adjacent-item fields. Empty Day `2026-08-17` remained after deleting its last activity. Time drag posted `start_hour` 9.5. Activity swap was one atomic batch (Cloud Gate ↔ Cultural Center). Date control moved Cafe stop onto the empty Day. Independent Day scrolling worked. Field Museum duration 90→120 preserved coords/source/place. Replacement of Art Institute with `ZZZ Unverified Kiosk XYZ` cleared price, coords, photo, and local title (`source: not_verified`); the activity remained; itinerary did not show `$0`/`Free`. Booked Riverwalk time edit returned `This touches a confirmed booking` and did not mutate. Overlap add returned 409 `This time already has another plan`. Hard-constraint add returned 409 `This breaks a required constraint`. Same-key Manual Add retry preserved date/time/duration and created one Retry Park. Stale intercepted 409 retained title/time and did not auto-retry. Screenshots `/opt/cursor/artifacts/joint-01-load.png` … `joint-06-final.png`; recording `joint-a1.webm`. |
| Joint integrated CI on tip `ffc351a` (includes code SHA `77312bf`) | **EXECUTED-PASS** — GitHub Actions [run 48418220492](https://github.com/shnnzdx/Cadensy/actions/runs/48418220492): all 7 checks succeeded. Classify ran as a code change (jobs not skipped). Frontend — Regression and Builds **success**. Backend — Legacy Full Regression **success** (no longer the historical 60 failures). Documentation, Migration Runner Image Proof, Production Pydantic Image Proof, and Pydantic AI Isolated Fake Compatibility **success**. |
| A2 approval, organizer override, SSE, presence | **DEFERRED** |

**A1 merge readiness (joint).** Frontend Section accepted the joint integration. The small acceptance-closure items below are complete. The pair is **not** merged or deployed. Human Owner retains authorization over merge, production deployment, AWS, spend, production migrations, and destructive data operations. No further independent frontend development is required.

#### A1 final acceptance closure — PR #77

Recorded 2026-12-09. Frontend Section accepted the joint integration at reviewed head `ac64ce476189d6e9b76f8c72ea553c34b218a27d` (prior code-validated SHA `ffc351a76f6b94059952245b2f0d358a91df7742`). Acceptance-closure code SHA: `c4d549037ed8b77a1f387aa976deaaa2c7a657c7`. This pass completed only the remaining small items. F01–F13, Recovery Closure, and overall frontend development were not reopened. Backend source and backend tests were not modified. No A2, SSE, visual redesign, or new dependencies.

- **Empty Manual Add start time.** `manualAddRequestBody()` no longer falls through a blank string to `canonicalHour` / `Number('')`. Trimmed-empty and missing `startHour` return `null` (no mutation payload). Explicit `'00:00'` and numeric `0` still produce `start_hour: 0`. Clock-string form values still use `hourFromTimeInput`; numeric retry hours still use `canonicalHour`.
- **Combined Time+Activity drag onto an empty Day.** Date-control movement from the joint pass was not reused as a substitute. Time+Activity selected, then dragged into empty Day 3. Preview: `Cafe stop Move to Day 3 · 11:45 AM`. One atomic `POST /api/plans/{id}/direct-edits` with `patch: { day_date: "2026-08-17" }` and no `start_hour`. Current Plan placed Cafe stop on `2026-08-17` at `11.75`.
- **Replacement marker removal.** Millennium Park had coordinates `[41.8826, -87.6226]` and **9** visible Leaflet markers before replacement. Replacement with `ZZZ Unverified Kiosk XYZ` (`coords: null`, `source: not_verified`) reduced the marker count to **8**. The activity remained in the itinerary. The map pane transform did not pan onto the old coordinates. This is not a 0-to-0 count.
- **Constraint API HTTP 500 after activity deletion — CLOSED.** Backend commit `676df2f5d71daf24af64ea338c0c814c3deee1d1` changes `scan_conflicts` to exclude historical `settledness='removed'` activities. It adds focused coverage for constraint create/update after a direct deletion and trip-level constraint creation after every activity is removed. The backend CI [run 48423089074](https://github.com/shnnzdx/Cadensy/actions/runs/48423089074) completed successfully. The same backend head is merged into the Frontend PR #77 handoff at `de5d401a97cca4dbe32597048a1d03dce0c5eafe`; combined CI [run 48424413287](https://github.com/shnnzdx/Cadensy/actions/runs/48424413287) passed all six executed checks plus documentation validation.

| Evidence | Status |
| --- | --- |
| Focused empty-time contract test (`blank Manual Add start time does not become midnight`) | **EXECUTED-PASS** — `''`, `'   '`, and missing `startHour` return `null`; `'00:00'` and numeric `0` return `start_hour: 0`. Direct-edit contract suite 28 passed. |
| Full frontend `npm test` | **EXECUTED-PASS** — **247 passed, 0 failed**. |
| `cd frontend && npm run build:trip-preview` | **EXECUTED-PASS** — `frontend/public/trip-app/assets/index-DWjXJ8R7.js` (`syncedAt` 2026-12-09T22:30:32Z). |
| Combined Time+Activity drag onto empty Day 3 (headless Chrome, Vite `:5173`, uvicorn `:8000`, PostgreSQL) | **EXECUTED-PASS** — preview named Day 3 and 11:45 AM; POST 200 with only `day_date: 2026-08-17`; clock 11.75 preserved; Day 3 Current Plan shows Cafe stop. Screenshot `/opt/cursor/artifacts/closure-01-combined-preview.png`, result `/opt/cursor/artifacts/closure-02-combined-result.png`. |
| Replacement marker removal from a nonempty Leaflet set | **EXECUTED-PASS** — 9 markers before, 8 after; GET `coords: null`; `ZZZ Unverified Kiosk XYZ` remains; map transform unchanged. Screenshots `/opt/cursor/artifacts/closure-03-markers-before.png`, `closure-04-markers-after.png`. Recording `closure-a1.webm`. Combined + marker closure suite **16/16**. |
| Acceptance-closure CI on code SHA `c4d5490` | **EXECUTED-PASS** — GitHub Actions [run 48421154811](https://github.com/shnnzdx/Cadensy/actions/runs/48421154811): all 7 checks succeeded. Classify ran as a code change. Frontend — Regression and Builds **success**. Backend — Legacy Full Regression **success**. Documentation, Migration Runner Image Proof, Production Pydantic Image Proof, and Pydantic AI Isolated Fake Compatibility **success**. |
| Constraint API HTTP 500 after deletion | **CLOSED / EXECUTED-PASS** — backend `676df2f5d71daf24af64ea338c0c814c3deee1d1` excludes removed PlanItems from `scan_conflicts`; two targeted PostgreSQL HTTP regressions pass in Backend CI [run 48423089074](https://github.com/shnnzdx/Cadensy/actions/runs/48423089074), whose 6 executed jobs succeeded and documentation check was skipped. Synced into PR #77 at merge head `de5d401a97cca4dbe32597048a1d03dce0c5eafe`; combined CI [run 48424413287](https://github.com/shnnzdx/Cadensy/actions/runs/48424413287) passed all six executed jobs and documentation validation. |
| A2, SSE, visual redesign, new architecture, new dependencies | **OUT OF SCOPE** |

**Remaining limitations (not A1 blockers).** In-flight Manual Add briefly shows the unknown-retry helper before a settled 409 message replaces it. That helper is non-blocking visual polish and was not redesigned. Stale intercepted 409 still retains entered values and does not auto-retry. The removed-activity Constraint API HTTP 500 is closed by backend `676df2f5d71daf24af64ea338c0c814c3deee1d1`.

Implementation stops after this closure. Return to Human Owner. Do not merge or deploy.

Frozen boundaries kept: `PlanFeature.jsx` remains the public Plan entry, `usePlanInteractionRuntime` coordinates selection and calls `useItineraryCanvas`, `TripAppState` owns the plan, revision, direct-edit submission, and refresh, `TripMap` owns markers, and the assistant flow is not on the direct-edit path. Session and navigation packages were not changed.

### A2 implemented Backend contract — local branch `codex/a2-governed-item-approval`

**Status: local implementation; Frontend A2 consumes this contract on `codex/a2-frontend-collaboration`.** A2 adds one small approval table per activity/member, not a general vote system. `plan_item.content_version` scopes approvals to material item content and `plan_item.consensus_protected_at` makes a formed consensus durable. Migration `a2c1e7d9f204_item_approval_collaboration.py` adds these fields plus `item_approval`, `plan_item_change_request`, and `trip_plan_change_seen`. No production migration, deployment, AWS operation, or data cleanup has occurred.

| Operation | Actual API contract |
| --- | --- |
| Read Current Plan | `GET /api/trips/{trip_id}/plans/current` now includes every active item’s `item_content_version`, `approval: { count, eligible_member_count, threshold, approved_by_me }`, `protection: { protected, reason }`, `permissions: { can_edit, can_approve, can_request_change }`, and truthful `booked`. The server uses eligible current memberships and `floor(n / 2) + 1`; a one-member Trip cannot form group consensus. Frontend must display these server values, never recompute majority/permission locally. |
| Set approval | `PUT /api/plan-items/{item_id}/approval` body `{"approved": true|false, "item_content_version": N}`. Desired state makes retries safe; one current member has at most one approval. `409 stale_item_content_version` returns `current_item_content_version`; `409 approval_locked` rejects withdrawal/addition once consensus is locked. Approval count changes do not represent final-plan approval or an itinerary content edit. The transition that creates protection advances `Plan.revision` so a stale direct edit is rejected. |
| Ordinary / Organizer edit | `POST /api/plans/{plan_id}/direct-edits` remains the authoritative write endpoint and requires `Idempotency-Key` and `X-Expected-Plan-Revision`. A protected item returns `409 protected_item` for a non-Organizer. Organizer edits remain subject to hard constraints, scope and pending-decision checks; a material edit clears only that item’s approvals, increments its content version and releases consensus protection. Actual `booked` protection remains; ordinary deletion of a booked item returns `409 booked_item_delete`. A successful Organizer protected edit appends normal plan history and one anonymous group `UpdateNotice`; no-op, replay and rejected writes do neither. |
| Booking | Existing `PATCH /api/plans/items/{item_id}/booking` remains the only Booking API. Only an Organizer may set or clear Booked; Participant/Guest receive `403`. Both ordinary and protected Booking adapters enforce the same domain rule, preserve their existing Plan revision/idempotency behavior, and reject a removed item rather than restoring it. |
| Compatibility AI / old change route | `POST /api/plans/items/{item_id}/changes` now requires the same two headers and adapts one typed update/delete to `direct_edits` regardless of old B2C/B3 feature-gate values; it no longer creates a new routine Notice/Round/Reopened Round/Confirm. AI may still classify/suggest and initial itinerary generation is unchanged. `POST /api/updates/{notice_id}/object` is frozen (`410`) and cannot create a new legacy decision. Existing persisted legacy decisions retain their settlement paths. |
| Change request | A non-Organizer may `POST /api/plan-items/{item_id}/change-requests` body `{"body":"…"}` (non-blank) only for a protected activity (`409 {"code": "item_not_protected"}` if editable; `403` for Organizer; `404` cross-Trip item). It creates no itinerary change or vote. `GET /api/trips/{trip_id}/change-requests?status=open\|handled` enforces Trip isolation (`403` foreign `trip_id`): **Organizer** receives all matching requests in the Trip; **Participant / Guest** receives **only their own** submitted requests (`requested_by_membership_id == me.id`). Only an Organizer may mark a request handled via `PATCH /api/change-requests/{id}` body `{"handled": true}` (`403` for non-Organizer; `404` cross-Trip request; idempotent on repeat); `handled` records that the request was addressed without implying the itinerary changed. |
| Offline summary | `GET /api/trips/{trip_id}/offline-change-summary` returns `{"initialized": bool, "count": N, "through": ISO8601\|null}` scoped to the caller’s `(trip_id, membership_id)` `TripPlanChangeSeen` row. **First visit (`initialized: false`):** no baseline row exists yet, so `count` is `0` (pre-visit history is never reported as missed offline changes) and `through` is the latest committed `PlanChange.applied_at` in the Trip (or `null` when the Trip has zero `PlanChange` rows). **Subsequent reads (`initialized: true`):** `count` is the number of committed `PlanChange` records after `last_seen_at` (or all committed records if baseline was initialized at `null`), and `through` is the latest unseen record’s `applied_at` (or `null` when `count == 0`). `POST /api/trips/{trip_id}/offline-change-summary/acknowledge` body `{"through": ISO8601\|null}` returns `{"initialized": true, "acknowledged_through": ISO8601\|null}`: `null` establishes an empty-history baseline (and is a no-op once initialized), while a non-null timestamp must match an actual committed `PlanChange.applied_at` in that Trip (`422` otherwise) and advances `last_seen_at` monotonically without swallowing changes committed after `through`. |

#### A2 Change Request & Offline Summary request/response contracts (Tasks 5 & 6)

**1. Change requests (Task 5 — Requester Visibility)**

- `POST /api/plan-items/{item_id}/change-requests` (Participant / Guest on a protected item):
  - Request: `{"body": "Could we shift this by 30 minutes?"}`
  - Response (`200 OK`, same shape returned in list and handle endpoints):
    ```json
    {
      "id": "request_id",
      "plan_item_id": "item_id",
      "body": "Could we shift this by 30 minutes?",
      "status": "open",
      "requested_by": "Alex",
      "created_at": "2026-09-01T10:00:00+00:00",
      "handled_at": null
    }
    ```
- `GET /api/trips/{trip_id}/change-requests?status=open|handled` (default `status=open`):
  - Organizer: returns all matching `PlanItemChangeRequest` objects for `trip_id` ordered by `(created_at, id)`.
  - Participant / Guest: returns only the caller’s own submitted `PlanItemChangeRequest` objects for `trip_id` (`status=open` or `status=handled`), never other members’ requests.
- `PATCH /api/change-requests/{request_id}` (Organizer only; `403` for Participant/Guest, `404` cross-Trip):
  - Request: `{"handled": true}` (`false` returns `422`).
  - Response (`200 OK`): same object with `"status": "handled"` and `"handled_at": ISO8601`. Repeat `{"handled": true}` is idempotent and does not alter `PlanItem` or `Plan.revision`.

**2. First visit & Offline Change Summary (Task 6)**

- **First visit (no `TripPlanChangeSeen` baseline yet):**
  - `GET /api/trips/{trip_id}/offline-change-summary` → `{"initialized": false, "count": 0, "through": "2026-09-01T09:50:00.123456+00:00"}` (or `{"initialized": false, "count": 0, "through": null}` when the Trip has zero `PlanChange` rows).
  - Frontend does **not** show an offline-return banner when `initialized === false`; once the Current Plan has rendered, it establishes the baseline with `POST /api/trips/{trip_id}/offline-change-summary/acknowledge` body `{"through": summary.through}` → `{"initialized": true, "acknowledged_through": summary.through}`.
- **Normal browsing (already on the Plan view):**
  - When polling/refresh renders new plan changes live on screen, Frontend may silently advance the boundary via `POST .../acknowledge` with the displayed `through` timestamp so live-viewed edits are not re-announced later.
- **Leave and re-enter (`initialized === true`):**
  - `GET /api/trips/{trip_id}/offline-change-summary` → `{"initialized": true, "count": 2, "through": "2026-09-01T11:30:00.000000+00:00"}` (or `{"initialized": true, "count": 0, "through": null}` if nothing changed since `last_seen_at`).
  - On user dismissal / read confirmation, Frontend posts `{"through": summary.through}` (passing the exact opaque `through` string from `GET`). Only changes up through `summary.through` are marked seen; any change committed after `summary.through` remains unseen. Duplicate, older, or `null` acknowledgements never move `last_seen_at` backwards.

**Focused closure (2026-12-09, PR #79).** Membership removal now persists a newly reached strict majority inside the existing protected Trip transaction when a Plan exists (and safely no-ops before a Plan is created); that transaction advances `Plan.revision` once. A later join or leave never removes a stored `consensus_protected_at`. Current Plan `can_approve` and the approval API read the same stored protection. Organizer edits of protected items create an anonymous notification naming the activity and safe changed fields (for example, “Time changed”), backed by the same committed `PlanChange`; no private constraint is exposed. The legacy objection entrypoint is frozen (`410`), while retained pending rounds/proposals retain settlement endpoints. Change-request listing now supports requester-only visibility for Participants/Guests while keeping handling Organizer-only, and Offline Summary explicitly distinguishes first-visit baseline initialization (with or without existing `PlanChange` rows) from offline return with monotonic, race-safe acknowledgement.

**Known limits.** Constraint enforcement remains A1’s real-content budget/date/tag checks and its existing schedule conflict validation. No route-distance source exists, so walking-distance is intentionally passed as unknown rather than claiming a measured `0.0 km`. Approval state is REST/polling only; SSE remains Phase B. `settled` and `booked` retain their existing truthful protection meanings; A2 never marks a consensus item as booked. Frontend renders server-owned `can_manage_booking` (not inferred from role), refreshes Current Plan after approval 409 or success, and still refuses to let a replay ACK overwrite a newer Current Plan snapshot.

**Local & CI evidence.** Focused PostgreSQL coverage passes across `test_a2_item_approvals.py` (13 tests covering 2/4 vs 3/4 strict majority, desired-state duplicate retry/withdrawal, single-member rule, stale content version, non-member protection rejection, Organizer reset/anonymous notice, booked retention/delete rejection, requester-only vs Organizer change-request visibility and Trip isolation, first-visit baseline with and without existing `PlanChange` rows, normal browsing boundary advance, offline return partial-ack non-swallowing, monotonic duplicate-safe acknowledgement, V2 old-route adapter, frozen Notice objection, and two-session last-approval/direct-edit race), plus `test_pr01b_guest_credentials.py`, `test_b2e_unified_writers.py`, `test_upsert_fixed_accounts.py`, `test_protected_booking_writer.py`, `test_protected_change_proposal_writer.py`, `test_protected_notice_objection_writer.py`, and `test_trips.py` (**163 passed, 0 failed** locally). The legacy migration chain cannot produce offline static SQL because pre-A2 revision `c2a4b6d8e0f1` executes a database preflight under `--sql`; actual disposable-PostgreSQL upgrade/downgrade/re-upgrade plus `alembic check` pass.

### A2 implemented Frontend — branch `codex/a2-frontend-collaboration`

**Status: A2 final integration on stacked draft PR [#80](https://github.com/shnnzdx/Cadensy/pull/80); not merged, not deployed.** Frontend Section accepted the architecture and F01–F08 core. This increment closes F06 Apply result-order, non-destructively merges Backend PR #79 head `eb3d7c3144706ac10bbfb9b3ddc09b1ddfb1d53b` (ancestor of the integrated frontend head), and runs four-member browser/API acceptance. PR #79 had no review comments naming a different SHA; that head remains the independently inspected green Backend revision (Legacy Full Regression 1525 passed, CI 7/7). The frontend consumes server `approval`, `protection`, `permissions` (including `can_manage_booking`), `item_content_version`, and `booked`. It does not recompute strict majority or invent group consensus for a solo trip. `plan_revision`, `item_content_version`, and Option C `itinerary_revision` stay separate. Equal-revision Current Plan snapshots still apply, so approval-count polling is not dropped.

**Final contract adaptations (only where the adapter differed).** Immediate Apply now uses `classifyAssistantApplyResult` so a rejected mutation plus failed GET cannot show “The suggestion was saved.” `submitChange` sets `applied` only for `refresh === 'applied'`. Change-request 409 `item_not_protected` uses `interpretChangeRequestError` instead of the legacy vote/written-reason toast. No other adapter change was required: approval desired-state + `item_content_version`, `approval_locked` / stale content version, organizer-only booking via server `can_manage_booking`, requester-visible Open/Handled lists, offline `initialized`/`count`/`through` including `null`, `booked_item_delete`, frozen `410` objection, and Direct Editing headers on the compatibility `/changes` route already matched the Backend contract. A1 Canvas behavior was not reopened.

| Fix | Actual frontend behavior |
| --- | --- |
| A2-F01 Approval lifecycle | `ActivityApprovalControl` clears completed attempts on success or definitive rejection. Approve → refresh → withdraw works on the same mounted control. Unknown PUT keeps the original desired state and `item_content_version` and offers Retry. Confirmed PUT with failed GET is refresh-only, not a second PUT. Stale/locked 409 refresh Current Plan and do not auto-approve a new content version. Concurrent submits are blocked by pending state plus the existing desired-state inflight map. |
| A2-F02 Offline summary | Server `initialized` is the authority. First visit (`initialized: false`) never shows a return banner; after Current Plan is presented the client POSTs the exact server `through`, including `null`. `initialized: true` and `count > 0` on first visible read shows `N changes while you were away`. Active browsing silently acknowledges only after summary GET then a presented Current Plan. A displayed through A is never replaced by B. The `cadensy:plan-visit` localStorage mechanism is removed. |
| A2-F03 Change requests | `GET /change-requests` is no longer Organizer-only. Organizer sees all matching requests and may mark handled. Participant/Guest see only their own rows, without Mark handled. Successful POST refreshes the list via `changeRequestEpoch`; Updates polling uses `collaborationSeq`. Open/Handled responses are sequence-scoped so a stale filter cannot replace the selected tab. Unknown POST is not auto-retried; the composer tells the member to reconcile from Updates. |
| A2-F04 AI Apply binding | Reviewed suggestions capture trip, plan, membership, plan revision, and item content version. Missing binding requires review again; there is no silent fallback to the latest revision. Apply reuses A1 `seedWorkspaceAttempt` / `pendingA1Write` with a stable Idempotency-Key. Refresh-failed confirmed writes stay on refresh recovery, not mutation retry. |
| A2-F05 Identity | Approval, booking, change-request, handling, updates, offline GET/ack, and AI Apply ignore late results after Trip/membership/plan switch. Old finally handlers do not clear a newer A2 pending generation. Direct-edit success refreshes Updates through the existing list replacement, without synthesizing duplicate notices. `410` objection is frozen in place. |
| A2-F06 AI terminal outcomes | Immediate Apply and recovered follow-up share `classifyAssistantApplyResult`. Outcome is classified before refresh: rejected is never “saved”, even when Current Plan GET fails. Applied requires `committed`/`replayed` **and** `refresh === 'applied'`. Missing or ignored refresh is not an applied snapshot. Unknown preserves the original attempt/retry identity. Ignored/discarded produce no success feedback. `submitChange` reports `applied` only when `result.refresh === 'applied'`. |
| A2-F07 Approval recovery | `refreshPlanRecovery()` is checked for `ok` before clearing recovery; a failed refresh keeps the refresh-only action. An unresolved retry cannot be replaced by a new desired state or a newer `item_content_version`. Polling can clear recovery only when the live item already shows the frozen attempt. Recovery resets on Trip, Plan, or membership change. Refresh feedback stays visible even if the item is now protected. |
| A2-F08 Offline lifecycle | The first visible read is completed only after an applied, presented Current Plan. A failed or ignored snapshot does not convert a return summary into a silent live ack. Dismissal resets busy on success and failure. Pending ack state is isolated on workspace change. Async outcomes use current identity refs. An old acknowledgement cannot clear a newer displayed summary. Exact server `through`, including `null`, is preserved. |

Frozen A1 boundaries kept: `PlanFeature.jsx`, `useItineraryCanvas.js`, `directEditContract.js`, `TripAppState.jsx`, `shared/session-runtime/`, `shared/trip-navigation-policy/`. No SSE, no Canvas rewrite, no visual redesign. No separate AI mutation store.

| Evidence | Status |
| --- | --- |
| Final accepted / integrated Backend SHA | **INTEGRATED** — `eb3d7c3144706ac10bbfb9b3ddc09b1ddfb1d53b` on PR [#79](https://github.com/shnnzdx/Cadensy/pull/79). Independently verified CI run [48441292299](https://github.com/shnnzdx/Cadensy/actions/runs/48441292299): Legacy Full Regression 1525 passed, 0 failed; all seven checks passed. This SHA is an ancestor of the integrated frontend head. Previous integrated base `106e964e7b26583c9c85507ce3426a8249e26f35` is superseded. |
| Final integrated Frontend code SHA | **VERIFIED** — `fc82bd2a17b8085c9f0f3b84d5b9c74fc9827853` on `codex/a2-frontend-collaboration` (F06 classifier, Backend merge, change-request error mapping, embedded preview). Joint CI was observed on documentation head `14f8ff589d4ddce1d8abc7097cf5ff9e43eb4664`. |
| F06 result-handling closure | **EXECUTED-PASS** — focused tests: rejected mutation + failed refresh is not “saved”; committed + ignored/missing refresh is not applied; committed + applied snapshot is Applied. Immediate Apply and recovered follow-up share `classifyAssistantApplyResult`. |
| Actual final contract adaptations | **EXECUTED** — outcome-first Apply classification; `applied` only when refresh is `applied`; change-request 409 uses `interpretChangeRequestError`. No other adapter change. Backend source/tests were not modified. |
| Focused A2 contract tests | **EXECUTED-PASS** — F01–F08 plus F06 closure cases and change-request `item_not_protected` copy. |
| `cd frontend && npm test` | **EXECUTED-PASS** — **276 passed, 0 failed, 0 skipped**. |
| `cd frontend && npm run build:trip-preview` | **EXECUTED-PASS** — `frontend/public/trip-app/assets/index-HwgNdhxP.js` (`syncedAt` 2026-12-10T02:40:42.168Z). |
| Four-member browser + Vite `:5173` + uvicorn `:8000` + disposable PostgreSQL `tripsync_a2_joint` | **EXECUTED** — see the four-member table below. Headless Chromium, four Account memberships, actual UI clicks plus API checks. |
| Stacked PR CI | **EXECUTED-PASS** — [CI Regression Gates run 48458659322](https://github.com/shnnzdx/Cadensy/actions/runs/48458659322) on `14f8ff589d4ddce1d8abc7097cf5ff9e43eb4664` (`pull_request`, conclusion `success`). Frontend Regression **276 passed, 0 failed**. Backend Legacy Full Regression **1525 passed, 0 failed**. All 14 checks on PR #80 passed, including required Frontend, Backend Legacy Full, and Pydantic AI gates. Historical 24 failures on `106e964` are no longer the baseline. |
| Merge / deploy / production migration | **OUT OF SCOPE** |

#### Four-member representative scenario (2026-12-10, local)

Four eligible memberships (Organizer Alex, Participants Blair / Casey / Drew). Local Vite `http://127.0.0.1:5173/trip-app/`, uvicorn `http://127.0.0.1:8000`, disposable PostgreSQL `tripsync_a2_joint` at Backend SHA `eb3d7c3`. Screenshots under `/opt/cursor/artifacts/a2-joint-*.png`.

| Scenario | Kind | Result |
| --- | --- | --- |
| 2/4 approvals remain editable | browser | **EXECUTED-PASS** — count 2, `protected: false`, `can_edit: true` |
| Approve → withdraw without remounting | browser | **EXECUTED-PASS** — Blair withdrew on the same mounted control; count returned to 1 |
| 3/4 consensus protection | browser | **EXECUTED-PASS** — `majority_consensus`, `can_edit` organizer true / member false |
| Ordinary member cannot directly edit protected activity | browser + API | **EXECUTED-PASS** — duration/time disabled; `409 protected_item` |
| Organizer material edit resets affected approvals | browser | **EXECUTED-PASS** — Art Institute 90→120 min; count 0; `item_content_version` 2 |
| Unaffected activity retains approvals | browser | **EXECUTED-PASS** — Cafe stop still `approved_by_me` |
| Booked retention after Organizer edit | browser | **EXECUTED-PASS** — Riverwalk remained booked after time 11→12 |
| Ordinary booked deletion rejected | API | **EXECUTED-PASS** — member `409 protected_item`; organizer `409 booked_item_delete` |
| Member submits change request; Organizer sees it | browser | **EXECUTED-PASS** |
| View activity locates the correct activity | browser | **EXECUTED-PASS** — opened Art Institute |
| Organizer marks handled; requester sees Handled; other members cannot see it | browser | **EXECUTED-PASS** |
| Handling does not mutate the itinerary | browser | **EXECUTED-PASS** — `item_content_version` unchanged |
| First visit initializes baseline; no false offline banner | browser + API | **EXECUTED-PASS** — `initialized: false`, `count: 0`; Drew’s first Plan visit showed no banner; later GET `initialized: true`, `count: 0` |
| Leave and return shows unseen count; dismiss through A; later B remains | browser + API | **EXECUTED-PASS** — banner `2 changes while you were away`; after Dismiss, count 0; subsequent edit B `count: 1` with a new `through` |
| Organizer protected edit produces group notification | API | **EXECUTED-PASS** — `Art Institute was updated` / “Time changed”; `can_object: false` |
| Direct Editing revision + idempotency | API | **EXECUTED-PASS** — replay same Idempotency-Key kept `plan_revision`; stale expected revision `409 stale_plan_revision` |
| Compatibility AI `/changes` route | API | **EXECUTED-PASS** — headers required; typed update; no new Round/Confirm payload |
| Rejected Apply is not displayed as saved | focused tests + API + browser | **EXECUTED-PASS** — F06 classifier tests; member edit of booked Riverwalk `409 protected_item`; Cadensy drawer Apply of a stale-revision suggestion (below) |
| Cadensy drawer Apply of a reviewed suggestion | browser + fixture + real Backend write | **EXECUTED-PASS** — 2026-12-10 bounded UI check on Vite `:5173` + uvicorn `:8000` + disposable PostgreSQL `tripsync_a2_joint`. **Deterministic suggestion fixture:** stored Plan Assistant option via `complete_submission` (existing suggestion-delivery seam). **Not live LLM delivery.** Durable `runtime_available` was true under local `MOCK_AI`, but the mock runtime does not emit an Apply-ready patch, so the fixture was used. **Real browser:** Ask Cadensy on Grant Park Walk → drafted option → **Apply change**. **Real write:** `POST /api/plans/{planId}/direct-edits` with `Idempotency-Key` and `X-Expected-Plan-Revision: 2`, operations `update start_hour: 16`. **Real Current Plan refresh:** Grant Park Walk `16:00` / canvas 4:00 PM; **Updated** toast; drawer closed to the focused activity. No written-reason prompt. No `/rounds` or `/confirm`. No compatibility `/changes` POST. The in-drawer **Applied** label was not observed because success closes the drawer. **Rejected Apply:** Navy Pier suggestion selected, then an unrelated duration write bumped revision 3→4; clicking **Apply change** posted Direct Editing with `X-Expected-Plan-Revision: 3`; UI showed “The plan changed. Review the latest itinerary…”; Navy Pier remained 2:00 PM; **Applied** / **Updated** / “The suggestion was saved.” were not shown. Screenshots: `/opt/cursor/artifacts/a2-drawer-01-suggestion-visible.png` through `a2-drawer-05-rejected.png`. |
| Independent Time edit via keyboard | browser | **UNVERIFIED** — `type=time` ArrowUp did not POST; same field was previously edited by Organizer for Riverwalk (11→12) in this run |
| Independent Activity duration | browser | **EXECUTED-PASS** — Art Institute 90→120 in the protection edit; Cafe 90→45 after the assistant drawer did not POST |
| Atomic Swap | API | **EXECUTED-PASS** — one batch swapped Cafe stop and Riverwalk day/time |
| Manual Add + empty Day | browser | **EXECUTED-PASS** — Empty Day Walk on `2026-09-03`; after remove the day remained with `items: []` |
| Frozen legacy objection | API | **EXECUTED-PASS** — `POST /api/updates/{notice_id}/object` → `410` |
| Historical pending decision settlement | — | **NOT RUN** — no retained pending Round/Confirm was seeded; settlement UI is preserved |

**Remaining genuine blockers.** Live LLM suggestion delivery was not exercised; drawer Apply used a deterministic stored-option fixture plus the real Apply control, Direct Editing write, and Current Plan refresh. No live historical pending Round was seeded. SSE remains Phase B. Booking still uses the existing PATCH contract and server `can_manage_booking`. Merge, deploy, production migration, AWS, and spend remain Owner-gated.

## Realtime (B)

### B Backend and frontend — implementation complete; stacked PR and CI pending

Phase B adds a deliberately coarse, PostgreSQL-backed invalidation path. REST remains authoritative: an event never carries itinerary, comments, private constraints, actor identity, or booking data. It tells an already-authorized client only that its Trip is dirty, after which the client re-reads the relevant existing REST resource.

#### Actual API contract

`GET /api/trips/{trip_id}/events` is a `text/event-stream` endpoint. It accepts the existing request identity headers only:

```http
Authorization: Bearer <existing account-or-guest-session-token>
X-Trip-Id: <trip_id in the path>
```

- Query-string bearer tokens are ignored; missing/invalid header credentials receive the ordinary `401`/`403` response before a stream is established. `X-Trip-Id` must equal the path Trip. The endpoint performs a short authorization DB read at open and before each event/heartbeat; it does not retain a request-scoped SQLAlchemy session for the stream.
- The server emits `retry: 3000`, then `ready`, `invalidate`, `heartbeat`, or terminal `access_revoked` events. Every data payload contains only `trip_id` and the coarse scope `['trip']` (the `ready` event also has `listener_connected`). `access_revoked` ends the stream. The server reauthorizes at most every 15 seconds and before an invalidation is sent, so removed/quarantined/revoked identities do not receive a later change.
- On `ready`, `invalidate`, reconnect, or polling fallback, the frontend must re-read the resource it is currently showing — at minimum `GET /api/trips/{trip_id}/plans/current`; Updates, requests, members, approvals, preferences/constraints, and Option C/final-approval views re-read their own existing authorized REST endpoints when mounted. It must retain existing stale-response ordering protections. No mutation contract, revision header, or Current Plan response shape changed.
- The frontend implementation uses `fetch()` streaming (not `EventSource`) so it sends exactly the existing session-runtime-derived `Authorization` and `X-Trip-Id` headers; it never places credentials in the URL. One `AbortController`-owned stream exists per active workspace and is aborted on workspace/session cleanup. It handles split UTF-8 chunks, multiple events in a chunk, partial frames, comments, `retry: 3000`, `ready`, `invalidate`, `heartbeat`, and `access_revoked`.
- `ready` and `invalidate` are coalesced into authoritative REST reads of Current Plan, Trip, current user/action state, updates, and account trip summaries. The existing mounted-screen loaders observe the shared collaboration sequence to re-read members, comments/change history, preferences/constraints, organizer requests, and Option C final-plan state without making event payloads authoritative. The existing 5-second polling path remains active as the recovery fallback. Current Plan and Updates already used Trip/membership snapshot ordering; this pass also ignores late Trip, `/api/me`, and actions responses after a Trip switch. Unsaved Preferences form fields are not overwritten by a same-Trip `collaborationSeq` reload. No draft/write acknowledgement is auto-acknowledged or rewritten by SSE.

#### PostgreSQL mechanism, coverage, and lifecycle

- Alembic revision `d4e5f6a7b8c9` installs `cadensy_notify_trip_change()` plus row triggers on the Trip-scoped mutation tables. The trigger calls `pg_notify('cadensy_trip_change', '{"trip_id": ..., "scopes": ["trip"]}')`; PostgreSQL makes it visible only after the transaction commits, so rollback is silent.
- The trigger covers direct edits/Manual Add/AI generation or apply through `plan` and `plan_item`; activity approvals, bookings, change requests and comments; memberships, invites, final approvals and Option C-sensitive plan writes; preferences and constraints; and retained legacy settlement/update tables (`PlanChange`, rounds, votes, proposals, decisions, notices). Replays that do not mutate rows produce no new invalidation. Trigger payloads deliberately do not expose private source data.
- Each FastAPI process starts exactly one blocking psycopg `LISTEN` connection in a dedicated thread and fans notifications into its own async hub. This avoids blocking the FastAPI event loop (and is compatible with the Windows Proactor loop). Subscriber queues have capacity one: a full queue is already dirty and coalesces a burst rather than growing unbounded.
- A listener reconnect publishes one local generic invalidation to subscribed Trips so the client re-reads after any listener gap. PostgreSQL `NOTIFY` is not durable; reconnect plus frontend polling are the recovery path. Backend shutdown closes the listener and joins the thread. No Redis, WebSocket/AppSync, CRDT/OT, presence service, durable replay store, or new booking/notification system is introduced.

#### Local evidence (2026-12-09)

- **EXECUTED-PASS:** `pytest -q tests/test_realtime_collaboration.py` — 7 passed, 1 existing TestClient deprecation warning. It proves a committed activity mutation crosses real PostgreSQL connections; rollback is silent; an idempotent Direct Editing replay does not re-invalidate; bearer-in-query and cross-Trip subscriptions are rejected; queues coalesce burst invalidations; and two independent local uvicorn backend processes perform Manual Add on process A → PostgreSQL commit → SSE `invalidate` from process B → Current Plan REST from B contains the new activity.
- **EXECUTED-PASS:** targeted legacy regression after the migration-head/isolation repair — 74 passed, 1 existing TestClient deprecation warning: `test_option_c_invite_recovery_postgres.py`, `test_pr06b1b_conversation_migration_postgres.py`, `test_trips.py`, three demo/upsert modules, `test_realtime_collaboration.py`, and `test_activation_migration_postgres.py`. This includes the disposable-PostgreSQL migration upgrade/downgrade and the final realtime vertical slice. The corrected PR head passed [full GitHub CI run 48473414022](https://github.com/shnnzdx/Cadensy/actions/runs/48473414022).
- **NOT RUN:** deployed ALB streaming/idle-timeout and RDS connection-headroom validation; no AWS, production migration, artifact publication, or deployment occurred.

#### Frontend integration evidence (2026-12-09)

- **EXECUTED-PASS:** `cd frontend && node --test tests/realtime-collaboration-contract.test.mjs` — 6 passed. It verifies incremental UTF-8/frame parsing, multiple event dispatch, retry parsing, fetch-stream-only header transport without query credentials, dirty-during-refresh coalescing, the Trip workspace's session-runtime identity and AbortController lifecycle seam, late Trip A refresh rejection, and dirty Preferences survival across `collaborationSeq` reloads.
- **EXECUTED-PASS:** `cd frontend && npm test` — 282 passed, 0 failed. This includes the targeted realtime contract tests and existing A1/A2/session/navigation regressions.
- **EXECUTED-PASS:** `cd frontend && npm run build:trip-preview` — Trip preview production build completed after the dirty-form / identity-guard source change. The Vite chunk-size advisory is existing build output, not a failure.
- **EXECUTED-PASS:** `cd backend && D:\\ANACONDA\\python.exe -m pytest -q tests/test_realtime_collaboration.py` — 7 passed, 1 existing TestClient deprecation warning. This is the real disposable-PostgreSQL two-uvicorn-process proof of process-A committed write → process-B SSE invalidation → process-B authoritative Current Plan read.
- **EXECUTED-PASS:** initial stacked-PR GitHub Actions [run 48476928855](https://github.com/shnnzdx/Cadensy/actions/runs/48476928855) and later [run 48477397233](https://github.com/shnnzdx/Cadensy/actions/runs/48477397233) — Frontend Regression and Builds, Backend Legacy Full Regression, Migration Runner Image Proof, Production Pydantic Image Proof, Pydantic AI Isolated Fake Compatibility, and documentation checks all passed at frontend `b4fb222` / backend `19ceaa3`.
- **EXECUTED-PASS:** disposable-runtime dual Chromium joint acceptance, 2026-12-10. Details in the subsection below.

#### Final joint acceptance (2026-12-10)

**Database isolation.** Created a new local PostgreSQL database `tripsync_b_joint` over the Unix socket (no TCP password). Existing databases `tripsync`, `tripsync_a2_joint`, and `tripsync_test` were not modified. Alembic `upgrade head` on `tripsync_b_joint` applied A2 `a2c1e7d9f204` then Phase B `d4e5f6a7b8c9` (23 `cadensy_*` triggers, `cadensy_notify_trip_change()` present). Two independent uvicorn processes (`127.0.0.1:8010` and `:8011`) used the same disposable URL. Two Vite trip apps (`:5175` → process A, `:5176` → process B) used real account sessions. CORS origins for the Vite ports were process environment only; backend source and backend tests were not changed. Synthetic invite/HMAC material stayed in process environment and is not recorded here.

**Backend SHA:** `19ceaa3b8776559cb315901e1943f397b6b4cd7f` (unchanged).  
**Frontend SHA:** `32a2b0585ebd7e5a522ad87397cd01de36cb3f7e` (code); PR head `6be1ada4139e14f9d135ed72e4348269e083b575`.  
**Playwright:** 25/25 PASS. Chromium headless, Browser A on process A, Browser B on process B.

| Scenario | Result |
| --- | --- |
| 1 Cross-process direct edit | Organizer duration 60→90 on process A. Observer on process B received SSE `invalidate`, issued Current Plan GET, canvas showed 90 min. Write-response-to-visible **337 ms**. Last poll GET was 2089 ms before the write, so the update was not the 5 s poll. Observer REST host was `127.0.0.1:8011`. |
| 2 Approval & protection | Four-member Trip. 1/4 and 2/4 likes appeared on the observer canvas. 2/4 kept `plan_revision` 9. Third vote showed Group approved 3/4 / `majority_consensus`. Organizer duration edit cleared likes to 0/4 and dropped protection. |
| 3 Collaboration updates | Riverwalk booked on A, observer canvas showed Booked via SSE-triggered REST. Member change request appeared on organizer Updates; handled status then visible through observer REST. |
| 4 Recovery | Blocking `/events` and reloading left REST polling. Cafe duration 150→180 became visible in **3943 ms** with **0** SSE `invalidate` events. After unblocking and reload, SSE `ready` returned; a later 180→90 edit was visible in **348 ms** with an `invalidate`. No reconnect storm (1 `ready` after restore). |
| 5 Identity & authorization | Trip switch opened a `ready` stream for Trip B and emitted no later Trip A `invalidate`. A delayed Trip A GET did not replace the Trip B heading. Logout produced no further `/events` fetches. Quarantine returned `access_revoked`; subsequent Current Plan GET was 403; no later business `invalidate` or reconnect storm. Missing bearer on `/events` returned 401 without a stream. |
| 6 Preserve local work | Unsaved Preferences ideal budget `1875` survived an SSE reload. Unsaved group-note draft survived itinerary invalidation. Idle SSE/poll produced no POST/PUT/PATCH. Offline-summary acknowledge returned 200 and did not start an invalidation loop. |

**SSE vs polling evidence.** Scenario 1 recorded an `invalidate` frame and canvas update in 337 ms while the 5 s poll was still ~3 s away. Scenario 4, with the stream blocked, took 3943 ms and recorded zero `invalidate` events, matching the retained poll fallback.

**Latency (local disposable runtime, write-response-to-visible, not DB commit-to-visible; not an AWS/production SLA).**

| Sample | Path | Write → visible |
| --- | --- | --- |
| Cafe duration 60→90 | SSE invalidate + REST | 337 ms |
| Cafe duration 180→90 after SSE restore | SSE | 348 ms |
| Cafe duration 150→180 with `/events` blocked | polling fallback | 3943 ms |

Instrumented `invalidate` frame timestamps can lag an already-started Current Plan GET by ~100 ms because REST completion is recorded when the response returns. The write-to-visible samples and the SSE-vs-poll contrast above are the authoritative local measurements. PostgreSQL `track_commit_timestamp` was not enabled, so commit-to-visible is **NOT CLAIMED**.

**Targeted frontend fixes found by this pass.** PreferencesPage skipped `setForm` / availability overwrite while `dirtyPrefFormRef` is set. `refreshTrip`, `refreshCurrentUser`, and `refreshActions` now capture Trip/membership plus a fetch sequence and ignore late Trip A responses after a switch. `refreshPlan` / `refreshUpdates` already had those guards. Backend source and backend tests were not modified.

**Embedded `/trip`.** `npm run build:trip-preview` rebuilt `frontend/public/trip-app` after the source change. Live SSE `GET /api/trips/{id}/events` streamed `retry: 3000` then `event: ready` with `scopes:["trip"]` from process B. No AWS/ALB change.

**Overall Phase B Merge Readiness: READY FOR HUMAN OWNER.** Final stacked CI: [48479886893](https://github.com/shnnzdx/Cadensy/actions/runs/48479886893) — 7/7 success at `6be1ada`. No merge, artifact publish, AWS deploy, or production migration from this pass.

FastAPI SSE + PostgreSQL LISTEN/NOTIFY, one PG listener per serving process, authenticated fetch-stream with existing session headers, scoped/coalesced invalidation then authoritative REST read. Committed changes only; reconnect/revalidate, logout/trip switch cleanup, bounded queues, polling fallback. No query-string bearer, raw private payload, long-held request DB transaction or per-browser listener. NOTIFY is ephemeral; durable notification stays in DB. No Redis, WebSocket/AppSync, CRDT/OT, presence, durable replay or new service unless actual need. Aim for commit-to-visible P95 ≤ 1s; measure, not SLA.

## 3. A0 — current-state assessment (accepted)

Baseline inspected: `62d7886fb3fb71ace48cab10d5ef2faddbc1122c` (PR [#71](https://github.com/shnnzdx/Cadensy/pull/71)). Codex reported local main fast-forward from `f8483d2` and untouched untracked `SMOKE-P0-2026-11-23.md`; local status REPORTED, not independently observed. ChatGPT independently inspected pinned GitHub sources. No application tests, browser reproduction or AWS inspection performed.

| Operation / finding | Evidence | Assessment |
| --- | --- | --- |
| Manual Add | [main.py L1368–1414](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/backend/app/api/main.py#L1368-L1414), [manual_items.py at the pre-v0.4.0 evidence commit](https://github.com/shnnzdx/Cadensy/blob/837f1854979f7b25d85cb74618e0c53d826a3615/backend/app/domain/plans/manual_items.py) | VERIFIED static P0: legacy direct insertion bypasses change classification/audit/pending-decision protection; repair by Phase A release (server block if temporarily disabled). |
| Replacement | Codex A0; [TripAppState.jsx L1296–1326](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/trip/src/final/TripAppState.jsx#L1296-L1326) | Structured patch exists; no effective active legacy optimistic write contract. |
| Time/day/duration/remove | Codex A0; [API](../../../backend/app/api/main.py) | REPORTED UI relies on AI flow; structured patch supported. Direct UI/drag not yet implemented. |
| Booking | Codex A0 | Existing direct PATCH with history/notice REPORTED; verify compatible locks/permissions. |
| Structured change | [main.py L2738–2858](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/backend/app/api/main.py#L2738-L2858), [change_proposal.py at the pre-v0.4.0 evidence commit](https://github.com/shnnzdx/Cadensy/blob/837f1854979f7b25d85cb74618e0c53d826a3615/backend/app/domain/transactions/change_proposal.py), [kernel.py](../../../backend/app/domain/transactions/kernel.py) | VERIFIED static P0: default legacy ignores revision/idempotency; existing protected path explicitly limited, production gate and signing material dependencies; other writers outside coverage. |
| Plan read/poll | [main.py L839–866](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/backend/app/api/main.py#L839-L866), [TripAppState.jsx L498–517](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/trip/src/final/TripAppState.jsx#L498-L517) | VERIFIED snapshot lacks revision; 5s polling and no response ordering reported/static; possible late GET overwrites newer state, browser reproduction NOT RUN. |
| Option C | [models.py](../../../backend/app/db/models.py), [itinerary_revision_trigger.py](../../../backend/app/db/itinerary_revision_trigger.py) | VERIFIED static distinct approval epoch/triggers; integrated PostgreSQL regression NOT RUN. |

A0 accepted; no need to repeat whole assessment. V2 requires narrow incremental inspection of item approvals, membership policy, existing Vote/DecisionRound/settledness, constraints, all materially affected writers, current API and release compatibility. Real PG concurrency, authorization/guest/cross-trip, privacy, Option C and frontend flows remain NOT RUN for V2.

## 4. Task-based delivery

| Task | Status | Scope / acceptance |
| --- | --- | --- |
| A0 | ACCEPTED | Existing assessment above, no repeat. |
| A1 — Direct editing | MERGED TO MAIN | Direct typed API, Interactive Itinerary Canvas, explicit Manual Add, empty days, replacement metadata, empty-time validation, combined empty-Day drag, and nonempty marker-removal evidence are recorded in this file. Backend `676df2f5d71daf24af64ea338c0c814c3deee1d1` closes the removed-activity Constraint API defect. Stacked PRs #77 then #76 reached `main` at `f559e95cc05f9741bd1ed1782d8ed22be65075b9`; no deployment or production migration occurred. |
| A2 — Approval + protection | MERGED TO MAIN | A1/A2 are integrated at `9d4017b88bfbf83c96c86c21cc0e0dda568676d2`; historical PR/evidence remains above. No deployment or production migration is implied. |
| B — Realtime | MERGED TO MAIN | FastAPI SSE + PostgreSQL `LISTEN/NOTIFY`, session-header fetch streaming, dirty-form / late-response guards, and retained polling are merged in the current V2 baseline. The disposable `tripsync_b_joint` dual-browser joint acceptance passed 2026-12-10; deployment and production checks remain Owner-gated. |
| C — Integration & release | MERGED; DEPLOYED; OWNER CLOSED | PR #84, final Main CI, Gate M and both releases succeeded; exact production smoke scope remains unverified by archival reviewer. See final retrospective. |
| P0-V — Activation verification (parallel) | LOCAL EXECUTED | Controlled-account funnel persistence, deduplication, association, and privacy checks passed on disposable PostgreSQL. Production persistence and real-user adoption remain NOT RUN / NOT AVAILABLE. |

A1 can ship independently only if useful: preserve existing settled/booked/pending protections until A2, no exposed bypass. Prefer one coordinated V2 release if it avoids extra transitional code/testing; there are no real users awaiting A1. A1 alone uses polling, not instant cross-client sync. No forced separate A0.1, A3, design or QA PR; merge tasks or PRs when simpler. Use contract-first collaboration: frontend design/mock now, actual API as each slice lands.


### Frontend design and A1 handoff (2026-12-09)

See [Frontend Design Record — Interactive Itinerary Canvas](FRONTEND-DESIGN-RECORD.md) for Owner-confirmed independent Time/Activity manipulation, combined selection, visible actions, isolated Day scrolling, meaningful approval visuals, and the Airbnb + Wanderlog + Modern Travel Workspace visual direction. This companion is design guidance, not another delivery roadmap or approval gate. Exact visual tokens are candidates; broad restyle follows functional A1.

Owner handoff (REPORTED): Backend A1 is locally implemented on `codex/a1-direct-editing`, not pushed at handoff; Codex reported 29 relevant PostgreSQL tests passed, with additional batch swap/constraint validation ongoing. Frontend A1 is authorized to begin local implementation and real integration, not mock-only. Read the actual local backend README and API implementation for POST /api/plans/{plan_id}/direct-edits, Current Plan plan_revision, Idempotency-Key and X-Expected-Plan-Revision; do not infer payloads from remote main. Atomic coupled edits only, preserve draft on conflict, reject stale polling responses, continue polling. Coordinate local file ownership and do not overwrite uncommitted backend changes. A2/B business logic remains out of scope. No independent execution or deployment verification from this documentation change.

### Essential checks (focused, not exhaustive)

- A1: ordinary edit without AI; denied hard conflict, unauthorized/cross-Trip and protected/pending edits leave state intact; Manual Add follows policy; real PostgreSQL two-session same-version conflict and retry/rollback; relevant mixed-writer case; stale UI response; affected Option C revision/terminal closure.
- A2: 2/4 vs 3/4 vs 4/4, guest/member/Organizer permissions; concurrent majority vote vs edit, duplicate vote; Organizer material change resets old votes and consensus, booked remains protected, one group notification; requests/return summary scoped; kept pending legacy decision can finish, no new routine flow; final approval separate.
- B/C: two clients on separate backend processes using isolated real PG, committed changes sync, cross-trip/revoked access denied, missed event recovered, polling fallback; representative latency and basic resource sanity. Before release check actual ALB streaming/idle timeout and RDS connection headroom when relevant. Run required CI and applicable embedded `cd frontend && npm run build:trip-preview`. Use a recoverable migration/reset plan only if needed and authorized. Known material HTTP/token-log exposure must be addressed before real users, not bundled into every edit PR.

Use existing tests where possible; only expand on observed risk. No repeat full Option C/AI/provider/production suites for unrelated code. Evidence is local, CI, artifact, deployment or live observation; keep distinct.

### P0-V — activation funnel

[PR #54](https://github.com/shnnzdx/Cadensy/pull/54) and [Dec 8 closeout](../../delivery-records/P0-ACTIVATION-FUNNEL-CLOSEOUT-2026-12-08.md): implemented/released per records; dedicated controlled-account smoke NOT RUN, production persistence NOT VERIFIED, R9 copy/share success only REPORTED. Do one bounded invite → join → preferences → plan smoke and verify expected event rows/dedup/privacy with test accounts; use disposable local PG first, authorized scoped production smoke/read only if needed for deployed proof. Keep this as a small release check before real users; do not demand historical QA reruns, separate data pipeline, extended observation or a real-user baseline that cannot exist. Real-user baseline = NOT AVAILABLE (Owner confirms no real users). Do not count synthetic tests as adoption. Record actual gaps; production evidence still NOT RUN here.

### C — final integration and release readiness (2026-12-10)

**Base:** `aa816ed95aa46952c344536cbbbfb7690624c81a` (current `main` at Phase C start). Phase C remains local/PR-only: no merge, ECR publication, AWS inspection, production migration, deployment, or production-data access occurred.

**EXECUTED-PASS — focused integrated smoke.** On a disposable local PostgreSQL target, `backend/tests/test_direct_plan_edits.py`, `test_a2_item_approvals.py`, `test_protected_booking_writer.py`, `test_option_c_final_plan_postgres.py`, and `test_realtime_collaboration.py` passed: **89 passed** (one existing TestClient deprecation warning). This includes the real two-uvicorn-process SSE write → invalidate → authoritative Current Plan read. The existing Phase B dual-browser evidence above remains the browser evidence; this pass did not repeat a full browser suite. `cd frontend && npm run build:trip-preview` also passed; Vite emitted its existing chunk-size advisory only.

**EXECUTED-PASS — P0-V controlled account flow.** A focused FastAPI HTTP test created an organizer account and Trip, created/opened an invite twice, registered and joined a second account twice, then submitted preferences. It persisted exactly one each of `trip_created`, `invite_created`, `invite_opened`, `member_joined`, and `preferences_submitted`; duplicate join did not add a row. Event rows had unique dedup keys and contained no raw invite token, email, or budget. The existing first-plan-generation event contract remains covered in the same activation suite; `first_decision_completed` was not redefined for A2 approvals. `backend/tests/test_activation_events.py` plus release-tool contracts passed: **264 passed, 1 deselected**, with one existing TestClient deprecation warning. This is synthetic local evidence, not real-user adoption. Production `activation_event` persistence is **NOT RUN**.

**EXECUTED-PASS — V2 migration readiness.** A new disposable PostgreSQL database started at Option C `c0b2f9e5a6d3`, received representative historical User/Trip/Plan/PlanItem rows, then ran the reviewed runner to A2 `a2c1e7d9f204` and Phase B `d4e5f6a7b8c9`. The V2 schema verifier passed; the historical rows remained, and the item received `content_version=1` with no consensus timestamp. The verifier also checks A2 tables/columns and the Phase B notification function plus all reviewed realtime triggers. `backend/tests/test_cd01_activation_gate_postgres.py`: **1 passed**.

**Release-tool correction.** The artifact workflow, Gate M, backend release workflow, migration runner, input validator, evidence binding, and catalog verifier now agree on V2 head `d4e5f6a7b8c9`. Gate M accepts the normal production start `c0b2f9e5a6d3` and requires the ordered `c0b2 → a2 → d4` proof; every older allowed recovery start is likewise required to reach the same final head. Existing immutable image digest, source ancestry, protected Main environment, task-definition rollback, read-only preflight, and evidence-binding boundaries are retained. Offline release contracts: **238 passed, 1 deselected** (included in the 264 count above).

**Runtime and security review.** `PostgresTripListener` has one listener connection per serving process; the tested SSE endpoint requires authorization headers and rejects a query-string token. Invite access-log redaction removes path/query token values. The frontend retains authenticated fetch streaming and polling fallback. No live AI provider smoke was run: credentials/paid provider use were not separately authorized, so fixture/direct-edit evidence is not represented as live LLM delivery. Local Docker image build was **NOT RUN** because Docker Desktop's daemon was unavailable; release workflow/image contracts are tested locally and require PR CI image proof.

**Production verification pending (Owner authorization required).** Confirm actual RDS revision before dispatch (the expected start is `c0b2f9e5a6d3`, not assumed current); backup/restore and maintenance evidence; exact immutable runtime/migration/frontend digests; current ECS task definitions; ALB idle timeout and non-buffered SSE with the ~15-second heartbeat; RDS connection headroom; multi-task LISTEN/NOTIFY plus polling fallback; one controlled production smoke including activation persistence. No database downgrade is automatic: ECS image rollback preserves the migrated schema.

**Exact release order after this PR is merged and CI is green.** (1) record final `main` SHA; (2) build backend runtime, migration-runner, and frontend artifacts for that SHA; (3) record immutable digests and verify the live schema/task-definition baseline; (4) collect backup/restore and maintenance-window evidence; (5) dispatch protected Gate M from `main` with expected start `c0b2f9e5a6d3` to target `d4e5f6a7b8c9`; (6) run the same-source read-only schema verifier; (7) promote backend while preserving the Pydantic runtime profile; (8) promote frontend in the coordinated release window; (9) run the authorized production smoke and retain migration/SSE/activation evidence. On failure, stop before the next stage; restore only the verified ECS task definition if needed, never auto-downgrade the schema.

### Success metrics (PM direction, measure when relevant)

| Metric | Minimal definition |
| --- | --- |
| Non-AI edits | Successful non-AI user edits / all successful user edits |
| Approval participation | Eligible members who ever approve / eligible members in cohort |
| Time to majority protected | Creation to first nonempty plan with >50% active items protected |
| Organizer reopening | Unique protected items materially edited by Organizer / protected items at risk in window; distinguish booked |
| Requests | Unique submitted count, handled/submitted rate |
| 409 conflicts | Stale/concurrent write conflicts / eligible mutation attempts |
| Sync latency | Commit to visible authoritative state, p50/p95 |

Use existing audit/events if sufficient, privacy-safe aggregates and clear windows; no new analytics stack or compulsory metric instrumentation for all fields before development/release. Preserve original activation definitions (including first_decision_completed); never silently relabel V2 approvals as legacy decisions. No real adoption results yet. Defer optional approval deadlines/reminders/full-plan convergence and external positioning to future Owner decisions. PM referenced TripRiot as inspiration, not independently verified competitive evidence.

## 5. Ownership and execution

Human Owner: product direction, material spending/architecture, merge/production. ChatGPT: Backend Engineering Lead and direct Codex coordination, no Grok DD intermediary. PM: product review. Frontend Section: UX/UI and client integration. Codex: scoped implementation/tests, routine choices. Follow lean [orchestration skill](https://github.com/shnnzdx/Skills/blob/main/skills/grok-multi-agent-orchestration/SKILL.md) and [evidence harness](https://github.com/shnnzdx/Skills/blob/main/skills/github-evidence-harness/SKILL.md) where compatible with Owner's current role/small-team instruction. Existing G0–G5 permission boundaries remain; one authorization per meaningful scope, no repetitive ceremony.

Original A1 backend assignment (retained for context; current frontend handoff above): Reuse A0; inspect the actual seam, choose the simplest revision/idempotency approach, provide frontend API and implement one working direct-time slice; extend related edits and manual-add with focused tests. Do not pause for a separate architecture packet or A2 policy closure. Ask only if a concrete material blocker, external expense or destructive operation needs an Owner decision. Update this README with affected files/commit/PR, actual tests, risks and next step; VERIFIED / REPORTED / EXECUTED-PASS / NOT RUN / UNKNOWN / DEFERRED. No source or database change made by this document update.

## 6. Required reading and reference map (no duplicate copies)

These were the original Cadensy onboarding/architecture reading set; keep the source documents in their established domains, with this task as the single feature entry.

| Area | Canonical reference |
| --- | --- |
| Repository rules/setup/handoff | [AGENTS](../../../AGENTS.md), [README](../../../README.md), [HANDOFF](../../../HANDOFF.md), [Integration roadmap](../../../INTEGRATION-ROADMAP.md) |
| Application map and rules | [Index](../../README.md), [AGENTS](../../AGENTS.md) |
| Existing product behavior | [PRODUCT](../../product/PRODUCT.md), [Project description](../../product/PROJECT_DESCRIPTION.md), [Trip backend contract](../../../trip/BACKEND.md), [Trip frontend contract](../../../trip/FRONTEND.md) |
| Frozen architecture | [Backend](../../architecture/backend-architecture.md), [Frontend](../../architecture/frontend-architecture.md), [Trip scope](../../architecture/trip-independent-x-trip-id.md), [Navigation known issues](../../known-issues/navigation-known-wrong-behavior.md) |
| Source seams | [PlanFeature](../../../trip/src/final/plan-feature/PlanFeature.jsx), [interaction runtime](../../../trip/src/final/plan-feature/usePlanInteractionRuntime.js), [assistant flow](../../../trip/src/final/plan-feature/useAssistantChangeRequestFlow.js), [TripAppState](../../../trip/src/final/TripAppState.jsx), [session-runtime](../../../shared/session-runtime/), [navigation policy](../../../shared/trip-navigation-policy/), [orchestrator at the pre-v0.4.0 evidence commit](https://github.com/shnnzdx/Cadensy/blob/837f1854979f7b25d85cb74618e0c53d826a3615/backend/app/domain/decisions/orchestrator.py), [constraint engine](../../../backend/app/domain/constraints/engine.py) |
| Local dev / AI | [Backend README](../../../backend/README.md), [Local dev](../../../backend/LOCAL_DEV.md), [AI engineering](../../../AI_enhanced/README.md), [Agent map](../../../backend/app/agents/AI_AGENT_SUMMARY.md) |
| Option C dependency | [Design](../../designs/option-c-invite/README.md), [Closeout](../../delivery-records/option-c-invite/README.md), [Activation funnel](../../analytics/activation-funnel.md) |
| Release | [AWS index](../../../AWS/README.md), [Workflow inventory](../../../.github/workflows/README.md), [CD01](../../../.github/scripts/cd01/README.md) |
| History | [November decision and Dec 9 lean addendum](DECISION-HISTORY-2026-11-23.md), [original immutable record at source baseline](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/application_docs/decisions/2026-11-23-governed-realtime-collaboration-decision-log.md) |

**Documentation rule:** each active task gets one living home; do not create a second feature roadmap elsewhere. Global product and architecture remain shared contracts, not copied task files. Historical evidence stays identifiable and is never rewritten to imply implementation success.

### Frontend experience upgrade — first Plan Workspace increment (2026-12-11)

**Baseline:** `origin/main` at `b97cbc3` in isolated branch `codex/frontend-experience-upgrade`. The requested `CADENSY-VISUAL-DESIGN-V1.1.md`, `START-HERE-FRONTEND-CODEX.md`, `prototypes/`, and `owner-feedback/` were not present in that baseline; the Owner-confirmed V1.1 decisions in the takeover request were used without inventing missing artifacts.

**Implemented:** The source-owned Plan boundary remains `PlanFeature` and its existing interaction runtime/hooks. Final Plan Approval now renders as its real trip-level panel below the map rail, rather than in the Day Canvas column. The Plan cover is a 128–160px panoramic destination surface, the split begins at 64:36 on desktop, and scoped Urban Cartography tokens drive the Canvas, map rail, toolbar, and approval panel. DM Sans now requests the required 700 weight.

The existing pointer/overlay implementation was retained. A pure gesture policy and contract test make the drag handle the only drag initiator; ordinary card text continues through independent selection/native copy intent, while inputs, selects, links, and buttons retain their normal interaction. The overlay now offsets from the pointer, reports combined selections, uses a raised card treatment, preserves a mode-specific dashed source placeholder, and highlights valid target blocks. The activity toolbar is compact icon-first on desktop but keeps accessible names, hover/focus tooltips, visible mobile labels, approval text, and all currently permitted actions. No server authority, session, route, protection, approval, or revision behavior changed.

**EXECUTED-PASS:** `node harness/cli.mjs list`, `validate`, and `doctor` (before dependency setup; doctor correctly reported missing local dependencies); focused frontend contracts: 77 passing assertions across Canvas gesture, direct-edit, A2 collaboration, final-plan approval, and PlanFeature characterization; `trip` production build; `frontend` `build:trip-preview`; `frontend/tests/trip-preview-integration.test.mjs` (10 passed); and the frontend production build. After PostgreSQL recovered on local loopback, `node harness/cli.mjs verify plan.direct-editing --run` passed its 29 frontend and 46 PostgreSQL backend assertions against the explicit local `tripsync_test` target. The guarded `assistant.durable-conversation` disposable Chromium runtime also passed J11 and J01–J10 plus RUNTIME-OFF; its unique local database was cleaned by the runner. CSS parsed successfully with PostCSS after a local extra-brace repair. The Vite/Vinext chunk-size messages are advisories, not failures.

**PR #95 hardening follow-up (2026-12-11).** The documentation relative-link failure was repaired by pinning the three retired-module references to their real pre-v0.4.0 evidence commit `837f1854979f7b25d85cb74618e0c53d826a3615`; current contracts still link current source. The Canvas now draws the rail per stop so it grows through expanded content, leaves Time Blocks compact, moves portal tokens to `:root`, marks every real selected drag source, distinguishes item count from selected blocks, and treats a browser range selection as native text selection rather than Canvas selection. Dedicated drag handles now own the pointer entry, preventing parent-card selection from intercepting pickup. The mobile Workspace overrides a late global 310px header minimum and constrains tab scrolling; this fixed a real 390px horizontal overflow found by browser acceptance.

**EXECUTED-PASS (current source):** `node harness/cli.mjs runtime plan.canvas-browser-acceptance --run` passed against the existing local-only disposable PostgreSQL/Vite/Chromium runner. It uses real browser pointer input and API responses to verify Time-only drag with a source placeholder and a `200` direct edit, Activity-only drag/atomic swap with a `200` direct edit, combined pickup plus Escape cancellation, invalid drop with no direct-edit POST, protected-item no-write handling in a Participant session, native text selection, internal Day scrolling, keyboard time editing through the authoritative direct-edit API, computed rail/compact-Time-Block styles, and the 1440px / 390px layouts. Screenshots are generated in the ignored local path `frontend/test-results/canvas-browser-acceptance/<run-id>/` (current run includes `plan-workspace-1440.png`, `plan-time-drag-lift.png`, `plan-activity-drag-lift.png`, `plan-invalid-drop-feedback.png`, and `plan-workspace-mobile-390.png`). The runner reuses the existing owned-resource cleanup and removed its temporary database.

**NOT RUN / remaining scope (prior to visual-foundation pass):** Historical record preserved above; the four previously unrun Canvas browser scenarios are now completed in the pass below.

**Global Visual Foundation & Plan Workspace Visual Completion (2026-12-11).** Applied the confirmed Urban Cartography V1.1 design direction globally across Trip Workspace and My Trips navigation without creating a second drag runtime or harness:

- **Shared Design Tokens & Cascade Cleanup:** Added [`shared/design-tokens.css`](../../../shared/design-tokens.css) imported via `trip/src/final/tokens.css`, resolved conflicting historical `:root` / `!important` overrides in `trip/src/final/final.css` (cream `#faf8f2`/`#fbf7ee`/`#fffdfa` backgrounds, serif functional headings, grayscale map tile filter), and moved `tokens.css` / `final.css` ahead of `FinalApp` in `trip/src/App.jsx` so `itinerary-canvas.css` cascades cleanly. Applied Glacier Navigation `#39788D` with white text/icons and white-adapted brand marks across `.tripUnifiedHeader` and `.editorialNav`, `#F1F4F5` Canvas, `#FFFFFF` Surface, `#254963` Harbor Blue primary actions, `#8FAFB9` Glacier Accent, `#C98870` Terracotta, `#222F3C` Ink, `#526775` Secondary Text, and `#D7E0E3` Border.
- **Typography:** Verified `DM Sans` (loaded in Chromium `document.fonts`) drives all functional UI — Day Title Bold 700, Activity Title Semibold 600, Navigation Semibold 600, Time Bold 700, Buttons Semibold 600, Body/Metadata Regular 400 / Medium 500 — while `Instrument Serif` (loaded) is restricted to large display titles.
- **Trip Header, Final Plan Approval & Mobile Canvas:** Consolidated `PlanCoverMasthead` (128–152px with legible pill attribution) and `.planHeading` into a compact `.planIdentityShell` so Day 1 Canvas and stops are visible at `scrollTop=0` on 1280px, 1440px, and 1920px. Converted `FinalPlanApprovalPanel` to a compact-by-default expandable panel (`View approval details` / `Hide approval details`) preserving all real eligibility/approval rules and remaining accessible when the Assistant Drawer is open (`.planAssistantRail`). Redesigned mobile (`<=720px`) Canvas rows into a left Timeline Rail + compact standalone Time Block stacked above a full-width Activity Block with wrapping Date/Duration controls, >=40px touch targets, and no `overflow-x: hidden` masking.
- **Map Visual System:** Hardened `TripMap.jsx` to separate marker/route geometry updates from in-place selection halo updates (`markersByIdRef`), removing unnecessary `clearLayers()` / `fitBounds()` resets on ordinary selection or unrelated re-renders, fixing single-day vs All-days Day Identity color consistency, removing destructive grayscale tile filters, and keeping `usePlanInteractionRuntime` on `'all'` when selecting an activity without jumping the map.

**EXECUTED-PASS (real browser acceptance — `plan.canvas-browser-acceptance`):** Executed against an isolated disposable local PostgreSQL 18 cluster + backend + frontend + Playwright Chromium (`chromium-1234`, dynamically discovered in `frontend/tests/pr06b4-local-browser-e2e.mjs`). Passed all scenarios with zero browser page errors:
1. Computed styles & real font loading (`DM Sans` + `Instrument Serif` loaded; `#39788D` nav, white nav text, `#F1F4F5` canvas, DM Sans 700/600/700 weights, Instrument Serif hero, map tile `filter: none`, above-the-fold Day 1 visibility at `scrollTop=0`).
2. Time drag (HTTP 200 + authoritative `GET /api/trips/{trip_id}/plans/current` `plan_revision` increment and `start_hour` update).
3. Activity atomic swap (HTTP 200 + authoritative `plan_revision` increment and swapped schedules).
4. Native text selection (browser selection retained, 0 writes, Canvas Selection and Map Focus unchanged).
5. Marquee selection (`.marqueeBox` visible, multi-block selection committed).
6. Multi-source combined drag + Escape (all real source stops show `0.42` placeholder, Escape clears overlay and releases pointer state with 0 writes).
7. Committed cross-day move (`.dragOverlay.is-cross-day` over Day 2 header, HTTP 200 + authoritative `plan_revision` increment + `day_date` persisted as Day 2).
8. Invalid empty-canvas drop and Participant protected-item drag (0 writes).
9. In-drag stale revision (external concurrent edit advances revision during active drag; drop does not overwrite newer server revision and surfaces stale conflict/rejection feedback).
10. Independent Day scrolling (guaranteed scrollable viewport height, no conditional skip).
11. Keyboard time edit (`ArrowDown` -> HTTP 200 + authoritative `plan_revision` increment).
12. Mobile 390x844 in a dedicated `hasTouch: true, isMobile: true` Chromium context (zero container overflows, zero clipped controls, Time Block stacked above Activity Block, plus real CDP `Input.dispatchTouchEvent` touch drag committing HTTP 200 + authoritative `plan_revision` and `start_hour` update).
13. Clean visual evidence screenshots captured and inspected (`desktop-1440-top.png`, `desktop-1920-top.png`, `laptop-1280-top.png`, `day-canvas-expanded.png`, `selected-activity-map-sync.png`, `final-plan-collapsed.png`, `final-plan-expanded.png`, `assistant-drawer-open.png`, `mobile-390-header.png`, `mobile-390-activity-block.png`, `mobile-390-touch-drag.png`).

**EXECUTED-PASS (static / contract / build):** `node harness/cli.mjs validate`, `node --test harness/harness-lib.test.mjs` (4/4), 77 focused frontend contract tests (`canvas-gesture-contract`, `direct-edit-contract`, `final-plan-approval-panel`, `plan-feature-characterization`, `a2-collaboration-contract`), `frontend/tests/trip-preview-integration.test.mjs` (10/10), `cd frontend && npm run build:trip-preview`, and `cd frontend && npm run build`.

**NOT RUN / remaining scope:** No production browser, production credentials, deployment, AWS infrastructure change, or merge was performed. My Trips and the other six pages retain their existing layouts outside the shared visual foundation and Glacier Navigation.

**PR #95 Final Polish & Closeout (2026-12-11).** Completed the four scoped closeout fixes without expanding scope beyond PR #95:
- **Assistant Drawer Header & Composer:** Moved `Delete chat` to `.assistantDrawer > header` as an icon button (`.drawerDeleteBtn`) with tooltip (`title="Delete chat"`), accessible name (`aria-label="Delete this Plan Assistant conversation"`), existing confirmation, disabled states, and durable conversation deletion handler; `.drawerComposer` now holds only the message input and send button with zero right-edge clipping while keeping `FinalPlanApprovalPanel` accessible beneath the drawer.
- **Drag Handle Discoverability:** Increased default `.dragHandle` contrast (`#334A59`, `stroke-width: 2.4`, subtle pill surface/border) with hover, keyboard `focus-visible`, and `grab` / `grabbing` cursors while preserving handle-only drag initiation and native text selection.
- **Map Marker Contrast:** Kept brand Terracotta `--cadensy-terracotta: #C98870` and deepened `--cadensy-day-3` / Day 3 route/node/marker identity to `#A36149` (~4.81:1 contrast against white `#FFFFFF` labels; all four Day Identity tones, Glacier Navigation, and Harbor Blue actions meet WCAG AA >= 4.8:1).
- **Mobile Navigation & Identity Card:** Added a non-blocking right-edge scroll fade cue (`.tripUnifiedTabsWrap::after`), touch/keyboard scroll ergonomics, and active-tab `scrollIntoView` in `LoadedTripShell`, verified `Invite` scrolls completely into view on 390px with zero page overflow, and fixed a mobile flex-basis gap inside `.planSummaryIntro`.

**EXECUTED-PASS (Final Closeout):** `node harness/cli.mjs validate`, `node --test harness/harness-lib.test.mjs` (4/4), 87 frontend contract & preview integration tests (77 core contracts + 10 `trip-preview-integration`), `plan.canvas-browser-acceptance` (all 12 scenarios + 11 inspected screenshots + Drawer header/composer layout, `#A36149` Day 3 marker computed color, and 390px Invite-tab scroll assertions), `assistant.durable-conversation` (J11 + J01–J10 + RUNTIME-OFF against isolated disposable PostgreSQL 18), `cd frontend && npm run build:trip-preview`, and `cd frontend && npm run build`. PR #95 converted to Ready for Review for Owner merge approval (no merge, deploy, or AWS change performed).
