"""Synthetic admission tests. No model or travel provider is contacted."""
from dataclasses import replace

import pytest

from app.agents.planner_agent.contracts import (
    CancellationState, ConstraintEvaluation, ConstraintEvaluationStatus as Status,
    ExecutionMetrics, ExecutionTerminationReason as Termination, PlannerOutcomeStatus,
    PlannerRunResult, ValidationFinding, ValidationReport, ValidationSeverity,
)
from app.agents.planner_agent.handoff import capture_candidate, validate_candidate, _binding
from app.agents.planner_agent.completion import candidate_fingerprint, place_fingerprint
from app.agents.planner_agent.optimization import OptimizationProblem
from app.agents.planner_agent.validator import validate_draft_itinerary
from app.agents.planner_agent.workspace_eligibility import workspace_eligibility
from tests.test_planner_pa03d_repair import setup_case


def candidate_for(case="valid", *, limit=False, scenario=None, required_subject=None, mutate=None):
    _, p, draft, _, _, ws, _ = setup_case(case)
    requirements = ()
    if scenario:
        from app.agents.planner_agent.contracts import (
            ActivityIntent, GoalRequirement, PlannedLeg, PlanningDayIntent, PlanningSkeleton)
        ws.brief = replace(ws.brief, destination=scenario)
        ws.evidence_by_place_id = {k: replace(v, destination=scenario)
                                   for k, v in ws.evidence_by_place_id.items()}
        draft = replace(draft, destination=scenario)
        if scenario in ("Lisbon", "Paris"):
            day = draft.days[0]
            a, b = day.activities
            route = ws.route_evidence_by_id["a-b"]
            ws.evidence_by_place_id = {k: replace(v, duration_min=None, duration_type="self_paced")
                                       for k, v in ws.evidence_by_place_id.items()}
            activities = (replace(a, duration_source="model_estimate", duration_uncertainty="low"),
                          replace(b, start_hour=15.0, duration_source="model_estimate", duration_uncertainty="low"))
            ws.planning_skeleton = PlanningSkeleton((), (PlanningDayIntent(day.day_date,
                activity_intents=tuple(ActivityIntent(x.place_id, "Synthetic visit",
                    estimated_duration_min=x.duration_min, uncertainty="low") for x in activities)),))
            day = replace(day, activities=activities,
                          planned_legs=(PlannedLeg("a", "b", route.mode, route.route_evidence_id),))
            draft = replace(draft, days=(day,))
        if scenario == "Paris":
            ws.evidence_by_place_id = {k: replace(v, opens_hour=None, closes_hour=None,
                opening_hours_text=None) for k, v in ws.evidence_by_place_id.items()}
            draft = replace(draft, optimization_required_validation=True)
        if scenario == "Chicago":
            requirements = (GoalRequirement("activity", "a"),)
    if required_subject:
        from app.agents.planner_agent.contracts import GoalRequirement
        requirements = (GoalRequirement("activity", required_subject),)
    if mutate:
        draft = mutate(draft, ws)
    ws.draft_itinerary = draft
    problem = OptimizationProblem(ws.brief, ws.evidence_by_place_id, ws.route_evidence_by_id,
                                  ws.planning_skeleton, ws.candidate_decisions, ws.evidence_store)
    report = validate_draft_itinerary(brief=ws.brief, draft=draft,
        verified_places=ws.evidence_by_place_id, evidence_store=ws.evidence_store,
        route_evidence_by_id=ws.route_evidence_by_id, planning_skeleton=ws.planning_skeleton,
        candidate_decisions=ws.candidate_decisions, current_optimization_fingerprint=problem.fingerprint,
        current_brief=ws.brief, require_current_brief=True)
    metrics = ExecutionMetrics(run_id="synthetic", model_calls=2, tool_calls=1,
        tool_names_called=(), exposed_tool_names=(), budget_exhausted=limit, elapsed_ms=10,
        termination_reason=Termination.BUDGET_EXHAUSTED if limit else Termination.NORMAL_COMPLETION,
        termination_detail="main_model_call_limit" if limit else None,
        main_model_attempts=2, first_draft_turn=1)
    from app.agents.planner_agent.completion import evaluate_requirements
    result = PlannerRunResult(status=PlannerOutcomeStatus.INCOMPLETE, summary="", draft_itinerary=draft,
                              validation=report, task_plan=(), metrics=metrics,
                              completion_checks=evaluate_requirements(requirements, ws),
                              source_place_fingerprint=place_fingerprint(ws.evidence_by_place_id))
    return capture_candidate(result, ws, requirements, report), ws.brief


