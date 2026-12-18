from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import pytest

from evals.planner.pa05d1_offline import fixture
from evals.planner.pa05e2_offline import run, FixtureProviders
from app.agents.planner_agent import candidate_quality
from app.agents.planner_agent.contracts import (
    ActivityIntent, DraftActivity, DraftDay, DraftItinerary, PlanningDayIntent,
    PlanningSkeleton, PlannedLeg, RouteEvidence, TransportMode, ValidationReport, FactEvidence,
    EvidenceStatus, PlannerBudget,
)
from app.agents.planner_agent.tools import PlanningWorkspace
from app.agents.planner_agent.providers import ProviderTimeoutError
from unittest.mock import patch


@pytest.mark.parametrize("asynchronous", [False, True])
def test_unready_checks_do_not_spend_construction_attempts(asynchronous):
    seen = {}
    def drive(tools, ws, router, life, message):
        controller = router.draft_progression
        pid = next(iter(ws.evidence_by_place_id))
        original = ws.evidence_by_place_id[pid]
        for index in range(10):
            ws.evidence_by_place_id[pid] = replace(original, duration_min=None, category=f"category-{index}")
            controller.check()
        ws.evidence_by_place_id[pid] = replace(original, duration_min=60)
        controller.check()
        seen["draft"] = ws.draft_itinerary is not None
        attempts = sum(e["kind"] == "draft_attempt" for e in controller.events)
        controller.check()
        seen["after"] = sum(e["kind"] == "draft_attempt" for e in controller.events)
        seen["attempts"] = attempts
    fixture(controlled=True, evidence_planning=True, driver=drive, asynchronous=asynchronous)
    assert seen == {"draft": True, "after": 1, "attempts": 1}


@pytest.mark.parametrize("scenario", ["S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S10"])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_scripted_scenarios(scenario, asynchronous):
    result = run(scenario, "C", asynchronous=asynchronous)
    assert result["external_connection_attempts"] == 0
    assert result["attempts"] <= 8
    assert result["main_calls"] <= 12
    assert result["tool_calls"] <= 24
    if scenario == "S5":
        assert result["completion"] == "incomplete"
        assert result["schedule"] and result["completion_reasons"]
        assert all(s != "resolved" for s in result["research_results"])
    else:
        assert result["completion"] == "completed", result["validation_errors"]
        assert result["validation"]
    if scenario == "S1":
        assert result["routes"] > 0 and not result["web_searches"]
    if scenario in {"S2", "S10"}:
        assert result["web_searches"] and result["web_extracts"] and result["routes"]
    if scenario == "S3":
        first, last = result["install_snapshots"][0], result["install_snapshots"][-1]
        assert first["facts"] == 0 and last["facts"] > 0
        assert next(a["start"] for a in first["schedule"] if a["place_id"] == "geoapify:1") < 17
        assert next(a["start"] for a in last["schedule"] if a["place_id"] == "geoapify:1") >= 17
    if scenario == "S4":
        assert result["semantic_rewrites"] == 1
        assert result["experience"]["window_misses"] == 0
    if scenario == "S6":
        assert result["deferred"] and result["installations"]
    if scenario == "S7":
        assert result["probe"] == (False, "new_safety_conflict")
    if scenario == "S8":
        assert result["privacy"] == {"search": "blocked", "url": "blocked", "entity": "rejected"}
        assert result["probe"] is True
    if scenario == "S9":
        normal, unknown, rest = result["pace_probes"]
        assert normal["idle_minutes"] > 0
        assert unknown["travel_minutes"] is None and unknown["idle_minutes"] is None
        assert rest["rest_minutes"] > 0 and rest["idle_minutes"] == 0


def test_semantic_arm_changes_choice_and_baseline_does_not_research():
    a, b, c = (run("S4", arm) for arm in ("A", "B", "C"))
    assert a["semantic_rewrites"] == b["semantic_rewrites"] == 0
    assert b["experience"]["window_misses"] > c["experience"]["window_misses"]
    assert c["semantic_rewrites"] == 1
    a, b = (run("S10", arm) for arm in ("A", "B"))
    assert a["completion"] == "incomplete" and not a["fixture_requests"]
    assert b["completion"] == "completed"


def test_frozen_baseline_exhausts_readiness_states():
    old, fixed = run("S6", "A"), run("S6", "B")
    assert not old["schedule"] and old["attempts"] == 0
    assert fixed["schedule"] and fixed["attempts"] > 0


