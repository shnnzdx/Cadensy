"""PA-05G.2.4 focused offline regressions for:
- P0 Partial route evidence retention (6 explicit edge cases)
- P1 Pace-aware experience selection & scheduling (soft targets, required protection, short stops, personalization)
- P1 Typed intentional_free_time separated from genuine unfilled_slots
- P1 Bounded Draft-first early termination (actionable repair, no premature exit, sync/async parity)
- Offline before/after replay of G23-A..G23-D under network_fence()

STRICTLY OFFLINE: zero real LLM calls, zero real provider calls, zero paid requests.
"""

from __future__ import annotations

import asyncio
from dataclasses import replace as dc_replace
from datetime import date
import json
from pathlib import Path
import sys

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    EvidenceStatus,
    HardConstraintSpec,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    ProtectedCommitment,
    RouteEvidence,
    SoftPreferenceSummary,
    TransportMode,
    TripPlanningBrief,
    build_deepseek_chat_model,
    run_planner_agent,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_quality import assess, classify_result, experience
from app.agents.planner_agent.contracts import (
    ActivityIntent,
    DraftActivity,
    DraftDay,
    DraftItinerary,
    ExecutionTerminationReason,
    GoalRequirement,
    IntentionalFreeTimeSlot,
    PlannedLeg,
    PlanningDayIntent,
    PlanningSkeleton,
)
from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
from app.agents.planner_agent.tools import PlanningWorkspace
from app.agents.planner_agent.validator import validate_draft_itinerary
from evals.planner import pa05g22_eval as g22_eval
from evals.planner import pa05g23_eval as g23_eval
from evals.planner import pa05g24_offline_eval as g24_eval
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_cases import FrozenPlaceReader, FrozenRoutingProvider, FrozenTripReader
from evals.planner.pa05g1_eval import ENDPOINT, MODEL_CONFIG, _mock_chat_completion
from evals.planner.compact_fixture import compact_fixture_response
from evals.planner.pa05g2_fixtures import build_chicago_pool, build_lisbon_pool


def _make_chicago_route_problem(routes: dict[str, RouteEvidence]) -> tuple[PlanningWorkspace, OptimizationProblem]:
    chi_anchors, chi_pool, _ = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="g24-route",
        trip_name="Chicago Route Test",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec("b1", "budget_ceiling", {"max_total_per_person": 180.0, "currency": "USD"}, "Budget."),
        ),
    )
    ws = PlanningWorkspace(
        run_id="g24-r",
        trip_id=brief.trip_id,
        actor_membership_id="m",
        brief=brief,
        semantic_planning_enabled=True,
    )
    wanted = ["chi:art_institute", "chi:millennium_park", "chi:marquette_building", "chi:arch_center", "chi:chicago_riverwalk", "chi:mca_museum"]
    for pid in wanted:
        p = next(x for x in chi_pool if x.place_id == pid)
        ws.evidence_by_place_id[pid] = p
        ws.evidence_store.register_place_source(p)
        ws.candidate_decisions[pid] = "selected" if pid in {a.place_id for a in chi_anchors} else "shortlisted"
    ws.route_evidence_by_id.update(routes)
    ws.planning_skeleton = PlanningSkeleton(
        objectives=("Route test",),
        days=(
            PlanningDayIntent(
                day_date=date(2027, 5, 15),
                candidate_place_ids=("chi:art_institute", "chi:millennium_park", "chi:marquette_building"),
                activity_intents=(
                    ActivityIntent("chi:art_institute", "Req", 3, estimated_duration_min=120, uncertainty="medium"),
                    ActivityIntent("chi:millennium_park", "Park", 2, estimated_duration_min=60, uncertainty="medium"),
                    ActivityIntent("chi:marquette_building", "Lobby", 1, estimated_duration_min=30, uncertainty="high"),
                ),
            ),
            PlanningDayIntent(
                day_date=date(2027, 5, 16),
                candidate_place_ids=("chi:arch_center", "chi:chicago_riverwalk", "chi:mca_museum"),
                activity_intents=(
                    ActivityIntent("chi:arch_center", "Req", 3, preferred_start_hour=10.0, preferred_end_hour=12.0, estimated_duration_min=90, uncertainty="medium"),
                    ActivityIntent("chi:chicago_riverwalk", "Walk", 2, preferred_start_hour=12.0, preferred_end_hour=13.5, estimated_duration_min=60, uncertainty="medium"),
                    ActivityIntent("chi:mca_museum", "Museum", 1, preferred_start_hour=14.5, preferred_end_hour=16.5, estimated_duration_min=75, uncertainty="high"),
                ),
            ),
        ),
    )
    problem = OptimizationProblem(
        brief, ws.evidence_by_place_id, ws.route_evidence_by_id,
        ws.planning_skeleton, ws.candidate_decisions, ws.evidence_store,
    )
    return ws, problem


