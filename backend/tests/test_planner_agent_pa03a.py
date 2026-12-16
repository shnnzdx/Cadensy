"""PA-03A scripted planning mechanisms; independent of Dataset V1 and Hidden Oracle."""

from __future__ import annotations

from datetime import date
from dataclasses import replace

from langchain_core.messages import AIMessage

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    EvidenceStatus,
    FactEvidence,
    FlexibleConstraintSpec,
    HardConstraintSpec,
    InMemoryPlaceEvidenceReader,
    InMemoryTripFactsReader,
    PlannerBudget,
    PlannerRequest,
    ProtectedCommitment,
    VerificationLevel,
    build_domain_state_anchor,
    deserialize_run_snapshot,
    export_run_snapshot,
    restore_workspace_from_snapshot,
    run_planner_agent,
    serialize_run_snapshot,
)
from app.agents.planner_agent.runtime import _build_progress_state
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
from tests.test_planner_agent_pa01 import ScriptedChatModel, _kyoto_brief, _kyoto_places


def _setup(*, hard_budget: bool = False, protected: bool = False):
    brief = replace(
        _kyoto_brief(),
        hard_constraints=(
            (HardConstraintSpec("budget", "budget_ceiling", {"max_total_per_person": 10.0}, "Budget"),)
            if hard_budget else ()
        ),
        flexible_constraints=(
            FlexibleConstraintSpec("fc-1", "walk_limit", {"max_km_per_day": 2.0}, "Prefer short walks"),
        ),
        member_preferences=(
            AnonymousMemberPreference("member_1", ("culture",), "Relaxed", 60.0),
            AnonymousMemberPreference("member_2", ("nature",), "Full schedule", 90.0),
        ),
        protected_commitments=(
            ProtectedCommitment("item-fixed", date(2026, 10, 10), 9.0, 60, "Booked Morning", "Kyoto", "booked"),
        ) if protected else (),
    )
    reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    places = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
    ws = PlanningWorkspace("run-a", brief.trip_id, "m-1", brief=brief, goal="Explore Kyoto")
    tools = {tool.name: tool for tool in build_planner_tools(workspace=ws, trip_reader=reader, place_reader=places)}
    return brief, reader, ws, tools


def test_skeleton_preserves_pace_flexible_needs_and_protected_anchors() -> None:
    brief, _, ws, tools = _setup(protected=True)
    initial = tools["update_planning_skeleton"].invoke({
        "objectives": ["Culture and nature"],
        "days": [{"day_date": "2026-10-10", "theme": "heritage", "unfilled_slots": ["afternoon nature"]}],
        "required_experiences": ["culture", "nature"],
    })
    assert initial["status"] == "skeleton_updated"
    assert initial["protected_commitments"] == 1
    assert len(initial["pace_considerations"]) == 1
    assert "rest" in initial["pace_considerations"][0]
    assert "member_" not in str(initial["pace_considerations"])
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Culture and nature"], "days": [],
    })
    assert ws.planning_skeleton.revision == 2
    assert ws.planning_skeleton.fixed_commitments == brief.protected_commitments
    assert len(ws.planning_skeleton.pace_considerations) == 1
    anchor = build_domain_state_anchor(
        workspace=ws, todos=None, goal="Explore Kyoto", remaining_research_summary={}, max_chars=4000,
    )
    assert "Protected commitments" in anchor and "Booked Morning" in anchor
    assert "flexible preferences" in anchor and "walk_limit" not in anchor


def test_same_trip_goal_with_different_pace_changes_soft_planning_intent() -> None:
    brief, _, first_ws, first_tools = _setup()
    first_tools["update_planning_skeleton"].invoke({"objectives": ["Kyoto culture"]})
    balanced = replace(brief, member_preferences=(
        AnonymousMemberPreference("member_1", ("culture",), "Balanced", 60.0),
        AnonymousMemberPreference("member_2", ("nature",), "Balanced", 90.0),
    ))
    reader = InMemoryTripFactsReader({balanced.trip_id: balanced}, {balanced.trip_id: {"m-1"}})
    second_ws = PlanningWorkspace("run-b", balanced.trip_id, "m-1", brief=balanced, goal="Kyoto culture")
    second_tools = {
        tool.name: tool for tool in build_planner_tools(
            workspace=second_ws, trip_reader=reader,
            place_reader=InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()}),
        )
    }
    second_tools["update_planning_skeleton"].invoke({"objectives": ["Kyoto culture"]})
    assert first_ws.planning_skeleton.objectives == second_ws.planning_skeleton.objectives
    from app.agents.planner_agent.group_intelligence import pace_cost
    assert pace_cost(brief, [300]) != pace_cost(balanced, [300])
    assert first_ws.planning_skeleton.pace_considerations == second_ws.planning_skeleton.pace_considerations


