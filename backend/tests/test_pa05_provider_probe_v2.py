import asyncio
import json
import socket

import httpx
import pytest

from app.agents.planner_agent.goal_visibility import model_visible_goal
from app.agents.planner_agent.http_diagnostics import (
    DiagnosticAsyncClient, DiagnosticClient, capture_http_diagnostics,
)
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError
from evals.planner.live_baseline import LIVE_CASES, live_request
from evals.planner.pa05_provider_probe_v2 import execute_probe, match_entity


@pytest.mark.parametrize("error", [httpx.ConnectTimeout, httpx.ReadTimeout,
                                   httpx.WriteTimeout, httpx.PoolTimeout])
@pytest.mark.parametrize("asynchronous", [False, True])
def test_timeout_diagnostics_are_structural_and_sanitized(error, asynchronous):
    def fail(request):
        raise error("private exception text", request=request)

    url = "https://api.geoapify.com/v2/places"
    params = {"name": "private query", "categories": "tourism.sights,building",
              "filter": "circle:-87,41,500", "apiKey": "secret-token"}
    transport = httpx.MockTransport(fail)

    async def run():
        async with DiagnosticAsyncClient(transport=transport, timeout=12) as client:
            with pytest.raises(error):
                await client.get(url, params=params)

    with capture_http_diagnostics() as events:
        if asynchronous:
            asyncio.run(run())
        else:
            with DiagnosticClient(transport=transport, timeout=12) as client:
                with pytest.raises(error):
                    client.get(url, params=params)
    event = events[0]
    assert event["exception_type"] == error.__name__
    assert event["outcome"] == "timeout"
    assert event["request_shape"] == {"query_in_url": True, "category_count": 2,
        "spatial_filter": "circle", "radius_m": 500,
        "timeout_seconds": dict.fromkeys(("connect", "read", "write", "pool"), 12)}
    assert all(secret not in json.dumps(events) for secret in
               ("private query", "secret-token", "private exception text", "api.geoapify.com"))


def test_only_authorized_public_fact_templates_bypass_interest_collision():
    request = live_request("L01")
    brief = LIVE_CASES[0].brief()
    registry = ProtectedDataRegistry()
    registry.register(("private-probe-sentinel", request.trip_id, request.actor_membership_id))
    registry.register_group(brief)
    model_visible_goal(request, brief, registry, ())
    for query in ("Chicago Architecture Center opening hours",
                  "Chicago Architecture Center visitor hours",
                  "Chicago Architecture Center adult admission price"):
        registry.check_outbound_text(query)
    for query in ("Chicago Architecture Center opening hours private-probe-sentinel",
                  "Chicago Architecture Center opening hours for my private architecture interest",
                  "architecture private preference", "Chicago Architecture Center opening hours sk-abcdefghijk",
                  "Chicago Architecture Center opening hours test@example.com"):
        with pytest.raises(SecurityBoundaryError):
            registry.check_outbound_text(query)
    no_public = ProtectedDataRegistry()
    no_public.register_group(brief)
    with pytest.raises(SecurityBoundaryError):
        no_public.check_outbound_text("Chicago Architecture Center opening hours")


def row(name="Public Museum", city="Harbor City", **changes):
    return {"name": name, "city": city, "result_type": "amenity", "street": "River Street",
            "housenumber": "12", "formatted": "12 River Street, Harbor City",
            "lat": 41.8, "lon": -87.6, "place_id": "a", "rank": {"confidence": 0.9}, **changes}


def test_entity_requires_identity_and_rejects_ambiguity():
    assert match_entity("Public Museum", "Harbor City", [row()])[0]["status"] == "PASS"
    for bad in (row(city="Other City"), row(name="Other Museum"), row(result_type="city"),
                row(street=""), row(housenumber=""), row(lat=None), row(lon=181)):
        assert match_entity("Public Museum", "Harbor City", [bad])[0]["status"] == "BLOCKED"
    assert match_entity("Public Museum", "Harbor City", [row(), row(place_id="b")])[0]["status"] == "BLOCKED"