def test_quality_prefers_windows_evidence_and_stability():
    day = date(2027, 5, 1)
    a = DraftActivity("a", "A", 9, 60, duration_source="place_fact")
    b = DraftActivity("b", "B", 13, 60, duration_source="place_fact")
    leg = PlannedLeg("a", "b", TransportMode.WALK, "r", 0)
    route = RouteEvidence("r", "a", "b", 40, -70, 41, -70, "a-b", TransportMode.WALK,
                          1000, 900, "fixture", "2027-01-01T00:00:00Z")
    draft = DraftItinerary("City", "USD", (DraftDay(1, day, "", (a, b), (leg,)),), None, True)
    skeleton = PlanningSkeleton(("Visit",), (PlanningDayIntent(day, candidate_place_ids=("a", "b"),
        activity_intents=(ActivityIntent("a", "Visit", preferred_start_hour=9, preferred_end_hour=10),
                          ActivityIntent("b", "rest", preferred_start_hour=13, preferred_end_hour=14))),))
    problem = SimpleNamespace(skeleton=skeleton, routes={"r": route})
    ws = PlanningWorkspace("run", "trip", "actor", completion_requirements=())
    valid = lambda _: ValidationReport(True)
    changed = lambda *acts: replace(draft, days=(replace(draft.days[0], activities=acts),))
    assert candidate_quality.assess(ws, problem, changed(a, replace(b, start_hour=14)), draft, valid) == (
        True, "better_experience")
    assert candidate_quality.assess(ws, problem, changed(replace(a, duration_source="model_estimate"), b),
                                    draft, valid) == (True, "better_experience")
    assert candidate_quality.assess(ws, problem, draft, draft, valid) == (False, "preserve_existing")
    unknown = changed(replace(a, unknown_fields=("price_per_person",)), b)
    assert candidate_quality.assess(ws, problem, unknown, draft, valid) == (True, "better_experience")
    long_route = replace(route, route_evidence_id="long", estimated_duration_sec=3600)
    problem.routes["long"] = long_route
    detour = replace(draft, days=(replace(draft.days[0], planned_legs=(replace(leg, route_evidence_id="long"),)),))
    assert candidate_quality.assess(ws, problem, draft, detour, valid) == (False, "preserve_existing")
    from app.agents.planner_agent.contracts import ValidationFinding, ValidationSeverity
    stale = ValidationReport(False, (ValidationFinding("STALE_AUTHORIZED_TRIP_FACTS", ValidationSeverity.ERROR, ""),))
    assert candidate_quality.assess(ws, problem, detour, draft,
        lambda d: stale if d is detour else ValidationReport(True)) == (True, "removed_safety_conflict")
    assert candidate_quality.experience(problem, draft)["rest_minutes"] == 60
    assert candidate_quality.experience(SimpleNamespace(skeleton=skeleton, routes={}), draft)["idle_minutes"] is None


@pytest.mark.parametrize("scenario", ["S1", "S2", "S3", "S4", "S5", "S10"])
def test_arms_share_requirements_and_respect_budgets(scenario):
    results = [run(scenario, arm) for arm in ("A", "B", "C")]
    assert len({r["required_coverage"] for r in results}) == 1
    for r in results:
        assert r["external_connection_attempts"] == 0
        assert r["main_calls"] <= 12 and r["tool_calls"] <= 24
        assert r["place_queries"] <= 6 and r["summary_calls"] <= 3


@pytest.mark.parametrize("asynchronous", [False, True])
def test_unrelated_evidence_budget_and_cancellation(asynchronous):
    observed = {}
    def drive(tools, ws, router, life, message):
        c = router.draft_progression
        ids = list(ws.evidence_by_place_id)
        for pid in ids:
            ws.evidence_by_place_id[pid] = replace(ws.evidence_by_place_id[pid], duration_min=60)
        c.check()
        initial = c.attempts
        ws.evidence_store.facts_by_id["unrelated"] = FactEvidence(
            "unrelated", ids[0], "general", "fixture", "fixture", "https://example.org/",
            "2027-01-01T00:00:00Z", "fixture", EvidenceStatus.UNKNOWN)
        c.check()
        observed["unrelated"] = c.attempts == initial
        for i in range(12):
            ws.evidence_by_place_id[ids[0]] = replace(ws.evidence_by_place_id[ids[0]], duration_min=61 + i)
            c.check()
        observed["attempts"] = c.attempts
        life.request_cancel()
        ws.evidence_by_place_id[ids[0]] = replace(ws.evidence_by_place_id[ids[0]], duration_min=99)
        c.check()
        observed["cancelled"] = c.attempts
    fixture(controlled=True, evidence_planning=True, driver=drive, asynchronous=asynchronous)
    assert observed == {"unrelated": True, "attempts": 8, "cancelled": 8}


def test_program_charges_leave_no_model_tool_budget_bypass():
    observed = {}
    def drive(tools, ws, router, life, message):
        ws.tool_call_names.extend(["program_get_route"] * max(0, 4 - len(ws.tool_call_names)))
        observed["before"] = len(ws.tool_call_names)
        observed["result"] = tools["search_places"].invoke({"query": "museum", "category": "museum"})["status"]
        observed["count"] = len(ws.tool_call_names)
    fixture(controlled=True, evidence_planning=True, driver=drive, budget=PlannerBudget(max_tool_calls=4))
    assert observed == {"result": "budget_exceeded", "before": 4, "count": 4}


@pytest.mark.parametrize("failure", ["empty", "timeout", "unsupported"])
def test_failed_research_stops_without_completing(failure):
    def search(self, **kwargs):
        if failure == "timeout":
            raise ProviderTimeoutError("local_fixture", "timeout", "Fixture timeout")
        if failure == "empty":
            return ()
        return original_search(self, **kwargs)
    original_search = FixtureProviders.search
    original_extract = FixtureProviders.extract
    def extract(self, **kwargs):
        page = original_extract(self, **kwargs)
        return replace(page, content="Public visitor information unavailable") if failure == "unsupported" else page
    with patch.object(FixtureProviders, "search", search), patch.object(FixtureProviders, "extract", extract):
        result = run("S2", "C")
    assert result["completion"] == "incomplete"
    assert result["blocked_or_unsupported_gaps"] > 0
    expected = "unsupported_evidence" if failure == "unsupported" else failure
    assert expected in result["research_results"]
    assert result["external_connection_attempts"] == 0
