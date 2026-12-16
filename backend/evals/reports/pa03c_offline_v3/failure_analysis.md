# Planner Agent Evaluation Failure Analysis

- **Mode:** `offline`
- **Effective Models:** `['eval_scripted_offline']`
- **Effective Providers:** `['frozen_synthetic']`
- **Dataset:** `planner_agent_v1.0`
- **Git SHA:** `c5f7d686b2820394272e3c8cbd94e7a1fa9a3106`

## Non-Passing Cases

- **S03_chicago_crosscheck_sources** (`A_progressive_current`, status=`failed`, layer=`validation`, confidence=`confirmed_from_trace`): Runtime Validator accepted draft that Independent Oracle Grader rejected.
- **K01_tokyo_adult_vs_child_free** (`A_progressive_current`, status=`failed`, layer=`planning_reasoning`, confidence=`suspected`): Violated hard constraint(s): ['budget_ceiling'].
- **K03_chicago_conflicting_prices** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planner proposed completion, but independent final validation rejected the candidate draft.
- **H01_osaka_multiday_dietary** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planner proposed completion, but independent final validation rejected the candidate draft.
