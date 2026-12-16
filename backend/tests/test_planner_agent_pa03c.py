"""PA-03C independent mechanism and privacy boundary checks."""
from dataclasses import replace
from types import SimpleNamespace as NS
import json

import pytest
from langchain_core.messages import AIMessage

from app.agents.planner_agent import (
    InMemoryPlaceEvidenceReader, InMemoryTripFactsReader, PlannerRequest,
    run_planner_agent, export_run_snapshot, serialize_run_snapshot, build_domain_state_anchor,
)
from app.agents.planner_agent.capabilities import _member_profiles
from app.agents.planner_agent.contracts import AnonymousMemberPreference as Member
from app.agents.planner_agent import group_intelligence as group
from app.agents.planner_agent.group_alternatives import key_alternatives
from app.agents.planner_agent.optimization import optimize_itinerary
from app.agents.planner_agent.observer import EvaluationObserver
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError, sanitize_and_guard_outbound_query
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
from evals.planner.group_evaluation import fixture
from tests.test_planner_agent_pa01 import ScriptedChatModel, _kyoto_brief, _kyoto_places


def test_membership_join_missing_removed_and_visibility():
    members = [NS(id=i, status="preferences_submitted") for i in ("b", "a", "new")]
    prefs = [NS(trip_membership_id=i, submitted_at=True, top_interests=[i],
                travel_style="Relaxed", ideal_budget=40, currency="USD", budget_visibility="planning_only")
             for i in ("a", "b", "removed")]
    constraints = [NS(id=str(i), trip_membership_id="a", importance="flexible",
                      kind="avoid_tag", params={"tags": [str(i)]}) for i in range(2)]
    profiles = _member_profiles(members, prefs, constraints, {"0": "planning_only"})
    assert [p.interests for p in profiles] == [("b",), ("a",), ()]
    assert not profiles[2].submitted
    assert len(profiles[1].flexible_constraints) == 2
    assert not profiles[0].flexible_constraints
    assert profiles[1].flexible_constraints[0].visibility == "planning_only"
    assert len({p.member_slot for p in profiles}) == 3


def test_coverage_diminishes_and_missing_is_not_scored():
    p = fixture("coverage", (Member("a", ("culture",)), Member("b", ("nature",)),
                             Member("c", submitted=False)))
    first = group.coverage(p.brief, p.places, ["p0"], tuple(p.places))
    repeat = group.coverage(p.brief, p.places, ["p0", "p1"], tuple(p.places))
    both = group.coverage(p.brief, p.places, ["p0", "p2"], tuple(p.places))
    assert first == repeat
    assert first.unserved == 1 and first.missing_profiles == 1
    assert both.unserved == 0 and both.minimum == 1000
    unverified = replace(p.places["p2"], provenance=replace(p.places["p2"].provenance, verified=False))
    assert group.match_interest("nature", unverified) == 0


@pytest.mark.parametrize("solver", [False, True])
def test_group_optimization_covers_minority_and_preserves_budget(solver):
    from app.agents.planner_agent.contracts import HardConstraintSpec
    p = fixture("majority", (Member("a", ("culture",)), Member("b", ("culture",)),
                              Member("c", ("nature",))),
                hard=(HardConstraintSpec("h", "budget_ceiling", {"max_total_per_person": 20}, "required"),))
    result = optimize_itinerary(p, use_solver=solver, deadline_seconds=5)
    assert result.draft
    ids = [a.place_id for d in result.draft.days for a in d.activities]
    assert "p2" in ids and len(ids) == 2
    assert group.coverage(p.brief, p.places, ids, tuple(p.places)).unserved == 0


def test_budget_pace_and_unknown_are_independent():
    p = fixture("budget", (Member("a", ("culture",), "Relaxed", 10),
                           Member("b", ("nature",), "Full schedule", 100)))
    assert group.budget_deviation(p.brief, 50, 60)["upper"] == 25
    assert group.budget_deviation(p.brief, 50, None)["status"] == "unknown"
    assert group.pace_cost(p.brief, [180, 420]) > 0
    assert group.pace_cost(p.brief, [450, 450]) > group.pace_cost(p.brief, [180, 420])
    no_routes = replace(p, routes={})
    from app.agents.planner_agent.optimization import _Option
    rows = [_Option("p0", 1, 540, 60, 100, 1000, 1000), _Option("p2", 1, 600, 60, 100, 1000, 1000)]
    assert group.budget_cost(no_routes, rows) > group.budget_cost(p, rows)


def test_alternatives_validate_full_trip_and_reject_stale_state():
    p = fixture("alternative", (Member("a", ("culture",)), Member("b", ("nature",))),
                tags=("culture", "nature", "food"), prices=(20, 20, 2))
    primary = optimize_itinerary(p, use_solver=True, deadline_seconds=5).draft
    assert primary
    alternatives = key_alternatives(p, primary, current_brief=p.brief)
    assert alternatives and all(a.validated for a in alternatives)
    assert all(a.draft != primary for a in alternatives)
    assert not key_alternatives(p, primary, current_brief=replace(p.brief, participant_count=3))
    assert not key_alternatives(replace(p, decisions={"p0": "discarded"}), primary, current_brief=p.brief)