def test_candidate_decisions_make_research_gaps_decision_linked_and_survive_snapshot() -> None:
    brief, reader, ws, tools = _setup(hard_budget=True)
    tools["search_places"].invoke({"limit": 20})
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Explore Kyoto"],
        "days": [{"day_date": "2026-10-10", "candidate_place_ids": ["kyoto-kiyomizu"]}],
        "candidate_decisions": [
            {"place_id": "kyoto-kiyomizu", "status": "selected"},
            {"place_id": "kyoto-unknown-cafe", "status": "discarded"},
        ],
    })
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:kyoto-unknown-cafe" not in state["known_required_research_gaps"]
    assert "opening_hours:kyoto-unknown-cafe" not in state["known_required_research_gaps"]
    assert not state["known_required_research_gaps"]
    assert state["candidate_decision_counts"]["discarded"] == 1
    assert tools["update_draft_itinerary"].invoke({
        "days": [{"day_index": 1, "day_date": "2026-10-10", "activities": [
            {"place_id": "kyoto-unknown-cafe", "start_hour": 12.0},
        ]}],
    })["status"] == "rejected"
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Explore Kyoto"],
        "candidate_decisions": [{"place_id": "kyoto-unknown-cafe", "status": "selected"}],
    })
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:kyoto-unknown-cafe" in state["optional_research_gaps"]
    assert "opening_hours:kyoto-unknown-cafe" in state["known_required_research_gaps"]
    ws.goal = "Please research Hidden Alley Teahouse even if we do not visit."
    ws.candidate_decisions["kyoto-unknown-cafe"] = "discarded"
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:kyoto-unknown-cafe" in state["known_required_research_gaps"]
    requested = tools["get_place_details"].invoke({"place_id": "kyoto-unknown-cafe"})
    assert requested["place"]["gap_priority"] == "blocking"
    ws.candidate_decisions["kyoto-unknown-cafe"] = "selected"

    raw = serialize_run_snapshot(export_run_snapshot(workspace=ws, goal="Explore Kyoto"))
    restored, _ = restore_workspace_from_snapshot(
        deserialize_run_snapshot(raw), expected_trip_id=brief.trip_id,
        expected_actor_membership_id="m-1", trip_reader=reader,
    )
    assert restored.planning_skeleton.revision == 2
    assert restored.candidate_decisions["kyoto-unknown-cafe"] == "selected"
    assert restored.planning_skeleton.pace_considerations == ws.planning_skeleton.pace_considerations


def test_unknown_price_without_ceiling_can_remain_a_provisional_cost_disclosure() -> None:
    _, _, ws, tools = _setup()
    place = replace(_kyoto_places()[0], place_id="unknown-ticket", price_per_person=None)
    ws.evidence_by_place_id[place.place_id] = place
    ws.evidence_store.register_place_source(place)
    response = tools["update_draft_itinerary"].invoke({
        "days": [{"day_index": 1, "day_date": "2026-10-10", "activities": [
            {"place_id": "unknown-ticket", "start_hour": 10.0, "duration_min": 90},
        ]}],
    })
    assert response["status"] == "draft_updated"
    assert response["has_unknown_prices"] is True
    assert response["cost_upper_bound"] is None
    assert response["price_disclosures"][0] == {
        "place_id": "unknown-ticket", "kind": "unknown",
        "lower_bound": None, "upper_bound": None, "upper_bound_reliable": False,
    }
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:unknown-ticket" not in state["known_required_research_gaps"]
    ws.goal = f"Please research {place.name} for this trip."
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:unknown-ticket" in state["known_required_research_gaps"]


def test_unfilled_skeleton_need_cannot_be_certified_complete() -> None:
    source, _, _, _ = _setup()
    brief = replace(source, end_date=source.start_date)
    reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    ws = PlanningWorkspace("run-slots", brief.trip_id, "m-1", brief=brief)
    tools = {tool.name: tool for tool in build_planner_tools(
        workspace=ws, trip_reader=reader,
        place_reader=InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()}),
    )}
    tools["search_places"].invoke({"query": "Kiyomizu"})
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Kyoto heritage"],
        "days": [{"day_date": "2026-10-10", "unfilled_slots": ["evening nature"]}],
    })
    tools["update_draft_itinerary"].invoke({
        "days": [{"day_index": 1, "day_date": "2026-10-10", "activities": [
            {"place_id": "kyoto-kiyomizu", "start_hour": 10.0, "duration_min": 90},
        ]}],
    })
    first = tools["validate_draft_itinerary"].invoke({})
    assert first["is_valid"] is False
    assert any(f["code"] == "UNFILLED_PLANNING_NEEDS" for f in first["errors"])
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Kyoto heritage"],
        "days": [{"day_date": "2026-10-10", "unfilled_slots": []}],
    })
    second = tools["validate_draft_itinerary"].invoke({})
    assert not any(f["code"] == "UNFILLED_PLANNING_NEEDS" for f in second["errors"])


