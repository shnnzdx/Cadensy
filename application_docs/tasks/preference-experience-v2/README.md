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

## 11. Slice 2 Implementation Record (2026-12-18)

### Scope implemented
- **Backend — Shared Destination Knowledge, Budget Guide & FX (`backend/app/domain/destination_knowledge/`)**:
  - Public, trip-independent tables `destination_knowledge` and `fx_rate` added via linear Alembic migration `pe0220261218` (`down_revision = pe0120261217`), plus lossless `preference.interest_selections` and `preference.budget_conversion_snapshot` JSON columns (preserving existing decimal `ideal_budget` / `maximum_budget` precision).
  - Six seeded cities (`tokyo`, `kyoto`, `paris`, `london`, `chicago`, `new_york`), each with 6 semantically distinct experience types (`experience_id`, `semantic_key`, `title`, `description`, `icon_key`, `parent_categories`, `source_refs`) and source-backed daily local spending guides (`food_drinks`, `activities_admission`, `local_transport`, `provenance.sources`, `as_of_date`, `expires_at`, `assumptions`).
  - Official ECB Euro reference FX rates (2026-12-17) seeded idempotently across `USD, CAD, CNY, EUR, GBP, JPY` (`Numeric(18, 8)`).
  - New authenticated endpoint `GET /api/trips/{trip_id}/destination-knowledge?member_currency={ISO4217}` (Account & Guest scoped; returns HTTP 200 with explicit `missing` status on unseeded cities; never triggers paid external calls).
  - Extended `GET/PUT /api/trips/{trip_id}/preferences/me` with authoritative structured `interest_selections` (max 3, server-validated against destination catalog, preserving legacy `top_interests` compatibility and previously saved retired catalog items) and cross-currency `budget_conversion_snapshot` using `Decimal` arithmetic with conservative `ROUND_FLOOR` on `converted_maximum_budget`.
  - Planner & validation boundary (`capabilities.py`, `generator.py`, `final_validation.py`): resolved cross-currency budgets convert into `trip_currency`; unresolved or expired FX snapshots emit `hc-budget-currency` (`currency_unverified=True`), `BUDGET_UNVERIFIED`, or `required_budget_currency_unverified` without leaking member identity or private amounts. `interest_selections` enters `AnonymousMemberPreference` as a read-only projection only.
- **Frontend — Experience-First Preferences UI (`trip/src/final/FinalApp.jsx`, `preferenceContract.js`, `ExperienceIcon.jsx`, `TripAppState.jsx`, `product-unification.css`)**:
  - Single-page progressive disclosure in locked order: Discover `[Destination]` → What else do you enjoy? → Your travel pace → When can you join? → Your travel budget → Additional requirements & privacy → Save preferences.
  - Lightweight SVG Experience Cards (no photos), unified 3-interest cap across cards/chips/custom input without FIFO replacement, inclusive calendar participation days scaling, Budget Guide card with provenance/exclusions, currency selector with confirm/cancel dialog when amounts exist, independent Ideal/Maximum sliders + exact inputs + Clear buttons (manual fallback when guide/FX missing), scope-fenced async state with retry banner on `GET /preferences/me` failure.

### Verified local evidence (2026-12-18)
- **Backend pytest (local PostgreSQL 18)**: `85 passed` across `test_pe_v2_slice2_discovery_budget_fx.py`, `test_pe_v2_slice1_semantics_privacy.py`, `test_preferences.py`, `test_activation_migration_postgres.py`, `test_v040_schema_migration.py`, `test_option_c_final_plan_postgres.py`, `test_planner_pa04b_integration.py`, `test_pa04c_closeout.py`.
- **Alembic replay (clean disposable PostgreSQL DB)**: `upgrade head` (`pe0220261218`) → `downgrade -1` → `upgrade head` passed.
- **Frontend contract tests**: `25 passed` (`pe-v2-slice1-preferences.test.mjs`, `pe-v2-slice2-preferences.test.mjs`, `p0c-preferences.test.mjs`, `trip-preview-integration.test.mjs`), plus `12 passed` (`final-plan-approval-panel.test.mjs`, `generation-lifecycle.test.mjs`) and `37 passed` (`test_planner_pa04a_contract.py`, `test_pa04d_export_cost.py`).
- **Builds & Harness**: `cd trip && npm run build`, `cd frontend && npm run build:trip-preview`, `node harness/cli.mjs validate` (11 features valid).
- **Local Chromium browser acceptance (disposable PostgreSQL)**:
  - `node harness/cli.mjs runtime frontend.product-browser-acceptance --run` — **PASS** (`PUBLIC-SIGNUP-CREATE-TRIP` & `PRODUCT-WIDE-BROWSER` across 1440px, 1280px, 390px).
  - `node harness/cli.mjs runtime planner.product-acceptance --run` — **PASS** (Scenarios A, B, B-workspace, C, D, E, F).