def test_private_values_do_not_enter_model_tools_snapshot_trace_or_provider():
    secret = "SecretOrchidInterest"
    brief = replace(_kyoto_brief(), member_preferences=(
        Member("private-slot-123", (secret,), "Relaxed", 1379.42, budget_visibility="planning_only"),
        Member("other-slot-456", ("culture",)),
    ))
    reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-org"}})
    places = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
    model = ScriptedChatModel(responses=[
        AIMessage(content="", tool_calls=[{"id": "brief", "name": "get_trip_planning_brief", "args": {}}]),
        AIMessage(content="Review the proposed plan."),
    ])
    observer = EvaluationObserver()
    run_planner_agent(PlannerRequest(trip_id=brief.trip_id, actor_membership_id="m-org",
        goal=f"Plan Kyoto with {secret} and $1379.42"), model=model, trip_reader=reader,
        place_reader=places, observer=observer)
    registry = ProtectedDataRegistry()
    registry.register_group(brief)
    ws = PlanningWorkspace("run", brief.trip_id, "m-org", brief=brief)
    ws.protected_registry.register_group(brief)
    tools = {t.name: t for t in build_planner_tools(workspace=ws, trip_reader=reader, place_reader=places)}
    surfaces = [
        str(model.seen_messages_history), str(tools["get_trip_planning_brief"].invoke({})),
        serialize_run_snapshot(export_run_snapshot(workspace=ws, goal=f"Visit {secret}")),
        build_domain_state_anchor(workspace=ws, todos=None, goal="Plan Kyoto", remaining_research_summary={}),
        json.dumps([e.to_dict() for e in observer.events]),
    ]
    for surface in surfaces:
        for value in (secret, "private-slot-123", "other-slot-456", "1379.42"):
            assert value.casefold() not in surface.casefold()
    tools["submit_planner_outcome"].invoke({"status": "incomplete", "summary": f"Consider {secret}",
                                            "tradeoffs": ["Budget $1379.42"]})
    assert secret not in repr(ws.proposed_outcome)
    assert "1379.42" not in repr(ws.proposed_outcome)
    with pytest.raises(SecurityBoundaryError):
        sanitize_and_guard_outbound_query(f"Kyoto {secret}", protected_registry=registry)


def test_changed_membership_rejects_commit_and_snapshot_revalidates(monkeypatch):
    from app.agents.planner_agent import tools as tool_module
    from app.agents.planner_agent import restore_workspace_from_snapshot, deserialize_run_snapshot
    p = fixture("stale", (Member("a", ("culture",)), Member("b", ("nature",))))
    reader = InMemoryTripFactsReader({p.brief.trip_id: p.brief}, {p.brief.trip_id: {"actor"}})
    ws = PlanningWorkspace("run", p.brief.trip_id, "actor", brief=p.brief)
    ws.evidence_by_place_id.update(p.places)
    ws.route_evidence_by_id.update(p.routes)
    tools = {t.name: t for t in build_planner_tools(workspace=ws, trip_reader=reader, place_reader=object())}
    assert tools["optimize_itinerary"].invoke({"use_solver": False})["draft_updated"]
    raw = serialize_run_snapshot(export_run_snapshot(workspace=ws, goal="Review"))
    original = tool_module.optimize_itinerary
    def changed(problem, **kwargs):
        result = original(problem, **kwargs)
        reader._briefs[p.brief.trip_id] = replace(p.brief, member_preferences=p.brief.member_preferences[:1],
                                                  participant_count=1)
        return result
    monkeypatch.setattr(tool_module, "optimize_itinerary", changed)
    previous = ws.draft_itinerary
    assert tools["optimize_itinerary"].invoke({"use_solver": False})["status"] == "stale"
    assert ws.draft_itinerary == previous
    restored, _ = restore_workspace_from_snapshot(deserialize_run_snapshot(raw),
        expected_trip_id=p.brief.trip_id, expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.brief.participant_count == 1
    assert not restored.last_validation.is_valid
    assert "STALE_OPTIMIZATION_RESULT" in {f.code for f in restored.last_validation.errors}


def test_provider_request_blocks_private_group_query():
    import httpx
    from app.agents.planner_agent import AdaptiveResearchRouter, DeepSeekSearchAdapter, EvidenceStore
    from app.agents.planner_agent import ResearchBudget, SearchMode
    p = fixture("privacy", (Member("private-slot", ("SecretOrchidInterest",), budget_visibility="planning_only"),))
    registry = ProtectedDataRegistry()
    registry.register_group(p.brief)
    requests = []
    def respond(request):
        requests.append(request.content.decode())
        return httpx.Response(200, json={"results": []})
    router = AdaptiveResearchRouter(budget=ResearchBudget(max_web_searches=2), evidence_store=EvidenceStore(),
        protected_registry=registry, web_search_providers=(
            DeepSeekSearchAdapter(api_key="test-key", transport=httpx.MockTransport(respond)),))
    assert router.search_web(query="Kyoto SecretOrchidInterest", mode=SearchMode.STANDARD).status == "blocked"
    assert requests == []
    router.search_web(query="Kyoto museum hours", mode=SearchMode.STANDARD)
    assert requests and all("SecretOrchidInterest" not in r and "private-slot" not in r for r in requests)


def test_diagnostics_report_observed_cost_conflict_without_claiming_alternatives():
    p = fixture("diagnostics", (Member("a", ("culture",), ideal_budget_per_person=1),
                                Member("b", ("nature",), ideal_budget_per_person=100)))
    draft = optimize_itinerary(p, use_solver=False, deadline_seconds=5).draft
    analysis = group.analyze_draft(p, draft)
    budget = next(c for c in analysis["conflicts"] if c["kind"] == "budget")
    assert budget["candidate_ids"]
    assert budget["alternative_available"] is None
    assert analysis["source_fingerprint"] == p.fingerprint
