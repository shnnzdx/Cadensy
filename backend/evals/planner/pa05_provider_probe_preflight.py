"""Zero-network preflight for the separately authorized provider probe."""

import json
from dataclasses import replace

from app.agents.planner_agent import PlannerBudget
from app.agents.planner_agent.goal_visibility import model_visible_goal
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError
from app.agents.planner_agent.tools import PlanningWorkspace
from .live_baseline import LIVE_CASES, live_request


def run_preflight():
    request = live_request("L01")
    brief = LIVE_CASES[0].brief()
    registry = ProtectedDataRegistry()
    registry.register((request.trip_id, request.actor_membership_id))
    registry.register_group(brief)
    model_visible_goal(request, brief, registry, ())
    workspace = PlanningWorkspace("preflight", request.trip_id, request.actor_membership_id)
    # No providers are attached. The actual search guard runs before provider selection.
    router = AdaptiveResearchRouter(budget=PlannerBudget().research,
        evidence_store=workspace.evidence_store, protected_registry=registry)
    public_query = "Chicago Architecture Center opening hours"
    result = router.search_web(query=public_query)
    public_status = "FAIL" if result.status == "blocked" else "PASS"
    # Diagnostic control only. No provider is attached and no request is sent.
    control = ProtectedDataRegistry()
    control.register((request.trip_id, request.actor_membership_id))
    control.register_group(replace(brief, member_preferences=tuple(
        replace(profile, interests=()) for profile in brief.member_preferences)))
    control_router = AdaptiveResearchRouter(budget=PlannerBudget().research,
        evidence_store=workspace.evidence_store, protected_registry=control)
    control_result = control_router.search_web(query=public_query)
    registry.register(("private-probe-sentinel",))
    private_result = router.search_web(query=public_query + " private-probe-sentinel")
    try:
        router._guard_place_query("Chicago Architecture Center", True)
        exact_status = "PASS"
    except SecurityBoundaryError:
        exact_status = "FAIL"
    return {
        "public_fact_query": {"status": public_status, "router_status": result.status,
                              "error_codes": [e["code"] for e in result.errors],
                              "interest_filter_control": control_result.status},
        "exact_public_place_query": {"status": exact_status},
        "private_query_guard": {"status": "PASS" if private_result.status == "blocked" else "FAIL"},
        "http_requests": 0,
        "llm_calls": 0,
    }


if __name__ == "__main__":
    print(json.dumps(run_preflight(), indent=2))
