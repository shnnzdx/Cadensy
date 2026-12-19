"""Offline final-turn graph evidence. All HTTP is intercepted."""
import json
from dataclasses import replace
from contextlib import ExitStack
from unittest.mock import patch

import httpx

from . import pa05g3_eval as g
from .pa05g35_duration_eval import synthetic_case
from .pa05e21_graph import network_fence
from .pa05g1_eval import _mock_chat_completion


def run_final_turn(*, sync=False, research=2, first_valid=False, negative=False, repeat=False,
                   provider=False, fault=None):
    from app.agents.planner_agent.draft_progression import DraftProgression
    scenario, case, discovery, selected = synthetic_case("E")
    ids = list(discovery.eligible_places)[:2]
    places = {pid: replace(discovery.eligible_places[pid], category="building.historic",
                           tags=(), duration_type=("fixed" if negative == "fixed" else "unknown")
                           if negative else "self_paced",
                           duration_min=None) for pid in ids}
    discovery = replace(discovery, eligible_places=places, retrieved_ids=tuple(ids),
                        shortlist=tuple(replace(c, category="building.historic",
                            duration_type=places[c.place_id].duration_type)
                            for c in discovery.shortlist if c.place_id in places),
                        geo_groups=dict.fromkeys(ids, "area:1"))
    names = {p.name: pid for pid, p in places.items()}
    if provider:
        features = [{**f, "properties": {**f["properties"],
            "categories": ["tourism.sights.castle", "building.historic", "heritage"]}} for f in scenario.place_features[:2]]
        brief = replace(scenario.brief, member_preferences=(),
                        soft_preferences=replace(scenario.brief.soft_preferences, interests=()))
        scenario = replace(scenario, brief=brief, place_features=tuple(features))
    trace, requests, feedback = [], [], []
    original_event = DraftProgression.event
    original_check = DraftProgression.check

    def event(self, kind, **fields):
        original_event(self, kind, **fields)
        trace.append({"kind": kind, "attempts": self.life.model_usage.main_model_attempts,
                      "active": self.life.can_commit_state(),
                      "revision": getattr(self.ws.planning_skeleton, "revision", None),
                      **{k: v for k, v in fields.items() if k in {
                          "reason", "status", "gap_kind", "valid", "missing_duration",
                          "duration_sources", "estimates"}}})

    def check(self):
        final = self.life.model_usage.main_model_attempts == 3 and getattr(self._processing_response, "accepted", False)
        with ExitStack() as guards:
            if final and fault == "cancel":
                self.life.request_cancel()
            elif final and fault == "stale":
                self.ws.snapshot_stale = True
            elif final and fault == "deadline":
                guards.enter_context(patch.object(self.life.clock, "is_expired", return_value=True))
            elif final and fault == "authorization":
                guards.enter_context(patch.object(self.reader, "read_trip_brief", return_value=None))
            original_check(self)
        trace.append({"kind": "check_finished", "attempts": self.life.model_usage.main_model_attempts,
                      "active": self.life.can_commit_state(), "termination": self.termination,
                      "tools": list(self.ws.tool_call_names)})

    def model(request):
        body = json.loads(request.content)
        requests.append(body)
        turn = len(requests)
        if turn == 1 or (first_valid and turn == 2):
            return _mock_chat_completion(tool_calls=[{"id": "brief", "name": "get_trip_planning_brief", "args": {}}])
        ctx = g._extract_authorized_context_from_llm_body(request.content)
        refs = {p["name"]: p["place_id"] for p in (*ctx.get("required_anchors", ()), *ctx.get("optional_shortlist", ()))}
        status = None
        for msg in body.get("messages", ()):
            if msg.get("role") == "tool":
                try:
                    value = json.loads(msg.get("content", ""))
                except (ValueError, TypeError):
                    continue
                if isinstance(value, dict) and "draft_status" in value:
                    status = value["draft_status"]
        if status:
            feedback.append(status)
        names_to_use = list(refs)[:2] if provider else list(names)
        if len(names_to_use) != 2:
            raise AssertionError("Expected two authorized candidates")
        activities = [{"id": refs[name], "purpose": "Visit " + name} for name in names_to_use]
        if first_valid or (status and status.get("next_action") == "provide_duration_estimates" and not repeat):
            affected = set(status["affected_refs"]) if status else {a["id"] for a in activities}
            for a in activities:
                if a["id"] in affected:
                    a.update(duration=60, uncertainty="medium")
        days = [{"day": 1, "activities": activities}]
        return _mock_chat_completion(tool_calls=[{"id": "skeleton" + str(turn),
            "name": "update_planning_skeleton", "args": {"days": days}}])

    budget = {**g.LIVE_BUDGET, "max_routing_http_per_case": research}
    geo = g.make_geoapify_mock_transport(scenario)
    with network_fence() as blocked, ExitStack() as stack:
        stack.enter_context(patch.object(DraftProgression, "event", event))
        stack.enter_context(patch.object(DraftProgression, "check", check))
        if not provider:
            stack.enter_context(patch("app.agents.planner_agent.candidate_discovery.discover_and_shortlist",
                                      return_value=discovery))
        if sync:
            from app.agents.planner_agent import PlannerRequest, PlannerBudget, build_deepseek_chat_model, run_planner_agent
            from app.agents.planner_agent.contracts import ResearchBudget
            from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
            from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
            from .pa05g1_cases import FrozenPlaceReader, FrozenTripReader
            with httpx.Client(transport=httpx.MockTransport(model)) as client:
                llm = build_deepseek_chat_model(api_key="offline", model_name="deepseek-flash",
                    base_url=g.ENDPOINT, http_client=client, max_output_tokens=2048, thinking_mode="disabled")
                req = PlannerRequest(trip_id=scenario.brief.trip_id, actor_membership_id="eval-member",
                    goal=scenario.goal, requirements=scenario.requirements, public_requirements=scenario.requirements,
                    public_planning_interests=scenario.public_planning_interests,
                    budget=PlannerBudget(max_model_calls=3, max_tool_calls=12, recursion_limit=120,
                        research=ResearchBudget(max_route_queries=research)))
                result = run_planner_agent(req, model=llm, trip_reader=FrozenTripReader(scenario.brief),
                    place_reader=FrozenPlaceReader(()), geo_provider=GeoapifyPlacesAdapter(api_key="offline-geoapify-key",
                    transport=geo, async_transport=geo), routing_provider=GeoapifyRoutingAdapter(api_key="offline-geoapify-key",
                    transport=geo, async_transport=geo), **g.RUNTIME_OPTIONS)
        else:
            ledger = g.SharedExecutionLedger(budget)
            gate = g.G3CostAndWireGate(ledger=ledger, max_total_calls=3, max_case_calls=3, max_spend_usd=.2)
            evidence, result = g._execute_one_case(scenario=scenario, ledger=ledger, model_gate=gate,
                deepseek_key="offline-deepseek-key", places_key="offline-geoapify-key",
                routing_key="offline-geoapify-key", provider_sync_transport=geo, provider_async_transport=geo,
                model_async_transport=httpx.MockTransport(model), budget=budget)
            if evidence["error"]:
                raise RuntimeError(evidence["error"])
    assert not blocked, blocked
    body = requests[0]
    tool = next(t["function"] for t in body["tools"] if t["function"]["name"] == "update_planning_skeleton")
    def duration_descriptions(value):
        if isinstance(value, dict):
            for k, v in value.items():
                if k == "duration" and isinstance(v, dict):
                    yield v.get("description", "")
                else:
                    yield from duration_descriptions(v)
        elif isinstance(value, list):
            for v in value:
                yield from duration_descriptions(v)
    draft = result.draft_itinerary
    return {"calls": len(requests), "trace": trace, "feedback": feedback,
            "wire_guidance": {"tool": tool["description"],
                "duration_schema": list(duration_descriptions(tool["parameters"])),
                "system": [m["content"] for m in body["messages"] if m["role"] == "system"],
                "initial_self_paced": any(m["role"] == "user" and "self-paced" in str(m.get("content", ""))
                    and "uncertainty" in str(m.get("content", "")) for m in body["messages"])},
            "installed": draft is not None, "outcome": result.status.value,
            "observer_duration": evidence.get("duration_progression", {}) if not sync else {},
            "observer_places": evidence.get("eligible_public_places", []) if not sync else [],
            "validation_valid": result.validation.is_valid,
            "validation_codes": sorted({f.code for f in result.validation.errors}),
            "schedule": [(d.day_date.isoformat(), a.place_id, a.start_hour, a.duration_min, a.duration_source)
                         for d in draft.days for a in d.activities] if draft else [],
            "diagnostics": list(result.metrics.reliability_diagnostics),
            "termination": str(result.metrics.termination_reason)}


