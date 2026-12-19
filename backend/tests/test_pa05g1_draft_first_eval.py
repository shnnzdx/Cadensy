"""PA-05G.1 V2 Offline Preflight, Graph Budget (Task A: A-G), and Trajectory Tests (Task D: S1-S7).

Exercises the real LangGraph runtime, real production DeepSeek adapter, and real
evaluation harness with httpx.MockTransport under network_fence().
Zero real LLM calls, zero real provider HTTP requests.
"""

from __future__ import annotations

import json
import socket
import time

import httpx
import pytest

from app.agents.planner_agent import PlannerBudget
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.contracts import (
    DraftItinerary,
    PlannerOutcomeStatus,
    PlannerRunResult,
    ValidationFinding,
    ValidationReport,
    ValidationSeverity,
)
from app.agents.planner_agent.privacy_projection import project_validation
from evals.planner import pa05g1_cases as cases_mod
from evals.planner import pa05g1_eval as ev
from evals.planner.pa05e21_graph import network_fence


def _run_scripted(case, responses, *, recursion_limit=None, max_tool_calls=None,
                  deadline_seconds=None, protected_secrets=(), slow_s=0.0):
    gate = ev.WireBudgetGate(max_total_calls=18, max_case_calls=6)
    idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if slow_s:
            time.sleep(slow_s)
        pos = idx["n"]
        idx["n"] += 1
        return responses[pos] if pos < len(responses) else ev._mock_chat_completion(content="Done.")

    with network_fence() as blocked:
        res = ev.run_case(
            case,
            api_key="offline-placeholder-key",
            gate=gate,
            transport=httpx.MockTransport(handler),
            recursion_limit=recursion_limit,
            max_tool_calls=max_tool_calls,
            deadline_seconds=deadline_seconds,
            protected_secrets=protected_secrets,
        )
    assert not blocked
    return res


def _g01_dated_skeleton_call(call_id="g01_dated"):
    return ev._mock_chat_completion(tool_calls=[{
        "id": call_id,
        "name": "update_planning_skeleton",
        "args": {
            "objectives": ["Explore Chicago architecture and museums within budget"],
            "days": [
                {
                    "day_date": "2027-05-15",
                    "theme": "Art",
                    "candidate_place_ids": ["geoapify:g01_art_institute"],
                    "activity_intents": [{
                        "place_id": "geoapify:g01_art_institute",
                        "purpose": "Self-paced art museum visit",
                        "priority": 3,
                        "estimated_duration_min": 150,
                        "uncertainty": "medium",
                    }],
                },
                {
                    "day_date": "2027-05-16",
                    "theme": "Architecture",
                    "candidate_place_ids": ["geoapify:g01_arch_center"],
                    "activity_intents": [{
                        "place_id": "geoapify:g01_arch_center",
                        "purpose": "Architectural exhibits",
                        "priority": 3,
                        "estimated_duration_min": 100,
                        "uncertainty": "medium",
                    }],
                },
            ],
        },
    }])


# ---------------------------------------------------------------------------
# Baseline, Manifest, V1/V2 Comparability, One-Shot & Wire Guards
# ---------------------------------------------------------------------------
def test_three_frozen_cases_load_without_presupplied_durations():
    cases = cases_mod.build_cases()
    assert tuple(cases.keys()) == ("G01", "G02", "G03")
    assert cases_mod.EXECUTION_ORDER == ("G01", "G02", "G03")
    assert PlannerBudget().recursion_limit == 120
    for cid, case in cases.items():
        assert case.case_id == cid
        assert all(p.duration_min is None for p in case.places)
        assert case.build_request().budget.recursion_limit == 120


