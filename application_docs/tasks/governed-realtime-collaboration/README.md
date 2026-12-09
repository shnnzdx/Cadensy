# Cadensy — Governed Real-Time Collaboration (V2)

**Single living task home / 共同治理与实时协作**  
Updated: 2026-12-09 (America/Chicago).  
Status: Owner-directed V2, PM review received; A0 accepted; Backend A1 local implementation REPORTED, Frontend A1 local development authorized by Owner handoff; integration not yet verified.  
**Current development context: small pre-launch team, zero real users (Owner-confirmed 2026-12-09).**  
Next: A1 frontend direct editing + local API integration; backend completes focused batch/constraint checks.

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
| Current Plan | Coherent identity/content/version snapshot. A2 adds approval count, eligible count, threshold, own approval, protection/reason, can_edit, can_approve and truthful booked flag. |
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

**Required Frontend Section integration updates (for PR #77 on top of PR #76):**

1. **Switch Manual Add payload to explicit placement:** update `TripAppState.addPlanItem`, `PlanFeature` add-stop dialog, and `ItineraryCanvas` to send `{ title, day_date, start_hour, duration_min }` instead of `after_item_id`/`before_item_id` (legacy adjacent fields now return `422`).
2. **Unlock Manual Add on empty days and day boundaries:** remove the "Add stop needs a gap between two stops" restriction in `ItineraryCanvas.jsx` and enable adding on empty days, before the first stop, between stops, and after the last stop (using the empty-day entries now preserved by `GET /api/trips/{trip_id}/plans/current`).
3. **Replacement metadata compatibility:** `replacementPatch` may continue omitting unavailable `price_per_person`, `lat`/`lng`, `photo_url`, `local_title`, and `tags` (or send explicit `null` for clearable fields) — the server now clears stale venue facts on every material `title`/`place` change. Ensure the UI handles `price_per_person: null`, `coords: null`, `photoUrl: null`, `estimated_total_per_person: null`, and `source: "not_verified"` cleanly after refresh.
4. **Rebase/merge PR #77 onto updated PR #76 head and run joint verification** (including `cd frontend && npm run build:trip-preview` if embedded `/trip` bundle is affected).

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
| Browser interaction, AI provider behavior, AWS/live database/deployment verification | **NOT RUN** (joint Frontend + Backend verification follows in PR #77). |
| A2 item approvals/consensus protection, Organizer protected override, direct booking writer migration, legacy AI/decision writer cutover, and SSE | **DEFERRED** to their assigned scopes. |

**A1 backend contract completion: COMPLETE on PR #76; ready for Frontend Section integration on PR #77.**

### Realtime (B)

FastAPI SSE + PostgreSQL LISTEN/NOTIFY, one PG listener per serving process, authenticated fetch-stream with existing session headers, scoped/coalesced invalidation then authoritative REST read. Committed changes only; reconnect/revalidate, logout/trip switch cleanup, bounded queues, polling fallback. No query-string bearer, raw private payload, long-held request DB transaction or per-browser listener. NOTIFY is ephemeral; durable notification stays in DB. Choose app vs trigger based on simplest complete writer coverage. No Redis, WebSocket/AppSync, CRDT/OT, presence, durable replay or new service unless actual need. Aim for commit-to-visible P95 ≤ 1s; measure, not SLA.

## 3. A0 — current-state assessment (accepted)

Baseline inspected: `62d7886fb3fb71ace48cab10d5ef2faddbc1122c` (PR [#71](https://github.com/shnnzdx/Cadensy/pull/71)). Codex reported local main fast-forward from `f8483d2` and untouched untracked `SMOKE-P0-2026-11-23.md`; local status REPORTED, not independently observed. ChatGPT independently inspected pinned GitHub sources. No application tests, browser reproduction or AWS inspection performed.

| Operation / finding | Evidence | Assessment |
| --- | --- | --- |
| Manual Add | [main.py L1368–1414](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/backend/app/api/main.py#L1368-L1414), [manual_items.py](../../../backend/app/domain/plans/manual_items.py) | VERIFIED static P0: legacy direct insertion bypasses change classification/audit/pending-decision protection; repair by Phase A release (server block if temporarily disabled). |
| Replacement | Codex A0; [TripAppState.jsx L1296–1326](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/trip/src/final/TripAppState.jsx#L1296-L1326) | Structured patch exists; no effective active legacy optimistic write contract. |
| Time/day/duration/remove | Codex A0; [API](../../../backend/app/api/main.py) | REPORTED UI relies on AI flow; structured patch supported. Direct UI/drag not yet implemented. |
| Booking | Codex A0 | Existing direct PATCH with history/notice REPORTED; verify compatible locks/permissions. |
| Structured change | [main.py L2738–2858](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/backend/app/api/main.py#L2738-L2858), [change_proposal.py](../../../backend/app/domain/transactions/change_proposal.py), [kernel.py](../../../backend/app/domain/transactions/kernel.py) | VERIFIED static P0: default legacy ignores revision/idempotency; existing protected path explicitly limited, production gate and signing material dependencies; other writers outside coverage. |
| Plan read/poll | [main.py L839–866](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/backend/app/api/main.py#L839-L866), [TripAppState.jsx L498–517](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/trip/src/final/TripAppState.jsx#L498-L517) | VERIFIED snapshot lacks revision; 5s polling and no response ordering reported/static; possible late GET overwrites newer state, browser reproduction NOT RUN. |
| Option C | [models.py](../../../backend/app/db/models.py), [itinerary_revision_trigger.py](../../../backend/app/db/itinerary_revision_trigger.py) | VERIFIED static distinct approval epoch/triggers; integrated PostgreSQL regression NOT RUN. |

A0 accepted; no need to repeat whole assessment. V2 requires narrow incremental inspection of item approvals, membership policy, existing Vote/DecisionRound/settledness, constraints, all materially affected writers, current API and release compatibility. Real PG concurrency, authorization/guest/cross-trip, privacy, Option C and frontend flows remain NOT RUN for V2.

## 4. Task-based delivery

| Task | Status | Scope / acceptance |
| --- | --- | --- |
| A0 | ACCEPTED | Existing assessment above, no repeat. |
| A1 — Direct editing | BACKEND COMPLETE — FRONTEND INTEGRATION PENDING | Direct typed API, Manual Add cutover, Plan revision/idempotency, audit, final-state batch scheduling, modified-content constraint checks, and focused PostgreSQL evidence are recorded above. Frontend integration must retain the revision and implement the documented stale-response guard; use polling. |
| A2 — Approval + protection | PLANNED | Confirm remaining product defaults while A1 develops; implement versioned likes, majority protection, Organizer reset/Booked retention and notification, request modification, offline summary; freeze old flow creation, retain completion for kept pending data. |
| B — Realtime | PLANNED | SSE + PG NOTIFY after safe writes; frontend client/recovery. |
| C — Integration & release | PLANNED | One focused integrated smoke, required CI and existing authorized release path; no mandatory separate A3 or per-task release. |
| P0-V — Activation verification (parallel) | OPEN | One controlled-account funnel smoke and persistence/dedup check; not a blocker to local A1/A2. |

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
| Source seams | [PlanFeature](../../../trip/src/final/plan-feature/PlanFeature.jsx), [interaction runtime](../../../trip/src/final/plan-feature/usePlanInteractionRuntime.js), [assistant flow](../../../trip/src/final/plan-feature/useAssistantChangeRequestFlow.js), [TripAppState](../../../trip/src/final/TripAppState.jsx), [session-runtime](../../../shared/session-runtime/), [navigation policy](../../../shared/trip-navigation-policy/), [orchestrator](../../../backend/app/domain/decisions/orchestrator.py), [constraint engine](../../../backend/app/domain/constraints/engine.py) |
| Local dev / AI | [Backend README](../../../backend/README.md), [Local dev](../../../backend/LOCAL_DEV.md), [AI engineering](../../../AI_enhanced/README.md), [Agent map](../../../backend/app/agents/AI_AGENT_SUMMARY.md) |
| Option C dependency | [Design](../../designs/option-c-invite/README.md), [Closeout](../../delivery-records/option-c-invite/README.md), [Activation funnel](../../analytics/activation-funnel.md) |
| Release | [AWS index](../../../AWS/README.md), [Workflow inventory](../../../.github/workflows/README.md), [CD01](../../../.github/scripts/cd01/README.md) |
| History | [November decision and Dec 9 lean addendum](DECISION-HISTORY-2026-11-23.md), [original immutable record at source baseline](https://github.com/shnnzdx/Cadensy/blob/62d7886fb3fb71ace48cab10d5ef2faddbc1122c/application_docs/decisions/2026-11-23-governed-realtime-collaboration-decision-log.md) |

**Documentation rule:** each active task gets one living home; do not create a second feature roadmap elsewhere. Global product and architecture remain shared contracts, not copied task files. Historical evidence stays identifiable and is never rewritten to imply implementation success.
