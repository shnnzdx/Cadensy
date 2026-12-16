"""Synthetic mechanism checks for PA-03B optimization and independent validation."""

from datetime import date
from dataclasses import replace
from threading import Event
from threading import Thread
from types import SimpleNamespace

from app.agents.planner_agent.contracts import (
    AnonymousMemberPreference, AuthoritativePlanSummary, DraftActivity, DraftDay,
    DraftItinerary, FactProvenance, FactSourceKind, HardConstraintSpec,
    ExecutionTerminationReason, FlexibleConstraintSpec, PlaceEvidence, ProtectedCommitment, RouteEvidence, SoftPreferenceSummary,
    TransportMode, TripPlanningBrief, PlanningSkeleton,
)
from app.agents.planner_agent.optimization import (
    OptimizationProblem, OptimizationStatus, optimize_itinerary,
)
from app.agents.planner_agent.validator import validate_draft_itinerary
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools


D1 = date(2027, 3, 1)
D2 = date(2027, 3, 2)


def place(pid, *, lat=41.0, lon=-87.0, opens=9.0, closes=19.0, price=10.0):
    return PlaceEvidence(
        place_id=pid, name=pid, destination="Chicago", category="museum",
        address="Chicago", latitude=lat, longitude=lon, price_per_person=price,
        duration_min=60, opens_hour=opens, closes_hour=closes,
        opening_hours_text=None, is_meal_venue=False, tags=("museum",),
        provenance=FactProvenance(FactSourceKind.DETERMINISTIC_FIXTURE, pid),
    )


def brief(*, anchors=(), hard=(), pace="balanced", start=D1, end=D2):
    return TripPlanningBrief(
        trip_id="trip", trip_name="test", destination="Chicago",
        start_date=start, end_date=end, currency="USD", participant_count=1,
        hard_constraints=tuple(hard), protected_commitments=tuple(anchors),
        soft_preferences=SoftPreferenceSummary(interests=("museum",)),
        member_preferences=(AnonymousMemberPreference("member_1", travel_style=pace),),
        authoritative_plan=AuthoritativePlanSummary("plan", revision=3),
    )


def route(origin, destination, minutes=20):
    return RouteEvidence(
        route_evidence_id=f"route-{origin}-{destination}",
        origin_place_id=origin, destination_place_id=destination,
        origin_lat=41.0, origin_lon=-87.0, destination_lat=41.0,
        destination_lon=-87.0, direction_key=f"{origin}->{destination}:walk",
        mode=TransportMode.WALK, route_distance_m=1000,
        estimated_duration_sec=minutes * 60, provider="fixture",
        retrieval_timestamp="2027-02-01T00:00:00Z", walking_distance_m=1000,
    )


def test_cross_day_heuristic_and_solver_keep_selected_candidates():
    places = {pid: place(pid, lon=-87.0 if pid.startswith("north") else -87.7)
              for pid in ("north_a", "north_b", "south_a", "south_b")}
    problem = OptimizationProblem(brief(), places, {}, None,
                                  {pid: "selected" for pid in places})
    heuristic = optimize_itinerary(problem, use_solver=False)
    solver = optimize_itinerary(problem, use_solver=True, deadline_seconds=2)
    assert heuristic.draft is not None
    assert solver.status in {OptimizationStatus.OPTIMAL, OptimizationStatus.FEASIBLE}
    assert solver.draft is not None
    for result in (heuristic, solver):
        assert {a.place_id for d in result.draft.days for a in d.activities} == set(places)
        assert len(result.draft.days) == 2
        assert result.route_edges_considered < len(places) * (len(places) - 1)
        assert result.route_verification_needed
        assert not validate_draft_itinerary(
            brief=problem.brief, draft=result.draft, verified_places=places,
            current_optimization_fingerprint=problem.fingerprint,
        ).is_valid  # no directional route proof


