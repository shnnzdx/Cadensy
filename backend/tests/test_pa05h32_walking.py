"""D-H31: exact, bounded planned-transfer facts; real PostgreSQL product path."""
from dataclasses import replace

import pytest
from sqlalchemy import select

from app.agents.planner_agent.contracts import ConstraintEvaluationStatus as Status, TransportMode
from app.agents.planner_agent.validator import validate_draft_itinerary
from app.agents.planner_agent.workspace_eligibility import workspace_eligibility
from app.db.models import MemberConstraint, Plan, PlanItem, Trip, TripMembership
from app.domain.constraints.walking import (
    DayWalking, TransferWalking, WalkingStatus, evaluate_walking_limit,
)
from app.domain.trips.final_validation import validate_current_plan, validate_my_constraints
from tests.test_pa05h31_walking_characterization import (
    LIMIT_KM, _brief, _candidate, _new_trip, _run_worker,
)
from tests.test_planner_pa04b_integration import product

PARAMS = {"max_km_per_day": LIMIT_KM, "scope": "planned_transfers"}


@pytest.mark.parametrize("segments,scope,expected", [
    ([2370], "planned_transfers", WalkingStatus.SATISFIED),
    ([2369.99999], "planned_transfers", WalkingStatus.SATISFIED),
    ([2370.00001], "planned_transfers", WalkingStatus.VIOLATED),
    ([2371, None], "planned_transfers", WalkingStatus.VIOLATED),
    ([2370, None], "planned_transfers", WalkingStatus.INSUFFICIENT_DATA),
    ([1000, None], "planned_transfers", WalkingStatus.INSUFFICIENT_DATA),
    ([1000, 1370], "planned_transfers", WalkingStatus.SATISFIED),
    ([1000.1, 1369.9], "planned_transfers", WalkingStatus.SATISFIED),
    ([], "planned_transfers", WalkingStatus.SATISFIED),
    ([], "whole_day", WalkingStatus.INSUFFICIENT_DATA),
    ([2000], None, WalkingStatus.INSUFFICIENT_DATA),
    ([2370], "whole_day", WalkingStatus.INSUFFICIENT_DATA),
    ([2371, None], None, WalkingStatus.VIOLATED),
])
def test_shared_walking_limit_boundary(segments, scope, expected):
    facts = DayWalking.from_transfers(TransferWalking.from_route("walk", value) for value in segments)
    params = {"max_km_per_day": LIMIT_KM, **({"scope": scope} if scope is not None else {})}
    assert evaluate_walking_limit(params, facts) is expected
    if not segments:
        assert facts.known_km is None and facts.transfer_count == 0


def test_partial_mixed_route_distance_unknown_not_zero_and_known_lower_bound_preserved():
    def status(distance, complete):
        facts = DayWalking.from_transfers([TransferWalking.from_route("approximated_transit", distance, complete)])
        return evaluate_walking_limit(PARAMS, facts)
    assert status(None, False) is WalkingStatus.INSUFFICIENT_DATA
    assert status(1500, None) is WalkingStatus.INSUFFICIENT_DATA  # legacy mixed route
    assert status(1500, False) is WalkingStatus.INSUFFICIENT_DATA
    assert status(2500, False) is WalkingStatus.VIOLATED
    assert status(2370, True) is WalkingStatus.SATISFIED
    assert evaluate_walking_limit(PARAMS, DayWalking.from_transfers([
        TransferWalking.from_route("drive", None)])) is WalkingStatus.INSUFFICIENT_DATA


@pytest.mark.parametrize("distance,expected,admitted", [
    (500, Status.SATISFIED, True),
    (2370, Status.SATISFIED, True),
    (2370.001, Status.VIOLATED, False),  # previously rounded to 2.37
    (None, Status.INSUFFICIENT_DATA, False),
])
def test_walk_limit_product_worker_and_admission(product, monkeypatch, distance, expected, admitted):
    scenario, member = _new_trip(product, walking=True, walking_scope="planned_transfers")
    factory, client, headers, trip, _ = scenario
    brief = _brief(scenario)
    assert next(c.params for c in brief.hard_constraints if c.kind == "walk_limit") == PARAMS
    candidate = _candidate(brief, distance)
    assert next(c.status for c in candidate.result.validation.constraint_evaluations
                if c.kind == "walk_limit") is expected
    assert workspace_eligibility(candidate, brief).eligible is admitted
    run, route_calls = _run_worker(scenario, monkeypatch, distance=distance)
    assert route_calls
    assert run["state"] == ("succeeded" if admitted else "blocked"), run
    if not admitted:
        return
    with factory.begin() as db:
        plan = db.get(Plan, trip["plan_id"])
        trip_row = db.get(Trip, trip["id"])
        item = db.scalar(select(PlanItem).where(PlanItem.plan_id == plan.id,
            PlanItem.incoming_route.is_not(None)))
        for changed, code in [(distance, None), (2370.001, "walk_limit"), (None, "walking_distance_unknown")]:
            item.incoming_route = {**item.incoming_route, "walking_m": changed}
            db.flush()
            report = validate_current_plan(db, trip_row, plan)
            assert {i["code"] for i in report["blocking_issues"]} & {
                "walking_distance_unknown", "walk_limit"} == ({code} if code else set()), report
            member_row = db.scalar(select(TripMembership).join(
                MemberConstraint, MemberConstraint.trip_membership_id == TripMembership.id).where(
                TripMembership.trip_id == trip["id"], MemberConstraint.kind == "walk_limit"))
            self_view = validate_my_constraints(db, trip_row, plan, member_row)
            assert {i["code"] for i in self_view["triggered_constraints"]} & {
                "walking_distance_unknown", "walk_limit"} == ({code} if code else set()), self_view


