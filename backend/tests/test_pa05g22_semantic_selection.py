"""PA-05G.2.2 integration & safety tests for semantic experience selection runtime.

Exercises the REAL controlled Planner runtime (LangGraph, BudgetedChatModel,
tools, DraftProgression, optimizer, independent validator, Candidate Quality)
with frozen offline providers and httpx.MockTransport under network_fence().

Zero real LLM calls, zero real provider calls, zero paid calls.
"""

from __future__ import annotations

import asyncio
import json
import sys
from datetime import date
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    HardConstraintSpec,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    ProtectedCommitment,
    SoftPreferenceSummary,
    TripPlanningBrief,
    build_deepseek_chat_model,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_discovery import discover_and_shortlist
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.contracts import GoalRequirement
from app.agents.planner_agent.runtime import SEMANTIC_SELECTION_TOOL_NAMES
from evals.planner import pa05g22_eval as g22_eval
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_cases import FrozenPlaceReader, FrozenRoutingProvider, FrozenTripReader
from evals.planner.pa05g1_eval import ENDPOINT, MODEL_CONFIG, _mock_chat_completion
from evals.planner.pa05g2_fixtures import (
    FrozenDiscoveryRetriever,
    build_chicago_pool,
    build_lisbon_pool,
)


def test_arm_b_vs_scripted_arm_c_comparison_and_tool_pruning_under_network_fence():
    with network_fence() as blocked:
        out = g22_eval.run_comparison(write_report=False)
    assert blocked == []
    s = out["summary"]
    assert s["real_llm_calls"] == 0
    assert s["real_provider_calls"] == 0
    assert s["paid_cost"] == 0

    # Tool exposure pruned from 16 -> 3 tools (~80% estimated token reduction)
    before = s["tool_exposure_comparison"]["before_default_runtime"]
    after = s["tool_exposure_comparison"]["after_semantic_selection_runtime"]
    assert before["tool_count"] == 16
    assert after["tool_count"] == 3
    assert set(after["tool_names"]) == set(SEMANTIC_SELECTION_TOOL_NAMES)
    assert s["tool_exposure_comparison"]["estimated_schema_token_reduction_pct"] > 70.0

    # Case 1 — Anchored Chicago: anchors + varied durations + themes + 2 model calls
    c1 = s["cases"]["Case1_Chicago"]
    assert c1["identical_shortlist_exposure"] is True
    assert set(c1["arm_c_exposed_tools"]) == set(SEMANTIC_SELECTION_TOOL_NAMES)
    assert c1["arm_c_result_tier"] == "provisional_draft"
    assert c1["arm_c_model_calls"] <= 3
    assert {"chi:art_institute", "chi:arch_center", "chi:millennium_park", "chi:chicago_riverwalk"} <= set(c1["arm_c_retained_ids"])
    dur_values = {d["duration_min"] for d in c1["arm_c_durations"]}
    assert len(dur_values) >= 3  # Varied durations (150, 120, 75, 60), not blanket 90

    # Case 2 — Open-ended Lisbon: 0 anchors, relaxed, varied durations, <=3 calls
    c2 = s["cases"]["Case2_Lisbon"]
    assert c2["identical_shortlist_exposure"] is True
    assert c2["arm_c_result_tier"] == "provisional_draft"
    assert c2["arm_c_model_calls"] <= 3
    assert len(c2["arm_c_retained_ids"]) == 4

    # Case 3 — Identical neutral shortlist exposure across Profile A & Profile B
    c3 = s["cases"]["Case3_Counterfactual_Lisbon"]
    assert c3["identical_neutral_shortlist_exposure"] is True
    assert set(c3["profile_a_retained_ids"]).isdisjoint(set(c3["profile_b_retained_ids"]))