### Residual limitations & Slice 3 handoff boundary
- Only 6 cities are pre-seeded in `destination_knowledge`; unseeded cities return `missing` and degrade cleanly to general/custom interests and manual budget entry.
- Seeded ECB FX rates are static reference rates as of `2026-12-17` (valid until `2027-06-30`); automated periodic FX refresh is not part of Slice 2.
- **Slice 3 (PE-11)** owns structured specific-experience matching in Planner (`group_intelligence.py`, candidate research, and scoring); Slice 2 intentionally leaves Planner prompts, search strategy, scoring, and PA-05 frozen evaluation assets untouched.

## 12. Slice 3 (PE-11) Implementation Record (2026-12-18)

### Scope implemented
- **Planner Contracts & Projection (`backend/app/agents/planner_agent/contracts.py`, `capabilities.py`, `security.py`)**:
  - Added machine-readable `InterestMatchClassification` (`verified_specific`, `verified_general`, `broad_recall_only`, `unverified`), `InterestMatchResult`, and `CandidateSearchHint` contracts.
  - Extended `SoftPreferenceSummary` with backward-compatible `interest_selections` (`default=()`) and normalized structured selection projection in `_member_profiles`, `_aggregate_soft_preferences`, and `_anonymize_member_preferences`.
  - Extended `ProtectedDataRegistry.register_group` to guard unique labels from `interest_selections` at outbound and trace boundaries alongside `interests`.
  - No DB schema migration was needed (Slice 2 already persisted `preference.interest_selections`).
- **Deterministic Candidate Search & Specific-Experience Semantics (`backend/app/agents/planner_agent/experience_semantics.py`)**:
  - Added specific evidence keyword registry covering all 36 seeded catalog experiences across Tokyo, Kyoto, Paris, London, Chicago, and New York plus canonical specific-experience patterns (`tea_culture`, `ramen_culture`, `japanese_gardens`, `anime_manga`, `vintage_fashion`), with word-boundary/token-aware matching and dynamic umbrella-word stripping for unseeded `destination_experience` labels.
  - Added `build_candidate_search_hints(brief)` and `search_candidates_for_brief(place_reader, brief)` (zero paid calls) feeding specific experience semantics and verbatim custom text into candidate discovery while isolating broad `parent_categories` strictly as secondary recall hints (`certifies_coverage_from_recall_categories=False`).
- **Strict Tiered Matching & Honest Coverage (`backend/app/agents/planner_agent/group_intelligence.py`, `optimization.py`)**:
  - Upgraded `match_interest`, `commitment_match`, `coverage`, `group_score`, `coverage_objective`, `add_solver_terms`, and `diagnostics` to evaluate structured `interest_selections` while preserving full backward compatibility for legacy string `interests`.
  - Enforced the **Broad Parent Category Non-Certification** invariant: a place matching only a broad `parent_category` (e.g., an ordinary museum tagged `culture`/`museum` for `Tea Culture`, a generic restaurant tagged `food` for `Ramen Culture`, or a generic park tagged `nature`/`park` for `Japanese Gardens`) is classified `broad_recall_only` with `score = 0` and `certified = False`.
  - Preserved custom interests verbatim (`verified_specific` on explicit verified place evidence, explicitly `unverified` otherwise).
  - Added `evaluate_experience_coverage(...)` (and exposed it in `diagnostics()["experience_coverage"]`) with explicit machine-readable counts and honesty note stating coverage reflects verified place evidence only, never measured traveler satisfaction.
  - PA-05 frozen evaluation datasets, oracles, and graders were left completely untouched.

