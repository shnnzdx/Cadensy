"""Targeted PA-03D closeout counterexamples."""
from dataclasses import replace
import ast
from pathlib import Path

import pytest

from app.agents.planner_agent import repair
from app.agents.planner_agent.contracts import ValidationFinding, ValidationReport, ValidationSeverity
from app.agents.planner_agent.optimization import RepairBounds, optimize_itinerary
from app.agents.planner_agent.snapshot import export_run_snapshot, restore_workspace_from_snapshot
from evals.planner.repair_cases_v1 import Case
from evals.planner.repair_evaluation import make_problem
from tests.test_planner_pa03d_repair import setup_case


def test_validator_codes_have_explicit_semantics():
    source = Path(repair.__file__).with_name("validator.py").read_text(encoding="utf-8")
    codes = {n.value.value for n in ast.walk(ast.parse(source))
             if isinstance(n, ast.keyword) and n.arg == "code"
             and isinstance(n.value, ast.Constant) and isinstance(n.value.value, str)}
    assert codes <= repair._FINDINGS.keys()
    expected = {
        "CONFLICTING_FACT_EVIDENCE": "resolve_facts", "FACT_NOT_SEMANTICALLY_VERIFIED": "resolve_facts",
        "FACT_MISMATCH": "resolve_facts", "UNFILLED_PLANNING_NEEDS": "plan",
        "INCOMPLETE_DAY_COVERAGE": "plan", "PROTECTED_ROUTE_UNVERIFIED": "clarify",
        "STALE_AUTHORIZED_TRIP_FACTS": "reauthorize", "UNKNOWN_PRICE": "research",
    }
    for code, action in expected.items():
        report = ValidationReport(False, (ValidationFinding(code, ValidationSeverity.ERROR, "private"),))
        diagnosis, = repair.diagnose(report)
        assert diagnosis.strategy == action and not diagnosis.automatic
        assert repair.bounds_for(None, (diagnosis,)) is None
    unknown = ValidationReport(False, (ValidationFinding("NEW_UNKNOWN_CODE", ValidationSeverity.ERROR, ""),))
    diagnosis, = repair.diagnose(unknown)
    assert diagnosis.strategy == "review" and not diagnosis.automatic


def test_repeated_meal_venue_is_not_an_activity_identity():
    case = Case("repeat", (("a", 1, 540, 1020, 60, 10, "food"),),
                (("a", 1, 540, 60),), days=2)
    p, draft = make_problem(case)
    day = draft.days[0]
    second = replace(draft.days[1], activities=day.activities)
    repeated = replace(draft, days=(day, second))
    # Repeated restaurant visits are valid when each visit is independently feasible.
    places = dict(p.places)
    places["a"] = replace(places["a"], is_meal_venue=True,
                          opening_hours_text="Mo-Su 09:00-17:00")
    p = replace(p, places=places)
    assert repair.report_for(p, repeated, p.brief).is_valid
    removed = replace(repeated, days=(day, replace(second, activities=())))
    diff = repair.difference(repeated, removed)
    assert diff.removed == ("a",) and diff.changed_days == (2,) and diff.preserved == ("a",)
    assert repair.bounds_for(repeated, ()) is None
    result = optimize_itinerary(replace(p, repair_bounds=RepairBounds((), (1, 2), repair.rows(repeated))))
    assert result.draft is None and "repeated_place_repair_unsupported" in result.blockers


def test_cross_day_scope_freezes_unaffected_third_day():
    case = Case("cross_three", (("a",1,540,660,60,10,"culture"),
                ("b",2,540,660,60,10,"nature"),("c",3,540,720,60,10,"culture")),
                (("a",1,540,60),("b",1,600,60),("c",3,540,60)), days=3)
    p, draft = make_problem(case)
    report = repair.report_for(p, draft, p.brief)
    scope, bounds = repair.bounds_for(draft, repair.diagnose(report, problem=p, draft=draft))
    assert scope == 3 and bounds.days == (1, 2) and ("c", 3, 540, 60) in bounds.frozen
    result = optimize_itinerary(replace(p, repair_bounds=bounds), use_solver=True)
    assert result.draft
    assert ("c", 3, 540, 60) in repair.rows(result.draft)
    bad = replace(result.draft, days=tuple(replace(d, activities=tuple(
        replace(a, start_hour=a.start_hour + 1) for a in d.activities)) if d.day_index == 3 else d
        for d in result.draft.days))
    assert repair.assess(p, draft, bad, bounds, p.brief)[0] == "rejected"


