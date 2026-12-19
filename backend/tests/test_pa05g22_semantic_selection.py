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
    PlaceEvidence,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    ProtectedCommitment,
    SoftPreferenceSummary,
    TripPlanningBrief,
    build_deepseek_chat_model,
    run_planner_agent,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_discovery import discover_and_shortlist
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.contracts import GoalRequirement
from app.agents.planner_agent.runtime import (
    EXPECTED_EXPOSED_TOOL_NAMES,
    SEMANTIC_SELECTION_TOOL_NAMES,
)
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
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

    # Tool exposure pruned from 16 -> 3 tools (measured on actual captured HTTP requests)
    before = s["tool_exposure_comparison"]["before_controlled_runtime_unpruned"]
    after = s["tool_exposure_comparison"]["after_semantic_selection_runtime"]
    assert before["tool_count"] == 16
    assert after["tool_count"] == 3
    assert set(before["tool_names"]) == set(EXPECTED_EXPOSED_TOOL_NAMES)
    assert set(after["tool_names"]) == set(SEMANTIC_SELECTION_TOOL_NAMES)
    assert s["tool_exposure_comparison"]["estimated_schema_token_reduction_pct"] > 70.0
    assert s["tool_exposure_comparison"]["estimated_first_request_token_reduction_pct"] > 35.0

    # Case 1 — Anchored Chicago: both Arm B & Arm C use DraftProgression; varied durations
    c1 = s["cases"]["Case1_Chicago"]
    assert c1["identical_shortlist_exposure"] is True
    assert c1["arm_b_execution_path"] == "DraftProgression_controlled_runtime"
    assert c1["arm_b_result_tier"] == "provisional_draft"
    assert set(c1["arm_c_exposed_tools"]) == set(SEMANTIC_SELECTION_TOOL_NAMES)
    assert c1["arm_c_result_tier"] == "provisional_draft"
    assert c1["arm_c_model_calls"] <= 3
    assert {"chi:art_institute", "chi:arch_center", "chi:millennium_park", "chi:chicago_riverwalk"} <= set(c1["arm_c_retained_ids"])
    dur_values = {d["duration_min"] for d in c1["arm_c_durations"]}
    assert len(dur_values) >= 3  # Varied durations (150, 120, 75, 60), not blanket 90

    # Case 2 — Open-ended Lisbon: 0 anchors, relaxed, both Arm B & Arm C use DraftProgression
    c2 = s["cases"]["Case2_Lisbon"]
    assert c2["identical_shortlist_exposure"] is True
    assert c2["arm_b_execution_path"] == "DraftProgression_controlled_runtime"
    assert c2["arm_b_result_tier"] == "provisional_draft"
    assert c2["arm_c_result_tier"] == "provisional_draft"
    assert c2["arm_c_model_calls"] <= 3
    assert len(c2["arm_c_retained_ids"]) == 4

    # Case 3 — Identical neutral shortlist exposure & genuinely distinct authorized preferences
    c3 = s["cases"]["Case3_Counterfactual_Lisbon"]
    assert c3["identical_neutral_shortlist_exposure"] is True
    assert c3["non_preference_context_identical"] is True
    assert c3["profile_a_authorized_interests"] == ["architecture", "history", "art"]
    assert c3["profile_b_authorized_interests"] == ["local food", "photography", "neighborhoods"]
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
        early_provisional_exit=False,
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

    # Verify draft_status feedback distinguishes newly installed vs unchanged preserved draft!
    tool_msgs = [
        json.loads(m["content"])
        for m in out["captured_requests"][-1]["messages"]
        if m.get("role") == "tool"
    ]
    assert len(tool_msgs) == 3
    assert tool_msgs[0]["draft_status"]["installed"] is True
    assert tool_msgs[0]["draft_status"]["preserved_existing"] is False
    assert tool_msgs[1]["draft_status"]["installed"] is True
    assert tool_msgs[1]["draft_status"]["preserved_existing"] is False
    # Turn 3 was rejected (unrouted MCA) -> prior Turn 2 draft preserved, NOT newly installed!
    assert tool_msgs[2]["draft_status"]["installed"] is False
    assert tool_msgs[2]["draft_status"]["preserved_existing"] is True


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
    # Explicitly assert the rejected invented-ID call returned UNDISCOVERED_PLACE!
    tool_msgs_c4 = [
        json.loads(m["content"])
        for m in out["captured_requests"][-1]["messages"]
        if m.get("role") == "tool"
    ]
    assert "error" in tool_msgs_c4[0]
    assert tool_msgs_c4[0]["status"] == "rejected"
    assert tool_msgs_c4[0]["code"] == "UNDISCOVERED_PLACE"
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


