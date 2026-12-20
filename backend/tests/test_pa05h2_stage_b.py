import asyncio
import json
import sys

import httpx
import pytest

from app.domain.plans import planner_integration as product
from evals.planner.pa05h2_stage_a import Ledger, Rejected
from evals.planner.pa05h2_stage_b import install, ledger_summary, real_pools


def test_gated_clients_share_ledger_and_close_per_generation(tmp_path, monkeypatch):
    registry = tmp_path / "trips.json"
    registry.write_text(json.dumps({"1": "Chicago", "2": "Lisbon", "3": "Paris"}))
    ledger = Ledger()
    dispatched, closed = [], []

    class SyncMock(httpx.MockTransport):
        def close(self):
            closed.append("sync")

    class AsyncMock(httpx.MockTransport):
        async def aclose(self):
            closed.append("async")

    def reply(request):
        dispatched.append(request.url.path)
        return httpx.Response(200, json={})

    async def execute():
        from evals.planner.pa05h2_stage_b import RUN
        wire = RUN.get()
        # Provider clients close their borrowed gates without closing the pools.
        async with httpx.AsyncClient(transport=wire.async_gate) as client:
            await client.post("https://api.deepseek.com/v1/tools/search")
        await wire.async_client.post("https://api.deepseek.com/v1/tools/fetch")

    def generate(factory, trip):
        from evals.planner.pa05h2_stage_b import RUN
        wire = RUN.get()
        with httpx.Client(transport=wire.sync_gate) as client:
            client.get("https://api.geoapify.com/v1/geocode/search")
            with pytest.raises(Rejected):
                client.get("https://example.com/")
        asyncio.run(product._execute())

    monkeypatch.setattr(product, "_execute", execute)
    monkeypatch.setattr(product, "generate_next", generate)
    with install(ledger, registry, lambda: (SyncMock(reply), AsyncMock(reply))):
        with pytest.raises(Rejected):
            product.generate_next(None, "2")
        for trip in ("1", "2", "3"):
            product.generate_next(None, trip)
        with pytest.raises(Rejected):
            product.generate_next(None, "1")
    assert len(dispatched) == 9
    assert closed == ["async", "sync"] * 3
    summary = ledger_summary(ledger)
    assert summary["attempts"]["Paris"] == {"geocoding": 1, "search": 1, "fetch": 1}
    assert summary["blocked"] == {"endpoint": 3}


def test_real_pools_are_non_retrying_http_transports():
    sync, asynchronous = real_pools()
    assert isinstance(sync, httpx.HTTPTransport)
    assert isinstance(asynchronous, httpx.AsyncHTTPTransport)
    sync.close()
    asyncio.run(asynchronous.aclose())


def test_marker_requires_matching_manifest_and_is_one_time(tmp_path, monkeypatch):
    from evals import pa05h2_stage_b_entry as entry
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"authorization": "FROZEN_PENDING_OWNER_AUTHORIZATION"}))
    monkeypatch.setattr(entry, "MANIFEST", manifest)
    monkeypatch.setattr(entry, "EVIDENCE", tmp_path)
    monkeypatch.setattr(entry, "MARKER", tmp_path / ".live-started")
    monkeypatch.setenv("PGPASSWORD", "synthetic")
    monkeypatch.setattr(sys, "argv", ["entry", "--consume-marker", "wrong", "--database-port", "15432"])
    with pytest.raises(ValueError):
        entry.main()
    assert not entry.MARKER.exists()
    # Verify the one-time path in a temporary directory without launching anything.
    monkeypatch.setattr(entry, "verify_manifest", lambda value: "approved" if value == "approved" else None)
    monkeypatch.setattr(sys, "argv", ["entry", "--consume-marker", "approved", "--database-port", "15432"])
    assert entry.main() == 0
    assert entry.MARKER.read_text().strip() == "approved"
    with pytest.raises(FileExistsError):
        entry.main()
