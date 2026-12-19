"""Offline contract tests for the opt-in exact lookup. All HTTP uses MockTransport."""
import asyncio
import json
import socket
from dataclasses import replace

import httpx
import pytest

from app.agents.planner_agent.contracts import EntityResolutionStatus as Status, ResearchBudget, TransportMode
from app.agents.planner_agent.entity_resolution import resolve_web_candidate_to_places
from app.agents.planner_agent.evidence import EvidenceStore
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from app.agents.planner_agent.providers import (
    GeoapifyPlacesAdapter, ProviderAuthError, ProviderRateLimitError,
    ProviderTimeoutError, ProviderUnavailableError,
)
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError

NAME = "Harbor Museum"
DEST = "Sample City, Exampleland"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("Real network access is forbidden")
    connect = socket.socket.connect
    def local_socketpair(sock, address):
        if address[0] == "127.0.0.1":
            return connect(sock, address)
        return blocked()
    monkeypatch.setattr(socket.socket, "connect", local_socketpair)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)


def row(**changes):
    return dict({"place_id": "one", "name": NAME, "city": "Sample City",
                 "country": "Exampleland", "country_code": "ex", "street": "Harbor Road",
                 "formatted": "12 Harbor Road, Sample City, Exampleland",
                 "lat": 12.3, "lon": 45.6, "result_type": "building",
                 "rank": {"confidence": 0.8}}, **changes)


def setup_router(rows=None, handler=None, reader=None, enabled=True, lifecycle=None):
    requests = []
    def respond(request):
        requests.append(request)
        return handler(request) if handler else httpx.Response(
            200, content=json.dumps({"results": rows if rows is not None else [row()]}).encode())
    transport = httpx.MockTransport(respond)
    provider = GeoapifyPlacesAdapter(api_key="synthetic-key", transport=transport, async_transport=transport)
    registry = ProtectedDataRegistry()
    registry.register(("private-interest", "secret-constraint", "protected-id"))
    registry.public_place_names.add(NAME.casefold())
    router = AdaptiveResearchRouter(budget=ResearchBudget(), evidence_store=EvidenceStore(),
        protected_registry=registry, geo_provider=provider, place_reader=reader,
        exact_lookup_enabled=enabled, lifecycle=lifecycle)
    return router, provider, registry, requests


def lookup(router, destination=DEST):
    return router.search_places(destination=destination, query=NAME, exact_name=True)


def resolve(places, destination=DEST):
    return resolve_web_candidate_to_places(candidate_name=NAME, destination=destination,
                                          known_places=places, require_entity_evidence=True)


@pytest.mark.parametrize("changes", [
    {"city": "Other City"}, {"country": "Otherland"}, {"street": None},
    {"formatted": None}, {"lat": None}, {"lon": None}, {"lat": 91},
    {"lon": float("inf")}, {"result_type": "city"}, {"lat": True},
])
def test_incomplete_or_wrong_identity_fails_closed(changes):
    router, _, _, calls = setup_router([row(**changes)])
    places, _, _ = lookup(router)
    assert not resolve(places).navigable
    assert len(calls) == 1


def test_unique_alias_provenance_and_request_shape():
    router, _, _, calls = setup_router([row(name="Port Museum", **{"name:en": NAME})])
    with capture_http_diagnostics() as events:
        places, errors, status = lookup(router)
    match = resolve(places)
    assert status == "ok" and not errors and match.matched_place_id == "geoapify:one"
    assert places[0].provenance.source.value == "geoapify_geocoding"
    assert places[0].provenance.source_ref == "geoapify:one"
    assert calls[0].url.path == "/v1/geocode/search"
    assert calls[0].url.params["text"] == f"{NAME}, {DEST}"
    assert "type" not in calls[0].url.params and "categories" not in calls[0].url.params
    assert calls[0].headers["x-api-key"] == "synthetic-key"
    assert len(events) == 1 and NAME not in str(events) and "synthetic-key" not in str(events)
    assert lookup(router)[0] == places and len(calls) == 1
    assert router.usage.place_queries == 1 and router.usage.cache_hits == 1


@pytest.mark.parametrize("second", [row(place_id="two", street="Second Road",
    formatted="9 Second Road, Sample City"), row(lat=13)])
