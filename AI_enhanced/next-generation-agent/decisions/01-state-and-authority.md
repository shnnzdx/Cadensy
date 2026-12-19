# PA-01 · What can the model change?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Adopted.** A model may need several attempts to plan a trip. An intermediate tool result must never silently change a shared booking or another traveler's plan.

## Choice

Read authorized facts into a run-scoped workspace. Keep the agent's task list, the proposed itinerary and the authoritative Plan separate. Expose narrow tools, validate the draft independently and return a typed outcome. Product services own writes.

For example, a model can propose moving an afternoon visit. It cannot turn the proposal into a confirmed reservation. A validator can reject the candidate even if the model declares success.

## Trade-off

Storing everything in conversation history would simplify the first prototype. It would also make provenance, freshness and hard constraints depend on the model recalling the right message. Explicit state adds mapping and stale-state checks but makes those failures testable without a model.

## Evidence and reconsideration

[Foundation](../phases/PA-01_FOUNDATION.md) · [Product contract](../phases/PA-04A_PRODUCT_CONTRACT.md) · [Runtime](../../../backend/app/agents/planner_agent/runtime.py)

PA-01 established the boundary. PA-04 later connected it to publication. Revisit the workspace lifetime if users need resumable edits across sessions. Keep authorization independent of any saved model state.