def test_valid_and_budget_limit_preserve_outcome():
    candidate, brief = candidate_for(limit=True)
    assert workspace_eligibility(candidate, brief).eligible
    assert candidate.result.status is PlannerOutcomeStatus.INCOMPLETE
    assert not validate_candidate(candidate, brief)
    completed, brief = candidate_for()
    result = replace(completed.result, status=PlannerOutcomeStatus.COMPLETED)
    result = replace(result, validated_candidate_fingerprint=candidate_fingerprint(result))
    completed = replace(completed, result=result)
    completed = replace(completed, handoff_fingerprint=_binding(completed))
    assert validate_candidate(completed, brief)
    assert workspace_eligibility(completed, brief).eligible


def _completed(candidate):
    result = replace(candidate.result, status=PlannerOutcomeStatus.COMPLETED)
    result = replace(result, validated_candidate_fingerprint=candidate_fingerprint(result))
    candidate = replace(candidate, result=result)
    return replace(candidate, handoff_fingerprint=_binding(candidate))


def _single_visit(start, duration, *, fixed=False, trusted=120):
    def mutate(draft, ws):
        day = draft.days[0]
        activity = day.activities[0]
        place = ws.evidence_by_place_id[activity.place_id]
        ws.evidence_by_place_id[activity.place_id] = replace(
            place, duration_type="fixed" if fixed else "self_paced",
            duration_min=trusted if fixed else None, opens_hour=0, closes_hour=24,
            opening_hours_text=None)
        activity = replace(activity, start_hour=start, duration_min=duration,
                           duration_source=None, duration_uncertainty=None)
        return replace(draft, days=(replace(day, activities=(activity,), planned_legs=()),))
    return mutate


@pytest.mark.parametrize("completed", [False, True])
@pytest.mark.parametrize("duration,expected", [(30, False), (120, True)])
def test_fixed_duration_without_source(completed, duration, expected):
    candidate, brief = candidate_for(mutate=_single_visit(9, duration, fixed=True))
    if completed:
        candidate = _completed(candidate)
    assert workspace_eligibility(candidate, brief).eligible is expected


@pytest.mark.parametrize("completed", [False, True])
@pytest.mark.parametrize("start,duration,expected", [(21, 120, True), (23, 60, True), (23.5, 120, False)])
def test_activity_day_boundary(completed, start, duration, expected):
    candidate, brief = candidate_for(mutate=_single_visit(start, duration))
    if completed:
        candidate = _completed(candidate)
    assert workspace_eligibility(candidate, brief).eligible is expected


def test_late_activity_cannot_defer_unknown_hours():
    def mutate(draft, ws):
        draft = _single_visit(23.5, 120)(draft, ws)
        activity = draft.days[0].activities[0]
        place = ws.evidence_by_place_id[activity.place_id]
        ws.evidence_by_place_id[activity.place_id] = replace(place, opens_hour=None, closes_hour=None)
        return draft
    candidate, brief = candidate_for(mutate=mutate)
    assert not workspace_eligibility(candidate, brief).eligible


def test_unresolved_fixed_duration_rejected():
    candidate, brief = candidate_for(mutate=_single_visit(9, 30, fixed=True, trusted=None))
    assert not workspace_eligibility(candidate, brief).eligible


def test_ordinary_draft_update_preserves_fixed_duration():
    _, _, draft, _, _, ws, tools = setup_case("valid")
    day = draft.days[0]
    activity = day.activities[0]
    place = ws.evidence_by_place_id[activity.place_id]
    ws.evidence_by_place_id[activity.place_id] = replace(place, duration_type="fixed", duration_min=120)
    args = {"days": [{"day_index": day.day_index, "day_date": day.day_date.isoformat(),
                      "theme": "", "activities": [{"place_id": activity.place_id,
                      "start_hour": 9, "duration_min": 30}]}]}
    assert tools["update_draft_itinerary"].invoke(args)["status"] == "rejected"
    assert ws.draft_itinerary == draft
    args["days"][0]["activities"][0]["duration_min"] = 120
    assert tools["update_draft_itinerary"].invoke(args)["status"] == "draft_updated"


@pytest.mark.parametrize("case", ["overlap", "budget", "opening", "impossible"])
def test_real_validator_rejects_known_conflicts(case):
    candidate, brief = candidate_for(case)
    assert not workspace_eligibility(candidate, brief).eligible


@pytest.mark.parametrize("change", [
    {"termination_reason": Termination.DEADLINE_EXCEEDED},
    {"termination_reason": Termination.CALLER_CANCELLED},
    {"termination_reason": Termination.INTERNAL_ERROR},
    {"termination_detail": "tool_call_limit"},
    {"termination_detail": "summary_model_call_limit"},
    {"cancellation_state": CancellationState.REQUESTED},
    {"cleanup_completed": False},
    {"unfinished_sync_operations": 1},
    {"deadline_seconds": 0.001},
    {"first_draft_turn": None},
])
def test_interrupted_or_unstable_handoff_rejected(change):
    candidate, brief = candidate_for(limit=True)
    candidate = replace(candidate, result=replace(candidate.result,
        metrics=replace(candidate.result.metrics, **change)))
    candidate = replace(candidate, handoff_fingerprint=_binding(candidate))
    assert not workspace_eligibility(candidate, brief).eligible


