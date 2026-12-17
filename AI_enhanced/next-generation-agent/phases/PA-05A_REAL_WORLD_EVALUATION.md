# PA-05A — Real-world Evaluation Baseline

## Status and decisions

Preparation complete locally. No paid model calls or live provider calls were made. Pilot 04 and any live experiment require separate Owner authorization. No production activation, deployment, Legacy deletion or Planner intelligence changes were made.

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

## Verification and next experiment

Focused evaluation tests and relevant PA-02D regressions passed 27 tests. `pip check` passed and Harness validation passed for 7 features. The existing focused test suite includes a scripted offline evaluation in memory. No frozen report was overwritten. No live or paid experiment ran.

After Owner authorization, run one Pilot 04 with the shared configuration and record observed model metadata, independent grades, trace, usage and cost uncertainty. Compare case-level behavior with Pilot 03 while accounting for changed code, deadline, context and grader. Stop before Live evaluation until independent fact review is ready.

## Engineering decisions

DeepSeek is the existing product choice, reducing confounding and cost of comparison. Offline and Controlled isolate deterministic regressions and model behavior. Live adds changing external facts and needs independent verification. Frozen Oracles remain hidden from the Agent and graders remain independent of runtime validation. Trace boundaries distinguish evidence acquisition, planning and validation failures. Quality and constraint satisfaction come first, with latency and estimated cost reported alongside outcomes.
