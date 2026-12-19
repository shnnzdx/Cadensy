"""Deterministic, zero-paid comparison for PA-05D.1. No real model is constructed."""
import asyncio
from datetime import date
import json
from pathlib import Path
from collections import Counter
from unittest.mock import patch

import httpx

from app.agents.planner_agent import runtime
from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
from app.agents.planner_agent.contracts import GoalRequirement, PlannerRequest, TripPlanningBrief
from app.agents.planner_agent.planning_reliability import PlanningReliability
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.tools import build_planner_tools

DESTINATION = "Harbor City, Exampleland"
NAMES = ("Civic Museum", "Harbor Library")


def fixture(*, names=NAMES, public=None, budget=None, handler=None, asynchronous=False,
            variant="C", script=True, cancel_event=None, private_interests=(), driver=None, local_places=(),
            observer=None, controlled=False, activity_only=False, interests=(), travel_style=None,
            goal="Plan a visit", evidence_planning=False, semantic_repair=False,
            web_search_providers=(), web_extract_providers=(), routing_provider=None,
            requirements_override=None, destination=DESTINATION, protected_secrets=()):
    from app.agents.planner_agent.contracts import AnonymousMemberPreference, PlannerBudget, SoftPreferenceSummary
    requirements = tuple(GoalRequirement("activity", n) for n in names)
    if not activity_only:
        requirements += tuple(GoalRequirement("fact", n, kind) for n in names
                              for kind in ("opening_hours", "price"))
    if requirements_override is not None:
        requirements = requirements_override
    public_requirements = requirements if public is None else tuple(requirements[i] for i in public)
    brief = TripPlanningBrief(trip_id="synthetic-trip", trip_name="Synthetic trip",
        destination=destination, start_date=date(2027, 5, 1), end_date=date(2027, 5, 1),
        currency="USD", participant_count=1,
        soft_preferences=SoftPreferenceSummary(interests=interests, travel_styles=(travel_style,) if travel_style else ()),
        member_preferences=(AnonymousMemberPreference(member_slot="member", interests=private_interests,
                                                     travel_style=travel_style),))
    request = PlannerRequest(trip_id=brief.trip_id, actor_membership_id="actor",
        goal=goal, budget=budget or PlannerBudget(),
        requirements=requirements, public_requirements=public_requirements)
    trips = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"actor"}})
    reader = InMemoryPlaceEvidenceReader({destination: local_places})
    http = []
    def respond(req):
        http.append((req.url.path, req.url.params.get("type")))
        if handler:
            response = handler(req)
            if response is not None:
                return response
        if req.url.path == "/v2/places":
            return httpx.Response(200, json={"features": []})
        if req.url.path == "/v1/geocode/search":
            if req.url.params.get("type") == "city":
                return httpx.Response(200, json={"results": [{"place_id": "city"}]})
            name = req.url.params["text"].split(", ")[0]
            if name not in names:
                return httpx.Response(200, json={"results": []})
            i = names.index(name) + 1
            return httpx.Response(200, json={"results": [{"place_id": str(i), "name": name,
                "city": destination.split(", ")[0], "country": destination.split(", ")[-1], "street": f"Road {i}",
                "formatted": f"{i} Road {i}, {destination}", "lat": 40+i/100,
                "lon": -70, "result_type": "building"}]})
        raise AssertionError("Unexpected synthetic endpoint")
    transport = httpx.MockTransport(respond)
    geo = GeoapifyPlacesAdapter(api_key="offline", transport=transport, async_transport=transport)
    seen = {}
    class Policy(PlanningReliability):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.reserve_enabled = variant == "C"
    def create(**kwargs):
        ws, router, life = kwargs["workspace"], kwargs["research_router"], kwargs["lifecycle"]
        tools = {t.name: t for t in build_planner_tools(workspace=ws, trip_reader=trips,
            place_reader=reader, research_router=router, lifecycle=life, observer=kwargs.get("observer"))}
        seen.update(workspace=ws, router=router, life=life, results=[], first_draft=None,
                    validations=0, repeated=0, blocked=0, signatures=set())
        class Script:
            def turn(self):
                life.model_usage.reserve_attempt(role="main", max_role_calls=request.budget.max_model_calls,
                                                max_total_calls=None)
                life.model_usage.record_success(role="main", est_input_tokens=0, est_output_tokens=0,
                    reported_input_tokens=None, reported_output_tokens=None, latency_ms=0)
                return life.model_usage.main_model_attempts
            def collect(self, name, args, result, turn):
                signature = (name, json.dumps(args, sort_keys=True))
                seen["repeated"] += int(signature in seen["signatures"])
                seen["signatures"].add(signature)
                seen["results"].append((name, result))
                seen["blocked"] += int(result.get("status") in {"blocked", "budget_exceeded"})
                if name == "update_draft_itinerary" and result.get("status") == "draft_updated":
                    seen["first_draft"] = seen["first_draft"] or turn
                if name == "validate_draft_itinerary":
                    seen["validations"] += 1
                return result
            def steps(self, message):
                ids = {}
                guided = "Reserve the last three decisions" in message
                if guided:
                    raw = message.split("Required public entity resolution: ", 1)[1].split("\n", 1)[0]
                    ids = {r["name"]: r["place_id"] for r in json.loads(raw) if r["place_id"]}
                for turn in range(1, 13):
                    actual = self.turn()
                    assert actual == turn
                    if turn <= 9:
                        query_turn = min(turn, 6)
                        name, args = "search_places", {"query": f"museum galleries district {query_turn}", "category": "museum"}
                    elif guided and turn == 12:
                        name, args = "submit_planner_outcome", {"status": "incomplete", "summary": "Required facts remain unknown."}
                    elif (guided and turn == 10) or turn == 12:
                        if ids:
                            name, args = "update_draft_itinerary", {"stops": [
                                {"day": 1, "place_id": pid, "start_hour": 9+i*2}
                                for i, pid in enumerate(ids.values())]}
                        else:
                            continue
                    elif guided and turn == 11:
                        name, args = "validate_draft_itinerary", {}
                    else:
                        name, args = "get_place_details", {"candidate_name": names[turn-10]}
                    result = yield name, args, turn
                    if name == "get_place_details" and result.get("navigable"):
                        ids[args["candidate_name"]] = result["matched_place_id"]
            def invoke(self, inputs, **kwargs):
                if driver:
                    driver(tools, ws, router, life, inputs["messages"][0][1])
                    return {"messages": []}
                gen = self.steps(inputs["messages"][0][1])
                try:
                    step = next(gen)
                    while True:
                        name, args, turn = step
                        result = self.collect(name, args, tools[name].invoke(args), turn)
                        step = gen.send(result)
                except StopIteration:
                    return {"messages": []}
            async def ainvoke(self, inputs, **kwargs):
                if driver:
                    import inspect
                    result = driver(tools, ws, router, life, inputs["messages"][0][1])
                    if inspect.isawaitable(result):
                        await result
                    return {"messages": []}
                gen = self.steps(inputs["messages"][0][1])
                try:
                    step = next(gen)
                    while True:
                        name, args, turn = step
                        result = self.collect(name, args, await tools[name].ainvoke(args), turn)
                        step = gen.send(result)
                except StopIteration:
                    return {"messages": []}
        return Script(), ()
    kwargs = dict(model=None, trip_reader=trips, place_reader=reader, geo_provider=geo,
        exact_lookup_enabled=True, planning_reliability_enabled=variant != "A",
        protected_secrets=protected_secrets)
    if controlled:
        kwargs["controlled_draft_enabled"] = True
    if evidence_planning:
        kwargs["evidence_planning_enabled"] = True
        kwargs["semantic_repair_enabled"] = semantic_repair
    if web_search_providers or web_extract_providers or routing_provider:
        kwargs.update(web_search_providers=web_search_providers,
                      web_extract_providers=web_extract_providers, routing_provider=routing_provider)
    if cancel_event is not None:
        kwargs["cancel_event"] = cancel_event
    if observer is not None:
        kwargs["observer"] = observer
    with patch.object(runtime, "create_planner_agent", create), patch.object(runtime, "PlanningReliability", Policy):
        if not script:
            return request, kwargs, seen, http
        result = (asyncio.run(runtime.run_planner_agent_async(request, **kwargs)) if asynchronous
                  else runtime.run_planner_agent(request, **kwargs))
    ws, router = seen["workspace"], seen["router"]
    metrics = result.metrics
    return {"variant": variant, "resolved": len([n for n in dict.fromkeys(names) if any(
                p.name == n and ws.evidence_store.is_place_eligible(p.place_id)
                for p in ws.evidence_by_place_id.values())]),
        "http_requests": len(http), "place_queries": router.usage.place_queries,
        "fallback_queries": router.usage.place_fallback_queries,
        "web_searches": metrics.web_search_requests, "web_extracts": metrics.web_extract_requests,
        "routes": metrics.route_queries, "main_attempts": metrics.main_model_attempts,
        "tool_calls": metrics.tool_calls, "termination": metrics.termination_reason.value,
        "first_draft_turn": seen["first_draft"], "blocked": seen["blocked"],
        "duplicate_tool_requests": seen["repeated"],
        "duplicates_prevented": sum(e.get("reason_code") == "REPEATED_BLOCKED_REQUEST"
                          for e in metrics.reliability_diagnostics),
        "validation_tool_calls": seen["validations"], "final_valid": result.validation.is_valid,
        "completion": result.status.value, "metrics": metrics, "workspace": ws,
        "results": seen["results"], "http": http, "result": result,
        "controller": getattr(router, "draft_progression", None),
        "progression_events": list(getattr(router, "draft_progression", None).events)
            if getattr(router, "draft_progression", None) else []}


