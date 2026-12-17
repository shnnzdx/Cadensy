# Cadensy Product Logic

Status: current repository product contract  
Last reviewed: 2026-12-16 (source reference [9b48fb4](https://github.com/shnnzdx/Cadensy/commit/9b48fb44a9ab2275c803f8829a47144cf00a7cd5); production rollout separate)

[Product strategy & business blueprint](PRODUCT_STRATEGY.md) · [Project description](PROJECT_DESCRIPTION.md) · [Application index](../README.md) · [Workspace V2](../tasks/collaborative-workspace-v2/README.md) · [Planner research](../../AI_enhanced/next-generation-agent/README.md)

This file describes current repository behavior and product invariants; the strategy records Owner-approved future directions, not runtime changes. CW-00–07 are merged and in maintenance, not verified in production. The old Notice/Round/Vote/Proposal/Objection/Settlement workflow was retired in [v0.4.0](../tasks/lean-architecture-v040/01-architecture-decisions.md); historical records do not define active routing. The [former product contract](https://github.com/shnnzdx/Cadensy/blob/9b48fb44a9ab2275c803f8829a47144cf00a7cd5/application_docs/product/PRODUCT.md) remains preserved in Git.

## 1. Product and roles

Cadensy is a pre-trip AI group travel coordinator. A shared living itinerary reduces repeated discussion and respects individual needs. AI proposes, rules protect, humans decide. Ordinary collaboration is direct; protected decisions and private constraints require domain enforcement.

Role belongs to a trip; Guest/account describes identity. Organizer has management permissions, not higher preference weight. Current participants (including Guests) can submit their preferences, view and collaborate on authorized plan content, and approve activities subject to business rules. Organizer manages invitations, membership and protected edits/booking markers. No member may impersonate another or access another's private constraint wording. Server authorization is authoritative. Account-level creation/history requires a registered account. Guest account conversion remains future work; current Save to account is a placeholder.

## 2. Current journey

**Create.** An authenticated Organizer creates a trip. Current CreateTrip submits name, destination, start/end dates, expected group size (fallback 1) and currency; name, destination and dates are required in the current UI. Theme, approximate budget, shared assumptions and preference deadline shown on the form are not submitted by this request. Do not claim they influence planning. The persisted preference deadline was removed in v0.4.0. Current post-create route is Invite. Simplified input and demo are future design.

**Join.** Members explicitly join through an authorized invite flow, as account or Guest. One unrevoked HMAC invite per trip; first successful invite establishes an immutable 180-day window. Opening the invite page does not mint a token. Explicit Organizer replacement revokes the previous token without extending the original window. Same guest session rejoining does not create duplicate membership. Historical non-HMAC/30-day rules are retired. See [Option C](../tasks/option-c-invite/README.md) and [invite service](../../backend/app/domain/trips/invite_lifecycle.py).

**Preferences.** Members provide preferred/available dates, ideal/maximum budget, pace, up to three interests, visibility and structured constraints. Ideal budget cannot exceed maximum. Required/flexible constraints differ. Keep unknown input distinct from explicitly no preference. Saving new preferences marks an existing plan as needing refresh, not an automatic rewrite.

**Initial plan.** Current generation requires an authorized Organizer with submitted preferences and no existing plan items; it need not wait for every expected member. It uses current member data, candidate places and deterministic validation. Do not claim incomplete input covers all travelers. When a valid plan cannot be produced, report the obstacle honestly. Current generator and next-generation Planner research are separate; research drafts do not become authoritative without authorized integration.

**Collaborate.** AI supplies initial itinerary; members directly edit the shared workspace. Assistant suggestions, change requests, approvals and protected edits use existing authorized domain paths. Ordinary edits do not require agent calls or group votes.

**Confirm/export.** Members approve the current itinerary version. Necessary validation must succeed for final export. Later edits invalidate current-version agreement as applicable and permit re-approval; they do not reopen a historically closed participant invitation.

## 3. Collaboration and protection

The [CW V2 contract](../tasks/collaborative-workspace-v2/README.md) governs details. Keep TimeCard and ActivityCard identities and ranks independent; same-day order determines projection, not a permanent pairing. Unmatched cards stay visible/editable, with ambiguity reported. Duration is removed from ordinary frontend editing/display but retained as a backend estimate; missing duration/time is not invented. Ordinary overlap is advisory during editing; blocking conflicts and missing required evidence prevent final export.

Local changes save after completed input/drop. Realtime invalidation refreshes authoritative state. First successful server commit wins for stale competing edits to the same semantic target; independent valid edits can succeed. Offline is read-only; recovery of already-sent unknown outcomes preserves idempotency. Presence is an editing indicator, not a lock.

Activity approval uses current eligible members and strict majority (floor(n/2)+1, n > 1). Durable majority protection does not disappear simply because membership changes. Material changes invalidate approval as defined by domain rules. Protected activities cannot be edited by unauthorized members; explicit Organizer protected edits notify the group. Booking markers currently provide separate actual-commitment protection, managed by Organizer, and do not create external reservations. Change requests stay lightweight; hard constraints, authorization and version checks remain authoritative. Do not restore legacy voting or notice-based routing.

Future product intends one user-facing confirmation concept (Planned/Confirmed) rather than separate booking management. Until an approved design changes this contract, preserve existing booking guards, stored semantics and protection. Participation-scoped approval for personal/subgroup activities is future work.

## 4. Final Plan Approval and membership

Current approval is bound to Membership, Plan ID and itinerary revision. All current eligible participants must approve that version for final validation/export. Approval completeness and final validation are separate. Under Option C the first eligible unanimous confirmation closes the participant invitation when prerequisites hold (invite created, at least two current participants including a non-organizer, ready current plan). Historical closure is terminal; the first timestamp is not rewritten by later approvals. Current participants may continue editing and approve a new version. See [final plan service](../../backend/app/domain/trips/final_plan.py) and [CW V2](../tasks/collaborative-workspace-v2/README.md).

Future Owner direction: after final approval new users may only browse via a separately authorized viewer path. This is not current invite behavior; no bypass of terminal closure, no writes/approval/privacy privileges, no contribution to active participant roster. Before final approval, join/leave or changed preferences should eventually trigger bounded Planner assessment after relevant submissions. Currently preferences mark refresh; no claim of automatic incremental replanning.

## 5. Preferences, constraints and privacy

| Topic | Ideal | Boundary |
| --- | --- | --- |
| Dates | preferred trip days | widest acceptable range |
| Budget | ideal spend | maximum spend |

Supported categories: `time_window`, `budget_ceiling`, `date_range`, `walk_limit`, `dietary`, `avoid_tag`. Required vs flexible importance and privacy visibility are explicit. Unsupported needs cannot be guaranteed. Current generation loads required constraints for current participants; its budget-ceiling filter excludes that kind when only one member exists. This is source-observed behavior, not a new product recommendation; audit coverage in the Planner workstream. The current generator's interest union does not retain member associations; next-generation member-level modeling is separate integration work.

Privacy is structural: never expose private constraint owners, raw wording, notes or member-only reasoning in group output, share text, logs or analytics. Respect visibility choices; never promise perfect anonymity. Small groups can infer identity through public values, counts and repeated outputs. Future inference protection and safe explanations are priority research. Private conversation is not implicit consent to save/share a constraint. Future Must-do experiences, destination-aware choices and profile reuse must preserve privacy and explicit confirmation.

**Approved future Preference V2 contract (not implemented by this document):** [task design](../tasks/preference-experience-v2/README.md) keeps one experience-first page, shared destination categories with lightweight icons, source-backed local expense estimates and optional sliders, blank soft preferences with no imposed preference weight, and mandatory additional-hard-constraint confirmation for every submitting member. Target visibility becomes Only Cadensy / Whole group with equal privacy for Organizer and Participant; existing Organizer-only grants must not be broadened. Must-do is deferred; Personal Travel Profile L1/L2/L3 are parallel future research and never automatically overwrite trip preferences. Existing runtime rules above remain until implementation and acceptance.

## 6. AI responsibilities and quality

Planner creates grounded candidate itineraries; Chat answers scoped questions and proposes structured changes. Backend owns authorization, constraints, protected edits, approval counts, final validation and authoritative writes. Model output alone never authorizes mutation. PydanticAI is the official Chat Runtime; next-generation Planner research and integration boundary are in [AI engineering](../../AI_enhanced/next-generation-agent/README.md). Do not confuse a research draft or offline evaluation with a production feature.

Retain itinerary quality priorities: hard constraints; fixed/protected events; trip dates/availability; opening hours; geography and real travel evidence; reasonable timing/transitions; meals; soft preferences; variety. Prefer natural lunch/dinner opportunities (11:30–14:00 / 17:30–20:00 on a normal full day). Prefer real restaurants near route, then bounded search expansion, then an honest flexible break. Dinner does not treat a café as a restaurant. Meals are not sightseeing quotas. Do not invent venues, travel time, opening hours or prices. Coordinate distance helps clustering but is not verified routing. Missing/unparseable hours stay unknown. Optional evening activity should be nearby, high-value and suited to evenings. Place Library supplies provider-backed identities and English/local names; free-form model names are not authoritative.

Assistant suggestions stay advisory, authorized and trip-scoped. Review and apply through current application paths, not retired mechanisms. Ordinary human edits do not call an agent by default. Future adaptive planning should return no change or the smallest necessary valid change, preserve decisions and require authorized application.

## 7. Trust and provenance

Distinguish verified, estimated, curated and unknown facts. The model must not self-certify trust. My Trips city covers are Trip-level presentation data: provider-backed covers retain photographer/source attribution, card-sized hotlinked rendition and Trip caching. Missing provider data uses neutral Travel cover, not another city's place/activity photo.

Keep source, local tests, CI, artifact, rollout and live observation distinct. No new capability in [strategy](PRODUCT_STRATEGY.md) is an implemented or deployed claim.

## 8. Scope and success

Current practical scope: small groups, short city trips, pre-trip AI planning/collaboration, provider-backed place cache with Geoapify fallback. No hotel/flight transaction, external order management, complex payment splitting, full destination discovery, multi-city optimization or live travel execution. Individual/subgroup scheduling and Personal Travel Profile are future priorities.

Success: reliable create/join/preferences/initial plan/coordinate/confirm/export journey, fewer coordination steps, protected constraints and auditable changes. Existing funnel metrics follow [analytics](../analytics/activation-funnel.md); do not revive legacy Notice/round/confirm metrics as current behavior. Future product metrics and evaluation hypotheses are in [strategy](PRODUCT_STRATEGY.md). No real-user benefit or production acceptance is established here.
