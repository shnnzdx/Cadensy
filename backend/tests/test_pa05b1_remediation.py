"""PA-05B.1 regressions for identity evidence and cache consistency."""
import asyncio
from dataclasses import replace

import pytest
import httpx

from tests.test_pa05_exact_entity_resolution import (
    DEST, NAME, lookup, no_network, row, setup_router,
)
from app.agents.planner_agent.contracts import TransportMode
from app.agents.planner_agent.entity_resolution import resolve_web_candidate_to_places


@pytest.mark.parametrize("hint", [
    {"address_hint": "999 Mountain Street, Sample City"},
    {"latitude": -45, "longitude": -120},
    {"latitude": 12.3},
    {"latitude": float("nan"), "longitude": 45.6},
])
def test_strict_rejects_contradictory_or_partial_hints(hint):
    router, _, _, _ = setup_router()
    places = lookup(router)[0]
    match = resolve_web_candidate_to_places(candidate_name=NAME, destination=DEST,
        known_places=places, require_entity_evidence=True, **hint)
    assert not match.navigable


@pytest.mark.parametrize("asynchronous", [False, True])
def test_warm_cache_cannot_override_conflicting_local_evidence(asynchronous):
    class Reader:
        places = ()
        def search_places(self, **kwargs):
            return self.places
    reader = Reader()
    router, _, _, calls = setup_router(reader=reader)
    original = lookup(router)[0][0]
    reader.places = (replace(original, latitude=13.0),)
    def request():
        if asynchronous:
            return asyncio.run(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
        return lookup(router)
    warm = request()
    cold_reader = Reader()
    cold_reader.places = (original, replace(original, latitude=13.0))
    cold, _, _, cold_calls = setup_router(reader=cold_reader)
    cold_result = lookup(cold)
    assert warm[2] == "ambiguous"
    assert cold_result[2] == "ambiguous" and not cold_calls
    assert len(calls) == 1
    reader.places = ()
    assert request()[2] == "ambiguous"
    assert router.get_route(origin_place_id=original.place_id, destination_place_id="geoapify:other",
        origin_lat=12.3, origin_lon=45.6, destination_lat=12.4, destination_lon=45.7,
        mode=TransportMode.WALK
    ).status == "invalid_request"


def test_address_format_and_nearby_coordinate_hints():
    router, _, _, _ = setup_router()
    places = lookup(router)[0]
    match = resolve_web_candidate_to_places(candidate_name=NAME, destination=DEST, known_places=places,
        address_hint="Sample City, 12 Harbor Rd.", latitude=12.3001, longitude=45.6001,
        require_entity_evidence=True)
    assert match.navigable


@pytest.mark.parametrize("asynchronous", [False, True])
def test_missing_exact_capability_is_controlled_without_request(asynchronous):
    router, _, _, _ = setup_router()
    class LegacyOnly:
        provider_name = "legacy"
        def search_places(self, **kwargs):
            pytest.fail("No fallback permitted")
    router._geo_provider = LegacyOnly()
    result = (asyncio.run(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
              if asynchronous else lookup(router))
    assert result[1][0]["code"] == "exact_lookup_unsupported"
    assert router.usage.place_queries == 0


@pytest.mark.parametrize("asynchronous", [False, True])
def test_evaluation_wrapper_never_rotates_exact_keys(asynchronous):
    from evals.planner.live_baseline import _GeoapifyFailover
    router, primary, _, calls = setup_router(handler=lambda _: httpx.Response(401))
    _, backup, _, backup_calls = setup_router()
    counts = {}
    router._geo_provider = _GeoapifyFailover(primary, backup, counts, "places")
    result = (asyncio.run(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
              if asynchronous else lookup(router))
    assert result[1][0]["code"] == "auth_failed"
    assert len(calls) == 1 and not backup_calls and not counts


def test_destination_scoped_conflicts_do_not_cross_boundaries():
    router, _, _, _ = setup_router()
    place = lookup(router)[0][0]
    other = replace(place, destination="Other City, Otherland", city="Other City", latitude=13)
    match = resolve_web_candidate_to_places(candidate_name=NAME, destination=DEST,
        known_places=(place, other), require_entity_evidence=True)
    assert match.navigable


def test_same_id_with_different_name_remains_conflicting():
    router, _, _, _ = setup_router()
    place = lookup(router)[0][0]
    conflicting = replace(place, name="Unrelated", aliases=())
    result = resolve_web_candidate_to_places(candidate_name=NAME, destination=DEST,
        known_places=(place, conflicting), require_entity_evidence=True)
    assert result.status.value == "ambiguous" and not result.navigable


def test_pending_lookup_combines_new_local_conflict():
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        class Reader:
            places = ()
            def search_places(self, **kwargs):
                return self.places
        reader = Reader()
        router, provider, _, calls = setup_router(reader=reader)
        original_router, _, _, _ = setup_router()
        original = lookup(original_router)[0][0]
        async def respond(request):
            calls.append(request)
            started.set()
            await release.wait()
            return httpx.Response(200, json={"results": [row()]})
        provider._async_transport = httpx.MockTransport(respond)
        first = asyncio.create_task(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
        await started.wait()
        reader.places = (replace(original, latitude=13),)
        second = asyncio.create_task(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
        await asyncio.sleep(0.05)
        release.set()
        assert (await first)[2] == (await second)[2] == "ambiguous"
        assert len(calls) == 1 and router.usage.place_queries == 1
    asyncio.run(scenario())


def test_cancelled_queued_lookup_does_not_count_as_provider_request():
    from app.agents.planner_agent.contracts import ConcurrencyConfig, LifecycleConfig
    from app.agents.planner_agent.lifecycle import RunLifecycleController
    async def scenario():
        life = RunLifecycleController(lifecycle=LifecycleConfig(), concurrency=ConcurrencyConfig())
        semaphore = life.get_io_semaphore()
        # Hold all I/O slots before starting the lookup.
        for _ in range(life.concurrency.max_external_io_concurrency):
            await semaphore.acquire()
        router, _, _, calls = setup_router(lifecycle=life)
        task = asyncio.create_task(router.asearch_places(destination=DEST, query=NAME, exact_name=True))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert router.usage.place_queries == 0 and not calls
        assert not router._exact_pending
    asyncio.run(scenario())


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("destination,first,second", [
    (DEST, NAME, "Garden Pavilion"),
    ("River Town, Otherland", "River Library", "Market Hall"),
])
def test_runtime_public_requirement_to_draft(monkeypatch, asynchronous, destination, first, second):
    from datetime import date
    from langchain_core.messages import AIMessage
    from app.agents.planner_agent import runtime
    from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
    from app.agents.planner_agent.contracts import GoalRequirement, PlannerRequest, TripPlanningBrief
    from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
    from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
    from app.agents.planner_agent.tools import build_planner_tools
    from app.agents.planner_agent.security import SecurityBoundaryError

    city, country = destination.split(", ")
    calls = []
    def respond(request):
        calls.append(request)
        if request.url.path == "/v1/routing":
            return httpx.Response(200, json={"features": [{"properties": {"distance": 900, "time": 600}}]})
        assert request.url.path == "/v1/geocode/search"
        name = request.url.params["text"].split(", ")[0]
        assert name in (first, second)
        n = 1 if name == first else 2
        return httpx.Response(200, json={"results": [row(place_id=str(n), name=name,
            city=city, country=country, street=f"Road {n}", formatted=f"{n} Road {n}, {city}, {country}",
            lat=12.3 + n / 100, lon=45.6, result_type="building" if n == 1 else "amenity")]})
    transport = httpx.MockTransport(respond)
    geo = GeoapifyPlacesAdapter(api_key="synthetic", transport=transport, async_transport=transport)
    routing = GeoapifyRoutingAdapter(api_key="synthetic", transport=transport, async_transport=transport)
    brief = TripPlanningBrief(trip_id="trip", trip_name="Trip", destination=destination,
        start_date=date(2026, 1, 1), end_date=date(2026, 1, 1), currency="USD", participant_count=1)
    reqs = (GoalRequirement("activity", first), GoalRequirement("activity", second),
            GoalRequirement("discovery", first),
            GoalRequirement("fact", first, fact_type="price", audience="adult"))
    request = PlannerRequest(trip_id="trip", actor_membership_id="member", goal="Plan a visit",
        requirements=reqs, public_requirements=reqs)
    reader = InMemoryPlaceEvidenceReader({})
    trips = InMemoryTripFactsReader({"trip": brief}, {"trip": {"member"}})
    seen = {}
    def create(**kwargs):
        ws, router = kwargs["workspace"], kwargs["research_router"]
        assert router.exact_lookup_enabled and first in kwargs["goal"]
        router._protected.check_outbound_text(f"{first} adult admission price")
        with pytest.raises(SecurityBoundaryError):
            router._protected.check_outbound_text(f"{first} adult admission price protected-secret")
        tools = {t.name: t for t in build_planner_tools(workspace=ws, trip_reader=trips,
            place_reader=reader, research_router=router, lifecycle=kwargs["lifecycle"])}
        def check():
            assert len(ws.evidence_by_place_id) == 2
            assert ws.draft_itinerary and all(a.source == "geoapify_geocoding"
                for d in ws.draft_itinerary.days for a in d.activities)
            seen["workspace"] = ws
            seen["usage"] = router.usage
        def prepare():
            from app.agents.planner_agent.completion import evaluate_requirements
            ws.evidence_store.register_web_hit(title=first, url="https://example.org/visit",
                snippet=first, source_provider="synthetic")
            seen["before_checks"] = evaluate_requirements(reqs[:1] + reqs[2:3], ws)
            ws.completion_binding = ("previously valid",)
        def observe():
            from app.agents.planner_agent.completion import evaluate_requirements
            seen["stale_cleared"] = ws.last_validation is None and ws.completion_binding is None
            seen["checks"] = evaluate_requirements(reqs[:1] + reqs[2:3], ws)
            seen["old_draft"] = ws.draft_itinerary
        def verify_propagation():
            from app.agents.planner_agent.completion import evaluate_requirements, evidence_fingerprint
            from app.agents.planner_agent.effective_facts import (
                resolve_effective_activity_facts, current_fact_support, reproject_draft_with_effective_facts)
            from app.agents.planner_agent.evidence import EvidenceStore
            from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
            from app.agents.planner_agent.repair import report_for
            store = ws.evidence_store
            blocked, valid = "geoapify:1", "geoapify:2"
            before = evidence_fingerprint(store)
            router.reject_exact_identity((blocked,))
            assert evidence_fingerprint(store) == before
            assert store.invalidated_place_ids == frozenset({blocked})
            assert EvidenceStore().is_place_eligible(blocked)
            from app.agents.planner_agent.snapshot import (export_run_snapshot, serialize_run_snapshot,
                deserialize_run_snapshot, restore_workspace_from_snapshot)
            snapshot = deserialize_run_snapshot(serialize_run_snapshot(export_run_snapshot(workspace=ws, goal="Plan")))
            restored, _ = restore_workspace_from_snapshot(snapshot, expected_trip_id="trip",
                expected_actor_membership_id="member", trip_reader=trips)
            assert not restored.evidence_store.is_place_eligible(blocked)
            assert restored.evidence_store.is_place_eligible(valid)
            assert store.is_place_eligible(valid)
            historical = ws.evidence_by_place_id[blocked]
            assert historical.provenance.verified
            effective = resolve_effective_activity_facts(place=replace(historical, price_per_person=25),
                day_date=brief.start_date, trip_currency="USD", evidence_store=store)
            assert effective.cost.kind.value == "unknown" and not effective.active_evidence_ids
            projected = reproject_draft_with_effective_facts(draft=ws.draft_itinerary,
                brief=brief, verified_places=ws.evidence_by_place_id, evidence_store=store)
            activity = next(a for d in projected.days for a in d.activities if a.place_id == blocked)
            assert activity.source == "unverified" and activity.price_per_person is None
            assert "invalidated_identity" in activity.unknown_fields
            assert not current_fact_support(evidence_store=store, place_id=blocked,
                fact_type="price", day_date=brief.start_date)
            assert evaluate_requirements((reqs[1],), ws)[0].status.value == "satisfied"
            problem = OptimizationProblem(brief, ws.evidence_by_place_id, ws.route_evidence_by_id,
                ws.planning_skeleton, ws.candidate_decisions, store)
            assert blocked not in problem.places and valid in problem.places
            assert ws.route_evidence_by_id and not problem.routes
            report = report_for(problem, ws.draft_itinerary, brief)
            assert not report.is_valid and any(f.code == "INVALIDATED_ENTITY" for f in report.errors)
            optimized = optimize_itinerary(problem, use_solver=False)
            if optimized.draft:
                assert all(a.place_id != blocked for d in optimized.draft.days for a in d.activities)
            assert tools["get_place_details"].invoke({"place_id": valid})["verified"]
            assert tools["get_place_details"].invoke({"place_id": blocked})["status"] == "invalidated"
            fact = tools["record_research_fact"].invoke({"subject_place_id": blocked,
                "fact_type": "price", "value": 25, "currency": "USD",
                "unit": "per_person", "supporting_excerpt": "Synthetic price"})
            assert fact["status"] == "rejected"
            saved = ws.draft_itinerary
            updated = tools["update_draft_itinerary"].invoke({"stops": [
                {"day": 1, "place_id": valid, "start_hour": 9}]})
            assert updated["status"] == "draft_updated"
            ws.draft_itinerary = saved
            tools["submit_planner_outcome"].invoke({"status": "completed", "summary": "Synthetic proposal"})
        class Agent:
            def invoke(self, inputs, **kw):
                ids = []
                for name in (first, second):
                    result = tools["get_place_details"].invoke({"candidate_name": name})
                    assert result["navigable"]
                    ids.append(result["matched_place_id"])
                route = tools["get_route"].invoke(dict(origin_place_id=ids[0], destination_place_id=ids[1]))
                assert route["status"] == "ok"
                tools["update_draft_itinerary"].invoke({"stops": [
                    {"day": 1, "place_id": ids[0], "start_hour": 9},
                    {"day": 1, "place_id": ids[1], "start_hour": 11,
                     "route_evidence_id": route["route_evidence_id"], "mode": "walk"}]})
                tools["validate_draft_itinerary"].invoke({})
                prepare()
                bad = tools["get_place_details"].invoke({"candidate_name": first, "address_hint": "999 Mountain Street"})
                assert not bad["navigable"]
                observe()
                stops = {"stops": [{"day": 1, "place_id": ids[0], "start_hour": 10}]}
                seen["replace"] = tools["update_draft_itinerary"].invoke(stops)
                saved = ws.draft_itinerary
                ws.draft_itinerary = None
                seen["create"] = tools["update_draft_itinerary"].invoke(stops)
                ws.draft_itinerary = saved
                seen["validation"] = tools["validate_draft_itinerary"].invoke({})
                assert not tools["get_place_details"].invoke({"candidate_name": first})["navigable"]
                assert tools["get_route"].invoke(dict(origin_place_id=ids[0], destination_place_id=ids[1]))["status"] == "invalid_request"
                verify_propagation()
                check()
                return {"messages": [AIMessage(content="Offline verification complete")]}
            async def ainvoke(self, inputs, **kw):
                ids = []
                for name in (first, second):
                    result = await tools["get_place_details"].ainvoke({"candidate_name": name})
                    assert result["navigable"]
                    ids.append(result["matched_place_id"])
                route = await tools["get_route"].ainvoke(dict(origin_place_id=ids[0], destination_place_id=ids[1]))
                assert route["status"] == "ok"
                await tools["update_draft_itinerary"].ainvoke({"stops": [
                    {"day": 1, "place_id": ids[0], "start_hour": 9},
                    {"day": 1, "place_id": ids[1], "start_hour": 11,
                     "route_evidence_id": route["route_evidence_id"], "mode": "walk"}]})
                await tools["validate_draft_itinerary"].ainvoke({})
                prepare()
                bad = await tools["get_place_details"].ainvoke({"candidate_name": first,
                    "latitude_hint": -45, "longitude_hint": -120})
                assert not bad["navigable"]
                observe()
                stops = {"stops": [{"day": 1, "place_id": ids[0], "start_hour": 10}]}
                seen["replace"] = await tools["update_draft_itinerary"].ainvoke(stops)
                saved = ws.draft_itinerary
                ws.draft_itinerary = None
                seen["create"] = await tools["update_draft_itinerary"].ainvoke(stops)
                ws.draft_itinerary = saved
                seen["validation"] = await tools["validate_draft_itinerary"].ainvoke({})
                assert not (await tools["get_place_details"].ainvoke({"candidate_name": first}))["navigable"]
                assert (await tools["get_route"].ainvoke(dict(origin_place_id=ids[0],
                    destination_place_id=ids[1])))["status"] == "invalid_request"
                verify_propagation()
                check()
                return {"messages": [AIMessage(content="Offline verification complete")]}
        return Agent(), ()
    monkeypatch.setattr(runtime, "create_planner_agent", create)
    kwargs = dict(model=None, trip_reader=trips, place_reader=reader, geo_provider=geo,
                  routing_provider=routing, protected_secrets=("protected-secret",), exact_lookup_enabled=True)
    if asynchronous:
        result = asyncio.run(runtime.run_planner_agent_async(request, **kwargs))
    else:
        result = runtime.run_planner_agent(request, **kwargs)
    assert seen["usage"].place_queries == 2 and seen["usage"].route_queries == 1
    assert [r.url.path for r in calls] == ["/v1/geocode/search", "/v1/geocode/search", "/v1/routing"]
    assert all(c.status.value == "satisfied" for c in seen["before_checks"])
    assert seen["stale_cleared"] and seen["old_draft"] is not None
    assert all(c.status.value != "satisfied" for c in seen["checks"])
    for action in ("replace", "create"):
        assert seen[action]["status"] == "rejected"
        assert seen[action]["invalidated_place_ids"] == ["geoapify:1"]
    assert not seen["validation"]["is_valid"]
    assert any(e["code"] == "INVALIDATED_ENTITY" for e in seen["validation"]["errors"])
    assert result.status.value != "completed"


@pytest.mark.parametrize("asynchronous", [False, True])
def test_runtime_default_keeps_legacy_lookup(monkeypatch, asynchronous):
    from datetime import date
    from langchain_core.messages import AIMessage
    from app.agents.planner_agent import runtime
    from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
    from app.agents.planner_agent.contracts import PlannerRequest, TripPlanningBrief
    from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
    calls = []
    def respond(request):
        calls.append(request)
        if request.url.path == "/v1/geocode/search":
            assert request.url.params["type"] == "city"
            return httpx.Response(200, json={"results": [{"place_id": "city"}]})
        assert request.url.path == "/v2/places"
        assert len(request.url.params["categories"].split(",")) > 1
        return httpx.Response(200, json={"features": [{"properties": {
            "place_id": "one", "name": NAME, "address_line1": "12 Harbor Road",
            "address_line2": "Sample City", "lat": 12.3, "lon": 45.6}}]})
    transport = httpx.MockTransport(respond)
    geo = GeoapifyPlacesAdapter(api_key="synthetic", transport=transport, async_transport=transport)
    brief = TripPlanningBrief("trip", "Trip", DEST, date(2026, 1, 1), date(2026, 1, 1), "USD", 1)
    request = PlannerRequest("trip", "member", "Visit a museum")
    seen = []
    def create(**kwargs):
        assert not kwargs["research_router"].exact_lookup_enabled
        from app.agents.planner_agent.tools import build_planner_tools
        tools = {t.name: t for t in build_planner_tools(workspace=kwargs["workspace"],
            trip_reader=trips, place_reader=reader, research_router=kwargs["research_router"])}
        class Agent:
            def invoke(self, inputs, **kw):
                assert tools["get_place_details"].invoke({"candidate_name": NAME})["navigable"]
                seen.append(True)
                return {"messages": [AIMessage(content="Done")]}
            async def ainvoke(self, inputs, **kw):
                assert (await tools["get_place_details"].ainvoke({"candidate_name": NAME}))["navigable"]
                seen.append(True)
                return {"messages": [AIMessage(content="Done")]}
        return Agent(), ()
    monkeypatch.setattr(runtime, "create_planner_agent", create)
    reader = InMemoryPlaceEvidenceReader({})
    trips = InMemoryTripFactsReader({"trip": brief}, {"trip": {"member"}})
    kwargs = dict(model=None, trip_reader=trips, place_reader=reader, geo_provider=geo)
    if asynchronous:
        asyncio.run(runtime.run_planner_agent_async(request, **kwargs))
    else:
        runtime.run_planner_agent(request, **kwargs)
    assert seen == [True]
    assert [r.url.path for r in calls] == ["/v1/geocode/search", "/v2/places"]
