# Collaborative Workspace V2

*Independent cards. Natural editing. Shared decisions.*

Status: **CW-01/#112 and CW-02/#113 merged. CW-03 is draft PR [#114](https://github.com/shnnzdx/Cadensy/pull/114). Canvas and Product Wide Chromium acceptance passed; CI passed for implementation HEAD `87cb1bb` ([run 49455006421](https://github.com/shnnzdx/Cadensy/actions/runs/49455006421)). No production migration or release.**
Updated: 2026-12-14 (America/Chicago). CW-03 base: [1391e05](https://github.com/shnnzdx/Cadensy/commit/1391e05fff9053490c74a3358f655710d2616c1f), the CW-02 merge commit.

[Application index](../../README.md) · [Engineering Harness](../../../harness/README.md) · [Planner workstream](../../../AI_enhanced/next-generation-agent/README.md) · [Prior governed collaboration](../governed-realtime-collaboration/README.md)

This is the single living task home for **CW**: product direction, technical design, task contracts, handoff and evidence. Keep the historical v0.3.5 collaboration and v0.4.0 records unchanged. Update actual product/architecture contracts and Harness entries when implementation changes their behavior, not to imply that this proposal is already running.

## 1. Scope and parallel ownership

Two workstreams proceed in parallel; neither is a prerequisite for starting the other.

| Track | Owns | Does not own |
| --- | --- | --- |
| PA — Planner Agent | Agent research, tools, context, candidate itinerary, independent planning validation and explicit authorized product integration | Live human editing, card ordering, drag, UI persistence |
| CW — Collaborative Workspace | After the initial authoritative itinerary exists: independent cards, editing, collaboration, governance, final validation/export | Planner prompts, providers, framework, tools, task state, agent reasoning |
| Shared boundary | Typed candidate-to-authoritative-plan initialization, read projection, membership, privacy, version fencing and persistence integration | Uncoordinated schema/API changes or two authoritative writers |

The existing Planner generation path remains usable while PA evolves. CW uses deterministic synthetic fixtures and the existing generator boundary; do not wait for PA-04 or call a paid provider. PA must not need to know UI card order internals. PA candidate artifacts, task/checkpoint state and authoritative workspace are distinct. No planner tool receives direct mutation rights. Existing Chat suggestion/preview/authorized apply contracts remain; any changed read or apply seam is coordinated, not a Chat redesign.

Read [Planner design](../../../AI_enhanced/next-generation-agent/PLANNER_AGENT_DESIGN.md), especially PA-04 integration. At the pinned baseline PA-02C has merged, not PA-04. Recheck current main and open PRs before each slice. Separate branches and isolated worktrees/local databases; avoid editing the other track's files. Coordinate changes to shared models, Alembic head, generator/publication seam, API schemas, approval triggers, dependency lock and CI before committing; prefer one agreed integration owner for each shared change. No competing migration heads, stale lockfile rewrites or blind conflict resolution. If main moves, rebase/merge main safely per repo policy and revalidate affected paths. No broad lock on unrelated work.

## 2. Owner decisions and product contract

| ID | Decision |
| --- | --- |
| CW-D01 | AI generates the initial plan; humans then edit freely. Ordinary edits do not call an agent or start votes. |
| CW-D02 | Independent TimeCard and ActivityCard identities, ordering and editing. Moving a time card does not move an activity card; moving an activity does not rewrite a time value. No permanent one-to-one binding. |
| CW-D03 | Remove Duration from the frontend user editing/display surface; **retain backend duration and existing Planner duration semantics**. Do not delete the field, backfill arbitrary durations or change PA contracts merely for this UI change. |
| CW-D04 | Overlap is advisory while collaborating: save normally and show persistent relevant warnings. After all eligible members approve the same itinerary version, validate; blocking conflicts prevent final export. |
| CW-D05 | First successful server commit wins for concurrent edits to the same card/semantic target. Later sequential edits based on current state are valid. Independent edits succeed when their actual prerequisites remain valid. No silent stale overwrite. |
| CW-D06 | Protected activity cannot be edited by an unauthorized member, including an edit started before protection. Keep existing explicit Organizer Protected Edit/booking/request semantics unless Owner changes them. Presence is not a lock. |
| CW-D07 | Local editing immediate, automatic save on completed input/drop, silent remote sync, card-level feedback. Offline is read-only; no new offline mutations or deferred offline replay. Recover already-sent unknown outcomes safely. |
| CW-D08 | Prefer Fractional Indexing; validate concrete library and ordering contract. Card-level OCC + semantic operations, PostgreSQL short transactions and idempotency. |
| CW-D09 | React + TanStack Query + Zustand (and local React state); gradual responsibility separation. Choose dnd-kit or Pragmatic Drag and Drop by real comparative experience, not reputation. |
| CW-D10 | Keep HTTP + SSE + PostgreSQL LISTEN/NOTIFY; adopt scoped snapshot invalidation and PostgreSQL presence. Defer WebSocket, Redis, Liveblocks, full delta engine, OT/CRDT unless real evidence changes the need. |

Core business stays in Cadensy. Mature tools handle generic infrastructure. Preserve privacy, trip isolation, truthful booking, constraints and membership. Ordinary overlap is the explicitly changed rule, not permission to remove unrelated hard constraints. Current product styling and the frozen navigation/session/PlanFeature seams remain.

## 3. Observed baseline and change surface

Static source review at [9351dfd](https://github.com/shnnzdx/Cadensy/commit/9351dfda2cd36cdcdc3bb104f4091b49d6638da7); comparison to c8d5551 shows intervening changes confined to Planner modules/docs/tests and backend dependency lock.

| Current seam | Implication |
| --- | --- |
| [models.py](../../../backend/app/db/models.py), PlanItem has time/date/duration/content/version | Separate time identity and order from activity identity; retain existing approval/comment/booking relationships where possible. |
| [direct_edits.py](../../../backend/app/domain/plans/direct_edits.py), [classification.py](../../../backend/app/domain/plans/classification.py) | Plan-level OCC and final-state overlap rejection; replace only relevant semantics, keep hard constraints, transaction and retry guards. |
| [generator.py](../../../backend/app/domain/plans/generator.py), [API](../../../backend/app/api/main.py) | Current generation writes PlanItem; add a narrow initialization/projection seam, audit all affected consumers. |
| [item_approvals.py](../../../backend/app/domain/plans/item_approvals.py), [final_plan.py](../../../backend/app/domain/trips/final_plan.py), [itinerary revision trigger](../../../backend/app/db/itinerary_revision_trigger.py) | Existing content-version approval and final revision; extend to effective schedule changes, do not conflate approval with validation/export. |
| [TripAppState](../../../trip/src/final/TripAppState.jsx), [Canvas](../../../trip/src/final/plan-feature/ItineraryCanvas.jsx), [directEditContract](../../../trip/src/final/plan-feature/directEditContract.js), [Canvas hook](../../../trip/src/final/plan-feature/useItineraryCanvas.js) | Shared state and single in-flight writes; time input submits on change, activity swap rewrites start_hour. Move to independent order and local drafts. |
| [Realtime runtime](../../../backend/app/realtime/runtime.py), [notifications](../../../backend/app/realtime/notifications.py) | Existing transaction-aware coalesced invalidation and SSE recovery; keep, refine scopes without losing notifications. |

## 4. Target architecture

```mermaid
flowchart TD
    P["Planner candidate"] --> I["Authorized initial-plan adapter"]
    I --> D["Cadensy domain transactions"]
    U["React workspace"] --> Q["TanStack Query / Zustand / drag adapter"]
    Q --> E["Editing runtime"]
    E -->|HTTP commands| D
    D --> B[("PostgreSQL: cards, governance, revisions")]
    B -.->|Post-commit NOTIFY| S["SSE scoped invalidation"]
    S -.-> Q
    Q -->|Authorized snapshot reads| D
    D --> V["Projection / final validation / export"]
    classDef primary fill:#254963,stroke:#254963,color:#FFFFFF,stroke-width:1px;
    classDef app fill:#E8F0F3,stroke:#8FAFB9,color:#254963,stroke-width:1px;
    classDef neutral fill:#F7F9FA,stroke:#D7E0E3,color:#526775,stroke-width:1px;
    class D primary;
    class I,Q,E,S,V app;
    class P,U,B neutral;
    linkStyle default stroke:#6F919E,stroke-width:1px;
```

*FIG CW-01 — Logical ownership; not a deployment topology or implemented state.*

### Data and projection (CW-00 contract)

Target logical model (not exact ORM schema): existing Plan owns two independently ordered collections per trip day. TimeCard: stable id, plan id, day, local time, position key, edit version. ActivityCard: stable id, plan id, day, position key, edit version, existing activity metadata including estimated duration, approval/content version, protection and booking. Prefer retaining PlanItem identity/table as the activity storage if that yields the smallest correct migration; independent entities do not require renaming every table. No live dual authority. Legacy start_hour may be retained only as explicit compatibility/projection data during cutover, never independently writable from both paths.

**Proposed domain defaults for Owner review in this PR (not previously confirmed):**

- Project by same-day visual order: pair nth time with nth activity, using each lane's independent rank, not chronological sort or permanent foreign-key association. Moving cards changes projection, not the other lane's stored values. Missing/unmatched cards remain visible and editable; no implicit pairing across days or silently dropped cards. Warn and block final export while ambiguous/unmatched. One time per activity in the initial slice; additional grouping semantics deferred.
- Keep backend duration as an estimated planning fact; do not expose or mutate it through ordinary frontend duration controls. Use known positive estimates for advisory interval overlap (half-open intervals; adjacent end/start is not overlap), duplicate assigned start times and invalid ordering as appropriate; distinguish known overlap from uncertain feasibility when estimate is missing. Missing duration is not zero or invented. Proposed final gate: known overlap, missing pairing, duplicate start and decreasing chronological order block export; unknown interval evidence is explicitly reported and blocks if it prevents checking a required conflict. No unverified feasibility claim. Validate day bounds, dates and existing hard constraints independently.
- Protection applies to effective activity content **and projected day/time/order where material to the approval/booking**. Compute before/after projection for relevant activities under transaction. Reject ordinary writes that indirectly change protected scheduling through another card insertion, deletion or move; explain the affected protected activity. Organizer uses existing explicit protected-edit semantics, resets relevant votes and retains actual booking facts. Never falsely claim external reservation changed. Preserve unrelated approvals. If Owner wants different projection/unknown/protection semantics, adjust CW-00 before CW-01 rather than guessing during implementation.

### Fractional ordering

Use a proven variable-length string-key implementation (candidate [Python](https://github.com/httpie/fractional-indexing-python), [JS](https://github.com/rocicorp/fractional-indexing)); verify compatible version/license/dependency closure, key generation, ordering and PostgreSQL collation. Backend owns persistent keys; front end only previews order. Scope by plan + day + card kind. Unique rank within scope (or explicit deterministic collision contract); generate between validated anchor IDs inside a short serialized transaction. Validate source and destination, handle deleted/moved anchors with explicit conflict when intent is no longer safe. Distinct insertions into same gap can both succeed if intent is preserved; deterministic ordering. Use case-sensitive bytewise order consistently in DB/JS; no float midpoint. Test repeated gap insertion, ends, identical times, concurrent inserts and rebalance. Internal key compaction must not change displayed order or invalidate approvals merely due to key representation; protect stale moves when anchors change. Prefer simplest bounded maintenance; no speculative background worker.

### Revision and write contract

Preserve separate responsibilities: workspace revision for committed snapshot freshness; card edit version for conflict preconditions; activity content version for approval; itinerary revision for all material projected schedule changes/final approval. Audit trigger coverage for new tables, membership changes and other writers. No unrelated global revision rejection for ordinary independent edits. A short existing Trip/Plan lock may remain initially; serialize competing governance/writes using a consistent lock order.

Commands: create/update/move/delete TimeCard; create/replace/move/delete ActivityCard; existing approval, protected edit and booking through their authorized seams. Suggested request shape (not final route/name): `{"action":"move_activity_card","card_id":"a1","expected_version":7,"target":{"day_date":"2026-12-20","before_card_id":"a3"}}`. Capture versions at edit start; include relevant target/anchor preconditions as needed. Never silently substitute latest version for stale user intent. Atomic batches validate all touched objects, projected effects, current membership and protection; validate at commit. Preserve audit and revision updates in the same transaction. Replays of identical accepted requests use original scoped idempotency key/fingerprint and result; reject changed payload under same key; only unknown outcome retries same key within retention. Fresh edits use fresh keys. Acknowledgements do not overwrite newer snapshots. Return machine-readable conflicts, current scoped state and actionable user feedback without private data. First commit means first successful transaction, not first mouse click.

### Frontend and drag

Keep [PlanFeature](../../../trip/src/final/plan-feature/PlanFeature.jsx) public boundary, [usePlanInteractionRuntime](../../../trip/src/final/plan-feature/usePlanInteractionRuntime.js) and existing drawer ownership; evolve internals rather than adding bypasses. Shared navigation/session runtime owns identity and route policy.

- TanStack Query owns confirmed remote snapshots, cache, query invalidation and mutation lifecycle. Zustand owns selected/active objects, shared drafts and pending overlays keyed by trip/plan/card identity. React local state/refs handle short-lived local UI/gesture coordinates. Never duplicate authoritative remote plan in two stores. Clear scoped state on trip/session change or permission revocation; fence late responses.
- Input updates local draft synchronously, commit valid changed value on Enter/blur (deduplicate both); Escape cancels. Drop commits exactly one logical move; cancelled gesture makes no write. No Duration input/control or write intent; preserve backend values. Keep stable object IDs, avoid remount/scroll jump and do not overwrite drafts or unrelated drag state with SSE refresh.
- Domain executor keeps immutable operation, original preconditions, idempotency key and status. Queue local intents without blocking input; serialize dependent writes, allow independent operations after safety checks. Only coalesce unsent compatible intents. Explicit conflict retains draft and current value; user reviews/reapplies with fresh preconditions. On failure remove only own optimistic overlay, never roll back other members' updates. No new writes while offline, no automatic replay of newly created offline intents; cached read-only view indicates staleness (offline cold-open is not guaranteed until verified). Preserve unknown sent request recovery.
- Compare dnd-kit and Pragmatic DnD in identical isolated prototypes, same tokens/data/layout/gesture behavior. Keep adapter small; only winning dependency ships. Default candidate interaction is insert/reorder, not swapping time fields. Dedicated handle, source placeholder, lifted preview, clear insertion indicator, smooth drop/cancel, auto-scroll, cross-day move, keyboard/touch and text selection. Compare user feel, frame-time distribution/dropped frames, long tasks and stability under unrelated remote updates on representative desktop/mobile. No preselected winner. Owner experience decision after both demos; correctness/accessibility gates first.

### Realtime and Presence

HTTP writes/read, SSE post-commit invalidation, snapshot recovery. Scope by workspace, members, approvals/updates, presence as actual dependencies require. Union pending scopes in coalescer or degrade safely to trip-wide invalidation; never drop distinct scope because queue is full. Reconnect subscribes then refetches authoritative state, handles missed messages, trip/plan identity and monotonic version fences. Preserve authorization on subscription and before notification/heartbeat; no private payload. Keep polling fallback until recovery evidence justifies tuning.

PostgreSQL temporary presence table per trip + membership + session, card kind/id, expiry and server timestamp. Start/renew/end via authenticated HTTP; read only authorized unexpired sessions; SSE presence scope independent of plan. Initial candidate heartbeat 10s / TTL 30s; expire locally and on query, bounded cleanup of expired records, no busy mouse broadcast. Refreshing a heartbeat must not invalidate entire plan or advance business/approval revisions. Multiple tabs, revoked members, deleted cards and reconnect handled. No edit lock.

### Finalization

Write validation rejects unauthorized/invalid/concurrent/protected or other independently enforced hard constraint failures, not ordinary overlap. Advisory validator derives current conflict list and displays beside affected cards until resolved. Final readiness separates unanimous current eligible-member approval from independent final validation and export readiness. Server evaluates approved itinerary revision and current membership, records/binds successful validation to that exact version; export uses immutable validated projection or a short atomic revision fence. Any material change invalidates old readiness; validation failure returns to edit, no final export. Preserve invitation lifecycle contract unless Owner approves separate change; finalization failure must not make editing inaccessible. Do not present a valid draft or approved-but-conflicted plan as finalized.

## 5. Development tasks and acceptance gates

Use one useful vertical slice at a time. Status here is planned, not implementation evidence. Task IDs CW-00 to CW-07 are separate from PA IDs.

| ID / status | Work and dependencies | Acceptance / handoff |
| --- | --- | --- |
| CW-00 — REVIEW | This design, projection/protection defaults, source dependency inventory, coordinate PA boundary; no code. | Owner reviews domain defaults and architecture; identify exact implementation owners and shared paths before schema work. |
| CW-01 — MERGED in PR #112 | Independent card persistence, rank implementation, migration, initializer and projection. | Accepted head `bd13ac5`; merge commit `12cff8d`. PR #112 records 12 passing checks. No production migration or release. |
| CW-02 — MERGED in PR #113 | Semantic card commands and snapshot, card OCC, ordered moves, projection governance, advisory conflicts, and legacy read/write compatibility. | Accepted head `b43928c`; merged into Main at `1391e05`. Stabilization evidence is recorded below; no production migration or release. |
| CW-03 — IN PROGRESS | Gradually extract workspace Query/Zustand state, preserve session/navigation/Plan boundary and legacy callers until switched; remove Duration UI in bounded slice. | Stable cache ownership, scoped session clear, no duplicate authority, input state not lost, existing flows/build and preview integration pass. No unrelated UI redesign. |
| CW-04 — after CW-00; isolated prototype can parallel CW-01/03 | Drag A/B using same fixture and domain intent adapter; compare actual browser behavior. | Two reproducible demos, same device/browser/fixture, record metrics plus Owner preference; test keyboard/touch/cancel/scroll; choose one, remove losing dependency. |
| CW-05 — after CW-02/03/04 | Wire winner, drafts, optimistic overlay, automatic commit, queue and conflict recovery. | Two-member browser scenario with latency, failed/unknown save, duplicate Enter/blur, no flicker/draft loss, independent cards and no write on cancel/offline. |
| CW-06 — after CW-02; integrate CW-05 | Scoped SSE, presence TTL and recovery, safe coalescing and permission rechecks. | Cross-process PostgreSQL notification + SSE, multi-scope burst, reconnect/missed notifications, revoked membership, presence expiry and no business revision bump. |
| CW-07 — after CW-05/06 | Final validation/export gate, projection-based governance, coordinated cutover, end-to-end acceptance. | Approval/validation/export same version, overlap blocks export but not editing, new edits invalidate readiness, migration/release plan and required CI; no deployment without authorization. |

Backend estimated duration stays throughout these tasks. Existing route/fixture names are not required to survive changed semantics, but invariant coverage must. Do not implement all tasks in one PR. A single short task report per meaningful increment suffices; do not create a new review packet for each routine change.

### CW-01 implementation record — 2026-12-14

Original base: `ba02694`. Final integration base: `d9bfd0d` (Planner PA-02D merge #111). Local branch: `feat/cw01-independent-card-foundation`. No Planner Agent prompt, tool, provider, runtime, or planning algorithm was changed.

`PlanItem` remains the ActivityCard persistence identity, preserving its approval, booking, comment, history, chat-reference, and duration relationships. It now has independent `position_key` and `card_version`; new `TimeCard` rows contain their own ID, plan/day, time value, position key and card version, with no TimeCard-to-PlanItem foreign key. The deterministic projection pairs same-day card lanes by position-key rank and returns explicit `activity_without_time`, `time_without_activity`, and `duplicate_time_value` issues instead of dropping cards. `duration_min` remains a backend activity fact.

Server ordering uses `fractional-indexing==0.1.3`, the installable PyPI Python port, under its CC0-1.0 license. The upstream repository documents a newer v4 source line, but that version was not available from PyPI during this implementation; default Base62 keys remain compatible with the reference JavaScript format. Keys are validated and bounded to 128 characters; PostgreSQL uses `C` collation and tests compare its order with Python ASCII ordering. CW-02 owns anchor conflict handling, card-level OCC, concurrent same-gap behavior and any rebalance command.

Migration `aa1c0d1e0001` extends the sole Alembic line from `e5f6a7b8c9d0`. It deterministically assigns every legacy activity a key by `(plan, day, start_hour, id)`, but creates TimeCards only for active (`settledness != removed`) activities. It retains activity IDs and related rows, preserves duplicate time values, installs uniqueness/indexing on card positions, cascades TimeCard cleanup when a Plan is deleted, and aligns migration/create-all itinerary and realtime triggers. `workspace_cards_initialized` distinguishes an intentionally empty independent lane from a plan awaiting one-time conversion; repeated publication appends only the explicit new batch and never reorders existing cards. Recovery is explicitly forward/snapshot based: this migration raises on downgrade rather than falsely discarding independent-card data or leaving historical trigger definitions mismatched.

Planner initialization writes one explicit new `PlanItem` batch and initializes the corresponding independent lanes in the same transaction. The initializer's supported precondition is an uninitialized Plan's initial active batch, or a later explicit batch of newly persisted rows; it does not claim arbitrary repeated-batch idempotency. The demo upsert uses that same boundary: it initializes its initial batch once, appends only rows newly created by a later seed run, and does not recreate intentionally deleted TimeCards or reorder established activity lanes. The current direct-edit route remains a temporary legacy compatibility adapter: it initializes old nonempty plans once, marks an empty Plan initialized when its first manual add atomically creates both rows, and derives—not stores—a rank pairing when its old combined time/date/delete behavior is used. Current read shapes remain unchanged until CW-02 publishes the card command/snapshot API.

**VERIFIED:** closeout targeted PostgreSQL regressions: `pytest tests/test_direct_plan_edits.py::test_first_manual_add_initializes_an_empty_workspace_once tests/test_workspace_cards.py tests/test_upsert_demo_seed.py tests/test_activation_events.py -q` (26 passed); migration, V040 schema/release, Planner PA-02D and Planner application tests (35 passed); and Engineering Harness `plan.direct-editing` (frontend 29 passed; backend 47 passed). Full local backend regression: `1172 passed, 1 deselected` (the existing `jq`-dependent delivery-safety test is not runnable in this Windows environment). [GitHub CI run 49414165227](https://github.com/shnnzdx/Cadensy/actions/runs/49414165227) passed all six gates: full backend regression, frontend regression/builds, migration-runner image proof, production Pydantic image proof, documentation links, and change classification. The new lifecycle regression reproduces the prior empty-Plan add followed by edit conflict, then proves the marker is set and only one TimeCard exists. Projection coverage proves removed activities are excluded, mixed Plan rows are rejected, empty/unmatched lanes remain explicit, and projection does not mutate ordering. Demo-seed coverage proves an initialized Plan does not recreate intentionally deleted TimeCards or reorder its activity lane.

**VERIFIED (canonical local test database):** full backend regression `pytest -q --deselect tests/test_cd01_delivery_safety.py::test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head` (1154 passed, 1 deselected, 10 Alembic configuration warnings). The deselected test requires the external `jq` executable, which is absent from this Windows environment; its code path was not changed and remains required in CI.

**NOT RUN at the CW-01 checkpoint:** browser acceptance, production migration/deployment, and real paid providers. The recorded CW-02 handoff was to consume `TimeCard`, active-only `project_workspace`, `PlanItem.position_key`, `card_version`, and server-owned `key_between`; the semantic command runtime and projection-based protection checks are now recorded below. CW-01 projection remains distinct from the advisory conflict detector and any CW-07 final validation engine.

### CW-02 implementation record — 2026-12-14

Base: `12cff8d` (merged CW-01 PR #112). Branch: `feat/cw02-card-operations-concurrency`, commit `ca6895a`. [Draft PR #113](https://github.com/shnnzdx/Cadensy/pull/113) targets `main`. No Alembic revision was needed; repository migration head remains `aa1c0d1e0001`. Planner prompt, tools, context, search, lifecycle, evaluation and provider configuration were not changed.

The authenticated workspace API is `GET /api/plans/{plan_id}/workspace`; semantic atomic batches use `POST /api/plans/{plan_id}/card-operations` with `Idempotency-Key`. Existing-card operations carry `card_id` and `expected_version`; create and move positions carry a calendar date and optional `before_card_id`. The server owns bounded fractional `position_key` generation. The response is an acknowledgement with `workspace_revision`, operation results and current advisory issues; clients fetch a fresh workspace snapshot separately after an ACK.

`card_version` guards edits to one card; `Plan.revision` remains the workspace freshness counter, `PlanItem.content_version` remains activity approval identity, and `Plan.itinerary_revision` remains final-plan approval identity. Trip and Plan row locks serialize these short operations; after acquiring them each card's expected version and current member are rechecked. Same-card stale writers conflict; distinct-card writers can both commit. Idempotency reuses `MutationIdempotency`; retries return the stored acknowledgement and do not repeat the write.

Before/after itinerary projections are compared by effective activity date and paired time. Changes affecting a protected or booked activity are rejected for unauthorized actors; organizer edits retain the existing notice path. Only activities whose projected date/time or content changes lose approval records. Batch failures are rolled back by the API transaction. Time and Activity lane moves/deletes remain independent. Legacy Current Plan and Chat reads now derive displayed time from the independent projection after initialization. The old Direct Edit API remains as a temporary adapter with its existing plan-revision contract; it writes the same card rows and also checks indirect projected effects.

Schedule overlap, duplicate times, ordering issues, and unmatched cards are advisory warnings derived from current persisted lanes. Known positive activity durations can establish overlap; missing duration produces `schedule_overlap_uncertain` rather than being treated as zero or silently skipped. Existing hard constraints, booking facts, membership checks and approval protection remain enforced. Duration remains a backend field. No final validation or export readiness is claimed by this slice.

**VERIFIED:** real PostgreSQL sessions on an isolated disposable PostgreSQL 18 cluster: same-card first-commit-wins, simultaneous different-card writes, same-gap inserts, protected indirect move rejection, approval/edit serialization, idempotent retry, atomic batch rollback, cross-trip denial, overlap warning persistence/resolution and card API lifecycles. Targeted regression command `pytest tests/test_card_operations.py tests/test_workspace_cards.py tests/test_direct_plan_edits.py tests/test_agents_tools.py -q` passed (98 tests). Harness `validate` passed; `verify plan.direct-editing --run` passed the frontend contract (29) and legacy backend contract (48).

**REPORTED:** PR #112 is merged to `main` at `12cff8d`; the CW-02 base is exactly that commit. The local setup document's configured test credentials did not authenticate to the running 5432 service, so CW-02 database tests used a separate locally initialized PostgreSQL cluster on its own port and temporary data directory; that cluster has been stopped. `node harness/cli.mjs runtime plan.canvas-browser-acceptance --run` built and seeded its disposable runtime, then failed at the existing legacy cross-day canvas drag: the browser timed out waiting for the `/direct-edits` response after pointer release. This does not establish whether the drag handler failed to issue a request or whether the response was lost; the browser flow is not passing evidence.

**IN PROGRESS:** GitHub Actions CI Regression Gates run `49427866397` for `ca6895a` was `in_progress` when recorded. A passing Chromium browser acceptance and full backend regression have not been established. Production migration/deployment and paid-provider calls were not run. No schema migration or Planner Agent changes are part of this slice. Remaining risk: the current frontend still uses the legacy Direct Edit contract; CW-03 must switch it to semantic card operations while preserving drafts and refresh behavior. CW-03 handoff: use the snapshot's independent card lanes, projection and warnings; submit card versions with intent-only moves; refetch after ACK; do not treat an old acknowledgement as a current snapshot.

### CW-02 stabilization record — 2026-12-14

This addendum records the state after the point-in-time `REPORTED` and `IN PROGRESS` entries above; those entries remain as historical evidence for the first stabilization attempt.

The booked-activity regression came from treating an Organizer's explicit reschedule as an indirect schedule change. Explicit direct reschedules are allowed through the established Organizer path; booked deletion remains blocked, and unrelated booked activities shifted indirectly by a TimeCard operation remain protected. Card-operation preflight now applies hard constraints to the final projected schedule and final known-price budget for an entire batch, updates `estimated_total_per_person` without turning unknown prices into zero, and maps domain validation/conflict/not-found errors to the card API's 422/409/404 responses. Derived schedule changes invalidate activity approvals and advance the affected card version.

Legacy compatibility now rejects a combined add when independently ordered Time and Activity lanes cannot be mapped safely to the same rank. Removed anchors are unavailable; insertion checks retained position-key history; legacy writes advance versions only when card state materially changes. Advisory checks report uncertain overlap when duration is missing. The initialized workspace response is materialized from one PostgreSQL statement snapshot, so a concurrent writer may commit without the reader holding Trip/Plan locks or mixing old and new card lanes. The legacy cross-day adapter now derives both destination tail keys from the already loaded transaction lanes rather than issuing a second destination TimeCard tail lookup during the write.

The browser request-level trace proved the cross-day pointer release did issue `POST /direct-edits`; there were no page errors, and the request remained pending inside the legacy date-move adapter. The adapter's additional TimeCard tail lookup was the stalled step. Reusing the loaded destination lane made the same real Chromium cross-day journey return HTTP 200, advance the authoritative revision and persist the target date. The browser runner retains request, response, request-failure and visible-state diagnostics so a future timeout shows whether a write was sent and whether the server answered.

**VERIFIED LOCALLY:** 67 PostgreSQL tests across `test_card_operations.py`, `test_direct_plan_edits.py` and the booked-activity approval regression passed; Harness `plan.direct-editing --run` passed its frontend (29) and backend (48) checks; gesture/direct-edit frontend contracts passed (36); Harness map validation and its library tests passed (4); real Chromium `plan.canvas-browser-acceptance --run` passed, including the committed cross-day move (11 screenshots captured). The full backend run completed with 1189 passed and 4 failures: one delivery-safety test requires `jq`, which is unavailable in this Windows environment, and three Planner generation tests also failed again when rerun by themselves (`test_global_places_generate_without_fabricating_unknown_metadata`, `test_rules_can_place_a_high_value_evening_activity_after_dinner`, and `test_single_member_budget_ceiling_does_not_block_initial_generation`). The CW-02 targeted suites passed on the same branch. Production migration/deployment and paid-provider calls were not run.

**GITHUB CI:** PR #113 run [49440014249](https://github.com/shnnzdx/Cadensy/actions/runs/49440014249) passed frontend regression/builds, documentation relative links, migration-runner image proof, production Pydantic image proof, and change classification. Full backend regression failed on the same three Planner generation tests (1187 passed, 3 failed); CI had `jq` available, so the local-only delivery-safety test failure did not recur there. The CW-02 targeted and browser checks remain green locally.

### CW-02 final integration fix — Shared Constraint Contract — 2026-12-15

**CONTROLLED A/B/C EXPERIMENT:** The exact three Planner generation tests from the preceding CI failure were run with the same Python environment and isolated PostgreSQL cluster. A, Main `12cff8d75e6f5b33a7f72b4c0b7a28813e14de95`: 3 passed. B, reviewed CW-02 HEAD `2aade27d6c7ecdd2db5116e249105fab12679317`: 3 failed. C, the same CW-02 source with only the TIME_WINDOW unknown-end comparison temporarily restored to Main semantics: 3 passed. The C-only edit was kept in a separate experiment worktree and was not committed. This confirms one shared-contract regression caused the three Planner failures.

**CONFIRMED ROOT CAUSE AND FIX:** `violates()` had changed a missing `end_hour` from unknown to a TIME_WINDOW violation. Planner candidate checks call this shared function, so activities with unknown `poi.duration_min` were incorrectly removed. The shared engine now treats missing start or end as unknown; it still rejects a known start before `earliest_hour` and a known end after `latest_hour`. Planner source, generation policy, evaluation thresholds and expected outputs were not changed. The three Planner regressions now pass on CW-02.

CW card operations now defer TIME_WINDOW checks on intermediate content patches and validate affected activities against the completed independent-lane projection. CreateActivityCard's stored `start_hour=0.0` is not treated as midnight: an unpaired activity has projected `time_value: null` and returns the existing `activity_without_time` warning. Paired known times and changed durations are checked against the final start/end; ActivityCard moves are checked against the final date and time. A rejected batch rolls back the card rows, revision and idempotency record. Missing duration remains unknown and its schedule advisory remains explicit.

**FINAL LOCAL VERIFICATION:** The shared engine, card operations, direct edits, item approvals, booking regressions and all three Planner regressions passed together (118 tests). Harness `plan.direct-editing --run` passed (frontend 29; backend 49). Final-source Chromium `plan.canvas-browser-acceptance --run` passed, including the cross-day move (11 screenshots). Full backend regression ran without deselection: 1202 passed; the only local failure is the existing `test_release_evidence_accepts_activation_upgrade_and_rejects_the_old_head`, which cannot start its required `jq` executable on this Windows host (`FileNotFoundError`). The test was not skipped or changed; CI must run its normal Linux `jq` path. No migration, production call or paid provider was run.

**GITHUB CI:** PR run [49447023311](https://github.com/shnnzdx/Cadensy/actions/runs/49447023311) for implementation HEAD `5d3974a409fd15ec666392dbd1fdad71204d6175` passed all six gates: full backend regression (including the `jq` delivery-safety test), frontend regression/builds, migration-runner image proof, production Pydantic image proof, documentation relative links and change classification. This run supersedes the earlier failing CW-02 CI records above for the shared-constraint contract.

The legacy Direct Edit contract remains until CW-03 switches the UI to semantic card operations. CW-03 should continue using the independent lane snapshot, projected warnings and card-level preconditions; after an ACK it must fetch the current snapshot and must not treat the acknowledgement as a newer snapshot.

## 6. Engineering Harness and verification

Read [AGENTS](../../../AGENTS.md), [application rules](../../AGENTS.md), [Harness](../../../harness/README.md), relevant [frontend](../../architecture/frontend-architecture.md) / [backend](../../architecture/backend-architecture.md) architecture, [backend local dev](../../../backend/LOCAL_DEV.md) and [backend README](../../../backend/README.md). The repository Engineering Harness is not the Planner application Harness or its evaluation suite. Do not build another CLI, parallel CI, or agent framework for CW.

From repo root on the current isolated checkout:

```bash
node harness/cli.mjs list
node harness/cli.mjs validate
node harness/cli.mjs doctor
node harness/cli.mjs verify plan.direct-editing
node harness/cli.mjs verify plan.canvas-browser-acceptance
node harness/cli.mjs runtime plan.canvas-browser-acceptance
```

Use `--run` only after verifying prerequisites, correct Python environment and isolated DB; inspect current declared commands. The direct-edit feature map now covers card operations and advisory warnings. Reuse existing map IDs and browser drivers where possible; extend only if a genuinely new recurring feature needs discovery/verification. When changing map/validator, run `node harness/cli.mjs validate` and `node --test harness/harness-lib.test.mjs`.

| Evidence | Existing starting points (not executed in this docs PR) |
| --- | --- |
| Backend contract | [direct-edit tests](../../../backend/tests/test_direct_plan_edits.py), [approval tests](../../../backend/tests/test_a2_item_approvals.py), [final approval tests](../../../backend/tests/test_option_c_final_plan_postgres.py), [realtime tests](../../../backend/tests/test_realtime_collaboration.py) |
| Client contract | [direct edit](../../../frontend/tests/direct-edit-contract.test.mjs), [canvas gesture](../../../frontend/tests/canvas-gesture-contract.test.mjs), [preview integration](../../../frontend/tests/trip-preview-integration.test.mjs) |
| Browser | `node harness/cli.mjs runtime plan.canvas-browser-acceptance --run`; affected wider product flow `frontend.product-browser-acceptance`, affected assistant flow `assistant.durable-conversation` when appropriate |
| CI / release | [Workflow inventory](../../../.github/workflows/README.md), [schema release guard](../../../backend/scripts/cd01/release_v040_schema.py) |

Use local disposable PostgreSQL and unique test names per parallel worker, never shared or production databases; existing guarded PowerShell driver refuses existing DB, loopback only, deterministic test runtime and cleans only owned resources. No live providers or secrets in docs/logs. Test real PostgreSQL for concurrency, not SQLite as proof. Run targeted tests first; check CI actually collects intended tests. Browser acceptance uses actual Chromium/API, not screenshots alone. For touched embedded trip assets follow existing build seam (`cd frontend && npm run build:trip-preview`), do not edit generated files by hand. Initial performance goals (provisional, not measured): P95 local interaction response <50ms; P95 committed-to-other-client display <1s on defined normal network, 60Hz frame budget ~16.7ms as a diagnostic not an absolute guarantee. Record fixture/card count, browser/device/network, repetitions and timings. Integrity/security are hard gates, not score trade-offs.

## 7. Migration and release boundary

Pre-launch small-team default: simplest safe coordinated cutover, not long-lived dual-write/feature flag matrices. Inventory schema/foreign keys and all writers, establish projection equivalence on representative data, use one forward Alembic lineage shared with PA. Local expand/backfill/switch/contract can be staged; if existing data is disposable, only Owner can authorize a scoped reset. Preserve data unless explicitly authorized otherwise. Validate backfill counts, order/identity, approvals/booking/history, rollback or forward recovery and both generation paths. No production schema changes here.

**Important release constraint:** current V040 guard recognizes specific old/new schema heads and fails closed for unknown/ahead catalogs. New card schema cannot assume the existing daily release script will migrate it safely. CW-07 must coordinate a separately reviewed forward schema/release contract with precise expected head, compatible artifacts and rollback/recovery; do not stamp, downgrade, bypass guard or deploy old incompatible backend. Owner separately authorizes migration/deployment/spend. Merge does not imply release. Check automatic workflow/artifact effects before merge.

## 8. Handoff to implementation

Use this task README as the handoff, not a parallel specification. CW-03 is active on `feat/cw03-frontend-state-separation` from Main `1391e05`; finish its browser, preview and CI evidence before requesting review. CW-04 remains the next independent prototype and owns drag framework comparison.

For later tasks follow the corresponding row. Standard slices get one focused independent QA of material behavior/negative cases; critical migration/security decisions require Owner risk review and recovery evidence. Routine docs or low-risk changes do not require redundant QA. Use [personal GitHub Evidence Harness](https://github.com/shnnzdx/Skills/tree/main/skills/github-evidence-harness) as method, not authority. Keep reports concise: task ID, base/head, changed paths, VERIFIED / REPORTED / NOT RUN / UNKNOWN, commands and results, CI links, residual risks, next dependency. No fabricated test results, release state or quality claims.

## 9. Evidence log

| Date / task | Evidence | State |
| --- | --- | --- |
| 2026-12-14 / CW-00 | Owner decisions recorded; baseline main c8d5551 inspected, comparison with 9351dfd, existing Harness map and PA-02C design reviewed. | Design PR only; implementation, migration, browser A/B, local tests, CI results and production verification NOT RUN at authoring. |
| 2026-12-14 / CW-03 | Base `1391e05`; implementation head `87cb1bb0dace55b20178ecba930508e8bfdcef8a`. Pre-change owners: `TripAppState` owned workspace HTTP fetch, snapshot sequence/revision fencing, `days` and direct-edit recovery; polling and SSE both drove broad refreshes. Canvas gesture and drawer interaction state stayed in their local Hooks. Backend `workspace_snapshot` is the independent TimeCard/ActivityCard authority with rank projection, nullable times, approvals, protection, booking and advisory issues. | Draft [PR #114](https://github.com/shnnzdx/Cadensy/pull/114). Added QueryClient and Workspace Snapshot query keyed by account/membership identity + membership + trip + plan; lower revisions are rejected while equal revisions remain eligible. Query refetches in background; SSE invalidates the scoped snapshot. Direct Edit and Manual Add use a Query mutation with automatic retry disabled, retaining exact idempotency/revision/unknown-outcome recovery. Context `days` remains a derived legacy facade; raw independent lanes remain available as `workspaceSnapshot`. Zustand owns only shared activity selection and active day; gesture/pointer/drawer state remains local. A real-browser finding showed the shared active-day setter needed React functional-updater compatibility; this was fixed and covered. Removed Duration controls/displays from activity cards, drawer details and Add Stop; backend duration and internal estimate/conflict calculations remain. Verified: Trip Vite build; preview sync and its 10 integration checks; full frontend build and 299 tests; focused state/navigation/Plan characterization checks; Harness canvas contract (7 tests) and feature map validation; Canvas Browser Acceptance PASS (11 screenshots, touch/gesture/map selection); Product Wide Browser Acceptance PASS across 1440/1280/390px and primary workspace journeys. GitHub CI Regression Gates PASS, including canonical backend regression, frontend regression/builds, migration runner image proof, production Pydantic image proof and docs link check: [run 49455006421](https://github.com/shnnzdx/Cadensy/actions/runs/49455006421). That run tested implementation HEAD `87cb1bb`; this evidence-log follow-up changes documentation only, and its own final-head CI is tracked on PR #114. CW-04 handoff: compare drag libraries in its isolated prototype; CW-03 adds no drag dependency or gesture framework. |
 
Prior lesson-level Python sorting and SQLite OCC demonstrations were simplified models, not Cadensy PostgreSQL or browser acceptance evidence. Do not treat them as production performance or framework selection proof.

Next: Keep CW-03 as a CI-backed Draft PR for Owner review; hand off CW-04 independently. PA proceeds independently.
