"""Offline scripted comparison. No live model or provider is constructed."""
from dataclasses import replace
import hashlib
import json
import socket
from pathlib import Path
from unittest.mock import patch

from app.agents.planner_agent.planning_reliability import PlanningReliability
from app.agents.planner_agent.contracts import RouteEvidence, TransportMode
from . import pa05d1_offline as baseline

SCENARIOS = {
    "supported": (("Civic Museum", "Harbor Library"), (60, 45), (9, 14)),
    "duration_gap": (("Civic Museum", "Harbor Library"), (None, None), (14, 9)),
    "outdoor_pace": (("River Garden", "Photography Gallery"), (None, None), (10, 15)),
}


def run(scenario, arm, *, asynchronous=False):
    names, durations, windows = SCENARIOS[scenario]
    interests = ("garden", "photography") if scenario == "outdoor_pace" else ("museum", "library")

    class FixtureReliability(PlanningReliability):
        def commit(self, name, result):
            projected = super().commit(name, result)
            pid = projected.get("matched_place_id")
            if pid in self.workspace.evidence_by_place_id:
                duration = durations[names.index(name)]
                self.workspace.evidence_by_place_id[pid] = replace(
                    self.workspace.evidence_by_place_id[pid], duration_min=duration,
                    category=interests[names.index(name)],
                    opens_hour=8 if scenario == "supported" else None,
                    closes_hour=20 if scenario == "supported" else None)
            if scenario == "supported":
                for a in self.workspace.evidence_by_place_id.values():
                    for b in self.workspace.evidence_by_place_id.values():
                        if a.place_id == b.place_id:
                            continue
                        key = f"route-{a.place_id}-{b.place_id}"
                        self.workspace.route_evidence_by_id[key] = RouteEvidence(
                            key, a.place_id, b.place_id, a.latitude, a.longitude,
                            b.latitude, b.longitude, key, TransportMode.WALK, 1000, 900,
                            "fixture", "2027-01-01T00:00:00+00:00", walking_distance_m=1000)
            return projected

    def drive(tools, ws, router, life, message):
        for turn in range(2):
            life.model_usage.reserve_attempt(role="main", max_role_calls=12, max_total_calls=None)
            life.model_usage.record_success(role="main", est_input_tokens=0, est_output_tokens=0,
                reported_input_tokens=None, reported_output_tokens=None, latency_ms=0)
            if turn == 0:
                ids = [m.matched_place_id for m in ws.entity_matches.values() if m.navigable]
                day = {"day_date": ws.brief.planned_dates[0].isoformat(), "theme": "Local culture",
                       "candidate_place_ids": ids}
                if arm == "C":
                    day["activity_intents"] = [
                        {"place_id": pid, "purpose": "Rest and exploration" if i else "Main experience",
                         "priority": 2, "preferred_start_hour": windows[i],
                         "preferred_end_hour": windows[i] + 2,
                         "estimated_duration_min": 60 if durations[i] is None else None,
                         "uncertainty": "medium"} for i, pid in enumerate(ids)]
                tools["update_planning_skeleton"].invoke({"objectives": ["Explore at a relaxed pace"], "days": [day]})
            else:
                tools["search_places"].invoke({"query": "public local attractions", "category": "museum"})

    connect = socket.socket.connect
    def local_event_loop_only(sock, address):
        # Windows asyncio uses a loopback socket pair for its wakeup pipe.
        if not isinstance(address, tuple) or address[0] not in {"127.0.0.1", "::1"}:
            raise AssertionError("Outbound network forbidden")
        return connect(sock, address)
    with patch.object(baseline, "PlanningReliability", FixtureReliability), \
         patch.object(socket.socket, "connect", local_event_loop_only):
        r = baseline.fixture(names=names, variant="C", controlled=arm != "A",
                             driver=drive, asynchronous=asynchronous,
                             activity_only=scenario == "supported", interests=interests,
                             travel_style="relaxed",
                             goal="Plan a relaxed visit with the requested activity time preferences.")
    ws, result = r["workspace"], r["result"]
    draft = ws.draft_itinerary
    activities = [a for d in draft.days for a in d.activities] if draft else []
    events = r["progression_events"]
    first = lambda kind: next((e for e in events if e["kind"] == kind), None)
    legs = [leg for d in draft.days for leg in d.planned_legs] if draft else []
    pairs = sum(max(0, len(d.activities) - 1) for d in draft.days) if draft else 0
    gaps = [round((b.start_hour - a.start_hour) * 60 - (a.duration_min or 0))
            for d in (draft.days if draft else ())
            for a, b in zip(d.activities, d.activities[1:])]
    return {
        "scenario": scenario, "arm": arm, "required_coverage": f"{r['resolved']}/{len(names)}",
        "first_ready_turn": next((e["turn"] for e in events if e["kind"] == "readiness" and e["supported"]), None),
        "first_attempt_turn": next((e["turn"] for e in events if e["kind"] == "draft_attempt"), None),
        "first_draft_turn": ws.first_draft_turn, "origin": "program" if first("draft_installed") else None,
        "semantic_decisions": sum(len(d.activity_intents) for d in ws.planning_skeleton.days) if ws.planning_skeleton else 0,
        "duration_sources": [a.duration_source or "place_fact" for a in activities],
        "schedule": [{"place": a.place_name, "start": a.start_hour, "minutes": a.duration_min} for a in activities],
        "validation": result.validation.is_valid,
        "hard_violations": sum(c.status.value == "violated" for c in result.validation.constraint_evaluations),
        "unknowns": sorted({f for a in activities for f in a.unknown_fields}),
        "completion": r["completion"],
        "completion_reasons": [c.code for c in result.completion_checks if c.status.value != "satisfied"],
        "validation_errors": [f.code for f in result.validation.errors],
        "main_calls": r["main_attempts"], "tool_calls": r["tool_calls"],
        "logical_place_queries": r["place_queries"], "mock_http": r["http_requests"],
        "logical_web_searches": r["web_searches"], "logical_web_extracts": r["web_extracts"],
        "logical_routes": r["routes"],
        "actual_external_http": 0, "real_llm_calls": 0, "paid_cost": 0,
        "repeated_no_progress": r["duplicate_tool_requests"],
        "elapsed_ms": r["metrics"].elapsed_ms,
        "review": {"interest_matches": sum(ws.evidence_by_place_id[a.place_id].category in interests for a in activities),
                   "theme": bool(ws.planning_skeleton and any(d.theme for d in ws.planning_skeleton.days)),
                   "preferred_windows": sum(windows[names.index(a.place_name)] <= a.start_hour
                       < windows[names.index(a.place_name)] + 2 for a in activities),
                   "between_stop_slack_minutes": gaps, "verified_route_legs": len(legs),
                   "adjacent_pairs": pairs, "disclosed_tradeoffs": len(draft.tradeoffs) if draft else 0},
    }


def comparison():
    return [run(s, arm) for s in SCENARIOS for arm in ("A", "B", "C")]


def source_hashes():
    root = Path(__file__).resolve().parents[2]
    paths = ["app/agents/planner_agent/" + name + ".py" for name in (
        "contracts", "draft_progression", "effective_facts", "optimization", "privacy_projection",
        "repair", "runtime", "tools", "validator")]
    paths += ["evals/planner/pa05d1_offline.py", "evals/planner/pa05e1_offline.py"]
    return {p: hashlib.sha256((root / p).read_bytes()).hexdigest() for p in paths}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = json.dumps({"mode": "offline_simulation",
        "baseline": "4c19cd80eb187e11cd05d58ec9fe01a80af2371b",
        "source_sha256": source_hashes(), "results": comparison()}, indent=2)
    if args.output:
        args.output.write_text(output + "\n", encoding="utf8")
    else:
        print(output)
