# PA-05 · How do we locate an agent failure?

[Decision index](README.md) · [Planner design](../PLANNER_AGENT_DESIGN.md)

**Adopted.** “No draft” can mean a failed lookup, missing intent, unusable evidence, a scheduler rejection or an execution limit. Spending more calls on the same end-to-end run obscures which change helped.

## Choice and evidence

| Question | Smallest useful observation | Decision |
| --- | --- | --- |
| Did the provider identify the right place? | Named Places queries timed out. A separate probe resolved two specific names with forward geocoding and returned scoped discovery results. | Separate exact lookup from discovery. Verify identity even when coordinates exist. The original timeout cause is open. |
| Can the model propose a visit? | Isolated semantic probes removed tool selection and provider variability. | Test a dated proposal before diagnosing scheduling. |
| Can the actual graph use it? | G.1 V1 stopped after three calls per case with a graph limit of 24. V2 restored 120 while keeping six model calls per case. All three first drafts appeared on turn four. | Track graph steps, tool calls, model requests and deadlines independently. |
| Did the system add a new idea? | G.1 V2 recorded zero model-selected `search_places` calls. | Measure which candidates the model actually saw before attributing omissions to its choices. |

## Trade-off

Frozen dependencies make regressions reproducible but conceal live availability and poor geographic recall. Keep raw run markers and versioned manifests. Use separate authorization for live work. Distinguish an unexercised check from a pass. Count actual requests separately from synthetic termination messages.

[Provider diagnosis](../phases/PA-05_SESSION_HANDOFF_2026-12-17.md) · [Recorded results](../EVALUATION_EVIDENCE.md) · [G.1 execution evidence](../../../backend/evals/reports/pa05g1_draft_first_live_v2/turns.json)

**Revisit when** offline and live behavior diverge. First identify the stage where the same case changes. Add a focused regression there before changing the model or buying a larger budget.
