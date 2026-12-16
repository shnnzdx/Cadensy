"""PA-03D mechanism and real scripted-runtime regressions."""
from dataclasses import replace
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

from app.agents.planner_agent import repair
from app.agents.planner_agent.capabilities import InMemoryTripFactsReader, InMemoryPlaceEvidenceReader
from app.agents.planner_agent.contracts import PlannerRequest, PlannerOutcomeStatus, AnonymousMemberPreference
from app.agents.planner_agent.optimization import optimize_itinerary
from app.agents.planner_agent.runtime import run_planner_agent
from app.agents.planner_agent.snapshot import export_run_snapshot, restore_workspace_from_snapshot
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
from evals.planner.repair_cases_v1 import CASES, oracle
from evals.planner.repair_evaluation import make_problem, oracle_rows
from tests.test_planner_agent_pa01 import ScriptedChatModel


def setup_case(name, lifecycle=None):
    case = next(c for c in CASES if c.name == name)
    p, draft = make_problem(case)
    reader = InMemoryTripFactsReader({p.brief.trip_id: p.brief}, {p.brief.trip_id: {"actor"}})
    places = InMemoryPlaceEvidenceReader({p.brief.destination: tuple(p.places.values())})
    ws = PlanningWorkspace("run", p.brief.trip_id, "actor", brief=p.brief,
        evidence_by_place_id=dict(p.places), route_evidence_by_id=dict(p.routes), draft_itinerary=draft)
    tools = {t.name: t for t in build_planner_tools(workspace=ws, trip_reader=reader,
             place_reader=places, lifecycle=lifecycle)}
    return case, p, draft, reader, places, ws, tools


@pytest.mark.parametrize("name,scope", [("opening",1),("overlap",2),("cross_day",3),("budget",4),("protected",1)])
@pytest.mark.parametrize("solver", [False, True])
def test_scoped_repair_validates_and_preserves(name, scope, solver):
    case, p, draft, _, _, ws, tools = setup_case(name)
    response = tools["repair_itinerary"].invoke({"use_solver": solver})
    assert response["status"] == "accepted", response
    assert response["scope"] == scope
    assert ws.last_validation.is_valid
    violations, unknown = oracle(case, oracle_rows(case, ws.draft_itinerary))
    assert not violations and not unknown
    assert ws.brief.protected_commitments == p.brief.protected_commitments
    assert tools["update_draft_itinerary"].invoke({"days": []})["status"] == "rejected"


def test_unknown_requires_research_and_no_mutation():
    _, _, draft, _, _, ws, tools = setup_case("unknown_price")
    result = tools["repair_itinerary"].invoke({})
    assert result["status"] == "incomplete"
    assert any(g["state"] == "insufficient_data" for g in result["guidance"])
    assert ws.draft_itinerary == draft
    assert not ws.repair_history


def test_valid_and_no_draft_are_not_repair_failures():
    _, _, draft, _, _, ws, tools = setup_case("valid")
    assert tools["repair_itinerary"].invoke({})["status"] == "preserved"
    assert ws.draft_itinerary == draft
    ws.draft_itinerary = None
    assert tools["repair_itinerary"].invoke({})["status"] == "planning"


def test_impossible_and_repeat_are_bounded():
    _, _, draft, _, _, ws, tools = setup_case("impossible")
    assert tools["repair_itinerary"].invoke({})["status"] == "no_candidate"
    assert tools["repair_itinerary"].invoke({})["status"] == "limit"
    assert ws.draft_itinerary == draft and len(ws.repair_history) == 1


def test_candidate_stale_during_solve_cannot_commit(monkeypatch):
    _, _, draft, _, _, ws, tools = setup_case("opening")
    import app.agents.planner_agent.tools as module
    def racing(problem, **kw):
        ws.evidence_by_place_id["a"] = replace(ws.evidence_by_place_id["a"], price_per_person=99)
        return optimize_itinerary(problem, **kw)
    monkeypatch.setattr(module, "optimize_itinerary", racing)
    assert tools["repair_itinerary"].invoke({})["status"] == "stale"
    assert ws.draft_itinerary == draft and ws.last_validation is None


