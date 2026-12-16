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
An unverified walking leg cannot establish a hard budget.

## Evidence

- [Closeout offline evaluation](../../backend/evals/reports/pa03c_closeout_offline_v1/summary.json)
  binds code SHA `37d17426af9eed9de10d9f3fbbdf6888d950e56d`.
- [Group evaluation](../../backend/evals/reports/pa03c_group_closeout_v2/summary.json)
  records the scripted provider trace, fixed pace cases and equal-budget comparison.
- The group-disabled comparison is a current-engine ablation. Both modes achieved
  minimum exact coverage of 1.0 in the competition case. No fairness improvement was observed.
- The fixed pace cases have 120 activity minutes and 10 or 60 travel minutes.
  Rest opportunities are 530 and 480 minutes. Missing routes leave rest unknown.

The original 16-case evaluation and all historical reports remain preserved. The
closeout run passed 10 of 16 cases versus 12 of 16 in v5. S01 and P01 changed
from completed to incomplete because required budget cost cannot be established
with unverified transport legs. The stricter validator retains unknown costs.
Other incomplete cases remain recorded in the new report. No dataset or grader
was changed. The synthetic coverage metric does not measure member satisfaction.