def test_protected_anchor_remains_read_only_and_combined_route_is_checked():
    anchor = ProtectedCommitment("booked", D1, 12.0, 60, "Booked", "Chicago", "booked",
                                 price_per_person=30, price_source="verified", currency="USD",
                                 latitude=41.0, longitude=-87.0)
    p = place("new", price=10)
    b = brief(anchors=(anchor,), start=D1, end=D1)
    b = TripPlanningBrief(**{**b.__dict__,
                             "soft_preferences": SoftPreferenceSummary(interests=("museum",), ideal_budget_per_person=20)})
    problem = OptimizationProblem(b, {"new": p}, {}, None, {"new": "selected"})
    result = optimize_itinerary(problem, use_solver=True)
    assert result.draft is not None
    assert all(a.place_id != "booked" for d in result.draft.days for a in d.activities)
    assert ("new", "booked") in result.route_verification_needed or ("booked", "new") in result.route_verification_needed
    missing = validate_draft_itinerary(
        brief=b, draft=result.draft, verified_places={"new": p},
        current_optimization_fingerprint=problem.fingerprint,
    )
    assert "PROTECTED_ROUTE_UNVERIFIED" in {f.code for f in missing.findings}
    direction = result.route_verification_needed[0]
    r = route(*direction, minutes=10)
    with_route = OptimizationProblem(b, {"new": p}, {r.route_evidence_id: r}, None,
                                     {"new": "selected"})
    repaired = optimize_itinerary(with_route, use_solver=True)
    report = validate_draft_itinerary(
        brief=b, draft=repaired.draft, verified_places={"new": p},
        route_evidence_by_id=with_route.routes,
        current_optimization_fingerprint=with_route.fingerprint,
    )
    assert report.is_valid, report.findings
    assert report.known_cost_per_person == 40
    assert report.checked_activity_count == 1  # protected item not recreated


def test_missing_anchor_time_and_hard_budget_unknown_never_certify():
    no_time = ProtectedCommitment("booked", D1, None, 60, "Booked", "Chicago", "booked")
    problem = OptimizationProblem(brief(anchors=(no_time,), start=D1, end=D1),
                                  {"new": place("new")}, {}, None, {})
    result = optimize_itinerary(problem)
    assert result.status is OptimizationStatus.UNKNOWN
    assert result.draft is None
    budget = HardConstraintSpec("budget", "budget_ceiling", {"max_total_per_person": 20}, "budget")
    unknown = OptimizationProblem(brief(hard=(budget,), start=D1, end=D1),
                                  {"new": place("new", price=None)}, {}, None,
                                  {"new": "selected"})
    result = optimize_itinerary(unknown, use_solver=True)
    assert "hard_budget_upper_bound_unverified" in result.provisional_reasons
    report = validate_draft_itinerary(
        brief=unknown.brief, draft=result.draft, verified_places=unknown.places,
        current_optimization_fingerprint=unknown.fingerprint,
    )
    assert not report.is_valid


def test_stale_result_and_cancelled_solver_do_not_certify():
    p = place("new")
    problem = OptimizationProblem(brief(start=D1, end=D1), {"new": p}, {}, None, {})
    result = optimize_itinerary(problem, use_solver=False)
    stale = validate_draft_itinerary(
        brief=problem.brief, draft=result.draft, verified_places=problem.places,
        current_optimization_fingerprint="changed",
    )
    assert "STALE_OPTIMIZATION_RESULT" in {f.code for f in stale.findings}
    cancelled = Event()
    cancelled.set()
    result = optimize_itinerary(problem, use_solver=True, cancel_event=cancelled)
    assert result.status is OptimizationStatus.UNKNOWN


def test_no_candidate_slot_is_current_pool_infeasible_only():
    problem = OptimizationProblem(brief(start=D1, end=D1),
                                  {"closed": place("closed", opens=21.0, closes=23.0)},
                                  {}, None, {"closed": "selected"})
    result = optimize_itinerary(problem, use_solver=True)
    assert result.status is OptimizationStatus.INFEASIBLE
    assert result.draft is None
    assert any("selected_candidate" in blocker for blocker in result.blockers)