def test_authorization_change_and_snapshot_reauthorize():
    _, p, draft, reader, _, ws, tools = setup_case("opening")
    snap = export_run_snapshot(workspace=ws, goal="test", consumed_usage={"model_calls": 4})
    reader._briefs[p.brief.trip_id] = replace(p.brief, participant_count=2)
    assert tools["repair_itinerary"].invoke({})["status"] == "stale"
    restored, usage = restore_workspace_from_snapshot(snap, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.brief.participant_count == 2
    assert usage["model_calls"] == 4
    reader._allowed[p.brief.trip_id].clear()
    with pytest.raises(Exception):
        restore_workspace_from_snapshot(snap, expected_trip_id=p.brief.trip_id,
            expected_actor_membership_id="actor", trip_reader=reader)


def test_private_diagnosis_is_projected():
    from app.agents.planner_agent.contracts import ValidationReport, ValidationFinding, ValidationSeverity
    import json
    report = ValidationReport(False, (ValidationFinding("HARD_CONSTRAINT_BUDGET_CEILING",
        ValidationSeverity.ERROR, "member_7 private ceiling 37.42", 1, "secret-member"),))
    data = json.dumps(repair.projection(repair.diagnose(report)))
    assert all(s not in data for s in ("member_7", "37.42", "secret-member", "private"))


def test_partial_requires_no_new_errors_and_respects_frozen():
    _, p, draft, _, _, _, _ = setup_case("overlap")
    report = repair.report_for(p, draft, p.brief)
    _, bounds = repair.bounds_for(draft, repair.diagnose(report, problem=p, draft=draft))
    result = optimize_itinerary(replace(p, repair_bounds=bounds), use_solver=True)
    candidate = replace(result.draft, optimization_source_fingerprint=p.fingerprint)
    status, _, new, _, _ = repair.assess(p, draft, candidate, bounds, p.brief)
    assert status == "accepted" and new.is_valid
    bad = replace(candidate, days=(replace(candidate.days[0], activities=(
        replace(candidate.days[0].activities[0], start_hour=1),)),))
    assert repair.assess(p, draft, bad, bounds, p.brief)[0] == "rejected"


def test_cancellation_fences_commit(monkeypatch):
    class Lifecycle:
        cancelled = False
        clock = SimpleNamespace(remaining_seconds=lambda: 10)
        def is_set(self): return self.cancelled
        def run_sync_db_blocking(self, fn): return fn()
        def commit_if_active(self, fn):
            return (False, None) if self.cancelled else (True, fn())
    life = Lifecycle()
    _, _, draft, _, _, ws, tools = setup_case("opening", life)
    import app.agents.planner_agent.tools as module
    def cancel(problem, **kw):
        result = optimize_itinerary(problem, **kw)
        life.cancelled = True
        return result
    monkeypatch.setattr(module, "optimize_itinerary", cancel)
    assert tools["repair_itinerary"].invoke({})["status"] == "cancelled"
    assert ws.draft_itinerary == draft


def test_scripted_langgraph_repair_loop():
    case, p, _, reader, places, _, _ = setup_case("opening")
    calls = [
        ("search_places", {}),
        ("update_draft_itinerary", {"days": [{"day_index": 1, "day_date": "2027-03-01",
            "theme": "", "activities": [{"place_id": "a", "start_hour": 9, "duration_min": 60}]}]}),
        ("validate_draft_itinerary", {}),
        ("repair_itinerary", {}),
        ("validate_draft_itinerary", {}),
        ("submit_planner_outcome", {"status": "completed", "summary": "Reviewed candidate"}),
    ]
    model = ScriptedChatModel(responses=[
        AIMessage(content="", tool_calls=[{"id": str(i), "name": name, "args": args}])
        for i, (name, args) in enumerate(calls)] + [AIMessage(content="Candidate ready.")])
    result = run_planner_agent(PlannerRequest(p.brief.trip_id, "actor", "Plan the trip"),
                               model=model, trip_reader=reader, place_reader=places)
    assert result.status is PlannerOutcomeStatus.COMPLETED, result.validation
    assert "repair_itinerary" in result.metrics.tool_names_called
    assert not any(oracle(case, oracle_rows(case, result.draft_itinerary)))

@pytest.mark.parametrize("field", ["routes", "skeleton", "decisions"])
def test_changed_inputs_reject_commit(monkeypatch, field):
    from app.agents.planner_agent.contracts import PlanningSkeleton
    _, _, draft, _, _, ws, tools = setup_case("opening")
    import app.agents.planner_agent.tools as module
    def change(problem, **kw):
        if field == "routes":
            ws.route_evidence_by_id["new"] = object()
        elif field == "skeleton":
            ws.planning_skeleton = PlanningSkeleton(("new objective",), ())
        else:
            ws.candidate_decisions["a"] = "discarded"
        return optimize_itinerary(problem, **kw)
    monkeypatch.setattr(module, "optimize_itinerary", change)
    assert tools["repair_itinerary"].invoke({})["status"] == "stale"
    assert ws.draft_itinerary == draft


def test_partial_progress_and_new_violation_rejected():
    _, p, draft, _, _, _, _ = setup_case("cross_day")
    # Two distinct opening failures; fix just one using independently verified hours.
    day, second = draft.days
    a, b = day.activities
    broken = replace(draft, days=(replace(day, activities=(replace(a, start_hour=8),)),
                                   replace(second, activities=(replace(b, start_hour=8),))))
    partial = replace(broken, days=(replace(day, activities=(replace(a, start_hour=9),)),
                                    broken.days[1]))
    from app.agents.planner_agent.optimization import RepairBounds
    bounds = RepairBounds((), (1, 2), repair.rows(broken))
    status, old, new, _, _ = repair.assess(p, broken, partial, bounds, p.brief)
    assert status == "partial" and not new.is_valid and old.errors
    assert repair.assess(p, broken, partial, bounds, p.brief, allow_partial=False)[0] == "rejected"
    bad = replace(partial, days=(replace(day, activities=(replace(a, start_hour=22),)),
                                broken.days[1]))
    assert repair.assess(p, broken, bad, bounds, p.brief)[0] == "rejected"


def test_budget_reserve_and_scope_escalation():
    life = SimpleNamespace(clock=SimpleNamespace(remaining_seconds=lambda: 0.1))
    _, _, draft, _, _, ws, tools = setup_case("opening", life)
    assert tools["repair_itinerary"].invoke({})["status"] == "incomplete"
    assert ws.draft_itinerary == draft and not ws.repair_history
    _, _, _, _, _, ws, tools = setup_case("opening")
    assert tools["repair_itinerary"].invoke({"scope": 4})["status"] == "scope"
    assert not ws.repair_history


def test_snapshot_preserves_attempt_budget_and_no_private_state():
    import json
    _, p, _, reader, _, ws, tools = setup_case("impossible")
    tools["repair_itinerary"].invoke({})
    snapshot = export_run_snapshot(workspace=ws, goal="test")
    restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id=p.brief.trip_id,
        expected_actor_membership_id="actor", trip_reader=reader)
    assert restored.repair_active and restored.repair_history == ws.repair_history
    assert all(len(h["attempt"]) == 64 for h in restored.repair_history)
    assert "member_slot" not in json.dumps(snapshot.planning_state)


