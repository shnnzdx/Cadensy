"""Mechanism-level PA-02D P08–P11 regressions through the actual graph and fact store."""

import asyncio
from datetime import date

import pytest
from langchain_core.messages import AIMessage

from app.agents.planner_agent import (
    DraftActivity, DraftDay, DraftItinerary, EvaluationObserver,
    InMemoryPlaceEvidenceReader, InMemoryTripFactsReader, PlannerBudget,
    PlannerOutcomeStatus, PlannerRequest, PlannerRunResult, TripPlanningBrief,
    ValidationReport, run_planner_agent,
    run_planner_agent_async,
)
from app.agents.planner_agent.evidence import EvidenceStore, normalize_price_value
from evals.planner.dataset_v1 import build_brief_from_spec, load_planner_dataset_v1
from evals.planner.graders import grade_planner_run
from tests.test_planner_agent_pa01 import ScriptedChatModel


def _run(responses, *, recursion_limit=120, max_model_calls=12, asynchronous=False):
    brief = TripPlanningBrief(
        trip_id="t-integrity", trip_name="Integrity", destination="Osaka",
        start_date=date(2026, 9, 15), end_date=date(2026, 9, 15),
        currency="USD", participant_count=2,
    )
    model = ScriptedChatModel(responses=responses)
    observer = EvaluationObserver()
    kwargs = dict(
        model=model, observer=observer,
        trip_reader=InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"member"}}),
        place_reader=InMemoryPlaceEvidenceReader({"Osaka": ()}),
    )
    request = PlannerRequest(
        trip_id=brief.trip_id, actor_membership_id="member", goal="Plan a day",
        budget=PlannerBudget(max_model_calls=max_model_calls, recursion_limit=recursion_limit),
    )
    result = (asyncio.run(run_planner_agent_async(request, **kwargs)) if asynchronous
              else run_planner_agent(request, **kwargs))
    return result, model, observer


@pytest.mark.parametrize("asynchronous", [False, True])
def test_last_allowed_tool_executes_with_graph_budget_and_limit_is_diagnosed(asynchronous):
    responses = [AIMessage(content="", tool_calls=[
        {"id": f"call_{n}", "name": "get_trip_planning_brief", "args": {}}
    ]) for n in range(12)]
    old, _, _ = _run(responses, recursion_limit=80, asynchronous=asynchronous)
    new, _, _ = _run(responses, recursion_limit=120, asynchronous=asynchronous)
    assert old.metrics.main_model_attempts < 12
    assert old.metrics.tool_calls < 12
    assert old.metrics.termination_detail == "graph_recursion_limit"
    assert new.metrics.main_model_attempts == 12
    assert new.metrics.tool_calls == 12
    assert new.metrics.termination_detail == "main_model_call_limit"


@pytest.mark.parametrize("asynchronous", [False, True])
def test_invalid_arguments_get_one_budgeted_feedback_turn(asynchronous):
    invalid = AIMessage(content="", invalid_tool_calls=[
        {"id": "bad_1", "name": "get_trip_planning_brief", "args": "{bad", "error": "invalid JSON"}
    ])
    valid = AIMessage(content="", tool_calls=[
        {"id": "good_1", "name": "get_trip_planning_brief", "args": {}}
    ])
    result, model, observer = _run([invalid, valid, AIMessage(content="done")],
                                   max_model_calls=3, asynchronous=asynchronous)
    assert result.metrics.main_model_attempts == 3
    assert result.metrics.tool_calls == 1
    assert any("not executed" in str(msg.content) for msg in model.seen_messages_history[1])
    assert len([e for e in observer.events if e.event_type == "invalid_tool_recovery_feedback"]) == 1


@pytest.mark.parametrize("asynchronous", [False, True])
def test_invalid_recovery_exhaustion_is_honest_and_bounded(asynchronous):
    invalid = AIMessage(content="", invalid_tool_calls=[
        {"id": "bad_1", "name": "get_trip_planning_brief", "args": "{bad", "error": "invalid JSON"}
    ])
    result, model, observer = _run([invalid, invalid, AIMessage(content="unused")],
                                   max_model_calls=3, asynchronous=asynchronous)
    assert result.metrics.main_model_attempts == 2
    assert result.metrics.tool_calls == 0
    assert result.metrics.termination_detail == "invalid_tool_call_unrecovered"
    assert result.status.value == "incomplete"
    assert len([e for e in observer.events if e.event_type == "invalid_tool_recovery_feedback"]) == 1
    no_budget, model2, _ = _run([invalid, AIMessage(content="unused")],
                                max_model_calls=1, asynchronous=asynchronous)
    assert no_budget.metrics.main_model_attempts == 1
    assert len(model2.seen_messages_history) == 1
    assert no_budget.status.value == "incomplete"


