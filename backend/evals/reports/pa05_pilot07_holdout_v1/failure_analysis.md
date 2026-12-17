# Pilot 07 Controlled Holdout — Case Analysis

Evaluation code SHA `29af560e0250e6172014fdc60ca89acf1ae6c0ec`. The Owner authorized one trial each of H02 and H03 with a USD 0.50 budget. H01 remains BLOCKED by the frozen transport-cost evidence gap and was not executed. L01 was not executed.

## Results

| Metric | H02 Seattle | H03 Kyoto |
| --- | --- | --- |
| Full Planning Success | Yes | Yes |
| Successful / valid draft | Yes / Yes | Yes / Yes |
| Task fulfillment | Passed | Passed |
| False completion / infeasibility | 0 / 0 | 0 / 0 |
| Main / summary attempts | 8 / 0 | 9 / 0 |
| Frozen place / route / search requests | 4 / 2 / 0 | 3 / 0 / 3 |
| Parsed valid / invalid tool calls | 11 / 0 | 13 / 0 |
| Runtime latency | 8.648 s | 9.274 s |
| First draft / first valid draft | Turn 7 / 8.643 s | Turn 7 / 9.271 s |
| Input / output tokens | 64,115 / 981 | 86,307 / 1,497 |
| Cache hit / miss input | 47,104 / 17,011 | 54,016 / 32,291 |
| Estimated USD off-peak / peak | 0.003282 / 0.006563 | 0.005904 / 0.011808 |

Both final Runtime validations and independent grades passed. The frozen cases have no hard constraints, so hard-constraint satisfaction is vacuous. The grader's minimum-activity rule passed for both. Meal and mandatory-tag rules were not applicable. No schema rejections, tool failures, retries, safety violations or infrastructure failures were observed. No live provider or judge was called.

## Trace interpretation

- H02 scheduled Pike Place Market and Chihuly Garden and Glass with a directional walking leg. Validation passed on the first recorded check. Three of four place queries were empty, but no equivalent query repetition was recorded. Search efficiency is an observation, not a demonstrated cause of failure.
- H03 selected `ky-kichi-gion` in the checkpoint, matching the requested Gion branch. The first validation was invalid, then a model-note reconciliation event preceded a valid final check. The trace does not establish the specific reason for the initial validation error. No repair or optimization tool was invoked.
- Failure layer is none for both cases. These are single controlled trials using frozen providers. They do not establish live provider quality, statistical significance or broad generalization.

## Usage and limits

Total Runtime latency is the sum of case metrics, 17.922 s. The run used 17 main attempts, zero summaries and 12 frozen requests. Reported input was 150,422 tokens, including 101,120 cache hits and 49,302 misses, plus 2,478 output tokens. At published [DeepSeek Flash rates](https://api-docs.deepseek.com/quick_start/pricing/), estimated cost is USD 0.009185–0.018371, or USD 0.004593–0.009185 per successful plan. Actual provider billing is unknown. The API returned `deepseek-flash` with system fingerprint `73542ed2c8053d571c85d712aa4ac397`. DeepSeek documents the legacy requested alias as served by V4.1 Flash.

The checkpoint and redacted traces are in `checkpoints/` and `traces.jsonl`. The original runner summary retains its own unknown cost-per-plan field. The estimate above is derived from reported token usage and published rates. No rerun or additional paid evaluation was performed.
