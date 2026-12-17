"""Draft adapter, bounded recovery and protected completion regressions."""

import asyncio
from dataclasses import replace

import httpx
import pytest
from langchain_openai import ChatOpenAI
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.utils.function_calling import convert_to_openai_tool
from pydantic import ValidationError

from app.agents.planner_agent import (
    EvaluationObserver, InMemoryPlaceEvidenceReader, PlannerBudget, PlannerRequest,
    run_planner_agent, run_planner_agent_async,
)
from app.agents.planner_agent.contracts import GoalRequirement, RouteEvidence, TransportMode
from app.agents.planner_agent.runtime import _argument_diagnostic, _PlannerModelCallLimit
from app.agents.planner_agent.tools import UpdateDraftArgs
from tests.test_planner_agent_pa01 import ScriptedChatModel, _kyoto_places
from tests.test_planner_agent_pa03a import _setup


def test_model_schema_is_flat_and_legacy_schedule_still_works():
    _, _, _, tools = _setup()
    schema = convert_to_openai_tool(tools["update_draft_itinerary"])["function"]["parameters"]
    assert "stops" in schema["properties"] and "days" not in schema["properties"]
    UpdateDraftArgs.model_validate({"days": [{"day_index": 1, "day_date": "2026-10-10"}]})
    for value in ({}, {"stops": []}, {"stops": [{"day": 1, "place_id": "x", "start_hour": 25}]},
                  {"stops": [{"day": 1, "place_id": "x", "start_hour": 9}], "days": []}):
        with pytest.raises(ValidationError):
            UpdateDraftArgs.model_validate(value)


