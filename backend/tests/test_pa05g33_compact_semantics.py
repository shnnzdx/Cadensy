"""Offline checks of the discovery model boundary and real Planner progression."""
import copy
import hashlib
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pydantic import ValidationError

from app.agents.planner_agent.semantic_refs import SemanticPlaceRefs
from app.agents.planner_agent.tools import CompactSemanticArgs, expand_compact_semantics
from evals.planner import pa05g3_eval as g
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05g1_eval import _mock_chat_completion


def long_scenario(cid):
    """Use recorded public IDs where names match, and provider-length IDs elsewhere."""
    scenario = g.build_g31_scenarios()[cid]
    report = Path(__file__).resolve().parents[1] / "evals/reports/pa05g3_2_real_provider_live_v1/summary.json"
    case = json.loads(report.read_text(encoding="utf8"))["cases"][cid]
    recorded = {p["name"].casefold().removeprefix("the "): p["place_id"].removeprefix("geoapify:")
                for p in case["eligible_public_places"]}
    ids = {}

    def raw_id(old, name):
        if old not in ids:
            digest = hashlib.sha512(old.encode()).hexdigest()
            ids[old] = recorded.get(name.casefold().removeprefix("the ")) or (digest + digest)[:100 + len(ids) % 40]
        return ids[old]

    features = copy.deepcopy(scenario.place_features)
    for f in features:
        p = f["properties"]
        p["place_id"] = raw_id(p["place_id"], p["name"])
    exact = copy.deepcopy(scenario.exact_rows_by_query)
    for rows in exact.values():
        for p in rows:
            p["place_id"] = raw_id(p["place_id"], p["name"])
    return replace(scenario, place_features=features, exact_rows_by_query=exact)


@pytest.mark.parametrize("cid", g.EXECUTION_ORDER)
def test_long_ids_install_canonical_drafts_through_real_runtime(cid):
    scenario = long_scenario(cid)
    ids = ["geoapify:" + f["properties"]["place_id"] for f in scenario.place_features]
    assert all(87 <= len(pid) <= 165 for pid in ids)
    seen = []
    inner = g.make_dynamic_deepseek_mock_transport(scenario)

    async def capture(request):
        seen.append(request.content.decode())
        return await inner.handle_async_request(request)

    with network_fence() as attempts:
        ledger = g.SharedExecutionLedger(g.LIVE_BUDGET)
        gate = g.G3CostAndWireGate(ledger=ledger, max_total_calls=9, max_case_calls=3, max_spend_usd=0.2)
        evidence, result = g._execute_one_case(
            scenario=scenario, ledger=ledger, model_gate=gate,
            deepseek_key="offline-deepseek-key", places_key="offline-geoapify-key", routing_key="offline-geoapify-key",
            provider_sync_transport=g.make_geoapify_mock_transport(scenario),
            provider_async_transport=g.make_geoapify_mock_transport(scenario),
            model_async_transport=httpx.MockTransport(capture))
    assert not attempts
    assert evidence["error"] is None
    assert result.draft_itinerary and evidence["user_visible_itinerary"]
    assert evidence["semantic_decisions"]["unexposed_ids_selected"] == []
    assert evidence["routes"]["verified_route_legs"] > 0
    assert all(pid not in body for pid in ids for body in seen)
    assert all(a["place_id"].startswith("geoapify:") for a in evidence["user_visible_itinerary"])
    if cid == "G31-A":
        assert len(evidence["required_anchors_resolved"]) == 2
        assert evidence["required_anchors_preserved"]


def test_reference_resolution_is_atomic_and_rejects_bypass_and_discard():
    ids = ["geoapify:" + "a" * 100, "geoapify:" + "b" * 120]
    ws = SimpleNamespace(semantic_place_refs=SemanticPlaceRefs.create(ids + ids),
        evidence_by_place_id=dict.fromkeys(ids), candidate_decisions={ids[1]: "discarded"},
        evidence_store=SimpleNamespace(is_place_eligible=lambda pid: pid in ids))
    brief = SimpleNamespace(planned_dates=g.build_g31_scenarios()["G31-A"].brief.planned_dates)
    for bad in ("P99", "P02", ids[0], "p01", "P01 "):
        args = CompactSemanticArgs.model_validate({"days": [{"day": 1, "activities": [
            {"id": "P01", "purpose": "Art"}, {"id": bad, "purpose": "Visit"}]}]})
        with pytest.raises(ValueError):
            expand_compact_semantics(args, ws, brief)
        assert ws.candidate_decisions == {ids[1]: "discarded"}
        assert list(ws.evidence_by_place_id) == ids
    args = CompactSemanticArgs.model_validate({"days": [{"day": 1, "activities": [
        {"id": "P01", "purpose": "Art", "duration": 90}]}]})
    days, decisions = expand_compact_semantics(args, ws, brief)
    assert days[0].candidate_place_ids == [ids[0]]
    assert days[0].activity_intents[0].place_id == ids[0] and decisions == []
    with pytest.raises(ValidationError):
        CompactSemanticArgs.model_validate({"days": [{"day": 1, "activities": [{"id": "P01", "oops": 1}]}]})