def test_date_specific_hours_and_pace_change_schedule_density():
    limited = place("limited")
    limited = PlaceEvidence(**{
        **limited.__dict__, "opening_hours_text": "Mo 09:00-17:00; Tu off",
    })
    places = {"limited": limited, **{f"p{i}": place(f"p{i}") for i in range(5)}}
    relaxed = OptimizationProblem(brief(pace="relaxed"), places, {}, None,
                                  {"limited": "selected"})
    full = OptimizationProblem(brief(pace="full schedule"), places, {}, None,
                               {"limited": "selected"})
    r = optimize_itinerary(relaxed, use_solver=False)
    f = optimize_itinerary(full, use_solver=False)
    assert r.draft is not None and f.draft is not None
    assert next(d.day_date for d in r.draft.days for a in d.activities
                if a.place_id == "limited") == D1
    assert max(len(d.activities) for d in f.draft.days) >= max(len(d.activities) for d in r.draft.days)


def test_known_directional_route_rejects_impossible_anchor_transition():
    anchor = ProtectedCommitment("booked", D1, 12.0, 60, "Booked", "Chicago", "booked",
                                 price_per_person=30, price_source="verified", currency="USD")
    p = place("new")
    r = route("new", "booked", minutes=180)
    b = brief(anchors=(anchor,), start=D1, end=D1)
    problem = OptimizationProblem(b, {"new": p}, {r.route_evidence_id: r}, None,
                                  {"new": "selected"})
    result = optimize_itinerary(problem, use_solver=True)
    assert result.draft is not None
    activity = result.draft.days[0].activities[0]
    assert activity.start_hour >= 13 or activity.start_hour + 1 + 3 <= 12


def test_runtime_tool_installs_candidate_without_mutating_authoritative_plan():
    class Reader:
        def read_trip_brief(self, *, trip_id, actor_membership_id):
            assert trip_id == "trip" and actor_membership_id == "member"
            return brief(start=D1, end=D1)

    workspace = PlanningWorkspace("run", "trip", "member")
    workspace.evidence_by_place_id["new"] = place("new")
    tools = build_planner_tools(workspace=workspace, trip_reader=Reader(), place_reader=object())
    optimize = next(t for t in tools if t.name == "optimize_itinerary")
    response = optimize.invoke({"use_solver": False})
    assert response["draft_updated"]
    assert response["status"] == "feasible"
    assert workspace.draft_itinerary is not None
    assert workspace.optimization_fingerprint == workspace.draft_itinerary.optimization_source_fingerprint
    assert workspace.brief.authoritative_plan.revision == 3


def test_protected_hard_constraint_and_plan_revision_cannot_be_bypassed():
    anchor = ProtectedCommitment("booked", D1, 12.0, 60, "Booked", "Chicago", "booked",
                                 price_per_person=30, price_source="verified", currency="USD")
    window = HardConstraintSpec("window", "time_window",
                                {"earliest_hour": 13.0}, "afternoon only")
    b = brief(anchors=(anchor,), hard=(window,), start=D1, end=D1)
    empty_day = DraftItinerary("Chicago", "USD", (DraftDay(1, D1, "", ()),),
                               None, False)
    latest = brief(anchors=(anchor,), hard=(window,), start=D1, end=D1)
    report = validate_draft_itinerary(
        brief=b, draft=empty_day, verified_places={},
        current_brief=latest, require_current_brief=True,
    )
    assert "PROTECTED_HARD_CONSTRAINT" in {f.code for f in report.findings}
    changed = TripPlanningBrief(**{**latest.__dict__,
                                   "authoritative_plan": AuthoritativePlanSummary("plan", revision=4)})
    stale = validate_draft_itinerary(
        brief=b, draft=empty_day, verified_places={},
        current_brief=changed, require_current_brief=True,
    )
    assert "STALE_AUTHORIZED_TRIP_FACTS" in {f.code for f in stale.findings}


