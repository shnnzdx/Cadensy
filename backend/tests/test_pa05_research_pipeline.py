import asyncio
import socket
from datetime import date

import httpx
import pytest

from app.agents.planner_agent import (
    DeepSeekFetchAdapter, DeepSeekSearchAdapter, GeoapifyPlacesAdapter,
    InMemoryPlaceEvidenceReader, InMemoryTripFactsReader, PlannerBudget,
    TripPlanningBrief,
)
from app.agents.planner_agent.completion import requirements_from_goal
from app.agents.planner_agent.contracts import TransportMode
from app.agents.planner_agent.entity_resolution import resolve_web_candidate_to_places
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from app.agents.planner_agent.providers import ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
from evals.planner import live_baseline


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    connect = socket.socket.connect
    def forbidden(sock, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)
        raise AssertionError("External network forbidden")
    monkeypatch.setattr(socket.socket, "connect", forbidden)


def feature(name, identifier):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [10.1, 20.1]},
            "properties": {"place_id": identifier, "name": name, "address_line1": "12 River Street",
                           "address_line2": "Harbor City", "categories": ["entertainment.museum"]}}


def test_live_goal_exposes_only_public_requirements_without_duplicate_checks():
    request = live_baseline.live_request("L01")
    assert all(r.subject in request.goal for r in request.requirements)
    assert "opening hours" in request.goal and "adult admission price" in request.goal
    assert not requirements_from_goal(request.goal)
    assert len(request.requirements) == len(set(request.requirements)) == 6


def test_public_name_can_be_searched_without_disclosing_private_interests():
    from app.agents.planner_agent.goal_visibility import model_visible_goal
    from app.agents.planner_agent.security import ProtectedDataRegistry, SecurityBoundaryError
    request = live_baseline.live_request("L01")
    brief = live_baseline.LIVE_CASES[0].brief()
    registry = ProtectedDataRegistry()
    registry.register_group(brief)
    goal = model_visible_goal(request, brief, registry, ())
    name = request.requirements[1].subject
    assert name in goal
    router = AdaptiveResearchRouter(budget=PlannerBudget().research,
        evidence_store=PlanningWorkspace("run", "trip", "member").evidence_store,
        protected_registry=registry)
    assert router._guard_place_query(name, True) == name
    with pytest.raises(SecurityBoundaryError):
        router._guard_place_query(name + " private architecture preference", True)
    protected = ProtectedDataRegistry()
    protected.register_group(brief)
    model_visible_goal(request, brief, protected, (name,))
    with pytest.raises(SecurityBoundaryError):
        AdaptiveResearchRouter(budget=PlannerBudget().research,
            evidence_store=PlanningWorkspace("run", "trip", "member").evidence_store,
            protected_registry=protected)._guard_place_query(name, True)


@pytest.mark.parametrize("asynchronous", [False, True])
def test_runtime_delivers_public_goal_to_model(asynchronous, monkeypatch):
    from langchain_core.messages import AIMessage
    from app.agents.planner_agent import runtime
    request = live_baseline.live_request("L01")
    brief = live_baseline.LIVE_CASES[0].brief()
    seen = {}
    class Agent:
        def invoke(self, inputs, **kwargs):
            seen["message"] = inputs["messages"][0][1]
            return {"messages": [AIMessage(content="Incomplete")]}
        async def ainvoke(self, inputs, **kwargs):
            return self.invoke(inputs, **kwargs)
    def create(**kwargs):
        seen["requirements"] = kwargs["workspace"].completion_requirements
        return Agent(), ()
    monkeypatch.setattr(runtime, "create_planner_agent", create)
    kwargs = dict(model=None, place_reader=InMemoryPlaceEvidenceReader({}), trip_reader=InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"eval-member-1"}}))
    if asynchronous:
        asyncio.run(runtime.run_planner_agent_async(request, **kwargs))
    else:
        runtime.run_planner_agent(request, **kwargs)
    assert all(r.subject in seen["message"] for r in request.requirements)
    assert "opening hours" in seen["message"] and "adult admission price" in seen["message"]
    assert seen["requirements"] == request.requirements
    assert "eval-member-1" not in seen["message"]


