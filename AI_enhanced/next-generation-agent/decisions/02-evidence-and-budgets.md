# PA-02 · When can research change a plan?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Adopted.** A plausible search result can refer to another branch, another date or a different ticket category. A tool returning HTTP 200 proves none of those details.

## Choice

- Restrict outbound queries to authorized public inputs. Treat fetched pages as untrusted and protect the network boundary.
- Separate retrieved evidence from the effective facts applicable to this entity and date. Preserve unknowns and conflicts. A missing price cannot contribute a known zero.
- Look up directional routes as needed. Straight-line distance can shortlist nearby places but cannot certify transfer time.
- Bound the context shown to the model. Track calls, time, cancellation and evidence separately so that a shorter context does not erase the underlying record.

## Trade-off

Sending entire pages to the model is easy to prototype but expensive and difficult to audit. Strict extraction can miss real facts. A complete route matrix can simplify scoring at the cost of many speculative requests. Prefer targeted research and disclose unresolved gaps.

## Evidence and reconsideration

[Search](../phases/PA-02A_AGENTIC_SEARCH.md) · [Facts and routes](../phases/PA-02B_FACTS_AND_ROUTING.md) · [Lifecycle](../phases/PA-02C_CONTEXT_AND_LIFECYCLE.md) · [Evaluation](../phases/PA-02D_EVALUATION_HARNESS.md) · [Pilots](../phases/PA-02D_PILOT_EXPERIMENTS.md)

PA-02D separated repeatable offline runs from provider-dependent pilots. A later [fact audit](../EVALUATION_EVIDENCE.md) accepted only two of eleven positive synthetic examples. That is a reason to measure missed evidence separately from false acceptance. Revisit extraction when frozen multi-location and date-specific examples show a safer improvement. Keep verification independent.