def test_scope_patch_preserves_explicit_scope_and_legacy_remains_missing(product):
    scenario, member = _new_trip(product, walking=True, walking_scope="whole_day")
    _, client, _, trip, _ = scenario
    url = f"/api/trips/{trip['id']}"
    response = client.get(f"{url}/preferences/me", headers=member)
    assert response.status_code == 200
    constraint = next(c for c in response.json()["constraints"] if c["kind"] == "walk_limit")
    assert constraint["params"]["scope"] == "whole_day"
    changed = client.patch(f"/api/constraints/{constraint['id']}", headers=member,
                           json={"params": {"max_km_per_day": 2.0}})
    assert changed.status_code == 200, changed.text
    response = client.get(f"{url}/preferences/me", headers=member)
    constraint = next(c for c in response.json()["constraints"] if c["kind"] == "walk_limit")
    assert constraint["params"] == {"max_km_per_day": 2.0, "scope": "whole_day"}
    wrong = client.patch(f"/api/constraints/{constraint['id']}", headers=member,
                         json={"params": {"max_km_per_day": 2.0, "scope": "ambiguous"}})
    assert wrong.status_code == 422


@pytest.mark.parametrize("mode,legs,known,complete", [
    (TransportMode.APPROXIMATED_TRANSIT,
     [{"mode": "walk", "distance": 1000}, {"mode": "bus", "distance": 1500}], 1000, True),
    (TransportMode.APPROXIMATED_TRANSIT,
     [{"mode": "walk", "distance": 1000.1}, {"mode": "walk", "distance": 369.9},
      {"mode": "bus", "distance": 1130}], 1370, True),
    (TransportMode.APPROXIMATED_TRANSIT,
     [{"mode": "walk", "distance": 1000}, {"mode": "walk"}], 1000, False),
    (TransportMode.APPROXIMATED_TRANSIT,
     [{"mode": "walk", "distance": 1000}, {"distance": 1500}], 1000, False),
    (TransportMode.APPROXIMATED_TRANSIT,
     [{"mode": "walk", "distance": 3000}], None, False),
    (TransportMode.APPROXIMATED_TRANSIT,
     [{"mode": "bus", "distance": 2500}], 0, True),
])
def test_provider_route_breakdown_completeness(mode, legs, known, complete):
    from app.agents.planner_agent.routing import _parse_geoapify_routing_payload
    route = _parse_geoapify_routing_payload(payload={"features": [{"properties": {
        "distance": 2500, "time": 300, "legs": legs}}]}, provider_name="fixture",
        origin_place_id="a", destination_place_id="b", origin_lat=1, origin_lon=2,
        destination_lat=3, destination_lon=4, mode=mode, departure_time_iso=None)
    assert route.walking_distance_m == known
    assert route.walking_distance_complete is complete


def test_bound_current_route_and_manual_conservative_lower_bound(product, monkeypatch):
    from app.domain.plans.classification import classify_change
    scenario, _ = _new_trip(product, walking=True, walking_scope="planned_transfers")
    factory, _, _, trip, _ = scenario
    run, _ = _run_worker(scenario, monkeypatch, distance=2370)
    assert run["state"] == "succeeded"
    with factory.begin() as db:
        plan = db.get(Plan, trip["plan_id"])
        item = db.scalar(select(PlanItem).where(PlanItem.plan_id == plan.id,
            PlanItem.incoming_route.is_not(None)))
        original = dict(item.incoming_route)
        item.incoming_route = {**original, "walking_m": 2370.01}
        db.flush()
        # A non-geometric proposed edit still has the known violation.
        verdict = classify_change(db, item, {"tags": ["culture"]}, trip["membership_id"])
        assert any(f.code == "WALK_LIMIT" for f in verdict.findings)
        # An edit that invalidates the only route does not pretend evidence
        # can be refreshed here. It remains editable but approval needs new evidence.
        verdict = classify_change(db, item, {"title": item.title + " revised"}, trip["membership_id"])
        assert not any(f.code == "WALK_LIMIT" for f in verdict.findings)
        for invalid in [{"mode": "drive"}, {"departure": "2027-07-11T08:00:00"}]:
            item.incoming_route = {**original, **invalid}
            db.flush()
            report = validate_current_plan(db, db.get(Trip, trip["id"]), plan)
            assert "walking_distance_unknown" in {i["code"] for i in report["blocking_issues"]}
        item.incoming_route = original
        item.lat += 0.01  # ORM invalidates changed place identity evidence
        db.flush()
        report = validate_current_plan(db, db.get(Trip, trip["id"]), plan)
        assert "walking_distance_unknown" in {i["code"] for i in report["blocking_issues"]}


