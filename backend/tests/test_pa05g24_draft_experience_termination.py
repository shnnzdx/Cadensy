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
        return _mock_chat_completion(tool_calls=[{"id": f"s{sync_calls['n']}", "name": "update_planning_skeleton", "args": clean_args}])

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
        return _mock_chat_completion(tool_calls=[{"id": f"a{async_calls['n']}", "name": "update_planning_skeleton", "args": clean_args}])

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
        return _mock_chat_completion(
            tool_calls=[{"id": f"rep{repair_calls['n']}", "name": "update_planning_skeleton", "args": conflict_window_args}]
        )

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
