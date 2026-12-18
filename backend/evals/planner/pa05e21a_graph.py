"""Two-day frozen L01 offline graph. Synthetic evidence only."""
import asyncio
from dataclasses import asdict, replace
from contextlib import nullcontext
from unittest.mock import patch
import json

import httpx
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent import EvaluationObserver, runtime
from app.agents.planner_agent.capabilities import InMemoryTripFactsReader
from app.agents.planner_agent.contracts import FlexibleConstraintSpec
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.goal_visibility import public_fact_templates
from . import live_baseline as live
from .pa05d1_offline import fixture
from .pa05e21_graph import MockProviderHTTP, ScriptedChat, network_fence
from .pa05e3_chicago import summarize
from .pa05e3_config import runtime_options
from .pa05e21_semantics import Window, evaluate, user_windows_from_brief


class TwoDayChat(ScriptedChat):
    dates: tuple = ()

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls += 1
        tool_text = "\n".join(str(m.content) for m in messages if isinstance(m, ToolMessage))
        self.observations.append({"duplicate_block": "RESEARCH_ALREADY_ATTEMPTED" in tool_text,
                                  "privacy_block": "SENSITIVE_DATA_BLOCKED" in tool_text})
        ids = []
        for m in messages:
            if "Required public entity resolution: " in str(m.content):
                rows = json.loads(str(m.content).split("Required public entity resolution: ", 1)[1].split("\n")[0])
                ids = [r["place_id"] for r in rows if r["place_id"]]
                break
        if self.calls == 1 and len(ids) == 2:
            count = 1 if self.scenario == "S2" else 2
            days = [{"day_date": self.dates[i], "candidate_place_ids": [ids[i]],
                "activity_intents": [{"place_id": ids[i], "purpose": "Explore the collection",
                    "priority": 2, "preferred_start_hour": 10, "preferred_end_hour": 12,
                    "estimated_duration_min": 90, "uncertainty": "medium"}]} for i in range(count)]
            self.intent_snapshots.append(days)
            msg = AIMessage(content="", tool_calls=[{"name": "update_planning_skeleton",
                "args": {"objectives": ["Visit both venues across two days"], "days": days}, "id": "plan-1"}])
            if self.scenario == "S5":
                days[0]["candidate_place_ids"] = ids
                days[0]["activity_intents"] += [{"place_id": ids[1], "purpose": "Explore the collection",
                    "priority": 2, "preferred_start_hour": 10, "preferred_end_hour": 11,
                    "estimated_duration_min": 90, "uncertainty": "medium"}]
                days[0]["activity_intents"][0]["preferred_end_hour"] = 11
                days[1]["candidate_place_ids"] = []
                days[1]["activity_intents"] = []
                for i in days[0]["activity_intents"]:
                    i["estimated_duration_min"] = 60
        elif self.scenario == "S4" and self.calls in (2, 3):
            query = public_fact_templates(self.names[1], "opening_hours")[0]
            if self.calls == 3:
                query += " and private architecture interests"
            msg = AIMessage(content="", tool_calls=[{"name": "search_web", "args": {"query": query},
                                                    "id": f"search-{self.calls}"}])
        elif self.scenario == "S5" and len(self.intent_snapshots) == 1 and "planning_feedback" in tool_text and len(ids) == 2:
            days = [{"day_date": self.dates[i], "candidate_place_ids": [ids[i]],
                "activity_intents": [{"place_id": ids[i], "purpose": "Explore the collection", "priority": 2,
                    "preferred_start_hour": 10 if i == 0 else 13, "preferred_end_hour": 11 if i == 0 else 14,
                    "estimated_duration_min": 60, "uncertainty": "medium"}]} for i in range(2)]
            self.intent_snapshots.append(days)
            msg = AIMessage(content="", tool_calls=[{"name": "update_planning_skeleton",
                "args": {"objectives": ["Separate the visits"], "days": days}, "id": f"repair-{self.calls}"}])
        else:
            msg = AIMessage(content="Planning stopped.")
        return ChatResult(generations=[ChatGeneration(message=msg)])


class TwoDayProviders(MockProviderHTTP):
    def respond(self, request):
        response = super().respond(request)
        if self.fault == "missing_price" and request.url.path == "/v1/tools/fetch":
            data = response.json()
            if data["title"] == self.names[1]:
                data["content"] = "\n".join(line for line in data["content"].splitlines()
                                            if "adult admission" not in line)
                return httpx.Response(200, json=data)
        return response


