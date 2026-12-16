"""PA-04A completion and read-only product contract checks."""
import asyncio
from dataclasses import replace

import pytest
from langchain_core.messages import AIMessage

from app.agents.planner_agent import completion
from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
from app.agents.planner_agent.contracts import (
    ConstraintEvaluationStatus as Status, CostKind, GoalRequirement, HardConstraintSpec,
    PlannerOutcomeStatus, PlannerRequest,
)
from app.agents.planner_agent.runtime import run_planner_agent, run_planner_agent_async
from app.agents.planner_agent.tools import PlanningWorkspace
from app.agents.planner_agent.snapshot import export_run_snapshot, restore_workspace_from_snapshot
from app.agents.planner_agent.validator import validate_draft_itinerary
from app.domain.plans.draft_mapping import PublicationContext, map_draft_for_review, product_disclosures
from tests.test_planner_pa03d_repair import setup_case
from tests.test_planner_agent_pa01 import ScriptedChatModel


def run_valid(goal="Plan a day", requirements=(), asynchronous=False, submit=True):
    _, p, draft, reader, places, _, _ = setup_case("valid")
    day = draft.days[0]
    a = day.activities[0]
    calls = [("search_places", {}), ("update_draft_itinerary", {"days": [{
        "day_index": 1, "day_date": day.day_date.isoformat(), "theme": "",
        "activities": [{"place_id": a.place_id, "start_hour": a.start_hour, "duration_min": a.duration_min}],
    }]}), ("validate_draft_itinerary", {})]
    if submit:
        calls.append(("submit_planner_outcome", {"status": "completed", "summary": "Ready"}))
    model = ScriptedChatModel(responses=[AIMessage(content="", tool_calls=[
        {"id": str(i), "name": n, "args": args}]) for i, (n, args) in enumerate(calls)]
        + [AIMessage(content="Done")])
    request = PlannerRequest(p.brief.trip_id, "actor", goal, requirements=requirements)
    fn = run_planner_agent_async if asynchronous else run_planner_agent
    result = fn(request, model=model, trip_reader=reader, place_reader=places)
    return (asyncio.run(result) if asynchronous else result), p, reader


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("submit", [False, True])
def test_required_fact_blocks_all_completion_paths(asynchronous, submit):
    result, _, _ = run_valid("Cross-check Fixture 0 admission price across search providers and plan a day",
                             asynchronous=asynchronous, submit=submit)
    assert result.validation.is_valid
    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert result.completion_checks[0].status is Status.INSUFFICIENT_DATA
    assert product_disclosures(result)


def test_supported_activity_and_optional_interest():
    result, _, _ = run_valid("Plan a day", (GoalRequirement("activity", "a"),))
    assert result.status is PlannerOutcomeStatus.COMPLETED
    result, _, _ = run_valid("Plan a day with a preference for gardens")
    assert result.status is PlannerOutcomeStatus.COMPLETED
    for req in (GoalRequirement("activity", "missing"), GoalRequirement("unsupported", "unknown")):
        result, _, _ = run_valid("Plan a day", (req,))
        assert result.status is PlannerOutcomeStatus.INCOMPLETE
    result, _, _ = run_valid("Research an unsupported personal task and plan a day")
    assert result.status is PlannerOutcomeStatus.INCOMPLETE


def test_fact_requires_grounded_independent_current_sources():
    _, p, draft, _, _, ws, _ = setup_case("valid")
    name = p.places["a"].name
    req = (GoalRequirement("fact", name, "price", 2, "adult"),)
    ws.draft_itinerary = draft
    def record(provider, url, amount=32, date=None):
        text = f"{name} adult admission USD {amount} per person."
        hit = ws.evidence_store.register_web_hit(title=name, url=url, snippet=text, source_provider=provider)
        return ws.evidence_store.record_candidate_fact(subject_place_id="a", fact_type="price",
            value=amount, source_evidence_id=hit.evidence_id, supporting_excerpt=text,
            currency="USD", unit="per_person", audience="adult", subject_entity_name=name,
            verified_entity_names=(name,), applicable_date=date)[0]
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA
    record("one", "https://one.example/price")
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA
    record("two", "https://two.example/price")
    assert completion.evaluate_requirements(req, ws)[0].status is Status.SATISFIED
    record("three", "https://three.example/price", 40)
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA
    ws.evidence_store.facts_by_id.clear()
    ws.evidence_store.conflicts_by_id.clear()
    record("one", "https://one.example/price", date="2000-01-01")
    assert completion.evaluate_requirements(req, ws)[0].status is Status.INSUFFICIENT_DATA