def test_independent_synthetic_comparison_has_real_route_gain():
    from evals.planner.optimization_synthetic import run

    baseline, heuristic, solver = run()["results"]
    assert not baseline["independently_valid"]
    assert heuristic["independently_valid"] and solver["independently_valid"]
    assert heuristic["travel_minutes_from_cached_routes"] < baseline["travel_minutes_from_cached_routes"]
    assert solver["travel_minutes_from_cached_routes"] <= heuristic["travel_minutes_from_cached_routes"]
    assert all(x["route_requests"] == 0 for x in (baseline, heuristic, solver))


def test_route_tool_uses_authorized_protected_anchor_coordinates():
    anchor = ProtectedCommitment("booked", D1, 12.0, 60, "Booked", "Chicago", "booked",
                                 price_per_person=30, price_source="verified", currency="USD",
                                 latitude=41.0, longitude=-87.0)

    class Reader:
        def read_trip_brief(self, *, trip_id, actor_membership_id):
            return brief(anchors=(anchor,), start=D1, end=D1)

    class Router:
        def get_route(self, **kwargs):
            assert kwargs["origin_place_id"] == "booked"
            assert kwargs["origin_lat"] == 41.0
            return SimpleNamespace(route=route("booked", "new"), status="ok",
                                   errors=(), message="ok", deduplicated_from_cache=True)

    ws = PlanningWorkspace("run", "trip", "member")
    ws.evidence_by_place_id["new"] = place("new")
    tools = build_planner_tools(workspace=ws, trip_reader=Reader(),
                                place_reader=object(), research_router=Router())
    get_route = next(t for t in tools if t.name == "get_route")
    response = get_route.invoke({"origin_place_id": "booked",
                                 "destination_place_id": "new"})
    assert response["route_evidence_id"] == "route-booked-new"
    assert "route-booked-new" in ws.route_evidence_by_id


def test_solver_deadline_and_in_progress_stop_search(monkeypatch):
    from ortools.sat.python import cp_model

    places = {pid: place(pid) for pid in ("a", "b", "c", "d")}
    problem = OptimizationProblem(brief(), places, {}, None, {})
    timed = optimize_itinerary(problem, use_solver=True, deadline_seconds=0.0001)
    assert timed.status is OptimizationStatus.UNKNOWN
    assert timed.draft is None or timed.draft.optimization_source_fingerprint == problem.fingerprint

    started = Event()
    stopped = Event()
    cancel = Event()

    class BlockingSolver:
        def __init__(self):
            self.parameters = SimpleNamespace()

        def solve(self, _model):
            started.set()
            assert stopped.wait(1.0), "stop_search was not called during cancellation"
            return cp_model.UNKNOWN

        def stop_search(self):
            stopped.set()

    monkeypatch.setattr(cp_model, "CpSolver", BlockingSolver)
    output = []
    started_at = __import__("time").monotonic()
    thread = Thread(target=lambda: output.append(optimize_itinerary(
        problem, use_solver=True, deadline_seconds=2.0, cancel_event=cancel)))
    thread.start()
    assert started.wait(1.0)
    cancel.set()
    thread.join(2.0)
    assert not thread.is_alive()
    assert stopped.is_set()
    assert output[0].status is OptimizationStatus.UNKNOWN
    assert __import__("time").monotonic() - started_at < 0.75


def test_departure_specific_route_is_not_reused_on_another_day():
    a, b = place("a"), place("b")
    old = replace(route("a", "b"), departure_time_iso="2027-03-01T10:00:00-06:00")
    problem = OptimizationProblem(brief(start=D2, end=D2), {"a": a, "b": b},
                                  {old.route_evidence_id: old}, None,
                                  {"a": "selected", "b": "selected"})
    result = optimize_itinerary(problem, use_solver=False)
    assert result.route_verification_needed
    assert not validate_draft_itinerary(
        brief=problem.brief, draft=result.draft, verified_places=problem.places,
        route_evidence_by_id=problem.routes,
        current_optimization_fingerprint=problem.fingerprint,
    ).is_valid


