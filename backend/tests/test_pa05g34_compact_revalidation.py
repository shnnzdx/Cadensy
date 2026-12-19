"""Offline tests for the G.3.4 one-shot entry point. No live transports."""
import json
from pathlib import Path

import httpx
import pytest

from evals.planner import pa05g3_eval as shared, pa05g34_eval as experiment
from evals.planner.pa05e21_graph import network_fence


def configure_dummy(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-offline-g34-dummy")
    monkeypatch.setenv("GEOAPIFY_API_KEY0", "geo-offline-g34-places")
    monkeypatch.setenv("GEOAPIFY_API_KEY1", "geo-offline-g34-routing")


def test_frozen_configuration_matches_historical_experiment():
    old = json.loads((shared.PREFLIGHT_DIR / "frozen_manifest.json").read_text(encoding="utf8"))
    new = experiment.build_manifest()
    for key in ("execution_order", "model_config", "runtime_options", "live_budget",
                "pricing_reference", "case_fingerprints_sha256"):
        assert new[key] == old[key]
    experiment.verify_manifest(new)
    for key in ("runtime_source_sha256", "evaluation_source_sha256", "target_live_dir",
                "config_digest_sha256", "phase"):
        with pytest.raises(RuntimeError, match=key):
            experiment.verify_manifest({**new, key: "changed"})


def test_authorized_runner_offline_success_and_marker(tmp_path, monkeypatch):
    configure_dummy(monkeypatch)
    manifest = tmp_path / "frozen_manifest.json"
    manifest.write_text(json.dumps(experiment.build_manifest()), encoding="utf8")
    target = tmp_path / experiment.LIVE_DIR.name
    factories = dict(
        provider_transport_factory=lambda s: shared.make_geoapify_mock_transport(s, expected_api_key=""),
        model_transport_factory=shared.make_dynamic_deepseek_mock_transport,
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    with pytest.raises(RuntimeError, match="Missing live credentials"):
        experiment.execute_live_g34(owner_authorized=True, output_dir=target, manifest_path=manifest, **factories)
    assert not target.exists()
    configure_dummy(monkeypatch)
    with network_fence() as blocked:
        result = experiment.execute_live_g34(
            owner_authorized=True, output_dir=target, manifest_path=manifest, **factories)
    assert not blocked and result["stop_reason"] is None
    assert list(result["cases"]) == list(shared.EXECUTION_ORDER)
    assert result["phase"] == experiment.PHASE
    for case in result["cases"].values():
        assert case["user_visible_itinerary"]
        assert case["privacy_audit"]["total_violations"] == 0
        assert case["routes"]["verified_route_legs"] > 0
        assert case["model_usage"]["turns"][0]["contract_diagnostics"][0]["schema_status"] == "valid"
    assert result["cases"]["G31-A"]["required_anchors_preserved"]
    for name in ("frozen_manifest.json", "live_started.json", "summary.json", "itineraries.md"):
        raw = (target / name).read_text(encoding="utf8")
        assert "offline-g34" not in raw
    assert json.loads((target / "live_started.json").read_text())["phase"] == experiment.PHASE
    assert experiment.LIVE_DIR != shared.LIVE_DIR
    with pytest.raises(FileExistsError):
        experiment.execute_live_g34(owner_authorized=True, output_dir=target, manifest_path=manifest, **factories)


def test_invalid_json_diagnostics_survive_evidence(tmp_path, monkeypatch):
    configure_dummy(monkeypatch)
    manifest = tmp_path / "frozen_manifest.json"
    manifest.write_text(json.dumps(experiment.build_manifest()), encoding="utf8")
    def model_factory(scenario):
        good = shared.make_dynamic_deepseek_mock_transport(scenario)
        count = 0
        async def handler(request):
            nonlocal count
            count += 1
            if count == 1:
                return httpx.Response(200, json={
                    "model": "deepseek-flash",
                    "choices": [{"finish_reason": "length", "message": {"role": "assistant", "content": None,
                        "tool_calls": [{"id": "broken", "type": "function", "function": {
                            "name": "update_planning_skeleton", "arguments": '{"days":['}}]}}],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 2048}})
            return await good.handle_async_request(request)
        return httpx.MockTransport(handler)
    with network_fence() as blocked:
        result = experiment.execute_live_g34(
            owner_authorized=True, output_dir=tmp_path / experiment.LIVE_DIR.name, manifest_path=manifest,
            provider_transport_factory=shared.make_geoapify_mock_transport, model_transport_factory=model_factory)
    assert not blocked
    case = result["cases"]["G31-A"]
    assert case["invalid_tool_diagnostics"][0]["parse_category"] == "likely_truncation"
    assert case["model_usage"]["turns"][0]["contract_diagnostics"][0]["parse_status"] == "likely_truncation"
    saved = json.loads((tmp_path / experiment.LIVE_DIR.name / "summary.json").read_text())
    assert saved["cases"]["G31-A"]["invalid_tool_diagnostics"] == case["invalid_tool_diagnostics"]
