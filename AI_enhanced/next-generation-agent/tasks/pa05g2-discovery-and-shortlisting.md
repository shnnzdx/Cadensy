# PA-05G.2.1 · Candidate discovery and shortlisting

**Approved scope · Pending implementation.** [Decision](../decisions/05c-discovery.md) · [Beta requirements](../PLANNER_AGENT_DESIGN.md#planner-beta) · [Previous evidence](../EVALUATION_EVIDENCE.md)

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