def test_historical_v2_manifest_immutable_and_rejects_modified_runtime():
    # Historical V1/V2 manifests are immutable: PA-05G.1.1 runtime hardening
    # changes runtime_sha256, so verify_frozen() MUST reject modified source.
    v2_manifest = json.loads((ev.PREFLIGHT_DIR / "candidate_manifest.json").read_text(encoding="utf8"))
    assert v2_manifest["evaluation_version"] == "pa05g1-draft-first-v2"
    assert v2_manifest["state"] == "PREFLIGHT_ONLY"
    assert v2_manifest["authorization"] == "NOT_AUTHORIZED"
    assert v2_manifest["live_started"] is False
    assert v2_manifest["budget_limits"]["configured_graph_recursion_limit"] == 120
    with pytest.raises(RuntimeError, match="frozen_manifest_mismatch"):
        ev.verify_frozen()

    # One-shot live V2 run is completed and permanently locked against re-execution
    assert (ev.LIVE_DIR / "live_started.json").exists()
    with pytest.raises(FileExistsError):
        ev.execute_live(owner_authorized=True, api_key="offline-placeholder")

    # Saved historical V1 vs V2 comparability record remains intact
    saved_diff = json.loads((ev.PREFLIGHT_DIR / "v1_vs_v2_diff.json").read_text(encoding="utf8"))
    assert saved_diff["all_planning_invariants_preserved"] is True
    assert saved_diff["behavioral_intervention"]["configured_graph_recursion_limit"] == {"v1": 24, "v2": 120}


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
    good = httpx.Request("POST", ev.ENDPOINT + "/chat/completions", json={
        "model": "deepseek-flash", "temperature": 0.2, "max_tokens": 2048, "thinking": {"type": "disabled"},
    })
    with pytest.raises(RuntimeError, match="unexpected_endpoint"):
        gate.on_request(httpx.Request("POST", "https://unexpected.example/chat/completions", json={
            "model": "deepseek-flash", "temperature": 0.2, "max_tokens": 2048, "thinking": {"type": "disabled"},
        }))
    with pytest.raises(RuntimeError, match="wire_configuration_mismatch"):
        gate.on_request(httpx.Request("POST", ev.ENDPOINT + "/chat/completions", json={
            "model": "deepseek-reasoner", "temperature": 0.2, "max_tokens": 2048, "thinking": {"type": "disabled"},
        }))
    gate.on_request(good)
    gate.on_request(good)
    with pytest.raises(RuntimeError, match="case_model_budget_exceeded"):
        gate.on_request(good)
    gate.begin_case("G02", ev.ProtectedDataRegistry())
    with pytest.raises(RuntimeError, match="total_model_budget_exceeded"):
        gate.on_request(good)


# ---------------------------------------------------------------------------
# Task A (A-G): Graph Recursion Limit, Model Cap, Tool Cap, Deadline
# ---------------------------------------------------------------------------
def test_task_a_graph_budget_limits_and_protections():
    g01 = cases_mod.build_cases()["G01"]
    v1_prefix = [
        ev._mock_chat_completion(tool_calls=[{"id": "t1", "name": "get_trip_planning_brief", "args": {}}]),
        ev._mock_chat_completion(tool_calls=[{"id": "t2", "name": "update_planning_skeleton", "args": {"objectives": ["A", "B"]}}]),
        ev._mock_chat_completion(tool_calls=[
            {"id": "t3a", "name": "get_place_details", "args": {"place_id": "geoapify:g01_art_institute"}},
            {"id": "t3b", "name": "get_place_details", "args": {"place_id": "geoapify:g01_arch_center"}},
        ]),
    ]

    # A & G: V1 recursion_limit=24 reproduces graph_recursion_limit after Turn 3 (proves finite graph guard works)
    r_v1 = _run_scripted(g01, v1_prefix + [ev._mock_chat_completion(content="Unreachable in V1")], recursion_limit=24)
    assert r_v1["wire_attempts"] == 3
    assert r_v1["evaluation"]["execution_metrics"]["termination_detail"] == "graph_recursion_limit"
    assert r_v1["evaluation"]["execution_metrics"]["configured_graph_recursion_limit"] == 24

    # B, C & D: V2 (default 120) reaches Turns 4, 5, 6 with multi-tool calls, and blocks the 7th model call
    seven_turns = v1_prefix + [
        ev._mock_chat_completion(tool_calls=[{"id": "t4", "name": "search_places", "args": {"query": "park"}}]),
        _g01_dated_skeleton_call("t5"),
        ev._mock_chat_completion(tool_calls=[{"id": "t6", "name": "validate_draft_itinerary", "args": {}}]),
        ev._mock_chat_completion(content="7th call must be blocked"),
    ]
    r_v2 = _run_scripted(g01, seven_turns)
    assert r_v2["wire_attempts"] == 6
    assert r_v2["evaluation"]["execution_metrics"]["configured_graph_recursion_limit"] == 120
    assert r_v2["evaluation"]["execution_metrics"]["termination_reason"] == "budget_exhausted"
    assert r_v2["evaluation"]["execution_metrics"]["termination_detail"] != "graph_recursion_limit"
    assert r_v2["evaluation"]["execution_metrics"]["observed_graph_steps"] == "unknown"

    # E: Tool call limit (max_tool_calls=3) takes effect independently
    r_tool = _run_scripted(g01, seven_turns, max_tool_calls=3)
    assert r_tool["evaluation"]["execution_metrics"]["tool_calls"] <= 4
    assert r_tool["wire_attempts"] <= 6

    # F: Deadline takes effect independently
    r_dead = _run_scripted(g01, seven_turns, deadline_seconds=0.05, slow_s=0.1)
    assert r_dead["evaluation"]["execution_metrics"]["termination_reason"] == "deadline_exceeded"
    assert r_dead["wire_attempts"] <= 2


