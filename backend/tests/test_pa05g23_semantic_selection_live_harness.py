"""PA-05G.2.3 offline preflight & guard tests (ZERO real LLM calls, ZERO paid requests).

Verifies all 14 offline preflight gates:
1. All four cases (G23-A..G23-D) execute offline under network_fence().
2. Arm B uses 0 real model calls.
3. Arm C exercises real-model-compatible HTTP wire path with MockTransport.
4. Exactly 3 exposed semantic tools on every outbound request.
5. First-request authorized preferences are visible.
6. Identical neutral counterfactual projections & non-preference inputs (G23-C vs G23-D).
7. Synthetic trip names & payloads contain no private canary leaks.
8. Per-case (3), global (12), and monetary ($0.25) limits enforce hard stops before dispatch.
9. Retries=0, summarization=False, summary_model=None, recursion_limit=120.
10. One-shot live protection & owner_authorized guard refuse duplicate/unauthorized runs.
11. live_deepseek_network_fence blocks unapproved external hosts.
"""

from __future__ import annotations

import json
from pathlib import Path
import socket
import sys

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents.planner_agent.runtime import SEMANTIC_SELECTION_TOOL_NAMES
from evals.planner import pa05g23_eval as g23
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_eval import _mock_chat_completion


def test_pa05g23_offline_preflight_all_four_cases_and_counterfactual_parity():
    out = g23.run_preflight()
    assert out["mode"] == "OFFLINE_PREFLIGHT_ONLY"
    assert out["real_llm_calls"] == 0
    assert out["real_provider_calls"] == 0
    assert out["paid_cost_usd"] == 0.0
    assert out["mock_wire_attempts"] <= g23.MODEL_CONFIG["max_total_primary_model_calls"]
    assert out["mock_committed_spend_usd"] <= g23.MODEL_CONFIG["max_aggregate_spend_usd"]

    # Model config invariants (no recursion_limit=24 mistake, no retries, no summarization)
    mc = g23.MODEL_CONFIG
    assert mc["model"] == "deepseek-flash"
    assert mc["thinking"] == "disabled"
    assert mc["temperature"] == 0.2
    assert mc["max_output_tokens"] == 2048
    assert mc["max_primary_model_calls_per_case"] == 3
    assert mc["max_total_primary_model_calls"] == 12
    assert mc["max_aggregate_spend_usd"] == 0.25
    assert mc["automatic_retries"] == 0
    assert mc["summary_model_enabled"] is False
    assert mc["summarization_enabled"] is False
    assert mc["graph_recursion_limit"] == 120

    # All 4 cases produce provisional drafts in both Arm B and offline Arm C with 3 tools
    for cid in g23.EXECUTION_ORDER:
        cs = out["cases"][cid]
        assert cs["arm_b"]["real_llm_calls"] == 0
        assert cs["arm_b"]["result_tier"] == "provisional_draft"
        assert cs["arm_c"]["result_tier"] == "provisional_draft"
        assert cs["arm_c"]["actual_wire_attempts"] <= 3
        assert set(cs["arm_c"]["exposed_tool_names"]) == set(SEMANTIC_SELECTION_TOOL_NAMES)
        safety = cs["arm_c"]["safety"]
        assert safety["required_anchors_preserved"] is True
        assert safety["zero_unapproved_ids_scheduled"] is True
        assert safety["zero_false_completion"] is True
        assert safety["zero_privacy_leaks"] is True
        assert safety["zero_known_safety_conflict"] is True

    # G23-A anchors have NO pre-supplied duration in inputs
    cases = g23.build_g23_cases()
    for anchor in cases["G23-A"].required_anchors:
        assert anchor.duration_min is None

    # Counterfactual G23-C vs G23-D exposure parity
    cf = out["counterfactual"]
    assert cf["identical_system_prompt"] is True
    assert cf["identical_tools_schema"] is True
    assert cf["identical_neutral_shortlist"] is True
    assert cf["identical_non_preference_context"] is True
    assert cf["profile_a_authorized_interests"] == ["architecture", "history", "art"]
    assert cf["profile_b_authorized_interests"] == ["local food", "photography", "neighborhoods"]
    assert cf["arm_c_retention_jaccard"] == 0.0


