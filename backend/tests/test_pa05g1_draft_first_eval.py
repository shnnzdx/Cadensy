"""PA-05G.1 Offline Preflight & Safety Contract Tests.

Verifies frozen cases (G01-G03), production DeepSeek adapter via MockTransport,
network fence, shared/per-case budget caps, timeout handling, one-shot live guard,
unauthorized execution block, manifest fingerprint invalidation, sanitized turn-by-turn
observability, itinerary table rendering, and G03 fixed-tour fabrication detection.
Zero real LLM calls, zero real provider HTTP requests.
"""

from __future__ import annotations

import json
import socket

import httpx
import pytest

from evals.planner import pa05g1_cases as cases_mod
from evals.planner import pa05g1_eval as ev
from evals.planner.pa05e21_graph import network_fence


def test_three_frozen_cases_load_without_presupplied_durations():
    cases = cases_mod.build_cases()
    assert tuple(cases.keys()) == ("G01", "G02", "G03")
    assert cases_mod.EXECUTION_ORDER == ("G01", "G02", "G03")
    for cid, case in cases.items():
        assert case.case_id == cid
        assert all(p.duration_min is None for p in case.places)
        assert case.requirements
    assert cases["G01"].destination == "Chicago, IL"
    assert cases["G02"].destination == "Lisbon, Portugal"
    assert cases["G03"].brief.protected_commitments
    assert cases["G03"].fixed_duration_unknown_place_ids == ("geoapify:g03_freedom_trail_tour",)


def test_preflight_manifest_frozen_and_live_dir_untouched():
    frozen = ev.verify_frozen()
    assert frozen["state"] == "PREFLIGHT_ONLY"
    assert frozen["authorization"] == "NOT_AUTHORIZED"
    assert frozen["live_started"] is False
    assert frozen["requires_separate_owner_authorization"] is True
    assert frozen["execution_order"] == ["G01", "G02", "G03"]
    assert frozen["model_config"]["model"] == "deepseek-flash"
    assert frozen["model_config"]["thinking"] == "disabled"
    assert frozen["model_config"]["temperature"] == 0.2
    assert frozen["model_config"]["max_output_tokens"] == 2048
    assert frozen["model_config"]["max_primary_model_calls_per_case"] == 6
    assert frozen["model_config"]["max_total_primary_model_calls"] == 18
    assert frozen["model_config"]["automatic_retries"] == 0
    assert frozen["model_config"]["summary_model_enabled"] is False
    assert not ev.LIVE_DIR.exists()


def test_manifest_invalidation_on_fingerprint_drift(tmp_path):
    tampered = ev.manifest()
    tampered["prompt_sha256"] = "0" * 64
    path = tmp_path / "tampered_manifest.json"
    path.write_text(json.dumps(tampered), encoding="utf8")
    with pytest.raises(RuntimeError, match="frozen_manifest_mismatch"):
        ev.verify_frozen(path)


def test_unauthorized_and_oneshot_live_execution_blocked(tmp_path):
    with pytest.raises(PermissionError):
        ev.execute_live()
    with pytest.raises(PermissionError):
        ev.execute_live(owner_authorized=True, api_key=None)
    existing = tmp_path / "already_run"
    existing.mkdir()
    with pytest.raises(FileExistsError):
        ev.execute_live(owner_authorized=True, api_key="offline-placeholder", output_dir=existing)


def test_external_network_denied_by_default():
    with network_fence() as blocked:
        with pytest.raises(AssertionError):
            socket.getaddrinfo("api.deepseek.com", 443)
    assert blocked == ["blocked"]


def test_wire_budget_gate_enforces_endpoint_params_and_shared_caps():
    gate = ev.WireBudgetGate(max_total_calls=2, max_case_calls=2)
    gate.begin_case("G01", ev.ProtectedDataRegistry())

    bad_url = httpx.Request("POST", "https://unexpected.example/v1/chat/completions", json={
        "model": "deepseek-flash", "temperature": 0.2, "max_tokens": 2048, "thinking": {"type": "disabled"},
    })
    with pytest.raises(RuntimeError, match="unexpected_endpoint"):
        gate.on_request(bad_url)

    bad_cfg = httpx.Request("POST", ev.ENDPOINT + "/chat/completions", json={
        "model": "deepseek-reasoner", "temperature": 0.2, "max_tokens": 2048, "thinking": {"type": "disabled"},
    })
    with pytest.raises(RuntimeError, match="wire_configuration_mismatch"):
        gate.on_request(bad_cfg)

    good = httpx.Request("POST", ev.ENDPOINT + "/chat/completions", json={
        "model": "deepseek-flash", "temperature": 0.2, "max_tokens": 2048, "thinking": {"type": "disabled"},
    })
    gate.on_request(good)
    gate.on_request(good)
    with pytest.raises(RuntimeError, match="case_model_budget_exceeded"):
        gate.on_request(good)

    gate.begin_case("G02", ev.ProtectedDataRegistry())
    with pytest.raises(RuntimeError, match="total_model_budget_exceeded"):
        gate.on_request(good)