def run(scenario="S1", *, asynchronous=False, legacy_query=False):
    case = live.LIVE_CASES[0]
    request = live.live_request("L01")
    brief = case.brief()
    providers = TwoDayProviders(case.required, "Chicago", fault={"S3": "missing_price", "S6": "timeout",
                                                               "S6_timeout": "timeout"}.get(scenario))
    _, options, _, geo_http = fixture(script=False, names=case.required, destination=case.destination,
        web_search_providers=(providers.search,), web_extract_providers=(providers.fetch,), routing_provider=providers.route)
    if scenario == "S5":
        brief = replace(brief, flexible_constraints=brief.flexible_constraints + (
            FlexibleConstraintSpec("soft", "time_window", {"earliest_hour": 10, "latest_hour": 11},
                                   "Preferred hours", visibility="everyone"),))
    if scenario == "S6":
        request = replace(request, budget=replace(request.budget, max_tool_calls=2))
    options.update(runtime_options())
    options["trip_reader"] = InMemoryTripFactsReader({request.trip_id: brief},
        {request.trip_id: {request.actor_membership_id}})
    model = TwoDayChat(scenario=scenario, names=case.required, destination=case.destination,
        dates=tuple(d.isoformat() for d in brief.planned_dates))
    observer = EvaluationObserver()
    options.update(model=model, observer=observer)
    original_search = AdaptiveResearchRouter.search_web
    def legacy_search(router, *, query, **kwargs):
        for name in case.required:
            for kind, audience in (("opening_hours", None), ("price", "adult")):
                template = public_fact_templates(name, kind, audience)[0]
                if query == template:
                    query = f"{name} {brief.destination} {template[len(name) + 1:]}"
        return original_search(router, query=query, **kwargs)
    legacy = patch.object(AdaptiveResearchRouter, "search_web", legacy_search) if legacy_query else nullcontext()
    with legacy, network_fence() as blocked, capture_http_diagnostics() as http:
        if asynchronous:
            result = asyncio.run(runtime.run_planner_agent_async(request, **options))
        else:
            result = runtime.run_planner_agent(request, **options)
    m = result.metrics
    draft = result.draft_itinerary
    checks = [{"code": c.code, "status": c.status.value, "subject": req.subject,
               "fact_type": req.fact_type, "audience": req.audience}
              for req, c in zip(request.requirements, result.completion_checks or ())]
    summary = summarize(result, [e.to_dict() for e in observer.events], http, request.budget)
    snapshots = [tuple(Window(i["place_id"], i["preferred_start_hour"], i["preferred_end_hour"], "model")
                       for day in days for i in day["activity_intents"]) for days in model.intent_snapshots]
    original = user_windows_from_brief(brief, sorted({w.place_id for s in snapshots for w in s}))
    hard = tuple(repr(c) for c in brief.hard_constraints)
    semantic = evaluate(original, snapshots[0] if snapshots else (), snapshots[-1] if snapshots else (), draft,
                        hard_before=hard, hard_after=tuple(repr(c) for c in brief.hard_constraints))
    return {"scenario": scenario, "async": asynchronous, "status": result.status.value,
        "valid": result.validation.is_valid, "hard_violations": sum(
            c.status.value == "violated" for c in result.validation.constraint_evaluations),
        "validation_errors": sorted({f.code for f in result.validation.errors}),
        "dates": [d.day_date.isoformat() for d in draft.days if d.activities] if draft else [],
        "missing_dates": [day.isoformat() for day in brief.planned_dates
                          if not draft or not any(d.day_date == day and d.activities for d in draft.days)],
        "scheduled_ids": sorted({a.place_id for d in draft.days for a in d.activities}) if draft else [],
        "checks": checks, "summary": summary, "external_attempts": len(blocked),
        "semantic_evaluation": semantic, "original_windows": [asdict(w) for w in original],
        "model_observations": model.observations,
        "intent_snapshots": [[asdict(w) for w in s] for s in snapshots],
        "schedule": [{"date": d.day_date.isoformat(), "place_id": a.place_id, "start": a.start_hour,
                      "minutes": a.duration_min} for d in (draft.days if draft else ()) for a in d.activities],
        "mock_http": len(geo_http) + len(providers.requests), "tool_calls": m.tool_calls,
        "tool_limit": request.budget.max_tool_calls, "termination": m.termination_reason.value,
        "intent_days": len(model.intent_snapshots[0]) if model.intent_snapshots else 0}
