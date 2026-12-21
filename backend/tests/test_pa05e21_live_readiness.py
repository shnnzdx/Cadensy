import asyncio
from dataclasses import replace
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.agents.planner_agent import candidate_quality, runtime
from app.agents.planner_agent.contracts import (VerificationLevel, DraftActivity, DraftDay, DraftItinerary,
    ValidationFinding, ValidationReport, ValidationSeverity)
from app.agents.planner_agent.tools import PlanningWorkspace
from app.agents.planner_agent.evidence import EvidenceStore
from evals.planner.pa05d1_offline import fixture
from evals.planner.pa05e21_facts import run as fact_audit
from evals.planner.pa05e21_graph import run as graph
from evals.planner.pa05e21_report import semantic_report, model_adapter_check
from evals.planner.pa05e3_config import runtime_options, configuration
from evals.planner.pa05e3_chicago import run_chicago, verify_frozen
from evals.planner import pa05e3_chicago as runner
from evals.planner.pa05e21_graph import network_fence


def test_fact_pipeline_realistic_cases():
    r = fact_audit()
    assert r["overall"]["total"] >= 30
    assert r["overall"]["false_acceptances"] == 0
    assert not r["expectation_mismatches"] and r["external_attempts"] == 0
    assert r["overall"]["false_rejections"] > 0


@pytest.mark.parametrize("kind,body,excerpt,value,kwargs", [
    ("price", "Civic Museum\nOther Gallery adult admission USD 32 per person",
     "Other Gallery adult admission USD 32 per person", 32, dict(currency="USD", unit="per_person", audience="adult")),
    ("price", "Civic Museum Annex adult admission USD 32 per person",
     "Civic Museum Annex adult admission USD 32 per person", 32, dict(currency="USD", unit="per_person", audience="adult")),
    ("price", "Civic Museum children free admission", "Civic Museum children free admission",
     0, dict(currency="USD", unit="per_person", audience="adult", is_free=True)),
    ("price", "Civic Museum free admission for residents", "Civic Museum free admission for residents",
     0, dict(currency="USD", unit="per_person", audience="adult", is_free=True)),
    ("price", "Civic Museum adult admission USD 32 per person\nCivic Museum adult admission USD 40 per person",
     "Civic Museum adult admission USD 32 per person", 32, dict(currency="USD", unit="per_person", audience="adult")),
    ("opening_hours", "Civic Museum daily 09:00-17:00\nCivic Museum daily 10:00-18:00",
     "Civic Museum daily 09:00-17:00", "09:00-17:00", {}),
    ("price", "Civic Museum suggested donation USD 32", "Civic Museum suggested donation USD 32",
     32, dict(currency="USD", unit="per_person", audience="adult")),
    ("opening_hours", "Civic Museum last admission 16:30\nClosed on 2027-05-01",
     "Civic Museum last admission 16:30", "09:00-16:30", {}),
    ("opening_hours", "Civic Museum daily 09:00-17:00\nClosed on 2027-05-01",
     "Civic Museum daily 09:00-17:00", "09:00-17:00", {}),
])
def test_adversarial_citations_never_become_constraint_evidence(kind, body, excerpt, value, kwargs):
    store = EvidenceStore()
    page = store.register_extracted_page(url="https://museum.example.org/visit", title="Civic Museum",
        content_excerpt=body, source_provider="fixture")
    fact, _ = store.record_candidate_fact(subject_place_id="p", fact_type=kind, value=value,
        source_evidence_id=page.evidence_id, supporting_excerpt=excerpt, verified_entity_names=("Civic Museum",),
        **kwargs)
    assert fact.verification_level is not VerificationLevel.CONSTRAINT_ELIGIBLE


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("scenario", list("ABCDEF"))
def test_real_graph_scripted_interface(scenario, asynchronous):
    r = graph(scenario, asynchronous=asynchronous, user_preferences=scenario == "C")
    assert r["external_attempts"] == 0 and r["calls"] <= 12 and r["tool_calls"] <= 24
    assert {"purpose", "priority", "estimated_duration_min", "uncertainty",
            "preferred_start_hour", "preferred_end_hour"} <= set(r["schema_fields"])
    assert r["hard_constraints_unchanged"]
    if scenario == "D":
        assert not r["draft"] and r["status"] == "incomplete"
    else:
        assert r["draft"] and r["valid"]
        assert r["observations"][-1]["draft_visible"]
        assert r["observations"][-1]["validation_visible"]
    if scenario == "B":
        assert any(o["duplicate_block_visible"] for o in r["observations"])
    if scenario == "C":
        assert any(o["feedback_visible"] for o in r["observations"])
        assert r["summary"]["semantic_repair_responses"] >= 1
        assert r["summary"]["proposed_duration_estimates"] >= 2
        s = semantic_report(r)
        assert s["user_soft"]["original_user_preference"] == {"satisfied": 1, "total": 2}
        assert s["user_soft"]["revised_intent"] == {"satisfied": 2, "total": 2}
        assert s["user_soft"]["explicit_compromises"] == 1
        assert s["user_soft"]["unauthorized_hard_relaxations"] == 0
        assert s["model_only"]["original_user_preference"] is None
        assert s["hard_relaxation_probe"]["unauthorized_hard_relaxations"] == 1


@pytest.mark.parametrize("flags", [
    dict(exact_lookup_enabled=False, planning_reliability_enabled=True),
    dict(exact_lookup_enabled=True, planning_reliability_enabled=False, controlled_draft_enabled=True),
    dict(exact_lookup_enabled=True, planning_reliability_enabled=True, evidence_planning_enabled=True),
    dict(exact_lookup_enabled=True, planning_reliability_enabled=True, semantic_repair_enabled=True),
])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_invalid_flags_rejected(flags, asynchronous):
    request, opts, _, _ = fixture(script=False)
    opts.update(flags)
    with pytest.raises(ValueError):
        if asynchronous:
            asyncio.run(runtime.run_planner_agent_async(request, **opts))
        else:
            runtime.run_planner_agent(request, **opts)