def test_group_regression_cannot_be_soft_success():
    from app.agents.planner_agent.group_intelligence import Coverage
    def c(minimum, mean, unserved):
        return Coverage(mean, minimum, unserved, 0, 0, 0, (), 0)
    base = {"coverage": c(50, 70, 0), "pace_cost": 20, "pace_profile": [{"status": "known"}],
            "budget_deviation": {"status": "unknown"}, "flexible_alignment": ()}
    worse = dict(base, coverage=c(0, 90, 1), pace_cost=0)
    assert not repair._soft_gain(base, worse)
    uncertain = dict(base, pace_cost=0, pace_profile=[{"status": "unknown"}])
    assert not repair._soft_gain(base, uncertain)

def test_late_candidate_is_not_committed(monkeypatch):
    import time
    import app.agents.planner_agent.tools as module
    _, _, draft, _, _, ws, tools = setup_case("opening")
    def slow(problem, **kw):
        result = optimize_itinerary(problem, **kw)
        time.sleep(2.05)
        return result
    monkeypatch.setattr(module, "optimize_itinerary", slow)
    start = time.monotonic()
    result = tools["repair_itinerary"].invoke({})
    assert time.monotonic() - start >= 2
    assert result["status"] == "stale" and ws.draft_itinerary == draft


def test_private_values_absent_from_actual_repair_output_and_snapshot():
    import json
    from app.agents.planner_agent.contracts import HardConstraintSpec
    from app.agents.planner_agent.snapshot import serialize_run_snapshot
    _, p, _, reader, _, ws, tools = setup_case("budget")
    private = HardConstraintSpec("private-identity", "budget_ceiling",
        {"max_total_per_person": 17.42}, "private constraint", visibility="planning_only")
    brief = replace(p.brief, hard_constraints=(private,),
        member_preferences=(AnonymousMemberPreference("private-slot", ("secret-interest",),
            ideal_budget_per_person=17.42),))
    ws.brief = brief
    reader._briefs[p.brief.trip_id] = brief
    output = tools["repair_itinerary"].invoke({})
    snapshot = serialize_run_snapshot(export_run_snapshot(workspace=ws, goal="test"))
    for value in ("17.42", "private-identity", "private-slot", "secret-interest", "private constraint"):
        assert value not in json.dumps(output)
        assert value not in snapshot

