import asyncio
from dataclasses import replace
from unittest.mock import patch

import pytest

from app.agents.planner_agent import runtime
from app.agents.planner_agent.contracts import GoalRequirement
from app.agents.planner_agent.goal_visibility import model_visible_goal, public_fact_templates
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError
from evals.planner.pa05d1_offline import fixture
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05e21a_graph import run
from evals.planner.pa05e21a_preflight import authorization_probe, safety_probe
from evals.planner.pa05e3_chicago import verify_frozen


def test_exact_authorization_and_sensitive_queries():
    before, after, safety = authorization_probe(legacy=True), authorization_probe(), safety_probe()
    assert [r["reason_codes"] for r in before["rows"] if r["status"] == "blocked"] == [
        ["SENSITIVE_DATA_BLOCKED"], ["SENSITIVE_DATA_BLOCKED"]]
    assert all(r["registered"] and r["status"] == "ok" and r["provider_invocations"] == 1 for r in after["rows"])
    assert all(r["status"] == "blocked" and not r["provider_invocations"] for r in safety["rows"])
    assert before["external_attempts"] == after["external_attempts"] == safety["external_attempts"] == 0


def test_template_is_city_independent_and_exact():
    request, opts, _, _ = fixture(script=False, names=("Architecture Garden",), destination="Lisbon", private_interests=("architecture",))
    brief = opts["trip_reader"].read_trip_brief(trip_id=request.trip_id, actor_membership_id=request.actor_membership_id)
    req = GoalRequirement("fact", "Architecture Garden", "price", audience="adult")
    request = replace(request, requirements=(req,), public_requirements=(req,))
    reg = ProtectedDataRegistry()
    reg.register_group(brief)
    model_visible_goal(request, brief, reg, ())
    query = public_fact_templates(req.subject, req.fact_type, req.audience)[0]
    reg.check_outbound_text(query)
    for invalid in (query + " private", "Architecture Garden Lisbon adult admission price", "Architecture Other adult admission price"):
        with pytest.raises(SecurityBoundaryError):
            reg.check_outbound_text(invalid)


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("scenario", ["S1", "S2", "S3", "S4", "S5", "S6", "S6_timeout"])
def test_two_day_graph(scenario, asynchronous):
    r = run(scenario, asynchronous=asynchronous)
    s = r["summary"]
    assert r["external_attempts"] == 0 and r["tool_calls"] <= r["tool_limit"]
    assert s["charged_tool_calls"] == r["tool_calls"]
    assert s["remaining"]["tools"] == r["tool_limit"] - r["tool_calls"]
    assert s["charged_model_tools"] + sum(s["program_actions"].values()) == r["tool_calls"]
    assert s["runtime_metrics"]["retries"] == s["runtime_metrics"]["failovers"] == 0
    if scenario in ("S1", "S4", "S5"):
        assert r["status"] == "completed" and r["valid"] and not r["missing_dates"]
        assert len(r["scheduled_ids"]) == 2 and r["hard_violations"] == 0
        assert len(r["checks"]) == 6 and all(c["status"] == "satisfied" for c in r["checks"])
        assert s["program_created_drafts"] == 1 and s["first_draft_ms"] is not None
        assert s["program_validation_executions"] > 0
    else:
        assert r["status"] == "incomplete" and not r["valid"]
    if scenario == "S2":
        assert r["missing_dates"] and "EMPTY_DAY" in r["validation_errors"]
    if scenario == "S3":
        assert any(c["code"] == "REQUIRED_FACT" and c["status"] == "insufficient_data" for c in r["checks"])
    if scenario == "S4":
        assert any(o["duplicate_block"] for o in r["model_observations"])
        assert any(o["privacy_block"] for o in r["model_observations"])
    if scenario == "S5":
        assert s["semantic_repair_responses"] and s["candidate_replacements"]
        assert r["semantic_evaluation"]["unauthorized_hard_relaxations"] == 0
        assert r["semantic_evaluation"]["original_user_preference"] == {"satisfied": 1, "total": 2}
        assert r["semantic_evaluation"]["explicit_compromises"] == 1
    if scenario == "S6":
        assert r["termination"] == "budget_exhausted"
    if scenario == "S6_timeout":
        assert s["research_results"].get("opening_hours:timeout", 0) > 0


def test_invalidated_entity_cannot_research():
    seen = {}
    def drive(tools, ws, router, life, message):
        from app.agents.planner_agent.necessary_research import ResearchGap
        pid = next(iter(ws.evidence_by_place_id))
        router.reject_exact_identity((pid,))
        before = len(ws.tool_call_names)
        seen["status"] = router.draft_progression.research_gap(ResearchGap("opening_hours", pid, "2027-05-01"))
        seen["charges"] = len(ws.tool_call_names) - before
    with network_fence() as blocked:
        fixture(controlled=True, evidence_planning=True, driver=drive)
    assert seen == {"status": "authorization_unavailable", "charges": 0} and not blocked


def test_public_alias_requires_resolved_identity_binding():
    from app.agents.planner_agent.completion import requirement_place_ids
    from app.agents.planner_agent.contracts import EntityResolutionStatus, PlaceEntityMatch
    def drive(tools, ws, router, life, message):
        pid = next(iter(ws.evidence_by_place_id))
        alias = "Caller public name"
        match = PlaceEntityMatch(alias, EntityResolutionStatus.RESOLVED, pid, (pid,), True, True)
        ws.entity_matches[alias.casefold()] = match
        assert requirement_place_ids(ws, alias) == {pid}
        assert not requirement_place_ids(ws, "Caller public")
        ws.entity_matches[alias.casefold()] = replace(match, coordinates_verified=False)
        assert not requirement_place_ids(ws, alias)
        ws.entity_matches[alias.casefold()] = match
        router.reject_exact_identity((pid,))
        assert not requirement_place_ids(ws, alias)
    fixture(controlled=True, evidence_planning=True, driver=drive)


def test_frozen_manifest_and_clean_worktree_gate(tmp_path):
    from datetime import datetime
    from evals.planner import pa05e3_chicago as runner
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 18, tzinfo=tz)
    # Exercise the unused-output gate without touching any historical live marker.
    # Simulate the reviewed E.3 revision only inside historical gate tests.
    import json
    archived = json.loads(runner.MANIFEST.read_text(encoding="utf8"))
    with (patch.object(runner, "datetime", Clock),
          patch.object(runner, "OUTPUT", tmp_path / "unused"),
          patch.object(runner, "configuration", return_value=archived["configuration"]),
          patch.object(runner, "fingerprint", return_value=archived["configuration_fingerprint"]),
          patch.object(runner, "_runtime_source_sha256", return_value=archived["runtime_sha256"])):
        assert verify_frozen()["authorization"] == "NOT_AUTHORIZED"
        with patch.object(runner, "_git_info", return_value=("sha", True)):
            with pytest.raises(RuntimeError, match="clean"):
                verify_frozen(require_clean=True)