def test_adaptive_grid_preserves_exact_protected_time():
    fixed = ProtectedCommitment("booked", D1, 12 + 7 / 60, 53,
                                "Booked", "Chicago", "booked",
                                price_per_person=20, price_source="verified", currency="USD")
    problem = OptimizationProblem(brief(anchors=(fixed,), start=D1, end=D1),
                                  {"new": place("new")}, {}, None,
                                  {"new": "selected"})
    result = optimize_itinerary(problem, use_solver=False)
    assert result.time_granularity_min == 5
    assert result.draft is not None
    assert problem.brief.protected_commitments[0].start_hour == 12 + 7 / 60
    assert all(a.place_id != "booked" for d in result.draft.days for a in d.activities)


def test_protected_price_in_other_currency_does_not_satisfy_hard_budget():
    foreign = ProtectedCommitment("booked", D1, 12.0, 60, "Booked", "Chicago", "booked",
                                  price_per_person=10, price_source="verified", currency="EUR")
    ceiling = HardConstraintSpec("budget", "budget_ceiling",
                                 {"max_total_per_person": 100}, "budget")
    b = brief(anchors=(foreign,), hard=(ceiling,), start=D1, end=D1)
    draft = DraftItinerary("Chicago", "USD", (DraftDay(1, D1, "", ()),), None, True)
    report = validate_draft_itinerary(brief=b, draft=draft, verified_places={})
    assert not report.is_valid
    assert "PROTECTED_COMMITMENTS_NOT_IN_DRAFT" in {f.code for f in report.errors}
    assert report.unknown_price_count == 1


def test_explicit_travel_goal_precedes_soft_interest_when_slots_conflict():
    window = HardConstraintSpec("window", "time_window",
                                {"earliest_hour": 9, "latest_hour": 10}, "morning")
    b = brief(hard=(window,), start=D1, end=D1)
    b = TripPlanningBrief(**{**b.__dict__,
                             "soft_preferences": SoftPreferenceSummary(interests=("food", "art", "nature"))})
    museum = place("museum")
    cafe = PlaceEvidence(**{**place("cafe").__dict__,
                            "category": "food", "tags": ("food", "art", "nature")})
    skeleton = PlanningSkeleton(("See a museum",), (), required_experiences=("museum",))
    problem = OptimizationProblem(b, {"museum": museum, "cafe": cafe}, {}, skeleton, {})
    for use_solver in (False, True):
        result = optimize_itinerary(problem, use_solver=use_solver)
        assert result.draft is not None
        assert [a.place_id for d in result.draft.days for a in d.activities] == ["museum"]


def test_cp_sat_recovers_schedule_the_heuristic_greedy_pass_misses():
    window = HardConstraintSpec("window", "time_window",
                                {"earliest_hour": 9, "latest_hour": 10}, "one hour")
    base = brief(hard=(window,), start=D1, end=D1)
    goal = place("goal", opens=9, closes=10)
    goal = PlaceEvidence(**{**goal.__dict__, "duration_min": 30,
                            "category": "history", "tags": ("history",)})
    selected = place("selected", opens=9, closes=9.5)
    selected = PlaceEvidence(**{**selected.__dict__, "duration_min": 30,
                                "category": "cafe", "tags": ("cafe",)})
    skeleton = PlanningSkeleton(("See history",), (), required_experiences=("history",))
    edge = route("selected", "goal", minutes=0)
    problem = OptimizationProblem(base, {"goal": goal, "selected": selected},
                                  {edge.route_evidence_id: edge}, skeleton,
                                  {"selected": "selected"})
    heuristic = optimize_itinerary(problem, use_solver=False)
    heuristic_default = optimize_itinerary(problem)
    solver = optimize_itinerary(problem, use_solver=True, deadline_seconds=5)
    assert heuristic.draft is None
    assert heuristic_default.status is OptimizationStatus.UNKNOWN
    assert heuristic_default.draft is None
    assert solver.draft is not None
    assert solver.status in {OptimizationStatus.OPTIMAL, OptimizationStatus.FEASIBLE}
    report = validate_draft_itinerary(
        brief=problem.brief, draft=solver.draft, verified_places=problem.places,
        route_evidence_by_id=problem.routes,
        current_optimization_fingerprint=problem.fingerprint,
    )
    assert report.is_valid, report.findings
    assert {(a.place_id, a.start_hour) for d in solver.draft.days for a in d.activities} == {
        ("selected", 9.0), ("goal", 9.5)}