def test_skeleton_revision_invalidates_a_previously_valid_draft() -> None:
    brief, reader, ws, tools = _setup()
    ws.brief = replace(brief, end_date=brief.start_date)
    reader._briefs[brief.trip_id] = ws.brief
    tools["search_places"].invoke({"query": "Kiyomizu"})
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Visit a temple"],
        "days": [{"day_date": "2026-10-10", "candidate_place_ids": ["kyoto-kiyomizu"]}],
    })
    tools["update_draft_itinerary"].invoke({
        "days": [{"day_index": 1, "day_date": "2026-10-10", "activities": [
            {"place_id": "kyoto-kiyomizu", "start_hour": 10.0},
        ]}],
    })
    assert tools["validate_draft_itinerary"].invoke({})["is_valid"] is True
    assert _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())["recommended_next_action"] == "submit_outcome"

    tools["update_planning_skeleton"].invoke({
        "objectives": ["Visit a temple"],
        "days": [{"day_date": "2026-10-10", "unfilled_slots": ["evening walk"]}],
        "candidate_decisions": [{"place_id": "kyoto-kiyomizu", "status": "relevant"}],
    })
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert ws.last_validation is None
    assert state["validation_status"] == "not_run"
    assert state["recommended_next_action"] == "validate_draft"
    assert tools["validate_draft_itinerary"].invoke({})["is_valid"] is False

    tools["update_planning_skeleton"].invoke({
        "objectives": ["Visit a temple"], "days": [],
    })
    assert tools["validate_draft_itinerary"].invoke({})["is_valid"] is True
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Visit a temple"], "days": [],
        "candidate_decisions": [{"place_id": "kyoto-kiyomizu", "status": "discarded"}],
    })
    assert ws.last_validation is None
    assert _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())["recommended_next_action"] == "validate_draft"
    discarded = tools["validate_draft_itinerary"].invoke({})
    assert discarded["is_valid"] is False
    assert any(f["code"] == "DISCARDED_DRAFT_CANDIDATE" for f in discarded["errors"])


def test_replacing_draft_drops_draft_only_selection_but_keeps_skeleton_and_goal_targets() -> None:
    brief, _, ws, tools = _setup(hard_budget=True, protected=True)
    tools["search_places"].invoke({"limit": 20})
    draft = lambda pid: {"days": [{"day_index": 1, "day_date": "2026-10-10", "activities": [
        {"place_id": pid, "start_hour": 12.0},
    ]}]}
    assert tools["update_draft_itinerary"].invoke(draft("kyoto-unknown-cafe"))["status"] == "draft_updated"
    assert "price:kyoto-unknown-cafe" in _build_progress_state(
        workspace=ws, lifecycle=None, budget=PlannerBudget(),
    )["optional_research_gaps"]
    assert tools["update_draft_itinerary"].invoke(draft("kyoto-kiyomizu"))["status"] == "draft_updated"
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:kyoto-unknown-cafe" not in state["known_required_research_gaps"]
    assert tools["get_place_details"].invoke({"place_id": "kyoto-unknown-cafe"})["place"]["gap_priority"] != "blocking"

    tools["update_planning_skeleton"].invoke({
        "objectives": ["Tea and temples"],
        "days": [{"day_date": "2026-10-11", "candidate_place_ids": ["kyoto-unknown-cafe"]}],
        "candidate_decisions": [{"place_id": "kyoto-unknown-cafe", "status": "selected"}],
    })
    assert ws.planning_skeleton.fixed_commitments == brief.protected_commitments
    assert "price:kyoto-unknown-cafe" in _build_progress_state(
        workspace=ws, lifecycle=None, budget=PlannerBudget(),
    )["optional_research_gaps"]
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Tea and temples"], "days": [],
        "candidate_decisions": [{"place_id": "kyoto-unknown-cafe", "status": "discarded"}],
    })
    ws.goal = "Please research Hidden Alley Teahouse even if we skip it."
    from app.agents.planner_agent.tools import _workspace_place_readiness
    assert "price" in _workspace_place_readiness(
        ws, ws.evidence_by_place_id["kyoto-unknown-cafe"], brief,
    )["research_gaps"]


