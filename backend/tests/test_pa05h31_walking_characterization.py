"""PA-05H.3.1 synthetic product controls, not replays of Stage B.

All private inputs are invented. PostgreSQL, application endpoints, Planner,
deterministic validation, handoff, admission, and publication are real. Only
external model / travel-provider boundaries are scripted. No network providers.
"""
from dataclasses import replace
from threading import Event
from uuid import uuid4

import pytest
from langchain_core.messages import AIMessage
from sqlalchemy import select

from app.agents.planner_agent.capabilities import SqlAlchemyTripFactsReader, InMemoryPlaceEvidenceReader
from app.agents.planner_agent.completion import evaluate_requirements, place_fingerprint, requirements_from_goal
from app.agents.planner_agent.contracts import (
    ConstraintEvaluationStatus as Status, ExecutionMetrics, ExecutionTerminationReason as Termination,
    GoalRequirement, PlannerOutcomeStatus, PlannerRunResult, PlannedLeg, RouteEvidence, TransportMode,
)
from app.agents.planner_agent.handoff import capture_candidate
from app.agents.planner_agent.optimization import OptimizationProblem
from app.agents.planner_agent.validator import validate_draft_itinerary
from app.agents.planner_agent.workspace_eligibility import workspace_eligibility
from app.db.models import MemberConstraint, Plan, PlanItem, Trip
from app.domain import auth
from app.domain.plans import planner_integration as integration
from app.domain.trips.final_validation import validate_current_plan
from app.jobs.planning_generation import execute_claim
from tests.test_pa04c_generation_lifecycle import enqueue, claim
from tests.test_planner_agent_pa01 import ScriptedChatModel
from tests.test_planner_pa03d_repair import setup_case
from tests.test_planner_pa04b_integration import product

# Synthetic, deliberately not the values used in Stage B.
LIMIT_KM = 2.37
FIXTURE_GOAL = "Plan the confirmed trip dates using the authorized trip preferences."
CUSTOM_INTEREST = "Synthetic Chicago Architecture Studio"


def _new_trip(product, *, city="Chicago", two_days=False, group_size=2, maximum=150,
              ideal=None, walking=False, walking_scope=None):
    factory, client, headers, _, composition = product
    currency = "USD" if city == "Chicago" else "EUR"
    token_headers = {"Authorization": headers["Authorization"]}
    response = client.post("/api/trips", headers=token_headers, json={
        "name": f"{city} synthetic control", "destination": city, "currency": currency,
        "expected_group_size": group_size, "preferred_start_date": "2027-07-10",
        "preferred_end_date": "2027-07-11" if two_days else "2027-07-10",
    })
    assert response.status_code == 200, response.text
    trip = response.json()
    owner_headers = {**token_headers, "X-Trip-Id": trip["id"]}
    participant_headers = owner_headers
    if group_size == 2:
        with factory.begin() as db:
            member_login = auth.register(db, name="Synthetic member",
                email=f"{uuid4().hex}@example.test", password="test-password-123")
        invite = client.post(f"/api/trips/{trip['id']}/invite", headers=owner_headers)
        assert invite.status_code == 200, invite.text
        member_token = {"Authorization": f"Bearer {member_login.token}"}
        joined = client.post(f"/api/invites/{invite.json()['token']}/account-join",
            headers=member_token, json={})
        assert joined.status_code == 200, joined.text
        participant_headers = {**member_token, "X-Trip-Id": trip["id"]}
    if walking:
        walk_params = {"max_km_per_day": LIMIT_KM}
        if walking_scope is not None:
            walk_params["scope"] = walking_scope
        response = client.post(f"/api/trips/{trip['id']}/constraints", headers=participant_headers,
            json={"kind": "walk_limit", "params": walk_params,
                  "importance": "required", "visibility": "planning_only"})
        assert response.status_code == 200, response.text
        with factory() as db:
            persisted = db.get(MemberConstraint, response.json()["id"])
            assert persisted.importance == "required" and persisted.kind == "walk_limit"
            assert persisted.params == walk_params
    for h in (owner_headers, participant_headers) if group_size == 2 else (owner_headers,):
        response = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=h,
            json={"interest_selections": [{"kind": "general", "label": "Culture"},
                                          {"kind": "custom", "label": CUSTOM_INTEREST}],
                  "travel_style": "Balanced", "currency": currency,
                  "maximum_budget": maximum if h is owner_headers else None,
                  "ideal_budget": ideal if h is owner_headers else None,
                  "budget_visibility": "planning_only",
                  "hard_constraints_confirmation": "specific" if walking and h is participant_headers else "none"})
        assert response.status_code == 200, response.text
    return (factory, client, owner_headers, trip, composition), participant_headers


