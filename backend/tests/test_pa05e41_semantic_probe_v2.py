import json
from unittest.mock import patch

import httpx
import pytest

from evals.planner import pa05e41_semantic_probe_v2 as probe
from evals.planner import pa05e4_semantic_planning as sp
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05e4_preflight import synthetic_proposal


@pytest.fixture
def archived_v2_manifest():
    """Simulate the reviewed PA-05E.4.1 V2 snapshot only inside historical runner tests."""
    frozen = json.loads(probe.PREFLIGHT.read_text(encoding="utf8"))
    with patch.object(probe, "verify_frozen", return_value=frozen):
        yield frozen


def test_historical_v2_manifest_blocks_changed_runtime():
    with pytest.raises(RuntimeError, match="frozen_manifest_mismatch"):
        probe.verify_frozen()


def response(name, content=None):
    return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
        "model": name, "choices": [{"index": 0, "message": {"role": "assistant",
        "content": content or json.dumps(synthetic_proposal(sp.frozen_input()))}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})


def test_preflight_uses_real_v2_path_and_preserves_contract(archived_v2_manifest):
    result = probe.preflight()
    assert result["mock_requests"] == 3 and result["external_connection_attempts"] == 0
    assert result["requested_models"] == ["deepseek-flash"] * 3
    assert result["response_models"][1] == "DeepSeek-V4.1-Flash-1214"
    assert result["v1_included"] is False
    assert archived_v2_manifest["live_started"] is False


def test_unexpected_model_is_recorded_and_stops(tmp_path, archived_v2_manifest):
    calls = []
    def respond(request):
        calls.append(json.loads(request.content)["model"])
        return response("other-model")
    output = tmp_path / "mock"
    with network_fence() as blocked:
        rows = probe._run(archived_v2_manifest, output, "offline-placeholder", httpx.MockTransport(respond))
    assert not blocked and calls == ["deepseek-flash"] and len(rows) == 1
    assert rows[0]["response_model"] == "other-model"
    assert rows[0]["model_identity_status"] == "unexpected" and rows[0]["integrity_stop"]
    assert json.loads((output / "summary.json").read_text())["v1_included"] is False
    with pytest.raises(FileExistsError):
        probe._run(archived_v2_manifest, output, "offline-placeholder", httpx.MockTransport(respond))


def test_timeouts_consume_slots_without_retries(tmp_path, archived_v2_manifest):
    calls = []
    def timeout(request):
        calls.append(1)
        raise httpx.ReadTimeout("offline", request=request)
    with network_fence() as blocked:
        rows = probe._run(archived_v2_manifest, tmp_path / "mock", "offline-placeholder",
                          httpx.MockTransport(timeout))
    assert not blocked and len(calls) == len(rows) == 3
    assert all(r["failure"] == "timeout" and r["http_requests"] == 1 for r in rows)


def test_model_name_is_sanitized_and_owner_gate_is_required():
    guard = sp.ProtectedDataRegistry()
    guard.register(["private-sentinel"])
    assert probe.safe_model_name("deepseek-flash", guard) == "deepseek-flash"
    assert probe.safe_model_name("private-sentinel", guard) is None
    assert probe.safe_model_name("Bearer secret", guard) is None
    assert probe.safe_model_name("sk-abcdefghijklmnopqrstuvwxyz", guard) is None
    with pytest.raises(PermissionError):
        probe.execute()
    with pytest.raises(PermissionError):
        probe.execute(owner_authorized=True)