def test_research_gaps_use_candidate_activity_date_and_keep_unassigned_date_uncertainty() -> None:
    brief, reader, _, _ = _setup(hard_budget=True)
    place = replace(
        _kyoto_places()[0], place_id="dated-temple", name="Dated Temple",
        price_per_person=None, opens_hour=None, closes_hour=None, opening_hours_text=None,
    )
    ws = PlanningWorkspace("run-dated", brief.trip_id, "m-1", brief=brief, goal="Kyoto temples")
    tools = {tool.name: tool for tool in build_planner_tools(
        workspace=ws, trip_reader=reader,
        place_reader=InMemoryPlaceEvidenceReader({"Kyoto": (place,)}),
    )}
    tools["search_places"].invoke({"limit": 5})
    for fact_type, value, unit in (
        ("price", 5.0, "per_person"), ("opening_hours", "Su 09:00-17:00", None),
    ):
        fact = FactEvidence(
            evidence_id=f"sunday-{fact_type}", subject_place_id=place.place_id,
            fact_type=fact_type, value=value, source_provider="fixture",
            original_source_url="fixture://sunday", retrieval_timestamp="2026-10-01T00:00:00Z",
            supporting_excerpt="Sunday fact", status=EvidenceStatus.SUPPORTED,
            verification_level=VerificationLevel.CONSTRAINT_ELIGIBLE,
            applicable_date="2026-10-11", currency="USD" if fact_type == "price" else None,
            unit=unit,
        )
        ws.evidence_store.facts_by_id[fact.evidence_id] = fact
    ws.evidence_store.facts_by_id["saturday-price"] = FactEvidence(
        evidence_id="saturday-price", subject_place_id=place.place_id,
        fact_type="price", value=15.0, source_provider="fixture",
        original_source_url="fixture://saturday", retrieval_timestamp="2026-10-01T00:00:00Z",
        supporting_excerpt="Saturday ticket", status=EvidenceStatus.SUPPORTED,
        verification_level=VerificationLevel.CONSTRAINT_ELIGIBLE,
        applicable_date="2026-10-10", currency="USD", unit="per_person",
    )

    tools["update_planning_skeleton"].invoke({
        "objectives": ["Visit a temple"],
        "days": [{"day_date": "2026-10-11", "candidate_place_ids": [place.place_id]}],
        "candidate_decisions": [{"place_id": place.place_id, "status": "selected"}],
    })
    sunday = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:dated-temple" not in sunday["known_required_research_gaps"]
    assert "opening_hours:dated-temple" not in sunday["known_required_research_gaps"]
    sunday_place = tools["get_place_details"].invoke({"place_id": place.place_id})["place"]
    assert sunday_place["effective_facts"]["price"]["value"] == 5.0
    assert sunday_place["gap_priority"] == "resolved"

    tools["update_planning_skeleton"].invoke({"objectives": ["Visit a temple"], "days": []})
    unassigned = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "date_unassigned:dated-temple" in unassigned["known_required_research_gaps"]
    assert tools["get_place_details"].invoke({"place_id": place.place_id})["place"]["date_assignment_status"] == "unassigned"

    tools["update_draft_itinerary"].invoke({
        "days": [{"day_index": 1, "day_date": "2026-10-11", "activities": [
            {"place_id": place.place_id, "start_hour": 10.0},
        ]}],
    })
    drafted_sunday = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "date_unassigned:dated-temple" not in drafted_sunday["known_required_research_gaps"]
    assert "price:dated-temple" not in drafted_sunday["known_required_research_gaps"]

    tools["update_draft_itinerary"].invoke({
        "days": [{"day_index": 1, "day_date": "2026-10-10", "activities": [
            {"place_id": place.place_id, "start_hour": 10.0},
        ]}],
    })
    saturday = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    assert "price:dated-temple" not in saturday["known_required_research_gaps"]
    assert "opening_hours:dated-temple" in saturday["known_required_research_gaps"]
    saturday_place = tools["get_place_details"].invoke({"place_id": place.place_id})["place"]
    assert saturday_place["effective_facts"]["price"]["value"] == 15.0
    assert saturday_place["effective_facts_date"] == "2026-10-10"
    assert saturday_place["gap_priority"] == "blocking"
    validation = tools["validate_draft_itinerary"].invoke({})
    assert validation["constraint_evaluations"] == []
    assert any(e["code"] == "REQUIRED_CONSTRAINT_REVIEW" for e in validation["errors"])
    assert any(c.kind == "budget_ceiling" for c in ws.last_validation.violated_constraints)


