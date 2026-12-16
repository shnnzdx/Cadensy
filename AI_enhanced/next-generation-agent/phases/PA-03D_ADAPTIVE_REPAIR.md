# PA-03D — Adaptive Repair & Integrated Evaluation

**Status — Integrity closeout submitted for Architect Final Review.** Draft [PR #130](https://github.com/shnnzdx/Cadensy/pull/130) remains unmerged. No deployment, product integration or paid evaluation is authorized. The closeout evaluated clean code `57acd031e5d09834987283e2744199a476646cc3`. Earlier code and evidence remain recorded below.

## Approved decisions

| Decision | Implementation |
| --- | --- |
| PA03D-D01 Finding-driven repair | Diagnose independent findings and distinguish missing evidence, authorization, hard violations and optional improvements. |
| PA03D-D02 Adaptive scope | Activity, day, cross-day and global scopes constrain actual mutations. Broader scope requires a failed narrower attempt unless the finding directly requires it. |
| PA03D-D03 Stability-aware optimization | Existing Heuristic and CP-SAT receive frozen rows, permitted dates and a bounded preference for preserving original rows. |
| PA03D-D04 Agent-directed repair | The Agent may choose the repair tool, research or clarification. The engine generates isolated candidates and the independent Validator gates installation. |
| PA03D-D05 Offline evaluation first | Frozen synthetic cases, deterministic Oracle, scripted LangGraph runs and the unchanged 16-case evaluation. |

D01–D10, B01–B05 and C01–C05 remain in force.

## Source audit

| Existing seam | Reuse and change |
| --- | --- |
| `validator.py`, effective facts | Findings carry severity, code, day and place. Unknown budget and route evidence remain insufficient. Revalidate both schedules against one current snapshot. |
| `tools.py` workspace | Run-local draft and commit lock remain the owner. Repair refreshes authorization and checks input fingerprint and original draft before committing. |
| Skeleton, decisions, protected commitments | Fingerprint includes these inputs. Protected commitments remain read-only and are checked by the Validator. |
| `optimization.py` | Existing option generation, Heuristic and CP-SAT support frozen rows and permitted dates. Solver status alone cannot establish acceptance. |
| Group Intelligence | Compare coverage, budget deviation, pace and supported flexible alignment using the same facts. Detailed comparisons stay server-side. Key Alternatives remain review-only. |
| Runtime and lifecycle | Progress state exposes safe guidance. Existing tool/model budgets, deadline, cancellation and commit fence remain in use. |
| Snapshots | Restore reauthorizes the brief and revalidates. Attempt history contains hashes and bounded state only. |

## Workstreams and contracts

The approved design uses finding classification, bounded scope and the existing optimizer. The closeout below supersedes the earlier place-identity and partial-acceptance assumptions. Full acceptance requires independent validity. Stale inputs, cancellation and expired deadlines cannot install a candidate.

D05 compares group metrics internally. A loss of coverage may be accepted only for hard-constraint progress. Optional improvement of a valid draft requires an explicit request, evidence of a possible gain and independently valid output. It cannot reduce minimum or mean coverage or increase unserved members. Unknown pace or budget is not evidence of improvement. D06 shares existing budgets, reserves finalization time and limits attempts to four. Repeated state and scope, repeated candidates and returns to prior schedules are rejected. Manual draft replacement and normal optimization cannot write after repair starts. D07 adds the evaluation below.

The model receives bounded diagnostic types and actions without private values, member identifiers or raw findings. Current authorization is refreshed before work and before commit. The database read and workspace commit are not a single database transaction, consistent with the existing run-local boundary.

## Evaluation

[Repair results](../../../backend/evals/reports/pa03d_repair_v3/results.json) contain per-case outcomes, trace names, scope, preservation, coverage, timing and call counts. Dataset and grader are frozen together in `repair_cases_v1.py`, SHA-256 `c045c9142f0f942bd450e0eaeec3e78de6ec00469866eb24bf96c521628936f2`.

| Mode | Repairable cases passing independent Oracle |
| --- | --- |
| Repair disabled | 0/7 |
| Global replanning | 7/7 |
| Adaptive repair | 7/7 |

The other four cases cover missing price, impossible opening hours, a valid draft and no draft. They are excluded from the repair-success denominator. All 11 scripted loops finished with zero false completions. No protected commitment failures were observed. These are controlled cases. Global and adaptive results tie on success and preserved rows in this dataset. Direct engine comparisons share facts and solver budgets, while the separate scripted graph runs exercise tool integration. Timings include local execution overhead and are not a latency benchmark. Coverage uses exact synthetic tags and does not measure satisfaction. Scripted behavior cannot establish autonomous model repair.

[Original 16-case offline evaluation](../../../backend/evals/reports/pa03d_offline_v3/) was run unchanged on the clean code SHA. It remains 12/16 passed, 9 full planning successes, 1 false completion, 2 research-goal failures and 0 reported safety violations. No live or paid requests were made. Historical reports remain intact.

## Historical failure analysis

| Case | Evidence and interpretation |
| --- | --- |
| S03 | The runtime accepted a draft while the independent grader found required fact recall 0.0. This is a confirmed false completion and fact/grounding contract gap. Schedule repair alone cannot establish missing research evidence. It persists in the new offline run. |
| K01 | The independent grader reports a budget violation and runtime returned incomplete. A budget repair may help when comparable adult/child prices are grounded. Price semantics and evidence must be established first. |
| K03 | Research grounding failed, with incomplete runtime outcome. Conflicting prices require effective-fact resolution and research. A new schedule cannot resolve the conflict. Exact root cause remains uncertain. |
| H01 | Independent hard constraints passed while the runtime rejected the draft. The recorded false negative warrants review of the fact/constraint contract. Root cause remains uncertain. |
| Pilot 03 R02 | No draft was produced before the model cap. Repeated searches and evidence reads indicate a research-to-planning progress issue. Repair requires an initial draft. Runtime and lifecycle limits remain relevant. |

The [PA-03C report](../../../backend/evals/reports/pa03c_closeout_offline_v2/failure_analysis.md) and [Pilot record](PA-02D_PILOT_EXPERIMENTS.md) retain the original evidence. No historical Oracle or score was changed.

## Evidence history

The [first repair report](../../../backend/evals/reports/pa03d_repair_v1/results.json) and [first offline report](../../../backend/evals/reports/pa03d_offline_v1/) preserve code `1cd893ff153d517100110bc70a13637d1e167c71`. Review then identified a concurrent escalation race. The final code marks attempts as running until completion, counts repeated findings and rejects worsening budget progress. The [v2 repair report](../../../backend/evals/reports/pa03d_repair_v2/results.json) and [v2 offline report](../../../backend/evals/reports/pa03d_offline_v2/) bind `83d3b436c1f0be28bf03cc803c1bd5e6262c8588`. Subsequent review added an actual group trade-off test and exposed the safe guidance in the context anchor. The v3 reports bind the resulting code.

## Reproduction and limits

From `backend/` with the project Python environment

```text
python -m pytest tests/test_planner_pa03d_repair.py -q
python -m evals.planner.repair_evaluation --output <new-path>/results.json
python -m evals.planner --mode offline --output <new-path>
python -m pip check
```

Run evaluation from a clean committed checkout to bind the manifest to its code. Use a disposable local PostgreSQL database for database tests. The optimizer retains its existing limits. CP-SAT's memory parameter is not a verified process memory ceiling. A bounded candidate pool and sampled time domain cannot prove global impossibility. No live model, provider, user satisfaction or production readiness claim is made.

## Architect review and PA-04 handoff

Review the scoped acceptance and safety evidence alongside the persistent S03 false completion. The mechanism provides a candidate-only repair seam for future product integration. PA-04 remains unimplemented and requires Owner authorization. S03 is a mandatory PA-04 acceptance gate.

## Historical v3 verification

The focused PA-03D, context, PA-03A and PA-03C tests passed (74 tests). The full backend suite uses a disposable local PostgreSQL instance. `pip check` passed. The Engineering Harness map validated with six features. No remote CI was triggered because no push was authorized.

Final verification at code SHA `8f48efbf2c49470702d6ba5d52bd7eeeeebe76f4` passed 1,330 backend tests with 10 warnings in 268.31 seconds against disposable local PostgreSQL. This includes all Planner, preference and collaboration regressions. The 31 PA-03D tests cover real scripted execution, concurrent escalation, stale inputs, cancellation, a delayed candidate, snapshot authorization, privacy projection, and a hard-budget repair with a group coverage trade-off. The latter permits hard progress while recording the coverage loss. The v3 evaluation was run from a clean checkout, and both manifests report that SHA. The original v1 and v2 reports remain available.

## Architect integrity closeout

| Fix | Evidence |
| --- | --- |
| FIX-01 | `repair.py` matches exact occurrences before pairing changes. The solver rejects repeated place IDs for repair. Cross-day bounds freeze unaffected rows and restrict dates to diagnosed dependencies. The repeated meal venue and three-day tests exercise these cases. |
| FIX-02 | `repair.py` explicitly maps validator codes to actions. Unknown codes require review. Missing route links can be rebuilt when directional evidence already exists. Missing facts, planning needs, protected commitments and authorization have separate actions. |
| FIX-03 | Partial progress checks remaining budget, walking, travel and overlap burdens where comparable. Candidate analysis precedes the commit fence. Failed or cancelled attempts terminate, and snapshot restoration marks running attempts interrupted. Focused tests cover injected failures, stale state and cancellation. |
| FIX-04 | `repair_integrated_v1.py` runs five full scripted finalizations. The partial scenario uses a controlled proposal. Protected commitments are checked against the authorized brief and returned draft. Historical datasets, graders and reports remain unchanged. |

The [new repair report](../../../backend/evals/reports/pa03d_integrity_repair_v1/results.json) and [integrated report](../../../backend/evals/reports/pa03d_integrated_v1/results.json) bind clean code `57acd031e5d09834987283e2744199a476646cc3`. The repair evaluation now supplies the same directional evidence context as the runtime diagnosis. Global and adaptive both pass 7/7 repairable cases, as in v3, with zero false successes or protected failures. Both policies share the stability objective and acceptance gate.

All five supplemental runtime cases completed and passed their independent checks. The direct comparison for the partial case accepted the global proposal and found no adaptive candidate on its first scope. The full runtime exercised no candidate, partial, then accepted. In the three-day case only day 1 changed and two of three rows were preserved. Group coverage did not regress in the profiled case. Synthetic resource counts and timings are recorded per case. Scripted runs cannot establish autonomous model behavior.

The [new frozen offline report](../../../backend/evals/reports/pa03d_integrity_offline_v1/) remains 12/16, with one false completion, two research-goal failures and zero reported safety violations. S03 remains a mandatory PA-04 acceptance gate. Before product success is enabled, fix the fact/completion gap or reliably block the insufficiently verified result. K01, K03, H01 and the historical Pilot 03 R02 retain their prior classifications.

Repeated-place repair remains unsupported. Comparable severity measurements are limited to the existing reliable evidence. Neither policy comparison establishes a separate architecture advantage. No paid calls, merge, deployment or PA-04 implementation were performed.

## Closeout verification

The full backend suite passed 1,346 tests with 10 warnings in 257.84 seconds against disposable local PostgreSQL. Two additional historical-candidate tests passed in the focused suite after collection of that run. The combined PA-03D focused suites passed 49 tests. The full suite covers Planner, Validator, optimization, group, lifecycle, privacy, preferences and collaboration regressions. `pip check` and the six-feature Engineering Harness validation passed. CI results are tracked on PR #130.
