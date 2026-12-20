"""Run-local measurement regressions; all HTTP is controlled by MockTransport."""
import asyncio
import json
import threading

import httpx
import pytest

from app.agents.planner_agent import execution_measurements as measurement
from app.agents.planner_agent.contracts import PlannerBudget, PlannerRequest, ResearchBudget
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from app.agents.planner_agent.lifecycle import ModelUsageAccounting
from app.agents.planner_agent.optimization import optimize_itinerary
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter, ProviderError
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.runtime import build_deepseek_chat_model, run_planner_agent_async
from app.agents.planner_agent.validator import validate_draft_itinerary
from evals.planner import pa05g3_eval as g3
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_cases import FrozenPlaceReader, FrozenTripReader
from evals.planner.pa05g1_eval import ENDPOINT
from tests.test_planner_pa03d_repair import setup_case


def test_sync_discovery_measures_logical_operations_not_wire_attempts_or_cache_hits():
    def handler(request):
        if request.url.path.endswith("/geocode/search"):
            return httpx.Response(200, json={"results": [{"place_id": "synthetic-private-id"}]})
        return httpx.Response(200, json={"features": []})

    collector = measurement.ExecutionMeasurements()
    adapter = collector.timed_provider(GeoapifyPlacesAdapter(api_key="synthetic-secret", transport=httpx.MockTransport(handler)))
    with network_fence() as blocked, collector.activate(), capture_http_diagnostics() as events:
        for _ in range(2):
            assert not adapter.search_places(destination="synthetic-private-destination")
    assert not blocked
    actual = collector.snapshot()
    assert actual["provider_calls"] == 2
    assert actual["provider_http_attempts"] == len(events) == 3
    assert actual["provider_http_by_stage"] == {"geocoding": 1, "places": 2}
    assert actual["provider_cache_hits"] == 1 and actual["cache_hits"] is None
    assert actual["provider_failures"] == actual["provider_http_failures"] == 0
    assert actual["provider_call_ms"] >= actual["provider_wall_ms"] > 0
    assert "synthetic-" not in json.dumps(actual)


@pytest.mark.parametrize("failure,wire_failures", [("rate_limit", 1), ("timeout", 1), ("malformed_success", 0)])
def test_async_provider_operation_failure_is_distinct_from_http_failure(failure, wire_failures):
    def handler(request):
        if failure == "rate_limit":
            return httpx.Response(429, json={"error": "synthetic-sensitive-message"})
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic-sensitive-message", request=request)
        return httpx.Response(200, json={"features": []})

    collector = measurement.ExecutionMeasurements()
    adapter = collector.timed_provider(GeoapifyRoutingAdapter(api_key="synthetic-key", async_transport=httpx.MockTransport(handler)))

    async def go():
        from app.agents.planner_agent.contracts import TransportMode
        with pytest.raises(ProviderError):
            await adapter.aget_route(origin_place_id="a", destination_place_id="b", origin_lat=40,
                origin_lon=-8, destination_lat=40.1, destination_lon=-8.1, mode=TransportMode.WALK)

    with network_fence() as blocked, collector.activate():
        asyncio.run(go())
    assert not blocked
    actual = collector.snapshot()
    assert actual["provider_calls"] == 1
    assert actual["provider_failures"] == 1
    assert actual["provider_http_attempts"] == 1
    assert actual["provider_http_failures"] == wire_failures
    assert actual["provider_calls_inflight"] == actual["provider_http_inflight"] == 0
    assert "synthetic-" not in json.dumps(actual)