@pytest.mark.parametrize("asynchronous", [False, True])
def test_web_candidate_lookup_ignores_unrelated_workspace_cache(asynchronous):
    calls = []
    def handle(request):
        calls.append(request)
        if request.url.path == "/v1/geocode/search":
            return httpx.Response(200, json={"results": [{"place_id": "city-id"}]})
        assert request.url.path == "/v2/places"
        assert request.url.params["name"] == "River Archive"
        assert "entertainment" in request.url.params["categories"].split(",")
        assert request.url.params["filter"] == "place:city-id"
        return httpx.Response(200, json={"features": [feature("River Archive", "river")]})
    transport = httpx.MockTransport(handle)
    geo = GeoapifyPlacesAdapter(api_key="fake", transport=transport, async_transport=transport)
    from app.agents.planner_agent.providers import _feature_to_place_evidence
    from app.agents.planner_agent.contracts import FactSourceKind
    other = _feature_to_place_evidence(feature("Hill Museum", "hill"), destination="Harbor City",
        source_kind=FactSourceKind.GEOAPIFY_PLACES, retrieved_at_iso="2026-01-01")
    brief = TripPlanningBrief(trip_id="trip", trip_name="Trip", destination="Harbor City",
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 2), currency="USD", participant_count=1)
    reader = InMemoryPlaceEvidenceReader({})
    workspace = PlanningWorkspace(run_id="run", trip_id="trip", actor_membership_id="member", brief=brief)
    workspace.evidence_by_place_id[other.place_id] = other
    router = AdaptiveResearchRouter(budget=PlannerBudget().research, evidence_store=workspace.evidence_store,
        protected_registry=workspace.protected_registry, place_reader=reader, geo_provider=geo)
    tools = {t.name: t for t in build_planner_tools(workspace=workspace,
        trip_reader=InMemoryTripFactsReader({"trip": brief}, {"trip": {"member"}}),
        place_reader=reader, research_router=router)}
    args = {"candidate_name": "River Archive", "address_hint": "12 River Street",
            "source_url": "https://example.org/archive"}
    tool = tools["get_place_details"]
    result = asyncio.run(tool.ainvoke(args)) if asynchronous else tool.invoke(args)
    assert result["status"] == "resolved" and result["matched_place_id"] == "geoapify:river"
    assert len(calls) == 2
    assert workspace.evidence_by_place_id["geoapify:river"].latitude == 20.1


def test_resolution_rejects_unverified_and_wrong_branch():
    from dataclasses import replace
    from app.agents.planner_agent.providers import _feature_to_place_evidence
    from app.agents.planner_agent.contracts import FactSourceKind
    place = _feature_to_place_evidence(feature("River Archive", "river"), destination="Harbor City",
        source_kind=FactSourceKind.GEOAPIFY_PLACES, retrieved_at_iso="2026-01-01")
    for candidate, hint, places in (
        ("River Archive Annex", None, [place]),
        ("River Archive", "99 River Street", [place]),
        ("River Archive", "North Quarter, Harbor City", [place]),
        ("River Archive", None, [replace(place, provenance=replace(place.provenance, verified=False))]),
    ):
        match = resolve_web_candidate_to_places(candidate_name=candidate, destination="Harbor City",
            known_places=places, address_hint=hint)
        assert not match.navigable