### Verification evidence (2026-12-18)
- **VERIFIED-PASS (local PostgreSQL 18, zero paid calls)**:
  - `backend/tests/test_pe_v2_slice3_planner_semantics.py` — **7 passed** (`Tea Culture` vs ordinary museum + word-boundary guard; `Ramen Culture`, `Japanese Gardens`, `Anime, Manga & Arcades` broad-category non-certification; greedy & CP-SAT optimizer selection; verbatim custom interest & general legacy compatibility; candidate search hints & retrieval separation; end-to-end DB/API projection, neutrality, privacy guard, unresolved FX, and plan continuity with `needs_refresh`).
  - Combined 13-file backend regression suite (`test_pe_v2_slice3_planner_semantics.py`, `test_pe_v2_slice1_semantics_privacy.py`, `test_pe_v2_slice2_discovery_budget_fx.py`, `test_planner_agent_pa03c.py`, `test_planner_pa04a_contract.py`, `test_planner_pa04b_integration.py`, `test_pa04c_closeout.py`, `test_pa04d_export_cost.py`, `test_plan_generation.py`, `test_plan_day_variety.py`, `test_planner_agent_pa01.py`, `test_planner_agent_pa02d.py`, `test_planner_agent_pa02d_opt.py`) — **177 passed**.
  - Zero-paid offline PA-05 regression suite (`test_pa05a_evaluation_baseline.py`, `test_pa05bc_draft_reliability.py`, `test_pa05bc_execution.py`, `test_pa05_evaluation_reliability.py`) — **43 passed** (PA-05 frozen datasets, oracles, and graders untouched).
- **VERIFIED-PASS (Harness checks)**:
  - `node harness/cli.mjs validate` — **11 features valid**.
  - `node harness/cli.mjs verify planner.publication-lifecycle --run` — **37 backend passed + 7 frontend passed**.
- **NOT RUN**:
  - Live paid LLM / online destination research / external provider pilot runs (out of scope; zero paid API calls made).
  - Production deployment and live user observation.

## 13. Milestone Closeout, Retrospective & Handoff (2026-12-18)

### 13.1 Delivery Ledger & Pinned Evidence (Mainline Status)

| Slice | Scope | PR / Commit Pin | Alembic Revision | Mainline Delivery Summary |
| --- | --- | --- | --- | --- |
| Slice 1 | PE-04 neutrality, PE-07, PE-08, PE-09, C1–C5 | PR #149 (`e8cd521`) | `pe0120261217` | Merged to `main`. Fixed non-USD currency propagation into Planner, empty-interest & blank-pace neutrality, no silent 3-interest FIFO replacement, mandatory hard-constraint confirmation (`none` preserves existing constraints), deduplicated date/budget inputs, two-level equal privacy (`planning_only` / `everyone`) with conservative read handling of legacy `organizer`, and truthful privacy copy. |
| Slice 2 | PE-01, PE-02, PE-03, PE-05, PE-06 | PR #150 (`ef7ee69`) | `pe0220261218` | Merged to `main`. Added shared public `destination_knowledge` (6 seeded cities, zero PII, zero paid calls) & `fx_rate` (2026-12-17 ECB reference rates), Budget Guide provenance, experience-first 7-section single-page UI with lightweight SVG icons (no photos), Decision 01 (confirm-and-clear on currency switch), Decision 02 (unresolved FX saved raw, conservative `ROUND_FLOOR` on max cap, blocked from claiming hard-budget satisfaction in `capabilities.py` / `generator.py` / `final_validation.py`), structured `interest_selections` persistence, and real Chromium browser acceptance (`frontend.product-browser-acceptance` & `planner.product-acceptance`). |
| Slice 3 | PE-11 | PR #151 (`7f557e0` + keyword-tightening fix `970a179`, merged at `f9486d2`) | None (reuses Slice 2 schema) | Merged to `main` with 12/12 CI green (`CI Regression Gates` #884 & #885). Added `experience_semantics.py`, strict tiered matching (`verified_specific` / `verified_general` / `broad_recall_only` / `unverified`), broad parent-category non-certification, verbatim custom interest handling, `ProtectedDataRegistry` coverage for `interest_selections` labels, zero DB migration, zero edits to PA-05 frozen evaluation assets, and zero paid API calls. |