def test_cancelled_http_attempt_is_visible_before_completion_and_counted_once():
    collector = measurement.ExecutionMeasurements()

    async def go():
        entered = asyncio.Event()

        async def handler(request):
            entered.set()
            await asyncio.Event().wait()

        adapter = collector.timed_provider(GeoapifyPlacesAdapter(api_key="synthetic-key",
            async_transport=httpx.MockTransport(handler)))
        task = asyncio.create_task(adapter.asearch_places(destination="synthetic-private-destination"))
        await entered.wait()
        in_progress = collector.snapshot()
        assert in_progress["provider_calls"] == in_progress["provider_calls_inflight"] == 1
        assert in_progress["provider_http_attempts"] == in_progress["provider_http_inflight"] == 1
        assert in_progress["provider_http_failures"] == 0
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    with network_fence() as blocked, collector.activate():
        asyncio.run(go())
    assert not blocked
    actual = collector.snapshot()
    assert actual["provider_calls"] == actual["provider_http_attempts"] == 1
    assert actual["provider_failures"] == actual["provider_http_failures"] == 1
    assert actual["provider_calls_inflight"] == actual["provider_http_inflight"] == 0


def test_overlapping_sync_and_async_provider_intervals_use_union_for_wall_time(monkeypatch):
    # Controlled clock avoids scheduler-dependent sleep assertions. Async starts
    # at 0, thread starts at 1, snapshot at 2, thread ends at 3, async ends at 4.
    now = [0.0]
    monkeypatch.setattr(measurement, "perf_counter", lambda: now[0])
    collector = measurement.ExecutionMeasurements()
    entered_sync, release_sync = threading.Event(), threading.Event()

    async def go():
        entered_async, release_async = asyncio.Event(), asyncio.Event()

        class Provider:
            async def asearch(self):
                entered_async.set()
                await release_async.wait()

            def search(self):
                assert measurement.current_measurements() is collector
                entered_sync.set()
                assert release_sync.wait(5)

        adapter = collector.timed_provider(Provider())
        async_call = asyncio.create_task(adapter.asearch())
        await entered_async.wait()
        now[0] = 1
        sync_call = asyncio.create_task(asyncio.to_thread(adapter.search))
        assert await asyncio.to_thread(entered_sync.wait, 5)
        now[0] = 2
        partial = collector.snapshot()
        assert partial["provider_calls_inflight"] == 2
        assert partial["provider_call_ms"] == 3000
        assert partial["provider_wall_ms"] == 2000
        now[0] = 3
        release_sync.set()
        await sync_call
        now[0] = 4
        release_async.set()
        await async_call

    with collector.activate():
        asyncio.run(go())
    actual = collector.snapshot()
    assert actual["provider_calls"] == 2
    assert actual["provider_call_ms"] == 6000
    assert actual["provider_wall_ms"] == 4000
    assert actual["provider_calls_inflight"] == 0
    assert measurement.current_measurements() is None


def test_canonical_model_ledger_reports_partial_usage_without_fabrication():
    collector = measurement.ExecutionMeasurements()
    absent = collector.snapshot()
    assert absent["main_attempts"] is absent["input_tokens_reported"] is None
    usage = ModelUsageAccounting()
    collector.bind_usage(model_snapshot=usage.measurement_snapshot)
    assert collector.snapshot()["main_attempts"] == 0
    usage.reserve_attempt(role="main", max_role_calls=None, max_total_calls=None)
    partial = collector.snapshot()
    assert partial["main_attempts"] == partial["model_attempts_inflight"] == 1
    assert partial["input_tokens_reported"] is None and not partial["token_usage_complete"]
    usage.record_success(role="main", est_input_tokens=10, est_output_tokens=3,
        reported_input_tokens=23, reported_output_tokens=7, latency_ms=42)
    assert usage.token_usage_complete
    usage.reserve_attempt(role="main", max_role_calls=None, max_total_calls=None)
    assert not usage.token_usage_complete
    usage.record_failure(est_input_tokens=20, latency_ms=21)
    partial = collector.snapshot()
    assert partial["main_attempts"] == 2 and partial["failed_model_attempts"] == 1
    assert partial["model_ms"] == 63 and partial["model_attempts_inflight"] == 0
    assert partial["input_tokens_reported"] == 23 and partial["output_tokens_reported"] == 7
    assert not partial["token_usage_complete"]


