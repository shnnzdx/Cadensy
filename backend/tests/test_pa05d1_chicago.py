import asyncio
import json
from datetime import datetime, timezone

import pytest

from evals.planner import pa05d1_chicago as retest
from evals.planner.pa05d1_offline import fixture
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics


def test_frozen_preflight(monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 18, tzinfo=timezone.utc)

    monkeypatch.setattr(retest.previous, "datetime", FixedDatetime, raising=False)
    monkeypatch.setattr(retest, "_runtime_source_sha256", lambda: retest.RUNTIME_SHA256)
    p = retest.preflight()
    assert p["baseline_matches"] and p["dates_valid"]
    assert (p["max_main"], p["max_summary"], p["max_research_http"]) == (12, 3, 30)
    assert p["planning_reliability_enabled"] and p["exact_lookup_enabled"]


def test_changed_runtime_cannot_execute(monkeypatch, tmp_path):
    monkeypatch.setattr(retest, "OUTPUT", tmp_path / "live")
    monkeypatch.setattr(retest, "_runtime_source_sha256", lambda: "different")
    assert retest.preflight()["baseline_matches"] is False
    with pytest.raises(RuntimeError, match="Frozen runtime"):
        asyncio.run(retest.run_chicago(owner_authorized=True))
    assert not retest.OUTPUT.exists()


def test_authorization_required():
    with pytest.raises(PermissionError):
        asyncio.run(retest.run_chicago())


def test_nested_http_collector_preserves_actual_requests():
    with capture_http_diagnostics() as events:
        result = fixture(driver=lambda *a: None)
    assert len(events) == result["http_requests"] == 2
    assert any(e["kind"] == "provider_http" and e["requests"] == 2
               for e in result["metrics"].reliability_diagnostics)


def test_single_attempt_and_partial_preservation(monkeypatch, tmp_path):
    output = tmp_path / "live"
    monkeypatch.setattr(retest, "OUTPUT", output)
    monkeypatch.setattr(retest, "preflight", lambda: {"baseline_matches": True,
        "dates_valid": True, "configuration_ready": True, "output_exists": output.exists()})
    monkeypatch.setattr(retest.live, "compose_live", lambda *a, **kw:
        {"protected_secrets": (), "_geoapify_failover_counts": {}})
    calls = []
    async def fail(request, **kwargs):
        calls.append((kwargs["exact_lookup_enabled"], kwargs["planning_reliability_enabled"]))
        raise RuntimeError("synthetic failure")
    monkeypatch.setattr(retest, "run_planner_agent_async", fail)
    with pytest.raises(RuntimeError, match="synthetic failure"):
        asyncio.run(retest.run_chicago(owner_authorized=True))
    assert calls == [(True, True)]
    assert json.loads((output / "run_state.json").read_text())["automatic_restart"] is False
    with pytest.raises(FileExistsError):
        asyncio.run(retest.run_chicago(owner_authorized=True))
    assert len(calls) == 1
