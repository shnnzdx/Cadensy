"""One-shot, isolated PA-05C run through the Planner and production adapters.

No live execution occurs on import or during preflight. Quota evidence must be
current and supplied by the Owner. Output directory creation is exclusive.
"""
import argparse
import asyncio
from datetime import datetime, timezone
import json
import math
import os
import re
from pathlib import Path
from threading import Lock
from unittest.mock import patch

import httpx

from app.agents.planner_agent import runtime
from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
from app.agents.planner_agent.contracts import GoalRequirement, PlannerRequest, TripPlanningBrief
from app.agents.planner_agent.entity_resolution import resolve_web_candidate_to_places
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.tools import build_planner_tools

NAMES = (("Art Institute of Chicago", "Chicago"), ("Chicago Architecture Center", "Chicago"),
         ("The Metropolitan Museum of Art", "New York"), ("Museum of Modern Art", "New York"))
GEOCODE = "/v1/geocode/search"
ROUTING = "/v1/routing"


def now():
    return datetime.now(timezone.utc).isoformat()


def quota_verified(evidence, today=None):
    """Validate Owner-provided evidence of capacity and billing protection."""
    today = today or datetime.now(timezone.utc).date().isoformat()
    return (isinstance(evidence, dict) and evidence.get("utc_date") == today
            and type(evidence.get("owner_confirmed_available_credits")) is int
            and evidence["owner_confirmed_available_credits"] >= 6
            and evidence.get("scope") == "KEY1 forward and KEY2 walking routes"
            and evidence.get("source") == "Owner confirmation")


def distance_km(a, b):
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 12742 * math.asin(min(1, math.sqrt(h)))


