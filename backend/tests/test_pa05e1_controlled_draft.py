import asyncio
from dataclasses import replace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.agents.planner_agent.contracts import HardConstraintSpec, PlannerBudget
from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
from app.agents.planner_agent.tools import ActivityIntentInput
from app.agents.planner_agent.validator import validate_draft_itinerary
from evals.planner import pa05e1_offline as experiment
from evals.planner.pa05d1_offline import fixture


def test_offline_arms_and_completion():
    a, b, c = (experiment.run("supported", arm) for arm in "ABC")
    assert a["first_draft_turn"] is None and a["completion"] == "incomplete"
    assert b["origin"] == c["origin"] == "program"
    assert b["validation"] and c["validation"]
    assert b["completion"] == c["completion"] == "completed"
    a, b, c = (experiment.run("duration_gap", arm) for arm in "ABC")
    assert a["first_draft_turn"] is b["first_draft_turn"] is None
    assert c["origin"] == "program" and c["duration_sources"] == ["model_estimate"] * 2
    assert not c["validation"] and c["completion"] == "incomplete"
    assert all(r["actual_external_http"] == r["real_llm_calls"] == 0 for r in (a, b, c))


@pytest.mark.parametrize("asynchronous", [False, True])
def test_preference_changes_placement(asynchronous):
    original = experiment.SCENARIOS["outdoor_pace"]
    first = experiment.run("outdoor_pace", "C", asynchronous=asynchronous)
    with patch.dict(experiment.SCENARIOS, {"outdoor_pace": (original[0], original[1], (15, 9))}):
        second = experiment.run("outdoor_pace", "C", asynchronous=asynchronous)
    assert first["schedule"] != second["schedule"]
    assert first["review"]["preferred_windows"] == second["review"]["preferred_windows"] == 2


@pytest.mark.parametrize("values", [
    {"estimated_duration_min": 0}, {"estimated_duration_min": -30},
    {"estimated_duration_min": 999}, {"estimated_duration_min": True},
    {"preferred_start_hour": 16, "preferred_end_hour": 10},
    {"preferred_start_hour": float("nan"), "preferred_end_hour": 12},
])
def test_invalid_semantic_inputs(values):
    with pytest.raises(ValidationError):
        ActivityIntentInput(place_id="p", purpose="visit", **values)


@pytest.mark.parametrize("asynchronous", [False, True])
def test_conflicts_invalidation_dedup_and_privacy(asynchronous):
    def driver(tools, ws, router, life, message):
        p = next(iter(ws.evidence_by_place_id))
        ws.evidence_by_place_id[p] = replace(ws.evidence_by_place_id[p], duration_min=60)
        progression = router.draft_progression
        args = {"objectives": ["Visit"], "days": [{"day_date": "2027-05-01",
            "candidate_place_ids": [p], "activity_intents": [
                {"place_id": p, "purpose": "Visit", "estimated_duration_min": 90}]}]}
        assert tools["update_planning_skeleton"].invoke(args)["code"] == "CONFLICTING_DURATION_ESTIMATE"
        progression.check()
        original = ws.draft_itinerary
        assert original is not None
        count = len(progression.events)
        progression.check()
        assert len(progression.events) == count and ws.draft_itinerary is original
        router.reject_exact_identity((p,))
        progression.check()
        assert not ws.evidence_store.is_place_eligible(p)
        assert "secret" not in str(progression.events)
    out = fixture(controlled=True, driver=driver, asynchronous=asynchronous,
                  private_interests=("secret",))
    assert out["completion"] != "completed"


@pytest.mark.parametrize("condition", ["cancel", "deadline", "budget", "stale", "authorization"])
def test_closed_or_stale_cannot_install(condition):
    async_event = asyncio.Event()
    def driver(tools, ws, router, life, message):
        p = next(iter(ws.evidence_by_place_id))
        ws.evidence_by_place_id[p] = replace(ws.evidence_by_place_id[p], duration_min=60)
        if condition == "cancel":
            async_event.set()
        elif condition == "budget":
            life.model_usage.main_model_attempts = PlannerBudget().max_model_calls
        elif condition == "stale":
            ws.snapshot_stale = True
        elif condition == "deadline":
            with patch.object(life, "can_commit_state", return_value=False):
                router.draft_progression.check()
            assert ws.draft_itinerary is None
            return
        if condition == "authorization":
            with patch.object(router.draft_progression.reader, "read_trip_brief", return_value=None):
                router.draft_progression.check()
        else:
            router.draft_progression.check()
        assert ws.draft_itinerary is None
    fixture(controlled=True, driver=driver, cancel_event=async_event, asynchronous=True)


def test_estimate_cannot_be_forged():
    out = experiment.run("duration_gap", "C")
    assert out["completion"] == "incomplete"
    def driver(tools, ws, router, life, message):
        pid = next(iter(ws.evidence_by_place_id))
        day = {"day_date": "2027-05-01", "candidate_place_ids": [pid],
               "activity_intents": [{"place_id": pid, "purpose": "Visit", "estimated_duration_min": 60}]}
        tools["update_planning_skeleton"].invoke({"objectives": ["Visit"], "days": [day]})
        draft = ws.draft_itinerary
        assert draft
        d = draft.days[0]
        forged = replace(draft, days=(replace(d, activities=(
            replace(d.activities[0], duration_min=120),)),))
        problem = router.draft_progression.problem()
        report = validate_draft_itinerary(brief=ws.brief, draft=forged,
            verified_places=problem.places, evidence_store=problem.evidence_store,
            planning_skeleton=problem.skeleton, current_optimization_fingerprint=problem.fingerprint)
        assert "INVALID_DURATION_ESTIMATE" in {f.code for f in report.errors}
    fixture(controlled=True, driver=driver)