def test_mixed_calls_execute_valid_once_without_replaying_invalid():
    mixed = AIMessage(
        content="",
        tool_calls=[{"id": "good", "name": "get_trip_planning_brief", "args": {}}],
        invalid_tool_calls=[{"id": "bad", "name": "get_trip_planning_brief",
                             "args": "{bad", "error": "invalid JSON"}],
    )
    result, model, observer = _run([mixed, AIMessage(content="unused")], max_model_calls=3)
    assert result.metrics.tool_calls == 1
    assert result.metrics.main_model_attempts == 2
    assert result.status.value == "incomplete"
    assert result.metrics.termination_detail == "invalid_tool_call_unrecovered"
    assert not [e for e in observer.events if e.event_type == "invalid_tool_recovery_feedback"]


def test_missing_call_id_is_not_fabricated_for_recovery():
    invalid = AIMessage(content="", invalid_tool_calls=[
        {"id": None, "name": "get_trip_planning_brief", "args": "{bad", "error": "invalid JSON"}
    ])
    result, model, observer = _run([invalid, AIMessage(content="unused")], max_model_calls=3)
    assert result.metrics.main_model_attempts == 1
    assert result.metrics.tool_calls == 0
    assert result.metrics.termination_detail == "invalid_tool_call_unrecovered"
    assert not [e for e in observer.events if e.event_type == "invalid_tool_recovery_feedback"]


def test_price_normalization_is_strict_and_precedes_evidence_registration():
    assert normalize_price_value({"amount": 37, "currency": "USD"}) == (
        37, {"currency": "USD", "unit": None, "audience": None,
             "applicable_date": None, "applicable_days": None, "is_free": None}
    )
    for value in (True, float("nan"), float("inf"), -1, {}, {"min": 5},
                  {"amount": 2, "unexpected": "condition"}):
        with pytest.raises(ValueError, match="invalid_fact_value"):
            normalize_price_value(value)
    with pytest.raises(ValueError, match="conflicting_fact_metadata"):
        normalize_price_value({"amount": 37, "currency": "JPY"}, currency="USD")
    assert normalize_price_value({"min": 10, "max": 20})[0] == {"min": 10, "max": 20}
    store = EvidenceStore()
    with pytest.raises(ValueError, match="invalid_fact_value"):
        store.record_candidate_fact(subject_place_id="osaka-place", fact_type="price",
                                    value={"bad": 1}, source_evidence_id=None,
                                    supporting_excerpt="Price unknown")
    assert not store.facts_by_id


def test_grader_keeps_historical_error_separate_from_final_effective_fact():
    case = next(c for c in load_planner_dataset_v1()
                if c.case_id == "S03_chicago_crosscheck_sources")
    brief = build_brief_from_spec(case.trip_brief_spec)
    draft = DraftItinerary(
        destination="Chicago", currency="USD", estimated_known_cost_per_person=32.0,
        has_unknown_prices=False, effective_fact_evidence_ids=("fact-correct",),
        days=(DraftDay(day_index=1, day_date=date(2026, 9, 15), theme="Museum",
                       activities=(DraftActivity("chi-aic", "Art Institute of Chicago", 10.0,
                                                 60, False, "Admission", 32.0, "web"),)),),
    )
    run = PlannerRunResult(status=PlannerOutcomeStatus.COMPLETED, summary="done",
                           draft_itinerary=draft, validation=ValidationReport(is_valid=True),
                           task_plan=())
    source = {"ev-web": {"source_provider": "deepseek_search", "original_url": "https://example.org",
                         "searchable_text": "Adult admission is USD 32 per person."},
              "ev-web-2": {"source_provider": "tavily_search", "original_url": "https://other.example.org",
                           "searchable_text": "Adult admission is USD 32 per person."}}
    base = dict(subject_place_id="chi-aic", fact_type="price", status="supported",
                source_evidence_id="ev-web", original_source_url="https://example.org",
                supporting_excerpt="Adult admission is USD 32 per person.", currency="USD",
                unit="per_person", audience="adult")
    facts = [dict(base, evidence_id="fact-wrong", value=99),
             dict(base, evidence_id="fact-correct", value=32)]
    grade = grade_planner_run(case=case, brief=brief, run_result=run,
                              grounding={"raw_sources": source, "facts": facts, "conflicts": []})
    assert grade.historical_claim_accuracy == 0.5
    assert grade.final_effective_fact_accuracy == 1.0
    assert grade.fact_correction_success is True
