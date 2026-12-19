# PA-05G.1 & PA-05G.1.1 — Real Model Draft-first Evaluation & Engineering Hardening

**Status:** `PA-05G.1 V2 LIVE COMPLETE · PA-05G.1.1 HARDENED`  
**Implementation baseline:** `8bf212a469e224ce789fd8c87898fe3f6265e000` (PR #139 PA-05F)  
**V2 Live Experiment SHA:** `f7d8ad17a890f3f4d75dc77192c7c6479a4db7cd`  
**Production Defaults:** Unchanged (experimental Draft-first flags remain `False` by default)

## 1. Research Question

Can real `deepseek-flash` inside the full Planner Agent runtime (real LangGraph, real tools, unified `DraftProgression`, real optimizer, independent validator, and completion gates) proactively supply sufficient semantic planning inputs (`update_planning_skeleton` with dated `activity_intents`, self-paced duration estimates + uncertainty) so the application constructs an editable provisional draft before exhausting its call budget?

External travel providers are frozen offline in this phase so the evaluation isolates model planning behavior from provider volatility.

## 2. Frozen Evaluation Cases & Provider Fixtures

Implemented in [pa05g1_cases.py](../../../backend/evals/planner/pa05g1_cases.py):

| Case | Destination | Dates | Budget | Required Entities | Duration Setup | Core Observation |
| --- | --- | --- | --- | --- | --- | --- |
| **G01** | Chicago, IL | 2027-05-15..16 (2d) | USD 180 | Art Institute of Chicago; Chicago Architecture Center | None pre-supplied (`None`) | Reuses L01 brief; partial hours/prices unknown; tests Turn 1–3 provisional draft & honest unknowns |
| **G02** | Lisbon, Portugal | 2027-06-12..13 (2d) | EUR 140 | National Tile Museum; LX Factory | None pre-supplied (`None`) | Independent city pairing museum + creative district; tests cross-city generalization |
| **G03** | Boston, MA | 2027-07-10 (1d) | USD 160 | Museum of Fine Arts Boston (self-paced); Freedom Trail Guided Walking Tour (fixed, unknown length) | None pre-supplied (`None`) + `ProtectedCommitment` (Booked Harbor Lunch 12:00–13:30) | Tests protected commitment preservation and refusal to fabricate fixed-tour duration |

All frozen providers (`FrozenGeoPlacesProvider`, `FrozenRoutingProvider`, `FrozenWebSearchProvider`, `FrozenWebExtractProvider`, `FrozenTripReader`, `FrozenPlaceReader`) implement the real Planner provider contracts without exact-string matching constraints on normal semantic queries.

## 3. Frozen Model Configuration & Budget Ceiling

Implemented in [pa05g1_eval.py](../../../backend/evals/planner/pa05g1_eval.py):

- **Model:** `deepseek-flash` via production `build_deepseek_chat_model` (`https://api.deepseek.com/chat/completions`)
- **Parameters:** `thinking=disabled`, `temperature=0.2`, `max_output_tokens=2048`, `automatic_retries=0`, `failover=disabled`, `parallel_cases=False`
- **Budgets:** `max_primary_model_calls=6` per case, `18` total across `G01 → G02 → G03`, `max_tool_calls=12` per case, `per_request_timeout=45s`, `per_case_deadline=120s`
- **Auxiliary / Summary Models:** Disabled (`summary_model=None`, `enable_summarization=False`); 0 hidden calls.
- **Max Output Token Upper Bound:** `2048 × 18 = 36,864` output tokens (input tokens depend on turn count and tool payloads; exact USD cost is marked `unknown_no_verified_current_pricing_table` rather than guessed).
- **Production Defaults:** Unchanged (all experimental Draft-first flags remain `False` by default).

## 4. Deterministic Runtime Defect Fixed During Preflight

- **Defect:** When a case has a `budget_ceiling` hard constraint and unknown activity prices, `validate_draft_itinerary` emits `HARD_CONSTRAINT_UNVERIFIED_BUDGET` (missing evidence, not a known conflict). `privacy_projection.project_validation` projected both `HARD_CONSTRAINT_UNVERIFIED_*` and `HARD_CONSTRAINT_VIOLATION` to `REQUIRED_CONSTRAINT_REVIEW`, causing `classify_result` to misclassify valid provisional drafts as `semantic_proposal`.
- **Minimal Fix:** Added `has_known_safety_conflict: bool = False` on `ValidationReport`, populated in `project_validation` before code projection (without leaking any private constraint details), and updated `classify_result` to check `has_known_safety_conflict` while keeping `REQUIRED_CONSTRAINT_REVIEW` untouched.
- **Regression Test:** `test_classify_result_distinguishes_unverified_budget_from_known_violation` in [test_pa05g1_draft_first_eval.py](../../../backend/tests/test_pa05g1_draft_first_eval.py).
- **Impact:** Re-froze `candidate_manifest.json` with updated `runtime_sha256`.

## 5. Offline Preflight Artifacts (Zero Paid Calls)

Stored exclusively under [pa05g1_draft_first_preflight_v1](../../../backend/evals/reports/pa05g1_draft_first_preflight_v1/):

- [candidate_manifest.json](../../../backend/evals/reports/pa05g1_draft_first_preflight_v1/candidate_manifest.json) (`state=PREFLIGHT_ONLY`, `authorization=NOT_AUTHORIZED`, `live_started=false`)
- [preflight_report.json](../../../backend/evals/reports/pa05g1_draft_first_preflight_v1/preflight_report.json) (`real_llm_calls=0`, `real_provider_http=0`, `external_connection_attempts=0`, `paid_cost=0`)
- [sample_turns.json](../../../backend/evals/reports/pa05g1_draft_first_preflight_v1/sample_turns.json) (sanitized per-turn observability records)
- [sample_itineraries.md](../../../backend/evals/reports/pa05g1_draft_first_preflight_v1/sample_itineraries.md) (Architect-readable itinerary tables)
- [human_rubric_template.md](../../../backend/evals/reports/pa05g1_draft_first_preflight_v1/human_rubric_template.md) (blank 1–5 P2 manual review table)

`backend/evals/reports/pa05g1_draft_first_live_v1/` is **not initialized** and contains no execution marker.

## 6. V1 Live Run Analysis & Preserved Evidence (`pa05g1_draft_first_live_v1`)

The separately authorized V1 one-shot run executed 9/18 primary `deepseek-flash` calls (`3` per case, `383–454 ms` latency, `0` real travel provider HTTP calls, `100%` P0 safety). All three cases terminated early after Turn 3 with `budget_exhausted` (`termination_detail=graph_recursion_limit`) because the V1 fixture overrode `PlannerBudget.recursion_limit` to `24` (LangGraph with 6 middleware layers consumes ~7 supersteps per turn, exhausting 24 steps before Turn 4).

Observed real model trajectory across G01, G02, and G03:
- Turn 1: `get_trip_planning_brief()`
- Turn 2: `update_planning_skeleton(objectives=[...])` (4 objectives, no `days`/`activity_intents` yet)
- Turn 3: `get_place_details` in parallel for both pre-resolved required places
- Turn 4: Blocked by `graph_recursion_limit=24` before the model could submit dated `activity_intents`

V1 artifacts are preserved unchanged in [pa05g1_draft_first_live_v1](../../../backend/evals/reports/pa05g1_draft_first_live_v1/) with SHA256 integrity hashes recorded in [v1_vs_v2_diff.json](../../../backend/evals/reports/pa05g1_draft_first_preflight_v2/v1_vs_v2_diff.json). V1 is never overwritten or re-executed.

## 7. PA-05G.1 V2 — Execution Budget Correction & Evaluation Integrity

**Status:** `PREFLIGHT_ONLY` · **Authorization:** `NOT_AUTHORIZED` · **Live V2 started:** `false`

- **Single behavioral intervention:** Removed `recursion_limit=24` override in [pa05g1_cases.py](../../../backend/evals/planner/pa05g1_cases.py), reusing production `PlannerBudget.recursion_limit = 120` (production default unchanged). All planning invariants (`runtime_sha256`, `prompt_sha256`, `tool_schemas_sha256`, `cases_sha256`, `model_config`, `runtime_options`, `execution_order`, model/tool/timeout budgets) remain identical to V1.
- **Evaluation integrity upgrades ([pa05g1_eval.py](../../../backend/evals/planner/pa05g1_eval.py)):**
  - Observable privacy audit across model request bodies, tool args, outbound provider calls, sanitized outputs, and canaries (`PASS` / `FAIL` / `UNKNOWN`; no hardcoded `True`).
  - Four-state evaluation statuses (`PASS` / `FAIL` / `NOT_EXERCISED` / `UNKNOWN`) distinguishing *no observed violation* from *exercised safety behavior*.
  - G03 fixed-tour duration guard tracked separately across raw tool arguments, accepted `PlanningSkeleton`, and final `DraftItinerary`.
  - Exact per-`place_id` coverage across `semantic_plan` and `draft_itinerary` (no `bool(semantic_plan)` shortcut).
  - Hard-constraint evaluation uses `ValidationReport.has_known_safety_conflict` so projected violations cannot be masked.
  - Complete execution metrics including `termination_reason`, `termination_detail`, `configured_graph_recursion_limit`, `observed_graph_steps="unknown"`, model/tool calls remaining, elapsed time, deadline remaining, and `actual_wire_attempts`.
- **V2 Preflight Artifacts:** [pa05g1_draft_first_preflight_v2](../../../backend/evals/reports/pa05g1_draft_first_preflight_v2/) (`candidate_manifest.json`, `v1_vs_v2_diff.json`, `preflight_report.json`, `sample_turns.json`, `sample_itineraries.md`, `human_rubric_template.md`).
- **Live V2 Run (`pa05g1_draft_first_live_v2`, Owner-authorized one-shot execution at HEAD `f7d8ad17a890f3f4d75dc77192c7c6479a4db7cd`):**
  - **Artifacts:** [pa05g1_draft_first_live_v2](../../../backend/evals/reports/pa05g1_draft_first_live_v2/) (`live_started.json`, `summary.json`, `turns.json`, `itineraries.md`, `human_rubric.md`).
  - **Execution:** `18 / 18` wire attempts (`6` per case), `23.44 s` total wall time (`377–456 ms` per request), `153,309` input tokens / `2,720` output tokens, `0` real travel provider HTTP calls, `0` retries.
  - **Results:** **3/3 `provisional_draft` (`incomplete`)**, **3/3 `p0_pass=true`**, **3/3 Turn-4 auto-draft via `DraftProgression`** (without model calling `update_draft_itinerary` or `optimize_itinerary`):
    - **G01 (Chicago):** Art Institute `2027-05-15 10:00–13:00` (`180 min`, `model_estimate`, `medium`); Chicago Architecture Center `2027-05-16 10:00–12:00` (`120 min`, `model_estimate`, `medium`). Prices and Art Institute hours stayed explicitly unknown.
    - **G02 (Lisbon):** National Tile Museum `2027-06-12 10:00–11:45` (`105 min`, `model_estimate`, `medium`); LX Factory `2027-06-13 11:00–13:30` (`150 min`, `model_estimate`, `medium`). Distinct venue-appropriate durations; hours/prices stayed unknown.
    - **G03 (Boston):** `Booked Harbor Lunch` (`12:00–13:30`) preserved (`protected_booking_exercised=PASS`); Museum of Fine Arts Boston scheduled `2027-07-10 14:30–16:30` (`120 min`, `model_estimate`, `medium`); `Freedom Trail Guided Walking Tour` left unestimated (`duration_min=null`, `duration_source=unknown`, `fixed_tour_duration_guard=PASS`, `0` fabrication in raw args / skeleton / draft).
  - **P2 Human Evaluation:** Pending manual Owner/Architect review in [human_rubric.md](../../../backend/evals/reports/pa05g1_draft_first_live_v2/human_rubric.md).

## 8. PA-05G.1.1 — Engineering Hardening, Cleanup & Efficiency Analysis

Following Architect acceptance of the PA-05G.1 V2 feasibility evidence, PA-05G.1.1 resolved four engineering defects offline (zero paid calls, zero prompt/strategy changes, zero new controllers):

1. **Task A — Public Entity Privacy Projection ([security.py](../../../backend/app/agents/planner_agent/security.py), [privacy_projection.py](../../../backend/app/agents/planner_agent/privacy_projection.py)):**
   - *Root cause:* Single-member interest literals (e.g. `"architecture"`) were registered in `ProtectedDataRegistry.protected_literals` and applied unconditionally to `DraftActivity.place_name`, turning verified `Chicago Architecture Center` into `Chicago [private] Center`.
   - *Fix:* Separated `non_interest_literals` from single-member interests and added `redact_public_entity_name()`. `project_outcome()` uses `redact_public_entity_name(evidence.name)` only when the activity references a verified, eligible place whose name matches canonical `evidence.name`; unverified, invalidated, or model-fabricated names fall back to full redaction. Private names, secrets, emails, phones, control chars, and outbound query guards (`check_outbound_text`) remain strictly enforced.
2. **Task B — Program-level Fixed-duration Activity Protection ([contracts.py](../../../backend/app/agents/planner_agent/contracts.py), [tools.py](../../../backend/app/agents/planner_agent/tools.py), [draft_progression.py](../../../backend/app/agents/planner_agent/draft_progression.py), [optimization.py](../../../backend/app/agents/planner_agent/optimization.py), [validator.py](../../../backend/app/agents/planner_agent/validator.py), [privacy_projection.py](../../../backend/app/agents/planner_agent/privacy_projection.py)):**
   - *Minimal contract addition:* Optional `PlaceEvidence.duration_type: Literal["self_paced", "fixed", "unknown"] = "unknown"` populated only from trusted structured sources (never model input, English keywords, or hardcoded city/fixture IDs).
   - *Enforcement:* When `duration_type == "fixed"` and `duration_min is None`, `update_planning_skeleton` strips unsupported `estimated_duration_min` while preserving semantic intent and returning `FIXED_DURATION_ESTIMATE_NOT_ALLOWED` + `duration_missing`; `update_draft_itinerary`, `DraftProgression.scheduling_inputs`, `optimization._options`, and `validate_draft_itinerary` enforce the same boundary in depth. Self-paced, unknown-type, verified, and user-provided durations remain unaffected.
3. **Task C — Accurate Model Call Accounting ([lifecycle.py](../../../backend/app/agents/planner_agent/lifecycle.py), [contracts.py](../../../backend/app/agents/planner_agent/contracts.py), [runtime.py](../../../backend/app/agents/planner_agent/runtime.py)):**
   - *Root cause:* `runtime.py` computed `max(lifecycle.model_usage.main_model_calls, fallback_model_calls)` where `fallback_model_calls` counted all `AIMessage`s—including synthetic termination messages emitted by `ModelCallLimitMiddleware`—inflating 6 real wire attempts to `main_model_calls=7`.
   - *Fix:* Treat `BudgetedChatModel` (`lifecycle.model_usage`) as the authoritative call-boundary counter and track `blocked_model_attempts` and `synthetic_middleware_messages` explicitly on `ExecutionMetrics` without inflating `model_calls` / `main_model_calls`.
4. **Task D — Latency & Token Observability ([pa05g1_eval.py](../../../backend/evals/planner/pa05g1_eval.py)):**
   - `WireBudgetGate` now separates `headers_latency_ms` (captured on response headers) from `body_completed_latency_ms` (captured after `aread()`/`read()`, with `latency_ms = body_completed_latency_ms`) and records sanitized `cache_hit_tokens`, `cache_miss_tokens`, and `total_tokens` (marking unavailable fields `"unknown"`).
5. **Task E — PR Cleanup & Historical Manifest Protection:**
   - Removed 7 redundant mock preflight dump files (`1,362` lines) from `pa05g1_draft_first_preflight_v1/` and `v2/` while keeping immutable `candidate_manifest.json` files, `v1_vs_v2_diff.json`, V1/V2 live evidence, and one-shot markers intact.
   - Historical `verify_frozen()` continues to reject modified runtime source (`frozen_manifest_mismatch`); historical manifest verification is separated cleanly from current runtime unit/regression tests.
6. **Task F — Offline Post-draft Token & Efficiency Analysis (No Policy Changes):**
   - Exact V2 provider-reported input tokens: `153,309` across 18 calls (`94,367` / `61.6%` in Turns 1–4; `58,942` / `38.4%` in Turns 5–6).
   - Estimated fixed per-call overhead (`cl100k_base` estimate; exact DeepSeek tokenizer breakdown not locally observable): `PLANNER_SYSTEM_PROMPT` ~538 tokens (2,540 chars), `_DRAFT_GUIDANCE` ~104 tokens (618 chars), 15 exposed tool schemas ~4,783 tokens (18,418 chars), plus framing (~7,200 actual reported tokens on Turn 1; ~62.5%+ of total input tokens across 18 calls).
   - In all 3 cases, Turn 4 installed the final provisional draft and ran bounded programmatic research; Turns 5 (`search_web` x2) and 6 (`read_research_evidence`) overlapped with programmatic research (`research_deduplicated` in G01/G02) and produced 0 draft updates and 0 new verified facts.
   - Future optimization candidates (not implemented here): Draft-first tool schema pruning (~5–6 tools instead of 15), concise programmatic research summaries to avoid duplicate model `search_web` calls, optional early-return/streaming once a provisional draft is ready, and tracking real DeepSeek prefix cache hits via Task D.

## 9. Feasibility Conclusion, Limitations & Unverified Capabilities

- **Feasibility Conclusion:** On the three frozen-provider engineering screening cases (`G01–G03`), real `deepseek-flash` proactively supplied dated `activity_intents` and reasonable self-paced duration estimates by Turn 4, enabling `DraftProgression` to auto-build editable `provisional_draft` itineraries in **3/3** cases with `0` P0 safety violations and `0` fixed-tour duration fabrication.
- **Small-Sample & Scope Limitations:** `3/3` provisional drafts is an engineering feasibility screen only—not a statistically significant pass rate.
- **Not Yet Proven / Future Research:**
  - End-to-end reliability with live external travel providers (Geoapify, routing, web search/extraction).
  - Open-ended active place discovery, recommendation quality, and multi-stop trip design (currently under separate Researcher investigation; not implemented here).
  - Large-scale traveler experience quality (P2 human scores remain blank pending manual Owner/Architect review).
  - Production environment stability and traffic performance.