def test_planner_rejects_stale_direction_date_geometry_and_mode(product):
    scenario, _ = _new_trip(product, walking=True, walking_scope="planned_transfers")
    brief = _brief(scenario)
    candidate = _candidate(brief, 500)
    draft = candidate.result.draft_itinerary
    route = next(iter(candidate.routes.values()))
    for changed in [
        replace(route, destination_place_id="other"),
        replace(route, departure_time_iso="2027-07-11T09:00:00"),
        replace(route, destination_lat=route.destination_lat + 0.01),
        replace(route, mode=TransportMode.DRIVE),
    ]:
        report = validate_draft_itinerary(brief=brief, draft=draft, verified_places=candidate.places,
            route_evidence_by_id={changed.route_evidence_id: changed})
        assert next(c.status for c in report.constraint_evaluations
                    if c.kind == "walk_limit") is Status.INSUFFICIENT_DATA
    single = replace(draft, days=(replace(draft.days[0], activities=draft.days[0].activities[:1],
                                         planned_legs=()),))
    report = validate_draft_itinerary(brief=brief, draft=single, verified_places=candidate.places)
    assert next(c.status for c in report.constraint_evaluations if c.kind == "walk_limit") is Status.SATISFIED
    assert report.estimated_walk_km_by_day[1] is None


def test_mixed_three_activity_current_plan_and_planner_same_walking_result(product, monkeypatch):
    from app.agents.planner_agent.contracts import PlannedLeg
    from app.domain.plans.published_evidence import route_record
    from tests.test_pa05h31_walking_characterization import _places, _route
    scenario, _ = _new_trip(product, walking=True, walking_scope="planned_transfers")
    factory, _, _, trip, _ = scenario
    brief = _brief(scenario)
    run, _ = _run_worker(scenario, monkeypatch, count=3, distance=500)
    assert run["state"] == "succeeded", run
    candidate = _candidate(brief, 500)
    template = candidate.result.draft_itinerary
    a, b, c = (replace(p, duration_min=60) for p in _places(brief, count=3))
    first, second = template.days[0].activities
    acts = tuple(replace(first if i == 0 else second, place_id=p.place_id,
                         place_name=p.name, start_hour=9 + i*3, duration_min=60)
                 for i, p in enumerate((a,b,c)))
    places = {p.place_id: p for p in (a,b,c)}
    with factory.begin() as db:
        plan = db.get(Plan, trip["plan_id"])
        items = list(db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id)
                                .order_by(PlanItem.start_hour)))
        assert len(items) == 3
        # Worker may choose a different order; construct equivalent independent
        # current-route evidence for its actual endpoint identities.
        for dist1, dist2, complete2, expected, code in [
            (1000, 1370, True, Status.SATISFIED, None),
            (1000, 1370, False, Status.INSUFFICIENT_DATA, "walking_distance_unknown"),
            (2500, None, False, Status.VIOLATED, "walk_limit"),
        ]:
            r1 = _route(a,b,dist1)
            r2 = replace(_route(b,c,dist2), mode=TransportMode.APPROXIMATED_TRANSIT,
                         walking_distance_complete=complete2)
            legs = (PlannedLeg(a.place_id,b.place_id,r1.mode,r1.route_evidence_id),
                    PlannedLeg(b.place_id,c.place_id,r2.mode,r2.route_evidence_id))
            draft = replace(template, days=(replace(template.days[0], activities=acts,
                                                    planned_legs=legs),))
            report = validate_draft_itinerary(brief=brief, draft=draft, verified_places=places,
                route_evidence_by_id={r.route_evidence_id:r for r in (r1,r2)})
            assert next(x.status for x in report.constraint_evaluations if x.kind=="walk_limit") is expected
            for origin,dest,route in zip(items,items[1:],(r1,r2)):
                route = replace(route, origin_place_id=origin.id, destination_place_id=dest.id,
                    origin_lat=origin.lat, origin_lon=origin.lng,
                    destination_lat=dest.lat, destination_lon=dest.lng)
                leg = PlannedLeg(origin.id,dest.id,route.mode,route.route_evidence_id)
                dest.incoming_route = route_record(origin,dest,origin.start_hour,dest.start_hour,leg,route,plan.itinerary_revision)
            db.flush()
            final = validate_current_plan(db,db.get(Trip,trip["id"]),plan)
            assert {row["code"] for row in final["blocking_issues"]} & {"walk_limit","walking_distance_unknown"} == ({code} if code else set()), final
