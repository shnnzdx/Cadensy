# PA-05G.2 · Who recommends the next stop?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Direction accepted. PA-05G.2.1 discovery, PA-05G.2.2 semantic-selection runtime integration, PA-05G.2.3 real `deepseek-flash` screen (4/4 provisional drafts, `$0.031` est. spend), PA-05G.2.4 offline draft pacing/route retention/bounded termination, and PA-05G.3.1 real Geoapify Places & Routing adapter integration + offline preflight completed; separately authorized PA-05G.3.2 live end-to-end verification remains before Beta activation.** The beta should help a traveler who knows two must-sees and a traveler who knows only a city and their interests. The first needs complementary options. The second needs a starting point.

## Alternatives

| Option | Strength | Cost or risk |
| --- | --- | --- |
| Model invents a list of place names, then resolves each | Broad semantic associations | Unresolved identities consume calls and can favor familiar landmarks. |
| Model chooses when to search | Flexible research with little orchestration | Discovery can be skipped entirely. G.1 gives no evidence of model-driven expansion. |
| Deterministic matching and scheduling alone | Cheap, reproducible and explainable | May repeat similar attractions or miss a coherent theme. Keep this as the comparison baseline. |
| Program retrieves, model chooses, program schedules | Verifiable candidate identities with room for subjective choices | A useful place lost in retrieval is invisible to the model. Every filtering step needs a reason. |

## Decision

Adopt the last option for the next experiment. For a required museum, retrieve nearby complements and allow the model to leave the afternoon open. For a trip without anchors, use authorized categories and destination context, form small geographic groups and let the model propose themes. Preserve explicit exclusions. A resolved optional candidate never becomes mandatory merely because it has coordinates.

Reuse [experience semantics](../../../backend/app/agents/planner_agent/experience_semantics.py), [group coverage](../../../backend/app/agents/planner_agent/group_intelligence.py) and the current optimizer. Keep private free text and individual attribution inside the authorized boundary. Rank locally where external queries could reveal a private preference.

## What would change the decision?

If the deterministic baseline gives equally useful choices at lower cost, use it for that case. If useful candidates are missing before selection, improve retrieval. If selected stops disappear during scheduling, inspect candidate comparison before replacing the optimizer. Defer embeddings, extra agents, vector storage and training until a measured failure justifies them.

[Experiment and acceptance criteria](../tasks/pa05g2-discovery-and-shortlisting.md) · [Beta direction](../PLANNER_AGENT_DESIGN.md#planner-beta)