class Boundary(httpx.BaseTransport, httpx.AsyncBaseTransport):
    """Shared sync/async dispatch gate. Every dispatch is counted and checkpointed."""
    def __init__(self, keys, save, *, sync_transport=None, async_transport=None):
        if len(keys) != 2 or not all(keys) or keys[0] == keys[1]:
            raise ValueError("Distinct KEY1 and KEY2 are required")
        self.keys = keys
        self.save = save
        self.lock = Lock()
        self.stage = None
        self.events = []
        self.used = set()
        self.stopped = False
        self.sync = sync_transport or httpx.HTTPTransport(retries=0, trust_env=False)
        self.asynchronous = async_transport or httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    def begin(self, request):
        with self.lock:
            stage = self.stage
            role = 0 if stage and stage[0] == "forward" else 1
            expected_path = GEOCODE if role == 0 else ROUTING
            valid = (not self.stopped and stage is not None and stage not in self.used
                     and len(self.events) < 6 and request.method == "GET"
                     and request.url.scheme == "https" and request.url.host == "api.geoapify.com"
                     and request.url.port in (None, 443) and request.url.path == expected_path
                     and request.headers.get("x-api-key") == self.keys[role]
                     and not any(k.casefold() in {"apikey", "api_key", "key"} for k in request.url.params))
            if valid and role == 0:
                name, city = stage[1:]
                valid = dict(request.url.params) == {
                    "text": f"{name}, {city}", "limit": "10", "format": "json",
                    "lang": "en", "bias": "countrycode:none"}
                valid = valid and (name, city) in NAMES
            elif valid:
                valid = (set(request.url.params) == {"waypoints", "mode", "format"}
                         and request.url.params.get("mode") == "walk"
                         and request.url.params.get("format") == "geojson"
                         and request.url.params.get("waypoints") == stage[2])
            if not valid:
                self.stopped = True
                self.save()
                raise httpx.RequestError("PA-05C dispatch blocked")
            self.used.add(stage)
            event = {"stage": stage[0], "subject": stage[1], "key_role": f"KEY{role+1}",
                     "endpoint": expected_path, "status_code": None, "elapsed_ms": None,
                     "request_shape": {"method": "GET", "parameter_names": sorted(request.url.params)}}
            self.events.append(event)
            self.save()
            return event

    def finish(self, event, response, started, error=None):
        from time import monotonic
        event["elapsed_ms"] = round((monotonic()-started)*1000, 2)
        event["status_code"] = response.status_code if response is not None else None
        fatal = response is not None and (response.status_code in (401, 403, 429)
                                          or 300 <= response.status_code < 400)
        event["outcome"] = type(error).__name__ if error else "stop" if fatal else "response"
        if fatal:
            self.stopped = True
        self.save()

    def handle_request(self, request):
        from time import monotonic
        event = self.begin(request)
        started = monotonic()
        try:
            response = self.sync.handle_request(request)
            response.read()
        except Exception as exc:
            self.finish(event, None, started, exc)
            raise
        self.finish(event, response, started)
        self.capture(event, response)
        return response

    async def handle_async_request(self, request):
        from time import monotonic
        event = self.begin(request)
        started = monotonic()
        try:
            response = await self.asynchronous.handle_async_request(request)
            await response.aread()
        except Exception as exc:
            self.finish(event, None, started, exc)
            raise
        self.finish(event, response, started)
        self.capture(event, response)
        return response

    def capture(self, event, response):
        if response.status_code != 200:
            return
        try:
            data = response.json()
        except ValueError:
            event["parse"] = "invalid_json"
            self.save()
            return
        if not isinstance(data, dict):
            event["parse"] = "invalid_response"
            self.save()
            return
        if event["stage"] == "forward":
            rows = data.get("results")
            if not isinstance(rows, list):
                event["parse"] = "invalid_response"
            else:
                event["candidate_count"] = len(rows)
                event["eligible_count"] = 0
                try:
                    parsed = GeoapifyPlacesAdapter(api_key="synthetic")._parse_exact(
                        response, self.stage[2])
                    for place in parsed:
                        match = resolve_web_candidate_to_places(candidate_name=self.stage[1],
                            destination=self.stage[2], known_places=(place,), require_entity_evidence=True)
                        event["eligible_count"] += int(match.navigable)
                except Exception:
                    event["parse"] = "invalid_response"
                event["candidates"] = []
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    rank = row.get("rank")
                    def safe_text(value):
                        return value[:300] if isinstance(value, str) else None
                    def safe_number(value):
                        return value if type(value) in (int, float) and math.isfinite(value) else None
                    candidate = {k: safe_text(row.get(k)) for k in ("name", "formatted", "result_type")}
                    candidate.update({k: safe_number(row.get(k)) for k in ("lat", "lon")})
                    candidate["confidence"] = safe_number(rank.get("confidence")) if isinstance(rank, dict) else None
                    # Fail closed if a provider echoes a credential in a public field.
                    if any(key in json.dumps(candidate, ensure_ascii=False) for key in self.keys):
                        self.stopped = True
                        self.save()
                        raise httpx.RequestError("PA-05C credential exposure blocked")
                    event["candidates"].append(candidate)
        else:
            features = data.get("features")
            props = features[0].get("properties", {}) if isinstance(features, list) and features and isinstance(features[0], dict) else {}
            def metric(value):
                return value if type(value) in (int, float) and math.isfinite(value) and value > 0 else None
            event["distance_m"] = metric(props.get("distance"))
            event["duration_s"] = metric(props.get("time"))
        self.save()

    # Adapters close each client after a call. The shared transports live for the run.
    def close(self):
        pass

    async def aclose(self):
        pass


def reference_review(place, reference):
    if place is None:
        return {"status": "UNRESOLVED"}
    names = {n.casefold().removeprefix("the ") for n in reference["names"]}
    name_ok = place.name.casefold().removeprefix("the ") in names
    address = (place.address or "").casefold()
    address = re.sub(r"\b5th\b", "fifth", address)
    address = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", address)
    address_ok = all(re.search(r"\b" + re.escape(token.casefold()) + r"\b", address)
                     for token in reference["address_tokens"])
    if type(place.latitude) not in (float, int) or type(place.longitude) not in (float, int):
        return {"status": "PENDING", "name_ok": name_ok, "address_ok": address_ok}
    km = distance_km((place.latitude, place.longitude), reference["coordinates"])
    return {"status": "PASS" if name_ok and address_ok and km <= .35 else "FAIL",
            "name_ok": name_ok, "address_ok": address_ok, "distance_km": round(km, 3)}


