import asyncio
import socket

from evals.planner.pa05_h01_diagnosis import diagnose_h01


def test_h01_frozen_fare_does_not_reach_runtime_budget(monkeypatch):
    connect = socket.socket.connect

    def guarded(sock, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)
        raise AssertionError("External calls forbidden")

    monkeypatch.setattr(socket.socket, "connect", guarded)
    result = asyncio.run(diagnose_h01())
    assert result["frozen_routes"][0]["fixture_cost"] == 240
    assert result["route_evidence"][0]["duration_sec"] == 1200
    assert not result["planned_legs"][0]["has_estimated_cost"]
    assert any(item["scope"] == "ground_transport" and item["kind"] == "unknown"
               for item in result["cost_aggregations"][-1]["items"])
    assert any(c["kind"] == "budget_ceiling" and c["status"] == "insufficient_data"
               for c in result["internal_validation"][0]["constraints"])
    assert "REQUIRED_CONSTRAINT_REVIEW" in result["shared_finding_codes"]
    assert result["independent_hard_constraints"][0]["status"] == "satisfied"
    assert not result["independent_full_success"]
