from dataclasses import dataclass, replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.agents.planner_agent.contracts import GoalRequirement
from app.agents.planner_agent.tools import UpdatePlanningSkeletonArgs
from evals.planner.environment import FrozenWebSearchProvider
from evals.planner.scenarios_pa05bc import grade_pilot_scenario, pilot_cases
from tests.test_planner_agent_pa03a import _setup


def test_typed_skeleton_rejects_trace_fields_and_accepts_initial_intent():
    UpdatePlanningSkeletonArgs.model_validate({"objectives": ["Plan the trip"]})
    for day in ({"day_date": "2026-09-22", "day_index": 1},
                {"day_date": "2026-09-22", "place_id": "invented", "status": "selected"}):
        with pytest.raises(ValidationError):
            UpdatePlanningSkeletonArgs.model_validate({"objectives": ["Plan"], "days": [day]})
    with pytest.raises(ValidationError):
        UpdatePlanningSkeletonArgs.model_validate({"objectives": ["Plan"], "candidate_decisions": [{"id": "x"}]})


def test_reconciliation_checks_goals_and_draft_before_clearing_notes():
    brief, reader, ws, tools = _setup()
    brief = replace(brief, end_date=brief.start_date)
    ws.brief = brief
    reader._briefs[brief.trip_id] = brief
    tools["search_places"].invoke({"query": "Kiyomizu"})
    tools["update_planning_skeleton"].invoke({
        "objectives": ["Culture"], "outstanding_blockers": ["Find a temple"],
        "days": [{"day_date": "2026-10-10", "unfilled_slots": ["Temple"]}],
    })
    tools["update_draft_itinerary"].invoke({"days": [{"day_index": 1, "day_date": "2026-10-10",
        "activities": [{"place_id": "kyoto-kiyomizu", "start_hour": 10.0, "duration_min": 90}]}]})
    assert tools["validate_draft_itinerary"].invoke({})["is_valid"] is False
    ws.completion_requirements = (GoalRequirement("activity", "Missing museum"),)
    refused = tools["update_planning_skeleton"].invoke({"objectives": ["Culture"], "reconcile_model_notes": True})
    assert refused["code"] == "REQUIRED_TASKS_OUTSTANDING"
    assert ws.planning_skeleton.outstanding_blockers
    ws.completion_requirements = ()
    accepted = tools["update_planning_skeleton"].invoke({"objectives": ["Culture"], "reconcile_model_notes": True})
    assert accepted["status"] == "skeleton_updated"
    assert not ws.planning_skeleton.outstanding_blockers
    assert ws.last_validation is None
    assert tools["validate_draft_itinerary"].invoke({})["is_valid"] is True


def test_reconciliation_rejects_invalid_draft_or_changed_authorization():
    brief, reader, ws, tools = _setup()
    tools["update_planning_skeleton"].invoke({"objectives": ["Culture"], "outstanding_blockers": ["Review"]})
    assert tools["update_planning_skeleton"].invoke(
        {"objectives": ["Culture"], "reconcile_model_notes": True})["code"] == "DRAFT_REQUIRED"
    tools["search_places"].invoke({"query": "Kiyomizu"})
    tools["update_draft_itinerary"].invoke({"days": [{"day_index": 1, "day_date": "2026-10-10",
        "activities": [{"place_id": "kyoto-kiyomizu", "start_hour": 10.0}]}]})
    reader._allowed[brief.trip_id] = set()
    rejected = tools["update_planning_skeleton"].invoke({"objectives": ["Culture"], "reconcile_model_notes": True})
    assert rejected["code"] == "DRAFT_NOT_VERIFIED"
    assert ws.planning_skeleton.outstanding_blockers


def test_versioned_scenarios_have_discoverable_independent_sources():
    s, p, r = pilot_cases()
    assert p.case_id == "P02_chicago_route_repair"
    for case, query, expected in ((s, "Chicago Art Institute admission price", 2),
                                  (r, "Kyoto research walking autumn", 3)):
        provider = FrozenWebSearchProvider(provider_name="deepseek_search", env=case.environment)
        hits = provider.search(query=query)
        assert len({h.url for h in hits}) >= expected
        assert len({h.url.split("/")[2] for h in hits}) >= expected
    assert not s.oracle.require_multi_source_cross_check


@dataclass
class GradeStub:
    grounding_requirements_passed: bool = True
    full_planning_success: bool = True
    full_task_success: bool = True
    false_completion: bool = False
    cross_check_verified: bool | None = None
    grader_semantics_version: str = ""


def test_new_source_check_rejects_duplicate_or_unmatched_evidence(monkeypatch):
    import evals.planner.scenarios_pa05bc as scenarios
    monkeypatch.setattr(scenarios, "grade_planner_run", lambda **kwargs: GradeStub())
    case = pilot_cases()[0]
    result = SimpleNamespace(status=SimpleNamespace(value="completed"))
    fact = {"subject_place_id": "chi-aic", "fact_type": "price", "value": 32.0,
            "currency": "USD", "unit": "per_person", "audience": "adult", "status": "supported"}
    grounding = {"facts": [], "raw_sources": {}}
    for i, host in enumerate(("artinstitute.example", "chicagoarts.example")):
        excerpt = f"Adult admission is USD 32, source {i}"
        grounding["raw_sources"][str(i)] = {"original_url": f"https://{host}/visit", "searchable_text": excerpt}
        grounding["facts"].append(dict(fact, source_evidence_id=str(i), supporting_excerpt=excerpt))
    assert grade_pilot_scenario(case=case, run_result=result, grounding=grounding).full_planning_success
    grounding["facts"][1]["supporting_excerpt"] = "Invented text"
    grade = grade_pilot_scenario(case=case, run_result=result, grounding=grounding)
    assert not grade.full_planning_success and grade.false_completion
