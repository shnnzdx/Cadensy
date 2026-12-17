# Planner Agent Evaluation Failure Analysis

- **Mode:** `controlled`
- **Effective Models:** `['openai-chat']`
- **Effective Providers:** `['frozen_synthetic']`
- **Dataset:** `planner_agent_v1.0`
- **Git SHA:** `b0320b9c695de51eefcbb0952f0993eb1c25a6d5`

## Non-Passing Cases

- **S03_chicago_crosscheck_sources** (`A_progressive_current`, status=`failed`, layer=`execution_budget`, confidence=`confirmed_from_trace`): Run exhausted budget: budget_exhausted.
- **P02_chicago_route_repair** (`A_progressive_current`, status=`failed`, layer=`execution_budget`, confidence=`confirmed_from_trace`): Run exhausted budget: budget_exhausted.
- **R02_long_horizon_context_compaction** (`A_progressive_current`, status=`failed`, layer=`execution_budget`, confidence=`confirmed_from_trace`): Run exhausted budget: budget_exhausted.
