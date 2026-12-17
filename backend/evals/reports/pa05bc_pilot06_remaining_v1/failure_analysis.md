# Planner Agent Evaluation Failure Analysis

- **Mode:** `controlled`
- **Effective Models:** `['openai-chat']`
- **Effective Providers:** `['frozen_synthetic']`
- **Dataset:** `planner_agent_v1.0`
- **Git SHA:** `49fba2eb28ca19e579dd116888133c81ed243581`

## Non-Passing Cases

- **R02_pa05bc_research_sources** (`A_progressive_current`, status=`failed`, layer=`execution_budget`, confidence=`confirmed_from_trace`): Run exhausted budget: budget_exhausted.

## Pilot 06 continuation

Only P02 and R02 ran, once each, under the Owner's $0.50 authorization. S03 remains unknown from the interrupted incident. The comparison uses only the same two Pilot 05 Treatment cases.

| Metric | Pilot 05 Treatment | Pilot 06 continuation |
| --- | --- | --- |
| Full planning success | 0/2 | 1/2 |
| Successful draft creation | 1/2 | 2/2 |
| Valid draft at validation tool | 0/2 | 1/2 |
| Required task fulfillment | 1/2 | 2/2 |
| Malformed tool calls | 2 | 0 |
| Schema rejections | 0 | 0 |
| Main attempts | 22 | 20 |
| Frozen research requests | 16 | 15 |
| Sum of run latencies | 23.538 s | 19.381 s |
| False completion / infeasibility | 0 / 0 | 0 / 0 |
| Estimated model cost, off-peak to peak | $0.012427–$0.024854 | $0.010607–$0.021214 |

### P02

The historical run ended after two invalid tool calls without a draft. The continuation created a two-stop Lincoln Park Zoo and Field Museum draft on turn 7. Three route queries produced a referenced driving leg in the draft. Validation with finish-if-valid succeeded and the run ended normally without an explicit submit. The independent grader passed the plan and required goals. Prices remain unknown, so this does not establish a total trip cost.

The run used 8 main attempts, 6 frozen requests and 7.430 s. The first valid validation was observed at 7.427 s. Reported input was 64,596 tokens, including 47,360 cache-hit and 17,236 cache-miss tokens, plus 1,135 output tokens.

### R02

The first draft update was rejected with an unknown activity count; the next created a one-stop Philosopher's Path draft on turn 11. Independent research and required task checks passed, but the validation tool reported UNFILLED_PLANNING_NEEDS. It recommended reconciling four model notes. No reconciliation was requested, and the run exhausted its 12-call limit. No valid draft or guarded completion was observed.

The run used 12 main attempts, 9 frozen requests and 11.951 s. Reported input was 109,431 tokens, including 69,888 cache-hit and 39,543 cache-miss tokens, plus 1,762 output tokens. The historical run also exhausted its budget, with a draft on turn 10 and a reconciliation request. The continuation's single stop provides limited travel value and does not meet the runtime's planning-state requirements.

### Cost and interpretation

The 20 reported model responses include cache and output usage. Cost is estimated from [published DeepSeek Flash rates](https://api-docs.deepseek.com/quick_start/pricing/) for off-peak and peak pricing. Estimated cost per successful plan is $0.010607–$0.021214 for this continuation. Provider billing was not independently verified. The API reported model name deepseek-flash and system fingerprint 73542ed2c8053d571c85d712aa4ac397. The requested legacy alias is documented as served by V4.1 Flash.

These are single stochastic runs of two cases. The Runtime changed since Pilot 05, so differences cannot establish statistical significance or isolate a causal mechanism. No result is inferred for S03.