@pytest.mark.parametrize("failure", ["generation", "analysis", "comparison"])
def test_exception_does_not_install_partial_state(monkeypatch, failure):
    import app.agents.planner_agent.tools as tools_module
    _, _, draft, _, _, ws, tools = setup_case("opening")
    old = (ws.draft_itinerary, ws.last_validation, ws.group_analysis, ws.optimization_fingerprint)
    def fail(*args, **kwargs):
        raise RuntimeError("injected failure")
    if failure == "generation":
        monkeypatch.setattr(tools_module, "optimize_itinerary", fail)
    elif failure == "analysis":
        import app.agents.planner_agent.group_intelligence as group_module
        monkeypatch.setattr(group_module, "analyze_draft", fail)
    else:
        monkeypatch.setattr(repair, "group_comparison", fail)
    assert tools["repair_itinerary"].invoke({})["status"] == "failed"
    assert (ws.draft_itinerary, ws.last_validation, ws.group_analysis, ws.optimization_fingerprint) == old
    assert ws.repair_history[-1]["status"] == "interrupted"


def test_restore_marks_interrupted_attempt():
    _, p, _, reader, _, ws, _ = setup_case("opening")
    ws.repair_history = [{"attempt": "a" * 64, "status": "running", "scope": 1}]
    snap = export_run_snapshot(workspace=ws, goal="test")
    restored, _ = restore_workspace_from_snapshot(snap, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.repair_history[0]["status"] == "interrupted"


@pytest.mark.parametrize("previous_status", ["accepted", "rejected"])
def test_historical_candidate_cannot_be_reinstalled(previous_status):
    _, _, original, _, _, ws, tools = setup_case("opening")
    assert tools["repair_itinerary"].invoke({})["status"] == "accepted"
    candidate = ws.repair_history[-1]["candidate"]
    ws.draft_itinerary = original
    ws.repair_history = [{"attempt": "previous-attempt", "state": "previous-state",
                          "candidate": candidate, "status": previous_status, "scope": 1}]
    before = (ws.draft_itinerary, ws.last_validation, ws.group_analysis, ws.optimization_fingerprint)
    assert tools["repair_itinerary"].invoke({})["status"] == "rejected"
    assert (ws.draft_itinerary, ws.last_validation, ws.group_analysis, ws.optimization_fingerprint) == before


@pytest.mark.parametrize("code", ["HARD_CONSTRAINT_BUDGET_CEILING", "HARD_CONSTRAINT_WALK_LIMIT",
                                  "SCHEDULE_OVERLAP", "INSUFFICIENT_TRAVEL_TIME"])
def test_partial_must_not_worsen_remaining_hard_violation(monkeypatch, code):
    _, p, draft, _, _, _, _ = setup_case("opening")
    day = draft.days[0]
    a = day.activities[0]
    # Two activities make overlap and travel deficits measurable.
    _, p2, d2, _, _, _, _ = setup_case("overlap")
    p = p2
    day = d2.days[0]
    a, b = day.activities
    from app.agents.planner_agent.contracts import PlannedLeg, TransportMode
    leg = PlannedLeg("a", "b", TransportMode.WALK, "a-b")
    day = replace(day, activities=(a, replace(b, start_hour=a.start_hour + 0.75)), planned_legs=(leg,))
    before = replace(d2, days=(day,))
    after = replace(before, days=(replace(day, activities=(a, replace(b, start_hour=a.start_hour + 0.5))),))
    finding = ValidationFinding(code, ValidationSeverity.ERROR, "remaining", 1, "b")
    old = ValidationReport(False, (finding, ValidationFinding("PLACE_CLOSED", ValidationSeverity.ERROR, "fixed", 1, "a")),
                           known_cost_per_person=30, estimated_walk_km_by_day={1: 2})
    new = ValidationReport(False, (finding,), known_cost_per_person=40, estimated_walk_km_by_day={1: 3})
    routes = dict(p.routes)
    routes["a-b"] = replace(routes["a-b"], estimated_duration_sec=1800)
    p = replace(p, routes=routes)
    monkeypatch.setattr(repair, "report_for", lambda problem, draft, brief: old if draft is before else new)
    bounds = RepairBounds((), (1,), repair.rows(before))
    assert repair.assess(p, before, after, bounds, p.brief)[0] == "rejected"
    if code == "HARD_CONSTRAINT_BUDGET_CEILING":
        assert not repair._no_worse(p, before, after, old, replace(new, unknown_price_count=1))


@pytest.mark.parametrize("name", ["evidence", "escalation", "partial", "three_days", "protected"])
def test_supplemental_finalization(name):
    from evals.planner.repair_integrated_v1 import CASES, run_case
    result = run_case(next(c for c in CASES if c.name == name))
    assert result["final_status"] == "completed" and result["oracle_valid"]
    assert not result["false_success"] and result["protected_integrity"]
    statuses = [r["status"] for r in result["trace"] if r["tool"] == "repair_itinerary"]
    if name == "escalation":
        assert statuses == ["no_candidate", "accepted"]
    if name == "partial":
        assert statuses == ["no_candidate", "partial", "accepted"]
    if name == "three_days":
        assert result["actual_changed_days"] == (1,)
        assert result["preserved_rows"] == 2 and result["group_regression"] is False
