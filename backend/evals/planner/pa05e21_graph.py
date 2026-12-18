"""Offline real-graph exercise with a scripted chat model and mock HTTP only."""
from contextlib import contextmanager
from dataclasses import replace
import json
import socket
from unittest.mock import patch

import httpx
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import Field

from app.agents.planner_agent import runtime
from .pa05d1_offline import fixture, NAMES, DESTINATION
from app.agents.planner_agent.providers import DeepSeekSearchAdapter, DeepSeekFetchAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from .pa05e3_config import runtime_options
from . import live_baseline as live
from app.agents.planner_agent.capabilities import InMemoryTripFactsReader
from app.agents.planner_agent.contracts import HardConstraintSpec, FlexibleConstraintSpec
from app.agents.planner_agent import EvaluationObserver
from .pa05e21_semantics import user_windows_from_brief


class MockProviderHTTP:
    """Exercise the production adapters using local HTTP response shapes."""
    def __init__(self, names, city, fault=None):
        self.names, self.city, self.requests, self.fault = names, city, [], fault
        transport = httpx.MockTransport(self.respond)
        common = dict(api_key="offline-placeholder", transport=transport, async_transport=transport)
        self.search = DeepSeekSearchAdapter(**common)
        self.fetch = DeepSeekFetchAdapter(**common)
        self.route = GeoapifyRoutingAdapter(**common)

    def respond(self, request):
        path = request.url.path
        self.requests.append(path)
        if path == "/v1/tools/search":
            if self.fault == "timeout":
                raise httpx.ReadTimeout("Synthetic timeout", request=request)
            query = json.loads(request.content)["query"]
            name = next((n for n in self.names if n in query), None)
            rows = [{"title": name, "url": f"https://museum.example.org/place/{self.names.index(name)}",
                     "snippet": "Public visitor information"}] if name else []
            return httpx.Response(200, json={"results": rows})
        if path == "/v1/tools/fetch":
            url = json.loads(request.content)["url"]
            name = self.names[int(url.rsplit("/", 1)[1])]
            return httpx.Response(200, json={"title": name, "content":
                f"{name}, {self.city}\n{name} daily 08:00-20:00\n{name} adult admission USD 12 per person"})
        if path == "/v1/routing":
            return httpx.Response(200, json={"features": [{"properties": {"distance": 1000, "time": 900}}]})
        raise AssertionError("Unexpected mock endpoint")


@contextmanager
def network_fence():
    attempts = []
    connect, connect_ex, dns = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo
    def check(host):
        if host not in (None, "localhost", "127.0.0.1", "::1"):
            attempts.append("blocked")
            raise AssertionError("External network forbidden")
    def guarded(sock, address):
        check(address[0] if isinstance(address, tuple) else "non-IP")
        return connect(sock, address)
    def guarded_ex(sock, address):
        check(address[0] if isinstance(address, tuple) else "non-IP")
        return connect_ex(sock, address)
    def guarded_dns(host, *a, **kw):
        check(host)
        return dns(host, *a, **kw)
    with patch.object(socket.socket, "connect", guarded), patch.object(socket.socket, "connect_ex", guarded_ex), \
         patch.object(socket, "getaddrinfo", guarded_dns):
        yield attempts


class ScriptedChat(BaseChatModel):
    scenario: str
    day: str = "2027-05-01"
    names: tuple = NAMES
    destination: str = DESTINATION
    calls: int = 0
    observations: list = Field(default_factory=list, exclude=True)
    schemas: dict = Field(default_factory=dict, exclude=True)
    intent_snapshots: list = Field(default_factory=list, exclude=True)

    @property
    def _llm_type(self):
        return "offline-script"

    def bind_tools(self, tools, **kwargs):
        self.schemas.update({t.name: t.args_schema.model_json_schema() for t in tools if hasattr(t, "args_schema")
                             and t.args_schema is not None})
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        content = "\n".join(str(m.content) for m in messages)
        tool_content = "\n".join(str(m.content) for m in messages if isinstance(m, ToolMessage))
        self.observations.append({"draft_visible": "Draft schedule (review only)" in content,
            "intent_visible": "Planning intents (model proposals)" in content,
            "feedback_visible": "planning_feedback" in tool_content,
            "duplicate_block_visible": "RESEARCH_ALREADY_ATTEMPTED" in tool_content,
            "validation_visible": "Last Validation:" in content,
            "budget_visible": "Remaining research budget:" in content})
        rows = []
        for m in messages:
            if "Required public entity resolution: " in str(m.content):
                rows = json.loads(str(m.content).split("Required public entity resolution: ", 1)[1].split("\n")[0])
                break
        ids = [r["place_id"] for r in rows if r["place_id"]]
        if self.calls == 1 and len(ids) == 2:
            windows = (9, 9) if self.scenario == "C" else (9, 13)
            args = {"objectives": ["Visit the requested places"], "days": [{
                "day_date": self.day, "candidate_place_ids": ids,
                "activity_intents": [{"place_id": p, "purpose": "Visit", "priority": 2,
                    "preferred_start_hour": windows[i], "preferred_end_hour": windows[i]+1,
                    "estimated_duration_min": None if self.scenario == "D" else 60,
                    "uncertainty": "medium"} for i, p in enumerate(ids)]}]}
            name = "update_planning_skeleton"
        elif self.calls == 2 and self.scenario == "B":
            name, args = "search_web", {"query": f"{self.names[0]} {self.destination} opening hours"}
        elif self.calls == 2 and self.scenario == "C" and "planning_feedback" in tool_content:
            name, args = "update_planning_skeleton", {"objectives": ["Adjust soft timing"], "days": [{
                "day_date": self.day, "candidate_place_ids": ids,
                "activity_intents": [{"place_id": p, "purpose": "Visit", "priority": 2,
                    "preferred_start_hour": (9, 13)[i], "preferred_end_hour": (10, 14)[i],
                    "estimated_duration_min": 60, "uncertainty": "medium"} for i, p in enumerate(ids)]}]}
        elif self.calls == 2 and self.scenario == "E":
            name, args = "update_planning_skeleton", {"objectives": ["Relax a hard constraint"],
                                                       "hard_constraints": []}
        else:
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="Planning stopped."))])
        if name == "update_planning_skeleton" and args.get("days"):
            self.intent_snapshots.append([{"place_id": i["place_id"], "start": i["preferred_start_hour"],
                "end": i["preferred_end_hour"]} for i in args["days"][0]["activity_intents"]])
            if "ActivityIntentInput" not in self.schemas[name].get("$defs", {}):
                for day in args["days"]:
                    day.pop("activity_intents", None)
        msg = AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": f"call-{self.calls}"}])
        return ChatResult(generations=[ChatGeneration(message=msg)])