def test_repeated_empty_search_emits_strategy_advice_without_erasing_need() -> None:
    _, _, ws, tools = _setup()
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Find a ceramics workshop"],
        "days": [{"day_date": "2026-10-10", "unfilled_slots": ["ceramics workshop"]}],
    })
    first = tools["search_places"].invoke({"query": "nonexistent ceramics workshop xyz"})
    second = tools["search_places"].invoke({"query": "nonexistent ceramics workshop xyz"})
    assert first["count"] == second["count"] == 0
    assert "planning_advice" in second
    assert ws.repeated_empty_search_count == 1
    assert ws.planning_skeleton.days[0].unfilled_slots == ("ceramics workshop",)
    assert _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())[
        "recommended_next_action"
    ] == "revise_search_strategy_or_choose_alternative"


def test_closed_run_cannot_commit_a_skeleton() -> None:
    brief, reader, ws, _ = _setup()

    class ClosedRun:
        def can_commit_state(self) -> bool:
            return False

        def commit_if_active(self, fn):
            return False, None

    tools = {
        tool.name: tool for tool in build_planner_tools(
            workspace=ws, trip_reader=reader,
            place_reader=InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()}),
            lifecycle=ClosedRun(),
        )
    }
    response = tools["update_planning_skeleton"].invoke({"objectives": ["Kyoto"]})
    assert response["status"] == "rejected"
    assert ws.planning_skeleton is None
    assert not ws.planning_events


def test_independent_synthetic_kyoto_planning_advances_with_unknown_price_but_hard_budget_stays_unproved() -> None:
    brief, reader, _, _ = _setup(hard_budget=True)
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
    model = ScriptedChatModel(responses=[
        AIMessage(content="", tool_calls=[{"id": "a1", "name": "get_trip_planning_brief", "args": {}}]),
        AIMessage(content="", tool_calls=[{"id": "a2", "name": "update_planning_skeleton", "args": {
            "objectives": ["Culture, nature and tea"],
            "days": [{"day_date": "2026-10-10", "unfilled_slots": ["tea stop"]}],
            "required_experiences": ["culture", "nature"],
        }}]),
        AIMessage(content="", tool_calls=[{"id": "a3", "name": "search_places", "args": {"limit": 20}}]),
        AIMessage(content="", tool_calls=[{"id": "a4", "name": "update_planning_skeleton", "args": {
            "objectives": ["Culture, nature and tea"],
            "days": [{"day_date": "2026-10-10", "candidate_place_ids": ["kyoto-unknown-cafe"]}],
            "candidate_decisions": [
                {"place_id": "kyoto-unknown-cafe", "status": "selected"},
                {"place_id": "kyoto-luxury-steak", "status": "discarded"},
            ],
        }}]),
        AIMessage(content="", tool_calls=[{"id": "a5", "name": "update_draft_itinerary", "args": {
            "days": [{"day_index": 1, "day_date": "2026-10-10", "theme": "Tea", "activities": [
                {"place_id": "kyoto-unknown-cafe", "start_hour": 12.0, "duration_min": 60},
            ]}],
            "assumptions": ["Ticket price is unknown."],
        }}]),
        AIMessage(content="", tool_calls=[{"id": "a6", "name": "validate_draft_itinerary", "args": {}}]),
        AIMessage(content="", tool_calls=[{"id": "a7", "name": "submit_planner_outcome", "args": {
            "status": "incomplete", "summary": "Provisional tea stop; budget unverified.",
            "blockers": ["Ticket price unknown."],
        }}]),
        AIMessage(content="Provisional result."),
    ])
    result = run_planner_agent(
        PlannerRequest(brief.trip_id, "m-1", "Kyoto culture, nature and tea", PlannerBudget(max_model_calls=9)),
        model=model, trip_reader=reader, place_reader=place_reader,
    )
    assert result.draft_itinerary is not None
    assert result.draft_itinerary.has_unknown_prices
    assert result.draft_itinerary.cost_upper_bound is None
    assert result.draft_itinerary.days[0].activities[0].cost_kind.value == "unknown"
    assert not result.validation.is_valid
    assert result.metrics.first_skeleton_turn == 2
    assert result.metrics.first_draft_turn == 5
    assert result.metrics.candidate_discard_count == 1
    assert result.metrics.draft_update_count == 1
    assert result.metrics.validation_attempt_count == 2
    assert "skeleton_created" in result.metrics.planning_progress_events
    assert result.metrics.member_interest_coverage_count == 0
    assert any(
        "Skeleton r1" in str(message.content)
        for batch in model.seen_messages_history
        for message in batch
    )
