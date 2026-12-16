# Planner Agent Evaluation Failure Analysis

- **Mode:** `offline`
- **Effective Models:** `['eval_scripted_offline']`
- **Effective Providers:** `['frozen_synthetic']`
- **Dataset:** `planner_agent_v1.0`
- **Git SHA:** `a2c6845d9214c359c154ada1b0a90cb58fe17e73`

## Non-Passing Cases

- **S02_tokyo_niche_ramen_entity** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planning requires further review.
- **S03_chicago_crosscheck_sources** (`A_progressive_current`, status=`failed`, layer=`validation`, confidence=`confirmed_from_trace`): Runtime Validator accepted draft that Independent Oracle Grader rejected.
- **K01_tokyo_adult_vs_child_free** (`A_progressive_current`, status=`failed`, layer=`planning_reasoning`, confidence=`suspected`): Violated hard constraint(s): ['budget_ceiling'].
- **K03_chicago_conflicting_prices** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planning requires further review.
- **R02_long_horizon_context_compaction** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Required planning checks remain incomplete.
- **H01_osaka_multiday_dietary** (`A_progressive_current`, status=`failed`, layer=`unknown_multiple`, confidence=`unknown`): Planning requires further review.
