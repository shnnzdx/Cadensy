# PA-03C integrity closeout

The approved architecture and decisions remain unchanged. The implementation separates
internal validation from shared results, refreshes authorization for manual and optimized
drafts, and reauthorizes snapshot recovery. Shared results omit private constraint
evaluations and free-form group summaries. Explicitly everyone-visible structured
constraints remain available. Member interests have no sharing setting, so public
research suggestions use a fixed category sequence independent of the missing interest.
The normal research guard and budget still apply.

Group coverage includes protected activity tags. Pace considers verified travel and
remaining time in the planning window. Missing route evidence leaves rest uncertain.
An unverified walking leg cannot establish a hard budget for protected or optimized
transitions. Manually selected, unprotected walking or cycling retains the existing
zero-fare assumption. Route feasibility remains separately evaluated.

## Evidence

- [Closeout offline evaluation](../../../backend/evals/reports/pa03c_closeout_offline_v2/summary.json)
  binds code SHA `389c386801d9aebcb9469bbd1f205ded1c905237`.
- [Group evaluation](../../../backend/evals/reports/pa03c_group_closeout_v3/summary.json)
  records the scripted provider trace, fixed pace cases and equal-budget comparison.
- The group-disabled comparison is a current-engine ablation. Both modes achieved
  minimum exact coverage of 1.0 in the competition case. No fairness improvement was observed.
- The fixed pace cases have 120 activity minutes and 10 or 60 travel minutes.
  Rest opportunities are 530 and 480 minutes. Missing routes leave rest unknown.

The final closeout run passed 12 of 16 cases, matching v5. The earlier
[closeout run](../../../backend/evals/reports/pa03c_closeout_offline_v1/summary.json)
passed 10. S01 and P01 initially became incomplete when unprotected manual
walking fares were treated as unknown. The final implementation retains that
manual fare assumption while keeping protected and optimized transitions strict.
No dataset or grader was changed. The synthetic coverage metric does not measure
member satisfaction.

## Regression evidence

The [CI run](https://github.com/shnnzdx/Cadensy/actions/runs/49852934688)
passed backend, frontend, documentation and both production image proofs.
The local disposable PostgreSQL full suite reported 1298 passed and one
timeout-sensitive solver assertion. That test passed three isolated reruns.
The production image proofs passed. No reliable incremental image size measurement
was available. `pip check` passed.