def test_corrupted_evidence_and_stale_brief_rejected():
    candidate, brief = candidate_for()
    assert not workspace_eligibility(replace(candidate, handoff_fingerprint="bad"), brief).eligible
    assert not workspace_eligibility(candidate, replace(brief, participant_count=999)).eligible
    candidate.places.clear()
    assert not workspace_eligibility(candidate, brief).eligible


@pytest.mark.parametrize("finding,kind,status,eligible", [
    ("UNKNOWN_OPENING_HOURS", None, None, True),
    ("HARD_CONSTRAINT_UNVERIFIED_BUDGET", "budget_ceiling", Status.INSUFFICIENT_DATA, True),
    ("HARD_CONSTRAINT_BUDGET_CEILING", "budget_ceiling", Status.VIOLATED, False),
    ("PLACE_CLOSED", None, None, False),
    ("ROUTE_EVIDENCE_MISSING", None, None, False),
    ("REQUIRED_ANCHOR_MISSING", None, None, False),
    ("UNKNOWN_FUTURE_ERROR", None, None, False),
    ("HARD_CONSTRAINT_UNVERIFIED_DIETARY", "dietary", Status.INSUFFICIENT_DATA, False),
])
def test_only_explicit_uncertainty_is_deferred(monkeypatch, finding, kind, status, eligible):
    from app.agents.planner_agent import workspace_eligibility as policy
    candidate, brief = candidate_for()
    report = ValidationReport(False, (ValidationFinding(finding, ValidationSeverity.ERROR, "private"),),
        (ConstraintEvaluation("private", kind, status, "private"),) if kind else (), checked_activity_count=1)
    monkeypatch.setattr(policy, "revalidate_candidate", lambda *args: (report, ()))
    monkeypatch.setattr(policy, "_missing_cost_evidence", lambda *args: True)
    assert policy.workspace_eligibility(candidate, brief).eligible is eligible
@pytest.mark.parametrize("asynchronous", [False, True])
def test_real_runtime_hands_off_stable_draft_at_main_limit(asynchronous):
    import asyncio
    from langchain_core.messages import AIMessage
    from app.agents.planner_agent.contracts import PlannerBudget, PlannerRequest
    from app.agents.planner_agent.runtime import run_planner_agent, run_planner_agent_async
    from tests.test_planner_agent_pa01 import ScriptedChatModel

    _, p, draft, reader, places, _, _ = setup_case("valid")
    day, activity = draft.days[0], draft.days[0].activities[0]
    calls = [("search_places", {}), ("update_draft_itinerary", {"days": [{
        "day_index": 1, "day_date": day.day_date.isoformat(), "theme": "",
        "activities": [{"place_id": activity.place_id, "start_hour": activity.start_hour,
                        "duration_min": activity.duration_min}]}]})]
    model = ScriptedChatModel(responses=[AIMessage(content="", tool_calls=[
        {"id": str(i), "name": name, "args": args}]) for i, (name, args) in enumerate(calls)])
    request = PlannerRequest(p.brief.trip_id, "actor", "Plan a day",
                             budget=replace(PlannerBudget(), max_model_calls=2))
    completed, provisional = [], []
    fn = run_planner_agent_async if asynchronous else run_planner_agent
    result = fn(request, model=model, trip_reader=reader, place_reader=places,
                internal_candidate_sink=completed.append, internal_provisional_sink=provisional.append)
    if asynchronous:
        result = asyncio.run(result)
    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    assert result.metrics.termination_detail == "main_model_call_limit"
    assert not completed and len(provisional) == 1
    assert workspace_eligibility(provisional[0], p.brief).eligible
@pytest.mark.parametrize("city,case,limit,review", [
    ("Chicago", "unknown_price", True, "required_budget_unverified"),
    ("Lisbon", "overlap", False, None),
    ("Paris", "overlap", False, "opening_hours_unverified"),
])
def test_synthetic_three_city_admission(city, case, limit, review):
    # Synthetic schedules and routes, independent of historical live evidence.
    candidate, brief = candidate_for(case, limit=limit, scenario=city)
    result = workspace_eligibility(candidate, brief)
    assert result.eligible, (result, candidate.result.validation.errors)
    if review:
        assert review in result.review_codes
    if city != "Chicago":
        day = candidate.result.draft_itinerary.days[0]
        assert day.planned_legs and day.activities[1].start_hour == 15

def test_missing_required_anchor_is_not_deferred():
    candidate, brief = candidate_for(required_subject="missing")
    assert not workspace_eligibility(candidate, brief).eligible


def test_missing_route_is_rejected_even_when_validator_only_warns():
    candidate, brief = candidate_for("overlap")
    assert workspace_eligibility(candidate, brief).blocking_codes == ("ROUTE_EVIDENCE_REQUIRED",)
