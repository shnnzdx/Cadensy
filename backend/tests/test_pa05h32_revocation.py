"""Revocation at actual offline HTTP boundaries during a product run."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest

from app.agents.planner_agent.capabilities import CadensyPlaceCacheReader, SqlAlchemyTripFactsReader
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.runtime import build_deepseek_chat_model
from app.domain.plans import planner_integration as integration
from app.db.models import Plan
from app.jobs.planning_generation import execute_claim
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_eval import _mock_chat_completion
from evals.planner.pa05g3_eval import build_g31_scenarios, make_geoapify_mock_transport
from tests.test_pa04c_generation_lifecycle import claim, enqueue
from tests.test_pa05h32_preference_projection import _custom, _trip_and_members
from tests.test_planner_pa04b_integration import product


@pytest.mark.parametrize("boundary", ["model", "provider"])
def test_revocation_stops_subsequent_http_and_publication(product, monkeypatch, boundary):
    scenario = _trip_and_members(product, [_custom("RevocableTopicCanary", True)], [])
    factory, client, headers, trip, _ = scenario
    sent, revoked = Event(), Event()
    calls = []
    fixture = make_geoapify_mock_transport(build_g31_scenarios()["G31-A"])

    def record(kind, request):
        calls.append((kind, revoked.is_set(), str(request.url), request.content))
        if kind == boundary and not sent.is_set():
            sent.set()
            assert revoked.wait(15), "revocation did not complete"

    def model(request):
        record("model", request)
        return _mock_chat_completion(tool_calls=[{"id": "brief", "name": "get_trip_planning_brief", "args": {}}])

    def provider(request):
        record("provider", request)
        return fixture.handle_request(request)

    sync_model = httpx.Client(transport=httpx.MockTransport(model))
    async_model = httpx.AsyncClient(transport=httpx.MockTransport(model))
    provider_transport = httpx.MockTransport(provider)

    def compose(f):
        return dict(model=build_deepseek_chat_model(api_key="fixture", http_client=sync_model,
                http_async_client=async_model), trip_reader=SqlAlchemyTripFactsReader(f),
            place_reader=CadensyPlaceCacheReader(f),
            geo_provider=GeoapifyPlacesAdapter(api_key="fixture", transport=provider_transport,
                async_transport=provider_transport),
            routing_provider=GeoapifyRoutingAdapter(api_key="fixture", transport=provider_transport,
                async_transport=provider_transport), **integration.product_planner_options())

    monkeypatch.setattr(integration, "compose_next", compose)
    with network_fence() as blocked, ThreadPoolExecutor(max_workers=1) as pool:
        run = enqueue(scenario, "h32-revocation-run")
        future = pool.submit(execute_claim, factory, claim(factory), "worker-one", Event())
        try:
            assert sent.wait(20), boundary
            response = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=headers, json={
                "currency": "USD", "interest_selections": [_custom("RevocableTopicCanary", False)],
                "hard_constraints_confirmation": "none"})
            assert response.status_code == 200, response.text
        finally:
            revoked.set()
        future.result(timeout=30)
    sync_model.close()
    asyncio.run(async_model.aclose())
    assert not blocked
    assert any(kind == boundary for kind, *_ in calls)
    assert not any(after for _, after, *_ in calls), [(k, a) for k, a, *_ in calls]
    if boundary == "model":
        assert any(b"RevocableTopicCanary" in body for kind, _, _, body in calls if kind == "model")
    else:
        # Geocoding and places may be separate HTTP requests in one adapter call.
        assert sum(kind == "provider" for kind, *_ in calls) == 1
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
    assert status["state"] == "failed" and status["safe_reason_code"] == "STALE_INPUT", status
    with factory() as db:
        assert db.get(Plan, trip["plan_id"]).planning_publication is None