def test_blocked_search_does_not_replace_existing_draft():
    def driver(tools, ws, router, life, message):
        pid = next(iter(ws.evidence_by_place_id))
        ws.evidence_by_place_id[pid] = replace(ws.evidence_by_place_id[pid], duration_min=60)
        progression = router.draft_progression
        progression.check()
        original = ws.draft_itinerary
        assert original is not None
        for _ in range(3):
            tools["search_web"].invoke({"query": "secret hobby opening hours"})
        assert ws.draft_itinerary is original
        assert "secret hobby" not in str(progression.events)
    fixture(controlled=True, private_interests=("secret hobby",), driver=driver)


def test_hard_window_conflict_cannot_be_relaxed():
    def driver(tools, ws, router, life, message):
        pid = next(iter(ws.evidence_by_place_id))
        place = replace(ws.evidence_by_place_id[pid], duration_min=120, opens_hour=9, closes_hour=20)
        brief = replace(ws.brief, hard_constraints=(HardConstraintSpec(
            "window", "time_window", {"earliest_hour": 10, "latest_hour": 11}, "Fixed window"),))
        problem = OptimizationProblem(brief, {pid: place}, {}, None, {pid: "selected"})
        result = optimize_itinerary(problem, use_solver=False)
        assert result.draft is None
    fixture(controlled=True, driver=driver)


def test_disabled_schema_and_sync_async_parity():
    def driver(tools, ws, router, life, message):
        schema = tools["update_planning_skeleton"].args_schema.model_json_schema()
        assert "activity_intents" not in str(schema)
        assert router.draft_progression is None
        assert "self-paced visits" not in message
    fixture(driver=driver)
    sync = experiment.run("duration_gap", "C")
    asynchronous = experiment.run("duration_gap", "C", asynchronous=True)
    for key in ("schedule", "duration_sources", "validation", "completion", "origin", "main_calls", "tool_calls"):
        assert sync[key] == asynchronous[key]


def test_real_graph_exposes_semantic_schema_and_runs_offline():
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage
    from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader
    from app.agents.planner_agent.runtime import create_planner_agent

    class ScriptModel(FakeMessagesListChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    def driver(tools, ws, router, life, message):
        pid = next(iter(ws.evidence_by_place_id))
        model = ScriptModel(responses=[AIMessage(content="", tool_calls=[{
            "name": "update_planning_skeleton", "id": "intent-1", "type": "tool_call",
            "args": {"objectives": ["Visit"], "days": [{"day_date": "2027-05-01",
                "candidate_place_ids": [pid], "activity_intents": [
                    {"place_id": pid, "purpose": "Explore", "estimated_duration_min": 60}]}]}}]),
            AIMessage(content="Review the proposed visit.")])
        agent, names = create_planner_agent(model=model, workspace=ws,
            trip_reader=router.draft_progression.reader,
            place_reader=InMemoryPlaceEvidenceReader({}), budget=PlannerBudget(),
            research_router=router, lifecycle=life)
        assert "update_planning_skeleton" in names
        agent.invoke({"messages": [("user", "Plan a visit")]}, config={"recursion_limit": 30})
        assert ws.draft_itinerary.days[0].activities[0].duration_source == "model_estimate"
    fixture(controlled=True, driver=driver)


def test_partial_semantic_projection_redacts_private_text():
    def driver(tools, ws, router, life, message):
        pid = next(iter(ws.evidence_by_place_id))
        tools["update_planning_skeleton"].invoke({"objectives": ["Visit"], "days": [{
            "day_date": "2027-05-01", "candidate_place_ids": [pid],
            "activity_intents": [{"place_id": pid, "purpose": "secret hobby"}]}]})
    out = fixture(controlled=True, driver=driver, private_interests=("secret hobby",))
    plan = out["result"].semantic_plan
    assert plan["review_only"] and "secret hobby" not in str(plan)
    assert plan["days"][0]["gaps"] == ["duration_missing"]
    assert out["result"].draft_itinerary is None


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("research", [False, True])
def test_draft_first_guidance(asynchronous, research):
    messages = []

    def driver(tools, ws, router, life, message):
        messages.append(message)

    fixture(controlled=True, asynchronous=asynchronous, evidence_planning=research, driver=driver)
    assert len(messages) == 1
    assert "self-paced visits" in messages[0]
    assert "estimated_duration_min" in messages[0]
    assert "fixed tour length is unknown" in messages[0]


def test_readiness_requires_same_day_placement_and_estimate():
    from types import SimpleNamespace as Row
    from app.agents.planner_agent.draft_progression import DraftProgression

    events = []
    controller = Row(ws=Row(entity_matches={}, evidence_store=Row(is_place_eligible=lambda pid: True)),
                     event=lambda kind, **counts: events.append(counts))
    place = Row(provenance=Row(verified=True), duration_min=None)
    intent = Row(place_id="p", duration_source="model_estimate", estimated_duration_min=90,
                 uncertainty="medium")
    first = Row(day_date=1, candidate_place_ids=["p"], activity_intents=[])
    second = Row(day_date=2, candidate_place_ids=[], activity_intents=[intent])
    problem = Row(brief=Row(planned_dates=[1, 2]), skeleton=Row(days=[first, second]),
                  places={"p": place}, decisions={"p": "selected"})
    assert DraftProgression.scheduling_inputs(controller, problem)[2] == set()
    assert events[-1]["missing_duration"] == 1
    first.candidate_place_ids.clear()
    assert DraftProgression.scheduling_inputs(controller, problem)[2] == set()
    assert events[-1]["missing_placement"] == 1 and events[-1]["missing_duration"] == 0
    second.candidate_place_ids.append("p")
    assert DraftProgression.scheduling_inputs(controller, problem)[2] == {"p"}
    assert place.duration_min is None
