"""Offline G.3.5 comparison using the retained public G.3.4 selections.

Discovery is frozen at the recorded projection. Coordinates and route responses
are synthetic. Missing provider categories, tags, hours and prices stay missing.
"""
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import httpx

from app.agents.planner_agent.candidate_discovery import DiscoveryResult, ProjectedCandidate
from app.agents.planner_agent.contracts import FactSourceKind
from app.agents.planner_agent.providers import _feature_to_place_evidence
from . import pa05g3_eval as shared
from .pa05e21_graph import network_fence
from .pa05g1_eval import _mock_chat_completion

SOURCE = shared.REPORTS_DIR / "pa05g3_4_compact_live_v1" / "summary.json"
OUTPUT = shared.REPORTS_DIR / "pa05g3_5_duration_offline"


def frozen_case(cid):
    base = shared.build_g31_scenarios()[cid]
    case = json.loads(SOURCE.read_text(encoding="utf8"))["cases"][cid]
    rows = {p["place_id"]: p for p in case["eligible_public_places"]}
    rows.update({p["place_id"]: {**p, "category": rows.get(p["place_id"], {}).get("category")}
                 for p in case["required_anchors_resolved"]})
    selected = case["semantic_activity_intents"]
    visible = [p["place_id"] for p in case["shortlist_shown_to_model"]]
    ids = list(dict.fromkeys([*visible, *(p["place_id"] for p in case["required_anchors_resolved"])]))
    city = base.brief.destination.split(",")[0]
    features, places, coords = [], {}, {}
    for n, pid in enumerate(ids):
        row = rows[pid]
        lat, lon = round(40 + n * .001, 4), round(-8 + n * .001, 4)
        coords[pid] = (lat, lon)
        feat = shared._geo_feature(
            pid.removeprefix("geoapify:"), row["name"], city=city, country="",
            country_code="", lat=lat, lon=lon,
            categories=(row["category"],) if row.get("category") else (),
            address_line1="", address_line2="")
        features.append(feat)
        places[pid] = _feature_to_place_evidence(
            feat, destination=base.brief.destination, source_kind=FactSourceKind.GEOAPIFY_PLACES,
            retrieved_at_iso="2027-01-01T00:00:00Z")
    anchors = case["required_anchors_resolved"]
    exact = {}
    for req, anchor in zip(base.requirements, anchors):
        pid = anchor["place_id"]
        lat, lon = coords[pid]
        original = next((dict(v[0]) for key, v in base.exact_rows_by_query.items()
                         if key in req.subject.casefold() or req.subject.casefold() in key), {})
        original.update(place_id=pid.removeprefix("geoapify:"), name=anchor["name"], lat=lat, lon=lon)
        exact[req.subject.casefold()] = [original]
    matrix = {}
    for a in coords.values():
        for b in coords.values():
            matrix[(*a, *b)] = shared._haversine_walk_pair(*a, *b)
    scenario = replace(base, place_features=tuple(features), exact_rows_by_query=exact, route_matrix=matrix)
    groups = {pid: rows[pid].get("geo_group", "area:1") for pid in ids}
    shortlist = tuple(ProjectedCandidate(
        pid, places[pid].name, places[pid].category, places[pid].tags, groups[pid],
        None, "unknown", 0, False, None, "unknown", places[pid].unknown_fields, 0)
        for pid in visible if pid not in {a["place_id"] for a in anchors})
    discovery = DiscoveryResult(base.brief.destination, "R1",
        tuple(a["place_id"] for a in anchors), tuple(ids), places, groups, tuple(ids), {}, shortlist, ())
    return scenario, case, discovery, selected