def test_hard_budget_is_shared_by_heuristic_and_cp_sat_and_unknown_stays_unknown():
    ceiling = HardConstraintSpec("budget", "budget_ceiling",
                                 {"max_total_per_person": 15}, "budget")
    ps = {"cheap": place("cheap", price=10), "expensive": place("expensive", price=20)}
    problem = OptimizationProblem(brief(hard=(ceiling,), start=D1, end=D1), ps, {}, None,
                                  {"cheap": "selected", "expensive": "candidate"})
    for use_solver in (False, True):
        result = optimize_itinerary(problem, use_solver=use_solver, deadline_seconds=5)
        assert result.draft is not None
        assert {a.place_id for d in result.draft.days for a in d.activities} == {"cheap"}
    unknown = OptimizationProblem(problem.brief, {"cheap": place("cheap", price=None)}, {}, None,
                                  {"cheap": "selected"})
    result = optimize_itinerary(unknown, use_solver=True, deadline_seconds=5)
    assert result.draft is not None
    assert result.status is OptimizationStatus.UNKNOWN
    report = validate_draft_itinerary(
        brief=unknown.brief, draft=result.draft, verified_places=unknown.places,
        current_optimization_fingerprint=unknown.fingerprint,
    )
    assert any(x.status.value == "insufficient_data" for x in report.constraint_evaluations)


def test_common_seven_day_option_pool_stays_under_solver_limit():
    ps = {f"p{i}": place(f"p{i}") for i in range(12)}
    problem = OptimizationProblem(brief(start=D1, end=date(2027, 3, 7)), ps, {}, None, {})
    from app.agents.planner_agent.optimization import _options
    options, _ = _options(problem)
    assert len(options) <= 400


def test_narrow_opening_window_survives_bounded_sampling_for_both_engines():
    narrow = replace(place("narrow", opens=9.0, closes=20.0),
                     opening_hours_text="Mo 10:00-11:00")
    problem = OptimizationProblem(brief(start=D1, end=D1), {"narrow": narrow}, {}, None, {})

    heuristic = optimize_itinerary(problem, use_solver=False)
    solver = optimize_itinerary(problem, use_solver=True, deadline_seconds=2.0)

    for result in (heuristic, solver):
        assert result.draft is not None, result
        activity = result.draft.days[0].activities[0]
        assert activity.place_id == "narrow"
        assert activity.start_hour == 10.0
        assert activity.duration_min == 60
        assert validate_draft_itinerary(
            brief=problem.brief,
            draft=result.draft,
            verified_places=problem.places,
            current_optimization_fingerprint=problem.fingerprint,
        ).is_valid


def test_limited_start_sample_preserves_segments_and_anchor_adjacency():
    from app.agents.planner_agent.optimization import _sample_feasible_starts

    sampled, limited = _sample_feasible_starts(
        [540, 545, 550, 660, 665, 670], step_min=5, anchor_targets=[540]
    )

    assert limited
    assert 540 in sampled  # closest legal pre-anchor position
    assert any(540 <= minute <= 550 for minute in sampled)
    assert any(660 <= minute <= 670 for minute in sampled)  # second opening segment


def test_solver_infeasibility_on_limited_time_sample_is_only_unknown(monkeypatch):
    from app.agents.planner_agent import optimization

    problem = OptimizationProblem(
        brief(start=D1, end=D1), {"wide": place("wide", opens=9, closes=19)}, {}, None, {}
    )
    monkeypatch.setattr(
        optimization, "_solve",
        lambda *_args, **_kwargs: (OptimizationStatus.INFEASIBLE, []),
    )

    result = optimize_itinerary(problem, use_solver=True)

    assert result.status is OptimizationStatus.UNKNOWN
    assert result.draft is None
    assert "time_domain_sampling_incomplete" in result.blockers
    assert any(gap.startswith("time_sampling_limited:") for gap in result.provisional_reasons)


