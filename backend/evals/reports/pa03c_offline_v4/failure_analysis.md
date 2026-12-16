# Planner Agent Evaluation Failure Analysis

- **Mode:** `offline`
- **Effective Models:** `['eval_scripted_offline']`
- **Effective Providers:** `['frozen_synthetic']`
- **Dataset:** `planner_agent_v1.0`
- **Git SHA:** `52b09bfd4a821a646b1ada5816e3db31ee73254e`

## Non-Passing Cases

- **S03_chicago_crosscheck_sources** (`A_progressive_current`, status=`failed`, layer=`validation`, confidence=`confirmed_from_trace`): Runtime Validator accepted draft that Independent Oracle Grader rejected.
- **K01_tokyo_adult_vs_child_free** (`A_progressive_current`, status=`failed`, layer=`planning_reasoning`, confidence=`suspected`): Violated hard constraint(s): ['budget_ceiling'].
- **K03_chicago_conflicting_prices** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planner proposed completion, but independent final validation rejected the candidate draft.
- **H01_osaka_multiday_dietary** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planner proposed completion, but independent final validation rejected the candidate draft.