def test_branches_and_conflicting_ids_remain_ambiguous(second):
    router, _, _, calls = setup_router([row(), second])
    places, _, _ = lookup(router)
    assert resolve(places).status == Status.AMBIGUOUS
    assert not resolve(places).navigable
    assert len(calls) == 1
    route = router.get_route(origin_place_id="geoapify:one", destination_place_id="geoapify:other",
                             origin_lat=12.3, origin_lon=45.6, destination_lat=13,
                             destination_lon=46, mode=TransportMode.WALK)
    assert route.status == "invalid_request" and len(calls) == 1


def test_incomplete_second_branch_does_not_authorize_first():
    router, _, _, _ = setup_router([row(), row(place_id="two", street=None)])
    assert resolve(lookup(router)[0]).status == Status.AMBIGUOUS


def test_empty_malformed_and_missing_id():
    router, _, _, _ = setup_router([])
    assert lookup(router)[2] == "empty"
    for payload in ({}, {"results": {}}, {"results": [None]}, {"results": [row(place_id=None)]}):
        router, _, _, calls = setup_router(handler=lambda r: httpx.Response(200, json=payload))
        assert lookup(router)[1][0]["code"] == "invalid_response"
        assert len(calls) == 1
    router, _, _, _ = setup_router(handler=lambda r: httpx.Response(200, content=b"{"))
    assert lookup(router)[1][0]["code"] == "invalid_json"


@pytest.mark.parametrize("status,code", [(401, "auth_failed"), (403, "auth_failed"),
                                        (429, "rate_limited"), (500, "provider_5xx")])
def test_http_errors_no_retry_or_fallback(status, code):
    router, _, _, calls = setup_router(handler=lambda r: httpx.Response(status))
    assert lookup(router)[1][0]["code"] == code
    assert len(calls) == 1 and router.usage.retries == router.usage.failovers == 0


@pytest.mark.parametrize("error", [httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout])
def test_timeout_parity(error):
    def fail(request):
        raise error("private diagnostic", request=request)
    router, _, _, calls = setup_router(handler=fail)
    sync = lookup(router)
    router2, _, _, calls2 = setup_router(handler=fail)
    result = asyncio.run(router2.asearch_places(destination=DEST, query=NAME, exact_name=True))
    assert sync == result and sync[1][0]["code"] == "timeout"
    assert len(calls) == len(calls2) == 1 and "private diagnostic" not in str(sync)


