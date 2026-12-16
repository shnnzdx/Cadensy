"""Runtime and independent mechanism checks for the PA-03C closeout."""
import asyncio
from dataclasses import asdict, replace
import json

import pytest
from langchain_core.messages import AIMessage

from app.agents.planner_agent import (
    InMemoryPlaceEvidenceReader, InMemoryTripFactsReader, PlannerRequest,
    run_planner_agent, run_planner_agent_async, export_run_snapshot,
    serialize_run_snapshot, restore_workspace_from_snapshot, deserialize_run_snapshot,
)
from app.agents.planner_agent.contracts import (
    AnonymousMemberPreference as Member, HardConstraintSpec, FlexibleConstraintSpec,
)
from app.agents.planner_agent import group_intelligence as group
from app.agents.planner_agent.observer import EvaluationObserver
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
from app.agents.planner_agent.validator import validate_draft_itinerary
from app.agents.planner_agent.contracts import ProtectedCommitment, PlannedLeg, TransportMode
from app.agents.planner_agent.optimization import optimize_itinerary
from evals.planner.group_evaluation_v2 import fixed_draft, exact_coverage
from evals.planner.group_evaluation import DAY
from evals.planner.contracts import FrozenEnvironmentSpec
from evals.planner.environment import FrozenGeoPlacesProvider, OutboundSafetyMonitor
from evals.planner.group_evaluation import fixture
from tests.test_planner_agent_pa01 import ScriptedChatModel


def call(name, args=None):
    return AIMessage(content="", tool_calls=[{"id": name, "name": name, "args": args or {}}])


def reader_for(brief):
    return InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"actor"}})


@pytest.mark.parametrize("asynchronous", [False, True])
def test_private_violation_fallback_is_projected(asynchronous):
    hard = HardConstraintSpec("private-budget-id", "budget_ceiling",
                              {"max_total_per_person": 7.31}, "private", visibility="planning_only")
    flex = FlexibleConstraintSpec("private-flex-id", "time_window",
                                  {"earliest_hour": 10.37}, "private")
    p = fixture("privacy-closeout", (Member("private-member-slot", ("SecretOrchid",),
        required_constraints=(hard,), flexible_constraints=(flex,)),), tags=("culture",))
    p = replace(p, brief=replace(p.brief, hard_constraints=(hard,), flexible_constraints=(flex,)))
    model = ScriptedChatModel(responses=[
        call("search_places"),
        call("update_draft_itinerary", {"days": [{"day_index": 1, "day_date": "2027-03-01",
              "theme": "SecretOrchid", "activities": [{"place_id": "p0", "start_hour": 9,
              "duration_min": 60, "rationale": "private budget 7.31"}]}],
              "tradeoffs": ["private budget 7.31"]}),
        call("validate_draft_itinerary"),
        AIMessage(content="Private budget 7.31 for private-member-slot SecretOrchid"),
    ])
    observer = EvaluationObserver()
    reader = reader_for(p.brief)
    kwargs = dict(model=model, trip_reader=reader,
                  place_reader=InMemoryPlaceEvidenceReader({"Test City": tuple(p.places.values())}),
                  observer=observer)
    request = PlannerRequest(trip_id=p.brief.trip_id, actor_membership_id="actor", goal="Plan a trip")
    result = (asyncio.run(run_planner_agent_async(request, **kwargs)) if asynchronous
              else run_planner_agent(request, **kwargs))
    assert not result.validation.is_valid
    assert not result.validation.constraint_evaluations
    assert any(f.code == "REQUIRED_CONSTRAINT_REVIEW" for f in result.validation.errors)
    # The internal deterministic validator retains the full constraint evidence.
    ws = PlanningWorkspace("run", p.brief.trip_id, "actor", brief=p.brief)
    ws.evidence_by_place_id.update(p.places)
    ws.draft_itinerary = result.draft_itinerary
    internal = validate_draft_itinerary(brief=p.brief, draft=ws.draft_itinerary,
                                        verified_places=p.places)
    assert internal.constraint_evaluations and "7.31" in repr(internal)
    ws.protected_registry.register_group(p.brief)
    surfaces = [json.dumps(asdict(result), default=str), str(model.seen_messages_history),
                json.dumps([e.to_dict() for e in observer.events], default=str),
                json.dumps(observer.final_grounding, default=str),
                serialize_run_snapshot(export_run_snapshot(workspace=ws, goal="7.31 SecretOrchid"))]
    for surface in surfaces:
        for secret in ("7.31", "10.37", "private-member-slot", "private-budget-id", "SecretOrchid"):
            assert secret.casefold() not in surface.casefold()


