# Preference Experience V2

*Discover the destination. Understand the traveler. Respect every voice.*

**Status:** Current delivery scope (**PE-01–09 & PE-11**) implemented across Slice 1 (PR #149), Slice 2 (PR #150), and Slice 3 (PR #151, merged to `main` at `f9486d2` with 12/12 CI checks passed on 2026-12-18). **Production deployment, live paid online research/FX providers, and live user observation remain NOT RUN.** This record does not authorize deployment or spend.

[Application index](../../README.md) · [Product strategy](../../product/PRODUCT_STRATEGY.md) · [Current product contract](../../product/PRODUCT.md) · [Planner engineering](../../../AI_enhanced/next-generation-agent/README.md) · [CW V2](../collaborative-workspace-v2/README.md)

## 1. Context and scope

Preference Experience V2 improves how members discover and express preferences for a pre-trip group itinerary. It is not a new onboarding wizard, booking product, destination recommendation service or constraint engine. Keep the single Preferences page, existing navigation/session ownership, AI first draft and human collaboration. Do not rebuild CW V2.

Design reference: [3e97893](https://github.com/shnnzdx/Cadensy/commit/3e97893b7c097946fcbca6358872b4cba51831a3), inspected during Design 01–02: [PreferencesPage](https://github.com/shnnzdx/Cadensy/blob/3e97893b7c097946fcbca6358872b4cba51831a3/trip/src/final/FinalApp.jsx#L880-L1100), [AccountPage](https://github.com/shnnzdx/Cadensy/blob/3e97893b7c097946fcbca6358872b4cba51831a3/trip/src/final/FinalApp.jsx#L1100-L1173), [interest matcher](https://github.com/shnnzdx/Cadensy/blob/3e97893b7c097946fcbca6358872b4cba51831a3/backend/app/agents/planner_agent/group_intelligence.py#L12-L57). These are historical design-review pins, not assertions about every latest source path. At archive base [1e5cede](https://github.com/shnnzdx/Cadensy/commit/1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22), the Planner record reports PA-04 complete, PA-05A evaluation preparation; no deployment or further paid run authorized. Recheck actual source and open PRs before engineering. Do not revert or duplicate PA work.

## 2. Design 01 — Single-page preference journey

- Start with enjoyable experiences rather than dates/budget: destination-specific choices, then general interests, then pace, availability and budget, then explicit confirmation of additional hard constraints. Keep one page and progressively disclose detailed controls.
- Preserve the existing three-interest limit for the first iteration, unless a later contract changes it. No silent replacement of selected interests; retain custom input, optional soft interests and an explicit neutral state through blank input. Reconcile saved values when editing.
- Preserve Relaxed, Balanced, Full schedule; improve descriptions without prescribing a fixed number of activities. Leaving pace blank imposes no specific pace preference.
- Confirm attendance against Organizer's existing dates; reveal date-window selection only if necessary. Do not re-enter the entire trip date range.
- Budget is approximate local spending per person; exclude flights and accommodation. See section 4 for source-backed guidance and sliders.
- Hard-constraint confirmation is mandatory for each submitting member; privacy choices are equal for every member, Organizer included. Must-do Experience is deferred. Preserve compatibility with future Personal Travel Profile.

No new wizard, extra registration fields or mandatory soft-preference form. Current post-create route and guest access remain unless separately changed.

## 3. Design 02 — Destination-aware Experience Discovery

| ID | Confirmed decision |
| --- | --- |
| ED-01 | Recommend experience types, not specific venues or itinerary commitments. |
| ED-02 | Compact Experience Cards (icon, title, concise description) for local experiences; Experience Chips for general interests. Use shared lightweight icons, not photos. Around six local options is a starting layout, not a fixed knowledge limit. |
| ED-03 | Reuse the same public destination catalog across members and trips. Member selections remain separately scoped. |
| ED-04 | Prioritize stable Destination Core; defer seasonal context, live festivals and show schedules. |
| ED-05 | Preserve specific Planner-facing meaning, not only broad parent categories. |
| ED-06 | Catalog miss, research failure or delay must not block preference collection. |

Example: Tokyo may offer Japanese Gardens, Anime & Manga, Ramen Culture, Tea Culture, Vintage Fashion and Local Neighborhoods. These illustrate categories, not a researched or verified catalog. General interests and custom input remain available. Do not mistake an ordinary museum tagged Culture for evidence of Tea Culture.

Destination Knowledge is a business capability, not a mandate for another agent or service. It comprises Experience Catalog, Budget Guide, existing Place Knowledge and later Seasonal Context. Share only public destination facts; key knowledge to the correct resolved destination and relevant freshness/context. Prefer available catalog; on miss use bounded research and reuse results. Avoid duplicate research when multiple members open the page. If data arrives later, add options without overwriting selections or resetting drafts; no automatic research is required for every visit. Generic interests and manual entry remain available even when research fails.

Catalog labels, descriptions, stable semantics and provenance must support candidate search and verified matching. Broad parent categories may help search, but must not certify specific experience coverage. Preserve custom interest semantics; mark unsupported/unverified matches honestly. Exact ontology, storage, research provider, cache invalidation and retrieval strategy are engineering decisions. No image supply chain in this scope.

## 4. Design 03 — Preference and constraint semantics

| ID | Confirmed decision |
| --- | --- |
| PS-01 | Distinguish Interest, Flexible Requirement and Hard Constraint; retain existing required/flexible semantics. |
| PS-02 | One user-facing entry for budget/availability; retain authoritative backend constraint protection and avoid duplicate contradictory input. |
| PS-03 | Source-backed approximate local Budget Guide and slider-based budget entry. |
| PS-04 | Blank ordinary preference means no specific preference; no forced Balanced/default-interest vote. |
| PS-05 | Every submitting member must explicitly confirm additional hard constraints (none, or enter complete requirements). No skip/add-later submission path for this confirmation. |
| PS-06 | Reuse existing constraint engine; Must-do Experience is deferred. |

Ordinary interests, pace and budget inputs may remain blank. System scheduling assumptions are not member preferences or fairness votes. A member with no soft preferences remains a full participant whose hard constraints must be protected. A member who has not submitted at all is different: constraints are unknown, not confirmed absent. Initial generation may use available submissions; do not claim absent members' unknown needs are met.

### Budget Guide and sliders

Research online public local cost information, with sources, date/recency, currency and assumptions. Provide approximate per-person range for food/drinks, activities/admission and local transport; exclude hotel/accommodation, flights and unplanned personal purchases. Reuse city-level cost evidence across trips; scale transparently by applicable participation days and convert currencies with sourced rates when needed. Explain estimate limits; missing or stale evidence should be labeled or fall back to manual/optional entry, never invented prices. Do not substitute broad city estimates for verified individual itinerary costs or imply an expense guarantee.

Ideal budget is a soft target; maximum acceptable budget is an explicit boundary when supplied and confirmed. Both use slider interaction analogous to date-duration selection, with destination/duration/currency-appropriate scale and step, accessible keyboard/mobile interaction and a precise entry path beyond slider range. Do not silently raise a confirmed maximum when the ideal changes, or turn an estimated range/default thumb position into a saved preference. Validate ideal <= maximum, valid amounts/currency (including explicit zero versus blank), and allow leaving either or both unset. Exact slider limits/step and presentation require technical/UX design. Budget estimates are public guidance, not individual budget values. Known, estimated and unknown itinerary costs must remain distinct; unknown never equals zero.

### Required confirmation

Show a required question: no additional requirements / I have specific requirements. If specific, collect and validate structured parameters and importance before submission. Existing date and maximum-budget constraints must be reflected consistently without repeat entry. Preserve supported categories: time window, budget ceiling, date range, walking limit, dietary, avoid tag. Unsupported free-text cannot be promised enforceable; explain limitations, request clarification or supported entry. A submitted none state must not contradict saved hard requirements; it means no additional requirements beyond those already confirmed. Do not clear valid saved constraints by changing presentation. No constraint relaxation or plan mutation through an unconfirmed AI inference.

## 5. Design 04 — Privacy and disclosure protection

Target two visibility choices only: **Only Cadensy** (default, authorized planning/validation) and **Whole group** (explicit disclosure). Organizer and participants have equal privacy rights; Organizer retains management authority, not access to private preferences. No new Organizer-only grants. Existing Organizer-only data requires an audited safe transition, never automatic expansion to Whole group. A conservative private mapping with user reconfirmation is a candidate; review migration/read paths before deciding. Do not silently discard values or expand access.

Correct misleading unconditional privacy/anonymity copy. State what selected visibility actually means. Apply authorization to every server read, model input, tool, derived result, log, analytics event, notification, cache and share/export surface. Public destination caches contain no private member data.

| Layer | Product requirement |
| --- | --- |
| Data Privacy | Prevent direct disclosure of raw private values/owners. |
| Explanation Privacy | Public output explains actionable alternatives without private identity, exact thresholds or raw reasons; authorized private view can explain the member's own requirements. |
| Inference Protection | Owner-priority research: reduce indirect identification and threshold inference from public values, small groups, member count, repeated edits and queries. |

Example: if three members publicly share budgets, a warning about a private fourth budget can identify its owner. Repeated plan edits and pass/fail feedback can narrow a hidden threshold even when names and values are omitted. Research safe public responses, minimal necessary disclosure and adversarial testing of repeated requests and membership changes; never weaken actual constraint enforcement to conceal a conflict. Do not promise absolute anonymity or claim inference risks are solved by hiding names. Distinguish current two-level visibility/copy work from deeper explanation and inference research. Maintain existing protections while technical design is pending.

## 6. Design 05 — Personal Travel Profile (priority future workstream)

Account-level long-term travel understanding, not a required registration step. Reuse existing Travel Profile entry where appropriate; the page was a placeholder at the design pin. Long-term interests, typical pace and lasting dietary/walking/time requirements may be explicitly saved. Destination-specific interests may be retained only when relevant and authorized; dates, actual trip budget and companions are trip-specific. Keep saved privacy preference separate from actual disclosure consent.

L1 Explicit Profile (user edits), L2 Preference Reuse (user saves/selects prior preferences), and L3 Intelligent Learning (AI proposes profile updates from authorized history) are to be researched and designed **in parallel**, not L3 deferred until L1/L2 mature. User confirms suggested updates; no automatic profile mutation, unrestricted private-chat ingestion or unapproved history retention. Let users inspect, edit, decline or remove suggestions and saved preferences.

**Personal Travel Profile and Trip Preferences are related but never automatically overwrite one another.** New trip can prefill selected saved soft preferences, allow overrides, and require explicit confirmation of hard constraints. Updating this trip does not change long-term defaults or other trips; changing profile does not replan existing trips. Long-term saving and each trip's group disclosure require separate authorization. Guest account binding is a separate scope; preserve existing membership and privacy on future conversion.

All three levels are priority future research, not current PE delivery requirements. No particular model, vector store, memory architecture or collection policy is approved here.

## 7. Design 06 — Planner integration

Target journey: Trip Creation -> reusable public Destination Knowledge preparation -> preference discovery -> mandatory hard-constraint confirmation -> member-scoped submission -> Group Intelligence -> Planner research/initial candidate -> authorized application -> Collaborative Workspace.

Use existing PA and domain boundaries. No new writer or direct AI mutation. Preserve member-specific interests, availability, pace, requirements, consent and currency; provide only necessary authorized projections. An exact verified experience match is not the same as a broad-category match. Coverage is not measured satisfaction. Research catalog and guide can be reused by Planner but are not verification of a concrete venue, route or activity cost.

Current preference changes retain needs-refresh semantics until separately approved integration. Future bounded impact assessment should distinguish interest/pace/ideal-budget adjustments, maximum-budget or hard-constraint changes, newly submitted member needs and removed preferences. If still acceptable, preserve plan; otherwise propose minimum necessary valid adjustment with authorized review/application. No full regeneration or paid call for every edit. Unknown constraints of nonsubmitting members remain unknown. Incremental planning is a separate coordinated PA/product workstream, not part of page-only release.

## 8. Delivery scope and ownership

PE IDs consolidate Design 01–06; earlier provisional PE lists are superseded. These are product capabilities, not assigned coding tasks.

| ID | Capability | Scope |
| --- | --- | --- |
| PE-01 | Single-page experience-first flow | Current design |
| PE-02 | Shared Destination Experience Catalog | Current design |
| PE-03 | Compact cards + general chips + custom interests | Current design |
| PE-04 | Optional travel pace UX | Current design |
| PE-05 | Online source-backed Budget Guide | Current design |
| PE-06 | Budget sliders | Current design |
| PE-07 | Deduplicate date/budget input | Current design |
| PE-08 | Mandatory additional-hard-constraint confirmation | Current design |
| PE-09 | Two visibility choices; equal privacy | Current design |
| PE-10 | Inference Protection | Priority research, ongoing |
| PE-11 | Specific experience semantics into Planner | Current design; coordinate PA |
| PE-12 | Personal Travel Profile L1/L2/L3 | Priority future; parallel research |
| PE-13 | Incremental Planner integration | Separate workstream |
| PE-14 | Seasonal Context | Future |
| PE-15 | Must-do Experience | Deferred |

Product Advisor defines business acceptance. Frontend owns interaction and state within the existing preference flow; Backend owns validated persistence, confirmation state, visibility/read authorization and safe migration; AI Researcher/Architect own destination research/grounding, semantic matching, inference-risk experiments and profile-learning research in coordination with application owners. Avoid parallel schema writers and duplicate PA work. Grok DD coordinates implementation after Owner authorization. No Trip Creation redesign, CW V3, booking, travel-execution, photos or new commerce scope in this task.

## 9. Product acceptance and evidence plan

| Area | Required evidence before declaring delivery |
| --- | --- |
| UX | Desktop/mobile single-page journey; local cards first; no photo dependency; selection limit without silent replacement; custom/blank soft choices; failed or delayed catalog cannot block or overwrite drafts; accessible slider and precise input. |
| Destination Knowledge | Different cities have relevant distinguishable catalogs; same resolved destination reuses knowledge across members/trips; deduplicated concurrent misses; provenance/freshness/currency visible for guide; no invented prices; failure fallback. |
| Constraint correctness | No submission without explicit hard-requirement confirmation; specific needs require valid parameters; none does not discard existing confirmed restrictions; no duplicate date/budget inputs or conflicting backend interpretation; unknown costs not zero; ideal cannot exceed maximum; no silent budget-ceiling increase. |
| Planner | Selected specific experiences affect candidate search/matching; broad tag alone cannot certify coverage; empty soft preference adds no weight; missing submissions not treated as none; no regression in hard constraints or protected commitments. |
| Privacy | Only Cadensy vs Whole group tested across account/Guest, Organizer/Participant, reads/writes/reload/exports/AI/logs/cache; no expanded disclosure of legacy Organizer-only values; private explanations scoped; repeated-query and small-group inference research documented with residual risk. |
| Continuity | Existing plan stays unchanged on preference save; current refresh contract holds; future profile/seasonal/Must-do and incremental paths not falsely shown as live. |

Before implementation inspect exact current source, existing tests, analytics and harness map. Reuse established seams; define task-local engineering slices, negative cases and evaluation evidence. Potential checks from design pin: budget currency propagation, empty-interest restoration, default pace, separately persisted constraints and privacy copy. These are investigation targets, not confirmed current bugs. User research, real online destination/budget data, actual latency/cost, matching/evaluation results and live acceptance are unmeasured. Do not run paid providers without separate authorization.

## 10. Decisions and continuation

2026-12-17: Owner confirmed six designs with corrections: experience first; keep one page; shared destination catalog; compact icons rather than photos; source-backed approximate local budget and sliders; blank soft preferences neutral; mandatory hard-constraint confirmation; two visibility levels/equal privacy; prioritize inference protection; defer Must-do; profile L1/L2/L3 parallel; profile/trip no automatic overwrites. This record supersedes conflicting earlier Unit 01–10 guidance and interim design prototypes. Original strategic baseline remains in [PR #129](https://github.com/shnnzdx/Cadensy/pull/129).

Open engineering decisions: bounded live-research provider policy for unseeded cities; PE-11 structured interest semantic matching contract with PA (Slice 3); inference threat model (PE-10); future profile consent/learning (PE-12) and authorized incremental trigger (PE-13). No deployment or production observation claim. Append evidence here rather than creating competing task records.

## 11. Subtasks & Delivery Index

Preference Experience V2 workstreams are organized into child task folders under this directory:

| Subtask | Scope | Status | Record |
| --- | --- | --- | --- |
| **01 — Core Delivery Archive** | PE-01–09 & PE-11 across Slice 1 (PR #149), Slice 2 (PR #150), Slice 3 (PR #151, merged at `f9486d2`, 12/12 CI green); closeout, retrospective & handoff | **Merged on `main`** (deployment / live providers / production observation `NOT RUN`) | [01-core-delivery/README.md](./01-core-delivery/README.md) |
| **02 — PE-10 Inference Protection** | Small-group inference threat model (T1–T5), Owner-confirmed defenses (P1–P4), residual-risk boundary, and adversarial verification plan | **Design confirmed** (`NOT RUN` for implementation / adversarial execution) | [02-inference-protection-pe10/README.md](./02-inference-protection-pe10/README.md) |

- Independent parallel AI Researcher workstream delegated from PE-10: [AI Chat Privacy Red-Teaming](../ai-chat-privacy-redteam/README.md) (`NOT RUN`).