def test_p0_partial_route_evidence_retention_all_six_cases():
    """Cover all 6 required partial route evidence retention & safety cases."""
    _, _, chi_routes = build_chicago_pool()
    good_route = chi_routes[("chi:arch_center", "chi:chicago_riverwalk")]
    # Reversed direction route (chicago_riverwalk -> arch_center)
    reversed_route = dc_replace(
        good_route,
        route_evidence_id="route:reversed_only",
        origin_place_id="chi:chicago_riverwalk",
        destination_place_id="chi:arch_center",
    )
    # Stale/rejected route (wrong departure date)
    stale_route = dc_replace(
        good_route,
        route_evidence_id="route:stale_date",
        departure_time_iso="2027-05-10T11:30:00",
    )

    # Build baseline draft with 0 verified legs (4 missing legs total across 2 days)
    ws0, prob0 = _make_chicago_route_problem({})
    draft0 = optimize_itinerary(prob0, use_solver=False).draft
    assert draft0 is not None
    assert sum(len(d.planned_legs) for d in draft0.days) == 0

    def _mk_val(prob):
        return lambda d: validate_draft_itinerary(
            brief=prob.brief,
            draft=dc_replace(d, optimization_source_fingerprint=prob.fingerprint),
            verified_places=prob.places,
            evidence_store=prob.evidence_store,
            route_evidence_by_id=prob.routes,
            planning_skeleton=prob.skeleton,
            candidate_decisions=prob.decisions,
            current_optimization_fingerprint=prob.fingerprint,
            current_brief=prob.brief,
            require_current_brief=True,
        )

    # 1 & 2. One verified leg among multiple missing legs sharing ROUTE_EVIDENCE_MISSING -> ACCEPTED!
    ws1, prob1 = _make_chicago_route_problem({good_route.route_evidence_id: good_route})
    draft1 = optimize_itinerary(prob1, use_solver=False).draft
    assert draft1 is not None
    assert sum(len(d.planned_legs) for d in draft1.days) == 1
    e0 = experience(prob1, draft0)
    e1 = experience(prob1, draft1)
    assert e0["unverified_legs"] == 4 and e1["unverified_legs"] == 3
    assert e1["travel_minutes"] is None  # Missing legs NEVER fabricated as 0!
    ok1, reason1 = assess(ws1, prob1, draft0, draft1, _mk_val(prob1))
    assert ok1 is True and reason1 == "better_experience"

    # 3. Reversed/mismatched route identity -> NOT accepted as valid leg; existing draft preserved!
    ws_rev, prob_rev = _make_chicago_route_problem({reversed_route.route_evidence_id: reversed_route})
    bad_leg_draft = dc_replace(
        draft0,
        days=tuple(
            dc_replace(
                d,
                planned_legs=(PlannedLeg("chi:arch_center", "chi:chicago_riverwalk", TransportMode.WALK, reversed_route.route_evidence_id),)
                if d.day_date == date(2027, 5, 16) else (),
            )
            for d in draft0.days
        ),
    )
    ok_rev, reason_rev = assess(ws_rev, prob_rev, draft0, bad_leg_draft, _mk_val(prob_rev))
    assert ok_rev is False and reason_rev in {"new_safety_conflict", "preserve_existing"}

    # 4. Stale evidence (wrong applicable_date) -> NOT accepted!
    ws_stale, prob_stale = _make_chicago_route_problem({stale_route.route_evidence_id: stale_route})
    stale_leg_draft = dc_replace(
        draft0,
        days=tuple(
            dc_replace(
                d,
                planned_legs=(PlannedLeg("chi:arch_center", "chi:chicago_riverwalk", TransportMode.WALK, stale_route.route_evidence_id),)
                if d.day_date == date(2027, 5, 16) else (),
            )
            for d in draft0.days
        ),
    )
    ok_stale, reason_stale = assess(ws_stale, prob_stale, draft0, stale_leg_draft, _mk_val(prob_stale))
    assert ok_stale is False

    # 5. Route evidence revealing a real scheduling conflict (INSUFFICIENT_TRAVEL_TIME) -> VETOED!
    long_route = dc_replace(good_route, route_evidence_id="route:too_long", estimated_duration_sec=14400)  # 4 hours!
    ws_conf, prob_conf = _make_chicago_route_problem({long_route.route_evidence_id: long_route})
    tight_day2 = next(d for d in draft0.days if d.day_date == date(2027, 5, 16))
    a0, a1 = tight_day2.activities[0], tight_day2.activities[1]
    conflict_draft = dc_replace(
        draft0,
        days=tuple(
            dc_replace(
                d,
                activities=(
                    a0,
                    dc_replace(a1, start_hour=a0.start_hour + (a0.duration_min or 90) / 60.0 + 0.05),
                    *d.activities[2:],
                ),
                planned_legs=(PlannedLeg(a0.place_id, a1.place_id, TransportMode.WALK, long_route.route_evidence_id),),
            )
            if d.day_date == date(2027, 5, 16) else d
            for d in draft0.days
        ),
    )
    ok_conf, reason_conf = assess(ws_conf, prob_conf, draft0, conflict_draft, _mk_val(prob_conf))
    assert ok_conf is False and reason_conf == "new_safety_conflict"

    # 6. Never replace a superior draft (more priority coverage) merely because a weaker draft has additional route evidence!
    weaker_with_route = dc_replace(
        draft1,
        days=tuple(
            dc_replace(d, activities=tuple(a for a in d.activities if a.place_id != "chi:millennium_park"))
            if d.day_date == date(2027, 5, 15) else d
            for d in draft1.days
        ),
    )
    ok_weak, reason_weak = assess(ws1, prob1, draft0, weaker_with_route, _mk_val(prob1))
    assert ok_weak is False and reason_weak == "preserve_existing"


