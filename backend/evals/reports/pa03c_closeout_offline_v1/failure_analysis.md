# Planner Agent Evaluation Failure Analysis

- **Mode:** `offline`
- **Effective Models:** `['eval_scripted_offline']`
- **Effective Providers:** `['frozen_synthetic']`
- **Dataset:** `planner_agent_v1.0`
- **Git SHA:** `37d17426af9eed9de10d9f3fbbdf6888d950e56d`

## Non-Passing Cases

- **S01_kyoto_quiet_temples** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planning requires further review.
- **S03_chicago_crosscheck_sources** (`A_progressive_current`, status=`failed`, layer=`validation`, confidence=`confirmed_from_trace`): Runtime Validator accepted draft that Independent Oracle Grader rejected.
- **K01_tokyo_adult_vs_child_free** (`A_progressive_current`, status=`failed`, layer=`planning_reasoning`, confidence=`suspected`): Violated hard constraint(s): ['budget_ceiling'].
- **K03_chicago_conflicting_prices** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planning requires further review.
- **P01_kyoto_multiday_feasible** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planning requires further review.
- **H01_osaka_multiday_dietary** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planning requires further review.