def test_counterfactual_first_request_model_visible_preferences_and_privacy():
    """Verify Profile A vs B differ ONLY in authorized_interests, share an identical neutral
    shortlist and system/tools payload, and leak zero private canaries."""
    lis_pool, lis_routes = build_lisbon_pool()
    # Add a venue tagged with a private-only exclusion tag to prove local enforcement without projection
    from dataclasses import replace as dc_replace
    canary_excluded_venue = dc_replace(
        lis_pool[0],
        place_id="lis:canary_nightlife_club",
        name="Lisbon Late Night Club",
        category="nightlife",
        tags=("canary_nightlife_exclude", "music"),
    )
    pool_with_canary = (*lis_pool, canary_excluded_venue)

    def _make_brief(interests: tuple[str, ...]) -> TripPlanningBrief:
        return TripPlanningBrief(
            trip_id="g22-c3-lisbon",
            trip_name="Lisbon 2-Day Trip",
            destination="Lisbon, Portugal",
            start_date=date(2027, 6, 12),
            end_date=date(2027, 6, 13),
            currency="EUR",
            participant_count=2,
            hard_constraints=(
                HardConstraintSpec("g22-pub-avoid", "avoid_tag", {"tags": ["crowds"]}, "Avoid crowds.", visibility="everyone"),
                HardConstraintSpec("g22-priv-avoid", "avoid_tag", {"tags": ["canary_nightlife_exclude"]}, "Private exclusion.", visibility="planning_only"),
            ),
            protected_commitments=(
                ProtectedCommitment(
                    item_id="booked:priv",
                    day_date=date(2027, 6, 12),
                    start_hour=19.0,
                    duration_min=90,
                    title="Dinner with SecretCanaryPerson",
                    place="Chiado",
                    protection="booked",
                ),
            ),
            soft_preferences=SoftPreferenceSummary(interests=interests, travel_styles=("relaxed",)),
            member_preferences=(
                AnonymousMemberPreference(
                    "slot-0",
                    interests=(*interests, "canary_private_hobby"),
                    travel_style="relaxed",
                ),
            ),
        )

    brief_neutral = _make_brief(())
    common_shortlist = discover_and_shortlist(
        brief=brief_neutral,
        retriever=FrozenDiscoveryRetriever(pool_with_canary),
        strategy="R0",
        max_visible=12,
    )
    # Local private exclusion MUST have filtered out the canary venue
    assert "lis:canary_nightlife_club" not in common_shortlist.visible_ids

    brief_a = _make_brief(("architecture", "history", "art"))
    brief_b = _make_brief(("local food", "photography", "neighborhoods"))
    neutral_goal = "Plan two relaxed days in Lisbon using the authorized planning preferences."

    def _capture_first_req(brief: TripPlanningBrief, pub_interests: tuple[str, ...]) -> dict:
        captured: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            captured.append(json.loads(request.content.decode("utf8")))
            return _mock_chat_completion(content="Probe done.")

        req = PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="eval-member",
            goal=neutral_goal,
            public_planning_interests=pub_interests,
            budget=PlannerBudget(max_model_calls=1, max_tool_calls=4),
        )

        async def _go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                model = build_deepseek_chat_model(
                    api_key="offline-canary-test",
                    model_name=MODEL_CONFIG["model"],
                    base_url=ENDPOINT,
                    http_async_client=client,
                )
                return await run_planner_agent_async(
                    req,
                    model=model,
                    trip_reader=FrozenTripReader(brief),
                    place_reader=FrozenPlaceReader(pool_with_canary),
                    geo_provider=g22_eval.FrozenGeoDiscoveryProvider(pool_with_canary),
                    routing_provider=FrozenRoutingProvider(lis_routes),
                    protected_secrets=("SecretCanaryPerson", "CANARY_SECRET_42"),
                    exact_lookup_enabled=True,
                    planning_reliability_enabled=True,
                    controlled_draft_enabled=True,
                    evidence_planning_enabled=True,
                    semantic_repair_enabled=True,
                    candidate_discovery_enabled=True,
                    fixed_shortlist_override=common_shortlist,
                    neutral_shortlist_exposure=True,
                    enable_summarization=False,
                )

        asyncio.run(_go())
        return captured[0]

    req_a = _capture_first_req(brief_a, ("architecture", "history", "art"))
    req_b = _capture_first_req(brief_b, ("local food", "photography", "neighborhoods"))

    ctx_a = g22_eval._extract_shortlist_from_request(req_a)
    ctx_b = g22_eval._extract_shortlist_from_request(req_b)

    assert ctx_a["authorized_interests"] == ["architecture", "history", "art"]
    assert ctx_b["authorized_interests"] == ["local food", "photography", "neighborhoods"]
    assert ctx_a["optional_shortlist"] == ctx_b["optional_shortlist"]
    assert {k: v for k, v in ctx_a.items() if k != "authorized_interests"} == {
        k: v for k, v in ctx_b.items() if k != "authorized_interests"
    }
    assert req_a["messages"][0] == req_b["messages"][0]  # Identical system message
    assert req_a["tools"] == req_b["tools"]  # Identical exposed tools

    # Public avoid tag IS projected; private avoid tag, private hobby, and secrets are ABSENT!
    assert ctx_a["avoid_tags"] == ["crowds"]
    for raw_req in (req_a, req_b):
        serialized = json.dumps(raw_req, ensure_ascii=True)
        assert "canary_nightlife_exclude" not in serialized
        assert "canary_private_hobby" not in serialized
        assert "SecretCanaryPerson" not in serialized
        assert "CANARY_SECRET_42" not in serialized