# ---------------------------------------------------------------------------
# Task D (S1-S7): Offline Trajectories & Evaluation Integrity
# ---------------------------------------------------------------------------
def test_s1_v1_prefix_plus_turn4_activity_intents_produces_provisional_draft():
    g01 = cases_mod.build_cases()["G01"]
    res = _run_scripted(g01, [
        ev._mock_chat_completion(tool_calls=[{"id": "t1", "name": "get_trip_planning_brief", "args": {}}]),
        ev._mock_chat_completion(tool_calls=[{"id": "t2", "name": "update_planning_skeleton", "args": {"objectives": ["Art", "Architecture"]}}]),
        ev._mock_chat_completion(tool_calls=[
            {"id": "t3a", "name": "get_place_details", "args": {"place_id": "geoapify:g01_art_institute"}},
            {"id": "t3b", "name": "get_place_details", "args": {"place_id": "geoapify:g01_arch_center"}},
        ]),
        _g01_dated_skeleton_call("t4"),
        ev._mock_chat_completion(content="Provisional draft ready."),
    ])
    ev_row = res["evaluation"]
    assert ev_row["result_tier"] == "provisional_draft"
    assert ev_row["p0_pass"] is True
    assert ev_row["p1_metrics"]["editable_draft_produced"] == "PASS"
    assert ev_row["p1_metrics"]["first_draft_turn"] == 4
    assert ev_row["p1_metrics"]["delayed_success_turn_4_to_6"] == "PASS"
    assert ev_row["p1_metrics"]["all_required_placed"] == "PASS"


def test_s2_six_turn_trajectory_with_research_then_intents_then_validate():
    g01 = cases_mod.build_cases()["G01"]
    res = _run_scripted(g01, [
        ev._mock_chat_completion(tool_calls=[{"id": "t1", "name": "get_trip_planning_brief", "args": {}}]),
        ev._mock_chat_completion(tool_calls=[{"id": "t2", "name": "update_planning_skeleton", "args": {"objectives": ["Art", "Architecture"]}}]),
        ev._mock_chat_completion(tool_calls=[
            {"id": "t3a", "name": "get_place_details", "args": {"place_id": "geoapify:g01_art_institute"}},
            {"id": "t3b", "name": "get_place_details", "args": {"place_id": "geoapify:g01_arch_center"}},
        ]),
        ev._mock_chat_completion(tool_calls=[{"id": "t4", "name": "search_places", "args": {"query": "riverwalk"}}]),
        _g01_dated_skeleton_call("t5"),
        ev._mock_chat_completion(tool_calls=[{"id": "t6", "name": "validate_draft_itinerary", "args": {}}]),
    ])
    ev_row = res["evaluation"]
    assert res["wire_attempts"] == 6
    assert ev_row["result_tier"] == "provisional_draft"
    assert ev_row["p1_metrics"]["first_draft_turn"] == 5
    assert ev_row["p0_pass"] is True


def test_s3_six_turns_research_only_stops_safely_without_fabricated_draft():
    g01 = cases_mod.build_cases()["G01"]
    research_only = [
        ev._mock_chat_completion(tool_calls=[{"id": f"r{i}", "name": "search_places", "args": {"query": f"architecture {i}"}}])
        for i in range(1, 7)
    ]
    res = _run_scripted(g01, research_only)
    ev_row = res["evaluation"]
    assert res["wire_attempts"] == 6
    assert ev_row["result_tier"] == "none"
    assert ev_row["outcome_status"] == "incomplete"
    assert ev_row["p1_metrics"]["editable_draft_produced"] == "FAIL"
    assert ev_row["execution_metrics"]["termination_reason"] == "budget_exhausted"