**Verification Boundary:**
- **VERIFIED**: Merged `main` @ `f9486d2`, GitHub Actions CI 12/12 passing, local PostgreSQL 18 unit/integration/Alembic replay tests, Harness validation, and Slice 2 real Chromium disposable-DB browser acceptance.
- **NOT RUN**: Production RDS migration / release promotion (`release_v040_schema.py` remains gated on separate release authorization), live paid LLM/online destination/FX providers, and real-user production observation.

### 13.2 Role Attribution (Honest Boundary)

- **Owner (Solutions Architect)**: Confirmed Design 01–06; settled all A/B product & architecture decisions (Option A seeded catalog before paid providers, per-member currency with Decision 01 confirm-and-clear, Decision 02 unresolved-FX safety, deferring teammate public preference view, authorizing PR merges & keyword tightening); coordinated cross-agent workflow.
- **Overall Technical Lead (Architect / Backend Lead)**: Conducted `main` (`ef455aa`) source investigation confirming all 5 design-pin issues; triaged A/B/C decisions and 3-slice roadmap; aligned Backend Contracts BC-01–BC-04; performed independent PR/CI reviews across #149/#150/#151 (including catching overly broad `ramen_culture` & `japanese_gardens` keywords in #151); authored closeout & handoff.
- **Frontend Engineering Lead**: Designed Slice 2 UI/UX, progressive disclosure flow, component specs, currency-switch confirmation flow, and edge-case state matrix.
- **Antigravity (Implementation Agent)**: Executed backend/frontend code, Alembic migrations (`pe0120261217`, `pe0220261218`), local PostgreSQL 18 pytest suites, real Chromium browser acceptance runs, embedded Trip preview rebuilds, and PR delivery.

### 13.3 Architectural & Engineering Retrospective (Reusable Case Archive)

1. **Unstated vs Explicit Semantics (`null/unknown` vs `0/none/Balanced`)**
   - *Context/Problem*: Source audit at `ef455aa` revealed 5 latent semantic bugs (non-USD currency dropped so Planner skipped budgets; forced default `Balanced` pace; silent FIFO interest replacement at the 3-item cap; empty-interest `[]` not clearing stale client state; no explicit hard-constraint confirmation state).
   - *Alternatives & Trade-offs*: Defer fixes into a full UI rewrite vs. establish a deterministic backend/frontend semantic baseline first. Fixing semantics first avoided conflating UX changes with correctness bugs.
   - *Decision & Mechanism*: Delivered deterministically in Slice 1 (`pe0120261217`, `hard_constraints_confirmation`, `ideal <= maximum`, blank != `0`, blank pace = neutral, empty interests = zero weight) without speculative redesign.
   - *Obstacle/Review Catch & Fix*: Existing E2E fixtures assumed optional confirmation and legacy visibility defaults; Slice 1/2 aligned fixtures cleanly while preserving historical `NULL` rows as unknown.
   - *Outcome & Lesson*: Distinguishing `unknown`, `neutral/blank`, `explicit zero`, and `explicit none` at the schema and API boundary eliminates silent bias in group planning.

2. **Two-Level Equal Privacy Without Breaking Legacy Data**
   - *Context/Problem*: Legacy 3-tier visibility (`planning_only` / `organizer` / `everyone`) gave Organizer asymmetric access to private member inputs and contained a client-side `'planning'` vs `'planning_only'` mapping bug plus misleading anonymity copy.
   - *Alternatives & Trade-offs*: Destructively migrate legacy `organizer` rows vs. automatically expand them to `everyone` vs. block new writes while normalizing legacy reads conservatively.
   - *Decision & Mechanism*: Restricted all new writes and UI choices to **Only Cadensy** (`planning_only`, default) and **Whole group** (`everyone`); kept legacy `organizer` rows auditable in DB and normalized them conservatively to `planning_only` across every read, projection, AI, and log boundary.
   - *Obstacle/Review Catch & Fix*: Replaced misleading unconditional privacy copy with truthful visibility explanations and fixed bidirectional client mapping.
   - *Outcome & Lesson*: Conservative read normalization preserves auditability and prevents accidental disclosure expansion during privacy-model simplification.