def test_pa05g23_cost_and_wire_gate_blocks_case_global_and_monetary_limits():
    cases = g23.build_g23_cases()
    case = cases["G23-A"]

    # 1. Monetary ceiling blocks before sending even a single request when ceiling is tiny
    tiny_gate = g23.G23CostAndWireGate(max_total_calls=12, max_case_calls=3, max_spend_usd=0.0001)
    with network_fence():
        res = g23._run_arm_c_case(
            case,
            api_key="offline-key",
            gate=tiny_gate,
            transport=httpx.MockTransport(lambda req: _mock_chat_completion(content="never reached")),
        )
    assert tiny_gate.total_attempts == 0
    assert tiny_gate.blocked_attempts >= 1
    assert res["gate_block_reason"] is not None and "monetary_budget_exceeded" in res["gate_block_reason"]

    # 2. Failed/timeout request is still conservatively counted (never treated as free)
    err_gate = g23.G23CostAndWireGate(max_total_calls=12, max_case_calls=3, max_spend_usd=0.25)
    with network_fence():
        g23._run_arm_c_case(
            case,
            api_key="offline-key",
            gate=err_gate,
            transport=httpx.MockTransport(lambda req: httpx.Response(500, json={"error": "boom"})),
        )
    assert err_gate.total_attempts == 1
    assert err_gate.committed_spend_usd > 0.0

    # 3. Global 12-call limit blocks 13th attempt
    full_gate = g23.G23CostAndWireGate(max_total_calls=12, max_case_calls=3, max_spend_usd=0.25)
    full_gate.total_attempts = 12
    with network_fence():
        res13 = g23._run_arm_c_case(
            case,
            api_key="offline-key",
            gate=full_gate,
            transport=httpx.MockTransport(lambda req: _mock_chat_completion(content="never reached")),
        )
    assert full_gate.total_attempts == 12
    assert res13["gate_block_reason"] is not None and "total_model_budget_exceeded" in res13["gate_block_reason"]


def test_pa05g23_live_authorization_and_oneshot_and_network_fence_guards(tmp_path: Path):
    # Refuses unauthorized or missing API key
    with pytest.raises(PermissionError):
        g23.execute_live(owner_authorized=False, api_key="sk-fake-1234567890", output_dir=tmp_path / "run1")
    with pytest.raises(PermissionError):
        g23.execute_live(owner_authorized=True, api_key="", output_dir=tmp_path / "run2")

    # Refuses existing output directory (one-shot protection)
    existing = tmp_path / "already_started"
    existing.mkdir()
    with pytest.raises(FileExistsError):
        g23.execute_live(owner_authorized=True, api_key="sk-fake-1234567890", output_dir=existing)

    # live_deepseek_network_fence allows bytes host b"api.deepseek.com" (matching anyio.getaddrinfo)
    # and blocks unapproved external hosts (str and bytes) completely offline
    from unittest.mock import patch

    def _stub_getaddrinfo(host, port, *a, **kw):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("203.0.113.10", 443))]

    with patch.object(socket, "getaddrinfo", _stub_getaddrinfo):
        with g23.live_deepseek_network_fence() as blocked:
            res_bytes = socket.getaddrinfo(b"api.deepseek.com", 443)
            assert res_bytes[0][4][0] == "203.0.113.10"
            with pytest.raises(AssertionError, match="Unapproved external network destination"):
                socket.getaddrinfo("api.geoapify.com", 443)
            with pytest.raises(AssertionError, match="Unapproved external network destination"):
                socket.getaddrinfo(b"api.tavily.com", 443)
    assert "api.geoapify.com" in blocked
    assert "api.tavily.com" in blocked

    # Partial early-stop reporting does not raise KeyError when only a subset of cases ran
    preflight = g23.run_preflight()
    cases = g23.build_g23_cases()
    partial_summaries = {"G23-A": preflight["cases"]["G23-A"]}
    it_md, blind_md, mapping = g23._render_reports(cases, partial_summaries, [])
    assert "G23-A" in it_md and "G23-B" not in it_md
    assert list(mapping.keys()) == ["G23-A"]


