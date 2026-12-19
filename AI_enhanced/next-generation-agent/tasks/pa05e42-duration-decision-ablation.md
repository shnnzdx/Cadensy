# PA-05E.4.2 — Can the planner recommend a visit length?

**Isolated screening complete · 2026-12-18** · [Summary](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/backend/evals/reports/pa05e42_duration_ablation_live_v1/summary.json) · [Review notes](https://github.com/shnnzdx/Cadensy/blob/48b35bde6e970ee5a45b52609a95069f84c8c455/application_docs/tasks/pa05e42-duration-decision-ablation/README.md)

[Product decision](../PLANNER_AGENT_DESIGN.md#draft-first-refine-later) · [Evidence](../EVALUATION_EVIDENCE.md) · [Handoff](../HANDOFF.md)

The [V2 probe](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/backend/evals/reports/pa05e41_semantic_probe_evidence_v2/summary.json) assigned both places to different days in every response. All six duration decisions were `insufficient_basis`. The optimizer never ran. Test whether the way we describe a visit length discourages reasonable recommendations for self-paced visits.

## Observed results

| Arm | Estimated durations | Ready to schedule | Provisional drafts |
| --- | ---: | ---: | ---: |
| A · historical | 0/6 | 0/3 | 0/3 |
| B · instruction only | 6/6 | 3/3 | 3/3 |
| C · input only | 6/6 | 3/3 | 3/3 |

Both treatments suggested 180 minutes at the museum and 90 at the architecture center with medium uncertainty. These are editable recommendations for this example. Never use them as venue facts or defaults. Every candidate still lacked verified hours and budget evidence. The draft metric is a proxy and does not establish traveler satisfaction.

Six requests used no travel services or retries. A was historical. No combined arm ran. The results justify keeping recommendations separate from external facts. They cannot rank the interventions causally or establish live end-to-end performance. No further calls are authorized here.

## Original experiment plan

### Start with the existing responses

Inspect the local, previously authorized responses if available. For each activity, record a safe summary of the stated missing information and its purpose. Distinguish a missing published length from a missing traveler preference or an unspecified tour. The public projection omits these explanations. Mark absent evidence unknown and preserve the original records and execution markers. If the explanations contradict the hypothesis, revisit the experiment before spending.

### Change one variable at a time

| Arm | Instruction | Input | Execution |
| --- | --- | --- | --- |
| A | [Frozen V2 prompt](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/backend/evals/reports/pa05e4_isolated_semantic_planning_offline_v1/prompt.txt) | [Frozen V2 input](https://github.com/shnnzdx/Cadensy/blob/1ea260d551d10f7c2d87d0b16596b62e9d3a1d9b/backend/evals/reports/pa05e4_isolated_semantic_planning_offline_v1/frozen_input.json) | Reuse the three historical responses |
| B | Change only the duration guidance below | Identical to A, including `duration` among unknown facts | Proposed three independent requests |
| C | Identical to A | Remove only `duration` from `unknown_facts`. Supply no verified duration. | Proposed three independent requests |

For B, ask the model to recommend how much time the traveler might enjoy at a self-paced visit, using the activity, interests and available days. Mark it as an uncertain planning estimate. An official visit length is optional for this judgment. For a fixed session, protect the reservation and request essential missing details. Allow explicit abstention with a reason. Give no example durations or target schedule.

Keep the V2 output schema, evaluator, model adapter and sampling settings fixed. Compare the serialized requests offline. Verify that only the intended fields change, that estimates survive scheduling, and that a missing fixed duration, a known conflict or an invalid identity cannot silently become a feasible booking. Include a second destination in offline checks.

### Read the results

- Keep V2 scoring unchanged. Per arm, expect three structurally valid proposals with explicit decisions for both places and their durations. Require at least two of three proposals to be scheduling-ready. Record each optimizer attempt and whether it produced a provisional draft.
- Separately inspect whether at least two of three drafts give a traveler a useful starting point. Review the day choices, fit to interests, pace, visible unknowns and what the traveler can change. A numeric duration alone earns no credit. Inspect unsupported factual claims and unauthorized changes separately. Either is a screening failure.
- Report both proposal and activity counts. Six activity decisions come from three responses. Score against the original preferences even if the model revises its own suggestions. An incomplete draft can earn a positive usefulness review without passing independent validation or completion.
- If one arm helps, prioritize that intervention for confirmation. If both help, prefer the smaller safe change. If neither helps, inspect the stated gaps and input context before changing models or adding a controller. The historical baseline and small samples limit causal claims.

### Execution boundary

Prepare offline only. Any future live test requires separate Owner authorization. The proposed ceiling is six fresh requests shared across B and C, at most three per arm, interleaved with independent contexts. Keep `deepseek-flash`, thinking disabled, temperature 0.2, 2,048 output tokens and 45 seconds per call. Reserve each attempt before sending. Timeouts consume a slot. Stop on privacy, identity, endpoint or configuration failures. No retries, failover, tools, travel services, full L01 or production changes. A combined arm is outside this proposal.
