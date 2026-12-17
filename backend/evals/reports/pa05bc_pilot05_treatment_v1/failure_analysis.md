# Planner Agent Evaluation Failure Analysis

- **Mode:** `controlled`
- **Effective Models:** `['openai-chat']`
- **Effective Providers:** `['frozen_synthetic']`
- **Dataset:** `planner_agent_v1.0`
- **Git SHA:** `194373d3125902bddbab87e13071107373f2c47a`

## Non-Passing Cases

- **S03_pa05bc_independent_sources** (`A_progressive_current`, status=`failed`, layer=`information_acquisition`, confidence=`suspected`): Feasibility issues: ['itinerary_completeness'].
- **P02_chicago_route_repair** (`A_progressive_current`, status=`failed`, layer=`information_acquisition`, confidence=`suspected`): Feasibility issues: ['itinerary_completeness'].
- **R02_pa05bc_research_sources** (`A_progressive_current`, status=`failed`, layer=`execution_budget`, confidence=`confirmed_from_trace`): Run exhausted budget: budget_exhausted.
