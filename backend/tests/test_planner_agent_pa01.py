"""PA-01 integration and acceptance tests for the next-generation Planner Agent.

All tests execute the REAL LangChain (1.6.0) + LangGraph (1.3.3) runtime with a
deterministic scripted ``BaseChatModel`` — no mock-function shortcuts and zero
paid network/model calls.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from sqlalchemy import MetaData, create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agents.planner_agent import (
    EXPECTED_EXPOSED_TOOL_NAMES,
    CadensyPlaceCacheReader,
    ConstraintEvaluationStatus,
    DraftActivity,
    DraftDay,
    DraftItinerary,
    FactProvenance,
    FactSourceKind,
    HardConstraintSpec,
    InMemoryPlaceEvidenceReader,
    InMemoryTripFactsReader,
    PlaceEvidence,
    PlannerAuthorizationError,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    SoftPreferenceSummary,
    SqlAlchemyTripFactsReader,
    TripPlanningBrief,
    build_deepseek_chat_model,
    create_planner_agent,
    inspect_exposed_tool_names,
    run_planner_agent,
    validate_draft_itinerary,
)
from app.agents.planner_agent.tools import PlanningWorkspace
from app.db.models import (
    MemberConstraint,
    MemberConstraintPrivate,
    Place,
    Plan,
    PlanItem,
    TimeCard,
    Preference,
    Trip,
    TripMembership,
    User,
)


# ---------------------------------------------------------------------------
# Deterministic Scripted BaseChatModel (exercises real LangChain/LangGraph loop)
# ---------------------------------------------------------------------------


class ScriptedChatModel(BaseChatModel):
    """Deterministic chat model that replays scripted AIMessages through LangGraph."""

    responses: list[AIMessage]
    call_index: int = 0
    bound_tool_names: list[str] = []
    seen_messages_history: list[list[BaseMessage]] = []

    @property
    def _llm_type(self) -> str:
        return "scripted_planner_test"

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:
        names: list[str] = []
        for item in tools:
            if hasattr(item, "name"):
                names.append(str(item.name))
            elif isinstance(item, dict) and "name" in item:
                names.append(str(item["name"]))
            elif isinstance(item, dict) and isinstance(item.get("function"), dict):
                names.append(str(item["function"]["name"]))
        self.bound_tool_names = sorted(names)
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self.seen_messages_history.append(list(messages))
        idx = min(self.call_index, len(self.responses) - 1)
        self.call_index += 1
        return ChatResult(generations=[ChatGeneration(message=self.responses[idx])])


# ---------------------------------------------------------------------------
# Deterministic Fixtures
# ---------------------------------------------------------------------------


def _kyoto_places() -> tuple[PlaceEvidence, ...]:
    prov = FactProvenance(
        source=FactSourceKind.DETERMINISTIC_FIXTURE,
        source_ref="fixture:kyoto",
        verified=True,
    )
    return (
        PlaceEvidence(
            place_id="kyoto-kiyomizu",
            name="Kiyomizu-dera Temple",
            destination="Kyoto",
            category="landmark",
            address="1-294 Kiyomizu, Higashiyama Ward, Kyoto",
            latitude=34.9949,
            longitude=135.7850,
            price_per_person=5.0,
            duration_min=90,
            opens_hour=6.0,
            closes_hour=18.0,
            opening_hours_text="06:00-18:00",
            is_meal_venue=False,
            tags=("culture", "temple", "historic"),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="kyoto-nishiki-veg",
            name="Shigetsu Vegetarian Kitchen",
            destination="Kyoto",
            category="restaurant",
            address="Higashiyama, Kyoto",
            latitude=34.9970,
            longitude=135.7810,
            price_per_person=22.0,
            duration_min=60,
            opens_hour=11.0,
            closes_hour=15.0,
            opening_hours_text="11:00-15:00",
            is_meal_venue=True,
            tags=("restaurant", "food", "local"),
            dietary_tags=("vegetarian", "vegan"),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="kyoto-arashiyama",
            name="Arashiyama Bamboo Grove",
            destination="Kyoto",
            category="park",
            address="Sagaogurayama, Ukyo Ward, Kyoto",
            latitude=35.0170,
            longitude=135.6713,
            price_per_person=0.0,
            duration_min=90,
            opens_hour=7.0,
            closes_hour=19.0,
            opening_hours_text="07:00-19:00",
            is_meal_venue=False,
            tags=("nature", "park", "scenic"),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="kyoto-museum",
            name="Kyoto National Museum",
            destination="Kyoto",
            category="museum",
            address="527 Chayacho, Higashiyama Ward, Kyoto",
            latitude=34.9899,
            longitude=135.7731,
            price_per_person=12.0,
            duration_min=90,
            opens_hour=9.5,
            closes_hour=17.0,
            opening_hours_text="09:30-17:00",
            is_meal_venue=False,
            tags=("museum", "culture", "indoor"),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="kyoto-luxury-steak",
            name="Gion Luxury Steakhouse",
            destination="Kyoto",
            category="restaurant",
            address="Gion, Kyoto",
            latitude=35.0037,
            longitude=135.7785,
            price_per_person=180.0,
            duration_min=90,
            opens_hour=17.0,
            closes_hour=22.0,
            opening_hours_text="17:00-22:00",
            is_meal_venue=True,
            tags=("restaurant", "nightlife", "upscale"),
            dietary_tags=(),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="kyoto-unknown-cafe",
            name="Hidden Alley Teahouse",
            destination="Kyoto",
            category="cafe",
            address="Pontocho, Kyoto",
            latitude=35.0061,
            longitude=135.7711,
            price_per_person=None,
            duration_min=None,
            opens_hour=None,
            closes_hour=None,
            opening_hours_text=None,
            is_meal_venue=True,
            tags=("cafe", "tea"),
            dietary_tags=("vegetarian",),
            provenance=prov,
        ),
    )


def _kyoto_brief(
    *,
    trip_id: str = "trip-kyoto-1",
    start_date: date | None = date(2026, 10, 10),
    end_date: date | None = date(2026, 10, 11),
    hard_constraints: tuple[HardConstraintSpec, ...] = (),
) -> TripPlanningBrief:
    unknowns = () if (start_date and end_date) else ("trip_dates",)
    return TripPlanningBrief(
        trip_id=trip_id,
        trip_name="Autumn Kyoto",
        destination="Kyoto",
        start_date=start_date,
        end_date=end_date,
        currency="USD",
        participant_count=3,
        hard_constraints=hard_constraints,
        soft_preferences=SoftPreferenceSummary(
            interests=("culture", "nature", "food"),
            travel_styles=("balanced",),
            ideal_budget_per_person=80.0,
        ),
        unknown_facts=unknowns,
        provenance=FactProvenance(
            source=FactSourceKind.DETERMINISTIC_FIXTURE,
            source_ref=f"fixture:{trip_id}",
            verified=True,
        ),
    )


# ---------------------------------------------------------------------------
# AC-1: Framework & Harness Initialization + Exact Tool Inventory
# ---------------------------------------------------------------------------


def test_harness_initializes_with_strict_travel_scoped_tool_inventory() -> None:
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
    workspace = PlanningWorkspace(
        run_id="run-init", trip_id=brief.trip_id, actor_membership_id="m-org"
    )
    model = ScriptedChatModel(responses=[AIMessage(content="ok")])

    agent, exposed = create_planner_agent(
        model=model,
        workspace=workspace,
        trip_reader=trip_reader,
        place_reader=place_reader,
        budget=PlannerBudget(),
    )

    assert set(exposed) == EXPECTED_EXPOSED_TOOL_NAMES
    assert set(inspect_exposed_tool_names(agent)) == EXPECTED_EXPOSED_TOOL_NAMES

    forbidden = {
        "ls",
        "read_file",
        "write_file",
        "edit_file",
        "glob",
        "grep",
        "execute",
        "shell",
        "task",
        "delete_file",
    }
    assert forbidden.isdisjoint(exposed)

    # Verify DeepSeek model factory initializes lazily without network I/O
    deepseek_model = build_deepseek_chat_model(api_key="sk-test-no-network")
    assert deepseek_model is not None


# ---------------------------------------------------------------------------
# AC-2 & AC-3: Autonomous Tool Selection + Structured Multi-Day Candidate
# ---------------------------------------------------------------------------


def test_agent_autonomously_uses_tools_and_produces_validated_multiday_draft() -> None:
    brief = _kyoto_brief(
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-budget",
                kind="budget_ceiling",
                params={"max_total_per_person": 100.0},
                safe_summary="This would push the trip past a required budget ceiling.",
            ),
            HardConstraintSpec(
                constraint_id="hc-diet",
                kind="dietary",
                params={"required_tags": ["vegetarian"]},
                safe_summary="This place does not meet a required dietary need.",
            ),
        )
    )
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t1",
                        "name": "write_todos",
                        "args": {
                            "todos": [
                                {"content": "Inspect trip brief", "status": "in_progress"},
                                {"content": "Search Kyoto places", "status": "pending"},
                                {"content": "Draft and validate 2-day plan", "status": "pending"},
                            ]
                        },
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "t2", "name": "get_trip_planning_brief", "args": {}},
                    {"id": "t3", "name": "search_places", "args": {"limit": 10}},
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t4",
                        "name": "update_draft_itinerary",
                        "args": {
                            "days": [
                                {
                                    "day_index": 1,
                                    "day_date": "2026-10-10",
                                    "theme": "Historic Higashiyama",
                                    "activities": [
                                        {
                                            "place_id": "kyoto-kiyomizu",
                                            "start_hour": 9.0,
                                            "duration_min": 90,
                                            "rationale": "Morning temple visit",
                                        },
                                        {
                                            "place_id": "kyoto-nishiki-veg",
                                            "start_hour": 12.0,
                                            "duration_min": 60,
                                            "rationale": "Verified vegetarian lunch",
                                        },
                                    ],
                                    "planned_legs": [
                                        {
                                            "origin_place_id": "kyoto-kiyomizu",
                                            "destination_place_id": "kyoto-nishiki-veg",
                                            "mode": "walk",
                                        }
                                    ],
                                },
                                {
                                    "day_index": 2,
                                    "day_date": "2026-10-11",
                                    "theme": "Culture & Nature",
                                    "activities": [
                                        {
                                            "place_id": "kyoto-museum",
                                            "start_hour": 10.0,
                                            "duration_min": 90,
                                            "rationale": "Indoor cultural anchor",
                                        },
                                        {
                                            "place_id": "kyoto-arashiyama",
                                            "start_hour": 14.0,
                                            "duration_min": 90,
                                            "rationale": "Afternoon nature walk",
                                        },
                                    ],
                                    "planned_legs": [
                                        {
                                            "origin_place_id": "kyoto-museum",
                                            "destination_place_id": "kyoto-arashiyama",
                                            "mode": "walk",
                                        }
                                    ],
                                },
                            ],
                            "tradeoffs": ["Prioritized vegetarian-verified lunch and low-cost sights."],
                        },
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "t5", "name": "validate_draft_itinerary", "args": {}},
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t6",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "completed",
                            "summary": "2-day Kyoto candidate itinerary fits budget and dietary needs.",
                            "tradeoffs": ["Balanced temples, museum, and nature under $100/person."],
                        },
                    }
                ],
            ),
            AIMessage(content="Candidate 2-day Kyoto itinerary is ready for review."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Build a balanced 2-day Kyoto itinerary for 3 friends.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    assert result.status is PlannerOutcomeStatus.COMPLETED
    assert result.validation.is_valid is True
    assert result.draft_itinerary is not None
    assert len(result.draft_itinerary.days) == 2
    assert result.draft_itinerary.estimated_known_cost_per_person == 39.0
    assert result.draft_itinerary.has_unknown_prices is False
    assert len(result.task_plan) == 3
    assert result.metrics is not None
    assert result.metrics.budget_exhausted is False
    assert "get_trip_planning_brief" in result.metrics.tool_names_called
    assert "search_places" in result.metrics.tool_names_called
    assert "validate_draft_itinerary" in result.metrics.tool_names_called
    assert set(model.bound_tool_names) == EXPECTED_EXPOSED_TOOL_NAMES


# ---------------------------------------------------------------------------
# AC-4: Unknown / Nonexistent Places Cannot Be Masqueraded as Verified Facts
# ---------------------------------------------------------------------------


def test_nonexistent_place_is_rejected_and_unknown_metadata_is_surfaced() -> None:
    brief = _kyoto_brief(start_date=date(2026, 10, 10), end_date=date(2026, 10, 10))
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t1",
                        "name": "get_place_details",
                        "args": {"place_id": "nonexistent-dragon-palace"},
                    },
                    {"id": "t2", "name": "search_places", "args": {"query": "Teahouse"}},
                ],
            ),
            # Model mischievously tries to schedule the nonexistent place anyway and claim completed
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t3",
                        "name": "update_draft_itinerary",
                        "args": {
                            "days": [
                                {
                                    "day_index": 1,
                                    "day_date": "2026-10-10",
                                    "theme": "Day 1",
                                    "activities": [
                                        {
                                            "place_id": "nonexistent-dragon-palace",
                                            "place_name": "Dragon Palace",
                                            "start_hour": 10.0,
                                            "duration_min": 60,
                                        },
                                        {
                                            "place_id": "kyoto-unknown-cafe",
                                            "start_hour": 14.0,
                                        },
                                    ],
                                }
                            ]
                        },
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t4",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "completed",
                            "summary": "All done with Dragon Palace!",
                        },
                    }
                ],
            ),
            AIMessage(content="Finished."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Plan Day 1 in Kyoto.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    # Verify inspect_place_details returned explicit not_found to the model
    tool_msgs = [
        m for hist in model.seen_messages_history for m in hist if isinstance(m, ToolMessage)
    ]
    inspect_payload = next(
        json.loads(str(m.content)) for m in tool_msgs if m.name == "get_place_details"
    )
    assert inspect_payload["status"] == "not_found"
    assert inspect_payload["verified"] is False

    # Independent validator MUST block completion and surface unknown fields honestly
    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert result.validation.is_valid is False
    error_codes = {e.code for e in result.validation.errors}
    warning_codes = {w.code for w in result.validation.warnings}
    assert "UNVERIFIED_PLACE" in error_codes
    assert "UNKNOWN_PRICE" in warning_codes
    assert "UNKNOWN_OPENING_HOURS" in warning_codes
    assert result.draft_itinerary is not None
    assert result.draft_itinerary.has_unknown_prices is True


# ---------------------------------------------------------------------------
# AC-5: Constraint Violations Caught by Independent Validator & Repaired
# ---------------------------------------------------------------------------


def test_independent_validator_catches_violations_and_supports_bounded_repair() -> None:
    brief = _kyoto_brief(
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 10),
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-budget",
                kind="budget_ceiling",
                params={"max_total_per_person": 50.0},
                safe_summary="This would push the trip past a required budget ceiling.",
            ),
            HardConstraintSpec(
                constraint_id="hc-avoid",
                kind="avoid_tag",
                params={"tags": ["nightlife"]},
                safe_summary="This is something a member has required to avoid.",
            ),
            HardConstraintSpec(
                constraint_id="hc-diet",
                kind="dietary",
                params={"required_tags": ["vegetarian"]},
                safe_summary="This place does not meet a required dietary need.",
            ),
        ),
    )
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "t1", "name": "search_places", "args": {"limit": 10}},
                ],
            ),
            # First draft violates budget ($180 > $50), avoid_tag (nightlife), and dietary (no vegetarian)
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t2",
                        "name": "update_draft_itinerary",
                        "args": {
                            "days": [
                                {
                                    "day_index": 1,
                                    "day_date": "2026-10-10",
                                    "theme": "Initial Attempt",
                                    "activities": [
                                        {
                                            "place_id": "kyoto-kiyomizu",
                                            "start_hour": 9.0,
                                            "duration_min": 90,
                                        },
                                        {
                                            "place_id": "kyoto-luxury-steak",
                                            "start_hour": 18.0,
                                            "duration_min": 90,
                                        },
                                    ],
                                }
                            ]
                        },
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "t3", "name": "validate_draft_itinerary", "args": {}}],
            ),
            # After seeing validation errors, model repairs the draft
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t4",
                        "name": "update_draft_itinerary",
                        "args": {
                            "days": [
                                {
                                    "day_index": 1,
                                    "day_date": "2026-10-10",
                                    "theme": "Repaired Compliant Day",
                                    "activities": [
                                        {
                                            "place_id": "kyoto-kiyomizu",
                                            "start_hour": 9.0,
                                            "duration_min": 90,
                                        },
                                        {
                                            "place_id": "kyoto-nishiki-veg",
                                            "start_hour": 12.0,
                                            "duration_min": 60,
                                        },
                                    ],
                                    "planned_legs": [
                                        {
                                            "origin_place_id": "kyoto-kiyomizu",
                                            "destination_place_id": "kyoto-nishiki-veg",
                                            "mode": "walk",
                                        }
                                    ],
                                }
                            ]
                        },
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "t5", "name": "validate_draft_itinerary", "args": {}}],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t6",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "completed",
                            "summary": "Repaired Day 1 to satisfy budget, dietary, and avoidance rules.",
                        },
                    }
                ],
            ),
            AIMessage(content="Repaired itinerary is valid."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Plan Day 1 respecting all group constraints.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    # Confirm the first validate_draft_itinerary call caught all 3 hard constraint issues
    # (budget VIOLATED, avoid_tag VIOLATED, dietary INSUFFICIENT_DATA due to unknown dietary_tags)
    validation_outputs = [
        json.loads(str(m.content))
        for m in model.seen_messages_history[-1]
        if isinstance(m, ToolMessage) and m.name == "validate_draft_itinerary"
    ]
    assert len(validation_outputs) == 2
    first_error_codes = {e["code"] for e in validation_outputs[0]["errors"]}
    assert "HARD_CONSTRAINT_BUDGET_CEILING" in first_error_codes
    assert "HARD_CONSTRAINT_AVOID_TAG" in first_error_codes
    assert "HARD_CONSTRAINT_UNVERIFIED_DIETARY" in first_error_codes
    first_evals = {
        c["kind"]: c["status"] for c in validation_outputs[0]["constraint_evaluations"]
    }
    assert first_evals["budget_ceiling"] == "violated"
    assert first_evals["avoid_tag"] == "violated"
    assert first_evals["dietary"] == "insufficient_data"
    assert validation_outputs[1]["is_valid"] is True

    assert result.status is PlannerOutcomeStatus.COMPLETED
    assert result.validation.is_valid is True
    assert all(
        c.status is ConstraintEvaluationStatus.SATISFIED
        for c in result.validation.constraint_evaluations
    )


# ---------------------------------------------------------------------------
# AC-6: Honest Termination for Ambiguous / Infeasible Tasks
# ---------------------------------------------------------------------------


def test_missing_dates_returns_needs_clarification() -> None:
    brief = _kyoto_brief(start_date=None, end_date=None)
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"id": "t1", "name": "get_trip_planning_brief", "args": {}}],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t2",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "needs_clarification",
                            "summary": "Trip dates are missing.",
                            "clarifying_questions": [
                                "What are the start and end dates for the Kyoto trip?"
                            ],
                        },
                    }
                ],
            ),
            AIMessage(content="Please confirm your travel dates."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Plan our Kyoto trip.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    assert result.status is PlannerOutcomeStatus.NEEDS_CLARIFICATION
    assert len(result.clarifying_questions) == 1
    assert result.draft_itinerary is None


def test_empty_place_search_downgrades_unproven_infeasible_to_incomplete() -> None:
    brief = _kyoto_brief(start_date=date(2026, 10, 10), end_date=date(2026, 10, 11))
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({})  # Search returns no verified places

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"id": "t1", "name": "search_places", "args": {}}],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t2",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "infeasible",
                            "summary": "No verified place evidence is available for Kyoto.",
                            "blockers": ["Zero verified places returned for Kyoto."],
                        },
                    }
                ],
            ),
            AIMessage(content="Cannot build a grounded itinerary without place data."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Plan our Kyoto trip.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    # Empty search is insufficient data, NOT mathematical proof of infeasibility
    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert result.blockers


def test_partial_expensive_search_results_downgrade_infeasible_to_incomplete() -> None:
    """FIX-01: Searched places all exceed budget, but unsearched candidates may still fit."""
    brief = _kyoto_brief(
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 11),
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-tight-budget",
                kind="budget_ceiling",
                params={"max_total_per_person": 10.0},
                safe_summary="This would push the trip past a required budget ceiling.",
            ),
        ),
    )
    prov = FactProvenance(
        source=FactSourceKind.DETERMINISTIC_FIXTURE,
        source_ref="fixture:mixed",
        verified=True,
    )
    # Destination contains expensive places AND unsearched free places ($0)
    mixed_places = (
        PlaceEvidence(
            place_id="exp-1",
            name="Expensive Museum",
            destination="Kyoto",
            category="museum",
            address="Kyoto",
            latitude=35.0,
            longitude=135.7,
            price_per_person=50.0,
            duration_min=90,
            opens_hour=9.0,
            closes_hour=17.0,
            opening_hours_text="09:00-17:00",
            is_meal_venue=False,
            tags=("museum", "luxury"),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="exp-2",
            name="Expensive Garden",
            destination="Kyoto",
            category="park",
            address="Kyoto",
            latitude=35.01,
            longitude=135.71,
            price_per_person=60.0,
            duration_min=90,
            opens_hour=9.0,
            closes_hour=17.0,
            opening_hours_text="09:00-17:00",
            is_meal_venue=False,
            tags=("park", "luxury"),
            provenance=prov,
        ),
        PlaceEvidence(
            place_id="free-1",
            name="Free Riverside Walk",
            destination="Kyoto",
            category="park",
            address="Kyoto",
            latitude=35.02,
            longitude=135.72,
            price_per_person=0.0,
            duration_min=90,
            opens_hour=7.0,
            closes_hour=20.0,
            opening_hours_text="07:00-20:00",
            is_meal_venue=False,
            tags=("park", "free"),
            provenance=prov,
        ),
    )
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": mixed_places})

    # Model only queries "Expensive" places, sees $50/$60 > $10, and prematurely claims infeasible
    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t1",
                        "name": "search_places",
                        "args": {"query": "Expensive"},
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t2",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "infeasible",
                            "summary": "All retrieved places exceed the $10 budget ceiling.",
                            "blockers": ["Retrieved places cost $50-$60."],
                        },
                    }
                ],
            ),
            AIMessage(content="Could not find budget-fitting places."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Plan 2 days under $10.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    # Partial search does not cover the full solution space -> must NOT claim INFEASIBLE
    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert result.blockers


def test_provably_impossible_date_windows_returns_infeasible() -> None:
    """Closed-domain date contradiction on authoritative trip facts is genuinely infeasible."""
    brief = _kyoto_brief(
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 11),
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-no-overlap",
                kind="date_range",
                params={"start": "2026-10-15", "end": "2026-10-18"},
                safe_summary="This date falls outside a required availability window.",
            ),
        ),
    )
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"id": "t1", "name": "get_trip_planning_brief", "args": {}}],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "t2",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "infeasible",
                            "summary": "Trip dates do not overlap required availability window.",
                            "blockers": ["Zero shared dates within 2026-10-10..2026-10-11."],
                        },
                    }
                ],
            ),
            AIMessage(content="Proven infeasible due to non-overlapping availability dates."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Plan our Kyoto trip.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    assert result.status is PlannerOutcomeStatus.INFEASIBLE
    assert result.blockers


def test_haversine_distance_never_proves_walk_limit_satisfied() -> None:
    """FIX-02: Straight-line Haversine distance is an estimate only; cannot verify walk_limit SATISFIED."""
    places = {p.place_id: p for p in _kyoto_places()}
    walk_brief = _kyoto_brief(
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 10),
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-walk",
                kind="walk_limit",
                params={"max_km_per_day": 5.0},
                safe_summary="This day would exceed a required walking limit.",
            ),
        ),
    )

    # Case 1: Straight-line distance is ~0.43 km (<= 5.0 km), but without route evidence
    # it must return INSUFFICIENT_DATA (never SATISFIED) while preserving the estimate.
    nearby_draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 10),
                theme="Nearby Stops",
                activities=(
                    DraftActivity(
                        place_id="kyoto-kiyomizu",
                        place_name="Kiyomizu-dera Temple",
                        start_hour=9.0,
                        duration_min=90,
                    ),
                    DraftActivity(
                        place_id="kyoto-nishiki-veg",
                        place_name="Shigetsu Vegetarian Kitchen",
                        start_hour=12.0,
                        duration_min=60,
                        is_meal=True,
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=27.0,
        has_unknown_prices=False,
    )
    nearby_report = validate_draft_itinerary(
        brief=walk_brief, draft=nearby_draft, verified_places=places
    )
    assert nearby_report.estimated_walk_km_by_day[1] is not None
    assert nearby_report.estimated_walk_km_by_day[1] < 5.0
    assert nearby_report.is_valid is False
    assert len(nearby_report.satisfied_constraints) == 0
    assert len(nearby_report.unverified_constraints) == 1
    assert nearby_report.unverified_constraints[0].kind == "walk_limit"
    assert nearby_report.unverified_constraints[0].status is ConstraintEvaluationStatus.INSUFFICIENT_DATA

    # Case 2: Explicit WALK leg with straight-line distance ~9.75 km (> 5.0 km) -> lower bound proves VIOLATED
    from app.agents.planner_agent import PlannedLeg, TransportMode

    far_draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 10),
                theme="Far Stops",
                activities=(
                    DraftActivity(
                        place_id="kyoto-museum",
                        place_name="Kyoto National Museum",
                        start_hour=10.0,
                        duration_min=90,
                    ),
                    DraftActivity(
                        place_id="kyoto-arashiyama",
                        place_name="Arashiyama Bamboo Grove",
                        start_hour=14.0,
                        duration_min=90,
                    ),
                ),
                planned_legs=(
                    PlannedLeg(
                        origin_place_id="kyoto-museum",
                        destination_place_id="kyoto-arashiyama",
                        mode=TransportMode.WALK,
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=12.0,
        has_unknown_prices=False,
    )
    far_report = validate_draft_itinerary(
        brief=walk_brief, draft=far_draft, verified_places=places
    )
    assert far_report.estimated_walk_km_by_day[1] is not None
    assert far_report.estimated_walk_km_by_day[1] > 5.0
    assert far_report.is_valid is False
    assert len(far_report.violated_constraints) == 1
    assert far_report.violated_constraints[0].kind == "walk_limit"
    assert far_report.violated_constraints[0].status is ConstraintEvaluationStatus.VIOLATED


def test_unknown_facts_prevent_hard_constraints_from_being_marked_satisfied() -> None:
    prov = FactProvenance(
        source=FactSourceKind.DETERMINISTIC_FIXTURE,
        source_ref="fixture:unknowns",
        verified=True,
    )
    sparse_place = PlaceEvidence(
        place_id="sparse-bistro",
        name="Sparse Bistro",
        destination="Kyoto",
        category="restaurant",
        address="Kyoto",
        latitude=None,
        longitude=None,
        price_per_person=None,
        duration_min=None,
        opens_hour=None,
        closes_hour=None,
        opening_hours_text=None,
        is_meal_venue=True,
        tags=("restaurant",),
        dietary_tags=(),
        provenance=prov,
    )
    draft = DraftItinerary(
        destination="Kyoto",
        currency="USD",
        days=(
            DraftDay(
                day_index=1,
                day_date=date(2026, 10, 10),
                theme="Sparse Day",
                activities=(
                    DraftActivity(
                        place_id="sparse-bistro",
                        place_name="Sparse Bistro",
                        start_hour=12.0,
                        duration_min=None,
                        is_meal=True,
                    ),
                    DraftActivity(
                        place_id="kyoto-kiyomizu",
                        place_name="Kiyomizu-dera Temple",
                        start_hour=9.0,
                        duration_min=90,
                        is_meal=False,
                    ),
                ),
            ),
        ),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
    )
    verified = {
        "sparse-bistro": sparse_place,
        "kyoto-kiyomizu": _kyoto_places()[0],
    }

    # 1. With applicable hard constraints: none may be declared SATISFIED!
    strict_brief = _kyoto_brief(
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 10),
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-budget",
                kind="budget_ceiling",
                params={"max_total_per_person": 100.0},
                safe_summary="Budget ceiling",
            ),
            HardConstraintSpec(
                constraint_id="hc-diet",
                kind="dietary",
                params={"required_tags": ["vegetarian"]},
                safe_summary="Dietary need",
            ),
            HardConstraintSpec(
                constraint_id="hc-walk",
                kind="walk_limit",
                params={"max_km_per_day": 5.0},
                safe_summary="Walk limit",
            ),
            HardConstraintSpec(
                constraint_id="hc-window",
                kind="time_window",
                params={"earliest_hour": 8.0, "latest_hour": 20.0},
                safe_summary="Time window",
            ),
        ),
    )
    strict_report = validate_draft_itinerary(
        brief=strict_brief, draft=draft, verified_places=verified
    )
    assert strict_report.is_valid is False
    assert len(strict_report.satisfied_constraints) == 0
    assert {c.kind for c in strict_report.unverified_constraints} == {
        "budget_ceiling",
        "dietary",
        "walk_limit",
        "time_window",
    }

    # 2. Without those hard constraints: ordinary missing fields emit warnings only and do NOT block!
    relaxed_brief = _kyoto_brief(
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 10),
        hard_constraints=(),
    )
    relaxed_report = validate_draft_itinerary(
        brief=relaxed_brief, draft=draft, verified_places=verified
    )
    assert relaxed_report.is_valid is True
    warning_codes = {w.code for w in relaxed_report.warnings}
    assert {"UNKNOWN_PRICE", "UNKNOWN_DURATION", "UNKNOWN_OPENING_HOURS"}.issubset(
        warning_codes
    )


# ---------------------------------------------------------------------------
# AC-7: Resource Budget Limits Actively Bound Execution
# ---------------------------------------------------------------------------


def test_runaway_agent_is_bounded_by_model_and_tool_call_limits() -> None:
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"m-org"}}
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    # Model keeps calling search_destination_places forever
    endless_tool_call = AIMessage(
        content="",
        tool_calls=[{"id": "loop", "name": "search_places", "args": {"limit": 2}}],
    )
    model = ScriptedChatModel(responses=[endless_tool_call])

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-org",
            goal="Loop forever.",
            budget=PlannerBudget(max_model_calls=3, max_tool_calls=5, recursion_limit=20),
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert result.metrics is not None
    assert result.metrics.budget_exhausted is True
    assert result.metrics.model_calls <= 4  # 3 calls + middleware exit message
    assert result.metrics.enforced_limits == (
        "max_model_calls",
        "max_tool_calls",
        "recursion_limit",
    )
    assert result.metrics.wall_clock_timeout_enforced is False


# ---------------------------------------------------------------------------
# AC-8: Cross-Trip State & Authorization Isolation
# ---------------------------------------------------------------------------


def test_runs_isolate_state_and_enforce_trip_membership_scope() -> None:
    brief_a = _kyoto_brief(trip_id="trip-a")
    brief_b = TripPlanningBrief(
        trip_id="trip-b",
        trip_name="Secret Osaka",
        destination="Osaka",
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 1),
        currency="JPY",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-osaka",
                kind="avoid_tag",
                params={"tags": ["heights"]},
                safe_summary="This is something a member has required to avoid.",
            ),
        ),
    )
    trip_reader = InMemoryTripFactsReader(
        {"trip-a": brief_a, "trip-b": brief_b},
        {"trip-a": {"member-a"}, "trip-b": {"member-b"}},
    )
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    # Unauthorized cross-trip access must fail closed BEFORE any model call
    untouched_model = ScriptedChatModel(responses=[AIMessage(content="should not run")])
    with pytest.raises(PlannerAuthorizationError):
        run_planner_agent(
            PlannerRequest(
                trip_id="trip-b",
                actor_membership_id="member-a",
                goal="Peek at Trip B.",
            ),
            model=untouched_model,
            trip_reader=trip_reader,
            place_reader=place_reader,
        )
    assert untouched_model.call_index == 0

    # Sequential runs for Trip A and Trip B maintain completely separate workspaces
    model_a = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"id": "a1", "name": "get_trip_planning_brief", "args": {}}]),
            AIMessage(content="Done A"),
        ]
    )
    model_b = ScriptedChatModel(
        responses=[
            AIMessage(content="", tool_calls=[{"id": "b1", "name": "get_trip_planning_brief", "args": {}}]),
            AIMessage(content="Done B"),
        ]
    )
    res_a = run_planner_agent(
        PlannerRequest(trip_id="trip-a", actor_membership_id="member-a", goal="Check A"),
        model=model_a,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )
    res_b = run_planner_agent(
        PlannerRequest(trip_id="trip-b", actor_membership_id="member-b", goal="Check B"),
        model=model_b,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )
    assert res_a.metrics is not None and res_b.metrics is not None
    assert res_a.metrics.run_id != res_b.metrics.run_id

    brief_msg_a = next(
        str(m.content) for m in model_a.seen_messages_history[-1] if isinstance(m, ToolMessage)
    )
    brief_msg_b = next(
        str(m.content) for m in model_b.seen_messages_history[-1] if isinstance(m, ToolMessage)
    )
    assert "Secret Osaka" not in brief_msg_a
    assert "Autumn Kyoto" not in brief_msg_b


# ---------------------------------------------------------------------------
# AC-9: Real Cadensy SQLAlchemy Detached Reads & Zero Authoritative Mutation
# ---------------------------------------------------------------------------


def test_real_sqlalchemy_readers_preserve_privacy_and_never_mutate_authoritative_plan() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_meta = MetaData()
    tables = [
        User.__table__,
        Trip.__table__,
        TripMembership.__table__,
        Preference.__table__,
        MemberConstraint.__table__,
        MemberConstraintPrivate.__table__,
        Plan.__table__,
        PlanItem.__table__,
        TimeCard.__table__,
        Place.__table__,
    ]
    for tbl in tables:
        tbl.to_metadata(test_meta)
    test_meta.create_all(bind=engine)
    SessionLocal = sessionmaker(bind=engine)

    secret_private_note = "PRIVATE_MEDICAL_REASON_KNEE_SURGERY_DO_NOT_LEAK"
    with SessionLocal() as db:
        with db.begin():
            user = User(id="u1", name="Alice SecretName", email="alice@example.com")
            trip = Trip(
                id="trip-db-1",
                name="Lisbon Getaway",
                destination="Lisbon",
                preferred_start_date=date(2026, 9, 1),
                preferred_end_date=date(2026, 9, 1),
                currency="EUR",
                created_by_user_id="u1",
            )
            org = TripMembership(
                id="mem-org-1",
                trip_id="trip-db-1",
                user_id="u1",
                role="organizer",
                status="preferences_submitted",
            )
            part2 = TripMembership(
                id="mem-part-2",
                trip_id="trip-db-1",
                guest_display_name="Bob GuestName",
                role="participant",
                status="preferences_submitted",
            )
            removed = TripMembership(
                id="mem-removed-1",
                trip_id="trip-db-1",
                guest_display_name="Removed Guest",
                role="participant",
                status="removed",
            )
            pref = Preference(
                id="pref-1",
                trip_membership_id="mem-org-1",
                ideal_budget=75.0,
                top_interests=["history", "food"],
                travel_style="relaxed",
            )
            pref2 = Preference(
                id="pref-2",
                trip_membership_id="mem-part-2",
                ideal_budget=140.0,
                top_interests=["nature", "coffee"],
                travel_style="active",
            )
            mc = MemberConstraint(
                id="mc-1",
                trip_membership_id="mem-org-1",
                kind="time_window",
                importance="required",
                params={"earliest_hour": 9.0, "latest_hour": 18.0},
            )
            mc2 = MemberConstraint(
                id="mc-2",
                trip_membership_id="mem-part-2",
                kind="avoid_tag",
                importance="required",
                params={"tags": ["nightlife"]},
            )
            flexible = MemberConstraint(
                id="mc-flex-1",
                trip_membership_id="mem-part-2",
                kind="walk_limit",
                importance="flexible",
                params={"max_km_per_day": 2.0},
            )
            mc_priv = MemberConstraintPrivate(
                constraint_id="mc-1",
                original_text=secret_private_note,
                visibility="planning_only",
            )
            plan = Plan(
                id="plan-auth-1",
                trip_id="trip-db-1",
                revision=7,
                itinerary_revision=3,
                status="active",
                currency="EUR",
            )
            existing_item = PlanItem(
                id="item-auth-1",
                plan_id="plan-auth-1",
                day_index=1,
                day_date=date(2026, 9, 1),
                start_hour=10.0,
                duration_min=90,
                title="Existing Booked Tram",
                place="Lisbon",
                settledness="booked",
            )
            cached_place = Place(
                id="place-lisbon-1",
                provider="geoapify",
                provider_place_id="geo-jeronimos-1",
                name="Jerónimos Monastery",
                english_name="Jerónimos Monastery",
                city="Lisbon",
                country="Portugal",
                category="tourism.sights",
                address="Praça do Império, Belém, Lisbon",
                latitude=38.6979,
                longitude=-9.2067,
                opening_hours="Mo-Su 10:00-17:30",
            )
            db.add_all(
                [
                    user,
                    trip,
                    org,
                    part2,
                    removed,
                    pref,
                    pref2,
                    mc,
                    mc2,
                    flexible,
                    mc_priv,
                    plan,
                    existing_item,
                    cached_place,
                ]
            )

    trip_reader = SqlAlchemyTripFactsReader(SessionLocal)
    place_reader = CadensyPlaceCacheReader(SessionLocal)

    # Removed member is rejected before model execution
    with pytest.raises(PlannerAuthorizationError):
        trip_reader.read_trip_brief(trip_id="trip-db-1", actor_membership_id="mem-removed-1")

    model = ScriptedChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {"id": "db1", "name": "get_trip_planning_brief", "args": {}},
                    {"id": "db2", "name": "search_places", "args": {"limit": 5}},
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "db3",
                        "name": "update_draft_itinerary",
                        "args": {
                            "days": [
                                {
                                    "day_index": 1,
                                    "day_date": "2026-09-01",
                                    "theme": "Lisbon Heritage",
                                    "activities": [
                                        {
                                            "place_id": "geoapify:geo-jeronimos-1",
                                            "start_hour": 10.5,
                                            "duration_min": 90,
                                        }
                                    ],
                                }
                            ]
                        },
                    }
                ],
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "db4",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "completed",
                            "summary": "Built Lisbon candidate draft from cached Cadensy places.",
                        },
                    }
                ],
            ),
            AIMessage(content="Lisbon draft ready."),
        ]
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id="trip-db-1",
            actor_membership_id="mem-org-1",
            goal="Draft a relaxed historic day in Lisbon.",
        ),
        model=model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert any(f.code == "PROTECTED_COMMITMENTS_NOT_IN_DRAFT" for f in result.validation.errors)

    # Privacy + Group Intelligence check:
    # - Per-member preference diversity is preserved anonymously (member_1, member_2)
    # - Both members' hard constraints (walk_limit + avoid_tag) are preserved
    # - Secret private text, member names, and membership IDs never reach the model
    brief_read = trip_reader.read_trip_brief(trip_id="trip-db-1", actor_membership_id="mem-org-1")
    assert len(brief_read.member_preferences) == 2
    assert {mp.travel_style for mp in brief_read.member_preferences} == {"relaxed", "active"}
    assert {hc.kind for hc in brief_read.hard_constraints} == {"time_window", "avoid_tag"}
    assert {fc.kind for fc in brief_read.flexible_constraints} == {"walk_limit"}
    assert len(brief_read.protected_commitments) == 1
    assert brief_read.protected_commitments[0].protection == "booked"

    all_tool_text = "\n".join(
        str(m.content)
        for m in model.seen_messages_history[-1]
        if isinstance(m, ToolMessage)
    )
    assert secret_private_note not in all_tool_text
    assert "Alice SecretName" not in all_tool_text
    assert "Bob GuestName" not in all_tool_text
    assert "mem-org-1" not in all_tool_text
    assert "mem-part-2" not in all_tool_text

    # Authoritative Plan & PlanItem in DB MUST be 100% untouched
    with SessionLocal() as db:
        plan_after = db.get(Plan, "plan-auth-1")
        items_after = list(db.scalars(select(PlanItem).where(PlanItem.plan_id == "plan-auth-1")))
        assert plan_after is not None
        assert plan_after.revision == 7
        assert plan_after.itinerary_revision == 3
        assert len(items_after) == 1
        assert items_after[0].id == "item-auth-1"
        assert items_after[0].title == "Existing Booked Tram"


def test_contracts_module_is_strictly_framework_neutral() -> None:
    import ast
    from pathlib import Path

    contracts_path = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "agents"
        / "planner_agent"
        / "contracts.py"
    )
    tree = ast.parse(contracts_path.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    forbidden_deps = {"langchain", "langchain_core", "langchain_openai", "langgraph", "sqlalchemy", "pydantic_ai"}
    assert forbidden_deps.isdisjoint(imported)