def test_http_diagnostics_observe_real_adapters_with_mock_transport():
    def handle(request):
        path = request.url.path
        if path == "/v1/geocode/search":
            return httpx.Response(200, json={"results": [{"place_id": "city-id"}]})
        if path in ("/v2/places", "/v2/place-details"):
            return httpx.Response(200, json={"features": [feature("River Archive", "river")]})
        if path == "/v1/routing":
            return httpx.Response(200, json={"features": [{"properties": {"distance": 100, "time": 80}}]})
        if path == "/v1/tools/search":
            return httpx.Response(200, json={"results": []})
        if path == "/v1/tools/fetch":
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        raise AssertionError("Unexpected endpoint")
    transport = httpx.MockTransport(handle)
    async def exercise():
        geo = GeoapifyPlacesAdapter(api_key="fake", async_transport=transport)
        route = GeoapifyRoutingAdapter(api_key="fake", async_transport=transport)
        search = DeepSeekSearchAdapter(api_key="fake", async_transport=transport)
        fetch = DeepSeekFetchAdapter(api_key="fake", async_transport=transport)
        await geo.asearch_places(destination="Harbor City", query="River Archive")
        await geo.aget_place_details(destination="Harbor City", provider_place_id="geoapify:river")
        await route.aget_route(origin_place_id="a", destination_place_id="b", origin_lat=20,
            origin_lon=10, destination_lat=20.1, destination_lon=10.1, mode=TransportMode.WALK)
        await search.asearch(query="River Archive hours")
        with pytest.raises(ProviderTimeoutError):
            await fetch.aextract(url="https://example.org/archive")
    with capture_http_diagnostics() as events:
        asyncio.run(exercise())
    assert [e["stage"] for e in events] == ["geocoding", "places", "details", "routing", "search", "fetch"]
    assert events[-2]["outcome"] == "empty" and events[-1]["outcome"] == "timeout"
    assert all(set(e) == {"stage", "status_code", "outcome", "elapsed_ms",
                          "exception_type", "request_shape"} for e in events)
    assert all(e["elapsed_ms"] >= 0 for e in events)


@pytest.mark.parametrize("status,outcome", [(401, "authentication"), (403, "authentication"), (429, "rate_limited")])
def test_http_diagnostics_classify_provider_errors(status, outcome):
    transport = httpx.MockTransport(lambda request: httpx.Response(status))
    geo = GeoapifyPlacesAdapter(api_key="fake", transport=transport)
    with capture_http_diagnostics() as events:
        with pytest.raises((ProviderAuthError, ProviderRateLimitError)):
            geo.search_places(destination="Harbor City", query="River Archive")
    assert events[0]["stage"] == "geocoding" and events[0]["outcome"] == outcome


@pytest.mark.parametrize("failure", ["category", "timeout", "auth", "rate"])
def test_discovery_distinguishes_provider_and_local_filter_failures(failure):
    def handle(request):
        if request.url.path == "/v1/geocode/search":
            return httpx.Response(200, json={"results": [{"place_id": "city"}]})
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic", request=request)
        if failure in {"auth", "rate"}:
            return httpx.Response(401 if failure == "auth" else 429)
        item = feature("Harbor Square", "square")
        item["properties"]["categories"] = ["tourism.sights"]
        return httpx.Response(200, json={"features": [item]})
    transport = httpx.MockTransport(handle)
    workspace = PlanningWorkspace("run", "trip", "member")
    router = AdaptiveResearchRouter(budget=PlannerBudget().research, evidence_store=workspace.evidence_store,
        protected_registry=workspace.protected_registry,
        geo_provider=GeoapifyPlacesAdapter(api_key="fake", transport=transport))
    with capture_http_diagnostics() as events:
        places, errors, status = router.search_places(destination="Harbor City", category="museum")
    assert not places and status == "empty"
    diag = router.last_place_search_diagnostics
    if failure == "category":
        assert not errors and diag["category_filtered_count"] == 1
        assert diag["empty_reason"] == "candidate_category_mismatch"
    else:
        assert errors and diag["empty_reason"] == "provider_error"
        assert events[-1]["outcome"] == {"timeout": "timeout", "auth": "authentication",
                                         "rate": "rate_limited"}[failure]