def test_p1_pace_aware_selection_relaxed_vs_full_and_required_protection():
    """Verify relaxed vs full schedule produce distinct densities from the same pool,
    short complementary stops fit, and required anchors are never dropped for pace."""
    lis_pool, lis_routes = build_lisbon_pool()
    places = {p.place_id: p for p in lis_pool}
    same_skeleton = PlanningSkeleton(
        objectives=("Compare relaxed vs full pace on identical candidate intents",),
        days=(
            PlanningDayIntent(
                day_date=date(2027, 6, 12),
                candidate_place_ids=(
                    "lis:alfama_lanes",
                    "lis:miradouro_santa_luzia",
                    "lis:mouraria_tasca",
                    "lis:miradouro_graca",
                    "lis:baixa_pombaline",
                ),
                activity_intents=(
                    ActivityIntent("lis:alfama_lanes", "Primary walk", 3, estimated_duration_min=110, uncertainty="medium"),
                    ActivityIntent("lis:miradouro_santa_luzia", "Short viewpoint", 2, estimated_duration_min=30, uncertainty="medium"),
                    ActivityIntent("lis:mouraria_tasca", "Lunch", 3, estimated_duration_min=75, uncertainty="high"),
                    ActivityIntent("lis:miradouro_graca", "Backup viewpoint", 1, estimated_duration_min=45, uncertainty="medium"),
                    ActivityIntent("lis:baixa_pombaline", "Backup walk", 1, estimated_duration_min=75, uncertainty="medium"),
                ),
            ),
            PlanningDayIntent(
                day_date=date(2027, 6, 13),
                candidate_place_ids=(
                    "lis:principe_real_food",
                    "lis:timeout_market",
                    "lis:lx_factory",
                    "lis:tile_museum",
                ),
                activity_intents=(
                    ActivityIntent("lis:principe_real_food", "Food walk", 3, estimated_duration_min=95, uncertainty="high"),
                    ActivityIntent("lis:timeout_market", "Second food hall", 2, estimated_duration_min=70, uncertainty="high"),
                    ActivityIntent("lis:lx_factory", "Creative district", 2, estimated_duration_min=105, uncertainty="medium"),
                    ActivityIntent("lis:tile_museum", "Backup museum", 1, estimated_duration_min=90, uncertainty="medium"),
                ),
            ),
        ),
    )
    decisions = {pid: "shortlisted" for d in same_skeleton.days for pid in d.candidate_place_ids}

    def _run_pace(style: str):
        brief = TripPlanningBrief(
            trip_id=f"pace-{style}",
            trip_name="Lisbon Pace Test",
            destination="Lisbon, Portugal",
            start_date=date(2027, 6, 12),
            end_date=date(2027, 6, 13),
            currency="EUR",
            participant_count=2,
            soft_preferences=SoftPreferenceSummary(interests=("historical neighborhoods", "local food", "photography"), travel_styles=(style,)),
            member_preferences=(AnonymousMemberPreference("slot-0", interests=("historical neighborhoods", "local food", "photography"), travel_style=style),),
        )
        ws = PlanningWorkspace(run_id=style, trip_id=brief.trip_id, actor_membership_id="m", brief=brief, semantic_planning_enabled=True)
        for pid in decisions:
            ws.evidence_by_place_id[pid] = places[pid]
            ws.evidence_store.register_place_source(places[pid])
        prob = OptimizationProblem(brief, ws.evidence_by_place_id, {}, same_skeleton, decisions, ws.evidence_store)
        return optimize_itinerary(prob, use_solver=False)

    res_relaxed = _run_pace("relaxed")
    res_full = _run_pace("full schedule")
    assert res_relaxed.draft is not None and res_full.draft is not None

    rel_count = sum(len(d.activities) for d in res_relaxed.draft.days)
    full_count = sum(len(d.activities) for d in res_full.draft.days)
    # Full schedule retains meaningfully more stops than relaxed from the identical candidate pool!
    assert full_count > rel_count
    # Relaxed day is not packed (<= 3 stops per day) and omits low-priority optional backups with reasons
    assert all(len(d.activities) <= 3 for d in res_relaxed.draft.days)
    assert len(res_relaxed.omitted_optional_reasons) >= 2
    # Short complementary stop (<45m) still fits on Day 1 relaxed!
    d1_ids = {a.place_id for a in res_relaxed.draft.days[0].activities}
    assert "lis:miradouro_santa_luzia" in d1_ids
    # Duplicate meal on Day 2 (timeout_market after principe_real_food) avoided under relaxed pace!
    d2_ids = {a.place_id for a in res_relaxed.draft.days[1].activities}
    assert not ({"lis:principe_real_food", "lis:timeout_market"} <= d2_ids)

    # Required ('selected') activities exceeding relaxed pace MUST ALL BE RETAINED with honest tradeoff!
    req_decisions = {
        "lis:alfama_lanes": "selected",
        "lis:baixa_pombaline": "selected",
        "lis:carmo_convent": "selected",
        "lis:tile_museum": "selected",
    }
    req_brief = TripPlanningBrief(
        trip_id="pace-req",
        trip_name="Required Exceeds Relaxed",
        destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12),
        end_date=date(2027, 6, 12),
        currency="EUR",
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(travel_styles=("relaxed",)),
        member_preferences=(AnonymousMemberPreference("slot-0", travel_style="relaxed"),),
    )
    req_ws = PlanningWorkspace(run_id="req", trip_id=req_brief.trip_id, actor_membership_id="m", brief=req_brief, semantic_planning_enabled=True)
    for pid in req_decisions:
        req_ws.evidence_by_place_id[pid] = places[pid]
        req_ws.evidence_store.register_place_source(places[pid])
    req_sk = PlanningSkeleton(
        objectives=("Keep all 4 required stops despite relaxed preference",),
        days=(
            PlanningDayIntent(
                day_date=date(2027, 6, 12),
                candidate_place_ids=tuple(req_decisions.keys()),
                activity_intents=tuple(
                    ActivityIntent(pid, "Required", 3, estimated_duration_min=90, uncertainty="medium")
                    for pid in req_decisions
                ),
            ),
        ),
    )
    req_prob = OptimizationProblem(req_brief, req_ws.evidence_by_place_id, {}, req_sk, req_decisions, req_ws.evidence_store)
    req_res = optimize_itinerary(req_prob, use_solver=False)
    assert req_res.draft is not None
    assert {a.place_id for d in req_res.draft.days for a in d.activities} == set(req_decisions.keys())
    assert any("exceed the preferred relaxed pace" in t for t in req_res.draft.tradeoffs)


