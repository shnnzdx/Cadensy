# PA-05 · When is a draft useful enough to return?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Adopted for the experimental draft path.** Waiting for perfect evidence left travelers with no itinerary. In E.3 a skeleton update retained no dated intents or estimates. Twelve model calls ended without a draft. The trace cannot isolate a single cause.

## Choice

The model proposes dates, purposes, priorities and uncertain visit lengths. The application attempts construction when eligible inputs exist, preserves the better candidate and checks it independently. Users can review suggestions before every public fact is available.

| Situation | Decision |
| --- | --- |
| A traveler asks how long to spend at a self-paced museum | Suggest an editable block and retain its source and uncertainty. |
| A reservation or trusted duration exists | Respect it. A model proposal cannot override it. |
| A fixed tour has no reliable length | Keep the intent and the gap. Schedule other eligible visits. |
| Prices or hours are missing | Keep them unknown. Do not claim the budget or opening window is verified. |

## Why this boundary

A mandatory official duration leaves many self-paced visits unschedulable. A blanket default could fabricate a tour length. In E.4.1 V2 all six judgments declined to estimate. E.4.2 produced three drafts per arm with either clearer guidance or a changed unknown-facts list. We chose the guidance because it preserves explicit unknowns. The comparison did not establish which intervention is superior.

## Evidence and reconsideration

[Duration comparison](../tasks/pa05e42-duration-decision-ablation.md) · [Result classification](../../../backend/app/agents/planner_agent/candidate_quality.py) · [G.1.1 safeguards](../../../application_docs/tasks/pa05g1-real-model-draft-first/README.md)

Read `semantic_proposal`, `provisional_draft`, `verified_feasible` and `completed` separately. A provisional draft can coexist with `incomplete`. Revisit if travelers cannot distinguish estimates from confirmed facts or repeatedly discard the proposed blocks.
