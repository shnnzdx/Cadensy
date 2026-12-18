# PA-05E.2.1a Final preflight

Offline evidence for [Draft PR #139](https://github.com/shnnzdx/Cadensy/pull/139). The candidate is **PREFLIGHT_ONLY / NOT_AUTHORIZED**. No live run was started. Architect review and separate Owner and quota confirmation remain required by the runner.

## Public query authorization

The pre-change probe used the frozen L01 brief, public requirements, member preferences, registry and ResearchRouter with mock HTTP. The program appended the destination to a query while registration used the complete entity and fact template without it. The overlapping private interest then triggered `SENSITIVE_DATA_BLOCKED` before provider invocation. The other venue did not trigger that filter. The [before capture](../../../backend/evals/reports/pa05e21a_final_preflight_offline_v1/authorization_before.json) records the original reproduction.

Registration and execution now share `public_fact_templates`. A different provider name can be associated with a caller name only through a resolved, navigable, coordinate-verified identity binding. The place must remain eligible and the existing authorization and revision checks still run. The public template has no destination suffix. Other queries retain the normal privacy checks. No prefix or substring exemption was added.

| Metric | Before | After |
| --- | ---: | ---: |
| Authorized fact queries | 4 | 4 |
| Unexpected blocks | 2 | 0 |
| Sensitive queries blocked | 7/7 | 7/7 |
| Unauthorized releases in probes | 0 | 0 |
| Required facts resolved in graph | 2/4 | 4/4 |
| Mock search calls in direct probe | 2 | 4 |

The before graph substitutes the original query at the router boundary while retaining current code. The direct pre-change capture establishes the original block. The privacy guard itself was unchanged. The graph also tests duplicate and private-suffix requests. [Authorization evidence](../../../backend/evals/reports/pa05e21a_final_preflight_offline_v1/authorization.json) contains only codes and counts.

## Accounting

`ExecutionMetrics.tool_calls` and `tool_names_called` are the charged runtime ledger. Program entries have the `program_` prefix and are a subset of that ledger. Model tool observations describe requested actions and are not added to the ledger. Remaining budget is the configured maximum minus the runtime charge. Router usage counts logical operations, while the opt-in HTTP diagnostic collector counts transport requests. In the offline graph these HTTP requests use mock transports.

Program construction attempts, installations, replacements and revalidations are recorded by controller events. Actual independent validation executions have a separate event. Model draft writes carry their creation status. The first draft turn comes from the runtime, and program elapsed time comes from the lifecycle clock. A missing time remains null. Model validation events may include a reconciliation result, so they are labeled separately. Counts of validation executions and revalidations overlap and are never added together. Verified applicable facts are reused across dates without charging another recording action.

S1 charges 9 tools and leaves 15. S5 charges 11 and leaves 13, with one program-created draft and one replacement. Its semantic repair preserves original windows, yielding 1/2 original preference satisfaction, 2/2 revised intent alignment, one compromise and zero unauthorized hard relaxations.

## Two-day preflight

The actual L01 request, brief, dates, USD 180 ceiling, six structured requirements and five enabled flags are used with a scripted chat model and production adapters over mock HTTP. Both dates are covered in S1. The script never creates drafts, records facts or injects routes. The separate S5 same-day initial schedule exercises the routing adapter before the semantic repair moves one visit to day two.

| Scenario | Sync and async result |
| --- | --- |
| S1 | Completed, valid, two dates, zero hard violations, six checks satisfied |
| S2 | Incomplete, second date missing, `EMPTY_DAY` |
| S3 | Incomplete, one price insufficient |
| S4 | Completed, duplicate blocked and private suffix blocked |
| S5 | Completed after semantic repair, one candidate replacement |
| S6 | Budget exhausted at two charged tools, incomplete |
| S6 timeout | Provider timeout, no retry, incomplete |

The [results](../../../backend/evals/reports/pa05e21a_final_preflight_offline_v1/results.json) include the two activity and four fact checks, runtime accounting, synthetic HTTP counts and the 38-case fact regression. The fact audit retains zero false acceptances and 18.2% recall. Synthetic evidence does not establish real venue facts.

## Frozen candidate and risks

The [manifest](../../../backend/evals/reports/pa05e21a_final_preflight_offline_v1/candidate_manifest.json) holds configuration, runtime and runner fingerprints. The runner checks the manifest, dates, clean worktree and exclusive output directory before starting. Owner authorization and quota confirmation are separate required arguments. The frozen model remains `deepseek-v4-flash`, thinking disabled, temperature 0.2, 2048 output tokens and 45-second model timeout. Limits remain 12 main calls, 3 summaries, 24 tools, 6 places, 6 searches, 4 extracts, 8 routes, 12-second provider timeout and 120-second deadline. Retries, failover and key rotation remain disabled. Production defaults are unchanged.

The offline readiness decision is **READY FOR ONE OWNER-AUTHORIZED LIVE L01**. Real model quality, provider availability, quota, web recall and deadline completion remain unknown. No live output directory or one-time marker was created. Check frozen dates again before any authorized execution.

## Reproduction

From `backend`, set `PYTHON_DOTENV_DISABLED=1`, `MOCK_AI=1` and `DISABLE_SCHEDULER=1` and clear Geoapify key environment variables. Use the project virtual environment. No credentials are needed.

```powershell
.\.venv\Scripts\python.exe -m evals.planner.pa05e21a_preflight --output evals/reports/pa05e21a_final_preflight_offline_v1
.\.venv\Scripts\python.exe -m evals.planner.pa05e21a_offline_tests --noconftest tests/test_pa05e21a_final_preflight.py tests/test_pa05e21_live_readiness.py -q
.\.venv\Scripts\python.exe -m pip check
```

The offline test runner blocks non-loopback DNS and socket connections. The final local regression passed 596 tests with zero blocked external connection attempts. The selection includes PA-05E.1, E.2, E.2.1, privacy, SSRF, identity, cancellation and budget tests. `pip check` passed. PostgreSQL and browser runtime drivers were not run locally. Harness validation passed for seven features and the declared `planner.product-acceptance` check passed one Node test.