def test_sync_async_parity_and_destination_isolation():
    router, _, _, calls = setup_router()
    sync = lookup(router)[0]
    async_result = asyncio.run(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
    assert async_result[0] == sync and len(calls) == 1
    other = asyncio.run(router.asearch_places(destination="Other City, Exampleland", query=NAME, exact_name=True))
    assert not resolve(other[0], "Other City, Exampleland").navigable
    assert len(calls) == 2


def test_destination_state_and_country_codes():
    router, _, _, calls = setup_router([row(state="Example State", state_code="es")])
    destination = "Sample City, ES, EX"
    places, _, status = lookup(router, destination)
    assert status == "ok" and resolve(places, destination).navigable
    assert len(calls) == 1


def test_verified_local_cache_and_unrelated_cache():
    router, _, _, _ = setup_router()
    place = lookup(router)[0][0]
    class Reader:
        def __init__(self, places):
            self.places = places
        def search_places(self, **kwargs):
            return self.places
    cached, _, _, calls = setup_router(reader=Reader([place]))
    assert resolve(lookup(cached)[0]).navigable and not calls
    unrelated = replace(place, place_id="geoapify:unrelated", name="Unrelated", aliases=(),
                        provenance=replace(place.provenance, source_ref="geoapify:unrelated"))
    cached, _, _, calls = setup_router(reader=Reader([unrelated]))
    assert resolve(lookup(cached)[0]).navigable and len(calls) == 1


def test_privacy_and_unauthorized_queries():
    router, _, registry, calls = setup_router()
    for name in ("Unknown Museum", NAME + " private-interest", NAME + " protected-id",
                 NAME + " secret-constraint", "https://127.0.0.1/"):
        assert router.search_places(destination=DEST, query=name, exact_name=True)[2] == "blocked"
    assert router.search_places(destination=DEST + " secret-constraint", query=NAME, exact_name=True)[2] == "blocked"
    assert not calls
    for name in ("https://127.0.0.1/", "Bearer synthetic-secret-token"):
        registry.public_place_names.add(name.casefold())
        assert router.search_places(destination=DEST, query=name, exact_name=True)[2] == "blocked"
    assert not calls
    guard = ProtectedDataRegistry()
    guard.register(("secret-constraint", "protected-id"))
    registry.public_fact_guards[NAME.casefold()] = guard
    registry.register(("harbor museum",))
    assert lookup(router)[2] == "ok"
    guard.register(("harbor museum",))
    assert lookup(router)[2] == "blocked"
    assert len(calls) == 1
    registry.public_fact_guards["harbor museum admission price"] = guard
    with pytest.raises(SecurityBoundaryError):
        registry.check_outbound_text("Harbor Museum admission price")
    with pytest.raises(SecurityBoundaryError):
        registry.check_outbound_text("Harbor Museum admission price secret-constraint")


def test_fact_templates_and_url_validation():
    registry = ProtectedDataRegistry()
    guard = ProtectedDataRegistry()
    guard.register(("secret-constraint",))
    registry.register(("museum", "secret-constraint"))
    registry.public_fact_guards["harbor museum admission price"] = guard
    registry.check_outbound_text("Harbor Museum admission price")
    with pytest.raises(SecurityBoundaryError):
        registry.check_outbound_text("Harbor Museum admission price secret-constraint")
    from app.agents.planner_agent.security import validate_public_http_url
    with pytest.raises(SecurityBoundaryError):
        validate_public_http_url("http://127.0.0.1/private")


def test_legacy_discovery_and_request_comparison():
    def respond(request):
        if request.url.path == "/v1/geocode/search":
            return httpx.Response(200, json={"results": [dict(row(), place_id="city")]})
        return httpx.Response(200, json={"features": []})
    old, _, _, old_calls = setup_router(handler=respond, enabled=False)
    old.search_places(destination=DEST, query=NAME, exact_name=True)
    assert [r.url.path for r in old_calls] == ["/v1/geocode/search", "/v2/places"]
    assert len(old_calls[1].url.params["categories"].split(",")) > 1
    new, _, _, new_calls = setup_router()
    lookup(new)
    assert len(new_calls) == 1
    new.search_places(destination=DEST, category="tourism.sights", latitude=12.3, longitude=45.6)
    assert new_calls[-1].url.path == "/v2/places"
    assert "circle:" in new_calls[-1].url.params["filter"]


def test_duplicate_route_endpoints_rejected_before_provider():
    router, _, _, calls = setup_router()
    args = dict(origin_place_id="a", destination_place_id="a", origin_lat=1, origin_lon=2,
                destination_lat=3, destination_lon=4, mode=TransportMode.WALK)
    assert router.get_route(**args).status == "invalid_request"
    assert asyncio.run(router.aget_route(**args)).status == "invalid_request"
    args.update(destination_place_id="b", destination_lat=1, destination_lon=2)
    assert router.get_route(**args).status == "invalid_request" and not calls


def test_deadline_and_cancellation_release_pending():
    from app.agents.planner_agent.contracts import LifecycleConfig, ConcurrencyConfig
    from app.agents.planner_agent.lifecycle import RunLifecycleController, RunDeadlineExceededError

    now = [0.0]
    life = RunLifecycleController(lifecycle=LifecycleConfig(overall_deadline_seconds=1),
                                  concurrency=ConcurrencyConfig(), clock_fn=lambda: now[0])
    router, _, _, calls = setup_router(lifecycle=life)
    now[0] = 2
    with pytest.raises(RunDeadlineExceededError):
        lookup(router)
    with pytest.raises(RunDeadlineExceededError):
        asyncio.run(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
    assert not calls

    async def scenario():
        started = asyncio.Event()
        async def slow(request):
            started.set()
            await asyncio.Event().wait()
        transport = httpx.MockTransport(slow)
        router, provider, _, _ = setup_router()
        provider._async_transport = transport
        first = asyncio.create_task(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
        await started.wait()
        second = asyncio.create_task(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        assert (await second)[2] == "empty"
        assert not router._exact_pending and not router._exact_cache
        assert router.usage.place_queries == 1
    asyncio.run(scenario())