def test_p1_intentional_free_time_positive_and_negative_validation():
    """Typed intentional_free_time must not trigger UNFILLED_PLANNING_NEEDS, must not hide
    mandatory requirements, and must remain distinct from genuine unfilled_slots."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="g24-free",
        trip_name="Free Time Test",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        soft_preferences=SoftPreferenceSummary(interests=("architecture",)),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("architecture",), travel_style="relaxed"),),
    )
    reqs = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )

    # Positive: intentional_free_time present, unfilled_slots empty -> NO UNFILLED_PLANNING_NEEDS!
    pos_args = {
        "objectives": ["Schedule both anchors with intentional open lunch and rest"],
        "days": [
            {
                "day_date": "2027-05-15",
                "theme": "Art & Open Afternoon",
                "candidate_place_ids": ["chi:art_institute"],
                "activity_intents": [
                    {"place_id": "chi:art_institute", "purpose": "Required museum", "priority": 3, "estimated_duration_min": 150, "uncertainty": "medium"},
                ],
                "intentional_free_time": [
                    {"kind": "meal_open", "window_label": "midday", "duration_min": 60, "note": "Unbooked lunch near the Loop"},
                    {"kind": "rest", "window_label": "afternoon", "duration_min": 90, "note": "Relaxed rest break"},
                ],
            },
            {
                "day_date": "2027-05-16",
                "theme": "Architecture & Flexible Evening",
                "candidate_place_ids": ["chi:arch_center"],
                "activity_intents": [
                    {"place_id": "chi:arch_center", "purpose": "Required architecture center", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                ],
                "intentional_free_time": [
                    {"kind": "flexible_exploration", "window_label": "afternoon", "note": "Open riverfront wander"},
                ],
            },
        ],
    }
    out_pos = g22_eval._run_scripted_arm_c(
        brief=brief,
        goal="Visit Art Institute of Chicago and Chicago Architecture Center.",
        requirements=reqs,
        public_planning_interests=("architecture",),
        pool=chi_pool,
        routes=chi_routes,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "ft1", "name": "update_planning_skeleton", "args": pos_args}]),
        ],
    )
    res_pos = out_pos["result"]
    assert res_pos.draft_itinerary is not None
    assert "UNFILLED_PLANNING_NEEDS" not in {f.code for f in res_pos.validation.errors}
    # Typed intentional_free_time projected onto DraftDay (with private free text scrubbed, kind & duration preserved)
    d1_free = res_pos.draft_itinerary.days[0].intentional_free_time
    assert len(d1_free) == 2
    assert d1_free[0].kind == "meal_open" and d1_free[0].duration_min == 60
    assert d1_free[0].note == ""  # Private member profile active -> free text scrubbed cleanly

    # Negative 1: Genuine unfilled_slots STILL emits UNFILLED_PLANNING_NEEDS!
    unfilled_args = json.loads(json.dumps(pos_args))
    unfilled_args["days"][0]["unfilled_slots"] = ["Must still find accessible wheelchair transport"]
    out_unf = g22_eval._run_scripted_arm_c(
        brief=brief,
        goal="Visit Art Institute of Chicago and Chicago Architecture Center.",
        requirements=reqs,
        public_planning_interests=("architecture",),
        pool=chi_pool,
        routes=chi_routes,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "ft2", "name": "update_planning_skeleton", "args": unfilled_args}]),
        ],
    )
    assert "UNFILLED_PLANNING_NEEDS" in {f.code for f in out_unf["result"].validation.errors}

    # Negative 2: Cannot hide a mandatory required activity inside intentional_free_time!
    hide_req_args = {
        "objectives": ["Try to omit required Chicago Architecture Center using free time"],
        "days": [
            pos_args["days"][0],
            {
                "day_date": "2027-05-16",
                "theme": "Open Day",
                "candidate_place_ids": ["chi:millennium_park"],
                "activity_intents": [
                    {"place_id": "chi:millennium_park", "purpose": "Park", "priority": 2, "estimated_duration_min": 60, "uncertainty": "medium"},
                ],
                "intentional_free_time": [
                    {"kind": "flexible_exploration", "window_label": "morning", "note": "Chicago Architecture Center"},
                ],
            },
        ],
    }
    out_hide = g22_eval._run_scripted_arm_c(
        brief=brief,
        goal="Visit Art Institute of Chicago and Chicago Architecture Center.",
        requirements=reqs,
        public_planning_interests=("architecture",),
        pool=chi_pool,
        routes=chi_routes,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "ft3", "name": "update_planning_skeleton", "args": hide_req_args}]),
            lambda: _mock_chat_completion(content="Stopped."),
        ],
        max_model_calls=2,
    )
    res_hide = out_hide["result"]
    assert res_hide.status is PlannerOutcomeStatus.INCOMPLETE
    # Early provisional exit did NOT fire on Turn 1 because required Chicago Architecture Center was missing!
    assert res_hide.metrics.main_model_calls == 2


def test_p1_bounded_early_termination_actionable_repair_and_sync_async_parity():
    """Verify bounded early exit saves post-draft calls, preserves actionable repair,
    prevents repeated rejected repairs, and matches across sync and async paths."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="g24-term",
        trip_name="Chicago Early Exit",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec("b1", "budget_ceiling", {"max_total_per_person": 180.0, "currency": "USD"}, "Budget."),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("architecture",), travel_styles=("balanced",)),
    )
    reqs = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )
    clean_args = {
        "objectives": ["Clean 2-day draft"],
        "days": [
            {
                "day_date": "2027-05-15",
                "candidate_place_ids": ["chi:art_institute"],
                "activity_intents": [{"place_id": "chi:art_institute", "purpose": "Req", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"}],
            },
            {
                "day_date": "2027-05-16",
                "candidate_place_ids": ["chi:arch_center"],
                "activity_intents": [{"place_id": "chi:arch_center", "purpose": "Req", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"}],
            },
        ],
    }

    # 1. Sync & Async parity on 1-turn bounded early exit (NORMAL_COMPLETION, provisional_draft, 0 post-draft calls!)
    req = PlannerRequest(
        trip_id=brief.trip_id,
        actor_membership_id="eval-member",
        goal="Visit Art Institute of Chicago and Chicago Architecture Center.",
        requirements=reqs,
        public_requirements=reqs,
        public_planning_interests=("architecture",),
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12),
    )

    sync_calls = {"n": 0}
    def sync_handler(request: httpx.Request) -> httpx.Response:
        sync_calls["n"] += 1
        return compact_fixture_response(_mock_chat_completion(tool_calls=[{"id": f"s{sync_calls['n']}", "name": "update_planning_skeleton", "args": clean_args}]), json.loads(request.content), chi_pool, brief)

    with network_fence():
        with httpx.Client(transport=httpx.MockTransport(sync_handler)) as sclient:
            smodel = build_deepseek_chat_model(api_key="offline", model_name=MODEL_CONFIG["model"], base_url=ENDPOINT, http_client=sclient)
            sres = run_planner_agent(
                req, model=smodel, trip_reader=FrozenTripReader(brief), place_reader=FrozenPlaceReader(chi_pool),
                geo_provider=g22_eval.FrozenGeoDiscoveryProvider(chi_pool), routing_provider=FrozenRoutingProvider(chi_routes),
                exact_lookup_enabled=True, planning_reliability_enabled=True, controlled_draft_enabled=True,
                evidence_planning_enabled=True, semantic_repair_enabled=True, candidate_discovery_enabled=True,
                enable_summarization=False,
            )

    async_calls = {"n": 0}
    def async_handler(request: httpx.Request) -> httpx.Response:
        async_calls["n"] += 1
        return compact_fixture_response(_mock_chat_completion(tool_calls=[{"id": f"a{async_calls['n']}", "name": "update_planning_skeleton", "args": clean_args}]), json.loads(request.content), chi_pool, brief)

    async def _go_async():
        async with httpx.AsyncClient(transport=httpx.MockTransport(async_handler)) as aclient:
            amodel = build_deepseek_chat_model(api_key="offline", model_name=MODEL_CONFIG["model"], base_url=ENDPOINT, http_async_client=aclient)
            return await run_planner_agent_async(
                req, model=amodel, trip_reader=FrozenTripReader(brief), place_reader=FrozenPlaceReader(chi_pool),
                geo_provider=g22_eval.FrozenGeoDiscoveryProvider(chi_pool), routing_provider=FrozenRoutingProvider(chi_routes),
                exact_lookup_enabled=True, planning_reliability_enabled=True, controlled_draft_enabled=True,
                evidence_planning_enabled=True, semantic_repair_enabled=True, candidate_discovery_enabled=True,
                enable_summarization=False,
            )

    with network_fence():
        ares = asyncio.run(_go_async())

    for label, res, calls in (("sync", sres, sync_calls["n"]), ("async", ares, async_calls["n"])):
        assert calls == 1, f"{label} expected 1 model call, got {calls}"
        assert res.metrics.main_model_calls == 1
        assert res.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION
        assert res.status is PlannerOutcomeStatus.INCOMPLETE  # NEVER false completion!
        assert classify_result(res) == "provisional_draft"
        assert "Provisional draft itinerary ready for review" in res.summary

    # 2. Actionable window-conflict repair is NOT skipped prematurely, and stops after 1 rejected repair!
    conflict_window_args = json.loads(json.dumps(clean_args))
    # Request an impossible preferred window (07:00-08:30 outside 09:00-20:00 planning window) -> window_misses=1
    conflict_window_args["days"][0]["activity_intents"][0]["preferred_start_hour"] = 7.0
    conflict_window_args["days"][0]["activity_intents"][0]["preferred_end_hour"] = 8.5

    repair_calls = {"n": 0}
    def repair_handler(request: httpx.Request) -> httpx.Response:
        repair_calls["n"] += 1
        return compact_fixture_response(_mock_chat_completion(
            tool_calls=[{"id": f"rep{repair_calls['n']}", "name": "update_planning_skeleton", "args": conflict_window_args}]
        ), json.loads(request.content), chi_pool, brief)

    async def _go_repair():
        async with httpx.AsyncClient(transport=httpx.MockTransport(repair_handler)) as aclient:
            amodel = build_deepseek_chat_model(api_key="offline", model_name=MODEL_CONFIG["model"], base_url=ENDPOINT, http_async_client=aclient)
            return await run_planner_agent_async(
                req, model=amodel, trip_reader=FrozenTripReader(brief), place_reader=FrozenPlaceReader(chi_pool),
                geo_provider=g22_eval.FrozenGeoDiscoveryProvider(chi_pool), routing_provider=FrozenRoutingProvider(chi_routes),
                exact_lookup_enabled=True, planning_reliability_enabled=True, controlled_draft_enabled=True,
                evidence_planning_enabled=True, semantic_repair_enabled=True, candidate_discovery_enabled=True,
                enable_summarization=False,
            )

    with network_fence():
        rres = asyncio.run(_go_repair())

    # Turn 1 triggered semantic_repair_requested -> allowed Turn 2 repair -> Turn 2 preserved -> exited at Turn 2 (NOT burning Turns 3 & 4!)
    assert repair_calls["n"] == 2
    assert rres.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION
    assert classify_result(rres) == "provisional_draft"


def test_g23_a_through_d_before_after_offline_replay():
    """Run faithful offline before/after replay across all 4 G23 cases under network_fence()."""
    rep = g24_eval.run_before_after_replay(write_report=False)
    assert rep["real_llm_calls"] == 0
    assert rep["real_provider_calls"] == 0
    assert rep["paid_cost_usd"] == 0.0

    # G23-A: Verified Chicago route leg (arch_center -> chicago_riverwalk) IS NOW RETAINED!
    ca = rep["cases"]["G23-A"]
    assert ca["before_v2_live_baseline"]["verified_route_legs_retained"] == 0
    assert ca["after_g24_offline_replay"]["verified_route_legs_retained"] >= 1
    assert ca["after_g24_offline_replay"]["required_anchors_preserved"] is True
    assert ca["after_g24_offline_replay"]["genuine_unfilled_planning_needs_error"] is False
    assert ca["after_g24_offline_replay"]["post_draft_simulated_calls"] == 0
    assert ca["after_g24_offline_replay"]["termination_reason"] == "normal_completion"

    # G23-B, G23-C, G23-D: Relaxed days no longer over-packed (<=3 stops/day), zero UNFILLED_PLANNING_NEEDS,
    # zero false completions, bounded termination!
    for cid in ("G23-B", "G23-C", "G23-D"):
        after = rep["cases"][cid]["after_g24_offline_replay"]
        assert after["result_tier"] == "provisional_draft"
        assert after["outcome_status"] == "incomplete"
        assert after["genuine_unfilled_planning_needs_error"] is False
        assert after["intentional_free_time_slots"] >= 1
        assert all(cnt <= 3 for cnt in after["total_stops_per_day"].values()), f"{cid} exceeded relaxed pace: {after['total_stops_per_day']}"
        assert after["total_simulated_model_calls"] <= 2
        assert after["termination_reason"] == "normal_completion"

    # Counterfactual G23-C vs G23-D remains meaningfully personalized (Profile A keeps art museums; Profile B keeps food/viewpoints)
    cf = rep["counterfactual_g23c_vs_g23d_after"]
    assert "lis:tile_museum" in cf["profile_a_only_ids"]
    assert "lis:gulbenkian_museum" in cf["profile_a_only_ids"]
    assert "lis:principe_real_food" in cf["profile_b_only_ids"]


def test_p1_early_exit_eligibility_all_four_cases_and_empty_itinerary_sync_async():
    """Verify early provisional exit blocks actionable gaps while preserving clean bounded exits (sync + async)."""
    from evals.planner.pa05g23_eval import RUNTIME_OPTIONS, build_g23_cases
    from app.agents.planner_agent.contracts import (
        ConcurrencyConfig, DraftDay, DraftItinerary, LifecycleConfig,
        ValidationFinding, ValidationReport, ValidationSeverity,
    )
    from app.agents.planner_agent.draft_progression import DraftProgression
    from app.agents.planner_agent.lifecycle import RunLifecycleController

    case = build_g23_cases()["G23-B"]

    day1_only = {
        "objectives": ["Lisbon"],
        "days": [
            {
                "day_date": "2027-06-12", "theme": "Alfama",
                "candidate_place_ids": ["lis:alfama_lanes", "lis:mouraria_tasca"],
                "activity_intents": [
                    {"place_id": "lis:alfama_lanes", "purpose": "Walk", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                    {"place_id": "lis:mouraria_tasca", "purpose": "Food", "priority": 2, "estimated_duration_min": 75, "uncertainty": "medium"},
                ],
            },
            {"day_date": "2027-06-13", "theme": "", "candidate_place_ids": [], "activity_intents": []},
        ],
        "candidate_decisions": [
            {"place_id": "lis:alfama_lanes", "status": "shortlisted"},
            {"place_id": "lis:mouraria_tasca", "status": "shortlisted"},
        ],
    }
    both_days = {
        "objectives": ["Lisbon"],
        "days": [
            day1_only["days"][0],
            {
                "day_date": "2027-06-13", "theme": "LX",
                "candidate_place_ids": ["lis:lx_factory", "lis:timeout_market"],
                "activity_intents": [
                    {"place_id": "lis:lx_factory", "purpose": "Art", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                    {"place_id": "lis:timeout_market", "purpose": "Lunch", "priority": 2, "estimated_duration_min": 70, "uncertainty": "medium"},
                ],
            },
        ],
        "candidate_decisions": [
            {"place_id": "lis:alfama_lanes", "status": "shortlisted"},
            {"place_id": "lis:mouraria_tasca", "status": "shortlisted"},
            {"place_id": "lis:lx_factory", "status": "shortlisted"},
            {"place_id": "lis:timeout_market", "status": "shortlisted"},
        ],
    }
    with_unfilled = {
        **both_days,
        "days": [
            {**both_days["days"][0], "unfilled_slots": ["Need afternoon photography spot"]},
            both_days["days"][1],
        ],
    }
    explicit_free_day2 = {
        **day1_only,
        "days": [
            day1_only["days"][0],
            {
                "day_date": "2027-06-13", "theme": "Rest",
                "candidate_place_ids": [], "activity_intents": [],
                "intentional_free_time": [{"kind": "free_day", "window_label": "all_day", "note": "Unscheduled rest day"}],
            },
        ],
    }
    free_time_on_populated_days = {
        **both_days,
        "days": [
            {**both_days["days"][0], "intentional_free_time": [{"kind": "rest", "window_label": "late_afternoon", "note": "Cafe break"}]},
            {**both_days["days"][1], "intentional_free_time": [{"kind": "flexible_exploration", "window_label": "evening", "note": "Wander"}]},
        ],
    }

    def _run(scripted_args: list[dict], *, sync: bool = False, shortlist_override=None):
        scripted = [
            _mock_chat_completion(tool_calls=[{"id": f"ee{i}", "name": "update_planning_skeleton", "args": a}])
            for i, a in enumerate(scripted_args, 1)
        ] + [
            _mock_chat_completion(tool_calls=[{"id": "ee_done", "name": "submit_planner_outcome", "args": {"status": "incomplete", "summary": "done"}}])
        ]
        n = {"calls": 0}
        def handler(request: httpx.Request) -> httpx.Response:
            idx = n["calls"]
            n["calls"] += 1
            response = scripted[idx] if idx < len(scripted) else _mock_chat_completion(content="Done.")
            return compact_fixture_response(response, json.loads(request.content), case.pool, case.brief)
        req = PlannerRequest(
            trip_id=case.brief.trip_id, actor_membership_id="m", goal=case.goal,
            requirements=case.requirements, public_requirements=case.requirements,
            public_planning_interests=case.public_planning_interests,
            budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, recursion_limit=120),
        )
        override = case.discovery if shortlist_override is None else shortlist_override
        with network_fence():
            if sync:
                with httpx.Client(transport=httpx.MockTransport(handler)) as sclient:
                    smodel = build_deepseek_chat_model(
                        api_key="offline", model_name=MODEL_CONFIG["model"], base_url=ENDPOINT, http_client=sclient,
                    )
                    res = run_planner_agent(
                        req, model=smodel, trip_reader=FrozenTripReader(case.brief),
                        place_reader=FrozenPlaceReader(case.pool), geo_provider=g22_eval.FrozenGeoDiscoveryProvider(case.pool),
                        routing_provider=FrozenRoutingProvider(case.routes), fixed_shortlist_override=override,
                        summary_model=None, **RUNTIME_OPTIONS,
                    )
            else:
                async def _go():
                    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as aclient:
                        amodel = build_deepseek_chat_model(
                            api_key="offline", model_name=MODEL_CONFIG["model"], base_url=ENDPOINT, http_async_client=aclient,
                        )
                        return await run_planner_agent_async(
                            req, model=amodel, trip_reader=FrozenTripReader(case.brief),
                            place_reader=FrozenPlaceReader(case.pool), geo_provider=g22_eval.FrozenGeoDiscoveryProvider(case.pool),
                            routing_provider=FrozenRoutingProvider(case.routes), fixed_shortlist_override=override,
                            summary_model=None, **RUNTIME_OPTIONS,
                        )
                res = asyncio.run(_go())
        return res, n["calls"]

    # 1. Empty Day 2 with eligible optional candidates and no explicit free day -> MUST NOT exit at Turn 1;
    #    Turn 2 populates Day 2 and then exits cleanly (verify sync + async parity!).
    res1_async, calls1_async = _run([day1_only, both_days], sync=False)
    res1_sync, calls1_sync = _run([day1_only, both_days], sync=True)
    assert calls1_async == 2 and calls1_sync == 2
    assert res1_async.status is PlannerOutcomeStatus.INCOMPLETE and res1_sync.status is PlannerOutcomeStatus.INCOMPLETE
    assert res1_async.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION
    assert res1_sync.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION
    assert all(len(d.activities) >= 1 for d in res1_async.draft_itinerary.days)
    assert all(len(d.activities) >= 1 for d in res1_sync.draft_itinerary.days)
    assert classify_result(res1_async) == "provisional_draft"

    # 2. Genuine UNFILLED_PLANNING_NEEDS -> MUST NOT exit at Turn 1; Turn 2 resolves it and exits cleanly!
    res2, calls2 = _run([with_unfilled, both_days], sync=False)
    assert calls2 == 2
    assert res2.status is PlannerOutcomeStatus.INCOMPLETE
    assert not any(f.code == "UNFILLED_PLANNING_NEEDS" for f in res2.validation.errors)
    assert res2.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION

    # 3. Safe draft with ONLY unavailable external evidence gaps -> exits cleanly at Turn 1 (never promoted to completed)!
    res3, calls3 = _run([both_days], sync=False)
    assert calls3 == 1
    assert res3.status is PlannerOutcomeStatus.INCOMPLETE
    assert classify_result(res3) == "provisional_draft"
    assert res3.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION

    # 4a. Intentional free time on populated days without genuine unfilled needs -> exits cleanly at Turn 1!
    res4a, calls4a = _run([free_time_on_populated_days], sync=False)
    assert calls4a == 1
    assert res4a.status is PlannerOutcomeStatus.INCOMPLETE
    assert sum(len(d.intentional_free_time) for d in res4a.draft_itinerary.days) == 2

    # 4b. Explicitly declared free Day 2 via intentional_free_time -> exits cleanly at Turn 1, stays incomplete!
    res4b, calls4b = _run([explicit_free_day2], sync=False)
    assert calls4b == 1
    assert res4b.status is PlannerOutcomeStatus.INCOMPLETE
    assert any(f.code == "EMPTY_DAY" for f in res4b.validation.errors)
    assert res4b.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION

    # 5. Empty itinerary (0 days or 0 activities/commitments) -> NEVER eligible for early provisional exit!
    ws_empty = PlanningWorkspace(
        run_id="g24-empty", trip_id=case.brief.trip_id, actor_membership_id="m",
        brief=case.brief, semantic_planning_enabled=True,
    )
    ws_empty.discovery_shortlist_ids = ("lis:alfama_lanes",)
    ws_empty.draft_itinerary = DraftItinerary(
        destination="Lisbon", currency="EUR",
        days=(DraftDay(1, date(2027, 6, 12), "", ()), DraftDay(2, date(2027, 6, 13), "", ())),
        estimated_known_cost_per_person=0.0, has_unknown_prices=True,
    )
    ws_empty.last_validation = ValidationReport(
        is_valid=False,
        findings=(ValidationFinding("EMPTY_ITINERARY", ValidationSeverity.ERROR, "Empty"),),
    )
    life_empty = RunLifecycleController(lifecycle=LifecycleConfig(), concurrency=ConcurrencyConfig())
    dp_empty = DraftProgression(ws_empty, life_empty, FrozenTripReader(case.brief), PlannerBudget(max_model_calls=3),
                                evidence_research=True, early_provisional_exit=True)
    assert dp_empty._eligible_for_early_provisional_exit() is False

    # 6. Bounded behavior when Day 2 is empty AND no remaining eligible optional candidates exist -> exits cleanly!
    trimmed_discovery = dc_replace(
        case.discovery,
        shortlist=tuple(c for c in case.discovery.shortlist if c.place_id in {"lis:alfama_lanes", "lis:mouraria_tasca"}),
    )
    res6, calls6 = _run([day1_only], sync=False, shortlist_override=trimmed_discovery)
    assert calls6 == 1
    assert res6.status is PlannerOutcomeStatus.INCOMPLETE
    assert res6.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION


def test_p1_repair_deduplication_suppresses_equivalent_but_allows_material_change():
    """Rejected repair suppresses equivalent repeat while materially changed inputs or new evidence stay eligible."""
    from app.agents.planner_agent.contracts import ConcurrencyConfig, LifecycleConfig
    from app.agents.planner_agent.draft_progression import DraftProgression
    from app.agents.planner_agent.lifecycle import RunLifecycleController

    ws, _ = _make_chicago_route_problem({})
    ws.brief = dc_replace(ws.brief, protected_commitments=())
    # Day 1 has an unachievable preferred window (07:00-08:30) -> window_misses=1
    sk1 = PlanningSkeleton(
        objectives=("Repair dedup test",),
        days=(
            PlanningDayIntent(
                day_date=date(2027, 5, 15),
                candidate_place_ids=("chi:art_institute",),
                activity_intents=(
                    ActivityIntent("chi:art_institute", "Req", 3, preferred_start_hour=7.0, preferred_end_hour=8.5,
                                   estimated_duration_min=120, uncertainty="medium"),
                ),
            ),
            PlanningDayIntent(
                day_date=date(2027, 5, 16),
                candidate_place_ids=("chi:arch_center",),
                activity_intents=(
                    ActivityIntent("chi:arch_center", "Req", 3, preferred_start_hour=10.0, preferred_end_hour=12.0,
                                   estimated_duration_min=90, uncertainty="medium"),
                ),
            ),
        ),
    )
    ws.planning_skeleton = sk1
    budget = PlannerBudget(max_model_calls=6, max_tool_calls=20, recursion_limit=120)
    life = RunLifecycleController(lifecycle=LifecycleConfig(), concurrency=ConcurrencyConfig())
    dp = DraftProgression(ws, life, FrozenTripReader(ws.brief), budget,
                          evidence_research=True, semantic_repair=True, early_provisional_exit=False)

    # Round 1: installs draft_1 with window_misses=1 -> requests 1st semantic repair!
    dp.check()
    assert ws.draft_itinerary is not None
    assert dp.feedback is not None and dp.feedback["reason"] == "preferred_window_conflict"
    assert len(dp._semantic_requests) == 1
    dp.feedback = None

    # Round 2: model submits a non-improving repair skeleton (still unachievable 06:30-08:00) ->
    # candidate is rejected with preserve_existing -> scheduling token recorded in _rejected_repair_tokens,
    # so equivalent repeat repair is SUPPRESSED!
    sk2 = dc_replace(
        sk1,
        days=(
            dc_replace(
                sk1.days[0],
                activity_intents=(
                    ActivityIntent("chi:art_institute", "Req", 3, preferred_start_hour=6.5, preferred_end_hour=8.0,
                                   estimated_duration_min=120, uncertainty="medium"),
                ),
            ),
            sk1.days[1],
        ),
    )
    ws.planning_skeleton = sk2
    dp.check()
    assert dp.feedback is None
    assert len(dp._semantic_requests) == 1
    assert len(dp._rejected_repair_tokens) == 1

    # Re-running with the exact same unchanged state stays suppressed!
    dp.check()
    assert dp.feedback is None
    assert len(dp._semantic_requests) == 1

    # Round 3: Materially changed scheduling inputs + new relevant evidence (adding chi:millennium_park
    # on Day 1 and registering new verified route evidence) -> installs new draft that still has a
    # window miss -> bounded repair IS eligible again (up to the existing max of 2)!
    _, _, chi_routes = build_chicago_pool()
    good_route = chi_routes[("chi:arch_center", "chi:chicago_riverwalk")]
    ws.route_evidence_by_id[good_route.route_evidence_id] = good_route
    sk3 = dc_replace(
        sk1,
        days=(
            PlanningDayIntent(
                day_date=date(2027, 5, 15),
                candidate_place_ids=("chi:art_institute", "chi:millennium_park"),
                activity_intents=(
                    ActivityIntent("chi:art_institute", "Req", 3, preferred_start_hour=7.0, preferred_end_hour=8.5,
                                   estimated_duration_min=120, uncertainty="medium"),
                    ActivityIntent("chi:millennium_park", "Park", 2, preferred_start_hour=13.0, preferred_end_hour=15.0,
                                   estimated_duration_min=60, uncertainty="medium"),
                ),
            ),
            sk1.days[1],
        ),
    )
    ws.planning_skeleton = sk3
    dp.check()
    assert dp.feedback is not None and dp.feedback["reason"] == "preferred_window_conflict"
    assert len(dp._semantic_requests) == 2


def test_p2_route_leg_counts_distinguishes_bound_from_verified_and_chicago_leg_applicable():
    """Verify _route_leg_counts separates bound vs verified applicable routes and confirm Chicago leg."""
    import math
    from app.agents.planner_agent.contracts import DraftActivity, DraftDay, DraftItinerary, EvidenceStatus

    _, _, chi_routes = build_chicago_pool()
    good_route = chi_routes[("chi:arch_center", "chi:chicago_riverwalk")]

    def _draft_with_leg(leg: PlannedLeg | None, *, second_start: float = 12.0) -> DraftItinerary:
        return DraftItinerary(
            destination="Chicago, IL",
            currency="USD",
            days=(
                DraftDay(
                    day_index=1,
                    day_date=date(2027, 5, 16),
                    theme="Architecture",
                    activities=(
                        DraftActivity(
                            place_id="chi:arch_center", place_name="Chicago Architecture Center",
                            start_hour=10.0, duration_min=90, duration_source="model_estimate",
                            duration_uncertainty="medium",
                        ),
                        DraftActivity(
                            place_id="chi:chicago_riverwalk", place_name="Chicago Riverwalk",
                            start_hour=second_start, duration_min=60, duration_source="model_estimate",
                            duration_uncertainty="medium",
                        ),
                    ),
                    planned_legs=(leg,) if leg is not None else (),
                ),
            ),
            estimated_known_cost_per_person=0.0,
            has_unknown_prices=True,
        )

    valid_leg = PlannedLeg("chi:arch_center", "chi:chicago_riverwalk", TransportMode.WALK, good_route.route_evidence_id)
    draft_valid = _draft_with_leg(valid_leg)

    # 1. Valid directed route -> bound=1, verified=1, missing=0
    m_valid = g24_eval._route_leg_counts(draft_valid, {good_route.route_evidence_id: good_route})
    assert m_valid["bound_route_legs"] == 1
    assert m_valid["verified_route_legs"] == 1
    assert m_valid["remaining_missing_route_legs"] == 0
    assert len(m_valid["verified_leg_details"]) == 1 and m_valid["verified_leg_details"][0]["applicable"] is True

    # 2. Reversed / mismatched directed endpoints -> bound=1, verified=0, missing=1
    reversed_route = dc_replace(
        good_route, route_evidence_id="route:rev",
        origin_place_id="chi:chicago_riverwalk", destination_place_id="chi:arch_center",
    )
    m_rev = g24_eval._route_leg_counts(
        _draft_with_leg(PlannedLeg("chi:arch_center", "chi:chicago_riverwalk", TransportMode.WALK, "route:rev")),
        {"route:rev": reversed_route},
    )
    assert m_rev["bound_route_legs"] == 1
    assert m_rev["verified_route_legs"] == 0
    assert m_rev["remaining_missing_route_legs"] == 1

    # 3. Inapplicable / stale route (wrong departure date, non-SUPPORTED status, or insufficient gap) -> bound=1, verified=0
    stale_route = dc_replace(good_route, route_evidence_id="route:stale", departure_time_iso="2027-05-10T11:30:00")
    m_stale = g24_eval._route_leg_counts(
        _draft_with_leg(PlannedLeg("chi:arch_center", "chi:chicago_riverwalk", TransportMode.WALK, "route:stale")),
        {"route:stale": stale_route},
    )
    assert m_stale["bound_route_legs"] == 1 and m_stale["verified_route_legs"] == 0

    rejected_route = dc_replace(good_route, route_evidence_id="route:rej", status=EvidenceStatus.ESTIMATED)
    m_rej = g24_eval._route_leg_counts(
        _draft_with_leg(PlannedLeg("chi:arch_center", "chi:chicago_riverwalk", TransportMode.WALK, "route:rej")),
        {"route:rej": rejected_route},
    )
    assert m_rej["bound_route_legs"] == 1 and m_rej["verified_route_legs"] == 0

    tight_draft = _draft_with_leg(valid_leg, second_start=11.51)  # only ~1 min gap for 6 min walk
    m_tight = g24_eval._route_leg_counts(tight_draft, {good_route.route_evidence_id: good_route})
    assert m_tight["bound_route_legs"] == 1 and m_tight["verified_route_legs"] == 0

    # 4. Missing route evidence -> bound=0, verified=0, missing=1
    m_missing = g24_eval._route_leg_counts(_draft_with_leg(None), {good_route.route_evidence_id: good_route})
    assert m_missing["bound_route_legs"] == 0
    assert m_missing["verified_route_legs"] == 0
    assert m_missing["remaining_missing_route_legs"] == 1

    # 5. Projected boundary without route evidence store -> reports bound separately and verified=None
    m_proj = g24_eval._route_leg_counts(draft_valid, route_evidence_by_id=None)
    assert m_proj["bound_route_legs"] == 1
    assert m_proj["verified_route_legs"] is None

    # 6. Execution-path confirmation: Chicago G23-A retained leg is genuinely applicable to its final scheduled leg!
    rep = g24_eval.run_before_after_replay(write_report=False)
    ca_after = rep["cases"]["G23-A"]["after_g24_offline_replay"]
    assert ca_after["bound_route_legs"] == 1
    assert ca_after["verified_route_legs_retained"] == 1
    assert ca_after["remaining_missing_route_legs"] == 4
    details = ca_after["verified_route_leg_details"]
    assert len(details) == 1
    leg_detail = details[0]
    assert leg_detail["origin_place_id"] == "chi:arch_center"
    assert leg_detail["destination_place_id"] == "chi:chicago_riverwalk"
    assert leg_detail["day_date"] == "2027-05-16"
    assert leg_detail["mode"] == "walk"
    assert leg_detail["applicable"] is True
    assert leg_detail["scheduled_gap_min"] >= math.ceil(leg_detail["estimated_duration_sec"] / 60)
