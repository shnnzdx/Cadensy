# Cadensy — Governed Real-Time Collaboration (V2)

**Single living task home / 共同治理与实时协作**  
Updated: 2026-12-09 (America/Chicago).  
Status: Owner-directed V2, PM review received; A0 accepted. A1 backend is complete on `codex/a1-direct-editing` at `a50acaac93dfd9691654148b5ec73d3995d02cb8`. A1 frontend canvas is implemented on `codex/a1-frontend-canvas` (see the frontend evidence below).  
**Current development context: small pre-launch team, zero real users (Owner-confirmed 2026-12-09).**  
Next: A1 direct editing. A1 contract design is the first part of implementation, not a separate approval stage.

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

### A1 implemented API contract — local branch `codex/a1-direct-editing`

**EXECUTED-PASS (local PostgreSQL, 2026-12-09):** the direct-edit API below is implemented from Main base `e583f9f5f181559e58af4b8244afe90ed0a9e351`. The focused A1 follow-up also passed for final-state batch scheduling, modified-content constraint inputs, and the active legacy AI/Booking writers listed below. It is local code/test evidence only: no PR, merge, deployment, production feature gate, AWS operation, or production migration occurred.

- `GET /api/trips/{trip_id}/plans/current` now returns `plan_revision`. This is the conditional-write token; it is distinct from `itinerary_revision`, which remains the Option C final-approval epoch.
- `POST /api/plans/{plan_id}/direct-edits` is the authoritative A1 endpoint for ordinary typed edits. It requires `Idempotency-Key` and `X-Expected-Plan-Revision`; all operations commit or roll back together.
- `POST /api/plans/{plan_id}/items` remains for the existing Manual Add caller, but now delegates to the same direct-edit transaction and requires the same two headers. The previous header-free legacy insertion path is no longer reachable from this route.
- Ordinary editable items write `PlanChange(origin="direct_edit")` without an AI conversation, provider call, Notice, Round, or Confirm. Booked/settled items, hard constraints, schedule conflicts, and incompatible pending decisions are rejected without mutation. Membership and Trip ownership are checked under the write transaction; Organizer, Participant, and Guest are all eligible for ordinary edits.
- The implementation uses the existing `Plan.revision`, `MutationIdempotency`, `PlanItem` triggers, constraint classifier, pending-decision guard, and manual-gap validator. Its SHA-256 request fingerprint is a retry-consistency value, not a credential or new secret. No schema migration is added or required for this local implementation.

#### A1 focused follow-up: batch and constraint semantics

- A multi-item `update`/`delete` batch preflights pending-decision, protected-item, and hard-constraint policy against the requested final values, then checks scheduling once over the final active itinerary. Therefore two ordinary activities may exchange times and several may rotate times even when the request-order intermediate state overlaps. A real final overlap returns `409 schedule_conflict`; the route rolls back every operation and does not advance `plan_revision`.
- Budget is checked from the final batch when every surviving active item has a known `price_per_person`: the writer sums those prices and supplies that value to `classify_change`; a successful direct price/add/delete change also keeps `Plan.estimated_total_per_person` aligned with that known/unknown result. If any surviving item price is unknown, including a Manual Add with no price input, the final total is explicitly unknown and no stale `Plan.estimated_total_per_person` is substituted as proof.
- Time, duration, date, and `tags` use the direct patch's actual post-edit values. Persisted `date_range` constraint JSON is converted to dates before classification; direct `avoid_tag` changes are therefore checked correctly. The direct patch does not accept `is_meal` or `dietary_tags`, and title/place text is not a reliable source of those facts, so replacement cannot infer a new dietary classification.
- No route-distance engine is introduced. Direct edits pass walking distance as unknown (`None`), rather than treating the old `0.0` default as a measurement; required `walk_limit` remains **UNKNOWN/DEFERRED** until a trusted per-day route total exists.

#### Frontend handoff

Use the existing session runtime for bearer and Trip identity headers; the frontend must add only the two mutation headers below and must not assemble auth/session headers itself.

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

The accepted operations are:

