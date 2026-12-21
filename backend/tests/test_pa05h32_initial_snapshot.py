"""Bind projected preferences to the runtime's initial authorized brief."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Event

import httpx
import pytest

from app.agents.planner_agent.capabilities import CadensyPlaceCacheReader, SqlAlchemyTripFactsReader
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.runtime import build_deepseek_chat_model
from app.db.models import Plan
from app.domain.plans import planner_integration as integration
from app.jobs.planning_generation import execute_claim
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_eval import _mock_chat_completion
from evals.planner.pa05g3_eval import (
    _extract_authorized_context_from_llm_body, build_g31_scenarios, make_geoapify_mock_transport)
from tests.test_pa04c_generation_lifecycle import claim, enqueue
from tests.test_pa05h32_preference_projection import _custom, _named, _trip_and_members
from tests.test_planner_pa04b_integration import product


@pytest.mark.parametrize("case", ["remove_must", "remove_preferred", "revoke_provider",
    "revoke_model", "remove_interest", "revoke_interest", "unchanged"])
def test_initial_projection_cannot_outlive_its_authorized_snapshot(product, monkeypatch, case):
    name, topic = "Canary Museum", "Canary Custom Interest"
    intent = "prefer_to_visit" if case == "remove_preferred" else "must_visit"
    places = [_named(name, intent, True, True)]
    scenario = _trip_and_members(product, [_custom(topic, True)], [_custom("Other private canary")], places)
    factory, client, headers, trip, _ = scenario
    ready, resume = Event(), Event()
    model_wire, provider_wire, results = [], [], []
    changed_plan_state = None
    def plan_state():
        with factory() as db:
            plan = db.get(Plan, trip["plan_id"])
            return (plan.revision, plan.itinerary_revision, plan.planning_publication, plan.needs_refresh)
    base = build_g31_scenarios()["G31-A"]
    row = dict(base.exact_rows_by_query["art institute of chicago"][0])
    row["name:alt"] = name
    fixture = make_geoapify_mock_transport(replace(base, exact_rows_by_query={name.casefold(): [row]}),
                                          expected_api_key="fixture")

    def provider(request):
        provider_wire.append((str(request.url), request.content))
        if request.url.path == "/v2/place-details":
            features = [f for f in base.place_features
                        if f["properties"]["place_id"] == request.url.params.get("id")]
            return httpx.Response(200, json={"type":"FeatureCollection", "features":features})
        return fixture.handle_request(request)

    def model(request):
        model_wire.append(request.content)
        turn = len(model_wire)
        if turn == 1:
            ctx = _extract_authorized_context_from_llm_body(request.content)
            rows = [*ctx.get("required_anchors", []), *ctx.get("optional_shortlist", [])]
            ids = list(dict.fromkeys(r["place_id"] for r in rows))[:2]
            if ids:
                return _mock_chat_completion(tool_calls=[{"id":"skeleton", "name":"update_planning_skeleton",
                    "args":{"days":[{"day":1, "activities":[{"id":p, "purpose":"Visit a venue",
                        "duration":60, "uncertainty":"medium"} for p in ids]}]}}])
            return _mock_chat_completion(content="No candidates.")
        if turn == 2:
            return _mock_chat_completion(tool_calls=[{"id":"finish", "name":"submit_planner_outcome",
                "args":{"status":"incomplete", "summary":"Review"}}])
        return _mock_chat_completion(content="Done.")

    sync = httpx.Client(transport=httpx.MockTransport(model))
    asynchronous = httpx.AsyncClient(transport=httpx.MockTransport(model))
    transport = httpx.MockTransport(provider)
    def compose(f):
        return dict(model=build_deepseek_chat_model(api_key="fixture", http_client=sync,
                http_async_client=asynchronous), trip_reader=SqlAlchemyTripFactsReader(f),
            place_reader=CadensyPlaceCacheReader(f),
            geo_provider=GeoapifyPlacesAdapter(api_key="fixture", transport=transport, async_transport=transport),
            routing_provider=GeoapifyRoutingAdapter(api_key="fixture", transport=transport, async_transport=transport),
            **integration.product_planner_options())

    original = integration.run_planner_agent_async
    async def paused(request, **kwargs):
        # Integration has already projected snapshot A. The runtime has not
        # yet read its initial brief or installed its outbound guard.
        ready.set()
        assert await asyncio.to_thread(resume.wait, 20)
        result = await original(request, **kwargs)
        results.append(result)
        return result

    monkeypatch.setattr(integration, "compose_next", compose)
    monkeypatch.setattr(integration, "run_planner_agent_async", paused)
    try:
        with network_fence() as blocked, ThreadPoolExecutor(max_workers=1) as pool:
            run = enqueue(scenario, "initial-snapshot-test")
            future = pool.submit(execute_claim, factory, claim(factory), "worker-one", Event())
            try:
                assert ready.wait(20)
                if case != "unchanged":
                    updated_places = places if case not in ("remove_must", "remove_preferred") else []
                    if case == "revoke_provider":
                        updated_places = [{**places[0], "provider_lookup":False}]
                    if case == "revoke_model":
                        updated_places = [{**places[0], "model_disclosure":False}]
                    interests = [] if case == "remove_interest" else [_custom(topic, case != "revoke_interest")]
                    response = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=headers, json={
                        "currency":"USD", "interest_selections":interests, "place_requests":updated_places,
                        "hard_constraints_confirmation":"none"})
                    assert response.status_code == 200, response.text
                    changed_plan_state = plan_state()
            finally:
                resume.set()
            future.result(timeout=40)
    finally:
        sync.close()
        asyncio.run(asynchronous.aclose())
    assert not blocked
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
    with factory() as db:
        published = bool(db.get(Plan, trip["plan_id"]).planning_publication)
    if case == "unchanged":
        assert status["state"] == "succeeded" and published, (status, [r.blockers for r in results],
            [r.completion_checks for r in results], len(model_wire), len(provider_wire))
        assert any(name.encode() in body and topic.encode() in body for body in model_wire)
        assert any("canary+museum" in url.casefold() for url, _ in provider_wire)
    else:
        model_name = any(name.encode() in b for b in model_wire)
        model_topic = any(topic.encode() in b for b in model_wire)
        provider_canary = any("canary+museum" in url.casefold() or name.encode() in body for url, body in provider_wire)
        assert not model_wire and not provider_wire, (
            case, len(model_wire), len(provider_wire), model_name, model_topic, provider_canary)
        assert status["safe_reason_code"] == "STALE_INPUT" and not published, status
        assert plan_state() == changed_plan_state