def _brief(product):
    factory, _, _, trip, _ = product
    with factory() as db:
        return SqlAlchemyTripFactsReader(None).read_in_session(db,
            trip_id=trip["id"], actor_membership_id=trip["membership_id"])


def _places(brief, *, count=2, price=10, unknown_hours=0):
    _, problem, _, _, _, _, _ = setup_case("overlap")
    seed = problem.places["a"]
    return tuple(replace(seed, place_id=f"synthetic-{i}", name=f"Synthetic cultural venue {i}",
        destination=brief.destination, address=f"Synthetic street {i}", category="museum",
        latitude=40.0 + i * 0.01, longitude=-80.0 + i * 0.01,
        price_per_person=price, tags=("culture",), duration_min=None, duration_type="self_paced",
        opens_hour=None if i < unknown_hours else 0,
        closes_hour=None if i < unknown_hours else 24,
        opening_hours_text=None) for i in range(count))


def _route(a, b, distance):
    return RouteEvidence(f"synthetic-route:{a.place_id}:{b.place_id}", a.place_id, b.place_id,
        a.latitude, a.longitude, b.latitude, b.longitude, f"{a.place_id}->{b.place_id}:walk",
        TransportMode.WALK, distance if distance is not None else 500, 600, "fixture",
        "2027-07-01T00:00:00", walking_distance_m=distance)


def _candidate(brief, distance, *, price=10, requirements=()):
    """A controlled handoff to isolate the admission policy from optimization.

    Runtime controls separately exercise the actual scheduler/worker.
    """
    _, _, draft, _, _, ws, _ = setup_case("overlap")
    a, b = (replace(p, duration_min=60) for p in _places(brief, price=price))
    ws.brief = brief
    ws.evidence_by_place_id = {p.place_id: p for p in (a, b)}
    ws.route_evidence_by_id = {}
    day = draft.days[0]
    first, second = day.activities
    activities = (replace(first, place_id=a.place_id, place_name=a.name, start_hour=9,
                          duration_source=None, duration_uncertainty=None),
                  replace(second, place_id=b.place_id, place_name=b.name, start_hour=15,
                          duration_source=None, duration_uncertainty=None))
    route = _route(a, b, distance)
    ws.route_evidence_by_id[route.route_evidence_id] = route
    day = replace(day, day_date=brief.start_date, activities=activities,
                  planned_legs=(PlannedLeg(a.place_id, b.place_id, route.mode, route.route_evidence_id),))
    ws.draft_itinerary = replace(draft, destination=brief.destination, currency=brief.currency,
                                 days=(day,), estimated_known_cost_per_person=None)
    problem = OptimizationProblem(brief, ws.evidence_by_place_id, ws.route_evidence_by_id,
        ws.planning_skeleton, ws.candidate_decisions, ws.evidence_store)
    report = validate_draft_itinerary(brief=brief, draft=ws.draft_itinerary,
        verified_places=ws.evidence_by_place_id, evidence_store=ws.evidence_store,
        route_evidence_by_id=ws.route_evidence_by_id, planning_skeleton=ws.planning_skeleton,
        candidate_decisions=ws.candidate_decisions, current_optimization_fingerprint=problem.fingerprint,
        current_brief=brief, require_current_brief=True)
    result = PlannerRunResult(status=PlannerOutcomeStatus.INCOMPLETE, summary="",
        draft_itinerary=ws.draft_itinerary, validation=report, task_plan=(),
        metrics=ExecutionMetrics(run_id="synthetic", model_calls=2, tool_calls=1,
            tool_names_called=(), exposed_tool_names=(), budget_exhausted=False, elapsed_ms=10,
            termination_reason=Termination.NORMAL_COMPLETION, main_model_attempts=2,
            first_draft_turn=1),
        completion_checks=evaluate_requirements(requirements, ws),
        source_place_fingerprint=place_fingerprint(ws.evidence_by_place_id))
    return capture_candidate(result, ws, requirements, report)


