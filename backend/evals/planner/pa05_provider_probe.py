"""One explicitly authorized, bounded provider probe. Never runs the Planner."""

import argparse
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit

import httpx

from app.agents.planner_agent import PlannerBudget
from app.agents.planner_agent.contracts import TransportMode
from app.agents.planner_agent.entity_resolution import resolve_web_candidate_to_places
from app.agents.planner_agent.goal_visibility import model_visible_goal
from app.agents.planner_agent.http_diagnostics import _STAGES
from app.agents.planner_agent.providers import (
    DeepSeekFetchAdapter, DeepSeekSearchAdapter, GeoapifyPlacesAdapter,
)
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.security import ProtectedDataRegistry
from app.agents.planner_agent.tools import PlanningWorkspace
from .live_baseline import LIVE_CASES, live_request

LIMITS = {"geocoding": 2, "places": 2, "details": 1, "routing": 1, "search": 1, "fetch": 1}


class ProbeStopped(RuntimeError):
    pass


@contextmanager
def bounded_http(events, checkpoint):
    """Count at the HTTP boundary. Block unexpected endpoints and repeated requests."""
    original = httpx.Client.send
    stopped = False

    def send(client, request, **kwargs):
        nonlocal stopped
        stage = _STAGES.get((request.url.host, request.url.path))
        count = sum(e["stage"] == stage for e in events)
        if stopped or stage not in LIMITS or count >= LIMITS[stage] or len(events) >= 8:
            raise ProbeStopped("request_limit")
        event = {"stage": stage, "status_code": None, "outcome": "started"}
        events.append(event)
        checkpoint()
        start = monotonic()
        try:
            response = original(client, request, **kwargs)
            event["status_code"] = response.status_code
            event["outcome"] = ("authentication" if response.status_code in (401, 403) else
                                "rate_limited" if response.status_code == 429 else
                                "http_error" if response.status_code >= 400 else "response")
            if response.status_code in (401, 403, 429):
                stopped = True
                raise ProbeStopped(event["outcome"])
            return response
        except httpx.TimeoutException:
            event["outcome"] = "timeout"
            raise
        except httpx.HTTPError:
            event["outcome"] = "transport_error"
            raise
        finally:
            event["elapsed_ms"] = round((monotonic() - start) * 1000, 2)
            checkpoint()

    httpx.Client.send = send
    try:
        yield
    finally:
        httpx.Client.send = original