| Action | Required fields | Effect |
| --- | --- | --- |
| `update` | `item_id`, nonempty `patch` | Change time, duration, date, title/place replacement, price, map facts, or tags. Time/day positioning defines agenda order. |
| `add` | `title`, `after_item_id`, `before_item_id`; optional `start_hour` | Insert a manual activity into a valid adjacent gap. |
| `delete` | `item_id` | Remove an ordinary editable item. |

All listed operations form one transaction. For a batch of existing-item updates/deletes, the final active itinerary, rather than request-order transient placement, decides schedule validity; Manual Add retains its explicit adjacent-gap validation. A frontend drag that needs more than one field/activity adjustment should submit one `operations` array; preserve the user draft on any `409`, refresh the authoritative Plan, and never blind-retry with its new revision.

```json
{
  "plan_id": "plan_id",
  "plan_revision": 8,
  "items": [{"id": "plan_item_id", "start_hour": 11.5}],
  "deleted_item_ids": []
}
```

Relevant errors are `428` for a missing protocol header, `422` with `invalid_direct_edit` for an invalid patch/date, and `409` with one of `stale_plan_revision` (including `current_plan_revision`), `idempotency_key_conflict`, `pending_decision`, `protected_item`, `hard_constraint`, or `schedule_conflict`. Repeating the exact request with the same idempotency key replays the original success response without another write.

Frontend implementation needs to retain `plan_revision` from the current-plan response, generate one retry-stable key per user mutation, and send those headers through its existing action/request seam. In the checked current client, `TripAppState.refreshPlan` does not retain `plan_revision`, and its existing Manual Add call sends neither required header; Frontend Section must add both before exposing that route again.

A direct-edit success payload is a mutation acknowledgement, not a replacement Current Plan snapshot. An idempotency replay intentionally returns its original `plan_revision`, which can be older than a later AI or Booking write. Do not replace `days` from that response. Refresh `GET /api/trips/{trip_id}/plans/current` after a successful mutation and discard any late/current-plan response whose revision is older than the retained revision. Existing legacy AI notice applies (`POST /api/plans/items/{item_id}/changes`) and Booking state changes (`PATCH /api/plans/items/{item_id}/booking`) remain header-free for compatibility, but now advance `Plan.revision` when they actually change the item so a subsequently submitted direct edit receives stale `409` instead of silently applying to an old snapshot. No broader legacy-writer migration is included.

#### A1 evidence and remaining scope

| Evidence | Status |
| --- | --- |
| Ordinary time edit, revision read/advance, retry replay, stale `409`, add/delete, date/duration/replacement, manual-add cutover, hard constraints, pending decisions, booked/settled protection, rollback, Organizer/Participant/Guest scope, cross-Trip denial, PostgreSQL concurrent writers, and direct-edit Option C revision trigger | **EXECUTED-PASS** — 23 tests in `backend/tests/test_direct_plan_edits.py` on disposable local PostgreSQL. This includes final-state two-item exchange, three-item rotation, final-conflict rollback, final-known-price budget rejection, stored date-range and tag checks, legacy AI change/Booking revision advances, and historical idempotency replay. |
| Existing protected manual writer and Option C final-plan PostgreSQL regression | **EXECUTED-PASS** — 15 tests in `backend/tests/test_protected_manual_plan_item.py` and `backend/tests/test_option_c_final_plan_postgres.py`. |
| Full backend suite, browser interaction, AI provider behavior, AWS/live database/deployment verification | **NOT RUN**. |
| A2 item approvals/consensus protection, Organizer protected override, direct booking writer migration, legacy AI/decision writer cutover, frontend late-response handling, and SSE | **DEFERRED** to their assigned scopes. Existing AI and Booking routes remain available and now make their successful legacy item mutations visible through `Plan.revision`, but they are not migrated to the A1 request protocol. |

**A1 backend implementation: COMPLETE. Frontend canvas: implemented on `codex/a1-frontend-canvas`, stacked on this backend commit.** Ordinary direct edits go through `POST /api/plans/{plan_id}/direct-edits`. The existing assistant flow remains the path for conversational changes and is not used for canvas drags, time entry, replace, remove, or manual add.

#### A1 frontend canvas — `codex/a1-frontend-canvas`