def test_quantifiable_flexible_time_window_is_scored_but_not_hardened():
    hard_window = HardConstraintSpec("hard-window", "time_window",
                                     {"earliest_hour": 9, "latest_hour": 11}, "available 9–11")
    preferred = FlexibleConstraintSpec("flex-window", "time_window",
                                       {"earliest_hour": 9.5, "latest_hour": 10.5}, "preferred 9:30–10:30")
    b = brief(hard=(hard_window,), start=D1, end=D1)
    b = TripPlanningBrief(**{**b.__dict__, "flexible_constraints": (preferred,)})
    problem = OptimizationProblem(b, {"new": place("new")}, {}, None, {})
    for use_solver in (False, True):
        result = optimize_itinerary(problem, use_solver=use_solver, deadline_seconds=5)
        assert result.draft is not None
        activity = result.draft.days[0].activities[0]
        assert 9.5 <= activity.start_hour <= 10.5
        report = validate_draft_itinerary(
            brief=b, draft=result.draft, verified_places=problem.places,
            current_optimization_fingerprint=problem.fingerprint,
        )
        assert not any(item.constraint_id == "flex-window" for item in report.constraint_evaluations)


def test_quantifiable_flexible_budget_ceiling_is_scored_but_remains_soft():
    preference = FlexibleConstraintSpec(
        "flex-budget", "budget_ceiling", {"max_total_per_person": 10}, "preferred budget", 15,
    )
    b = brief(start=D1, end=D1)
    b = TripPlanningBrief(**{**b.__dict__, "flexible_constraints": (preference,)})
    problem = OptimizationProblem(
        b, {"cheap": place("cheap", price=5), "luxury": place("luxury", price=30)},
        {}, None, {},
    )
    for use_solver in (False, True):
        result = optimize_itinerary(problem, use_solver=use_solver, deadline_seconds=5)
        assert result.draft is not None
        assert {a.place_id for d in result.draft.days for a in d.activities} == {"cheap"}
        report = validate_draft_itinerary(
            brief=b, draft=result.draft, verified_places=problem.places,
            current_optimization_fingerprint=problem.fingerprint,
        )
        assert not any(item.constraint_id == "flex-budget" for item in report.constraint_evaluations)


def test_optimized_draft_manual_replacement_keeps_required_route_validation():
    places = {pid: place(pid) for pid in ("new", "other")}
    route_problem = OptimizationProblem(brief(start=D1, end=D1), places, {}, None, {})
    optimized = optimize_itinerary(route_problem, use_solver=False).draft
    manual = DraftItinerary(optimized.destination, optimized.currency, optimized.days, None, True,
                            optimization_required_validation=optimized.optimization_required_validation)
    assert manual.optimization_source_fingerprint is None
    report = validate_draft_itinerary(
        brief=route_problem.brief, draft=manual, verified_places=route_problem.places,
        current_optimization_fingerprint=route_problem.fingerprint,
    )
    assert "ROUTE_EVIDENCE_MISSING" in {x.code for x in report.errors}


def test_evidence_and_skeleton_changes_during_optimization_reject_late_result(monkeypatch):
    from app.agents.planner_agent import tools as planner_tools

    class Reader:
        def read_trip_brief(self, *, trip_id, actor_membership_id):
            return brief(start=D1, end=D1)

    for change_skeleton in (False, True):
        workspace = PlanningWorkspace("run", "trip", "member")
        workspace.evidence_by_place_id["new"] = place("new")
        active_tools = build_planner_tools(workspace=workspace, trip_reader=Reader(),
                                           place_reader=object())
        optimize_tool = next(t for t in active_tools if t.name == "optimize_itinerary")
        real_optimize = optimize_itinerary

        def mutate_then_optimize(problem, **kwargs):
            if change_skeleton:
                workspace.planning_skeleton = PlanningSkeleton(("changed objective",), (), ())
            else:
                workspace.evidence_by_place_id["new"] = place("new", price=12)
            return real_optimize(problem, **kwargs)

        monkeypatch.setattr(planner_tools, "optimize_itinerary", mutate_then_optimize)
        response = optimize_tool.invoke({"use_solver": False})
        assert response["status"] == "stale"
        assert workspace.draft_itinerary is None
        monkeypatch.setattr(planner_tools, "optimize_itinerary", real_optimize)


