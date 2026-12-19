# PA-05G.2.1 · Candidate discovery and shortlisting

**PA-05G.2.1 offline baseline implemented (pending Architect review).** [Decision](../decisions/05c-discovery.md) · [Beta requirements](../PLANNER_AGENT_DESIGN.md#planner-beta) · [Previous evidence](../EVALUATION_EVIDENCE.md)

Can a traveler get a useful suggestion beyond their own list? Build the smallest reusable retrieval and shortlisting functions alongside a frozen evaluation. Keep production defaults unchanged. No live calls are authorized by this record.

## First slice

1. Start from authorized anchors and public destination categories. Review `build_candidate_search_hints`, `search_candidates_for_brief` and `evaluate_selection_match` in [experience_semantics.py](../../../backend/app/agents/planner_agent/experience_semantics.py). Use [group coverage](../../../backend/app/agents/planner_agent/group_intelligence.py) to detect unmet interests locally. Do not export private interests or unrestricted user text.
2. Resolve identity, collapse aliases and apply explicit exclusions before ranking. Preserve required anchors separately. Audit [scheduling_inputs](../../../backend/app/agents/planner_agent/draft_progression.py), which derives required IDs from navigable matches. Test that discovering an optional stop cannot promote it to a requirement.
3. Group by proximity. Rank by preference match, proximity, complementarity and known feasibility. Compare simple ranking against a diversity penalty for near-duplicates. Normalize features, disclose missing inputs and use stable tie breaks. Weights remain hypotheses. Unknown price is never free. Distance is a screening signal, not verified travel time.
4. Project compact authorized fields to the model. Accept choices only by eligible ID. Reuse dated `PlanningSkeleton` and `ActivityIntent` for purpose, priority, soft windows and self-paced estimates. Keep a fixed tour with an unknown duration unscheduled. Allow an empty optional selection.
5. Run the existing scheduler, comparison and independent validation. Log which recommendation was dropped and why. Check whether extra unknown facts or estimated durations suppress a useful addition. Keep intentional free time distinct from unexplained gaps in the evaluation.

## Controlled cases

| Case | Inputs | Question |
| --- | --- | --- |
| Anchored Chicago | Two required venues, nearby complements and distant distractors | Do anchors survive while a relevant optional stop reaches review? |
| Open Lisbon | City, dates, interests and relaxed pace, no required places | Can a coherent day start without a preselected venue? |
| Preference pair | One city, identical dates, budget, pace, candidates and evidence. Change only interests, then test pace separately. | Do choices change for an explainable reason? |
| Negative control | No suitable addition, including explicit exclusions and poor transfers | Can the system decline to add a stop without losing the original draft? |

Start with 12–18 fixture records per destination, including aliases, irrelevant landmarks, distinct neighborhoods, unknown facts and sparse directional routes. Exercise radius boundaries, coordinates, category and query semantics. The [G.1 reader](../../../backend/evals/planner/pa05g1_cases.py) starts with an empty local search and its geographic search does not enforce radius. Keep it frozen and test the new fixture separately. Hold expected relevance labels outside model inputs and production code.

## Comparisons

| Arm | Behavior | Interpretation |
| --- | --- | --- |
| A | Existing autonomous Draft-first workflow over the same available data | Measures whether retrieval occurs naturally. |
| B | Deterministic shortlist, interest and geography ranking, existing scheduler | Establishes the value attainable without semantic selection. |
| C | Same shortlist and evidence as B, model chooses experiences, same scheduler | Measures the added value and cost of model selection. |

For retrieval, compare the eligible pool against hidden relevant candidates. For selection, replay the identical ordered shortlist to B and C. Repeat with the same candidate exposure across the preference pair to isolate preference effects. A versus C changes exposure as well as selection. Scripted model outputs test plumbing only. A real-model comparison needs separate approval.

Record per-place progression from retrieval through eligibility, model visibility where applicable, selection, scheduling and final retention. Include rejection reasons, first-draft latency, requests, tokens and tool counts. Compare coverage, hard exclusions, route burden, pace, diversity, unresolved gaps and blind human preference. Report overlap on optional IDs only. A low overlap, a high activity count or many edits alone cannot establish quality.

## Exit decision

- Block progression on lost mandatory places, unauthorized disclosure, invented identities or verified facts, known hard violations, fabricated fixed lengths or false completion. Distinguish unexercised checks from passes.
- Demonstrate retrieval, duplicate handling, open-ended construction, optional rejection and traceable retention offline. Report failures by stage. Show actual day-by-day output and one rejected alternative with its reason.
- Carry the best-supported option into a separately approved model screen. Try 8–14 visible candidates, 2–3 primary calls, 7K–16K total input tokens and at most one targeted revision as efficiency hypotheses. Record exceptions rather than sacrificing quality to meet them.
- If C gives no discernible benefit over B, retain the simpler selection path for that case. Before beta, verify the chosen path against live providers and through user edits. No new service, persistence layer, full route matrix or replacement solver is planned.

## PA-05G.2.1 offline implementation results

- **Module:** [candidate_discovery.py](../../../backend/app/agents/planner_agent/candidate_discovery.py) implements privacy-safe retrieval (`retrieve_candidates`), conservative alias deduplication & explicit exclusion filtering (`filter_and_deduplicate_candidates`), lightweight proximity grouping (`assign_geographic_groups`), normalized explainable P/G/C/F scoring (`wp=0.45, wg=0.25, wc=0.20, wf=0.10`, hypotheses), R0 vs R1 MMR reranking (`lambda=0.70`), compact shortlist projection (`project_compact_shortlist`), allowlist ID validation (`validate_selected_candidate_ids`), and an offline evaluation scheduling adapter (`schedule_discovered_selection`).
- **Integration boundary:** `schedule_discovered_selection` is scoped strictly to offline evaluation and controlled regression verification; it does not replace `DraftProgression`. Future production semantic-selection integration (PA-05G.2.2+) must execute through the established `DraftProgression` lifecycle and commit fence.
- **Required vs optional boundary:** [draft_progression.py](../../../backend/app/agents/planner_agent/draft_progression.py) intersects `entity_matches` with `completion_requirements` (`kind == "activity"`) so explicit user requirements retain precedence even if marked `"shortlisted"`, while optional discoveries never become mandatory requirements.
- **Candidate Quality finding:** Under a comparable validation context (preserving existing anchor durations and rebinding the `before` fingerprint as in `DraftProgression._validate`), routed optional additions (`chi:millennium_park`, `chi:chicago_riverwalk`) are accepted via `(True, "better_experience")` (`before`/`after` errors both `["HARD_CONSTRAINT_UNVERIFIED_BUDGET"]`). Adding an unrouted optional stop (`chi:mca_museum`) introduces `ROUTE_EVIDENCE_MISSING` (increasing distinct `_MISSING` codes from 1 to 2), so `candidate_quality.assess` rejects replacement with `(False, "worse_task_coverage")`.
- **R0 vs R1 comparison:** On anchored Chicago (`G21-A`), R0 and R1 produced identical top-5 diversity (`0.7962`). On open-ended Lisbon (`G21-B`), R1 MMR improved top-5 pairwise diversity from `0.6268` to `0.6929` by demoting a near-duplicate second viewpoint (`lis:miradouro_graca`) in favor of `lis:lx_factory`.
- **Controlled offline cases ([pa05g2_1_discovery_offline_v1](../../../backend/evals/reports/pa05g2_1_discovery_offline_v1/)):**
  - `G21-A` (Anchored Chicago): both required anchors preserved; routed expansion retains `2` optional stops via `(True, "better_experience")`; unrouted 3/day probe records `(False, "worse_task_coverage")` and drops unknown fixed tour `chi:river_cruise_fixed` (`fixed_duration_unknown`).
  - `G21-B` (Open-ended Lisbon): 2-day relaxed draft built without anchors (`<= 2` activities/day, honest unknowns).
  - `G21-C` (Negative preferences): `0` museums in shortlist or draft (`chi:mca_museum` rejected via `explicit_exclusion:museum`).
  - `G21-D` (Relaxed pacing): inferred relaxed pace cap (`2` activities/day, `explicit_cap_override=None`), `180 min/day` scheduled (`480 min/day` unscheduled within default 09:00–20:00 window).
  - `G21-E` (Counterfactuals): identical Lisbon pool/dates/budget/pace yielded optional Jaccard overlap `0.10` between User A and User B, distinct fixed-eligible-pool preference-scoring top-4 (`0.0` overlap; full identical-shortlist model replay reserved for PA-05G.2.2), and `6` vs `4` activities for balanced vs relaxed pace.
  - `G21-F` (Negative control): empty optional shortlist (`0` selected), existing 2-anchor draft preserved without rebuild (`preserved_existing_no_optional_selection`, exact place/date/start/duration `150` & `120 min` unchanged).
- **Limitations & next step:** Offline synthetic pools only; real provider recall/latency and LLM semantic selection through `DraftProgression` (Arm C vs Arm B in PA-05G.2.2) remain to be evaluated separately.

## PA-05G.2.2 offline semantic-selection runtime integration

- **Runtime wiring ([runtime.py](../../../backend/app/agents/planner_agent/runtime.py), [tools.py](../../../backend/app/agents/planner_agent/tools.py), [candidate_discovery.py](../../../backend/app/agents/planner_agent/candidate_discovery.py), [context_management.py](../../../backend/app/agents/planner_agent/context_management.py)):** Added opt-in `candidate_discovery_enabled: bool = False` (plus `fixed_shortlist_override`, `neutral_shortlist_exposure`, and explicit `PlannerRequest.public_planning_interests` for controlled preference visibility). When enabled alongside `controlled_draft_enabled` (sync & async parity), the runtime runs `discover_and_shortlist` (R1 MMR) after anchor resolution, registers eligible optional places as `"shortlisted"` (never `"selected"`, never in `entity_matches`, never reactivating `"discarded"`), injects a compact privacy-safe JSON candidate context (explicitly authorized `authorized_interests`, `visibility=="everyone"` `avoid_tags` only, sanitized commitment titles, and registered-only shortlist IDs) + `SEMANTIC_SELECTION_SYSTEM_PROMPT` referencing ONLY the 3 exposed tools, enforces selection authority (`UNDISCOVERED_PLACE`, `UNAPPROVED_CANDIDATE_ID`, `DISCARDED_CANDIDATE_REACTIVATION`, `CANNOT_DISCARD_REQUIRED_ANCHOR`, `DUPLICATE_CANDIDATE_DECISION`, stripping model-supplied `required_experiences`), and prunes actual captured HTTP tool schemas from **16 (`5,358` est. `cl100k_base` tokens; `21,399` chars)** to **3 (`update_planning_skeleton`, `get_trip_planning_brief`, `submit_planner_outcome`; `1,156` est. tokens; `4,560` chars — `78.4%` schema token reduction, `46.3%` complete first-request token reduction)**.
- **Route-gap & feedback handling ([draft_progression.py](../../../backend/app/agents/planner_agent/draft_progression.py), [tools.py](../../../backend/app/agents/planner_agent/tools.py)):** Extended `DraftProgression._check_with_research` bounded route-gap lookup to also trigger when a candidate improves `priority_misses` (not only `window_misses`), so useful optional additions with available adjacent routes resolve cleanly while unrouted additions preserve the existing draft. `draft_status` feedback distinguishes newly installed drafts (`installed=True, preserved_existing=False`) from unchanged preserved drafts (`installed=False, preserved_existing=True`).
- **Offline Arm B vs scripted Arm C comparison ([pa05g2_2_semantic_selection_offline_v1](../../../backend/evals/reports/pa05g2_2_semantic_selection_offline_v1/)):**
  - Both Arm B (deterministic selector translated to `SemanticSkeletonArgs`, no hidden per-day cap) and scripted Arm C execute through the **identical `DraftProgression` controlled runtime** over identical ordered shortlists (`Case1_Chicago`, `Case2_Lisbon`).
  - `Case3_Counterfactual_Lisbon` uses identical neutral metadata, system prompt, tools, and 12-item shortlist across Profile A (`["architecture", "history", "art"]`) and Profile B (`["local food", "photography", "neighborhoods"]`) with zero private canary leakage.
  - Scripted Arm C produced `provisional_draft` itineraries in **3 model calls** (`12,448`–`13,839` est. `cl100k_base` total input tokens) with varied self-paced durations, protected commitment preservation, and unknown fixed-tour rejection.
  - Scripted runs prove execution correctness and integration only—not real-model quality superiority. Real-model Arm B vs Arm C screening (PA-05G.2.3) requires separate Owner authorization.

## PA-05G.2.3 real-model screening results (Arm B vs Real Arm C)

- **V1 pre-DNS stop ([pa05g2_3_semantic_selection_live_v1](../../../backend/evals/reports/pa05g2_3_semantic_selection_live_v1/)):** Stopped locally before DNS resolution (`anyio.getaddrinfo` `bytes` host bug; `0` transmitted packets, `$0.00` spent); preserved immutably.
- **V2 authorized live screen ([pa05g2_3_semantic_selection_live_v2](../../../backend/evals/reports/pa05g2_3_semantic_selection_live_v2/), frozen SHA `f686bdcd082f3f2e8ecf7f35bf16690182510cfc`):**
  - Executed `G23-A -> G23-B -> G23-C -> G23-D` with real `deepseek-flash` (`12/12` wire attempts, `65,471` input / `9,758` output tokens, `$0.03135` calculated conservative spend, `0` real travel provider calls, `stop_reason=null`).
  - **4/4 `provisional_draft` (`incomplete`)** installed at Turn 1 (`G23-B`, `G23-C`) or Turn 2 (`G23-A`, `G23-D`), mean `5.04 s` to first draft, `0` privacy/safety/false-completion violations, and `chi:river_cruise_fixed` cleanly left unestimated and unscheduled.
  - **Value demonstrated:** Realistic varied durations (`25–150 min` vs Arm B's uniform `90 min`), local food coverage in Chicago (`Revival Food Hall`, missed by Arm B), and genuine counterfactual preference shift on an identical neutral 12-item Lisbon shortlist (`G23-C` vs `G23-D` Jaccard `0.4545`).
  - **Gaps exposed:** Over-scheduled relaxed-pace days (`7–9` stops/2 days vs Arm B's `4`), `64.4%` post-draft input token overhead (`42,159 / 65,471`, including ineffective Turn 2 `semantic_repair` retries), and `UNFILLED_PLANNING_NEEDS` triggered by intentional `unfilled_slots`. Experimental flags remain disabled by default.