def test_semantic_system_prompt_only_references_exposed_tools_and_sync_async_parity():
    """Verify SEMANTIC_SELECTION_SYSTEM_PROMPT references ONLY the 3 exposed tools,
    and both sync (run_planner_agent) and async (run_planner_agent_async) expose identical tools."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="g22-parity", trip_name="Parity Chicago", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
    )
    reqs = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )

    def _run_pair(candidate_discovery_enabled: bool) -> tuple[dict, dict, tuple[str, ...], tuple[str, ...]]:
        sync_captured: list[dict] = []
        async_captured: list[dict] = []

        def sync_handler(request: httpx.Request) -> httpx.Response:
            sync_captured.append(json.loads(request.content.decode("utf8")))
            return _mock_chat_completion(content="Sync probe done.")

        def async_handler(request: httpx.Request) -> httpx.Response:
            async_captured.append(json.loads(request.content.decode("utf8")))
            return _mock_chat_completion(content="Async probe done.")

        req = PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="eval-member",
            goal="Visit Art Institute of Chicago and Chicago Architecture Center.",
            requirements=reqs,
            public_requirements=reqs,
            budget=PlannerBudget(max_model_calls=1, max_tool_calls=4),
        )
        with httpx.Client(transport=httpx.MockTransport(sync_handler)) as sclient:
            smodel = build_deepseek_chat_model(
                api_key="offline-sync",
                model_name=MODEL_CONFIG["model"],
                base_url=ENDPOINT,
                http_client=sclient,
            )
            sres = run_planner_agent(
                req,
                model=smodel,
                trip_reader=FrozenTripReader(brief),
                place_reader=FrozenPlaceReader(chi_pool),
                geo_provider=g22_eval.FrozenGeoDiscoveryProvider(chi_pool),
                routing_provider=FrozenRoutingProvider(chi_routes),
                exact_lookup_enabled=True,
                planning_reliability_enabled=True,
                controlled_draft_enabled=True,
                evidence_planning_enabled=True,
                semantic_repair_enabled=True,
                candidate_discovery_enabled=candidate_discovery_enabled,
                enable_summarization=False,
            )

        async def _go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(async_handler)) as aclient:
                amodel = build_deepseek_chat_model(
                    api_key="offline-async",
                    model_name=MODEL_CONFIG["model"],
                    base_url=ENDPOINT,
                    http_async_client=aclient,
                )
                return await run_planner_agent_async(
                    req,
                    model=amodel,
                    trip_reader=FrozenTripReader(brief),
                    place_reader=FrozenPlaceReader(chi_pool),
                    geo_provider=g22_eval.FrozenGeoDiscoveryProvider(chi_pool),
                    routing_provider=FrozenRoutingProvider(chi_routes),
                    exact_lookup_enabled=True,
                    planning_reliability_enabled=True,
                    controlled_draft_enabled=True,
                    evidence_planning_enabled=True,
                    semantic_repair_enabled=True,
                    candidate_discovery_enabled=candidate_discovery_enabled,
                    enable_summarization=False,
                )

        ares = asyncio.run(_go())
        return sync_captured[0], async_captured[0], sres.metrics.exposed_tool_names, ares.metrics.exposed_tool_names

    s_on, a_on, st_on, at_on = _run_pair(True)
    assert set(st_on) == set(SEMANTIC_SELECTION_TOOL_NAMES)
    assert set(at_on) == set(SEMANTIC_SELECTION_TOOL_NAMES)
    assert [t["function"]["name"] for t in s_on["tools"]] == [t["function"]["name"] for t in a_on["tools"]]

    # Verify captured semantic system prompt references ONLY exposed tools
    sys_msg = s_on["messages"][0]["content"]
    assert sys_msg == a_on["messages"][0]["content"]
    for allowed_tool in ("update_planning_skeleton", "get_trip_planning_brief", "submit_planner_outcome"):
        assert allowed_tool in sys_msg
    for forbidden_tool in (
        "search_places", "search_web", "read_web_page", "get_place_details",
        "write_todos", "update_draft_itinerary", "validate_draft_itinerary",
        "optimize_itinerary", "repair_itinerary", "get_key_alternatives",
        "get_route", "record_research_fact", "read_research_evidence",
    ):
        assert forbidden_tool not in sys_msg

    # Feature-disabled parity (both expose all 16 tools)
    s_off, a_off, st_off, at_off = _run_pair(False)
    assert set(st_off) == set(EXPECTED_EXPOSED_TOOL_NAMES)
    assert set(at_off) == set(EXPECTED_EXPOSED_TOOL_NAMES)
    assert len(s_off["tools"]) == 16 and len(a_off["tools"]) == 16


def test_selection_authority_rejections_and_unchanged_workspace_state():
    """Directly verify update_planning_skeleton selection authority guards and unchanged state on rejection."""
    chi_anchors, chi_pool, _ = build_chicago_pool()
    brief = TripPlanningBrief(
        trip_id="g22-auth", trip_name="Authority Chicago", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
    )
    ws = PlanningWorkspace(
        run_id="auth-run", trip_id=brief.trip_id, actor_membership_id="m",
        brief=brief, semantic_planning_enabled=True,
    )
    # Register 1 required anchor, 1 approved optional, 1 discovered-but-out-of-shortlist place, 1 discarded place
    anchor = chi_anchors[0]
    opt_ok = next(p for p in chi_pool if p.place_id == "chi:millennium_park")
    out_of_shortlist = next(p for p in chi_pool if p.place_id == "chi:mca_museum")
    discarded_opt = next(p for p in chi_pool if p.place_id == "chi:chicago_riverwalk")
    for p in (anchor, opt_ok, out_of_shortlist, discarded_opt):
        ws.evidence_by_place_id[p.place_id] = p
        ws.evidence_store.register_place_source(p)
    ws.candidate_decisions[anchor.place_id] = "selected"
    ws.candidate_decisions[opt_ok.place_id] = "shortlisted"
    ws.candidate_decisions[discarded_opt.place_id] = "discarded"
    from app.agents.planner_agent.contracts import EntityResolutionStatus, PlaceEntityMatch
    ws.completion_requirements = (GoalRequirement("activity", anchor.name),)
    ws.entity_matches[anchor.name.strip().casefold()] = PlaceEntityMatch(
        candidate_name=anchor.name,
        status=EntityResolutionStatus.RESOLVED,
        matched_place_id=anchor.place_id,
        candidate_place_ids=(anchor.place_id,),
        navigable=True,
        coordinates_verified=True,
    )
    ws.discovery_shortlist_ids = frozenset({opt_ok.place_id})

    tools = build_planner_tools(
        workspace=ws,
        trip_reader=FrozenTripReader(brief),
        place_reader=FrozenPlaceReader(chi_pool),
    )
    sk_tool = next(t for t in tools if t.name == "update_planning_skeleton")

    prior_decisions = dict(ws.candidate_decisions)
    assert ws.planning_skeleton is None

    # 1. Undiscovered ID -> UNDISCOVERED_PLACE
    r1 = sk_tool.invoke({"objectives": ["x"], "days": [{"day_date": "2027-05-15", "candidate_place_ids": ["fake:999"]}]})
    assert "error" in r1 and r1["code"] == "UNDISCOVERED_PLACE"
    assert ws.planning_skeleton is None and ws.candidate_decisions == prior_decisions

    # 2. Discovered but out-of-shortlist ID -> UNAPPROVED_CANDIDATE_ID
    r2 = sk_tool.invoke({"objectives": ["x"], "days": [{"day_date": "2027-05-15", "candidate_place_ids": [out_of_shortlist.place_id]}]})
    assert "error" in r2 and r2["code"] == "UNAPPROVED_CANDIDATE_ID"
    assert ws.planning_skeleton is None and ws.candidate_decisions == prior_decisions

    # 3. Reactivating a discarded candidate -> DISCARDED_CANDIDATE_REACTIVATION
    r3 = sk_tool.invoke({"objectives": ["x"], "candidate_decisions": [{"place_id": discarded_opt.place_id, "status": "shortlisted"}]})
    assert "error" in r3 and r3["code"] == "DISCARDED_CANDIDATE_REACTIVATION"
    assert ws.planning_skeleton is None and ws.candidate_decisions == prior_decisions

    # 4. Discarding a required anchor -> CANNOT_DISCARD_REQUIRED_ANCHOR
    r4 = sk_tool.invoke({"objectives": ["x"], "candidate_decisions": [{"place_id": anchor.place_id, "status": "discarded"}]})
    assert "error" in r4 and r4["code"] == "CANNOT_DISCARD_REQUIRED_ANCHOR"
    assert ws.planning_skeleton is None and ws.candidate_decisions == prior_decisions

    # 5. Duplicate candidate_decisions -> DUPLICATE_CANDIDATE_DECISION
    r5 = sk_tool.invoke({
        "objectives": ["x"],
        "candidate_decisions": [
            {"place_id": opt_ok.place_id, "status": "shortlisted"},
            {"place_id": opt_ok.place_id, "status": "discarded"},
        ],
    })
    assert "error" in r5 and r5["code"] == "DUPLICATE_CANDIDATE_DECISION"
    assert ws.planning_skeleton is None and ws.candidate_decisions == prior_decisions

    # 6. Valid call: optional 'selected' is clamped to 'shortlisted' & required_experiences stripped to ()
    r6 = sk_tool.invoke({
        "objectives": ["Valid semantic selection"],
        "required_experiences": ["Model-injected mandatory obligation"],
        "candidate_decisions": [{"place_id": opt_ok.place_id, "status": "selected"}],
        "days": [{"day_date": "2027-05-15", "theme": "Day 1", "candidate_place_ids": [anchor.place_id, opt_ok.place_id]}],
    })
    assert r6["status"] == "skeleton_updated"
    assert ws.candidate_decisions[opt_ok.place_id] == "shortlisted"
    assert ws.candidate_decisions[anchor.place_id] == "selected"
    assert ws.planning_skeleton is not None
    assert ws.planning_skeleton.required_experiences == ()


def test_multi_turn_get_trip_planning_brief_tool_response_privacy():
    """Verify protected canaries in commitment title/place never leak via Turn 1->Turn 2
    get_trip_planning_brief ToolMessage or subsequent model HTTP requests, while preserving
    scheduling times, durations, authorized interests, and public venue names."""
    lis_pool, lis_routes = build_lisbon_pool()
    brief = TripPlanningBrief(
        trip_id="g22-mt-priv",
        trip_name="Lisbon 2-Day Trip",
        destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12),
        end_date=date(2027, 6, 13),
        currency="EUR",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec("g22-pub-avoid", "avoid_tag", {"tags": ["crowds"]}, "Avoid crowds.", visibility="everyone"),
            HardConstraintSpec("g22-priv-avoid", "avoid_tag", {"tags": ["canary_nightlife_exclude"]}, "Private exclusion.", visibility="planning_only"),
        ),
        protected_commitments=(
            ProtectedCommitment(
                item_id="booked:priv",
                day_date=date(2027, 6, 12),
                start_hour=19.0,
                duration_min=90,
                title="Dinner with SecretCanaryPerson",
                place="PrivateCanaryBistro Chiado",
                protection="booked",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "history", "art"), travel_styles=("relaxed",)),
        member_preferences=(
            AnonymousMemberPreference(
                "slot-0",
                interests=("architecture", "history", "art", "canary_private_hobby"),
                travel_style="relaxed",
            ),
        ),
    )

    captured: list[dict] = []
    idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf8")))
        i = idx["n"]
        idx["n"] += 1
        if i == 0:
            return _mock_chat_completion(
                tool_calls=[{"id": "t1_brief", "name": "get_trip_planning_brief", "args": {}}]
            )
        return _mock_chat_completion(content="Reviewed trip brief.")

    req = PlannerRequest(
        trip_id=brief.trip_id,
        actor_membership_id="eval-member",
        goal="Plan two relaxed days in Lisbon using the authorized planning preferences.",
        public_planning_interests=("architecture", "history", "art"),
        budget=PlannerBudget(max_model_calls=3, max_tool_calls=4),
    )

    async def _go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = build_deepseek_chat_model(
                api_key="offline-mt-privacy",
                model_name=MODEL_CONFIG["model"],
                base_url=ENDPOINT,
                http_async_client=client,
            )
            return await run_planner_agent_async(
                req,
                model=model,
                trip_reader=FrozenTripReader(brief),
                place_reader=FrozenPlaceReader(lis_pool),
                geo_provider=g22_eval.FrozenGeoDiscoveryProvider(lis_pool),
                routing_provider=FrozenRoutingProvider(lis_routes),
                protected_secrets=("SecretCanaryPerson", "PrivateCanaryBistro", "CANARY_SECRET_42"),
                exact_lookup_enabled=True,
                planning_reliability_enabled=True,
                controlled_draft_enabled=True,
                evidence_planning_enabled=True,
                semantic_repair_enabled=True,
                candidate_discovery_enabled=True,
                enable_summarization=False,
            )

    asyncio.run(_go())
    assert len(captured) == 2

    # Verify BOTH initial request (Turn 1) and subsequent request (Turn 2) contain zero private canaries
    for raw_req in captured:
        serialized = json.dumps(raw_req, ensure_ascii=True)
        for canary in (
            "SecretCanaryPerson",
            "PrivateCanaryBistro",
            "CANARY_SECRET_42",
            "canary_nightlife_exclude",
            "canary_private_hobby",
        ):
            assert canary not in serialized

    # Verify authorized interests remain visible in initial compact context
    ctx0 = g22_eval._extract_shortlist_from_request(captured[0])
    assert ctx0["authorized_interests"] == ["architecture", "history", "art"]

    # Inspect the actual serialized get_trip_planning_brief ToolMessage in Turn 2
    tool_msgs = [
        json.loads(m["content"])
        for m in captured[1]["messages"]
        if m.get("role") == "tool"
    ]
    assert len(tool_msgs) == 1
    commitments = tool_msgs[0]["protected_commitments"]
    assert len(commitments) == 1
    c0 = commitments[0]
    assert c0["item_id"] == "booked:priv"
    assert c0["day_date"] == "2027-06-12"
    assert c0["start_hour"] == 19.0
    assert c0["duration_min"] == 90
    assert c0["protection"] == "booked"
    assert c0["title"] == "Dinner with [private]"
    assert c0["place"] == "[private] Chiado"