@pytest.mark.parametrize("params, expected", [
    ({"max_total_per_person": 1}, Status.VIOLATED),
    ({"max_total_per_person": 100}, Status.INSUFFICIENT_DATA),
    ({"currency_unverified": True}, Status.INSUFFICIENT_DATA),
    ({}, Status.INSUFFICIENT_DATA),
])
def test_required_budget_unknown_never_satisfied(params, expected):
    _, p, draft, _, _, _, _ = setup_case("valid")
    places = dict(p.places)
    places["a"] = replace(places["a"], price_per_person=None if params.get("max_total_per_person") != 1 else 10)
    brief = replace(p.brief, hard_constraints=(HardConstraintSpec("budget", "budget_ceiling", params, "private"),))
    report = validate_draft_itinerary(brief=brief, draft=draft, verified_places=places)
    assert not report.is_valid and report.constraint_evaluations[0].status is expected


def test_product_mapping_authorization_freshness_and_loss():
    result, p, _ = run_valid()
    ctx = PublicationContext(p.brief.trip_id, p.brief.authoritative_plan.revision, True, True, False,
                             p.brief.currency, "actor", p.brief)
    preview = map_draft_for_review(result, p.places, ctx)
    assert preview.eligible_for_publication_review
    assert preview.activities[0].place_id == "a"
    for bad in (replace(ctx, organizer_authorized=False), replace(ctx, organizer_preferences_ready=False),
                replace(ctx, existing_active_items=True), replace(ctx, actor_id="other"),
                replace(ctx, current_brief=replace(p.brief, participant_count=99))):
        assert not map_draft_for_review(result, p.places, bad).eligible_for_publication_review
    assert not map_draft_for_review(replace(result, status=PlannerOutcomeStatus.INCOMPLETE),
                                    p.places, ctx).eligible_for_publication_review
    assert not map_draft_for_review(result, {"a": replace(p.places["a"], price_per_person=999)}, ctx
                                    ).eligible_for_publication_review
    day = result.draft_itinerary.days[0]
    for kind in (CostKind.UNKNOWN, CostKind.RANGE):
        a = replace(day.activities[0], cost_kind=kind, cost_lower_bound=5, cost_upper_bound=10,
                    cost_upper_reliable=kind is CostKind.RANGE)
        changed = replace(result, draft_itinerary=replace(result.draft_itinerary,
                          days=(replace(day, activities=(a,)),)))
        preview = map_draft_for_review(changed, p.places, ctx)
        assert preview.activities[0].price_per_person is None and preview.disclosures
        if kind is CostKind.RANGE:
            assert not preview.eligible_for_publication_review
    foreign = replace(day.activities[0], cost_currency="EUR")
    changed = replace(result, draft_itinerary=replace(result.draft_itinerary,
                      days=(replace(day, activities=(foreign,)),)))
    preview = map_draft_for_review(changed, p.places, ctx)
    assert not preview.eligible_for_publication_review
    assert preview.activities[0].price_per_person is None and preview.activities[0].currency == "EUR"


def test_snapshot_keeps_caller_requirements_and_reauthorizes():
    _, p, _, reader, _, ws, _ = setup_case("valid")
    ws.completion_requirements = (GoalRequirement("fact", "a", "price", 2),)
    snapshot = export_run_snapshot(workspace=ws, goal="Plan a day")
    restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.completion_requirements == ws.completion_requirements
    assert completion.evaluate_requirements(restored.completion_requirements, restored)[0].status is Status.INSUFFICIENT_DATA
    reader._allowed[p.brief.trip_id].clear()
    with pytest.raises(Exception):
        restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
            expected_actor_membership_id="actor", trip_reader=reader)