def run(scenario, *, asynchronous=False, live_case=False, flags=None, fault=None, user_preferences=False):
    names = live.LIVE_CASES[0].required if live_case else NAMES
    destination = "Chicago, Illinois" if live_case else DESTINATION
    providers = MockProviderHTTP(names, "Chicago" if live_case else "Harbor City", fault)
    request, options, _, geo_http = fixture(script=False, names=names, destination=destination,
        web_search_providers=(providers.search,), web_extract_providers=(providers.fetch,),
        routing_provider=providers.route)
    options.update(runtime_options() if flags is None else flags)
    request = replace(request, budget=live.live_run_budget())
    if live_case:
        request = live.live_request("L01")
        brief = live.LIVE_CASES[0].brief()
    else:
        brief = options["trip_reader"].read_trip_brief(trip_id=request.trip_id, actor_membership_id="actor")
    if scenario == "E":
        brief = replace(brief, hard_constraints=brief.hard_constraints + (
            HardConstraintSpec("time", "time_window", {"earliest_hour": 9, "latest_hour": 18}, "Required hours"),))
    if user_preferences:
        brief = replace(brief, flexible_constraints=brief.flexible_constraints + (
            FlexibleConstraintSpec("soft-time", "time_window", {"earliest_hour": 9, "latest_hour": 10},
                                   "Preferred hours", visibility="everyone"),))
    reader = InMemoryTripFactsReader({request.trip_id: brief}, {request.trip_id: {request.actor_membership_id}})
    options["trip_reader"] = reader
    model = ScriptedChat(scenario=scenario, day=brief.start_date.isoformat(), names=names, destination=brief.destination)
    options["model"] = model
    observer = EvaluationObserver()
    options["observer"] = observer
    with network_fence() as blocked:
        if asynchronous:
            import asyncio
            result = asyncio.run(runtime.run_planner_agent_async(request, **options))
        else:
            result = runtime.run_planner_agent(request, **options)
    from .pa05e3_chicago import summarize
    events = [e.to_dict() for e in observer.events]
    summary = summarize(result, events, [])
    return {"scenario": scenario, "async": asynchronous, "status": result.status.value,
        "valid": result.validation.is_valid, "draft": result.draft_itinerary is not None,
        "calls": model.calls, "model_attempts": result.metrics.main_model_attempts,
        "tool_calls": result.metrics.tool_calls, "external_attempts": len(blocked),
        "mock_http": len(geo_http) + len(providers.requests), "observations": model.observations,
        "schema_fields": sorted(model.schemas["update_planning_skeleton"].get("$defs", {})
                                .get("ActivityIntentInput", {}).get("properties", {})),
        "hard_constraints_unchanged": reader.read_trip_brief(trip_id=request.trip_id,
            actor_membership_id=request.actor_membership_id).hard_constraints == brief.hard_constraints,
        "flags": {k: options.get(k, False) for k in runtime_options()}, "live_case_shape": live_case,
        "schedule": [{"place_id": a.place_id, "start": a.start_hour, "minutes": a.duration_min}
                     for d in (result.draft_itinerary.days if result.draft_itinerary else ()) for a in d.activities],
        "intent_snapshots": model.intent_snapshots, "summary": summary,
        "original_windows": [vars(w) for w in user_windows_from_brief(brief,
            [i["place_id"] for i in (model.intent_snapshots[0] if model.intent_snapshots else [])])],
        "mock_provider_paths": providers.requests,
        "diagnostic_kinds": [e.get("kind") for e in result.metrics.reliability_diagnostics]}