def _run_worker(product, monkeypatch, *, distance=500, price=10, count=2, unknown_hours=0):
    factory, client, headers, trip, _ = product
    brief = _brief(product)
    places = _places(brief, count=count, price=price, unknown_hours=unknown_hours)
    by_id = {p.place_id: p for p in places}
    route_calls = []

    class LocalPlaces:
        provider_name = "local"
        def search_places(self, **kwargs):
            return places

    class LocalRoutes:
        provider_name = "local"
        def get_route(self, **kwargs):
            route_calls.append((kwargs["origin_place_id"], kwargs["destination_place_id"]))
            return _route(by_id[kwargs["origin_place_id"]], by_id[kwargs["destination_place_id"]], distance)

    def composition(f):
        # Separate windows keep the synthetic route schedule physically feasible.
        windows = [[9, 11], [12, 14], [15, 18]]
        refs = [f"P{i + 1:02}" for i in range(count)]
        days = [{"day": day, "activities": [
            {"id": ref, "purpose": "Visit a cultural attraction", "duration": 60,
             "uncertainty": "medium", "window": windows[i]}
            for i, ref in enumerate(refs[(day - 1) * 3:day * 3])]}
            for day in range(1, (count + 2) // 3 + 1)]
        model = ScriptedChatModel(responses=[
            AIMessage(content="", tool_calls=[{"id": "s", "name": "update_planning_skeleton",
                "args": {"days": days}}]),
            AIMessage(content="", tool_calls=[{"id": "o", "name": "submit_planner_outcome",
                "args": {"status": "incomplete", "summary": "Review the plan"}}]),
            AIMessage(content="Done")])
        return dict(model=model, trip_reader=SqlAlchemyTripFactsReader(f),
            place_reader=InMemoryPlaceEvidenceReader({brief.destination: places}),
            geo_provider=LocalPlaces(), routing_provider=LocalRoutes(),
            **integration.product_planner_options())

    monkeypatch.setattr(integration, "compose_next", composition)
    run = enqueue(product, "walking-control-001")
    execute_claim(factory, claim(factory), "worker-one", Event())
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers)
    assert status.status_code == 200, status.text
    return status.json(), route_calls


@pytest.mark.parametrize("variant,walking,distance,price,maximum,constraint_kind,expected,admitted", [
    ("A", False, 500, 10, 150, "budget_ceiling", Status.SATISFIED, True),
    ("B", True, 500, 10, 150, "walk_limit", Status.INSUFFICIENT_DATA, False),
    ("C", True, 2370, 10, 150, "walk_limit", Status.INSUFFICIENT_DATA, False),
    ("D", True, 3000, 10, 150, "walk_limit", Status.VIOLATED, False),
    ("E", True, None, 10, 150, "walk_limit", Status.INSUFFICIENT_DATA, False),
    ("F", False, 500, None, 150, "budget_ceiling", Status.INSUFFICIENT_DATA, True),
    ("G", False, 500, 25, 5, "budget_ceiling", Status.VIOLATED, False),
])
def test_chicago_product_constraint_matrix(product, monkeypatch, variant, walking, distance,
                                           price, maximum, constraint_kind, expected, admitted):
    scenario, _ = _new_trip(product, walking=walking, maximum=maximum)
    factory, client, headers, trip, _ = scenario
    brief = _brief(scenario)
    assert brief.participant_count == 2
    walks = [c for c in brief.hard_constraints if c.kind == "walk_limit"]
    assert len(walks) == int(walking)
    if walking:
        assert walks[0].params["max_km_per_day"] == LIMIT_KM
    candidate = _candidate(brief, distance, price=price)
    states = {c.status for c in candidate.result.validation.constraint_evaluations
              if c.kind == constraint_kind}
    assert states == {expected}, candidate.result.validation
    policy = workspace_eligibility(candidate, brief)
    assert policy.eligible is admitted, policy
    if walking:
        assert "CONSTRAINT_REJECTED" in policy.blocking_codes
        code = "HARD_CONSTRAINT_WALK_LIMIT" if expected is Status.VIOLATED else "HARD_CONSTRAINT_UNVERIFIED_WALK_LIMIT"
        assert code in policy.blocking_codes
    elif variant == "F":
        assert "required_budget_unverified" in policy.review_codes
    elif variant == "G":
        assert "CONSTRAINT_REJECTED" in policy.blocking_codes
    status, route_calls = _run_worker(scenario, monkeypatch, distance=distance, price=price)
    assert status["state"] == ("succeeded" if admitted else "blocked"), status
    with factory() as db:
        plan = db.get(Plan, trip["plan_id"])
        items = list(db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id)))
        assert bool(items) is admitted
        assert bool(plan.planning_publication) is admitted
    if variant != "G":
        # Every route-ready variant made a synthetic routing operation; even
        # successful directional route evidence cannot prove whole-day walking.
        assert route_calls
    if admitted:
        workspace = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers).json()
        assert len(workspace["projection"]) == 2
        assert workspace["projection"][1]["evidence"]["incoming_route"]["state"] == "verified"
        if variant == "F":
            assert all(p["evidence"]["price"]["state"] == "unverified" for p in workspace["projection"])
            assert "required_budget_unverified" in workspace["planning"]["review_categories"]
            report = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=headers).json()
            assert report["validation_status"] == "blocked"