@pytest.mark.parametrize("same_id", [False, True])
def test_probe_is_bounded_and_routes_only_with_quota(tmp_path, monkeypatch, same_id):
    monkeypatch.setenv("GEOAPIFY_API_KEY1", "synthetic-key-one")
    monkeypatch.setenv("GEOAPIFY_API_KEY2", "synthetic-key-two")
    monkeypatch.setattr(socket.socket, "connect", lambda *a: pytest.fail("Real network forbidden"))
    calls = []

    def respond(request):
        calls.append(request)
        assert request.extensions["timeout"]["read"] == 12
        if request.url.path != "/v1/routing":
            assert request.headers["x-api-key"] == "synthetic-key-one"
        if request.url.path == "/v1/geocode/search":
            assert set(request.url.params) == {"text", "limit", "format"}
            assert request.url.params["limit"] == "5"
            name = request.url.params["text"].split(",")[0]
            i = len(calls)
            return httpx.Response(200, json={"results": [row(name=name, city="Chicago",
                place_id="same" if same_id else str(i), lat=41.8 + i / 100)]})
        if request.url.path == "/v2/places":
            assert request.url.params["categories"] == "tourism.sights"
            assert request.url.params["filter"].startswith("circle:")
            assert "name" not in request.url.params
            assert request.url.params["filter"].endswith(",500")
            assert request.url.params["limit"] == "5"
            return httpx.Response(200, json={"features": [{"properties": {"place_id": "site"}}]})
        if request.url.path == "/v1/routing":
            assert request.headers["x-api-key"] == "synthetic-key-two"
            return httpx.Response(200, json={"features": [{"properties": {"distance": 100, "time": 80}}]})
        pytest.fail("Unexpected endpoint")

    transport = httpx.MockTransport(respond)
    with pytest.raises(PermissionError):
        execute_probe(tmp_path / "unauthorized", transport=transport)
    result = execute_probe(tmp_path / "authorized", owner_authorized=True,
                           key2_quota_confirmed=True, transport=transport)
    if same_id:
        assert result["routing"]["status"] == "BLOCKED" and len(calls) == 3
        return
    assert result["status"] == "PASS" and len(calls) == 4 and result["llm_calls"] == 0
    assert "synthetic-key" not in json.dumps(result)
    calls.clear()
    result = execute_probe(tmp_path / "no-quota", owner_authorized=True, transport=transport)
    assert len(calls) == 3 and result["routing"]["status"] == "BLOCKED"


def test_auth_stops_without_retry(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOAPIFY_API_KEY1", "synthetic-key-one")
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(429)
    result = execute_probe(tmp_path / "stop", owner_authorized=True, transport=httpx.MockTransport(respond))
    assert result["status"] == "BLOCKED" and len(calls) == 1
    assert result["http_events"][0]["outcome"] == "rate_limited"


def test_conflicting_rows_for_one_id_are_not_a_unique_match():
    target = ("Public Museum", "Harbor City")
    assert match_entity(*target, [row(), row()])[1] is not None
    for change in ({"lat": 42}, {"formatted": "Another branch"}):
        assert match_entity(*target, [row(), row(**change)])[1] is None


@pytest.mark.parametrize("features", [None, [], "wrong", [{}], [{"properties": {}}]])
def test_discovery_requires_returned_place_evidence(tmp_path, monkeypatch, features):
    monkeypatch.setenv("GEOAPIFY_API_KEY1", "synthetic-key-one")

    def respond(request):
        if request.url.path == "/v1/geocode/search":
            name = request.url.params["text"].split(",")[0]
            return httpx.Response(200, json={"results": [row(name=name, city="Chicago")]})
        assert request.url.path == "/v2/places"
        return httpx.Response(200, json={"features": features})

    result = execute_probe(tmp_path / "empty", owner_authorized=True,
                           transport=httpx.MockTransport(respond))
    assert result["places"]["status"] == "FAIL"
    assert result["routing"]["status"] == "BLOCKED"
    assert len(result["http_events"]) == 3


@pytest.mark.parametrize("asynchronous", [False, True])
def test_public_fact_permission_does_not_expand_to_suffixes_or_urls(asynchronous):
    from app.agents.planner_agent import PlannerBudget
    from app.agents.planner_agent.router import AdaptiveResearchRouter
    from app.agents.planner_agent.tools import PlanningWorkspace

    request = live_request("L01")
    brief = LIVE_CASES[0].brief()
    registry = ProtectedDataRegistry()
    registry.register_group(brief)
    model_visible_goal(request, brief, registry, ("synthetic-credential",))
    router = AdaptiveResearchRouter(
        budget=PlannerBudget().research, protected_registry=registry,
        evidence_store=PlanningWorkspace("run", "trip", "member").evidence_store,
    )

    def search(query):
        if asynchronous:
            return asyncio.run(router.asearch_web(query=query))
        return router.search_web(query=query)

    public = "Chicago Architecture Center opening hours"
    assert search(public).status != "blocked"
    for suffix in (request.trip_id, request.actor_membership_id, "synthetic-credential", "architecture"):
        assert search(f"{public} {suffix}").status == "blocked"
    for url in ("http://localhost/", "file:///private", "https://user:pass@example.org/"):
        result = (asyncio.run(router.aread_web_page(url=url, query=public)) if asynchronous
                  else router.read_web_page(url=url, query=public))
        assert result.status == "blocked"