def execute_probe(output_dir, *, owner_authorized=False):
    if owner_authorized is not True:
        raise PermissionError("Separate Owner authorization required")
    keys = [os.environ.get(k, "").strip() for k in
            ("GEOAPIFY_API_KEY1", "GEOAPIFY_API_KEY2", "DEEPSEEK_API_KEY")]
    if not all(keys):
        raise ValueError("Required provider configuration missing")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=False)
    events = []
    stages = {s: {"status": "NOT_RUN"} for s in
              ("locations", "details", "routing", "search", "fetch")}
    report = {"status": "RUNNING", "http_events": events, "stages": stages,
              "llm_calls": 0, "key_rotation": False}

    def checkpoint():
        payload = json.dumps(report, indent=2, ensure_ascii=False)
        if any(key in payload for key in keys):
            raise RuntimeError("Protected value in report")
        temporary = output_dir / "report.tmp"
        temporary.write_text(payload + "\n", encoding="utf-8")
        temporary.replace(output_dir / "report.json")

    request = live_request("L01")
    case = LIVE_CASES[0]
    registry = ProtectedDataRegistry()
    registry.register((request.trip_id, request.actor_membership_id, *keys))
    registry.register_group(case.brief())
    model_visible_goal(request, case.brief(), registry, keys)
    workspace = PlanningWorkspace("probe", request.trip_id, request.actor_membership_id)
    geo = GeoapifyPlacesAdapter(api_key=keys[0])
    routing = GeoapifyRoutingAdapter(api_key=keys[1])
    budget = replace(PlannerBudget().research, max_retries=0)
    router = AdaptiveResearchRouter(budget=budget, evidence_store=workspace.evidence_store,
        protected_registry=registry, geo_provider=geo, routing_provider=routing,
        web_search_providers=(DeepSeekSearchAdapter(api_key=keys[2]),),
        web_extract_providers=(DeepSeekFetchAdapter(api_key=keys[2]),), resolve_dns_on_extract=True)
    checkpoint()
    try:
        with bounded_http(events, checkpoint):
            found = []
            locations = []
            for name in case.required:
                places, errors, _ = router.search_places(
                    destination=case.destination, query=name, exact_name=True, limit=10)
                match = resolve_web_candidate_to_places(
                    candidate_name=name, destination=case.destination, known_places=places)
                place = next((p for p in places if p.place_id == match.matched_place_id), None)
                valid = bool(match.navigable and place and place.address)
                locations.append({"name": name, "status": "PASS" if valid else
                                  "FAIL" if errors else "BLOCKED",
                                  "address": place.address if valid else None,
                                  "latitude": place.latitude if valid else None,
                                  "longitude": place.longitude if valid else None,
                                  "error_codes": [e["code"] for e in errors]})
                if valid:
                    found.append(place)
                stages["locations"] = {"status": "PASS" if len(found) == len(case.required)
                                       else "BLOCKED", "results": locations}
                checkpoint()
            if found:
                detail, errors = router.get_place_details(
                    destination=case.destination, place_id=found[0].place_id)
                stages["details"] = {"status": "PASS" if detail else "FAIL" if errors else "BLOCKED",
                                     "error_codes": [e["code"] for e in errors]}
            if len(found) == 2 and found[0].place_id != found[1].place_id:
                a, b = found
                outcome = router.get_route(origin_place_id=a.place_id, destination_place_id=b.place_id,
                    origin_lat=a.latitude, origin_lon=a.longitude, destination_lat=b.latitude,
                    destination_lon=b.longitude, mode=TransportMode.WALK)
                stages["routing"] = {"status": "PASS" if outcome.route else "FAIL",
                                     "result_status": outcome.status}
            else:
                stages["routing"] = {"status": "BLOCKED", "reason": "Two distinct verified locations required"}
            search = router.search_web(query="Art Institute of Chicago visitor hours", max_results=5)
            official = next((h for h in search.hits if
                (urlsplit(h.url).hostname or "").lower() in {"artic.edu", "www.artic.edu", "sales.artic.edu"}), None)
            stages["search"] = {"status": "PASS" if official else "FAIL",
                                "result_count": len(search.hits), "result_status": search.status,
                                "official_domain_found": official is not None}
            if official:
                fetched = router.read_web_page(url=official.url)
                stages["fetch"] = {"status": "PASS" if fetched.page else "FAIL",
                                   "result_status": fetched.status,
                                   "content_chars": len(fetched.page.content_excerpt) if fetched.page else 0,
                                   "visitor_information_present": bool(fetched.page and any(
                                       word in fetched.page.content_excerpt.lower()
                                       for word in ("hours", "visit", "admission")))}
            else:
                stages["fetch"] = {"status": "BLOCKED", "reason": "No official search result to fetch"}
            report["status"] = ("PASS" if all(s["status"] == "PASS" for s in stages.values())
                                else "PARTIAL")
    except ProbeStopped as exc:
        report["status"] = "BLOCKED"
        report["stop_reason"] = str(exc)
        if events and str(exc) != "request_limit":
            stage = events[-1]["stage"]
            stage = "locations" if stage in ("geocoding", "places") else stage
            stages[stage] = {"status": "FAIL", "reason": str(exc)}
    except Exception as exc:
        report["status"] = "FAIL"
        report["error_type"] = type(exc).__name__
    finally:
        checkpoint()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = execute_probe(args.output, owner_authorized=args.execute)
    print(json.dumps({"status": result["status"], "http_requests": len(result["http_events"]),
                      "stages": {k: v["status"] for k, v in result["stages"].items()}}))
