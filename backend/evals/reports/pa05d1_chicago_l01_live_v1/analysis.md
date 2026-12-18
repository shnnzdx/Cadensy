# PA-05D.1 Chicago L01 live retest

The Owner authorized one run. The frozen runtime used the configured
`deepseek-v4-flash` alias with exact lookup and planning reliability enabled.
The [manifest](manifest.json) records the limits and preflight. The worktree
flag includes the newly created output directory. The observed model name
and system fingerprint were not captured.

## Result

The run finished in 17.285 seconds with status incomplete. It exhausted
the 12 main calls without creating a draft. Final validation reported
`MISSING_DRAFT`. All six completion checks remained insufficient.

| Measure | Observed |
| --- | --- |
| Required identities | 2/2 resolved |
| Main / summary attempts | 12 / 0 |
| Logical place queries | 2 of 6 |
| Research HTTP | 3 successful responses, 2 geocoding and 1 search |
| Sensitive-data blocks | 5 |
| Convergence reserve blocks | 3 |
| Draft updates / validation attempts | 0 / 1 |
| Retries / failovers | 0 / 0 |
| Reported input / output tokens | 128,907 / 1,066 |

The model attempted several distinct blocked searches. The convergence
reserve blocked further research but did not produce a draft. These
observations establish the outcome of this case only. Independent itinerary
quality is unknown because no draft exists.

## Evidence and limits

[Summary](summary.json), [HTTP diagnostics](http_diagnostics.json),
[action events](actions.jsonl), and [checkpoint](checkpoints/case-0001.json)
preserve the redacted observations. The observer's tool error count does not
include nested policy blocks. Use the research diagnostics for those counts.
The repeated-request count is the observer's flag and does not establish
that eight identical external requests were sent.

Reported cache usage gives an estimated model cost of $0.00948–$0.01895
using the configured off-peak and peak rates. Search charges and actual
provider billing were not independently verified. The model alias was
configured as recorded, but the served version was not independently
captured. No second run was made.

Production defaults, budgets, validation and deployment remain unchanged.
The result does not support claiming live completion improvement.