def test_equivalent_intents_expand_to_the_same_canonical_schedule():
    from app.agents.planner_agent.tools import DiscoverySemanticDayInput
    pid = "geoapify:" + "a" * 120
    ws = SimpleNamespace(semantic_place_refs=SemanticPlaceRefs.create([pid, pid]),
        evidence_by_place_id={pid: object()}, candidate_decisions={},
        evidence_store=SimpleNamespace(is_place_eligible=lambda value: value == pid))
    brief = SimpleNamespace(planned_dates=g.build_g31_scenarios()["G31-A"].brief.planned_dates)
    activity = {"id": "P01", "purpose": "Art", "priority": 3, "duration": 90,
                "uncertainty": "medium", "window": [10, 12]}
    days, _ = expand_compact_semantics(CompactSemanticArgs.model_validate(
        {"days": [{"day": 1, "theme": "Art", "activities": [activity]}]}), ws, brief)
    expected = DiscoverySemanticDayInput.model_validate({
        "day_date": brief.planned_dates[0].isoformat(), "theme": "Art",
        "candidate_place_ids": [pid], "activity_intents": [{"place_id": pid, "purpose": "Art",
        "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium",
        "preferred_start_hour": 10, "preferred_end_hour": 12}]})
    assert days == [expected]
    activity["duration"] = 120
    changed, _ = expand_compact_semantics(CompactSemanticArgs.model_validate(
        {"days": [{"day": 1, "theme": "Art", "activities": [activity]}]}), ws, brief)
    assert changed != days


def test_chicago_provider_article_preserves_requested_anchor_in_observer():
    scenario = long_scenario("G31-A")
    rows = copy.deepcopy(scenario.exact_rows_by_query)
    rows["art institute of chicago"][0]["name"] = "The Art Institute of Chicago"
    features = copy.deepcopy(scenario.place_features)
    for feature in features:
        if feature["properties"]["name"] == "Art Institute of Chicago":
            feature["properties"]["name"] = "The Art Institute of Chicago"
    evidence = g.run_single_offline_scenario(replace(scenario, exact_rows_by_query=rows, place_features=features))
    assert len(evidence["required_anchors_resolved"]) == 2
    assert evidence["required_anchors_preserved"]


def test_sync_and_async_install_same_canonical_schedule():
    from app.agents.planner_agent import (
        PlannerRequest, PlannerBudget, build_deepseek_chat_model, run_planner_agent,
    )
    from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
    from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
    from evals.planner.pa05g1_cases import FrozenPlaceReader, FrozenTripReader

    scenario = long_scenario("G31-B")
    geo = g.make_geoapify_mock_transport(scenario)
    model_transport = g.make_dynamic_deepseek_mock_transport(scenario)
    req = PlannerRequest(trip_id=scenario.brief.trip_id, actor_membership_id="eval-member",
        goal=scenario.goal, requirements=scenario.requirements, public_requirements=scenario.requirements,
        public_planning_interests=scenario.public_planning_interests,
        budget=PlannerBudget(max_model_calls=3, max_tool_calls=12, recursion_limit=120))
    with network_fence() as attempts, httpx.Client(transport=model_transport) as client:
        model = build_deepseek_chat_model(api_key="offline-deepseek-key", model_name="deepseek-flash",
            base_url=g.ENDPOINT, http_client=client, max_output_tokens=2048, thinking_mode="disabled")
        sync = run_planner_agent(req, model=model, trip_reader=FrozenTripReader(scenario.brief),
            place_reader=FrozenPlaceReader(()),
            geo_provider=GeoapifyPlacesAdapter(api_key="offline-geoapify-key", transport=geo, async_transport=geo),
            routing_provider=GeoapifyRoutingAdapter(api_key="offline-geoapify-key", transport=geo, async_transport=geo),
            **g.RUNTIME_OPTIONS)
    async_evidence = g.run_single_offline_scenario(scenario)
    assert not attempts and sync.draft_itinerary
    sync_ids = [a.place_id for d in sync.draft_itinerary.days for a in d.activities]
    assert set(sync_ids) == {a["place_id"] for a in async_evidence["user_visible_itinerary"]}


