# Subtask 01 — Core Delivery Archive (Slices 1–3: PE-01–09 & PE-11)

*Preserved delivery ledger, implementation evidence, milestone closeout, retrospective, and handoff for Preference Experience V2 core delivery.*

**Status:** Core delivery (**PE-01–09 & PE-11**) merged to `main` across PR #149 (Slice 1), PR #150 (Slice 2), and PR #151 (Slice 3, merged at `f9486d2` with 12/12 CI green on 2026-12-18). **Production deployment, live paid online research/FX providers, and live user observation remain NOT RUN.** This archive does not authorize deployment or spend.

[PE-V2 Parent Index](../README.md) · [Subtask 02 — PE-10 Inference Protection](../02-inference-protection-pe10/README.md) · [Application index](../../../README.md)

## 1. Slice 2 Implementation Record (2026-12-18)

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

## 2. Slice 3 (PE-11) Implementation Record (2026-12-18)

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

## 3. Milestone Closeout, Retrospective & Handoff (2026-12-18)

### 3.1 Delivery Ledger & Pinned Evidence (Mainline Status)

| Slice | Scope | PR / Commit Pin | Alembic Revision | Mainline Delivery Summary |
| --- | --- | --- | --- | --- |
| Slice 1 | PE-04 neutrality, PE-07, PE-08, PE-09, C1–C5 | PR #149 (`e8cd521`) | `pe0120261217` | Merged to `main`. Fixed non-USD currency propagation into Planner, empty-interest & blank-pace neutrality, no silent 3-interest FIFO replacement, mandatory hard-constraint confirmation (`none` preserves existing constraints), deduplicated date/budget inputs, two-level equal privacy (`planning_only` / `everyone`) with conservative read handling of legacy `organizer`, and truthful privacy copy. |
| Slice 2 | PE-01, PE-02, PE-03, PE-05, PE-06 | PR #150 (`ef7ee69`) | `pe0220261218` | Merged to `main`. Added shared public `destination_knowledge` (6 seeded cities, zero PII, zero paid calls) & `fx_rate` (2026-12-17 ECB reference rates), Budget Guide provenance, experience-first 7-section single-page UI with lightweight SVG icons (no photos), Decision 01 (confirm-and-clear on currency switch), Decision 02 (unresolved FX saved raw, conservative `ROUND_FLOOR` on max cap, blocked from claiming hard-budget satisfaction in `capabilities.py` / `generator.py` / `final_validation.py`), structured `interest_selections` persistence, and real Chromium browser acceptance (`frontend.product-browser-acceptance` & `planner.product-acceptance`). |
| Slice 3 | PE-11 | PR #151 (`7f557e0` + keyword-tightening fix `970a179`, merged at `f9486d2`) | None (reuses Slice 2 schema) | Merged to `main` with 12/12 CI green (`CI Regression Gates` #884 & #885). Added `experience_semantics.py`, strict tiered matching (`verified_specific` / `verified_general` / `broad_recall_only` / `unverified`), broad parent-category non-certification, verbatim custom interest handling, `ProtectedDataRegistry` coverage for `interest_selections` labels, zero DB migration, zero edits to PA-05 frozen evaluation assets, and zero paid API calls. |

**Verification Boundary:**
- **VERIFIED**: Merged `main` @ `f9486d2`, GitHub Actions CI 12/12 passing, local PostgreSQL 18 unit/integration/Alembic replay tests, Harness validation, and Slice 2 real Chromium disposable-DB browser acceptance.
- **NOT RUN**: Production RDS migration / release promotion (`release_v040_schema.py` remains gated on separate release authorization), live paid LLM/online destination/FX providers, and real-user production observation.

### 3.2 Role Attribution (Honest Boundary)

- **Owner (Solutions Architect)**: Confirmed Design 01–06; settled all A/B product & architecture decisions (Option A seeded catalog before paid providers, per-member currency with Decision 01 confirm-and-clear, Decision 02 unresolved-FX safety, deferring teammate public preference view, authorizing PR merges & keyword tightening); coordinated cross-agent workflow.
- **Overall Technical Lead (Architect / Backend Lead)**: Conducted `main` (`ef455aa`) source investigation confirming all 5 design-pin issues; triaged A/B/C decisions and 3-slice roadmap; aligned Backend Contracts BC-01–BC-04; performed independent PR/CI reviews across #149/#150/#151 (including catching overly broad `ramen_culture` & `japanese_gardens` keywords in #151); authored closeout & handoff.
- **Frontend Engineering Lead**: Designed Slice 2 UI/UX, progressive disclosure flow, component specs, currency-switch confirmation flow, and edge-case state matrix.
- **Antigravity (Implementation Agent)**: Executed backend/frontend code, Alembic migrations (`pe0120261217`, `pe0220261218`), local PostgreSQL 18 pytest suites, real Chromium browser acceptance runs, embedded Trip preview rebuilds, and PR delivery.

### 3.3 Architectural & Engineering Retrospective (Reusable Case Archive)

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

### 3.4 Handoff & Next Workstreams (Ready Entry Points)

1. **PE-10 — Inference Protection (Owner-priority ongoing research)**: Threat modeling and adversarial test design for small-group and repeated-edit threshold inference without weakening hard-constraint enforcement — see [Subtask 02 — PE-10 Inference Protection](../02-inference-protection-pe10/README.md) and the delegated chat red-teaming task [AI Chat Privacy Red-Teaming](../../ai-chat-privacy-redteam/README.md).
2. **Live Destination Knowledge & FX Provider Upgrade (Future, requires spend authorization)**: Plug bounded online research with single-flight deduplication and live dated FX refresh into the existing `destination_knowledge` and `fx_rate` seams without breaking the API contract.
3. **Teammate Public Preference Display (Deferred UX slice)**: Design and build a group-facing display for `Whole group` (`everyone`) preferences while preserving `Only Cadensy` isolation and PE-10 inference guardrails.
4. **Deferred / Parallel Future Capabilities**: **PE-12 — Personal Travel Profile (L1/L2/L3 parallel research)**, **PE-13 — Incremental Planner Integration**, **PE-14 — Seasonal Context**, and **PE-15 — Must-do Experience** all remain out of current delivery scope until separately opened.
5. **Release Promotion (Separate Authorization)**: When ready to release to AWS, promote `release_v040_schema.py` / migration workflow through `pe0120261217` → `pe0220261218` with verified backup and smoke checks per `AGENTS.md`.