def comparison():
    keys = ("variant", "resolved", "http_requests", "place_queries", "fallback_queries",
            "web_searches", "web_extracts", "routes", "main_attempts", "tool_calls", "termination",
            "first_draft_turn", "duplicate_tool_requests", "duplicates_prevented", "blocked",
            "validation_tool_calls", "final_valid", "completion")
    return [{k: r[k] for k in keys} for r in (fixture(variant=v) for v in ("A", "B", "C"))]


def historical_trace():
    """Read only the sanitized PA-05D record. Original arguments are unavailable."""
    root = Path(__file__).resolve().parents[1] / "reports/pa05d_chicago_l01_live_v1"
    actions = [json.loads(line) for line in (root / "actions.jsonl").read_text(encoding="utf8").splitlines()]
    http = json.loads((root / "http_diagnostics.json").read_text(encoding="utf8"))
    return {
        "tool_requests": dict(Counter(e["payload"].get("tool_name", "unknown") for e in actions
                                      if e["event_type"] == "tool_call_requested")),
        "tool_results": dict(Counter(
            f"{e['payload'].get('tool_name', 'unknown')}:{e['payload'].get('result_status', 'none')}"
            for e in actions if e["event_type"] == "tool_call_finished")),
        "http_stages": dict(Counter(e["stage"] for e in http)),
        "model_attempts": sum(e["event_type"] == "model_attempt_started" for e in actions),
        "validation_tool_events": sum(e["event_type"] == "validation_completed" for e in actions),
    }


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--historical", action="store_true")
    args = parser.parse_args()
    print(json.dumps(historical_trace() if args.historical else comparison(), indent=2))