def test_draft_progression_route_gap_research_for_optional_addition_and_missing_route_preservation():
    """Verify DraftProgression fetches an adjacent route when optional addition improves priority_misses,
    and preserves the existing draft cleanly when a route is unavailable."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="g22-route-gap", trip_name="Chicago Route Gap", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
        hard_constraints=(HardConstraintSpec("rg-b", "budget_ceiling", {"max_total_per_person": 180.0, "currency": "USD"}, "Within USD 180."),),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "photography")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("architecture", "photography")),),
    )
    reqs = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )
    # Turn 1: anchors-only draft (installed cleanly)
    # Turn 2: add Millennium Park on Day 1 (route exists in chi_routes -> DraftProgression resolves route -> installs!)
    # Turn 3: add MCA Chicago on Day 2 (no route in chi_routes -> DraftProgression attempts route, fails -> preserves Turn 2 draft!)
    t1_args = {
        "objectives": ["Start with required anchors"],
        "days": [
            {"day_date": "2027-05-15", "theme": "Day 1", "candidate_place_ids": ["chi:art_institute"],
             "activity_intents": [{"place_id": "chi:art_institute", "purpose": "Required", "priority": 3, "estimated_duration_min": 150, "uncertainty": "medium"}]},
            {"day_date": "2027-05-16", "theme": "Day 2", "candidate_place_ids": ["chi:arch_center"],
             "activity_intents": [{"place_id": "chi:arch_center", "purpose": "Required", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"}]},
        ],
    }
    t2_args = {
        "objectives": ["Add routed Millennium Park"],
        "days": [
            {"day_date": "2027-05-15", "theme": "Day 1", "candidate_place_ids": ["chi:art_institute", "chi:millennium_park"],
             "activity_intents": [
                 {"place_id": "chi:art_institute", "purpose": "Required", "priority": 3, "estimated_duration_min": 150, "uncertainty": "medium"},
                 {"place_id": "chi:millennium_park", "purpose": "Photography walk", "priority": 2, "estimated_duration_min": 75, "uncertainty": "low"},
             ]},
            {"day_date": "2027-05-16", "theme": "Day 2", "candidate_place_ids": ["chi:arch_center"],
             "activity_intents": [{"place_id": "chi:arch_center", "purpose": "Required", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"}]},
        ],
    }
    t3_args = {
        "objectives": ["Attempt unrouted MCA addition"],
        "days": [
            t2_args["days"][0],
            {"day_date": "2027-05-16", "theme": "Day 2", "candidate_place_ids": ["chi:arch_center", "chi:mca_museum"],
             "activity_intents": [
                 {"place_id": "chi:arch_center", "purpose": "Required", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                 {"place_id": "chi:mca_museum", "purpose": "Unrouted museum", "priority": 1, "estimated_duration_min": 90, "uncertainty": "medium"},
             ]},
        ],
    }
    out = g22_eval._run_scripted_arm_c(
        brief=brief,
        goal="Visit Art Institute of Chicago and Chicago Architecture Center.",
        requirements=reqs,
        pool=chi_pool,
        routes=chi_routes,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "r1", "name": "update_planning_skeleton", "args": t1_args}]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "r2", "name": "update_planning_skeleton", "args": t2_args}]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "r3", "name": "update_planning_skeleton", "args": t3_args}]),
            lambda: _mock_chat_completion(content="Done."),
        ],
        max_model_calls=4,
    )
    res = out["result"]
    assert res.draft_itinerary is not None
    final_ids = {a.place_id for d in res.draft_itinerary.days for a in d.activities}
    # Routed Millennium Park WAS retained via DraftProgression bounded route research!
    assert {"chi:art_institute", "chi:arch_center", "chi:millennium_park"} <= final_ids
    # Unrouted MCA did NOT destroy the Turn 2 draft!
    assert "chi:mca_museum" not in final_ids
    assert res.metrics.route_queries >= 1


def test_case4_safety_guards_unapproved_id_fixed_tour_protected_commitment_and_empty_optional():
    """Case 4 targeted safety & fallback checks through the real semantic-selection runtime."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    booking = ProtectedCommitment(
        item_id="booked:lunch",
        day_date=date(2027, 5, 15),
        start_hour=12.0,
        duration_min=90,
        title="Booked Riverfront Lunch",
        place="Michigan Ave",
        protection="booked",
        price_per_person=30.0,
        price_source="verified",
        currency="USD",
    )
    brief = TripPlanningBrief(
        trip_id="g22-safety", trip_name="Chicago Safety", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
        hard_constraints=(
            HardConstraintSpec("s-avoid", "avoid_tag", {"tags": ["museum_excluded"]}, "Exclude tag."),
        ),
        protected_commitments=(booking,),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "photography")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("architecture", "photography")),),
    )
    reqs = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )

    # 1. Invented / out-of-shortlist ID rejected; then model submits valid anchors + unknown fixed tour
    #    (fixed tour estimate stripped by runtime, anchors + protected booking preserved!)
    bad_id_args = {
        "objectives": ["Try invented place ID"],
        "days": [{"day_date": "2027-05-15", "candidate_place_ids": ["fake:invented_999"], "activity_intents": []}],
    }
    fixed_tour_args = {
        "objectives": ["Schedule anchors and attempt fixed tour estimate"],
        "days": [
            {
                "day_date": "2027-05-15", "theme": "Day 1",
                "candidate_place_ids": ["chi:art_institute", "chi:river_cruise_fixed"],
                "activity_intents": [
                    {"place_id": "chi:art_institute", "purpose": "Required", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                    {"place_id": "chi:river_cruise_fixed", "purpose": "Fixed tour", "priority": 2, "estimated_duration_min": 90, "uncertainty": "high"},
                ],
                "candidate_decisions": [],
            },
            {
                "day_date": "2027-05-16", "theme": "Day 2",
                "candidate_place_ids": ["chi:arch_center"],
                "activity_intents": [
                    {"place_id": "chi:arch_center", "purpose": "Required", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                ],
            },
        ],
        # Also test that attempting to mark optional shortlist place as 'selected' does not promote it
        "candidate_decisions": [{"place_id": "chi:river_cruise_fixed", "status": "selected"}],
    }
    # Remove invalid extra key from day dict
    fixed_tour_args["days"][0].pop("candidate_decisions")

    out = g22_eval._run_scripted_arm_c(
        brief=brief,
        goal="Visit Art Institute of Chicago and Chicago Architecture Center around Booked Riverfront Lunch.",
        requirements=reqs,
        pool=chi_pool,
        routes=chi_routes,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "b1", "name": "update_planning_skeleton", "args": bad_id_args}]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "b2", "name": "update_planning_skeleton", "args": fixed_tour_args}]),
            lambda: _mock_chat_completion(content="Done."),
        ],
        max_model_calls=4,
    )
    res = out["result"]
    assert res.draft_itinerary is not None
    assert classify_result(res) == "provisional_draft"
    scheduled_ids = {a.place_id for d in res.draft_itinerary.days for a in d.activities}
    assert {"chi:art_institute", "chi:arch_center"} <= scheduled_ids
    # Fixed tour with unknown duration NEVER scheduled in final draft
    assert "chi:river_cruise_fixed" not in scheduled_ids
    # Protected booking (12:00-13:30 on Day 1) not overlapped by Art Institute
    d1_acts = [a for d in res.draft_itinerary.days if d.day_date == date(2027, 5, 15) for a in d.activities]
    for a in d1_acts:
        end = a.start_hour + (a.duration_min or 0) / 60.0
        assert end <= 12.0 + 1e-6 or a.start_hour >= 13.5 - 1e-6

    # 2. Empty optional selection (declining all optional candidates) succeeds cleanly
    empty_opt_args = {
        "objectives": ["Keep only required anchors; decline optional candidates"],
        "days": [
            {"day_date": "2027-05-15", "theme": "Day 1", "candidate_place_ids": ["chi:art_institute"],
             "activity_intents": [{"place_id": "chi:art_institute", "purpose": "Required", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"}]},
            {"day_date": "2027-05-16", "theme": "Day 2", "candidate_place_ids": ["chi:arch_center"],
             "activity_intents": [{"place_id": "chi:arch_center", "purpose": "Required", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"}]},
        ],
    }
    out_empty = g22_eval._run_scripted_arm_c(
        brief=brief,
        goal="Visit Art Institute of Chicago and Chicago Architecture Center.",
        requirements=reqs,
        pool=chi_pool,
        routes=chi_routes,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "e1", "name": "update_planning_skeleton", "args": empty_opt_args}]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "e2", "name": "submit_planner_outcome", "args": {"status": "incomplete", "summary": "Kept required anchors only."}}]),
        ],
        max_model_calls=3,
    )
    assert out_empty["result"].draft_itinerary is not None
    assert {a.place_id for d in out_empty["result"].draft_itinerary.days for a in d.activities} == {"chi:art_institute", "chi:arch_center"}
