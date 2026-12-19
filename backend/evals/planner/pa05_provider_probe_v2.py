"""Bounded, isolated Geoapify alternative lookup. No model or retry path."""

import argparse
import json
import os
import re
from pathlib import Path

import httpx

from app.agents.planner_agent.http_diagnostics import DiagnosticClient, capture_http_diagnostics
from .live_baseline import LIVE_CASES

GEOCODE = "https://api.geoapify.com/v1/geocode/search"
PLACES = "https://api.geoapify.com/v2/places"
ROUTING = "https://api.geoapify.com/v1/routing"
TIMEOUT = 12.0


def _name(value):
    return " ".join(re.findall(r"[\w]+", str(value or "").casefold())).removeprefix("the ")


def match_entity(name, city, rows):
    """Require independent name, city, street address, coordinates and POI type."""
    matches = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        kind = row.get("result_type")
        address = str(row.get("formatted") or "")
        street = str(row.get("street") or "")
        number = str(row.get("housenumber") or "")
        lat, lon = row.get("lat"), row.get("lon")
        if (_name(row.get("name")) != _name(name) or _name(row.get("city")) != _name(city)
                or kind not in ("amenity", "building", "poi")
                or not street or not number or not address
                or type(lat) not in (int, float) or type(lon) not in (int, float)
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            continue
        place_id = row.get("place_id")
        if place_id is not None and (not isinstance(place_id, str) or not place_id.strip()):
            continue
        # Conflicting evidence for one provider ID must remain ambiguous.
        identity = (place_id, address, lat, lon)
        rank = row.get("rank") or {}
        confidence = rank.get("confidence") if isinstance(rank, dict) else None
        if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            confidence = None
        matches[identity] = {"place_id": place_id, "name": row["name"], "city": row["city"], "address": address,
                             "latitude": lat, "longitude": lon, "result_type": kind,
                             "confidence": confidence}
    if len(matches) != 1:
        return {"status": "BLOCKED", "matching_candidates": len(matches)}, None
    entity = next(iter(matches.values()))
    public = {k: v for k, v in entity.items() if k != "place_id"}
    return {"status": "PASS", "matching_candidates": 1, "entity": public}, entity


def _discovery_result(payload, error):
    if error:
        return {"status": "FAIL", "reason": error, "feature_count": None}
    features = payload.get("features")
    if not isinstance(features, list):
        return {"status": "FAIL", "reason": "invalid_features", "feature_count": None}
    usable = 0
    for feature in features:
        props = feature.get("properties") if isinstance(feature, dict) else None
        identifier = props.get("place_id") if isinstance(props, dict) else None
        if isinstance(identifier, str) and identifier.strip():
            usable += 1
    return {"status": "PASS" if usable else "FAIL",
            "reason": None if usable else "no_place_ids",
            "feature_count": len(features), "identified_count": usable}


def execute_probe(output, *, owner_authorized=False, key2_quota_confirmed=False, transport=None):
    if owner_authorized is not True:
        raise PermissionError("Separate Owner authorization required")
    key1 = os.environ.get("GEOAPIFY_API_KEY1", "").strip()
    key2 = os.environ.get("GEOAPIFY_API_KEY2", "").strip()
    if not key1 or (key2_quota_confirmed and (not key2 or key1 == key2)):
        raise ValueError("Required distinct provider configuration missing")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    report = {"status": "RUNNING", "http_events": [], "llm_calls": 0,
              "key_rotation": False, "locations": [], "places": {"status": "NOT_RUN"},
              "routing": {"status": "NOT_RUN"}}

    def save():
        payload = json.dumps(report, indent=2, ensure_ascii=False)
        if any(key and key in payload for key in (key1, key2)):
            raise RuntimeError("Protected value in report")
        temp = output / "report.tmp"
        temp.write_text(payload + "\n", encoding="utf-8")
        temp.replace(output / "report.json")

    def get(client, url, key, params):
        try:
            response = client.get(url, headers={"x-api-key": key}, params=params)
        except httpx.HTTPError:
            return None, "transport_error"
        if response.status_code in (401, 403, 429):
            return None, "stop"
        if response.status_code != 200:
            return None, "http_error"
        try:
            payload = response.json()
        except ValueError:
            return None, "invalid_json"
        return (payload, None) if isinstance(payload, dict) else (None, "invalid_json")

    save()
    case = LIVE_CASES[0]
    found = []
    stopped = False
    try:
        with capture_http_diagnostics() as events, DiagnosticClient(
            timeout=httpx.Timeout(TIMEOUT), follow_redirects=False, transport=transport
        ) as client:
            report["http_events"] = events
            for name in case.required:
                payload, error = get(client, GEOCODE, key1, {
                    "text": f"{name}, {case.destination}", "limit": 5, "format": "json"})
                if error:
                    result, entity = {"status": "FAIL", "reason": error}, None
                else:
                    rows = payload.get("results")
                    result, entity = match_entity(name, case.destination, rows if isinstance(rows, list) else [])
                report["locations"].append({"requested_name": name, **result})
                found.append(entity)
                save()
                if error == "stop":
                    stopped = True
                    break
            if not stopped and found and found[0]:
                a = found[0]
                payload, error = get(client, PLACES, key1, {
                    "categories": "tourism.sights", "filter": f"circle:{a['longitude']},{a['latitude']},500",
                    "limit": 5, "lang": "en"})
                report["places"] = _discovery_result(payload, error)
                stopped = error == "stop"
            else:
                report["places"] = {"status": "BLOCKED", "reason": "Verified first location required"}
            distinct = (len(found) == 2 and all(found) and
                        not (found[0]["place_id"] and found[0]["place_id"] == found[1]["place_id"]) and
                        (found[0]["latitude"], found[0]["longitude"]) !=
                        (found[1]["latitude"], found[1]["longitude"]))
            if not stopped and distinct and key2_quota_confirmed:
                a, b = found
                payload, error = get(client, ROUTING, key2, {
                    "waypoints": f"{a['latitude']},{a['longitude']}|{b['latitude']},{b['longitude']}",
                    "mode": "walk", "format": "geojson"})
                routes = [] if error else payload.get("features") or []
                valid = any(isinstance(r, dict) and isinstance(r.get("properties"), dict)
                            and all(type(r["properties"].get(k)) in (int, float)
                                    and r["properties"][k] > 0 for k in ("distance", "time"))
                            for r in routes)
                report["routing"] = {"status": "PASS" if valid else "FAIL", "reason": error,
                                     "route_count": len(routes)}
                stopped = error == "stop"
            else:
                report["routing"] = {"status": "BLOCKED", "reason": "Two distinct verified locations and KEY2 quota required"}
            report["status"] = "BLOCKED" if stopped else (
                "PASS" if len(found) == 2 and all(found) and report["places"]["status"] == "PASS"
                and report["routing"]["status"] == "PASS" else "PARTIAL")
    finally:
        save()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--key2-quota-confirmed", action="store_true")
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    result = execute_probe(args.output, owner_authorized=args.execute,
                           key2_quota_confirmed=args.key2_quota_confirmed)
    print(json.dumps({"status": result["status"], "http_requests": len(result["http_events"])}))