def synthetic_case(control):
    """Fictional venues with explicit evidence, separate from historical proposals."""
    base = shared.build_g31_scenarios()["G31-B"]
    specs = ([("Booked restaurant", "catering.restaurant", "fixed", None),
              ("Scheduled tour", "tourism.tour", "fixed", None)] if control == "D" else
             [("Known visit", "museum", "fixed", 95), ("Personal visit", "museum", "self_paced", None),
              ("Gallery", "art_gallery", "self_paced", None), ("Booked meal", "restaurant", "fixed", None),
              ("Unclassified venue", "building", "unknown", None)])
    features, places, rows, selected, coords = [], {}, [], [], {}
    for n, (name, category, kind, minutes) in enumerate(specs):
        pid = f"geoapify:synthetic-{n}"
        lat, lon = round(38.71 + n * .001, 4), -9.13
        feature = shared._geo_feature(pid.removeprefix("geoapify:"), name, city="Lisbon",
            country="Portugal", country_code="pt", lat=lat, lon=lon, categories=(category,),
            address_line1="", address_line2="")
        p = _feature_to_place_evidence(feature, destination=base.brief.destination,
            source_kind=FactSourceKind.DETERMINISTIC_FIXTURE, retrieved_at_iso="2027-01-01T00:00:00Z")
        places[pid] = replace(p, duration_type=kind, duration_min=minutes)
        features.append(feature)
        coords[pid] = (lat, lon)
        rows.append({"place_id": pid, "name": name, "category": category, "geo_group": "area:1"})
        day_index = 1 if control == "E" and n >= 2 else 0
        selected.append({"place_id": pid, "day_date": base.brief.planned_dates[day_index].isoformat(), "priority": 2})
    ids = tuple(places)
    shortlist = tuple(ProjectedCandidate(pid, places[pid].name, places[pid].category, places[pid].tags,
        "area:1", None, "unknown", 0, False, places[pid].duration_min, places[pid].duration_type,
        places[pid].unknown_fields, 0) for pid in ids)
    discovery = DiscoveryResult(base.brief.destination, "R1", (), ids, places,
                                dict.fromkeys(ids, "area:1"), ids, {}, shortlist, ())
    matrix = {(*a, *b): shared._haversine_walk_pair(*a, *b) for a in coords.values() for b in coords.values()}
    scenario = replace(base, place_features=tuple(features), exact_rows_by_query={}, route_matrix=matrix)
    case = {"eligible_public_places": rows, "required_anchors_resolved": [],
            "planned_dates": [d.isoformat() for d in base.brief.planned_dates], "planning_notes": []}
    return scenario, case, discovery, selected


def run_arm(cid, arm):
    scenario, case, discovery, selected = synthetic_case(arm) if arm in "DE" else frozen_case(cid)
    feedback = []
    calls = 0

    async def model(request):
        nonlocal calls
        calls += 1
        body = json.loads(request.content)
        for msg in body.get("messages", ()):
            if msg.get("role") == "tool":
                try:
                    content = json.loads(msg.get("content", ""))
                except (TypeError, ValueError):
                    continue
                if isinstance(content, dict) and "draft_status" in content:
                    feedback.append({"status": content.get("status"), "draft_status": content["draft_status"]})
        if calls == 1:
            ctx = shared._extract_authorized_context_from_llm_body(request.content)
            refs = {p["name"]: p["place_id"] for p in
                    (*ctx.get("required_anchors", ()), *ctx.get("optional_shortlist", ()))}
            names = {p["place_id"]: p["name"] for p in
                     (*case["eligible_public_places"], *case["required_anchors_resolved"])}
            days = [{"day": n, "activities": []} for n in range(1, len(scenario.brief.planned_dates) + 1)]
            for index, intent in enumerate(selected):
                name = names[intent["place_id"]]
                if name not in refs:
                    raise AssertionError("Recorded proposal not in frozen authorized context: " + name)
                day = case["planned_dates"].index(intent["day_date"])
                activity = {"id": refs[name], "purpose": "Visit " + name, "priority": intent["priority"]}
                if arm == "B" or (arm == "E" and index == 1):
                    activity.update(duration=75, uncertainty="medium")
                days[day]["activities"].append(activity)
            for note in case["planning_notes"]:
                day = case["planned_dates"].index(note["day_date"])
                days[day]["free"] = [{"kind": f["kind"], "window_label": f["window_label"],
                                      "duration_min": f["duration_min"]} for f in note["free"]]
            if arm == "E":
                days[0]["unfilled"] = ["Confirm the booked meal duration and unclassified venue."]
            response = _mock_chat_completion(tool_calls=[{"id": "skeleton", "name": "update_planning_skeleton",
                                                          "args": {"days": days}}])
        elif calls == 2:
            response = _mock_chat_completion(tool_calls=[{"id": "outcome", "name": "submit_planner_outcome",
                "args": {"status": "incomplete", "summary": "Review the provisional plan and remaining gaps."}}])
        else:
            response = _mock_chat_completion(content="The provisional plan is ready for review.")
        return response

    ledger = shared.SharedExecutionLedger(shared.LIVE_BUDGET)
    gate = shared.G3CostAndWireGate(ledger=ledger, max_total_calls=3, max_case_calls=3, max_spend_usd=.2)
    geo = shared.make_geoapify_mock_transport(scenario)
    from contextlib import ExitStack
    with network_fence() as blocked, ExitStack() as stack:
        stack.enter_context(patch("app.agents.planner_agent.candidate_discovery.discover_and_shortlist",
                                  return_value=discovery))
        if arm == "A":
            stack.enter_context(patch("app.agents.planner_agent.duration_resolution.category_duration", return_value=None))
        evidence, result = shared._execute_one_case(
            scenario=scenario, ledger=ledger, model_gate=gate, deepseek_key="offline-deepseek-key",
            places_key="offline-geoapify-key", routing_key="offline-geoapify-key",
            provider_sync_transport=geo, provider_async_transport=geo,
            model_async_transport=httpx.MockTransport(model))
    assert not blocked, blocked
    if evidence["error"]:
        raise RuntimeError(evidence["error"])
    events = [e for e in result.metrics.reliability_diagnostics if e.get("kind") in {
        "readiness", "deferred", "draft_attempt", "draft_installed", "preserved",
        "readiness_repair_requested", "validation_executed", "revalidation", "necessary_gap", "research_result",
        "candidate_rejected"}]
    ready = next((e for e in reversed(events) if e["kind"] == "readiness"), {})
    sources = Counter(ready.get("duration_sources", {}))
    anchor_ids = {p["place_id"] for p in case["required_anchors_resolved"]}
    proposed_ids = {p["place_id"] for p in selected}
    return {"proposed": len(selected), "model_duration_count": sources["model_estimate"],
            "category_duration_count": sources["category_estimate"],
            "trusted_duration_count": sources["place_fact"] + sources["user_provided"],
            "unresolved_duration_count": ready.get("missing_duration", 0),
            "required_anchor_count": len(anchor_ids), "required_anchors_proposed": len(anchor_ids & proposed_ids),
            "required_anchors_preserved": evidence["required_anchors_preserved"],
            "readiness": ready, "events": events, "model_visible_feedback": feedback,
            "installed": result.draft_itinerary is not None, "first_draft_turn": result.metrics.first_draft_turn,
            "simulated_model_calls": calls, "route_queries": evidence["http_counts"]["routing"],
            "verified_route_legs": evidence["routes"]["verified_route_legs"],
            "unresolved_route_legs": evidence["routes"]["remaining_missing_route_legs"],
            "privacy_violations": evidence["privacy_audit"]["total_violations"],
            "blocked_request_count": len(evidence["blocked_requests"]),
            "validation_findings": evidence["validation_error_codes"], "validation_valid": evidence["validation_is_valid"],
            "outcome_tier": evidence["validation_tier"],
            "outcome": evidence["outcome_status"], "itinerary": evidence["user_visible_itinerary"],
            "planning_notes": evidence["planning_notes"]}