Recorded 2026-12-09. Draft PR [#77](https://github.com/shnnzdx/Cadensy/pull/77), stacked on backend draft [#76](https://github.com/shnnzdx/Cadensy/pull/76). Base is backend commit `a50acaac93dfd9691654148b5ec73d3995d02cb8` (verified locally and on `origin/codex/a1-direct-editing`; it had not moved). The design record was read from `origin/main` (`fd72ba8`, PR #75); it is not on the backend branch. Backend's reported 38 PostgreSQL tests are **REPORTED**, not re-run here. This change does not modify backend code.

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

**Backend dependency — Manual Add gap, not a frontend workaround.** Current `POST /api/plans/{plan_id}/items` still requires `after_item_id` and `before_item_id` plus a legal 30-minute gap. Empty days and first/last positions are a backend contract gap. The canvas keeps Add stop between two existing stops only. Unknown replacement price and obsolete place metadata clearing still need later Backend coordination. Do not invent a second write path.

**CI.** Push `09dac41` ran Frontend — Regression and Builds **SUCCESS**. Backend Legacy Full Regression **FAILURE** (60 failed, 1426 passed, 10 warnings) matches backend commit `a50acaa` and is outside this frontend repair. This pass does not modify backend tests or workflow gates.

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
| Full frontend `npm test` | **EXECUTED-PASS** — vinext build + `frontend/tests/*.test.mjs`, 244 passed locally on the recovery-path closure (241 on the F10–F13 pass at `628540d`). Backend legacy regression on this branch and on backend commit `a50acaa` both failed (`60 failed, 1426 passed`); that suite was not changed and was **NOT RUN** locally. |
| `cd frontend && npm run build:trip-preview` | **EXECUTED-PASS** — recovery-path closure rebuilt `frontend/public/trip-app/assets/index-CsU7hpf_.js`. |
| A2 approval, organizer override, SSE, presence | **DEFERRED** |

Frozen boundaries kept: `PlanFeature.jsx` remains the public Plan entry, `usePlanInteractionRuntime` coordinates selection and calls `useItineraryCanvas`, `TripAppState` owns the plan, revision, direct-edit submission, and refresh, `TripMap` owns markers, and the assistant flow is not on the direct-edit path. Session and navigation packages were not changed.

## Realtime (B)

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
| A1 — Direct editing | BACKEND COMPLETE — FRONTEND CANVAS IMPLEMENTED, NOT MERGED | Direct typed API and the frontend Interactive Itinerary Canvas are recorded in this file. Frontend evidence is local only: no merge, deploy, or production migration. |
| A2 — Approval + protection | PLANNED | Confirm remaining product defaults while A1 develops; implement versioned likes, majority protection, Organizer reset/Booked retention and notification, request modification, offline summary; freeze old flow creation, retain completion for kept pending data. |
| B — Realtime | PLANNED | SSE + PG NOTIFY after safe writes; frontend client/recovery. |
| C — Integration & release | PLANNED | One focused integrated smoke, required CI and existing authorized release path; no mandatory separate A3 or per-task release. |
| P0-V — Activation verification (parallel) | OPEN | One controlled-account funnel smoke and persistence/dedup check; not a blocker to local A1/A2. |

A1 can ship independently only if useful: preserve existing settled/booked/pending protections until A2, no exposed bypass. Prefer one coordinated V2 release if it avoids extra transitional code/testing; there are no real users awaiting A1. A1 alone uses polling, not instant cross-client sync. No forced separate A0.1, A3, design or QA PR; merge tasks or PRs when simpler. Use contract-first collaboration: frontend design/mock now, actual API as each slice lands.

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

Next Codex assignment: A1 once authorized locally. Reuse A0; inspect the actual seam, choose the simplest revision/idempotency approach, provide frontend API and implement one working direct-time slice; extend related edits and manual-add with focused tests. Do not pause for a separate architecture packet or A2 policy closure. Ask only if a concrete material blocker, external expense or destructive operation needs an Owner decision. Update this README with affected files/commit/PR, actual tests, risks and next step; VERIFIED / REPORTED / EXECUTED-PASS / NOT RUN / UNKNOWN / DEFERRED. No source or database change made by this document update.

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