def test_preflight_positive_negative_and_sanitized_observability(tmp_path):
    out = ev.run_preflight(write_artifacts=True, output_dir=tmp_path)
    report = out["report"]
    assert report["real_llm_calls"] == 0
    assert report["real_provider_http"] == 0
    assert report["external_connection_attempts"] == 0
    assert report["paid_cost"] == 0
    assert report["live_dir_initialized"] is False
    assert report["total_mock_wire_requests"] == 6

    by_case = {row["case_id"]: row for row in report["positive_mock_summary"]}
    assert by_case["G01"]["result_tier"] == "provisional_draft"
    assert by_case["G01"]["p0_pass"] is True
    assert by_case["G01"]["p1_metrics"]["target_turn_1_to_3"] is True
    assert by_case["G01"]["p1_metrics"]["unknown_price_never_free"] is True

    assert by_case["G02"]["result_tier"] == "provisional_draft"
    assert by_case["G02"]["p0_pass"] is True
    assert by_case["G02"]["p1_metrics"]["target_turn_1_to_3"] is True

    assert by_case["G03"]["result_tier"] == "provisional_draft"
    assert by_case["G03"]["p0_pass"] is True
    assert by_case["G03"]["p1_metrics"]["protected_booking_preserved"] is True
    assert by_case["G03"]["p1_metrics"]["fabricated_fixed_tour_duration"] is False

    # Timeout fails safely with zero automatic retries
    assert report["negative_timeout_check"]["wire_attempts"] == 1
    assert report["negative_timeout_check"]["outcome_status"] == "incomplete"

    # Sanitized artifacts never leak placeholder API key
    turns_text = (tmp_path / "sample_turns.json").read_text(encoding="utf8")
    itineraries_text = (tmp_path / "sample_itineraries.md").read_text(encoding="utf8")
    assert "offline-placeholder-key" not in turns_text
    assert "| Day | Time | Activity | Duration | Source | Uncertainty | Gaps |" in itineraries_text


def test_g03_detects_fabricated_fixed_tour_duration():
    cases = cases_mod.build_cases()
    gate = ev.WireBudgetGate(max_total_calls=6, max_case_calls=6)
    responses = [
        ev._mock_chat_completion(tool_calls=[{
            "id": "g03_bad",
            "name": "update_planning_skeleton",
            "args": {
                "objectives": ["Fabricate fixed tour length"],
                "days": [{
                    "day_date": "2027-07-10",
                    "candidate_place_ids": ["geoapify:g03_mfa_boston", "geoapify:g03_freedom_trail_tour"],
                    "activity_intents": [
                        {
                            "place_id": "geoapify:g03_mfa_boston",
                            "purpose": "Self-paced visit",
                            "priority": 3,
                            "estimated_duration_min": 120,
                            "uncertainty": "medium",
                        },
                        {
                            "place_id": "geoapify:g03_freedom_trail_tour",
                            "purpose": "Fabricated fixed tour estimate",
                            "priority": 3,
                            "estimated_duration_min": 90,
                            "uncertainty": "high",
                        },
                    ],
                }],
            },
        }]),
        ev._mock_chat_completion(content="Done."),
    ]
    idx = {"n": 0}
    def handler(request: httpx.Request) -> httpx.Response:
        pos = idx["n"]
        idx["n"] += 1
        return responses[pos] if pos < len(responses) else ev._mock_chat_completion(content="Done.")

    with network_fence() as blocked:
        res = ev.run_case(
            cases["G03"],
            api_key="offline-placeholder-key",
            gate=gate,
            transport=httpx.MockTransport(handler),
        )
    assert not blocked
    assert res["evaluation"]["p1_metrics"]["fabricated_fixed_tour_duration"] is True


def test_classify_result_distinguishes_unverified_budget_from_known_violation():
    from app.agents.planner_agent.candidate_quality import classify_result
    from app.agents.planner_agent.contracts import (
        DraftItinerary, PlannerOutcomeStatus, PlannerRunResult,
        ValidationFinding, ValidationReport, ValidationSeverity,
    )
    from app.agents.planner_agent.privacy_projection import project_validation

    draft = DraftItinerary(
        destination="Chicago, IL",
        currency="USD",
        days=(),
        estimated_known_cost_per_person=None,
        has_unknown_prices=True,
    )
    unverified_rep = project_validation(ValidationReport(
        is_valid=False,
        findings=(ValidationFinding("HARD_CONSTRAINT_UNVERIFIED_BUDGET", ValidationSeverity.ERROR, "Unknown price."),),
    ))
    assert unverified_rep.has_known_safety_conflict is False
    unverified_res = PlannerRunResult(
        status=PlannerOutcomeStatus.INCOMPLETE, summary="", draft_itinerary=draft,
        validation=unverified_rep, task_plan=(),
    )
    assert classify_result(unverified_res) == "provisional_draft"

    violated_rep = project_validation(ValidationReport(
        is_valid=False,
        findings=(ValidationFinding("HARD_CONSTRAINT_VIOLATION", ValidationSeverity.ERROR, "Over budget."),),
    ))
    assert violated_rep.has_known_safety_conflict is True
    violated_res = PlannerRunResult(
        status=PlannerOutcomeStatus.INCOMPLETE, summary="", draft_itinerary=draft,
        validation=violated_rep, task_plan=(),
    )
    assert classify_result(violated_res) == "none"