def test_inflight_attempt_cannot_authorize_escalation(monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import app.agents.planner_agent.tools as module
    _, _, _, _, _, _, tools = setup_case("opening")
    entered, release = threading.Event(), threading.Event()
    def wait(problem, **kw):
        entered.set()
        assert release.wait(5)
        return optimize_itinerary(problem, **kw)
    monkeypatch.setattr(module, "optimize_itinerary", wait)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(tools["repair_itinerary"].invoke, {})
        assert entered.wait(5)
        try:
            assert tools["repair_itinerary"].invoke({"scope": 4})["status"] == "scope"
        finally:
            release.set()
        assert future.result()["status"] == "accepted"

def test_hard_budget_repair_records_group_tradeoff():
    _, p, draft, _, _, _, _ = setup_case("budget")
    members = tuple(AnonymousMemberPreference(f"slot{i}", (tag,))
                    for i, tag in enumerate(("nature", "nature", "culture")))
    places = dict(p.places)
    places["a"] = replace(places["a"], category="nature", tags=("nature",))
    p = replace(p, brief=replace(p.brief, member_preferences=members, participant_count=3), places=places)
    report = repair.report_for(p, draft, p.brief)
    _, bounds = repair.bounds_for(draft, repair.diagnose(report))
    result = optimize_itinerary(replace(p, repair_bounds=bounds), use_solver=True)
    assert result.draft
    candidate = replace(result.draft, optimization_source_fingerprint=p.fingerprint)
    status, old, new, _, regression = repair.assess(p, draft, candidate, bounds, p.brief)
    assert status == "accepted" and not old.is_valid and new.is_valid and regression
    before, after = repair.group_comparison(p, draft, candidate)
    assert before["coverage"].mean > after["coverage"].mean

def test_progress_anchor_contains_only_safe_repair_guidance():
    from app.agents.planner_agent.context_management import build_domain_state_anchor
    from app.agents.planner_agent.runtime import _build_progress_state
    from app.agents.planner_agent.contracts import PlannerBudget
    _, _, _, _, _, ws, tools = setup_case("unknown_price")
    tools["validate_draft_itinerary"].invoke({})
    state = _build_progress_state(workspace=ws, lifecycle=None, budget=PlannerBudget())
    anchor = build_domain_state_anchor(workspace=ws, todos=None, goal="Review",
        remaining_research_summary={}, progress_state=state, max_chars=4000)
    assert "Repair guidance:" in anchor and "insufficient_data" in anchor
    assert "max_total_per_person" not in anchor
