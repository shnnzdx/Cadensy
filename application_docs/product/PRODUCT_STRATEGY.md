# Cadensy Product Strategy & Business Blueprint

*One plan. Every voice.*

**Decision baseline:** 2026-12-16 (America/Chicago), Owner discussion Units 01–10.  
**Repository reference:** [9b48fb4](https://github.com/shnnzdx/Cadensy/commit/9b48fb44a9ab2275c803f8829a47144cf00a7cd5).  
**Status:** Owner-confirmed directions; phase grouping and acceptance criteria are planning guidance, not implementation claims or authorization to begin work.  
**2026-12-17 amendment:** [Preference Experience V2](../tasks/preference-experience-v2/README.md) records the six confirmed design discussions and supersedes conflicting earlier preference decisions.

[Current product contract](PRODUCT.md) · [Project description](PROJECT_DESCRIPTION.md) · [Application index](../README.md) · [Workspace V2](../tasks/collaborative-workspace-v2/README.md) · [Planner engineering](../../AI_enhanced/next-generation-agent/README.md)

## 1. Product positioning — Unit 01

Cadensy is a **pre-trip AI group travel coordinator**: understand individual needs, produce a useful initial itinerary, and help a group coordinate its plan before departure. Target small independent leisure groups (friends and classmates; initially roughly 3–6 travelers on short city trips). The Organizer is the primary acquisition user; participants and Guests are collaboration users and potential future Organizers. These are target-market hypotheses, not validated adoption.

The job is to reduce the Organizer's research and coordination burden while respecting each traveler's needs, including those difficult to express publicly. AI generation, maps and collaborative editing are foundations, not sufficient differentiation alone. AI proposes; rules protect; humans decide.

Long-term differentiation: **Individual Experience + Shared Experience**. One coordinated trip need not mean everyone follows identical activities. Group, subgroup and personal experiences can coexist with shared meeting points. This is a confirmed future direction, not an implemented branching itinerary.

## 2. Onboarding and first value — Unit 02

Focus on travelers who already have a destination/trip frame and need planning or coordination (stages C/D). Broad destination discovery and flexible-date planning are not current priorities.

- Retain registration/login before creating a real trip. No anonymous production AI generation expansion.
- Minimum necessary input: destination and dates establish the frame; simplify naming (suggest a default), group size and currency UX. Estimated group size is not a confirmed roster or consent. Remove misleading inputs that are not persisted; collect relevant budget/experience information in preferences. Detailed defaults and validation remain design work.
- Support invitation before or after initial generation; do not require every expected member to submit before first value. Organizer preference submission remains the existing generation gate.
- Keep **AI-generated first draft** as the default; do not replace it with an empty manual Canvas. Humans then edit. Future Interactive Demo can show coordination without requiring a real account or unlimited paid AI calls.
- Distinguish confirmed, tentative and unknown information; reuse existing date and budget constraint mechanisms. Current post-create routing stays until a specific redesign is approved.

## 3. Dynamic membership — Unit 03

Account/Guest is an identity distinction; Organizer/Participant is a trip role. Preserve low-friction Guest access to core collaboration. Permanent account-level trip history requires an account. Future Guest-to-account binding must preserve membership, preferences, privacy and collaboration history, without duplicate membership or privilege escalation.

Before final approval, a new participating member confirms hard constraints and may submit optional soft preferences. Completion triggers future incremental Planner work scoped to that change. Member withdrawal likewise triggers Planner impact assessment and bounded replanning. Preserve valid existing plans and decisions; if nothing needs changing, return no change. Validate all affected members, not just the new/departing one. Do not silently apply changes or cancel commitments.

**After Final Plan Approval:** Owner's current proposed rule is that new arrivals are viewers only. No preferences, votes, writes or effect on group planning. Existing participants retain collaboration and revision re-approval rights. Today Option C participant invitation closes terminally; viewer access requires a future authorized sharing design, not reopening or bypassing the link. Viewer scope, revocation and privacy remain to be designed. Viewers do not count in participant approval thresholds. Partial attendance versus leaving the trip must also be distinguished.

## 4. Preference Experience & Group Intelligence — Unit 04

Preserve the existing structured required/flexible constraint foundation. Improve the preference experience and group planning in parallel.

| Input | Meaning |
| --- | --- |
| Hard constraint | Non-negotiable requirement; validate against known evidence, never silently relax |
| Must-do experience | Future high-priority personal trip goal; deferred from Preference V2 |
| Soft preference | Desirable, negotiable |
| No specific soft preference | Blank or explicitly neutral ordinary interests, pace or budget target; no preference weight |
| Unknown requirements | Member has not submitted/confirmed hard constraints; never assume absence |

Destination-aware preference discovery comes first on the existing single page: lightweight icon/text Compact Experience Cards for local experience types, Experience Chips for general interests, plus custom input. No photos or multi-step wizard. Share the public destination catalog across members and trips, preserve specific Planner-facing semantics, and fall back to general interests on a miss. Core destination knowledge first; seasonal context later. Provide an online-source-backed approximate Budget Guide (local food, activities and transport; excludes accommodation/flights and unplanned shopping) and optional budget sliders; estimates never become constraints automatically. Avoid duplicate date/budget entry.

Every submitting member must explicitly confirm additional hard constraints (none or complete supported requirements); no defer/skip option. Ordinary soft preferences may be blank without imposing a default preference. A nonsubmitting member's hard constraints remain unknown. Must-do Experience is deferred. See [Preference Experience V2](../tasks/preference-experience-v2/README.md) for the detailed contract.

Keep member-level associations instead of relying solely on a deduplicated interest union. Explore average utility, least-misery safeguards, whole-trip sequential fairness and later split/rejoin. Coverage proxies are not measured satisfaction. PA-03C research already addresses some of this; consult its phase record and evaluations rather than duplicating work or assuming live integration.

Privacy target: two choices, Only Cadensy (default) and Whole group (explicit); Organizer and participants have equal privacy rights. Never expand existing Organizer-only grants during migration. Separate public preferences, planning-only constraints and private conversation. Inference Protection is a priority research direction. Disclosure by several members can identify the remaining private member by elimination. Hide raw values, ownership, notes and unnecessary affected counts or threshold clues; provide safe alternatives and private explanations only to authorized recipients. Study indirect inference through repeated edits, outputs and group composition. No absolute anonymity promise. Private chat is not implicit consent to persist/share a requirement.

## 5. Planner product goals — Unit 05

Quality progression: grounded facts → feasible itinerary → personalized experiences → coordinated group needs → adaptive planning. The first two are prerequisites, not optional trade-offs for personalization.

- AI has autonomy for ordinary itinerary choices, not authority to override hard constraints, protected decisions or permissions.
- Return one primary plan and a small number of useful alternatives, not several competing full plans by default.
- First draft may use available submissions; disclose incomplete coverage and unknown evidence. Never claim every expected traveler is served.
- Conceptual outcomes: Ready (validated known requirements), Provisional (missing evidence), Needs Decision (material conflict), Unable to Plan (no acceptable plan found within evidence/search budget). These are product semantics, not new API enums. Failure to find a plan does not prove global infeasibility.
- Incremental planning: prefer no change, time adjustment, individual replacement, future personal/subgroup options, bounded day replanning, then full replanning only as a last resort. Use the smallest necessary valid change; stability must not trump feasibility or safety. Explain impact and use authorized review/apply.
- Show truthful progress from real execution, not fabricated percentages or private data. Keep agent execution state separate from the authoritative itinerary.

Planner owns initial and incremental candidate planning; Chat owns conversation, explanations, read-only answers and targeted suggestions. Application rules own identity, permissions, constraints, concurrency, approvals, validation and writes. No new agent count, framework or database is implied.

## 6. Collaboration and governance — Unit 06

Keep Collaborative Workspace V2 in maintenance. No CW V3 or redesign of independent TimeCard/ActivityCard semantics. Ordinary edits are direct, auto-saved on completed input/drop, synchronized and do not require votes or AI. Same-target stale edits lose to first successful commit; independent valid edits can succeed; offline is read-only. Overlap is advisory during editing and blocking where appropriate at final validation/export. Existing protected-edit rules and strict-majority durable protection remain.

Future split planning distinguishes interested, joining and approved. Approval scope should follow affected participants, not unrelated travelers. A personal activity is individually controlled unless it changes a shared commitment. Concurrent activities of disjoint members can be valid; check per-member availability, travel and shared meeting feasibility. This is a future participation model, not a current relaxation of validation.

Keep Final Plan Approval bound to the current itinerary version; current participants can edit and re-approve. After initial invite closure, future new arrivals are read-only viewers (section 3).

Owner prefers **one user-facing confirmation concept** rather than separate Approved/Booked experiences because Cadensy has no external booking/commerce function. Target Planned/Confirmed presentation; no separate Booking Management roadmap. Existing booked marker and actual-commitment guards remain in force until a specific migration/interaction contract is designed and tested. Do not delete protections or imply external reservations were made/canceled.

## 7. Travel execution boundary — Unit 07

All in-trip features are deferred. Current scope is travel planning before departure. Future optional Travel Mode, user-triggered adjustments for delays/closures/weather, in-trip split/rejoin, execution states and later proactive reminders may extend the same plan. Prefer reactive first; protect recorded past activities and never infer completion solely from elapsed time. No continuous GPS tracking or proactive monitoring now. Planning-time meeting feasibility for future subgroup itineraries is distinct from real-time tracking.

## 8. Personal Travel Profile & retention — Unit 08

**Personal Travel Profile is a priority future capability**, not merely a retention feature. Explicitly saved long-term interests, typical pace and lasting requirements can reduce repeated input. Trip-specific dates, budgets, companions and Must-do experiences stay scoped to the trip. On each new trip offer selective reuse, review hard constraints again, and add destination-aware suggestions. Long-term storage consent is separate from permission to share with a group. Users should review/edit/remove saved preferences; no automatic ingestion of all private chats or need for a vector database.

Registered users can retain trips; Guests need account binding for account-level history. Focus on return at the next real trip, not daily activity. No photo diary, social network or notification campaign now.

The 2026-12-17 design amendment establishes parallel L1 Explicit Profile, L2 Preference Reuse and L3 Intelligent Learning research. AI proposes profile updates from authorized history; the user confirms. Personal Travel Profile and Trip Preferences are related but never automatically overwrite each other or trigger replan of existing trips. These remain priority future capabilities; see [Preference V2 Design 05](../tasks/preference-experience-v2/README.md#6-design-05--personal-travel-profile-priority-future-workstream).

## 9. Business model, validation and economics — Unit 09

Pre-launch and free. Validate value with small real groups before charging or advertising. Future hypothesis: Freemium + Pay per Trip; one trip entitlement shared by participants, not mandatory separate member subscriptions. Charge for added capacity, not basic safety, privacy or constraint protection. No price is approved. No flight/hotel transactions, commissions, external orders or payment system in current scope.

Track end-to-end costs per successful initial plan and complete trip lifecycle (model, search, places/routes, compute, storage, retries, maintenance). Incremental planning and bounded execution serve both experience and economics.

Candidate north star: Successfully Coordinated Group Trips (at least two participating travelers, initial plan, necessary validation, current-version agreement and export readiness; validate definition against actual feedback). Supporting metrics: time to first value, invite-to-join, preference completion, Organizer effort, adoption, individual satisfaction, known constraint satisfaction, preference coverage, plan stability, latency, cost, returning Organizers and Guest conversion. Existing events follow [analytics definitions](../analytics/activation-funnel.md); new metrics need separate contracts, not renamed historical events. No observed conversion, satisfaction or revenue targets yet.

GTM suggestion: founder testing → 3–5 real travel groups in private beta → evidence of reduced coordination burden and adoption → organic invites/demo → monetization experiment. Potential differentiation: grounded travel intelligence, group intelligence, individual/shared experiences, adaptive planning, personal profiles, trust/privacy. These are hypotheses, not demonstrated moats.

## 10. Product blueprint & roadmap — Unit 10

Target journey: Website/demo → account registration → minimal Trip Creation → invitation and preferences (can continue after first draft) → initial AI plan → collaborative workspace → bounded incremental planning on membership/requirement changes → current-version final approval and validation → export/save → future profile reuse for next trip.

Six reinforcing product capabilities: User Understanding, Travel Intelligence, Group Intelligence, Planning Intelligence, Collaborative Workspace, Trust & Privacy. They are not six separate systems.

Phases are capability groupings, not strict dependencies or release dates. Keep pre-trip scope through Phase 4. Preference Experience V2 and Adaptive Group Planning can be researched in parallel; avoid competing writers and duplicate PA work. Personal Travel Profile L1 (explicit), L2 (reuse), and L3 (AI-suggested learning with user confirmation) are parallel priority research directions; demo and binding can move earlier if beta needs justify them.

| Phase | Scope | Exit evidence |
| --- | --- | --- |
| 1 — Product Foundation (current) | Fix core bugs, maintain CW V2, complete authorized Planner roadmap and product integration | Reliable create/join/preferences/generate/edit/approve/export journey; privacy and safety regressions; separate release evidence |
| 2 — Personalized Planning | Minimal inputs, destination-aware preferences, sourced budget guidance/sliders, mandatory hard-constraint confirmation, individual/group understanding, incremental planning and privacy inference | Lower input burden and validated local adjustment |
| 3 — Advanced Group Intelligence | Shared/subgroup/personal activities, scoped approvals, member-level feasibility and split/rejoin | One coordinated itinerary with different experiences and validated meeting points |
| 4 — Personal Travel Ecosystem | Personal Travel Profile, cross-trip reuse, Guest binding, demo and organic retention | Easier subsequent trip planning demonstrated |
| 5 — Adaptive Travel Companion (long term) | Travel Mode, reactive in-trip changes, execution progress, optional proactive assistance | Evidence of in-trip value; separate authorization |

| ID | Consolidated product backlog | Phase |
| --- | --- | --- |
| BP-01 | Minimal Trip Creation inputs | 2 |
| BP-02 | Later member invitations and journey improvements | 1–2 |
| BP-03 | Interactive demo | 2–4 |
| BP-04 | Guest account binding | 2–4 |
| BP-05 | Destination-aware preference elicitation | 2 |
| BP-06 | Must-do experience | Deferred; not Preference V2 |
| BP-07 | Progressive preference collection | 2 |
| BP-08 | Member-level preference modeling | 1–2 |
| BP-09 | Group fairness | 1–3 |
| BP-10 | Privacy inference protection research | 2, ongoing |
| BP-11 | Incremental planning on member/requirement changes | 2 |
| BP-12 | Authorized read-only viewer after final approval | 2 |
| BP-13 | Unified user-visible confirmation state | 2 |
| BP-14 | Personal/subgroup activities | 3 |
| BP-15 | Member-level conflict detection | 3 |
| BP-16 | Shared synchronization points | 3 |
| BP-17 | Personal Travel Profile (priority future; L1/L2/L3 parallel research) | research from 2; mature in 4 |
| BP-18 | Cross-trip preference reuse | 4 |
| BP-19 | Travel Mode | 5 |
| BP-20 | Proactive travel intelligence | 5, after reactive |
| BP-21 | Freemium / Pay per Trip experiment | after product validation |

IDs are the Unit 10 product backlog, not GitHub issues, engineering task IDs or authorizations. Keep task design and evidence in their established homes.

## 11. Ownership, research sequence and evidence

Product/Business Advisor owns user journeys, business rules, prioritization and business acceptance; Owner decides. AI Researcher/Architect own technical research and evaluation. Frontend/Backend implement agreed contracts; Grok DD coordinates delivery; Harness/Cloud supply targeted verification and operational support.

Preference Experience V2 product design is confirmed and recorded in its [task home](../tasks/preference-experience-v2/README.md) (BP-05/07/08/10, BP-17 compatibility; BP-06 deferred). Next technical design and authorization belong to the relevant owners; Adaptive Group Planning (BP-11) remains separate, then model Individual & Shared Experience (BP-14/15/16). No implementation, spend, merge or deployment is authorized by this archive.

Open decisions: exact onboarding fields, viewer access scope, binding/recovery, privacy-safe explanations, confirmation/booking migration, incremental trigger/apply policy, participation scope and profile consent. Resolve at relevant task boundaries.

This archive records Owner discussion, not new user research or a fresh competitor audit. CW V2 is merged per its archive; production readiness remains separate. For evolving Planner status use the [Planner engineering record](../../AI_enhanced/next-generation-agent/README.md), not the historical Unit 10 snapshot. Real-user benefit, general fairness gains and commercial hypotheses remain unproven.