def test_custom_interest_does_not_become_a_required_anchor(product):
    scenario, _ = _new_trip(product)
    brief = _brief(scenario)
    selections = brief.soft_preferences.interest_selections
    assert any(x["kind"] == "custom" and x["label"] == CUSTOM_INTEREST for x in selections)
    assert requirements_from_goal(FIXTURE_GOAL) == ()
    candidate = _candidate(brief, 500)
    assert not candidate.requirements and workspace_eligibility(candidate, brief).eligible
    # The product request has no caller-owned structured requirements; as a
    # contrast, an explicit required place invokes the real independent check.
    required = _candidate(brief, 500, requirements=(GoalRequirement("activity", CUSTOM_INTEREST),))
    assert any(c.status is not Status.SATISFIED for c in required.result.completion_checks)
    policy = workspace_eligibility(required, brief)
    assert not policy.eligible and "REQUIRED_CHECK_UNRESOLVED" in policy.blocking_codes


def test_final_validation_legacy_scope_does_not_silently_become_transfer_scope(product, monkeypatch):
    scenario, member = _new_trip(product)
    factory, client, headers, trip, _ = scenario
    status, _ = _run_worker(scenario, monkeypatch)
    assert status["state"] == "succeeded", status
    # Obtain a legitimately published plan before adding a new constraint. No
    # bypass of the initial admission policy and no resetting needs_refresh.
    response = client.post(f"/api/trips/{trip['id']}/constraints", headers=member,
        json={"kind": "walk_limit", "params": {"max_km_per_day": LIMIT_KM},
              "importance": "required", "visibility": "planning_only"})
    assert response.status_code == 200, response.text
    for distance, expected_code in [(500, "walking_distance_unknown"), (2370, "walking_distance_unknown"), (3000, "walk_limit"),
                                    (None, "walking_distance_unknown")]:
        with factory.begin() as db:
            plan = db.get(Plan, trip["plan_id"])
            route_item = db.scalar(select(PlanItem).where(PlanItem.plan_id == plan.id,
                PlanItem.incoming_route.is_not(None)))
            assert route_item.incoming_route
            # Isolate one field of the bound, synthetic route evidence. Current
            # geometry, identities, schedule and duration stay unchanged.
            route_item.incoming_route = {**route_item.incoming_route, "walking_m": distance}
            db.flush()
            report = validate_current_plan(db, db.get(Trip, trip["id"]), plan)
            walking_codes = {i["code"] for i in report["blocking_issues"]} & {
                "walk_limit", "walking_distance_unknown"}
            assert walking_codes == ({expected_code} if expected_code else set()), report


def test_paris_provisional_control_matches_retained_evidence_categories(product, monkeypatch):
    """Synthetic control inspired by the 5-activity, 2-day Stage B snapshot.

    No historical input values, venue identities, or provider facts replayed.
    """
    scenario, _ = _new_trip(product, city="Paris", two_days=True, maximum=None, ideal=180)
    factory, client, headers, trip, _ = scenario
    brief = _brief(scenario)
    assert not any(c.kind == "budget_ceiling" for c in brief.hard_constraints)
    status, route_calls = _run_worker(scenario, monkeypatch, count=5, unknown_hours=3, price=None)
    assert status["state"] == "succeeded", status
    url = f"/api/plans/{trip['plan_id']}/workspace"
    workspace = client.get(url, headers=headers).json()
    assert workspace["planning"]["planner_outcome"] == "incomplete"
    assert workspace["planning"]["admission"] == "provisional"
    assert {"opening_hours_unverified", "price_unverified"} <= set(workspace["planning"]["review_categories"])
    evidence = [p["evidence"] for p in workspace["projection"]]
    assert len(evidence) == 5 and route_calls
    assert sum(r["incoming_route"]["state"] == "verified" for r in evidence) == 3
    assert all(r["price"]["state"] == "unverified" for r in evidence)
    assert sum(r["opening_hours"]["state"] == "verified_open" for r in evidence) == 2
    with factory() as db:
        plan = db.get(Plan, trip["plan_id"])
        assert plan.planning_publication["required_budget"] is False
        assert plan.planning_publication["opening_hours_required"] is True
        assert plan.estimated_total_per_person is None
    report = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=headers).json()
    assert report["validation_status"] == "blocked"
    assert any(i["code"] == "opening_hours_unverified" for i in report["blocking_issues"])
    assert not any(i.get("category") == "group_budget_range" for i in report["blocking_issues"])
    first = workspace["projection"][0]
    edit = client.post(f"/api/plans/{trip['plan_id']}/card-operations",
        headers={**headers, "Idempotency-Key": "paris-edit-control"},
        json={"operations": [{"action": "replace_activity_card", "card_id": first["activity_card_id"],
            "expected_version": first["activity_card_version"], "patch": {"title": "Edited synthetic venue"}}]})
    assert edit.status_code == 200, edit.text
    after = client.get(url, headers=headers).json()
    assert after["itinerary_revision"] > workspace["itinerary_revision"]
    assert {r["activity_card_id"] for r in after["projection"]} == {
        r["activity_card_id"] for r in workspace["projection"]}
    assert after["projection"][1]["evidence"]["incoming_route"]["state"] != "verified"
    assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=headers).status_code == 409
