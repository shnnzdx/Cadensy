# PA-05A — Real-world Evaluation Baseline

## Status and decisions

The preparation checkpoint made no paid model or live provider calls. Pilot 04 was subsequently authorized and executed once, as recorded below. Live experiments remain unauthorized. No production activation, deployment, Legacy deletion or Planner intelligence changes were made.

Main baseline `6977435f769df1781776a34e0996b492ed672060` contains [PR #135](https://github.com/shnnzdx/Cadensy/pull/135). [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50122387504) passed. PA-04 is COMPLETE — Controlled Product Engineering & Acceptance.

PA05-D01–D08 remain approved. Offline uses scripted models and frozen providers for repeatability. Controlled isolates model behavior against frozen evidence. Live requires independently reviewed, date-sensitive facts. DeepSeek remains the approved first model, with no provider comparison authorized.

## Evaluation audit

The [runner](../../../backend/evals/planner/runner.py) invokes the same `run_planner_agent_async` as [product composition](../../../backend/app/domain/plans/planner_integration.py). The product owns authorization and publication, while evaluation uses detached in-memory trip and place readers and independent grading. No evaluation writes to a product database.

| Setting | Product | Pilot 04 |
| --- | --- | --- |
| Model | Product DeepSeek configuration | Same configured ID and endpoint, currently `deepseek-v4-flash` |
| Thinking | Disabled | Disabled, temperature 0.2, 2048 output tokens |
| Calls | 12 main, 3 summary, 24 tools per run | Same, bounded by remaining global budget |
| Context | 32K, 45% pruning, 80% summarization | Same; historical R02 stress overrides deliberately disabled |
| Providers | DeepSeek search/fetch and configured Geoapify | Parameter-responsive frozen providers, DeepSeek-shaped search/fetch only |
| Deadline | 120 seconds, 0.5 second finalization reserve | 120 seconds; historical default was 30 seconds |
| Retries | SDK 0, research router up to 1 retry | Same limits; retries count toward research requests |
| Runtime | Current Planner graph and tools | Same graph; case-specific user goal and frozen evidence |

The harness's historical runtime version label is retained. The dry-run fingerprint also binds the current Planner source hash, dataset, budgets, model settings, endpoint and configuration. The actual model revision and system fingerprint cannot be observed without an authorized response.

## Pilot 04

Run from `backend` with `python -m evals.planner.pa05a`. This command only prints a plan. The shared `pilot_configuration()` supplies arguments to the existing runner for a separately authorized execution. The runner rejects Controlled execution without `allow_paid=True`.

Code commit `b9af89936e72014c6a8f3251916d242f36cdbd72`. Configuration fingerprint `e500b82fcab98c83bfd212a205f66270f2096b356cda90c8dedb00d3edb12d90`. Planner source hash `6cd6328d159555f30f70ddea339aea5008c958384eeb3a540014621abc55960f`. Subsequent documentation commits do not change the evaluated code.

S03 cross-source verification, P02 route repair and R02 long-horizon planning each run once. Maximum 36 main attempts, 9 summary attempts, 72 frozen research requests, 0 live requests and 0 judge calls. Stop at case or global budgets, per-run deadline or normal termination. The deterministic independent grader remains unchanged.

The [DeepSeek pricing page](https://api-docs.deepseek.com/quick_start/pricing/) checked 2026-12-17 lists Flash cache-miss input at $0.15–$0.30 and output at $0.60–$1.20 per million tokens. At 45 attempts, 32,000 input and 2,048 output tokens per attempt, all input treated as cache misses, the estimated model cost is **$0.2713–$0.5426**. The calculation allows 1.44M input and 92,160 output tokens. It is a planning estimate, not an invoice or guaranteed spend cap. Actual context accounting, cache hits, output, peak hours and pricing can differ. Unverified models or endpoints return Unknown. Frozen provider cost is zero.

## Minimal live preparation

[Live cases and composition](../../../backend/evals/planner/live_baseline.py) use synthetic requests only. L01 covers solo Chicago planning, L02 New York group preferences and a vegetarian meal, and L03 Tokyo niche food and branch identity. Each defines dates, profiles, budget, research goals and acceptance criteria. They are independent of frozen Dataset V1.

The composition requires explicit authorization and configured keys, constructs only in-memory readers and existing provider adapters, and has no database or Legacy fallback. The proposed per-case limits reuse the product budget. `live_dry_run()` reports three cases, 36 main, 9 summary and 72 research attempts without network access. Live execution remains disabled in the runner.

Independent review records entity, source URL, retrieval time, applicable date, hours, price, currency, audience, route, conflicts and unknown fields. The review check requires an explicit verdict, applicable date, source, timestamp and requested fields. Price also requires currency and audience. Unresolved conflicts or missing evidence remain unverified. A time-stamped reviewed fact set and an authorized live execution budget are still needed before enabling Live grading. No frozen Oracle is treated as live truth.

## Measurement

Existing independent grades provide planning success, task fulfillment, constraints, false completion/infeasibility and grounding precision/recall. Existing search and group diagnostics remain available through the evaluation modules. Coverage is not user satisfaction. Trace measurements add observed time to first valid draft, attempts before it, optimization/repair invocations and tool wall times. Overlapping intervals count once within each category. Model and tool times can overlap and must not be added to infer end-to-end latency.

Existing execution metrics retain attempts, requests, cache hits, token usage and elapsed time. Repair success uses validation history. Provider-only wall time, no-progress repetition and actual provider cost remain unmeasured where trace evidence is insufficient. Entity resolution, relevant sources and evidence utilization require independent review when no reliable grader exists. Cost per successful plan is unknown without complete usage and a success count; no success makes the ratio undefined.

## Historical failure analysis

Evidence comes from the immutable [PA-04C frozen report](../../../backend/evals/reports/pa04c_architect_closeout_offline_v1/) and [Pilot 01–03 record](PA-02D_PILOT_EXPERIMENTS.md). The frozen result remains 10/16, seven full plans, zero false completions and infeasibilities, one historical validator disagreement. These are scripted outcomes.

| Case | Observed evidence | Suspected cause and uncertainty | Next experiment |
| --- | --- | --- | --- |
| S02 | Incomplete after one place search and one draft update | Niche entity discovery may lack sufficient evidence; exact failure not established | Inspect branch matching and source coverage with controlled evidence |
| S03 | Incomplete, required fact recall 0; completion gate retained | Cross-source evidence may not reach the draft; model behavior unmeasured | Pilot 04, inspect evidence provenance and gate |
| K01 | Budget ceiling violated in independent grade | Adult/child price applicability may be mishandled; root cause unconfirmed | Inspect audience and price selection against frozen facts |
| K03 | Required constraint review and recall 0 | Conflicting prices may not be resolved; exact cause unconfirmed | Inspect conflict selection and applicability trace |
| R02 | Required checks incomplete; Pilot 03 had four empty searches out of six and no draft | Stress context and research-to-draft transition may contribute; not isolated | Pilot 04 at product context, inspect progress and deadline |
| H01 | Required constraint review, incomplete multi-day plan | Dietary or schedule coverage may be incomplete; no isolated cause | Inspect per-day evidence and meal placement |

Pilot 01/02/03 each used single samples, with differing graders and code. Pilot 03's 2/3 is historical evidence, not a current success rate. No improvement is claimed from this dry run.

## Preparation verification and proposed experiment

Focused evaluation tests and relevant PA-02D regressions passed 27 tests. `pip check` passed and Harness validation passed for 7 features. The existing focused test suite includes a scripted offline evaluation in memory. No frozen report was overwritten. No live or paid experiment ran.

After Owner authorization, run one Pilot 04 with the shared configuration and record observed model metadata, independent grades, trace, usage and cost uncertainty. Compare case-level behavior with Pilot 03 while accounting for changed code, deadline, context and grader. Stop before Live evaluation until independent fact review is ready.

## Engineering decisions

DeepSeek is the existing product choice, reducing confounding and cost of comparison. Offline and Controlled isolate deterministic regressions and model behavior. Live adds changing external facts and needs independent verification. Frozen Oracles remain hidden from the Agent and graders remain independent of runtime validation. Trace boundaries distinguish evidence acquisition, planning and validation failures. Quality and constraint satisfaction come first, with latency and estimated cost reported alongside outcomes.

## Pilot 04 — authorized controlled execution

One run completed on 2026-12-17 at code SHA `b0320b9c695de51eefcbb0952f0993eb1c25a6d5`, with a clean worktree at launch. The Owner authorized $1.00 and the process-only model override to `deepseek-v4-flash`. The approved fingerprint `e500b82fcab98c83bfd212a205f66270f2096b356cda90c8dedb00d3edb12d90` matched. The official HTTPS endpoint was used. The provider returned model name `deepseek-flash` and system fingerprint `73542ed2c8053d571c85d712aa4ac397`. The response did not establish a more specific model revision.

The [report](../../../backend/evals/reports/pa05a_pilot04_controlled_v1/) contains the manifest, summary, cases, traces and failure analysis. All three cases reached the 12-main-attempt limit. There were no summary, live-provider or judge calls. No experiment was repeated.

| Case | Independent result | Runtime validation | Time | Main / research |
| --- | --- | --- | --- | --- |
| S03 | Incomplete, required fact recall 0 | Missing draft | 16.357 s | 12 / 7 |
| P02 | Incomplete, minimum activities passed | `UNFILLED_PLANNING_NEEDS` | 16.436 s | 12 / 4 |
| R02 | Incomplete, minimum activities passed | Valid draft | 13.420 s | 12 / 10 |

Full planning success was 0/3. False completions and false infeasibilities were both zero. Fact precision was unmeasured for all cases; only S03 had a required fact denominator. P02 and R02 passed the recorded fulfillment, applicable hard-constraint and grounding subchecks. R02's valid draft did not become a completed outcome. These subchecks do not establish full success.

### Usage and cost

| Case | Input | Cache hit / miss | Output | Estimated off-peak / peak USD |
| --- | ---: | ---: | ---: | ---: |
| S03 | 95,614 | 63,360 / 32,254 | 1,174 | 0.005733 / 0.011465 |
| P02 | 106,277 | 68,992 / 37,285 | 2,303 | 0.007182 / 0.014363 |
| R02 | 111,561 | 66,176 / 45,385 | 1,853 | 0.008118 / 0.016236 |
| Total | 313,452 | 198,528 / 114,924 | 5,330 | 0.021032 / 0.042064 |

The estimates use provider-reported tokens and [published rates](https://api-docs.deepseek.com/quick_start/pricing/). They are not invoices. Cost per successful plan is undefined because there were zero full successes. Provider charges were not independently reconciled. Total sequential case latency was 46.213 s. No context edits, summaries, optimization invocations or repair invocations were observed.

### Case findings

- **S03** found place and web search results, but page extraction returned `extract_unavailable`. No fact was recorded and no draft formed. The missing draft and zero required-fact recall agree with the independent failure. Research consumed the available turns. Whether extraction availability or the research-to-draft decision was decisive remains unproven.
- **P02** found two places and obtained a driving route after one unavailable route response. A two-activity draft appeared at 12.649 s. Validation at 13.303 s reported `UNFILLED_PLANNING_NEEDS`; two subsequent evidence reads preceded the cap. The independent fulfillment subcheck passed while the runtime rejected the draft and full outcome remained incomplete. No repair was invoked.
- **R02** had two empty place searches, then a place result, web pages and one source-cited supported fact. A one-activity draft appeared at 11.665 s and validated at 12.605 s. A subsequent evidence read preceded termination without completion. The runtime's valid draft and independent subchecks agree, while full planning success remained false. No optimization or repair was invoked.

The model wall times observed were 16.003 s, 16.073 s and 13.057 s respectively. Time to first valid draft was unobserved for S03 and P02 and 12.605 s for R02, after 11 main attempts. No-progress repetition was not independently measured. Repeated evidence reads and empty searches are observable signals, not proof that every repeat was unnecessary.

### Comparison and hypotheses

Pilot 03 passed S03 and P02 and failed R02. Its P02 submitted on the last legal turn, while R02 formed no draft. Pilot 04 produced a valid R02 draft and an invalid P02 draft, with S03 still lacking the required evidence. Runtime code, deadline, context profile, grader and possibly served model revision differ. Each case has one stochastic sample. No statistically significant improvement or single-mechanism cause is established.

The strongest observed bottleneck is the 12-attempt cap in all three cases, well before the 120 s deadline. Proposed investigations for Architect review are the research-to-draft transition for S03, the unfilled-needs feedback and repair path for P02, and the valid-draft-to-submit transition for R02. These are hypotheses for future controlled tests. No optimization or additional pilot was performed.

## PA-05B/C — targeted execution preparation

Local code commit `f309dc681df22b4e759a2868182a5f5f0e19739a` is based on the Pilot 04 PR head `dfe7f286187a745c734b6a2ee2fdb59bff8297f4`. [PR #136](https://github.com/shnnzdx/Cadensy/pull/136) was open and unmerged at preparation. This local branch therefore retains that ancestry. Recheck Main after Owner merge before publishing subsequent work.

### Reachability and evidence

| Original case | Product-equivalent reachability | Evidence and change |
| --- | --- | --- |
| S03 | Unreachable | V1 exposes the price through Tavily only. The product-equivalent environment removes Tavily, and the V1 grader requires two provider names. The new scenario exposes two independently worded price sources through DeepSeek Search. |
| P02 | Reachable | The original place and directional route fixtures suffice. A scripted product-equivalent run passed. Pilot 04 retained a route blocker after the route was obtained. The original case and grader remain in use. |
| R02 | Unreachable | The runtime requires three distinct source URLs and two successful queries. V1 has two documents. The new scenario has three meaningful sources on distinct domains; a real tool-level test satisfies the requirement with two queries. |

The new S03 scenario uses a versioned independent-source check alongside the existing grader. It requires matching supported facts from two distinct publisher domains and different excerpts. The historical provider-count rule remains unchanged for V1. The new S03 and R02 scores cannot be compared directly with Pilot 04. The [scenario definitions](../../../backend/evals/planner/scenarios_pa05bc.py) are separate from V1; no Oracle is supplied to the Agent.

### Runtime changes

The Pilot 04 Skeleton requests contained unsupported day fields and placeholder place IDs. The tool now declares typed day and candidate fields, rejects extra fields, and gives an initial objectives-only example. Candidate IDs must be discovered. Semantic rejections identify the next action.

Model notes remain distinct from caller requirements and hard constraints. Validation identifies the note-review action. An explicit reconciliation request clears model notes only after the current draft passes independent constraint validation and all caller requirements are satisfied. Changed authorization, missing evidence and invalid drafts still block reconciliation. Revalidation or reoptimization is required afterward. The finalization reserve preserves research access while required tasks remain outstanding.

These changes address confirmed protocol and state issues. Whether the model uses the new feedback efficiently remains unmeasured.

### Verification

The [historical offline run](../../../backend/evals/reports/pa05bc_historical_offline_v1/) binds clean code `f309dc681df22b4e759a2868182a5f5f0e19739a`. It retained 10/16 passes, seven full plans, zero false completions and infeasibilities, and one historical validator disagreement. Historical reports remain unchanged. Focused schema, reconciliation, completion and evaluation regressions passed (83 tests). Tool-level tests demonstrate reachable S03 and R02 evidence and reject stale authorization and missing required goals.

### Pilot 05 dry run

From `backend`, run `python -m evals.planner.pa05bc` for the zero-paid plan. The shared configuration uses `deepseek-v4-flash`, disabled thinking, temperature 0.2, 32K context, 2048 output tokens and 120 seconds per case. One arm has three cases, 36 main attempts, nine summary attempts, 72 frozen requests and zero live or judge calls.

Configuration fingerprint `1401adb1a40d9bcb4bc1439a35f85798fc0e9cbd24c0c6b95e2868bdd3a7ed0c`. Scenario content SHA-256 `dac0dc948378094c28ff40d08b9fc35d25c92d81c68df4f5166acee801f60b70`. Planner source hash `68e2857a38acfcfc9781e857b26557b4dfc7fcbbaffaa1e964269d7e3784d8fc`.

Estimated model cost per arm is $0.2713–$0.5426 at maximum attempts and cache-miss input, subject to the published pricing assumptions. A comparison of both runtimes needs a separately authorized budget for two arms, up to 72 main, 18 summary and 144 frozen requests in total. Use identical versioned scenarios, grader and limits for both arms. Record the runtime SHA for each and keep Pilot 04 as historical evidence. The baseline runtime needs the evaluation-only scenario and grader adapter applied to its checkout before a comparable run.

Report full success, false completion/infeasibility, schema and Skeleton rejections, first/valid draft timing and attempts, required-task gaps, note-review findings, latency and cost per successful plan. Note-review findings are observed proxies for stale notes; their cause requires trace review. No paid Pilot 05, Live evaluation, push, merge or deployment was performed.

## PA-05B/C — Pilot 05 comparative evaluation

Owner authorized a $2.00 budget for one trial per case per arm. Both arms ran once with the shared versioned scenarios and grader. No failed case was rerun. Control used Runtime `b0320b9c695de51eefcbb0952f0993eb1c25a6d5` with only the four evaluation adapter files applied in a detached worktree. Treatment used clean code `194373d3125902bddbab87e13071107373f2c47a`.

The [Control report](../../../backend/evals/reports/pa05bc_pilot05_control_v1/) and [Treatment report](../../../backend/evals/reports/pa05bc_pilot05_treatment_v1/) record the full traces and configuration fingerprints. Control fingerprint `9fd45460e2aadae39fbfaacf8fdc92f01dddbf426698600ac41a6d2405f6d48b`. Treatment fingerprint `1401adb1a40d9bcb4bc1439a35f85798fc0e9cbd24c0c6b95e2868bdd3a7ed0c`. Both dry runs matched on non-Runtime settings and scenario SHA `dac0dc948378094c28ff40d08b9fc35d25c92d81c68df4f5166acee801f60b70`. Adapter file hashes are recorded in both manifests.

The request used `deepseek-v4-flash` at the official endpoint. Both arms reported `deepseek-flash` and system fingerprint `73542ed2c8053d571c85d712aa4ac397`. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) identifies the legacy alias as served by V4.1 Flash. The actual served revision cannot be independently verified from the response name alone.

### Comparative summary

| Metric | Control | Treatment | Difference |
| --- | ---: | ---: | ---: |
| Full planning success | 0/3 | 0/3 | 0 |
| Task fulfillment | 1/3 | 1/3 | 0 |
| Applicable hard constraints satisfied | 0/1 | 0/1 | 0 |
| False completion / infeasibility | 0 / 0 | 0 / 0 | 0 |
| Schema rejections | 11 | 0 | -11 |
| Malformed tool calls | 0 | 4 | +4 |
| Turns with a schema rejection or malformed call | 11 | 4 | -7 |
| Semantic Skeleton rejections | 0 | 0 | 0 |
| Successful note reconciliations | 0 | 1 | +1 |
| Successful submissions | 0 | 0 | 0 |
| Main / summary attempts | 36 / 0 | 34 / 0 | -2 / 0 |
| Frozen research requests | 17 | 24 | +7 |
| Total case elapsed time | 40.557 s | 37.836 s | -2.721 s |
| Reported input / output tokens | 315,988 / 7,065 | 317,835 / 6,414 | +1,847 / -651 |
| Cache hit / miss input tokens | 205,312 / 110,676 | 196,224 / 121,611 | -9,088 / +10,935 |
| Estimated model cost, off-peak to peak | $0.02146–$0.04291 | $0.02268–$0.04536 | +$0.00122–$0.00245 |
| Cost per successful plan | Undefined | Undefined | Undefined |

Cost uses reported tokens and published cache-specific rates. Combined estimate is $0.04414–$0.08827. Actual billed charges are unknown. No live provider or judge calls were recorded. Two cases have no applicable hard constraints. S03 had insufficient budget evidence without a draft.

Invalid place-ID attempts and individual outstanding caller requirements cannot be reliably counted from the redacted nested tool arguments. First valid draft turn was not recorded by a successful validation event in either arm. The final Treatment R02 runtime validation was valid after reconciliation.

### Case observations

- **S03** Both arms verified the independent source cross-check and reached fact recall 1.0. Control used 12 attempts and hit four Skeleton schema errors. Treatment used 12 attempts, had no schema rejection and stopped after two malformed draft calls. Neither formed a draft. Research requests rose from 3 to 8.
- **P02** Control used 12 attempts, including six schema errors, and formed no draft. Treatment used 10 attempts and stopped after two malformed draft calls despite route requests. Neither completed the route repair. Research requests rose from 7 to 8.
- **R02** Control first drafted on turn 9 and failed validation on `UNFILLED_PLANNING_NEEDS`. Treatment first drafted on turn 10, reconciled model notes once, and ended with a valid runtime draft. It exhausted the budget without a successful submission. Both fulfilled the independently measured minimum activity requirement, and both used 12 attempts.

The clearest observed change is fewer schema rejections. Malformed draft arguments and the transition from a valid draft to submission remain important failures. A follow-up hypothesis is to inspect draft argument generation and submission timing using traces. No Runtime changes were made in this evaluation.

Pilot 04 used different S03/R02 environments and may have served a different model revision. Its results remain historical. The Control/Treatment comparison is a single diagnostic trial per case. It cannot establish statistical significance or isolate the separate effects of Tool Protocol and Reconciliation.
## PA-05B/C — Draft Reliability and Completion Efficiency

### Findings and changes

Pilot 05 recorded four invalid `update_draft_itinerary` calls in S03 and P02. Reported output tokens were 429, 433, 437 and 433 with finish reason `tool_calls`. The SDK classified their arguments as invalid. The saved previews cannot establish the exact parse error or whether the provider, transport or adapter caused it. Output-token exhaustion is not established. A local mock-transport test confirms how the installed SDK handles malformed JSON.

The existing draft tool now exposes ordered, flat stops. Trip dates and incoming leg endpoints are derived from the ordered stops. Route evidence and direction still pass the independent validator. The old day structure remains accepted by scripted callers and is hidden from the model schema. The bounded recovery path gives a compact example without guessing missing values. New diagnostics record parse category, length, position when available, finish reason, output tokens and tool name. Raw invalid arguments are no longer included in trace previews.

Validation can request completion with `finish_if_valid`. Successful note reconciliation can also finish after checking current constraints and caller requirements. The existing model-budget hook stops before an additional model call only while the draft and input binding still match. Final validation and authorization are checked again on exit. Cancellation, timeouts and actual budget exhaustion remain incomplete. No authoritative publication is performed by these tools.

### Verification

Focused tests passed, 45 total. They cover compact and legacy schemas, multi-day and repeated stops, route direction, SDK parsing with a mock transport, bounded recovery, stale authorization, missing goals and sync/async completion. The original [16-case offline run](../../../backend/evals/reports/pa05bc_draft_reliability_offline_v1/) binds clean code `eaf338b539faa7112583a735d8b210ec86644c6e`. It retained 10/16 case passes, seven full plans, zero false completions or infeasibilities and one validator false positive. The case-level execution, outcome and validation statuses match the preceding offline run. Dataset, Oracle and Grader remain unchanged.

### Pilot 06 preparation

The zero-paid dry run uses the Pilot 05 versioned scenarios and grader, `deepseek-v4-flash`, disabled thinking, temperature 0.2, 32K context, 2048 output tokens and 120 seconds per case. The three-case cap is 36 main attempts, nine summary attempts, 72 frozen research requests and zero live or judge calls. Configuration fingerprint `7cb14af81a5fcb5ade39a0232da0451014eed7b0cd078d8e67ad05d67cf9931f`. Runtime source hash `b449c0ee3fbd7917c8f2d8e114e878025a29497f15a672590cde4a68efc1730c`.

Estimated maximum-attempt cost is $0.2713–$0.5426 at published off-peak/peak cache-miss rates. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) identifies the legacy alias as served by V4.1 Flash. This estimate is not a guaranteed billing cap. At preparation, no paid Pilot 06 or live evaluation had been run. Pilot 05 Treatment is the historical reference, with one stochastic trial per case. Actual improvement remains unmeasured.

## Pilot 06 — interrupted evaluation

The Owner authorized one controlled run with a $1.00 budget. Preflight matched approved HEAD `11ee8201cf415a6efce7d60e26b044d8338f8adb`, Runtime code `eaf338b539faa7112583a735d8b210ec86644c6e`, source hash `b449c0ee3fbd7917c8f2d8e114e878025a29497f15a672590cde4a68efc1730c` and configuration fingerprint `7cb14af81a5fcb5ade39a0232da0451014eed7b0cd078d8e67ad05d67cf9931f`. Official [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) lists the legacy alias as served by V4.1 Flash. Estimated maximum-attempt cost was $0.2713–$0.5426, without a guaranteed billing cap.

The run stopped while assembling the S03 report. `trace_measurements` compared a null `activity_count` with an integer. The runner writes its artifacts after the case loop, so S03's in-memory grade, trace and usage were lost. P02 and R02 were not launched. A zero-paid synthetic reproduction confirmed the reporting error. The [incident record](../../../backend/evals/reports/pa05bc_pilot06_controlled_v1/) contains the available evidence.

| Metric | Pilot 05 Treatment | Pilot 06 |
| --- | --- | --- |
| Full planning success | 0/3 | Unknown |
| Schema rejections / malformed calls | 0 / 4 | Unknown |
| Successful drafts | 1/3 | Unknown |
| Main attempts / total latency | 34 / 37.836 s | Unknown |
| Estimated cost | $0.02268–$0.04536 | Unknown |
| False completion | 0 | Unknown |

No model identity, final validation, token usage or execution trace was persisted for S03. No conclusions about draft reliability, guarded completion or travel value can be drawn. The approved Runtime and historical evaluation data remain unchanged. No paid retry was made.

Recommend reviewing a minimal evaluation-only null-handling fix and report persistence on failure. Any further paid execution needs an explicit decision about the unrun cases and the lost S03 result.

## PA-05 — Evaluation Reliability Hotfix

The Pilot 06 incident remains unchanged. Local inspection found the temporary execution wrapper, start marker and dry-run output. These establish launch and configuration only. No recoverable S03 trace, token usage or grade was found in those files or the incident directory. S03 remains unscored and P02/R02 remain not run.

The evaluation runner now writes an atomic, per-case JSON checkpoint immediately after the Runtime returns and before grading or measurement. It includes the safe Runtime projection, redacted trace and grounding, available usage, model metadata and configuration identifiers. Free-form output and validation messages are omitted. `regrade_checkpoint` supports offline grading with the original case and grader. Redacted information and provider billing cannot be reconstructed. File checkpoints cannot guarantee recovery if the process stops before the write completes.

Measurement counts only a successful draft update with a positive integer activity count. Missing, null and invalid values do not establish a first draft. Infrastructure errors stop further cases, retain available usage and checkpoints, and leave remaining cases NOT_RUN. Incomplete reports are explicitly marked. Existing report directories are never reused.

### Zero-paid verification

The focused PA-05 tests passed 43 checks, including real Runner execution with scripted models, injected grading and measurement errors, checkpoint and report-write failures, redaction, and offline replay matching the original independent grades. Four additional PA-02D Runner contract checks passed. `pip check` and Harness map validation passed. Network connections were blocked in the new tests except the local loopback sockets required by Windows asyncio. No paid model or live provider was called.

### Remaining-case dry run

Run `python -m evals.planner.pa05bc --remaining` from `backend/` to inspect the plan without calls. It selects only P02 and R02, one trial each, with 24 main attempts, six summary attempts, 48 frozen research requests, zero live or judge calls and 120 seconds per case. Runtime source hash remains `b449c0ee3fbd7917c8f2d8e114e878025a29497f15a672590cde4a68efc1730c`. Scenario hash `f1eb1703daf947cabbbdb11758075015a5ad3c2d36fddd2c8e7f045ecc1a457c`. Configuration fingerprint `072e396eb247d0c27f6cee60343ae7a43e5722065b9a1be308c7d842c0dcbd16`.

Estimated maximum-attempt model cost is $0.1809–$0.3617 using [DeepSeek published Flash rates](https://api-docs.deepseek.com/quick_start/pricing/) and 100% cache-miss input. This is not a guaranteed spend cap. The legacy model alias is served as V4.1 Flash according to the provider. The dry run grants no paid authorization. A future run requires Owner approval and a new writable report directory. S03 is excluded.

## Pilot 06 continuation

Owner authorized $0.50 for one P02/R02 continuation at approved HEAD `49fba2eb28ca19e579dd116888133c81ed243581`. The [continuation report](../../../backend/evals/reports/pa05bc_pilot06_remaining_v1/) contains both case checkpoints, traces and the [case-level comparison](../../../backend/evals/reports/pa05bc_pilot06_remaining_v1/failure_analysis.md). The original S03 incident remains unknown.

P02 produced a valid two-stop plan with route evidence and passed independent grading. R02 created a draft and met the independent task checks, but validation reported unfilled planning needs. It did not reconcile four model notes before the 12-call limit. Full planning success was 1/2 for the continuation, compared with 0/2 for the same cases in Pilot 05 Treatment.

The runs used 20 main attempts, 15 frozen requests and 19.381 seconds of summed Runtime latency. No summary, live provider or judge calls occurred. Reported usage was 174,027 input tokens, including 117,248 cache hits and 56,779 cache misses, and 2,897 output tokens. Estimated model cost was $0.010607–$0.021214. Billing was not independently verified. The API returned model name `deepseek-flash` and fingerprint `73542ed2c8053d571c85d712aa4ac397`.

Both cases had zero false completions and false infeasibilities. The single-trial comparison provides diagnostic evidence only. No Runtime changes, repeat runs, live evaluation or deployment were performed.

## PA-05 Pilot closeout and next-stage gate

Architect accepted the Pilot 04–06 engineering work at reviewed HEAD `011df515d934f6d1bab9c486fcc5512a255381f8` on [Draft PR #136](https://github.com/shnnzdx/Cadensy/pull/136). The [push CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169759867) passed all six checks. The separate [PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169770079) had five completed checks and backend regression in progress at this review. PR #136 remains open and unmerged, pending Owner action.

Pilot 06 continuation recorded 1/2 full planning success and 2/2 successful drafts. For the same P02/R02 cases, malformed tool calls changed from 2 to 0, main attempts from 22 to 20, and summed Runtime latency from 23.538 s to 19.381 s. False completion was zero. S03 remains unknown. These single trials do not establish statistical significance or the causal contribution of any one mechanism.

Start Holdout and Live readiness work from the latest Main after the Owner merges #136. The three historical holdouts are a limited generalization check. No paid Holdout or Live run has been authorized for that next stage.

## PA-05 — Holdout and Live readiness

PR [#136](https://github.com/shnnzdx/Cadensy/pull/136) merged as `1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22`. Its final head `66c09f409995f164078dc337bc40b5c288727ade` passed [PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/50173318306). [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50173393792) passed on the merge commit. Architect acceptance covers the Pilot 04–06 engineering work. Pilot 06 continuation was 1/2 full plans and 2/2 drafts, with S03 unknown.

### Pilot 07 dry run

From `backend/`, run `python -m evals.planner.pa05_holdout` for the paid-call-disabled plan. It selects H01, H02 and H03 once each with DeepSeek Flash, disabled thinking, temperature 0.2, 32K context, 2048 output tokens and a 120-second deadline. The caps are 36 main attempts, 9 summary attempts and 72 frozen requests, with zero live or judge calls. Configuration fingerprint `c08b6c230f453ad2977471e2ee06f0c6eae851a2fd089eadedcf0ee240353bf8`. Runtime source hash `b449c0ee3fbd7917c8f2d8e114e878025a29497f15a672590cde4a68efc1730c`.

Estimated maximum-attempt model cost is $0.2713–$0.5426 using [published DeepSeek Flash rates](https://api-docs.deepseek.com/quick_start/pricing/) and 100% cache-miss input. This is not a guaranteed billing cap. The requested legacy alias is served as V4.1 Flash according to the provider.

`python -m evals.planner.pa05_holdout --check-reachability` runs scripted models with product-equivalent frozen providers and no external calls. H01 produced a draft but runtime validation returned `REQUIRED_CONSTRAINT_REVIEW` and full planning success was false. The independent hard-constraint checks reported budget and dietary satisfaction. H02 and H03 passed. This checks the frozen setup and does not establish real-model generalization. The historical dates and oracle remain unchanged, including H01 and H02 dates in the past. H04 is outside this pilot.

### L01 live dry run

`python -m evals.planner.live_baseline` prints the zero-paid plan. L01 uses a synthetic Chicago trip for December 22–23, 2026, with a USD 180 per-person ceiling. The two named activity requirements and their price and opening-hour requirements are passed as caller-owned structured goals. The dates are near-term and expire after the start date. Holiday schedules, prices and route applicability still require independent verification for the actual dates.

The isolated `run_live_evaluation` entry point requires separate Owner authorization and a new output directory. It uses in-memory trip facts, the existing Planner, DeepSeek Search/Fetch and Geoapify Places/Routing. It has no database or Legacy fallback. Limits are 12 main attempts, 3 summary attempts, 6 combined place requests, 8 routes, 6 searches and 4 fetches, with zero SDK and research retries. The dry-run fingerprint is `459eeceadb7998cac27d7f3f514cc7f535a56cbb00f28731ca75119f521ffb71`.

The runner checkpoints the safe result and trace before assembling the report. An interrupted run preserves available partial events when possible. The report remains `REVIEW_PENDING` until a person independently checks dated sources. `FactReview` and `evaluate_live_reviews` retain unverified status for missing or ambiguous evidence. Review each scheduled activity, applicable route and required goal. Runtime validation alone cannot establish live factual accuracy. Model cost estimates require complete reported token usage. Provider billing remains unknown until verified.

### Verification and limits

The focused PA-05 suite passed 49 tests, including the live wrapper through the real Runtime with frozen dependencies and injected failure with a redacted partial checkpoint. `pip check` passed. External network calls were blocked in the new tests. No paid Holdout or Live evaluation was run. The existing historical evaluations and incident reports remain unchanged. Await separate Owner authorization for real execution.

## PA-05 — Holdout and Live final preflight

### H01 blocked in the frozen environment

The zero-paid [diagnostic](../../../backend/evals/planner/pa05_h01_diagnosis.py) runs the real Runtime with a scripted model and product-equivalent frozen providers. Run `python -m evals.planner.pa05_h01_diagnosis` from `backend/` to inspect the observed chain. The diagnostic observes existing calls without injecting Oracle values.

- The frozen environment contains one directed Osaka Castle → Paprika route, approximated transit, 1,200 seconds, with a fixture fare of JPY 240.
- `FrozenRoutingProvider` returns supported distance and duration in `RouteEvidence`. That contract has no fare field. The generated `PlannedLeg` has no estimated cost.
- `ground_transport_cost_for_leg` consequently returns UNKNOWN. The actual aggregation has JPY 2,800 as its known lower bound, no reliable upper bound and one unknown cost. Internal budget validation returns `insufficient_data`, and the shared finding is `REQUIRED_CONSTRAINT_REVIEW`. Dietary validation passes.
- The independent historical Grader reads the Oracle route fare and reports JPY 3,040 and budget satisfaction. This is a difference in evidence available to the two evaluators. The route interface also lacks a reliable fare bound, so a runtime budget defect is not established by this case. No Runtime, Dataset, Oracle or Grader changes were made.

H01 is BLOCKED for the current frozen product-equivalent experiment and excluded from the executable denominator. Its previous result remains preserved. The final planned cases are H02 and H03, one trial each. Their earlier scripted reachability evidence does not establish live-model success. No paid Holdout was run.

### Dry runs and budget

Run `python -m evals.planner.pa05_preflight` from `backend/` for both plans and the independent review checklist. The Holdout fingerprint is `b1aa3f87fa2f543ee981e6750a81488349f9ee3b12eea7528fdbe68ac3b89692`. It permits 24 main and 6 summary attempts, 48 frozen research requests, 120 seconds per case, and zero live provider or judge calls. At 32K input and 2,048 output tokens per attempt with cache misses, the estimated model cost is USD 0.1809–0.3617. Suggested separate Owner authorization is USD 0.50.

L01 retains fingerprint `459eeceadb7998cac27d7f3f514cc7f535a56cbb00f28731ca75119f521ffb71`. It permits 12 main and 3 summary attempts, 6 searches, 4 fetches, 6 combined place operations and 8 routes. The model estimate is USD 0.090432–0.180864 at maximum attempts with cache misses. Standalone DeepSeek Search and Fetch are USD 0.0045 and 0.003 respectively at the request limits. The combined estimate is USD 0.097932–0.188364 before Geoapify. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) lists peak and off-peak rates and currently serves the legacy Flash alias as V4.1 Flash.

[Geoapify pricing](https://www.geoapify.com/pricing/) is credit-based. [Places](https://apidocs.geoapify.com/docs/places/places/), [details](https://apidocs.geoapify.com/docs/place-details/) and [routing](https://apidocs.geoapify.com/docs/routing/routing/) costs vary by results and features. A place search may also issue a geocoding HTTP request. Simple local requests illustrate roughly 14–26 credits, including up to six geocodes and up to 30 results per search. Actual account quota, credit consumption and USD billing remain unknown. Suggested L01 authorization is USD 0.50 conditional on available existing Geoapify quota and account limits. Neither suggestion is a guaranteed provider spending cap.

### L01 independent official-source review

Checked 2026-12-17 for Chicago, December 22–23, 2026. This reviewer-only information is never passed to the Agent or used to alter its goals.

- [Art Institute admissions](https://sales.artic.edu/Admissions) lists Tuesday closed and Wednesday 11:00–17:00 for public viewing, with 10:00–11:00 reserved for members on open days. The [museum shop](https://shop.artic.edu/pages/store-information) identifies the Michigan Avenue entrance at 111 S Michigan Avenue. Schedule feasibility is conditional on the Wednesday date and confirmation of exceptions and ticket availability. The official ticket page did not expose a reliable date-specific adult price in this review.
- [Chicago Architecture Center](https://www.architecture.org/visit-the-center/) identifies the exhibition center at 111 E Wacker Drive, distinct from the Marquette Hub and cruise dock. Its regular Tuesday and Wednesday hours are 10:00–17:00, with last entry one hour before closing. The published holiday closure list does not name December 22–23. Listed adult center admission is USD 15, with separate eligibility and tour inclusion rules. Date-specific availability remains subject to confirmation.
- [CTA fares](https://www.transitchicago.com/fares/) provide published fare and transfer rules. No directed journey, departure time, actual fare or final USD 180 per-person total has been verified. Verify the actual itinerary independently before declaring success.

The [review checklist](../../../backend/evals/planner/pa05_preflight.py) covers exact identity and branch, local scheduled duration and last entry, holiday exceptions, adult and residency pricing, directed routes and transfers, fare bounds, total budget, both required goals and source conflicts. Missing evidence stays unverified. The existing isolated runner, checkpoint and separate authorization gate remain in place. Dates expire after the trip start; review again before execution.

### Verification

All seven PA-05 test files passed, 51 tests. `pip check` passed. The tests include the real scripted Runtime H01 diagnosis and the live wrapper with frozen dependencies. No paid model, Search/Fetch or Geoapify calls were made. Historical reports and fixtures remain unchanged. Await Architect review and separate Owner authorization for either experiment.

## PA-05 — Pilot 07 controlled Holdout results

Owner authorized one H02 and one H03 trial with a USD 0.50 budget. The [Pilot 07 report](../../../backend/evals/reports/pa05_pilot07_holdout_v1/) binds clean evaluation SHA `29af560e0250e6172014fdc60ca89acf1ae6c0ec`, configuration fingerprint `b1aa3f87fa2f543ee981e6750a81488349f9ee3b12eea7528fdbe68ac3b89692` and Runtime hash `b449c0ee3fbd7917c8f2d8e114e878025a29497f15a672590cde4a68efc1730c`.

H02 and H03 each passed full planning and final validation. Successful and valid drafts were 2/2. False completion and false infeasibility were zero. H01 remained BLOCKED and was not run. The executable denominator is two. L01 was not run.

The run used 17 main attempts, no summaries and 12 frozen requests. Summed Runtime latency was 17.922 s. Reported tokens imply USD 0.009185–0.018371 at published off-peak and peak rates. Actual billing is unknown. The API returned `deepseek-flash` and system fingerprint `73542ed2c8053d571c85d712aa4ac397`. No live provider or judge calls occurred.

The [case analysis](../../../backend/evals/reports/pa05_pilot07_holdout_v1/failure_analysis.md) records task fulfillment, tool integrity, the H03 initial validation and reconciliation, and limitations. These single frozen-provider trials do not establish live quality or statistical significance. No Runtime, Dataset, Oracle or Grader changes were made. Await Architect review.

## PA-05 — L01 Geoapify key configuration

The isolated L01 composition accepts `GEOAPIFY_API_KEY0` for Places, Place Details and Geocoding, and `GEOAPIFY_API_KEY1` for Routing. Both are protected in checkpoint redaction. The legacy shared `GEOAPIFY_API_KEY` remains supported when neither numbered key is set. A partial numbered pair fails closed.

The zero-paid preflight found both keys and the DeepSeek key present. The reviewed Runtime hash and L01 configuration fingerprint match. The approved model alias was selected in the process environment for the check. Travel dates remain valid on 2026-12-17. No provider call was made.

[Geoapify project settings](https://myprojects.geoapify.com/help/projects/) govern quota and billing. Keys may share a project quota, and distinct keys do not establish available credits. Account usage remains unverified. L01 execution is on hold until the Owner confirms available quota and billing limits.

## PA-05 — L01 Chicago live evaluation

The Owner directed one L01 run after the Free plan was confirmed. Remaining Geoapify credits were not independently verified. The evaluation ran once at clean SHA `4aa89942eb3c5fff864fda54c1c412da2bed0ec7` with the reviewed Runtime hash and L01 fingerprint. No paid probe or additional trial was performed.

The [live report](../../../backend/evals/reports/pa05_live_l01_chicago_v1/) records an incomplete Runtime outcome with no draft. Final validation reported MISSING_DRAFT. Independent review could not certify factual accuracy or the USD 180 ceiling. Two-day completeness failed and no usable travel plan was delivered. [Case analysis](../../../backend/evals/reports/pa05_live_l01_chicago_v1/failure_analysis.md) includes official source checks, observed provider issues and evidence limits.

The run took 77.519 s, used 12 main attempts and no summaries, and recorded six place queries, zero routes, two searches and one fetch. Model cost is estimated at USD 0.006291–0.012583 from reported tokens. Provider billing remains unknown. The trace confirms a place timeout, empty results, a web-only unlocated candidate and a fetch timeout. Their individual causal contributions are unproven. L02 and L03 remain unexecuted. Await Architect review.

## PA-05 — L01 live retest

The Owner authorized one additional L01 run with a USD 0.50 budget. The isolated evaluation uses KEY1 for places and geocoding, KEY2 for routing, and KEY0 as a bounded fallback after authentication or rate-limit errors. All keys are included in redaction. No secrets are stored in the repository.

The [v2 report](../../../backend/evals/reports/pa05_live_l01_chicago_v2/) binds clean code SHA `7852ca60a089da4ec82ba2bb930699c9de6c3b81`. Runtime remained incomplete with no draft after 79.403 seconds. It used 12 main attempts and no summaries. Six place operations, one search and one fetch were recorded. No route or key fallback occurred, so KEY2 availability was not verified. Estimated model cost was USD 0.005792–0.011584. Actual billing and remaining quota are unknown. The [case review](../../../backend/evals/reports/pa05_live_l01_chicago_v2/failure_analysis.md) preserves the limitations. No further run occurred.

## PA-05 — Research pipeline closeout

Full L01 evaluation is paused. The original [v1](../../../backend/evals/reports/pa05_live_l01_chicago_v1/) and [v2](../../../backend/evals/reports/pa05_live_l01_chicago_v2/) reports remain unchanged. No live calls were made for this closeout.

### Confirmed code paths and historical evidence

- The L01 request supplied six structured checks for two locations and their hours and adult prices. Its goal omitted the names. The model received the redacted goal and a brief, while the checks stayed server-side. The previous brief also registered unique member interests as private, which can redact words inside a public place name. The historical trace does not retain the full model prompt. This finding follows from the reviewed code path.
- V1 and v2 show broad searches returning 30 candidates, named searches returning empty, and a web-only unlocated candidate. The candidate lookup skipped external lookup whenever any workspace place existed. The Places adapter defaulted to tourism.sights without an explicit category. This is a plausible contributor to empty named searches. The historical records cannot establish the provider's underlying data or the exact reason for each empty response.
- Both traces show a Places timeout and a Fetch timeout. Historical counters are logical operations. Exact HTTP counts, timings and individual provider billing are unknown. No routing was requested. The original diagnostics could label a timeout as category mismatch.

### Changes and deterministic evidence

Public requirements are explicitly opted in by the caller and remain the same six completion checks. The projection protects identifiers, credentials and private constraint values. Exact public names can be searched only as complete authorized names. The runtime still guards arbitrary research queries. Sync and async tests capture the actual model message and verify the checks are not duplicated.

Candidate lookup now checks for the named entity rather than the existence of any cached place. Exact lookup preserves the full name and searches documented POI categories within the destination boundary. Resolution requires a verified geographic record, a matching name or local alias, valid coordinates for navigation, and compatible address evidence when provided. Ambiguous or unlocated candidates remain unresolved. This search cannot guarantee complete OSM coverage or exact identity for every branch.

Opt-in HTTP diagnostics record stage, status, outcome and elapsed time without URLs, query text, headers or bodies. They distinguish geocoding, places, details, routing, search and fetch. Router diagnostics distinguish provider errors from local category filtering. Future authorized live runs can save the HTTP records; historical traces cannot be retroactively reconstructed.

The [focused tests](../../../backend/tests/test_pa05_research_pipeline.py) use Mock Transport and scripted runtime boundaries. The Planner and PA-05 suite excluding PostgreSQL tests passed 223 tests. pip check passed. The PostgreSQL test could not authenticate with the available local credentials and remains unverified. No paid calls, full live run, model changes or budget increases occurred.

### Proposed minimal live probe, awaiting separate Owner authorization

Use public L01 place names only, without model inference or reference answers. Make at most two city geocodes and two named Places requests with limit 20, one Details request for a returned ID, and one two-point short-distance Routing request only if both coordinates are verified. Stop on authentication or rate-limit errors without key rotation or retries. Allow one Search and one Fetch on a public result URL if available. Maximum eight HTTP requests and zero model calls. Skip dependent steps when evidence is absent.

At [Geoapify published rates](https://www.geoapify.com/pricing-details/), the simple path is approximately 6 credits before any additional detail features or long-route charges. Actual credits and account balance are unknown. At [DeepSeek published rates](https://api-docs.deepseek.com/quick_start/pricing/), Search and Fetch together cost up to USD 0.0015 for two successful standalone requests. No dollar conversion for Geoapify credits is assumed. Confirm actual account limits before any probe.

Acceptance requires per-stage status and latency, verified name/address and coordinates or an explicit unresolved result, directional route evidence if available, and separate search/fetch outcomes. A successful probe would establish provider-path behavior for those requests only. It would not establish end-to-end planning success. Await Architect review and separate Owner authorization.

## PA-05 — Minimal provider probe preflight

The [preflight evidence](../../../backend/evals/reports/pa05_provider_probe_preflight_v1/) records a public fact-query false positive in the privacy filter. The exact public place-name guard passed, and a synthetic private query was blocked. Geoapify quota could not be verified through authenticated project statistics. All live stages remain NOT_RUN, with zero HTTP requests and zero LLM calls. The Owner's quota condition remains unmet. No Runtime changes or full L01 execution occurred.

## PA-05 — Minimal live provider probe result

The [single authorized probe](../../../backend/evals/reports/pa05_provider_probe_live_v1/analysis.md) made six HTTP requests and no LLM calls. Both geocodes returned 200. Both named Places requests timed out after approximately 12 seconds. Details did not run and routing was blocked, so KEY2 was not verified. Search and Fetch passed for the tested public source. The public fact-query filter finding remains open. No runtime changes or full L01 run occurred.

## PA-05 — Provider Probe V2

The [authorized V2 probe](../../../backend/evals/reports/pa05_provider_probe_v2/analysis.md) made four HTTP requests and no LLM calls. Both forward geocodes matched the requested public entities, single-category Places discovery returned five features, and KEY2 returned a valid route. The original named Places timeout remains OPEN because V2 used a different request shape.

Opt-in HTTP diagnostics now distinguish the four timeout types and record sanitized request structure. Public fact queries use exact templates derived from caller-approved public requirements. The [zero-paid checks](../../../backend/evals/reports/pa05_provider_probe_v2/zero_paid.json) and 55 targeted tests passed. Timeout thresholds and provider responsibilities remain unchanged.

## PA-05B offline follow-up

The [exact entity resolution record](PA-05B_EXACT_ENTITY_RESOLUTION.md) documents the opt-in implementation and zero-paid verification. Earlier evaluation reports remain unchanged.

## PA-05D.1 — Planning reliability and research control

The [offline investigation](../../../backend/evals/reports/pa05d1_offline_v1/analysis.md) reconstructs the budget mechanism with synthetic responses. Historical arguments and individual rejection causes remain unavailable. The [task record](../../../application_docs/tasks/planner-pa05d1/README.md) describes the opt-in runtime, comparison and verification. No real provider or model calls were made.
