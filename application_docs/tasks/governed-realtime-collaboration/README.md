# Cadensy — Governed Real-Time Collaboration (V2)

**Single task home / 共同治理与实时协作统一工作文档**  
Last updated: 2026-12-09 (America/Chicago)  
Product status: Owner-directed V2 principles; **PM review received 2026-12-09; five product decisions confirmed by PM; remaining A2 edge rules pending Owner/PM sign-off**.  
Engineering status: A0 accepted — **READY AFTER BOUNDED CORRECTNESS FIX**; V2 implementation not started.  
Repository baseline for this consolidation: `23ebbf9de44114ce6d02b18c8404709efeececb2`. A0 inspected `62d7886fb3fb71ace48cab10d5ef2faddbc1122c`; comparison shows one subsequent commit, only AWS documentation changes.  
PM review update baseline: `154ce75ff0c062267071b3c6be69f8e740491b6d` (merged [PR #73](https://github.com/shnnzdx/Cadensy/pull/73)).
Scope: documentation consolidation and PM feedback only; no code, schema, runtime configuration or live AWS mutation. No merge, migration, artifact publication or deployment authorization follows from this record.

## 0. How to use this task home

This README is the sole living feature-level entry for the product, engineering, contract, task status and acceptance of this initiative. PM, Backend Lead, Frontend Section and Codex use it rather than starting parallel proposals, task packets or handoffs. Append decisions, implementation evidence and task status here as work progresses; use separate immutable evidence only if genuinely needed (link it here). Keep cross-cutting system contracts in their original locations; link them rather than copy them. Update current product/API/architecture contracts in the same code change that changes behavior.

The [historical decision log](DECISION-HISTORY-2026-11-23.md) preserves the November decision, alternatives, costs, risks and Dec 9 lean addendum. It is **historical**, not the new product specification. Its conflicting Notice/Round/Reopened/Confirm routing, old DD ownership and old roadmap are superseded as **V2 target direction**, not as statements about currently running code. Until implementation, the [current product contract](../../product/PRODUCT.md) still describes existing behavior. The older A1 time-only prompt is withdrawn; use the revised task plan below. A1 contract can proceed independently of unresolved A2 details; no implementation authorization follows.

## 1. Product contract — V2 target (PM-reviewed 2026-12-09)

**Edit freely. Approve easily. Sync instantly. Protect consensus.**  
**AI proposes, rules protect, humans decide.**

目标：从每次调整都需要协商的 AI 旅行决策系统，发展为默认自由编辑、轻量认可、共识保护的共享旅行工作空间。让成员把时间花在旅行，而非管理决策。

### Owner-directed core decisions (2026-12-09)

- One authoritative Current Plan per Trip. All active authorized members (Organizer, Participant, Guest) can directly add, move/reorder, change start time/date/duration, replace and delete ordinary unprotected activities, without AI or approval dialogs. Server checks permissions, actual effects, hard constraints, conflicts and concurrent writes; valid edits commit, are audited and synchronize. No extra group alert for ordinary edits.
- Item-level approval: one explicit thumbs-up per current member, including Organizer with equal voting weight. Absence of approval is not a negative vote. No mandatory Voting page. A vote is an endorsement of specific activity content, not a final-plan approval. Material changes invalidate old endorsements for that activity only; never automatically transfer them to changed content.
- Strict majority of **all current eligible members**, not only voters: required = floor(N / 2) + 1. For four members, 0–2 approvals remain editable; 3/4 and 4/4 receive consensus protection. Examples: 2 members → 2 votes; 3 → 2; 5 → 3; 6 → 4; 8 → 5.
- Majority consensus, unanimous consensus and Booked use the **same edit-protection policy**. 4/4 means the same protection as booked, not proof of an actual external reservation. Keep truthful booking status separate from approval/lock semantics (PM CONFIRMED). At strict majority the activity is shown locked, with a Booked-like protection treatment but distinct Consensus vs Booked wording; do not present it as an ordinary unprotected like control. No payments or booking-provider integration here.
- Protected activity: only Organizer may make a material edit; other members get a private, safe explanation and can send a lightweight change request to Organizer. Prefer reuse of comments with @Organizer; Organizer must have a pending-request view and a way to handle requests. A request does not authorize mutation, create a formal vote or bypass protection. No automatic new Round or forced re-vote for a valid Organizer edit. The Organizer has additional edit authority, not additional votes or the power to impersonate other members.
- Successful material Organizer edit of a protected activity invalidates all approvals of its previous content, clears its consensus protection and returns it to Editable for fresh endorsements; independent Booked protection remains if booked. It creates an auditable, durable group-visible notification (including offline members on return), plus normal realtime sync. Show what changed; never include private constraint wording or identities. A rejected operation leaves Current Plan unchanged and creates no committed-change broadcast. External bookings are not changed by editing Cadensy.
- Offline change summary (PM CONFIRMED): on returning to a Trip, show one lightweight “你离开后有 N 处变动” summary from committed changes since the member's last seen boundary. No push/email or interruptive alert. Counting granularity and seen/ack semantics to be finalized in API design; do not count retries, rollbacks or failed edits as changes.
- Freeze legacy Decision Engine at V2 cutover (PM CONFIRMED): no new routine Notice/Round/Reopened Round/Confirm flows. Keep server capabilities needed to finish existing pending decisions, including authorized voting/confirmation, settlement/expiry and audited existing resolution paths. Do not delete, auto-accept or silently rewrite existing pending matters. New direct/AI edits share the V2 rules; required conflicts reject direct writes. Keep passive audit and protected-edit notifications distinct from interactive legacy Notice. See §4 for staged cutover.
- Nobody, including Organizer, may directly violate enforceable hard constraints, bypass access checks or silently overwrite incompatible active decisions. The server evaluates **all actual affected activities**, including neighboring time changes induced by dragging/reordering/new stops. Soft preferences, comments, browsing and partial approval do not alone block an ordinary edit. AI can suggest alternatives but cannot grant write permission.
- Keep Option C Final Plan Approval separate. Activity approvals do not count as final-plan approvals or automatically close invites. Honor the existing itinerary revision trigger, readiness and current-participant rules. An early-closed invite stays terminal; final approval never introduces a permanent full-plan lock.

| Action | Ordinary/unprotected | Majority / unanimous / booked |
| --- | --- | --- |
| Participant/Guest direct edit | Allowed if safe | Deny; explain to actor |
| Organizer direct edit | Allowed if safe | Allowed if safe; clear old endorsements/consensus, preserve Booked, durable group notice |
| Item approval | One vote per eligible member | Locked presentation; late endorsement/withdrawal behavior to be finalized, no extra Organizer weight |
| Successful change | Audit + realtime sync | Audit + realtime sync + all-member notification |
| Required constraint violation / incompatible active decision | Block direct write | Block direct write, even for Organizer |

PM confirms the semantic locked presentation and distinct Consensus/Booked wording; detailed frontend visuals remain owned by Frontend Section. Drag-and-drop is a target experience; first prove safe writes using minimal controls and integrate the drag UI with those APIs. Reuse existing comments/AI/discussion affordances rather than force formal voting on ordinary edits.

### PM review — unresolved edge rules (recommendations, not approved implementation)

| Decision | Proposed default / reason |
| --- | --- |
| Withdrawal / approval after lock | Recommend allowing own withdrawal without bypassing established protection; PM/Owner to resolve whether locked items accept late endorsements or withdrawals, and whether falling below threshold unlocks. Organizer material edit resets consensus per confirmed PM rule. |
| Join/leave | Recompute eligibility and denominator for unprotected items; existing protection not auto-unlocked. Confirm whether departure alone can establish protection. |
| Organizer-only Trip | No group consensus from a single self-approval; editable unless actually booked or otherwise protected. |
| Explicit unlock without material edit | Confirm whether needed at all; if allowed, Organizer only with notice/audit, never removes actual booking/required protections as a side effect. |
| Booked transitions | Organizer owns marking/unmarking true booking; clarify status when a protected booked activity is moved/deleted. |
| Legacy settled / active decisions | Existing pending matters must finish; decide migration/mapping of historical settled commitments without inventing approvals or granting bypass. |
| Material vs metadata changes | Date, time, place, duration, removal and real schedule effects are material; agree on metadata/no-op treatment and reorder semantics. |
| Protected edit UX | Recommend lightweight indication that group will be notified; Frontend Section decides interaction. |
| Hard constraint resolution | Direct writes reject; no new routine Confirm after cutover. Confirm how members explicitly amend their own constraints or use non-mutating discussion without silently overriding needs. |

PM has confirmed the five changes above; remaining edge decisions must be settled before A2 implementation. Do not turn recommended withdrawal/latch, membership, unlock or booking-transition semantics into production rules before confirmation. A1 can proceed under the safe scope in §4. Existing active-decision join restriction (409) remains deferred, not changed opportunistically.

## 2. Technical direction and cross-section contract

### Architecture

Reuse FastAPI + SQLAlchemy + PostgreSQL, React/Vite Trip workspace embedded by Vinext host, existing ECS Fargate / ALB / private RDS. Keep REST authoritative for writes/reads. No LLM on direct edit or approval path. Reuse the existing constraint engine, audit/decision and transaction primitives where safe; do not create a parallel policy engine. Freeze creation of new legacy decision flows at V2 cutover; preserve existing in-flight lifecycle operations. Do not equate freezing with deleting data, scheduler or historical evidence. New V2 manual and AI write paths use shared deterministic authorization/constraints and audit.

SSE + PostgreSQL LISTEN/NOTIFY is the selected V1 transport direction, not yet implemented. One dedicated PG listener per serving process, not per browser; authenticated fetch-streaming with existing session headers; trip-scoped bounded/coalesced invalidations; fetch authoritative REST after subscribe/reconnect, revalidate authorization including guest revocation, close on logout/trip switch, use polling fallback. No bearer in URL, raw private facts, unbounded queues or held request DB transaction. Only committed changes broadcast; NOTIFY is ephemeral, not a durable notification queue. Durable group notification is persisted in the same transaction as a protected edit; SSE is its delivery hint. Compare trigger vs app notification against actual writers before selecting. No Redis, WebSocket/AppSync, CRDT/OT, presence, durable replay or new paid service unless concrete evidence and Owner approval warrant it.

### API contract — draft, to freeze before parallel implementation

Do not choose final endpoints/schema until Codex verifies existing callers and data models. Prefer extending Current Plan and existing scoped structured change APIs; avoid a new duplicate mutation service. For FE mock design, server-owned semantics:

| Read/command | Contract requirements |
| --- | --- |
| Current Plan/item read | Coherent snapshot; item/plan identity, content/version, approval count, eligible count, threshold, approved_by_me, protection status/reason(s), can_edit, can_approve, truthful booked flag. Server derives policy. |
| Approve/unapprove | Explicit desired state (not blind toggle); current actor from auth; expected item content version; safe replay; authoritative count/protection response. |
| Direct edit/add/reorder/delete | Structured typed change; expected version tied to actual snapshot; idempotency or equivalent safe retry; evaluate all impacted activities; return authoritative result. |
| Protected Organizer mutation | Same authoritative write policy; previous/new state, clear old approval and consensus, preserve independent booking protection, audit and group notice atomically; no false approvals or booking claims. |
| Lightweight change request | Reuse comments/mention if adequate; actor-scoped request to current Organizer, pending/handled state, safe retry, scoped list/action; never an implicit mutation or vote. Exact contract TBD. |
| Return summary | Per-member/per-Trip seen boundary and count of committed changes since it; authoritative count, explicit acknowledgement semantics, no push. Exact granularity/retention TBD. |
| Error responses | Stable machine-readable distinctions for unauthorized/scope, protected edit denied, stale version, invalid fields, required conflict and incompatible pending decision. Use existing HTTP/error conventions; preserve draft and re-preview; no silent retry with new revision. |
| Real-time | Small scoped invalidation/event identifiers only; current state through REST; reconnect/revalidation and fallback. |

Final API examples, actual endpoint names, version source, schema/migration, error codes and compatibility strategy must be added to this section after bounded investigation. Frontend must not implement independent majority/permission policy or raw identity-header assembly. Separate worktrees/branches; Backend Lead owns server contracts; Frontend Section owns visuals, drag gesture and API integration; coordinate shared files explicitly.

### Data integrity

- Treat `Plan.revision` (legacy/protected write token), `Plan.itinerary_revision` (Option C approval epoch), and the proposed item content version as distinct semantics. Item approval must bind to content, not a Trip-wide revision that invalidates unrelated votes. Determine smallest adequate data model; no preselected table or migration.
- Fresh authorization, version/state check, classification/validation, actual writes, approvals/protection, audit, notice and idempotency must be atomic. Last approval vs edit, Organizer vs ordinary edit, membership/booking/settlement/scheduler changes and AI apply must obey compatible rules wherever material. A lock on one endpoint is not global correctness. Verify coherent GET snapshot and reject stale responses (including 404 and previous Trip). Do not silently overwrite or auto-retry with a fresh version.
- Reuse existing protected kernel/ledger where appropriate. Existing adapter requires `CADENSY_B2C_HMAC_KEY`; do not just remove production restrictions or enable B2C/B3 gates, or reuse Option C invite signing key. Report real release/configuration/migration need and rollout compatibility; no production changes authorized.
- Do not expose raw constraints or secrets; keep navigation/session/Plan boundaries frozen. Protect all actual relevant writers, not just UI controls. Avoid broad transaction migration unrelated to V2.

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

## 4. Task-based delivery plan

| Task | Owner | Status | Deliverable and exit |
| --- | --- | --- | --- |
| A0 — Baseline assessment | Codex + ChatGPT | ACCEPTED | Evidence above; ready after bounded correctness fix. |
| A0.1 — A1 API contract + A2 rule closure | PM + Backend Lead, FE consulted | PM REVIEW RECEIVED; A1 CONTRACT NEXT | Bounded inspection and concrete A1 write/read/error/rollout contract. Resolve remaining §1 rules before A2; do not delay A1 local work for unrelated A2 decisions. Frontend visual exploration can proceed. |
| A1 — Direct editing foundation | Codex / Backend Lead; Frontend Section | PLANNED (P0) | Safe direct time/day/delete/reorder/drag and manual add; duration/replacement reuse where applicable. Plan.revision optimistic checks plus compatible transaction/idempotency across material writers; audit, hard constraints, legacy protected/pending handling; no manual-add bypass; stale poll guards. Real PG and focused UI integration. Independently releasable only under safe intermediate policy below. |
| A2 — Item approval + unified protection | Backend + Frontend sections | PLANNED (P0; RULE CLOSURE REQUIRED) | Version-bound likes, strict majority, Organizer-only protected editing, reset approvals/consensus after material edit while retaining booking protection; notice; lightweight change request; complete legacy freeze/drain cutover with AI/other writers. |
| A3 — Compatibility + phase A acceptance | Backend + Frontend sections | PLANNED | Return summary, pending-request integration, notification and Option C regressions, privacy, required CI; polling remains usable. A1/A2 are delivery increments; A3 is focused integration, not a mandatory separate PR. |
| P0-V — Activation baseline verification (parallel) | Owner-authorized QA/Backend | NOT RUN / NOT VERIFIED | Dedicated real-account smoke, targeted QA gaps, authorized read-only persistence checks, aggregate baseline with cohort/time window and sample size; required before V2 production release. See below. |
| B — SSE + recovery | Backend SSE server / Frontend client | PLANNED | Two backend processes + two clients with isolated real PG, trip scope, commit-only delivery, reconnect, revocation, fallback and bounded resources. |
| C — Integrated acceptance + release | Backend Lead + Frontend Section + Owner | PLANNED | Representative user journey, latency/resource checks, required CI, release implications and Owner-controlled merge/artifact/migration/deployment. |

Contract-first, not backend-complete-then-frontend: frontend design now, shared concrete API before parallel implementation, integrate each functional slice; use mock responses while backend is built. SSE starts after safe write foundation is demonstrated. Keep PM/engineering status and actual evidence in this document; no separate weekly status or unnecessary review packets.

### A1 release boundary and legacy freeze

PM recommends A1 can ship independently. Engineering qualification: A1 must not expose unprotected edits to existing settled/booked items or incompatible pending matters before A2 exists. Deliver safe ordinary direct editing first; keep established legacy protections for consequential edits in the intermediate release (deny or use existing explicitly supported flow; do not auto-create old rounds from the new ordinary edit path). Preserve legacy lifecycle and approval readiness; do not claim V2 majority policy is live until A2. Final freeze occurs at coordinated V2/A2 cutover: stop creating new routine decision objects across manual/AI/system entrypoints, allow in-flight ones to finish through existing authorized actions, and verify scheduler, pending reads and Option C readiness. Avoid contradictory old/new clients and mixed-writer bypass. A1 alone is not realtime until B; polling remains the fallback. Each release needs separate Owner authorization; if marketed/deployed as V2, P0-V evidence is required. Do not treat this qualification as PM approval of detailed cutover mechanics; confirm in A1 contract.

### P0-V — existing activation funnel verification (parallel, release prerequisite)

Source: [PR #54](https://github.com/shnnzdx/Cadensy/pull/54), [2026-12-08 closeout](../../delivery-records/P0-ACTIVATION-FUNNEL-CLOSEOUT-2026-12-08.md), [metric contract](../../analytics/activation-funnel.md). Repository closeout records P0 COMPLETED and historical release workflow success, but dedicated real-account smoke NOT RUN, production activation_event persistence NOT VERIFIED, targeted QA gaps still open. R9 copy/WeChat-share endpoint success REPORTED only, not proof of row persistence or baseline. Do not reopen Option C or redo unrelated release work. With separate Owner authorization, run targeted organizer/invite/join/preferences/first-plan smoke using controlled accounts; validate privacy, deduplication and relevant funnel queries against scoped production rows via read-only access, collect aggregate pre-V2 baseline with dates/cohort/sample size (or explicitly report insufficient real-user sample). Separate synthetic test data from real adoption; do not fabricate baseline or expose raw identifiers/tokens/private text. No production query, login or smoke executed in this docs update. Real-user measurement may require additional observation; Owner must explicitly decide release if baseline unavailable. P0-V runs alongside local A1; not a blocker to local development.

### Essential verification / acceptance

- Ordinary edit without AI/forced voting; audit; approved protected edit creates one durable notification, non-Organizer denied, no mutation on denied/stale/invalid requests. Correct threshold (including 2/4 vs 3/4 and 4/4); one vote/member; material Organizer edit resets approvals and consensus while retaining Booked; guests equivalent; no cross-trip access. Request is scoped, pending/handled, never grants edit permission; return summary is deduplicated and scoped to committed changes after last seen. Private constraint conflict is sanitized even for Organizer.
- Real PostgreSQL independent sessions: conflicting same-version edit vs edit, final-majority vote vs edit, duplicate retry, relevant legacy/AI/booking/settlement/membership changes, rollback; no silent loss, stale endorsement, duplicate audit/notification or protection bypass. Validate actual impacted neighbors for reorder/add/remove.
- Freeze/drain: no new routine legacy decision objects after V2 cutover, existing pending ones can complete without loss or bypass, scheduler and final-plan readiness still correct.
- Item vs final approval: unrelated item approvals unaffected; actual content change stales appropriate final approvals; pending actions respect readiness; terminal invite never reopens. No repeat full Option C acceptance.
- Frontend: correct backend permissions/approval/protection state, ordinary drag/edit, protected error, Organizer notice, preserved draft on conflict; delayed GET/404 or wrong Trip cannot clobber accepted state. No durable AI conversation for direct edit. Follow embedded `cd frontend && npm run build:trip-preview` when Trip changes.
- SSE: online users see committed edit/approval/notice; no rolled-back change or private/cross-trip event; missed event converges after reconnect/listener restart, revocation removes access, fallback works. One-second commit-to-visible P95 is a UX target, not SLA or observed measurement.
- Before release, verify current ALB idle timeout/streaming, serving process count, RDS connection headroom and representative CPU/memory/latency. Modest test (two active editors + idle streams) unless measured problems justify more. No compulsory 10/50/100/200 matrix, new staging or standalone DR rehearsal. If migration needed, backup/recoverable authorized plan. Address known HTTP/token-log exposure before real users, not unrelated refactor by default.

### Success metrics (PM review; definitions to freeze before instrumentation)

| Metric | Proposed measurement |
| --- | --- |
| Non-AI edit share | Successful user-initiated itinerary edits without LLM/AI conversation / all successful user-initiated itinerary edits; separate generation/system changes and retries. |
| Approval participation | Eligible members with at least one item approval in defined Trip cohort/window / eligible members in that cohort/window; distinguish ever-approved vs current votes. |
| Time to majority of activities protected | Trip creation to first snapshot with strictly more than half of active activities Protected; exclude empty plans; report not-yet-reached trips and distinguish booked vs consensus. |
| Organizer reopening rate | Protected activities materially edited by Organizer / protected activities at risk in defined observation window; report unique items and optionally edit counts separately; Booked may remain protected. |
| Change requests | Count unique submitted requests and handled/submitted cohort rate; distinguish fulfilled/declined if supported, no raw comment text. |
| Concurrency conflict rate | Stale/concurrent-write 409 responses / eligible mutation attempts; distinguish unrelated 409 reasons and retries. |
| Realtime latency | Commit-to-authoritative-visible p50/p95 under representative multi-client tests; measure after B, target P95 ≤ 1s, not SLA. |

These are proposed definitions, not measured results or a mandate for a new analytics platform. Reuse minimal privacy-safe existing event/audit data, record aggregate counts and cohort/window. PM to finalize exact denominators and instrumentation; do not redefine legacy first_decision_completed or silently compare incompatible pre/post metrics. Preserve existing activation metric definitions; version new V2 metrics where needed.

### Deferred (not current scope)

Optional approval deadlines, mid-course reminders and whole-plan convergence/locking: future product decision; no automatic full-plan lock now. PM cited [TripRiot](https://tripriot.com/group-trip-planner/) as inspiration (REPORTED, not independently evaluated). External positioning for V2: combination of shared edits, activity-level consensus, private hard-constraint enforcement and audited Organizer reopening; Owner to finalize, no unverified competitive superiority claim.

## 5. Ownership, execution and evidence

Human Owner: final product decisions, major architecture/spending, merge, production migrations/deployments and release authorization. PM: product review and acceptance. ChatGPT: Backend Engineering Lead, direct planning, API/database/policy/realtime design, Codex task delegation and evidence review; no Grok DD intermediary. Frontend Section: independent visual/interaction and frontend implementation, coordinated contract and integrated tests. Codex: scoped implementation, local tests and evidence. One targeted independent review of material governance/auth/concurrency risk; no mandatory duplicate agent audits.

Use lean principles from [orchestration skill](https://github.com/shnnzdx/Skills/blob/main/skills/grok-multi-agent-orchestration/SKILL.md) (its DD role mapping is superseded for this task) and [GitHub evidence harness](https://github.com/shnnzdx/Skills/blob/main/skills/github-evidence-harness/SKILL.md). Quick for visual-only, Standard for bounded integration, Critical for actual authorization/governance/data integrity/production consequences. Authorization is bounded: G0 read, G1 local changes/tests, G2 push/PR, G3 merge, G4 artifact, G5 production. No standing grant from this document. No new paid service or broad refactor without concrete need/approval. Preserve unrelated working files; do not stash/reset/delete owner work.

Record actual changed files/commit/PR, tests/commands/results, risk and next task here at each meaningful checkpoint. VERIFIED = inspected evidence; REPORTED = not independently reproduced; EXECUTED-PASS = actual test run passed; NOT RUN; UNKNOWN; DEFERRED. Do not infer live production from merge. Option C COMPLETE per [closeout](../../delivery-records/option-c-invite/OPTION-C-CLOSEOUT-2026-12-08.md): three release workflows recorded success, R9 reported PASS (not independently executed); current live AWS UNKNOWN. Do not reopen it. 

### Current handoff to Codex (not execution authorization)

Next: A0.1 bounded A1 contract, then A1 under explicit G1 local authorization. Verify current main and dirty state; reuse A0; inspect only actual direct edit/add/reorder, AI/booking/settlement/constraint writers and existing clients needed for safe intermediate release. Define concrete Plan.revision/expected version, idempotency, coherent snapshot, API/error/rollout and affected-writer contract in §2; prove one ordinary direct-time slice with real PostgreSQL before extending. Coordinate FE mock/interaction with Frontend Section; do not implement A2 approvals until remaining rules closed. No broader transaction migration, new production gate activation, SSE or production operation. In parallel plan P0-V evidence and request separate scoped production permission. Report actual local evidence and blockers here; no push/merge/production unless separately authorized.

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