@pytest.mark.parametrize("enabled", [0, 3, 4, 5])
def test_flag_matrix(enabled):
    flags = {k: i < enabled for i, k in enumerate(runtime_options())}
    r = graph("A", flags=flags)
    assert r["external_attempts"] == 0 and r["flags"] == flags
    assert bool(r["schema_fields"]) == (enabled >= 3)


@pytest.mark.parametrize("asynchronous", [False, True])
def test_l01_runner_wiring_offline(asynchronous):
    r = graph("A", asynchronous=asynchronous, live_case=True)
    assert r["flags"] == runtime_options() and r["external_attempts"] == 0
    assert r["draft"] and r["tool_calls"] <= 24
    assert "/v1/tools/search" in r["mock_provider_paths"]
    assert "/v1/tools/fetch" in r["mock_provider_paths"]
    assert "/v1/routing" in r["mock_provider_paths"]
    assert r["summary"]["program_research_charges"] > 0


@pytest.fixture
def frozen_clock(tmp_path):
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 18, 12, tzinfo=tz)
    # The historical live marker may already exist on an operator's machine.
    # Simulate the reviewed E.3 revision only inside historical gate tests.
    import json
    archived = json.loads(runner.MANIFEST.read_text(encoding="utf8"))
    with (patch.object(runner, "datetime", FrozenClock),
          patch.object(runner, "OUTPUT", tmp_path / "unused"),
          patch.object(runner, "configuration", return_value=archived["configuration"]),
          patch.object(runner, "fingerprint", return_value=archived["configuration_fingerprint"]),
          patch.object(runner, "_runtime_source_sha256", return_value=archived["runtime_sha256"])):
        yield


def test_runner_limits_and_no_unauthorized_execution(frozen_clock):
    c = configuration()
    assert (c["budget"]["max_model_calls"], c["budget"]["max_summary_model_calls"],
            c["budget"]["max_tool_calls"], c["budget"]["research"]["max_place_queries"]) == (12, 3, 24, 6)
    assert verify_frozen()["authorization"] == "NOT_AUTHORIZED"
    with pytest.raises(PermissionError):
        asyncio.run(run_chicago())
    assert model_adapter_check()["model_requests"] == 0
    r = graph("A", fault="timeout")
    assert r["status"] == "incomplete" and r["external_attempts"] == 0


def test_frozen_runner_rejects_existing_output_and_changed_source(tmp_path, frozen_clock):
    with patch.object(runner, "OUTPUT", tmp_path):
        with pytest.raises(FileExistsError):
            verify_frozen()
    with patch.object(runner, "_runtime_source_sha256", return_value="changed"):
        with pytest.raises(RuntimeError, match="manifest"):
            verify_frozen()


def test_cancelled_graph_never_calls_model():
    request, opts, model, _ = fixture(script=False)
    async def cancelled():
        event = asyncio.Event()
        event.set()
        return await runtime.run_planner_agent_async(request, **opts, cancel_event=event)
    with network_fence() as blocked:
        result = asyncio.run(cancelled())
    assert result.status.value == "incomplete" and result.metrics.main_model_attempts == 0
    assert result.metrics.termination_reason.value == "caller_cancelled" and not blocked


@pytest.mark.parametrize("evidence", [False, True])
def test_both_controllers_use_shared_candidate_protection(evidence):
    calls = []
    original = candidate_quality.assess
    def spy(*a, **kw):
        calls.append(True)
        return original(*a, **kw)
    with patch.object(candidate_quality, "assess", spy):
        graph("A", flags={**runtime_options(), "evidence_planning_enabled": evidence,
                          "semantic_repair_enabled": evidence})
    assert calls


@pytest.mark.parametrize("code", ["INVALIDATED_ENTITY", "STALE_AUTHORIZED_TRIP_FACTS",
    "STALE_OPTIMIZATION_RESULT", "PROTECTED_SCHEDULE_OVERLAP", "HARD_CONSTRAINT_VIOLATION"])
def test_new_safety_findings_veto_higher_coverage(code):
    old, new = object(), object()
    good = ValidationReport(True)
    bad = ValidationReport(False, (ValidationFinding(code, ValidationSeverity.ERROR, "", 1, "p"),))
    assert candidate_quality.assess(None, None, old, new, lambda d: bad if d is new else good) == (
        False, "new_safety_conflict")


def test_missing_evidence_is_distinct_from_known_violation_and_equal_is_preserved():
    day = date(2027, 5, 1)
    draft = DraftItinerary("City", "USD", (DraftDay(1, day, "", (DraftActivity("p", "P", 9, 60),), ()),), None, True)
    missing = ValidationReport(False, (ValidationFinding("UNKNOWN_PRICE", ValidationSeverity.ERROR, ""),))
    ws = PlanningWorkspace("run", "trip", "actor", completion_requirements=())
    problem = SimpleNamespace(skeleton=None, routes={})
    assert candidate_quality.assess(ws, problem, draft, draft, lambda _: missing) == (False, "preserve_existing")
    assert candidate_quality.assess(ws, problem, draft, draft, lambda _: ValidationReport(True)) == (False, "preserve_existing")
    assert candidate_quality.assess(ws, problem, None, draft, lambda _: missing) == (True, "initial_candidate")


def test_historical_e3_manifest_blocks_changed_planner():
    with pytest.raises(RuntimeError, match="manifest"):
        verify_frozen()