def test_unfilled_needs_remain_unresolved():
    scenario = long_scenario("G31-B")
    inner = g.make_dynamic_deepseek_mock_transport(scenario)
    calls = []

    async def handler(request):
        response = await inner.handle_async_request(request)
        calls.append(1)
        if len(calls) != 1:
            return response
        data = response.json()
        fn = data["choices"][0]["message"]["tool_calls"][0]["function"]
        args = json.loads(fn["arguments"])
        args["days"][0]["unfilled"] = ["Confirm requested accessibility information"]
        fn["arguments"] = json.dumps(args)
        return httpx.Response(200, json=data)

    with network_fence() as attempts:
        ledger = g.SharedExecutionLedger(g.LIVE_BUDGET)
        gate = g.G3CostAndWireGate(ledger=ledger, max_total_calls=9, max_case_calls=3, max_spend_usd=0.2)
        evidence, _ = g._execute_one_case(scenario=scenario, ledger=ledger, model_gate=gate,
            deepseek_key="offline-deepseek-key", places_key="offline-geoapify-key", routing_key="offline-geoapify-key",
            provider_sync_transport=g.make_geoapify_mock_transport(scenario),
            provider_async_transport=g.make_geoapify_mock_transport(scenario),
            model_async_transport=httpx.MockTransport(handler))
    assert not attempts
    assert "UNFILLED_PLANNING_NEEDS" in evidence["validation_error_codes"]
    assert not evidence["validation_is_valid"]


def test_valid_json_invalid_schema_never_installs_a_draft():
    scenario = long_scenario("G31-B")
    calls = []

    async def handler(request):
        calls.append(1)
        return _mock_chat_completion(tool_calls=[{
            "id": f"schema_{len(calls)}", "name": "update_planning_skeleton",
            "args": {"days": [{"day": 1, "activities": [{"id": "P01"}]}]},
        }])

    with network_fence() as attempts:
        ledger = g.SharedExecutionLedger(g.LIVE_BUDGET)
        gate = g.G3CostAndWireGate(ledger=ledger, max_total_calls=9, max_case_calls=3, max_spend_usd=0.2)
        evidence, _ = g._execute_one_case(scenario=scenario, ledger=ledger, model_gate=gate,
            deepseek_key="offline-deepseek-key", places_key="offline-geoapify-key", routing_key="offline-geoapify-key",
            provider_sync_transport=g.make_geoapify_mock_transport(scenario),
            provider_async_transport=g.make_geoapify_mock_transport(scenario),
            model_async_transport=httpx.MockTransport(handler))
    assert not attempts and len(calls) <= 3
    assert not evidence["user_visible_itinerary"] and not evidence["validation_is_valid"]


@pytest.mark.parametrize("recover", [True, False])
def test_truncated_response_compacts_actual_second_request(recover):
    scenario = long_scenario("G31-A")
    good = g.make_dynamic_deepseek_mock_transport(scenario)
    requests = []

    async def handler(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) == 1 or not recover:
            response = _mock_chat_completion(tool_calls=[{
                "id": f"broken_{len(requests)}", "name": "update_planning_skeleton", "args": {}}])
            data = response.json()
            data["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"] = (
                '{"days":[{"activities":[{"purpose":"' + "x" * 16000)
            data["choices"][0]["finish_reason"] = "length"
            data["usage"]["completion_tokens"] = 2048
            data["usage"]["total_tokens"] = data["usage"]["prompt_tokens"] + 2048
            return httpx.Response(200, json=data)
        return await good.handle_async_request(request)

    with network_fence() as attempts:
        ledger = g.SharedExecutionLedger(g.LIVE_BUDGET)
        gate = g.G3CostAndWireGate(ledger=ledger, max_total_calls=9, max_case_calls=3, max_spend_usd=0.2)
        evidence, _ = g._execute_one_case(scenario=scenario, ledger=ledger, model_gate=gate,
            deepseek_key="offline-deepseek-key", places_key="offline-geoapify-key", routing_key="offline-geoapify-key",
            provider_sync_transport=g.make_geoapify_mock_transport(scenario),
            provider_async_transport=g.make_geoapify_mock_transport(scenario),
            model_async_transport=httpx.MockTransport(handler))
    assert not attempts
    second = requests[1]["messages"]
    call = next(c for m in second for c in m.get("tool_calls", []) if c["id"] == "broken_1")
    reply = next(m for m in second if m.get("tool_call_id") == "broken_1")
    assert json.loads(call["function"]["arguments"]) == {}
    assert "output limit" in reply["content"]
    assert "x" * 100 not in json.dumps(second)
    assert evidence["invalid_tool_diagnostics"][0]["parse_category"] == "likely_truncation"
    assert evidence["invalid_tool_diagnostics"][0]["reported_output_tokens"] == 2048
    if recover:
        assert evidence["user_visible_itinerary"]
        assert evidence["invalid_tool_diagnostics"][0]["outcome"] == "response_received"
    else:
        assert len(requests) == 2
        assert evidence["termination_reason"] == "invalid_tool_call_unrecovered"
        assert evidence["invalid_tool_diagnostics"][-1]["outcome"] == "stopped"
