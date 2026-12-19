# PA-05G.1 — Real Model Draft-first Evaluation (Offline Preflight & Preparation)

**Status:** `PREFLIGHT_ONLY` · **Authorization:** `NOT_AUTHORIZED` · **Live started:** `false`  
**Implementation baseline:** `8bf212a469e224ce789fd8c87898fe3f6265e000` (PR #139 PA-05F)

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

## 6. Known Risks & Limitations

- Three cases (`G01–G03`) provide engineering screening only, not statistically significant pass rates.
- Frozen travel providers isolate model planning behavior; live provider latency/coverage remains separately evaluated.
- Mock preflight verifies wiring, safety gates, and observability only; mock outcomes are never counted as live model evidence.