def execute(output, *, quota, keys, sync_transport=None, async_transport=None, implementation_sha):
    if not quota_verified(quota):
        raise PermissionError("Current Owner quota evidence required")
    from .pa05c_references import REFERENCES
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    # An interrupted run retains this marker and can never restart automatically.
    with (output / "live_started.json").open("x", encoding="utf8") as marker:
        json.dump({"started_at": now(), "implementation_sha": implementation_sha}, marker)
    report = {"status": "RUNNING", "started_at": now(), "implementation_sha": implementation_sha,
              "http_events": [], "entities": [], "routes": [], "drafts": [], "real_llm_calls": 0,
              "quota_evidence": {k: quota[k] for k in ("utc_date", "owner_confirmed_available_credits", "scope", "source")}}
    def save():
        data = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False)
        if any(key and key in data for key in keys):
            raise RuntimeError("Credential found in report")
        tmp = output / "report.tmp"
        tmp.write_text(data + "\n", encoding="utf-8")
        tmp.replace(output / "report.json")
    gate = Boundary(keys, save, sync_transport=sync_transport, async_transport=async_transport)
    report["http_events"] = gate.events
    save()
    geo = GeoapifyPlacesAdapter(api_key=keys[0], transport=gate, async_transport=gate)
    routing = GeoapifyRoutingAdapter(api_key=keys[1], transport=gate, async_transport=gate)
    sessions = {}
    results = {}
    def factory(**kwargs):
        ws = kwargs["workspace"]
        city = ws.brief.destination
        tools = {t.name: t for t in build_planner_tools(workspace=ws,
            trip_reader=kwargs["trip_reader"], place_reader=kwargs["place_reader"],
            research_router=kwargs["research_router"], lifecycle=kwargs["lifecycle"])}
        sessions[city] = (ws, tools)
        class Script:
            def invoke(self, *args, **kw):
                for name, destination in NAMES:
                    if destination != city:
                        continue
                    if gate.stopped:
                        break
                    gate.stage = ("forward", name, destination)
                    match = tools["get_place_details"].invoke({"candidate_name": name})
                    pid = match.get("matched_place_id")
                    place = ws.evidence_by_place_id.get(pid) if pid else None
                    review = reference_review(place, REFERENCES[name])
                    event = next((e for e in reversed(gate.events) if e["subject"] == name), {})
                    eligible = event.get("eligible_count")
                    report["entities"].append({"name": name, "destination": destination,
                        "http_status": event.get("status_code"), "elapsed_ms": event.get("elapsed_ms"),
                        "canonical_name": place.name if place else None,
                        "address": place.address if place else None,
                        "coordinates": [place.latitude, place.longitude] if place else None,
                        "result_type": place.result_type if place else None,
                        "confidence": place.confidence if place else None,
                        "provenance": place.provenance.source.value if place else None,
                        "candidate_count": event.get("candidate_count"), "eligible_count": eligible,
                        "identity_status": match.get("status"), "navigable": bool(match.get("navigable")),
                        "reason": match.get("reason"), "reference": review,
                        "registered": place is not None})
                    results[name] = place if place and review["status"] == "PASS" else None
                    save()
                if city == "Chicago" and not gate.stopped:
                    run_city("New York")
                if city == "New York" and not gate.stopped:
                    for destination in ("Chicago", "New York"):
                        if gate.stopped:
                            break
                        finish_city(destination)
                return {"messages": []}
        return Script(), tuple(tools)

    def finish_city(city):
        ws, tools = sessions[city]
        names = [name for name, dest in NAMES if dest == city]
        places = [results.get(name) for name in names]
        if not all(places) or places[0].place_id == places[1].place_id:
            report["routes"].append({"destination": city, "status": "BLOCKED"})
            report["drafts"].append({"destination": city, "status": "BLOCKED"})
            save()
            return
        a, b = places
        waypoints = f"{a.latitude:.6f},{a.longitude:.6f}|{b.latitude:.6f},{b.longitude:.6f}"
        gate.stage = ("route", city, waypoints)
        route = tools["get_route"].invoke({"origin_place_id": a.place_id,
            "destination_place_id": b.place_id, "mode": "walk"})
        rid = route.get("route_evidence_id")
        event = next((e for e in reversed(gate.events) if e["subject"] == city), {})
        straight = distance_km((a.latitude, a.longitude), (b.latitude, b.longitude))*1000
        distance = event.get("distance_m")
        duration = event.get("duration_s")
        plausible = (type(distance) in (int, float) and distance > 0 and distance >= straight*.8
                     and type(duration) in (int, float) and duration > 0)
        report["routes"].append({"destination": city, "status": route.get("status"),
            "http_status": event.get("status_code"), "elapsed_ms": event.get("elapsed_ms"),
            "distance_m": distance, "duration_s": event.get("duration_s"),
            "endpoints_eligible": True, "mode": "walk", "geographically_plausible": plausible,
            "straight_line_m": round(straight), "provenance": "geoapify_routing" if rid else None})
        if rid and plausible:
            draft = tools["update_draft_itinerary"].invoke({"stops": [
                {"day": 1, "place_id": a.place_id, "start_hour": 9},
                {"day": 1, "place_id": b.place_id, "start_hour": 11,
                 "route_evidence_id": rid, "mode": "walk"}]})
            report["drafts"].append({"destination": city, "status": draft.get("status"),
                "unknown_prices": draft.get("has_unknown_prices"), "complete_validation": False})
        else:
            report["drafts"].append({"destination": city, "status": "BLOCKED"})
        save()

    def run_city(city):
        names = [name for name, dest in NAMES if dest == city]
        from datetime import date
        trip_id = "pa05c-trip-chi" if city == "Chicago" else "pa05c-trip-ny"
        brief = TripPlanningBrief(trip_id=trip_id, trip_name="Public museum visit", destination=city,
            start_date=date(2026, 12, 18), end_date=date(2026, 12, 18), currency="USD", participant_count=1)
        reqs = tuple(GoalRequirement("activity", n) for n in names)
        request = PlannerRequest(trip_id=trip_id, actor_membership_id="evaluation",
            goal="Plan visits to the public museums", requirements=reqs, public_requirements=reqs)
        reader = InMemoryTripFactsReader({trip_id: brief}, {trip_id: {"evaluation"}})
        runtime.run_planner_agent(request, model=None, trip_reader=reader,
            place_reader=InMemoryPlaceEvidenceReader({}), geo_provider=geo, routing_provider=routing,
            exact_lookup_enabled=True, enable_pruning=False, enable_summarization=False)

    try:
        with capture_http_diagnostics(), patch.object(runtime, "create_planner_agent", factory):
            run_city("Chicago")
        report["status"] = ("PASS" if len(report["entities"]) == 4 and all(results.values())
            and len(report["routes"]) == 2 and all(r.get("geographically_plausible") for r in report["routes"])
            and len(report["drafts"]) == 2 and all(d["status"] == "draft_updated" for d in report["drafts"])
            else "PARTIAL")
    except Exception as exc:
        report["status"] = "PARTIAL"
        report["failure_type"] = type(exc).__name__
    finally:
        report["stopped"] = gate.stopped
        report["finished_at"] = now()
        save()
        gate.sync.close()
        asyncio.run(gate.asynchronous.aclose())
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--quota-evidence", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--implementation-sha", required=True)
    args = parser.parse_args()
    import subprocess
    root = Path(__file__).resolve().parents[3]
    target = root / "backend/evals/reports/pa05c_exact_lookup_live_v1"
    if args.output.resolve() != target:
        parser.error("Live output must use the fixed PA-05C evidence directory")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if args.implementation_sha != head:
        parser.error("Implementation SHA must match HEAD")
    changed = subprocess.run(["git", "diff", "--quiet", "HEAD", "--",
        "backend/evals/planner/pa05c_exact_lookup.py", "backend/evals/planner/pa05c_references.py",
        "backend/app/agents/planner_agent"], cwd=root).returncode
    if changed:
        parser.error("Commit implementation changes before execution")
    preflight = target / "zero_paid.json"
    if not preflight.is_file():
        parser.error("Passing zero-paid preflight evidence is required")
    proof = json.loads(preflight.read_text(encoding="utf8"))
    if proof.get("status") != "PASS" or proof.get("implementation_sha") != head:
        parser.error("Preflight must pass for the current implementation SHA")
    if not args.execute or not args.quota_evidence:
        parser.error("Explicit execution and current Owner quota evidence are required")
    quota = json.loads(args.quota_evidence.read_text(encoding="utf-8"))
    if not quota_verified(quota):
        parser.error("Current Owner quota evidence is insufficient")
    # Local credentials are loaded only after quota verification. Never print values.
    from dotenv import dotenv_values
    values = dotenv_values(Path(__file__).resolve().parents[2] / ".env")
    keys = tuple(os.environ.get(f"GEOAPIFY_API_KEY{i}") or values.get(f"GEOAPIFY_API_KEY{i}") or "" for i in (1, 2))
    result = execute(args.output, quota=quota, keys=keys, implementation_sha=args.implementation_sha)
    print(json.dumps({"status": result["status"], "http_requests": len(result["http_events"])}))


if __name__ == "__main__":
    main()
