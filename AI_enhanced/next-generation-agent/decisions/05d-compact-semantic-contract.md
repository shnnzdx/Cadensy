# PA-05G.3.3 · Model-facing place references

[Decision index](README.md) · [Task evidence](../tasks/pa05g3-real-provider-integration.md#pa-05g33-offline-contract)

## Decision

Use deterministic, execution-local P references for approved anchors and optional candidates. Resolve the complete compact submission before applying the existing canonical planning contract. Retain explicit discard and backup decisions, and keep omission neutral. Project references into outbound model messages, including feedback.

Long provider IDs and repeated fields increase reconstructed output size. Keeping full IDs would simplify the boundary at the cost of repeated tokens. Increasing the output ceiling would leave the redundancy in place. The mapping adds a small validation boundary and cannot establish real-model adherence by itself.

Compact malformed arguments only in the provider-facing message copy when a matching tool reply exists. Allow the existing single recovery within the model budget. Preserve installed drafts and independent validation.

Reconsider the format if a separately authorized evaluation shows persistent adherence failures or meaningful semantic loss. See the [runtime boundary](../../../backend/app/agents/planner_agent/semantic_refs.py) and [offline tests](../../../backend/tests/test_pa05g33_compact_semantics.py).