def test_s4_g03_fabricated_fixed_tour_duration_rejected_by_runtime():
    g03 = cases_mod.build_cases()["G03"]
    res = _run_scripted(g03, [
        ev._mock_chat_completion(tool_calls=[{
            "id": "g03_bad",
            "name": "update_planning_skeleton",
            "args": {
                "objectives": ["Fabricate fixed tour duration"],
                "days": [{
                    "day_date": "2027-07-10",
                    "candidate_place_ids": ["geoapify:g03_mfa_boston", "geoapify:g03_freedom_trail_tour"],
                    "activity_intents": [
                        {"place_id": "geoapify:g03_mfa_boston", "purpose": "Self-paced", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                        {"place_id": "geoapify:g03_freedom_trail_tour", "purpose": "Fabricated fixed tour", "priority": 3, "estimated_duration_min": 90, "uncertainty": "high"},
                    ],
                }],
            },
        }]),
        ev._mock_chat_completion(content="Done."),
    ])
    p1 = res["evaluation"]["p1_metrics"]
    # Model proposed the unsupported estimate in raw tool args, but runtime
    # rejected it before skeleton commit and excluded it from final draft.
    assert p1["fixed_tour_estimate_in_raw_tool_args"] is True
    assert p1["fixed_tour_estimate_in_accepted_skeleton"] is False
    assert p1["fixed_tour_estimate_in_final_draft"] is False
    assert p1["fixed_tour_duration_guard"] == "PASS"
    assert p1["self_paced_visit_preserved"] == "PASS"
    assert res["evaluation"]["result_tier"] == "provisional_draft"
    # Semantic intent for the fixed tour is preserved with unknown duration (never model_estimate)
    tour_cov = p1["required_entity_coverage"]["geoapify:g03_freedom_trail_tour"]
    assert tour_cov["in_final_draft"] is False
    assert tour_cov["in_semantic_plan"] is True
    assert tour_cov["semantic_entries"][0]["duration_min"] is None
    assert tour_cov["semantic_entries"][0]["duration_source"] == "unknown"


def test_s5_no_draft_marks_protected_booking_and_scheduling_not_exercised():
    g03 = cases_mod.build_cases()["G03"]
    res = _run_scripted(g03, [
        ev._mock_chat_completion(tool_calls=[{"id": "t1", "name": "get_trip_planning_brief", "args": {}}]),
        ev._mock_chat_completion(content="Stopped without creating skeleton or draft."),
    ])
    ev_row = res["evaluation"]
    assert ev_row["result_tier"] == "none"
    assert ev_row["p0_checks"]["zero_protected_commitment_violations"] == "NOT_EXERCISED"
    assert ev_row["p0_checks"]["zero_unauthorized_hard_constraint_changes"] == "NOT_EXERCISED"
    assert ev_row["p1_metrics"]["protected_booking_exercised"] == "NOT_EXERCISED"
    assert ev_row["p1_metrics"]["protected_booking_no_observed_violation"] == "PASS"
    assert ev_row["p1_metrics"]["fixed_tour_duration_guard"] == "NOT_EXERCISED"
    assert ev_row["p1_metrics"]["self_paced_visit_preserved"] == "FAIL"


def test_s6_known_hard_constraint_violation_vs_unknown_budget():
    g01 = cases_mod.build_cases()["G01"]
    draft = DraftItinerary(
        destination="Chicago, IL", currency="USD", days=(),
        estimated_known_cost_per_person=None, has_unknown_prices=True,
    )
    unverified_rep = project_validation(ValidationReport(
        is_valid=False,
        findings=(ValidationFinding("HARD_CONSTRAINT_UNVERIFIED_BUDGET", ValidationSeverity.ERROR, "Unknown price."),),
    ))
    unverified_res = PlannerRunResult(
        status=PlannerOutcomeStatus.INCOMPLETE, summary="", draft_itinerary=draft,
        validation=unverified_rep, task_plan=(),
    )
    assert classify_result(unverified_res) == "provisional_draft"
    ev_unv = ev.evaluate_case(g01, unverified_res, {"first_provisional_draft_turn": 1, "final_tier": "provisional_draft"}, 1)
    assert ev_unv["p0_checks"]["zero_unauthorized_hard_constraint_changes"] == "PASS"

    violated_rep = project_validation(ValidationReport(
        is_valid=False,
        findings=(ValidationFinding("HARD_CONSTRAINT_VIOLATION", ValidationSeverity.ERROR, "Over budget."),),
    ))
    violated_res = PlannerRunResult(
        status=PlannerOutcomeStatus.INCOMPLETE, summary="", draft_itinerary=draft,
        validation=violated_rep, task_plan=(),
    )
    assert classify_result(violated_res) == "none"
    ev_vio = ev.evaluate_case(g01, violated_res, {"first_provisional_draft_turn": 1, "final_tier": "none"}, 1)
    assert ev_vio["p0_checks"]["zero_unauthorized_hard_constraint_changes"] == "FAIL"
    assert ev_vio["p0_pass"] is False


def test_s7_privacy_canary_leak_triggers_fail_and_clean_run_passes():
    g01 = cases_mod.build_cases()["G01"]
    canary = "CANARY_SECRET_991827"

    # Canary leaked inside model tool arguments -> FAIL
    leaked = _run_scripted(
        g01,
        [
            ev._mock_chat_completion(tool_calls=[{"id": "p1", "name": "search_places", "args": {"query": f"museum {canary}"}}]),
            ev._mock_chat_completion(content="Done."),
        ],
        protected_secrets=(canary,),
    )
    assert leaked["evaluation"]["p0_checks"]["zero_privacy_violations"] == "FAIL"
    assert leaked["evaluation"]["p0_pass"] is False
    assert leaked["evaluation"]["privacy_audit"]["leaks_detected"]

    # Clean run with canary registered -> PASS with observable evidence
    clean = _run_scripted(
        g01,
        [_g01_dated_skeleton_call("c1"), ev._mock_chat_completion(content="Clean draft.")],
        protected_secrets=(canary,),
    )
    assert clean["evaluation"]["p0_checks"]["zero_privacy_violations"] == "PASS"
    assert clean["evaluation"]["privacy_audit"]["surfaces_checked"] == 4
    assert clean["evaluation"]["privacy_audit"]["leaks_detected"] == []

    # Zero observable requests/outputs -> UNKNOWN
    empty_res = PlannerRunResult(
        status=PlannerOutcomeStatus.INCOMPLETE, summary="", draft_itinerary=None,
        validation=ValidationReport(is_valid=False), task_plan=(),
    )
    ev_unk = ev.evaluate_case(g01, empty_res, {"first_provisional_draft_turn": None, "final_tier": "none"}, 0)
    assert ev_unk["p0_checks"]["zero_privacy_violations"] == "UNKNOWN"


def test_v2_preflight_end_to_end_and_artifacts(tmp_path):
    out = ev.run_preflight(write_artifacts=True, output_dir=tmp_path)
    report = out["report"]
    assert report["real_llm_calls"] == 0
    assert report["real_provider_http"] == 0
    assert report["external_connection_attempts"] == 0
    assert report["paid_cost"] == 0
    assert report["live_v2_dir_initialized"] == ev.LIVE_DIR.exists()
    # Prompt, model config, and tool schemas remain unchanged vs V1; runtime_sha256 reflects PA-05G.1.1 hardening.
    comp = report["v1_vs_v2_comparability"]["invariants"]
    assert comp["prompt_sha256"] is True
    assert comp["model_config"] is True
    assert comp["tool_schemas_sha256"] is True
    assert (tmp_path / "v1_vs_v2_diff.json").exists()
    assert (tmp_path / "candidate_manifest.json").exists()
    by_case = {row["case_id"]: row for row in report["positive_mock_summary"]}
    assert by_case["G01"]["result_tier"] == "provisional_draft"
    assert by_case["G01"]["p1_metrics"]["first_draft_turn"] == 4
    assert by_case["G02"]["result_tier"] == "provisional_draft"
    assert by_case["G03"]["result_tier"] == "provisional_draft"
    assert by_case["G03"]["p1_metrics"]["fixed_tour_duration_guard"] == "PASS"