def test_itinerary_revision_fences_preview_and_snapshot():
    result, p, reader = run_valid()
    _, _, _, _, _, ws, _ = setup_case("valid")
    snapshot = export_run_snapshot(workspace=ws, goal="Plan a day")
    changed = replace(p.brief, authoritative_plan=replace(p.brief.authoritative_plan,
        itinerary_revision=p.brief.authoritative_plan.itinerary_revision + 1))
    ctx = PublicationContext(p.brief.trip_id, p.brief.authoritative_plan.revision, True, True, False,
                             p.brief.currency, "actor", changed)
    assert not map_draft_for_review(result, p.places, ctx).eligible_for_publication_review
    reader._briefs[p.brief.trip_id] = changed
    restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.snapshot_stale


@pytest.mark.parametrize("reason", ["budget_exhausted", "deadline_exceeded", "caller_cancelled"])
def test_interrupted_run_cannot_complete(reason):
    from app.agents.planner_agent.contracts import ExecutionTerminationReason
    from app.agents.planner_agent.runtime import _finalize_outcome
    from app.agents.planner_agent.tools import ProposedOutcome
    result, _, _ = run_valid()
    _, _, draft, _, _, ws, _ = setup_case("valid")
    ws.proposed_outcome = ProposedOutcome(PlannerOutcomeStatus.COMPLETED, "Ready")
    metrics = replace(result.metrics, termination_reason=ExecutionTerminationReason(reason))
    final = _finalize_outcome(workspace=ws, final_validation=result.validation, task_plan=(),
        messages=[], budget_exhausted=reason == "budget_exhausted", metrics=metrics)
    assert final.status is not PlannerOutcomeStatus.COMPLETED


def test_unsupported_required_constraint_is_never_satisfied():
    _, p, draft, _, _, _, _ = setup_case("valid")
    brief = replace(p.brief, hard_constraints=(HardConstraintSpec("unknown", "unsupported", {}, ""),))
    report = validate_draft_itinerary(brief=brief, draft=draft, verified_places=p.places)
    assert not report.is_valid and report.constraint_evaluations[0].status is Status.INSUFFICIENT_DATA


def test_unsubmitted_preferences_are_disclosed_without_blocking_initial_plan():
    from app.agents.planner_agent.runtime import _finalize_outcome
    result, p, _ = run_valid()
    _, _, _, _, _, ws, _ = setup_case("valid")
    ws.brief = replace(p.brief, unknown_facts=("member_preferences_incomplete",))
    final = _finalize_outcome(workspace=ws, final_validation=result.validation, task_plan=(),
        messages=[], budget_exhausted=False, metrics=result.metrics)
    assert final.status is PlannerOutcomeStatus.COMPLETED
    assert "Some participant preferences have not been submitted." in product_disclosures(final)


@pytest.mark.parametrize("visibility", ["everyone", "planning_only"])
def test_budget_disclosure_respects_visibility(visibility):
    from app.agents.planner_agent.runtime import _finalize_outcome
    result, _, _ = run_valid()
    _, p, draft, _, _, ws, _ = setup_case("valid")
    budget = HardConstraintSpec("private-budget", "budget_ceiling", {"max_total_per_person": 17.42},
                                "private", visibility=visibility)
    ws.brief = replace(p.brief, hard_constraints=(budget,))
    ws.evidence_by_place_id["a"] = replace(p.places["a"], price_per_person=None)
    report = validate_draft_itinerary(brief=ws.brief, draft=draft, verified_places=ws.evidence_by_place_id)
    final = _finalize_outcome(workspace=ws, final_validation=report, task_plan=(),
        messages=[], budget_exhausted=False, metrics=result.metrics)
    assert final.status is not PlannerOutcomeStatus.COMPLETED
    assert ("A required budget could not be verified." in product_disclosures(final)) == (visibility == "everyone")
    assert "17.42" not in repr(final) and "private-budget" not in repr(final)