def classification_matrix():
    from app.agents.planner_agent.contracts import ActivityIntent
    from app.agents.planner_agent.duration_resolution import (
        duration_guidance, editable_visit, resolve_duration, safe_duration_subtypes,
    )
    from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
    rows = []
    categories = [
        ("entertainment", "entertainment.museum"),
        ("entertainment", "entertainment.culture.gallery"),
        ("tourism.attraction", "tourism.attraction.viewpoint"),
        ("leisure", "leisure.park"), ("catering", "catering.restaurant"),
        ("catering", "catering.cafe"),
        ("entertainment.museum", "entertainment.culture.gallery"),
        ("entertainment.museum", "catering.restaurant"),
        ("entertainment",), ("building.historic",),
        ("tourism.sights.castle", "building.historic"),
        ("tourism.sights.castle", "catering.restaurant"),
        ("tourism.tour",), ("entertainment.culture.theatre",),
        ("entertainment.event",), (),
    ]
    features = [g._geo_feature(str(n), "Fixture", city="Lisbon", country="Portugal",
        country_code="pt", lat=38.71, lon=-9.13, categories=c, address_line1="", address_line2="")
        for n, c in enumerate(categories)]
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"type": "FeatureCollection", "features": features}))
    adapter = GeoapifyPlacesAdapter(api_key="offline", transport=transport)
    with network_fence() as blocked:
        places = adapter.search_places(destination="Lisbon", latitude=38.71, longitude=-9.13)
    assert not blocked
    for c, p in zip(categories, places):
        resolution = resolve_duration(p)
        rows.append({"categories": list(c), "safe_subtypes": safe_duration_subtypes(p),
            "guidance": duration_guidance(p), "source": resolution.source if resolution else "unresolved",
            "minutes": resolution.minutes if resolution else None,
            "repair_eligible": editable_visit(p) and resolution is None})
    fixed = places[-3]
    assert resolve_duration(fixed, ActivityIntent(fixed.place_id, "Visit", estimated_duration_min=60)) is None
    booked = replace(places[4], duration_type="fixed")
    assert resolve_duration(booked) is None
    rows.append({"control": "confirmed trip booking", "guidance": duration_guidance(booked),
                 "source": "unresolved", "repair_eligible": editable_visit(booked)})
    trusted = replace(places[0], duration_min=95)
    rows.append({"control": "trusted duration", "guidance": duration_guidance(trusted),
                 "source": resolve_duration(trusted).source, "minutes": 95, "repair_eligible": False})
    return rows


