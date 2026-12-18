# Planner evaluation evidence index

[Archive index](README.md) · [Evaluation source](../../backend/evals/) · [Previous optimization evidence](../archive/README.md)

Keep original manifests, summaries, failure analyses, cases and traces immutable. Do not copy raw traces or local secrets into documentation.

| Evidence | Location |
| --- | --- |
| PA-01–02C regression | [PA-01](phases/PA-01_FOUNDATION.md), [PA-02A](phases/PA-02A_AGENTIC_SEARCH.md), [PA-02B](phases/PA-02B_FACTS_AND_ROUTING.md), [PA-02C](phases/PA-02C_CONTEXT_AND_LIFECYCLE.md) |
| PA-02D evaluation and controlled pilots | [Harness](phases/PA-02D_EVALUATION_HARNESS.md) · [Pilots](phases/PA-02D_PILOT_EXPERIMENTS.md); local raw artifacts not copied |
| PA-03A | [PR #119](https://github.com/shnnzdx/Cadensy/pull/119) · [Phase record](phases/PA-03A_ADAPTIVE_PLANNING.md); 12/16 scripted offline |
| PA-03B | [pa03b_offline_v1](../../backend/evals/reports/pa03b_offline_v1/) · [pa03b_offline_v2](../../backend/evals/reports/pa03b_offline_v2/) · [pa03b_offline_v3](../../backend/evals/reports/pa03b_offline_v3/) · [pa03b_offline_v4](../../backend/evals/reports/pa03b_offline_v4/) · [pa03b_offline_v5](../../backend/evals/reports/pa03b_offline_v5/) · [pa03b_synthetic_v1](../../backend/evals/reports/pa03b_synthetic_v1/) · [pa03b_synthetic_v2](../../backend/evals/reports/pa03b_synthetic_v2/) |
| PA-03C initial | [pa03c_group_v1](../../backend/evals/reports/pa03c_group_v1/) · [pa03c_offline_v1](../../backend/evals/reports/pa03c_offline_v1/) · [pa03c_offline_v2](../../backend/evals/reports/pa03c_offline_v2/) · [pa03c_offline_v3](../../backend/evals/reports/pa03c_offline_v3/) · [pa03c_offline_v4](../../backend/evals/reports/pa03c_offline_v4/) · [pa03c_offline_v5](../../backend/evals/reports/pa03c_offline_v5/) |
| PA-03C closeout | [pa03c_closeout_offline_v1](../../backend/evals/reports/pa03c_closeout_offline_v1/) · [pa03c_closeout_offline_v2](../../backend/evals/reports/pa03c_closeout_offline_v2/) · [pa03c_group_closeout_v2](../../backend/evals/reports/pa03c_group_closeout_v2/) · [pa03c_group_closeout_v3](../../backend/evals/reports/pa03c_group_closeout_v3/) · [Canonical closeout](../../application_docs/tasks/pa03c-integrity-closeout.md) |
| PA-03D local | [Repair cases](../../backend/evals/reports/pa03d_repair_v3/results.json) · [Offline](../../backend/evals/reports/pa03d_offline_v3/) · [Phase record](phases/PA-03D_ADAPTIVE_REPAIR.md) |
| PA-03D integrity | [Repair](../../backend/evals/reports/pa03d_integrity_repair_v1/results.json) · [Integrated runtime](../../backend/evals/reports/pa03d_integrated_v1/results.json) · [Offline](../../backend/evals/reports/pa03d_integrity_offline_v1/) |
| PA-04A local | [Frozen offline](../../backend/evals/reports/pa04a_offline_v1/) · [Contract and comparison](phases/PA-04A_PRODUCT_CONTRACT.md) |

## Unresolved evidence

PA-03D integrity evaluation at clean code SHA `57acd031e5d09834987283e2744199a476646cc3` retains 12/16 offline passes and 7/7 repairable cases for both global and adaptive policies. Five supplemental scripted finalizations passed independent checks. The partial case uses a controlled proposal, and its direct adaptive first attempt found no candidate. Both direct policies share the stability objective and acceptance gate. S03 is a mandatory PA-04 acceptance gate. See the [phase record](phases/PA-03D_ADAPTIVE_REPAIR.md) for limits.

Final offline closeout (code `389c386801d9aebcb9469bbd1f205ded1c905237`): 12/16 passed, 9 full planning successes, one false completion, two research-goal failures, zero reported safety violations, no infrastructure errors. [Failure analysis](../../backend/evals/reports/pa03c_closeout_offline_v2/failure_analysis.md) retains S03 (runtime accepted, Oracle rejected), K01 (budget ceiling), K03 and H01 (further review). Preserve cases and grader versions; 75% scripted pass rate is not live-model accuracy. Group v3 minimum exact coverage 1.0 in all modes. Pilot 01/02/03 are single samples with different graders; live invalid-tool recovery and summarization not observed in Pilot 03. No real-user satisfaction, statistically significant gain or production readiness claim.

PA-04A at code `037af70e47f63614066a4697f8381a7186ca49b6` records 10/16 frozen passes, seven full planning successes and zero false completions. S03 is incomplete with missing required fact evidence. The frozen historical validator false-positive metric still counts it because that metric compares feasibility validation to full independent validity. See the phase record for interpretation.

## PA-04A integrity closeout

The [closeout report](../../backend/evals/reports/pa04a_closeout_offline_v1/) binds clean code `0ea51d751bf96ff8879c03c181ce1b73bd697c65`. It retains 10/16 passes, 7 full planning successes and zero false completions. S03 remains incomplete. The frozen validator metric still counts one disagreement between feasibility and full task validity. S02 and R02 remain incomplete. R02's three-source threshold is an implementation assumption. See the [phase record](phases/PA-04A_PRODUCT_CONTRACT.md) for CI authentication failures and remaining decisions.

## PA-04B local integration

The [frozen offline report](../../backend/evals/reports/pa04b_architect_offline_v1/) binds clean code `c762b91e98732f041e3575d8ef6068e5a9155a6d`. It records 10/16 passes, 7 full planning successes, zero false completions, zero false infeasibilities and no paid calls. The frozen validator false-positive count remains 1. The [phase record](phases/PA-04B_PRODUCT_INTEGRATION.md) separates product integration evidence from scripted model quality.

## PA-04B integrity closeout

The [frozen closeout report](../../backend/evals/reports/pa04b_integrity_closeout_v1/) binds clean code 5470a85c38abede1336c03acdf730d9540679bc1. It records 10/16 passes, 7 full planning successes, zero false completions and false infeasibilities, one validator false positive and zero paid calls. Earlier reports remain unchanged.

## PA-04C local evaluation

The [frozen report](../../backend/evals/reports/pa04c_offline_v1/) binds clean code 3f0b99d718fa82623223547516a4b196abd523ed. It retains 10/16 passes, 7 full planning successes, zero false completions and false infeasibilities, one historical validator false positive and zero paid calls. The [controlled benchmark](../../backend/evals/reports/pa04c_generation_benchmark_v1.json) uses five samples per mode and a synthetic delay. Acknowledgement improved, end-to-end latency did not. Prior reports remain unchanged.


## PA-04C Architect closeout

The [frozen offline report](../../backend/evals/reports/pa04c_architect_closeout_offline_v1/) binds clean code `1d4d82fb814bb07e3d62fca845b5d90127d4edf9`. It retains 10/16 passes, seven full plans, zero false completions and infeasibilities, zero safety violations and one historical validator false positive. No paid calls were made. The [actual dispatcher report](../../backend/evals/reports/pa04c_actual_dispatcher_v1.json) measures a single controlled, deliberately held execution through the running dispatcher. The earlier blocking comparison remains preserved.

## PA-04D controlled product acceptance

The [acceptance report](phases/PA-04D_PRODUCT_ACCEPTANCE.md) records real Chromium, API, PostgreSQL and Runner evidence with scripted intelligence. The historical frozen 10/16 evaluation was not rerun. Planner intelligence, Validator, dataset and grader were unchanged. No live or paid evaluation was performed.

## PA-04D Architect approval

[PR #135](https://github.com/shnnzdx/Cadensy/pull/135) was approved at `d05ae7e94062a52785a3d998854191529973b987`. [Final CI](https://github.com/shnnzdx/Cadensy/actions/runs/50110417213) passed six jobs. The [phase record](phases/PA-04D_PRODUCT_ACCEPTANCE.md) preserves the controlled A–F evidence and limitations. Merge commit `6977435f769df1781776a34e0996b492ed672060` passed [Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50122387504), six jobs.

## PA-05A evaluation preparation

The [baseline record](phases/PA-05A_REAL_WORLD_EVALUATION.md) records Pilot 04's zero-paid dry run, proposed limits, independent live cases and historical failure hypotheses. The subsequent authorized execution is recorded below.

## PA-05A Pilot 04 controlled results

The [authorized run](../../backend/evals/reports/pa05a_pilot04_controlled_v1/) at code `b0320b9c695de51eefcbb0952f0993eb1c25a6d5` produced 0/3 full plans, 36 main attempts, 21 frozen requests and no live or judge calls. Reported-token cost is estimated at $0.021032 off-peak or $0.042064 peak. Cost per successful plan is undefined. See the [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md) for case findings and comparison limits.

## PA-05B/C local preparation

The [historical offline run](../../backend/evals/reports/pa05bc_historical_offline_v1/) at `f309dc681df22b4e759a2868182a5f5f0e19739a` retained 10/16 passes and seven full plans. The [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md) separates the versioned scenario corrections from runtime changes. Pilot 05 has a dry-run plan only.

Pilot 05 comparative evidence preserves [Control](../../backend/evals/reports/pa05bc_pilot05_control_v1/) and [Treatment](../../backend/evals/reports/pa05bc_pilot05_treatment_v1/). Both scored 0/3 full plans. See the [case analysis](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05bc--pilot-05-comparative-evaluation) for limitations and cost estimates.

The [Draft reliability offline report](../../backend/evals/reports/pa05bc_draft_reliability_offline_v1/) binds code af338b539faa7112583a735d8b210ec86644c6e. Pilot 06 remains a dry run.

[Pilot 06 incident record](../../backend/evals/reports/pa05bc_pilot06_controlled_v1/) preserves the interrupted run and unknown metrics. No quality comparison is available.

The [reliability hotfix record](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--evaluation-reliability-hotfix) documents zero-paid fault injection, offline checkpoint replay and the P02/R02-only dry run. The original incident and historical evaluations remain unchanged.

[Pilot 06 continuation](../../backend/evals/reports/pa05bc_pilot06_remaining_v1/) ran P02 and R02 once under the Owner's $0.50 authorization. P02 passed and R02 exhausted its model-call budget with unfilled planning needs. The [case comparison](../../backend/evals/reports/pa05bc_pilot06_remaining_v1/failure_analysis.md) uses only the same two Pilot 05 Treatment cases. S03 remains unknown.

Architect accepted the pilot engineering work at `011df515d934f6d1bab9c486fcc5512a255381f8`. The [push CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169759867) passed. The [PR CI](https://github.com/shnnzdx/Cadensy/actions/runs/50169770079) was still running its backend check at closeout review. See the [phase record](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05-pilot-closeout-and-next-stage-gate) for the scope and merge gate.

[PR #136](https://github.com/shnnzdx/Cadensy/pull/136) merged at `1e5cedebc6fa6ad47a371ddb651d8ac13f8b3e22` with [successful Main CI](https://github.com/shnnzdx/Cadensy/actions/runs/50173393792). [Holdout and Live readiness](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--holdout-and-live-readiness) records the zero-paid dry run, scripted reachability results and L01 review requirements. Paid evaluation remains unauthorized.

## PA-05 — Final preflight evidence

See the [final preflight](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--holdout-and-live-final-preflight) for the H01 observed cost chain, independent Grader distinction, H02/H03 and L01 dry runs, official sources and budget limitations. H01 is excluded as blocked. No paid evaluation was executed.

## PA-05 — Pilot 07 evidence

The [controlled Holdout report](../../backend/evals/reports/pa05_pilot07_holdout_v1/) binds the clean evaluation SHA and retains per-case checkpoints and redacted traces. H02/H03 passed 2/2. [Case analysis](../../backend/evals/reports/pa05_pilot07_holdout_v1/failure_analysis.md) separates the blocked H01 from executed cases and records token-based cost estimates. L01 remains unexecuted.

## PA-05 — L01 live evidence

The [L01 report](../../backend/evals/reports/pa05_live_l01_chicago_v1/) binds clean code `4aa89942eb3c5fff864fda54c1c412da2bed0ec7`. [Independent review](../../backend/evals/reports/pa05_live_l01_chicago_v1/failure_analysis.md) records the incomplete outcome and unknown factual and budget compliance. The checkpoint and redacted trace are preserved.

## PA-05 — L01 live retest evidence

The [v2 report](../../backend/evals/reports/pa05_live_l01_chicago_v2/) binds clean code `7852ca60a089da4ec82ba2bb930699c9de6c3b81`. One authorized retest returned incomplete without a draft. [Independent review](../../backend/evals/reports/pa05_live_l01_chicago_v2/failure_analysis.md) records usage and limitations. The run did not exercise routing or fallback. The v1 report remains unchanged.

## PA-05 — Research pipeline evidence

The [phase closeout](phases/PA-05A_REAL_WORLD_EVALUATION.md#pa-05--research-pipeline-closeout) separates confirmed code defects from historical provider observations. [Mock Transport and runtime tests](../../backend/tests/test_pa05_research_pipeline.py) verify public goal projection, named lookup, provider diagnostics and privacy boundaries. Historical L01 reports remain unchanged. No real provider probe was executed.