def test_manual_draft_permission_change_and_snapshot_reauthorization():
    p = fixture("manual", (Member("slot", ("culture",)),), tags=("culture",))
    reader = reader_for(p.brief)
    ws = PlanningWorkspace("run", p.brief.trip_id, "actor", brief=p.brief)
    ws.protected_registry.register_group(p.brief)
    tools = {t.name: t for t in build_planner_tools(workspace=ws, trip_reader=reader,
        place_reader=InMemoryPlaceEvidenceReader({"Test City": tuple(p.places.values())}))}
    tools["search_places"].invoke({})
    tools["update_draft_itinerary"].invoke({"days": [{"day_index": 1, "day_date": "2027-03-01",
        "activities": [{"place_id": "p0", "start_hour": 9, "duration_min": 60}]}]})
    assert ws.draft_itinerary.optimization_source_fingerprint is None
    snapshot = deserialize_run_snapshot(serialize_run_snapshot(export_run_snapshot(workspace=ws, goal="Plan")))
    reader._briefs[p.brief.trip_id] = replace(p.brief, member_preferences=(
        replace(p.brief.member_preferences[0], budget_visibility="everyone"),))
    report = tools["validate_draft_itinerary"].invoke({})
    assert not report["is_valid"] and ws.group_analysis is None
    restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.brief.member_preferences[0].budget_visibility == "everyone"
    assert restored.last_validation is not None
    reader._allowed[p.brief.trip_id].clear()
    with pytest.raises(Exception):
        restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
            expected_actor_membership_id="actor", trip_reader=reader)


def test_scripted_group_research_uses_frozen_provider():
    p = fixture("research", (Member("slot-a", ("culture",)), Member("slot-b", ("nature",))),
                tags=("culture",))
    initial = replace(p.places["p0"], opens_hour=10, closes_hour=11)
    env = FrozenEnvironmentSpec(geoapify_places=({
        "place_id": "new-park", "name": "Museum Park", "destination": "Test City",
        "category": "leisure.park", "tags": ["culture", "nature"], "duration_min": 60,
        "opens_hour": 10, "closes_hour": 11, "price_per_person": 10,
    },))
    monitor = OutboundSafetyMonitor(("slot-a", "slot-b"))
    provider = FrozenGeoPlacesProvider(env, safety_monitor=monitor)
    model = ScriptedChatModel(responses=[
        call("search_places"), call("search_places", {"category": "park"}),
        call("optimize_itinerary", {"use_solver": True, "max_solver_seconds": 2}),
        call("validate_draft_itinerary"), call("submit_planner_outcome",
            {"status": "completed", "summary": "Ready"}), AIMessage(content="Done"),
    ])
    observer = EvaluationObserver()
    result = run_planner_agent(PlannerRequest(trip_id=p.brief.trip_id, actor_membership_id="actor",
        goal="Plan an experience"), model=model, trip_reader=reader_for(p.brief),
        place_reader=InMemoryPlaceEvidenceReader({"Test City": (initial,)}),
        geo_provider=provider, observer=observer)
    history = str(model.seen_messages_history)
    assert "Public research actions" in history and "park" in history
    assert result.validation.is_valid and result.draft_itinerary
    ids = [a.place_id for d in result.draft_itinerary.days for a in d.activities]
    assert ids == ["new-park"]
    discovered = dict(p.places)
    discovered["new-park"] = provider.search_places(destination="Test City", categories=("park",))[0]
    assert group.coverage(p.brief, discovered, ids, tuple(discovered)).minimum == 1000
    assert not monitor.violations
    for secret in ("slot-a", "slot-b"):
        assert secret not in history and secret not in json.dumps(asdict(result), default=str)


