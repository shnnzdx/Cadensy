# PA-03 · How should a group itinerary be scheduled and repaired?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Adopted.** A good individual attraction can still produce a poor day if it breaks a booking, adds a long transfer or leaves one member's interests unrepresented.

## Choice

Use a dated skeleton for intent. The optimizer places verified candidates against dates, fixed commitments, applicable facts and available routes. Evaluate group coverage across the trip and distinguish preferred pace from hard requirements. Start repair at the affected activity or day and widen the scope when a local change cannot work.

A late closure, for example, should first trigger a check for another feasible window. Regenerating the entire trip risks losing unrelated choices. Missing evidence may call for research instead of moving anything.

## Trade-off

The heuristic gives a quick candidate but may miss a better cross-day arrangement. The broader optimizer supports bounded CP-SAT search with heuristic hints. The current automatic draft path explicitly calls `optimize_itinerary(..., use_solver=False)`. Do not attribute its live results to a solver run. Independent validation still applies.

## Evidence and reconsideration

[Adaptive planning](../phases/PA-03A_ADAPTIVE_PLANNING.md) · [Optimization](../phases/PA-03B_GLOBAL_OPTIMIZATION.md) · [Group decisions](../phases/PA-03C_GROUP_INTELLIGENCE.md) · [Repair](../phases/PA-03D_ADAPTIVE_REPAIR.md)

[Optimizer](../../../backend/app/agents/planner_agent/optimization.py) · [Automatic draft path](../../../backend/app/agents/planner_agent/draft_progression.py)

Revisit the default search only after replaying identical inputs and measuring feasibility, lost optional visits, group coverage and latency. A better objective score alone cannot justify dropping a protected commitment.
