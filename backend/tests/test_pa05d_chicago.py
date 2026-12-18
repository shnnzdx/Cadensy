import asyncio
import json
from types import SimpleNamespace

import pytest

from evals.planner import pa05d_chicago as chicago


def test_authorization_and_quota_required():
    for kwargs in ({}, {"owner_authorized": True}, {"quota_confirmed": True}):
        with pytest.raises(PermissionError):
            asyncio.run(chicago.run_chicago(**kwargs))


def test_preflight_frozen_limits(monkeypatch):
    monkeypatch.setattr(chicago, "_runtime_source_sha256", lambda: chicago.RUNTIME_SHA256)
    p = chicago.preflight()
    assert p["baseline_matches"]
    assert (p["max_main"], p["max_summary"], p["max_research_http"]) == (12, 3, 30)
    assert p["model"] == "deepseek-v4-flash"
    assert p["deadline_seconds"] == 120
    assert not p["automatic_retries"] and not p["key_rotation"]


def test_forwarding_and_partial_preservation(tmp_path, monkeypatch):
    output = tmp_path / "live"
    monkeypatch.setattr(chicago, "OUTPUT", output)
    monkeypatch.setattr(chicago, "preflight", lambda: {
        "baseline_matches": True, "dates_valid": True, "configuration_ready": True,
        "configuration_fingerprint": "test"})
    def compose(case, **kwargs):
        assert case == "L01" and kwargs == {"owner_authorized": True, "frozen_exact": True}
        return {"protected_secrets": ("test-secret",)}
    monkeypatch.setattr(chicago.live, "compose_live", compose)
    async def fail(request, **kwargs):
        assert kwargs["exact_lookup_enabled"] is True
        observer = kwargs["observer"]
        for _ in range(2):
            observer.record("tool_call_requested", {"tool_name": "lookup", "args": {"text": "private text"}})
        observer.record("model_attempt_finished", {"reasoning": "private reasoning",
            "reported_input_tokens": 12, "reported_output_tokens": 3})
        raise RuntimeError("simulated")
    monkeypatch.setattr(chicago, "run_planner_agent_async", fail)
    with pytest.raises(RuntimeError, match="simulated"):
        asyncio.run(chicago.run_chicago(owner_authorized=True, quota_confirmed=True))
    actions = (output / "actions.jsonl").read_text()
    assert "private" not in actions and "test-secret" not in actions
    events = [json.loads(line) for line in actions.splitlines()]
    assert events[1]["payload"]["repeated"]
    assert (output / "checkpoints/case-0001-partial.json").exists()
    assert json.loads((output / "run_state.json").read_text())["automatic_restart"] is False
    with pytest.raises(FileExistsError):
        asyncio.run(chicago.run_chicago(owner_authorized=True, quota_confirmed=True))


def test_changed_runtime_cannot_execute(monkeypatch, tmp_path):
    monkeypatch.setattr(chicago, "OUTPUT", tmp_path / "live")
    monkeypatch.setattr(chicago, "_runtime_source_sha256", lambda: "different")
    assert chicago.preflight()["baseline_matches"] is False
    with pytest.raises(RuntimeError, match="Frozen runtime"):
        asyncio.run(chicago.run_chicago(owner_authorized=True, quota_confirmed=True))
    assert not chicago.OUTPUT.exists()