def test_cancelled_optimizer_cannot_commit_a_late_draft(monkeypatch):
    from app.agents.planner_agent import tools as planner_tools

    class Lifecycle:
        def __init__(self):
            self._cancel_event = Event()
            self.clock = SimpleNamespace(remaining_seconds=lambda: 5.0)
            self.model_usage = SimpleNamespace(main_model_attempts=0)

        def commit_if_active(self, callback):
            if self._cancel_event.is_set():
                return False, None
            return True, callback()

    class Reader:
        def read_trip_brief(self, *, trip_id, actor_membership_id):
            return brief(start=D1, end=D1)

    lifecycle = Lifecycle()
    workspace = PlanningWorkspace("run", "trip", "member")
    workspace.evidence_by_place_id["new"] = place("new")
    active_tools = build_planner_tools(workspace=workspace, trip_reader=Reader(),
                                       place_reader=object(), lifecycle=lifecycle)
    optimize_tool = next(t for t in active_tools if t.name == "optimize_itinerary")
    entered, release = Event(), Event()
    real_optimize = optimize_itinerary

    def late_optimize(problem, **kwargs):
        entered.set()
        assert release.wait(2)
        return real_optimize(problem, **kwargs)

    monkeypatch.setattr(planner_tools, "optimize_itinerary", late_optimize)
    responses = []
    worker = Thread(target=lambda: responses.append(optimize_tool.invoke({"use_solver": False})))
    worker.start()
    assert entered.wait(1)
    lifecycle._cancel_event.set()
    release.set()
    worker.join(2)
    assert not worker.is_alive()
    assert responses[0]["status"] == "rejected"
    assert workspace.draft_itinerary is None


def test_protected_activity_cost_consumes_hard_budget_in_both_engines():
    anchor = ProtectedCommitment("booked", D1, 12.0, 60, "Booked", "Chicago", "booked",
                                 price_per_person=30, price_source="verified", currency="USD")
    ceiling = HardConstraintSpec("budget", "budget_ceiling",
                                 {"max_total_per_person": 35}, "budget")
    problem = OptimizationProblem(brief(anchors=(anchor,), hard=(ceiling,), start=D1, end=D1),
                                  {"new": place("new", price=10)}, {}, None, {"new": "selected"})
    heuristic = optimize_itinerary(problem, use_solver=False, deadline_seconds=5)
    solver = optimize_itinerary(problem, use_solver=True, deadline_seconds=5)
    assert heuristic.draft is None
    assert solver.status is OptimizationStatus.INFEASIBLE
    assert solver.draft is None


def test_snapshot_roundtrip_preserves_optimization_validation_lineage():
    from app.agents.planner_agent.snapshot import _deserialize_draft, _serialize_draft

    draft = DraftItinerary("Chicago", "USD", (DraftDay(1, D1, "", ()),), None, True,
                           optimization_required_validation=True)
    restored = _deserialize_draft(_serialize_draft(draft))
    assert restored.optimization_required_validation


def test_final_authorization_refresh_uses_bounded_lifecycle_reader_after_run_close():
    import asyncio
    from app.agents.planner_agent.contracts import ConcurrencyConfig, LifecycleConfig
    from app.agents.planner_agent.lifecycle import RunLifecycleController

    lifecycle = RunLifecycleController(
        lifecycle=LifecycleConfig(overall_deadline_seconds=2, finalization_reserve_seconds=0.5),
        concurrency=ConcurrencyConfig(max_sync_db_workers=1),
    )
    lifecycle.close_and_record_termination(
        ExecutionTerminationReason.NORMAL_COMPLETION
    )
    assert lifecycle.run_sync_db_blocking(lambda: "sync-read", allow_closed=True) == "sync-read"
    assert asyncio.run(lifecycle.run_sync_db(lambda: "async-read", allow_closed=True)) == "async-read"
    lifecycle.cleanup()