def test_direct_optimizer_validator_and_repair_are_measured_at_execution_seam():
    _, problem, draft, _, _, _, tools = setup_case("opening")
    collector = measurement.ExecutionMeasurements()
    with collector.activate():
        optimize_itinerary(problem, use_solver=False)
        validate_draft_itinerary(brief=problem.brief, draft=draft, verified_places=problem.places)
        direct = collector.snapshot()
        assert direct["optimization_calls"] == direct["validation_calls"] == 1
        assert direct["optimization_call_ms"] > 0 and direct["validation_call_ms"] > 0
        assert direct["repair_calls"] == 0
        response = tools["repair_itinerary"].invoke({"use_solver": False})
        assert response["status"] == "accepted"
    actual = collector.snapshot()
    assert actual["optimization_calls"] == 2 and actual["validation_calls"] > 1
    assert actual["repair_calls"] == 1 and actual["repair_call_ms"] > 0
    assert actual["optimization_repair_call_ms"] < actual["optimization_call_ms"] + actual["repair_call_ms"]
    assert actual["provider_calls"] == actual["provider_http_attempts"] == 0


def test_real_controlled_runtime_discovery_and_progression_measurements_match_http_boundary():
    scenario = g3.build_g31_scenarios()["G31-B"]
    collector = measurement.ExecutionMeasurements()
    provider_mock = g3.make_geoapify_mock_transport(scenario)
    model_mock = g3.make_dynamic_deepseek_mock_transport(scenario)
    provider_requests, model_requests = [], []

    def provider_handler(req):
        provider_requests.append(req.url.path)
        return provider_mock.handle_request(req)

    def model_handler(req):
        model_requests.append(req.url.path)
        return model_mock.handle_request(req)

    provider_transport = httpx.MockTransport(provider_handler)
    request = PlannerRequest(trip_id=scenario.brief.trip_id, actor_membership_id="eval-member",
        goal=scenario.goal, requirements=scenario.requirements, public_requirements=scenario.requirements,
        public_planning_interests=scenario.public_planning_interests,
        budget=PlannerBudget(max_model_calls=4, max_tool_calls=12, recursion_limit=120,
            research=ResearchBudget(max_place_queries=10, max_route_queries=10)))

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(model_handler)) as client:
            model = build_deepseek_chat_model(api_key="synthetic-model", model_name=g3.LIVE_MODEL_CONFIG["model"],
                base_url=ENDPOINT, http_async_client=client)
            return await run_planner_agent_async(request, model=model,
                trip_reader=FrozenTripReader(scenario.brief), place_reader=FrozenPlaceReader(()),
                geo_provider=collector.timed_provider(GeoapifyPlacesAdapter(api_key="offline-geoapify-key",
                    transport=provider_transport, async_transport=provider_transport)),
                routing_provider=collector.timed_provider(GeoapifyRoutingAdapter(api_key="offline-geoapify-key",
                    transport=provider_transport, async_transport=provider_transport)),
                **g3.RUNTIME_OPTIONS)

    with network_fence() as blocked, collector.activate():
        result = asyncio.run(go())
    assert not blocked
    actual = collector.snapshot()
    assert result.draft_itinerary
    assert actual["provider_http_attempts"] == len(provider_requests)
    assert actual["provider_http_by_stage"] == {"geocoding": 1, "places": 4, "routing": 2}
    assert actual["provider_calls"] == 6  # four discovery operations, two route operations
    assert actual["provider_cache_hits"] == 3
    assert actual["main_attempts"] == result.metrics.main_model_attempts == len(model_requests)
    assert actual["cache_hits"] == result.metrics.cache_hits
    assert actual["input_tokens_reported"] == result.metrics.input_tokens_reported
    assert actual["optimization_calls"] and actual["validation_calls"] and actual["repair_calls"]
    assert actual["provider_call_ms"] >= actual["provider_wall_ms"] > 0
    assert actual["optimization_call_ms"] > 0 and actual["validation_call_ms"] > 0
    assert actual["provider_calls_inflight"] == actual["provider_http_inflight"] == 0