def test_compact_multiday_repeated_stops_and_directional_route_validation():
    _, _, ws, tools = _setup()
    tools["search_places"].invoke({"limit": 20})
    route = RouteEvidence(
        route_evidence_id="route-1", origin_place_id="kyoto-kiyomizu",
        destination_place_id="kyoto-arashiyama", origin_lat=34.9949, origin_lon=135.785,
        destination_lat=35.017, destination_lon=135.6713,
        direction_key="kyoto-kiyomizu->kyoto-arashiyama", mode=TransportMode.WALK,
        route_distance_m=1500, walking_distance_m=1500, estimated_duration_sec=1200,
        provider="fixture", retrieval_timestamp="2026-10-01T00:00:00+00:00")
    ws.route_evidence_by_id["route-1"] = route
    result = tools["update_draft_itinerary"].invoke({"stops": [
        {"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 9},
        {"day": 1, "place_id": "kyoto-arashiyama", "start_hour": 13,
         "route_evidence_id": "route-1", "mode": "walk"},
        {"day": 2, "place_id": "kyoto-kiyomizu", "start_hour": 10},
    ]})
    assert result["status"] == "draft_updated"
    assert [d.day_index for d in ws.draft_itinerary.days] == [1, 2]
    leg = ws.draft_itinerary.days[0].planned_legs[0]
    assert (leg.origin_place_id, leg.destination_place_id, leg.route_evidence_id) == (
        "kyoto-kiyomizu", "kyoto-arashiyama", "route-1")
    ws.route_evidence_by_id["route-1"] = replace(route, origin_place_id="kyoto-arashiyama",
                                                 destination_place_id="kyoto-kiyomizu")
    assert not tools["validate_draft_itinerary"].invoke({"finish_if_valid": True})["is_valid"]
    assert ws.completion_binding is None
    assert tools["update_draft_itinerary"].invoke({"stops": [
        {"day": 2, "place_id": "kyoto-kiyomizu", "start_hour": 9},
        {"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 10},
    ]})["status"] == "rejected"


def test_diagnostics_do_not_include_arguments_and_missing_goals_block_completion():
    message = AIMessage(content="", response_metadata={"finish_reason": "tool_calls"},
                        usage_metadata={"input_tokens": 1, "output_tokens": 430, "total_tokens": 431})
    diagnostic = _argument_diagnostic({"name": "update_draft_itinerary", "args": '{"secret":"private'}, message)
    assert diagnostic["category"] == "unterminated_string"
    assert diagnostic["argument_length"] == 18
    assert diagnostic["parse_error_position"] is not None
    assert diagnostic["reported_output_tokens"] == 430
    assert "private" not in repr(diagnostic)
    _, _, ws, tools = _setup()
    tools["search_places"].invoke({"query": "Kiyomizu"})
    tools["update_draft_itinerary"].invoke({"stops": [
        {"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 10}]})
    ws.completion_requirements = (GoalRequirement("activity", "Missing museum"),)
    tools["validate_draft_itinerary"].invoke({"finish_if_valid": True})
    assert ws.completion_binding is None and ws.proposed_outcome is None


def test_sdk_preserves_malformed_argument_classification_without_network():
    def respond(request):
        body = {"id": "fixture", "object": "chat.completion", "created": 1, "model": "deepseek-flash",
                "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
                    "role": "assistant", "content": None, "tool_calls": [{"id": "bad",
                    "type": "function", "function": {"name": "update_draft_itinerary",
                    "arguments": '{"stops":['}}]}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 430, "total_tokens": 440}}
        return httpx.Response(200, json=body)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        model = ChatOpenAI(model="deepseek-v4-flash", api_key="fixture",
                           base_url="https://example.test", http_client=client, max_retries=0)
        response = model.invoke("fixture")
    assert response.invalid_tool_calls and not response.tool_calls
    diagnostic = _argument_diagnostic(response.invalid_tool_calls[0], response)
    assert diagnostic["category"] == "unexpected_end"
    assert diagnostic["finish_reason"] == "tool_calls"
    assert diagnostic["reported_output_tokens"] == 430


@pytest.mark.parametrize("asynchronous", [False, True])
def test_verified_draft_finishes_at_last_model_turn(asynchronous):
    brief, reader, _, _ = _setup()
    brief = replace(brief, end_date=brief.start_date)
    reader._briefs[brief.trip_id] = brief
    responses = [
        AIMessage(content="", tool_calls=[{"id": "search", "name": "search_places", "args": {"query": "Kiyomizu"}}]),
        AIMessage(content="", tool_calls=[{"id": "draft", "name": "update_draft_itinerary",
            "args": {"stops": [{"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 10}]}}]),
        AIMessage(content="", tool_calls=[{"id": "validate", "name": "validate_draft_itinerary",
                                           "args": {"finish_if_valid": True}}]),
    ]
    model = ScriptedChatModel(responses=responses)
    request = PlannerRequest(trip_id=brief.trip_id, actor_membership_id="m-1", goal="Explore Kyoto",
                             budget=PlannerBudget(max_model_calls=3, recursion_limit=120))
    kwargs = dict(model=model, trip_reader=reader, place_reader=InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()}))
    result = (asyncio.run(run_planner_agent_async(request, **kwargs)) if asynchronous
              else run_planner_agent(request, **kwargs))
    assert result.status.value == "completed"
    assert result.validation.is_valid and not result.metrics.budget_exhausted
    assert result.metrics.main_model_attempts == 3


def test_changed_draft_invalidates_completion_binding():
    brief, reader, ws, tools = _setup()
    ws.brief = replace(brief, end_date=brief.start_date)
    reader._briefs[brief.trip_id] = ws.brief
    tools["search_places"].invoke({"query": "Kiyomizu"})
    ws.completion_requirements = ()
    tools["update_draft_itinerary"].invoke({"stops": [
        {"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 10}]})
    tools["validate_draft_itinerary"].invoke({"finish_if_valid": True})
    assert ws.completion_binding is not None
    tools["update_draft_itinerary"].invoke({"stops": [
        {"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 11}]})
    _PlannerModelCallLimit(ws, None, 12).before_model({"messages": []}, None)
    assert ws.completion_binding is None and ws.proposed_outcome is None


def test_recovery_uses_compact_feedback_without_exposing_arguments():
    brief, reader, _, _ = _setup()
    brief = replace(brief, end_date=brief.start_date)
    reader._briefs[brief.trip_id] = brief
    model = ScriptedChatModel(responses=[
        AIMessage(content="", tool_calls=[{"id": "search", "name": "search_places", "args": {"query": "Kiyomizu"}}]),
        AIMessage(content="", invalid_tool_calls=[{"id": "bad", "name": "update_draft_itinerary",
                                                   "args": '{"secret":"private', "error": "JSONDecodeError"}]),
        AIMessage(content="", tool_calls=[{"id": "draft", "name": "update_draft_itinerary",
            "args": {"stops": [{"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 10}]}}]),
        AIMessage(content="", tool_calls=[{"id": "validate", "name": "validate_draft_itinerary",
                                           "args": {"finish_if_valid": True}}]),
    ])
    observer = EvaluationObserver()
    result = run_planner_agent(PlannerRequest(trip_id=brief.trip_id, actor_membership_id="m-1",
        goal="Explore Kyoto", budget=PlannerBudget(max_model_calls=4, recursion_limit=120)),
        model=model, trip_reader=reader, place_reader=InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()}),
        observer=observer)
    assert result.status.value == "completed"
    feedback = [m for history in model.seen_messages_history for m in history
                if isinstance(m, ToolMessage) and m.tool_call_id == "bad"]
    assert feedback and "compact stops" in feedback[-1].content
    diagnostics = [e.payload for e in observer.events if e.event_type == "invalid_tool_argument_diagnostic"]
    assert len(diagnostics) == 1 and "private" not in repr(diagnostics)


def test_changed_authorization_prevents_finish():
    brief, reader, ws, tools = _setup()
    ws.brief = replace(brief, end_date=brief.start_date)
    reader._briefs[brief.trip_id] = ws.brief
    tools["search_places"].invoke({"query": "Kiyomizu"})
    tools["update_draft_itinerary"].invoke({"stops": [
        {"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 10}]})
    reader._allowed[brief.trip_id] = set()
    assert not tools["validate_draft_itinerary"].invoke({"finish_if_valid": True})["is_valid"]
    assert ws.completion_binding is None


def test_reconciliation_finishes_without_an_extra_model_call():
    brief, reader, _, _ = _setup()
    brief = replace(brief, end_date=brief.start_date)
    reader._briefs[brief.trip_id] = brief
    calls = [
        ("update_planning_skeleton", {"objectives": ["Explore Kyoto"], "outstanding_blockers": ["Review"]}),
        ("search_places", {"query": "Kiyomizu"}),
        ("update_draft_itinerary", {"stops": [{"day": 1, "place_id": "kyoto-kiyomizu", "start_hour": 10}]}),
        ("update_planning_skeleton", {"objectives": ["Explore Kyoto"], "reconcile_model_notes": True}),
    ]
    model = ScriptedChatModel(responses=[AIMessage(content="", tool_calls=[
        {"id": f"call-{i}", "name": name, "args": args}]) for i, (name, args) in enumerate(calls)])
    observer = EvaluationObserver()
    result = run_planner_agent(PlannerRequest(trip_id=brief.trip_id, actor_membership_id="m-1",
        goal="Explore Kyoto", budget=PlannerBudget(max_model_calls=4, recursion_limit=120)),
        model=model, trip_reader=reader, place_reader=InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()}),
        observer=observer)
    assert result.status.value == "completed" and result.validation.is_valid
    assert result.metrics.main_model_attempts == 4 and not result.metrics.budget_exhausted
    assert any(e.event_type == "model_notes_reconciled" and e.payload["completion_ready"] for e in observer.events)