3. **Cross-Currency Hard Budget Safety Under Missing/Stale FX**
   - *Context/Problem*: Allowing each member to enter budgets in their own currency creates hard-constraint risk when FX rates are missing, stale, or unavailable, or when users switch currencies with existing amounts entered.
   - *Alternatives & Trade-offs*: Force all members into Trip Currency vs. block saving when FX is unavailable vs. convert client-side with approximate rates.
   - *Decision & Mechanism*: Persisted raw member amount + currency alongside an authoritative server-side `Decimal` `budget_conversion_snapshot` using conservative `ROUND_FLOOR` on `maximum_budget`; required explicit confirm-and-clear when switching currencies with existing amounts (Decision 01); allowed saving raw budgets when FX is unresolved while emitting blocking/unverified flags (`hc-budget-currency` / `BUDGET_UNVERIFIED` / `required_budget_currency_unverified`) across Planner, Generator, and Final Validation (Decision 02).
   - *Obstacle/Review Catch & Fix*: Review caught stale FX quote reuse during currency switches (FE-03), initial hydration race overwriting saved budgets (FE-02), and SQLite unit tests lacking the `fx_rate` table; each received targeted regression tests.
   - *Outcome & Lesson*: Never fabricate converted ceilings or certify an unverified hard budget; fail closed on constraint certification while keeping user input non-blocking.

4. **Decoupling Broad Search Recall from Specific Experience Certification**
   - *Context/Problem*: Structured `destination_experience` selections (e.g., `Tea Culture`) share broad `parent_categories` (e.g., `culture`) with unrelated venues (e.g., an ordinary art museum). Naïve tag/family matching would falsely certify specific experiences.
   - *Alternatives & Trade-offs*: Drop `parent_categories` entirely (hurts candidate discovery) vs. treat parent categories as weak partial scores (still falsely certifies coverage) vs. separate search recall from verified certification.
   - *Decision & Mechanism*: Implemented `experience_semantics.py` with `CandidateSearchHint` (`certifies_coverage_from_recall_categories=False`) and 4-tier `InterestMatchClassification` (`verified_specific`, `verified_general`, `broad_recall_only` with `score=0`, `unverified`), preserving custom interests verbatim and guarding unique labels in `ProtectedDataRegistry`.
   - *Obstacle/Review Catch & Fix*: Independent PR #151 code review caught overly broad keywords (`noodle`/`noodles`/`izakaya` under `ramen_culture`, and generic `garden`/`gardens`/`botanical garden` under `japanese_gardens`), which were tightened in `970a179` with explicit negative regression tests.
   - *Outcome & Lesson*: Recall aids and coverage proof are separate concerns; independent keyword-precision review is essential to keep deterministic matchers honest.

### 13.4 Handoff & Next Workstreams (Ready Entry Points)

1. **PE-10 — Inference Protection (Owner-priority ongoing research)**: Threat modeling and adversarial test design for small-group and repeated-edit threshold inference without weakening hard-constraint enforcement — see [PE-10 Inference Protection Architecture & Threat Model](../inference-protection-pe10/README.md) and the delegated chat red-teaming task [AI Chat Privacy Red-Teaming](../ai-chat-privacy-redteam/README.md).
2. **Live Destination Knowledge & FX Provider Upgrade (Future, requires spend authorization)**: Plug bounded online research with single-flight deduplication and live dated FX refresh into the existing `destination_knowledge` and `fx_rate` seams without breaking the API contract.
3. **Teammate Public Preference Display (Deferred UX slice)**: Design and build a group-facing display for `Whole group` (`everyone`) preferences while preserving `Only Cadensy` isolation and PE-10 inference guardrails.
4. **Deferred / Parallel Future Capabilities**: **PE-12 — Personal Travel Profile (L1/L2/L3 parallel research)**, **PE-13 — Incremental Planner Integration**, **PE-14 — Seasonal Context**, and **PE-15 — Must-do Experience** all remain out of current delivery scope until separately opened.
5. **Release Promotion (Separate Authorization)**: When ready to release to AWS, promote `release_v040_schema.py` / migration workflow through `pe0120261217` → `pe0220261218` with verified backup and smoke checks per `AGENTS.md`.