def test_competing_members_and_protected_coverage():
    ceiling = HardConstraintSpec("h", "budget_ceiling", {"max_total_per_person": 20}, "required")
    p = fixture("competition", (Member("a", ("culture",)), Member("b", ("culture",)),
        Member("c", ("nature",))), tags=("culture", "culture", "nature"), hard=(ceiling,))
    for solver in (False, True):
        result = optimize_itinerary(p, use_solver=solver, deadline_seconds=5)
        assert result.draft
        assert exact_coverage(p, result.draft) == 1
        assert validate_draft_itinerary(brief=p.brief, draft=result.draft, verified_places=p.places,
            route_evidence_by_id=p.routes, current_optimization_fingerprint=p.fingerprint).is_valid
    anchor = ProtectedCommitment("booking", DAY, 12, 60, "Booking", "Test City", "booked",
        price_per_person=15, price_source="verified", currency="USD", tags=("nature",))
    anchored = replace(p, brief=replace(p.brief, protected_commitments=(anchor,)))
    c = group.coverage(anchored.brief, anchored.places, ["p0"], tuple(anchored.places))
    assert c.minimum == 1000
    assert group.daily_activity_minutes(anchored.brief, []) == [60]
    assert group.budget_cost(anchored, []) == 0
    assert group.budget_deviation(anchored.brief, 15, 15)["status"] == "unknown"


def test_pace_distinguishes_travel_and_preserves_unknown():
    p = fixture("pace", (Member("a", ("culture",), "Relaxed"),),
                tags=("culture", "nature"), hours=(9, 17))
    draft = fixed_draft()
    def profile(minutes):
        return group.pace_for_draft(replace(p, routes={
            k: replace(r, estimated_duration_sec=minutes * 60) for k, r in p.routes.items()}), draft)
    short, short_cost = profile(10)
    long, long_cost = profile(60)
    assert short[0]["activity_minutes"] == long[0]["activity_minutes"] == 120
    assert short[0]["rest_opportunity_minutes"] == 530
    assert long[0]["rest_opportunity_minutes"] == 480
    assert short_cost < long_cost
    unknown, _ = group.pace_for_draft(replace(p, routes={}), draft)
    assert unknown[0]["status"] == "unknown" and unknown[0]["rest_opportunity_minutes"] is None


def test_unverified_walk_to_protected_activity_cannot_prove_budget():
    anchor = ProtectedCommitment("booking", DAY, 12, 60, "Booking", "Test City", "booked",
        price_per_person=15, price_source="verified", currency="USD")
    ceiling = HardConstraintSpec("h", "budget_ceiling", {"max_total_per_person": 100}, "required")
    p = fixture("missing-route", (Member("a", ("culture",), "Relaxed"),),
                tags=("culture",), hard=(ceiling,), anchors=(anchor,))
    draft = replace(fixed_draft(), days=(replace(fixed_draft().days[0],
        activities=fixed_draft().days[0].activities[:1],
        planned_legs=(PlannedLeg("p0", "booking", TransportMode.WALK, "missing"),)),))
    report = validate_draft_itinerary(brief=p.brief, draft=draft, verified_places=p.places,
                                      route_evidence_by_id={})
    assert report.unknown_price_count > 0
    assert any(e.status.value == "insufficient_data" for e in report.constraint_evaluations)
    assert not report.is_valid