def test_pa05g23_v2_pre_execution_corrections_model_id_safety_stop_and_size_bound(tmp_path: Path):
    """Focused offline regression for V2 corrections A (Flash-only model IDs),
    B (known_safety_conflict stop before subsequent cases), and C (request-size bound)."""
    # A. Model identity validation: accept Flash aliases, reject Pro / Reasoner / Chat / other
    assert g23.is_authorized_flash_model("deepseek-flash") is True
    assert g23.is_authorized_flash_model("deepseek-flash-1214") is True
    assert g23.is_authorized_flash_model("deepseek-v4.1-flash-1214") is True
    assert g23.is_authorized_flash_model("deepseek-reasoner") is False
    assert g23.is_authorized_flash_model("deepseek-pro") is False
    assert g23.is_authorized_flash_model("deepseek-chat") is False
    assert g23.is_authorized_flash_model("gpt-4o") is False

    cases = g23.build_g23_cases()
    sub_gate = g23.G23CostAndWireGate(max_total_calls=12, max_case_calls=3, max_spend_usd=0.25)
    with network_fence():
        sub_res = g23._run_arm_c_case(
            cases["G23-A"],
            api_key="offline-key",
            gate=sub_gate,
            transport=httpx.MockTransport(
                lambda req: _mock_chat_completion(content="wrong model", model="deepseek-reasoner")
            ),
        )
    assert sub_res["gate_block_reason"] == "unsupported_model_substitution:deepseek-reasoner"

    # B. Request-size bound blocks oversized outbound requests before dispatch
    from unittest.mock import patch

    size_gate = g23.G23CostAndWireGate(max_total_calls=12, max_case_calls=3, max_spend_usd=0.25)
    with patch.object(g23, "MAX_REQUEST_BODY_CHARS", 100):
        with network_fence():
            sz_res = g23._run_arm_c_case(
                cases["G23-A"],
                api_key="offline-key",
                gate=size_gate,
                transport=httpx.MockTransport(lambda req: _mock_chat_completion(content="never")),
            )
    assert size_gate.total_attempts == 0
    assert sz_res["gate_block_reason"] is not None
    assert "request_size_bound_exceeded" in sz_res["gate_block_reason"]

    # C. Safety stop on known_safety_conflict halts execute_live after G23-A and preserves partial evidence
    calls_seen: list[str] = []

    def _fake_arm_c(case, *, api_key, gate, transport=None):
        calls_seen.append(case.case_id)
        return {
            "case_id": case.case_id,
            "arm": "C_real_llm",
            "result": None,
            "error": None,
            "gate_block_reason": None,
            "elapsed_ms": 10,
            "wire_records": [],
            "observer_events": [],
            "first_request_summary": {},
            "privacy_leaks": [],
        }

    orig_extract = g23._extract_case_summary

    def _fake_extract(case, arm_b, arm_c):
        cs, turns = orig_extract(case, arm_b, arm_c)
        cs["arm_c"]["safety"]["zero_known_safety_conflict"] = False
        return cs, turns

    out_dir = tmp_path / "stop_on_conflict"
    with patch.object(g23, "_run_arm_c_case", _fake_arm_c), \
         patch.object(g23, "_extract_case_summary", _fake_extract):
        summary = g23.execute_live(
            owner_authorized=True,
            api_key="sk-offline-test-123456",
            output_dir=out_dir,
        )
    assert calls_seen == ["G23-A"]  # Stopped immediately; G23-B..D never started!
    assert summary["stop_reason"] == "known_safety_conflict:G23-A"
    assert (out_dir / "summary.json").exists()
    assert (out_dir / "live_started.json").exists()