def main():
    report = {"mode": "offline_reconstructed", "limitations": [
        "Frozen public shortlist and selections; discovery ranking is not replayed.",
        "Coordinates, routes, model calls and model estimates are simulated.",
        "Only recorded primary categories are retained. Missing tags and facts are not inferred.",
        "A disables category fallback to reproduce legacy duration behavior; feedback uses the revised code."],
        "cases": {cid: {arm: run_arm(cid, arm) for arm in "ABC"} for cid in shared.EXECUTION_ORDER},
        "synthetic_controls": {arm: run_arm("G31-B", arm) for arm in "DE"}}
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "summary.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    lines = ["# PA-05G.3.5 offline itineraries", "", "Reconstructed fixtures. Times and routes are simulated.", ""]
    for cid, arms in report["cases"].items():
        lines.extend([f"## {cid} — revised fallback (C)", ""])
        for row in arms["C"]["itinerary"]:
            lines.append(f"- {row['day_date']} {row['start']}–{row['end']} · {row['name']} "
                         f"({row['duration_min']} min, {row['duration_source']}) · {row['incoming_walk']}")
        if not arms["C"]["itinerary"]:
            lines.append("No draft installed. Recorded categories do not establish safe durations.")
        lines.extend(["", "### Model estimates (B)", ""])
        for row in arms["B"]["itinerary"]:
            lines.append(f"- {row['day_date']} {row['start']}–{row['end']} · {row['name']} "
                         f"({row['duration_min']} min, {row['duration_source']}) · {row['incoming_walk']}")
        lines.append("")
    lines.extend(["## Synthetic mixed control E", ""])
    for row in report["synthetic_controls"]["E"]["itinerary"]:
        lines.append(f"- {row['day_date']} {row['start']}–{row['end']} · {row['name']} "
                     f"({row['duration_min']} min, {row['duration_source']}) · {row['incoming_walk']}")
    (OUTPUT / "itineraries.md").write_text("\n".join(lines), encoding="utf8")


if __name__ == "__main__":
    main()