def write_report():
    from pathlib import Path
    report = {"mode": "offline_mock_http", "classification": classification_matrix(), "runs": {}}
    for name, options in {"repair": {}, "frozen_repair": {"provider": False}, "research_exhausted": {"research": 0},
                          "first_valid": {"first_valid": True}, "fixed": {"negative": "fixed", "repeat": True},
                          "unresolved": {"negative": "unknown", "repeat": True},
                          "unproductive": {"repeat": True}}.items():
        options = {"provider": name not in {"fixed", "unresolved"}, **options}
        r = run_final_turn(**options)
        report["runs"][name] = {k: r[k] for k in ("calls", "feedback", "installed", "outcome",
                                                "validation_valid", "validation_codes", "termination")}
        if name in {"repair", "frozen_repair", "research_exhausted"}:
            report["runs"][name]["trace"] = r["trace"]
        else:
            report["runs"][name]["events"] = [e["kind"] for e in r["trace"]
                if e["kind"] in {"draft_attempt", "draft_installed", "readiness_repair_requested", "research_result"}]
        if name == "repair":
            wire = r["wire_guidance"]
            report["serialized_guidance"] = {"tool": wire["tool"], "duration_schema": wire["duration_schema"],
                "system_duration_sentences": [s.strip() + "." for m in wire["system"]
                    for s in m.split(". ") if "self-paced" in s or "fixed duration" in s],
                "initial_self_paced": wire["initial_self_paced"]}
    output = Path(g.REPORTS_DIR) / "pa05g35_final_turn_after.json"
    output.write_text(format_report(report) + "\n", encoding="utf8")


def format_report(value, level=0):
    """Keep each sanitized trace event on one line for review."""
    pad = "  " * level
    if isinstance(value, dict):
        if not value:
            return "{}"
        entries = [pad + "  " + json.dumps(k) + ": " + format_report(v, level + 1) for k, v in value.items()]
        return "{\n" + ",\n".join(entries) + "\n" + pad + "}"
    if isinstance(value, list) and value and all(isinstance(v, dict) for v in value):
        return "[\n" + ",\n".join(pad + "  " + json.dumps(v) for v in value) + "\n" + pad + "]"
    return json.dumps(value)


if __name__ == "__main__":
    write_report()
