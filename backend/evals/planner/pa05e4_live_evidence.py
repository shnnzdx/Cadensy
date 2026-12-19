"""Export a code-only projection of the existing PA-05E.3 record. Never executes a run."""
import hashlib
import json
from pathlib import Path

TOOLS = frozenset({"get_trip_planning_brief", "get_place_details", "update_planning_skeleton",
    "search_web", "read_research_evidence", "read_web_page", "record_research_fact", "search_places",
    "get_route", "update_draft_itinerary", "optimize_itinerary", "validate_draft_itinerary",
    "repair_itinerary", "submit_planner_outcome"})
STATUSES = frozenset({"resolved", "found", "blocked", "ok", "rejected", "timeout", "unsupported_evidence",
    "deduplicated", "insufficient_data", "satisfied", "incomplete", "normal_completion", "budget_exhausted",
    "duration_or_placement_missing", "CONVERGENCE_RESERVE", "main_model_call_limit"})


def safe_code(value, allowed=STATUSES):
    return value if isinstance(value, str) and value in allowed else "unknown"


def project(source):
    source = Path(source)
    read = lambda p: json.loads(p.read_text(encoding="utf-8-sig"))
    checkpoint = read(source / "checkpoints/case-0001.json")
    metrics = checkpoint["runtime_result"]["metrics"]
    events = [json.loads(line) for line in (source / "actions.jsonl").read_text(encoding="utf-8-sig").splitlines() if line]
    turns, turn = [], None
    for e in events:
        kind, payload = e.get("event_type"), e.get("payload") or {}
        if kind == "model_attempt_started":
            turn = {"turn": len(turns) + 1, "tools": [], "observed_statuses": [],
                    "remaining_main_attempts": max(0, 12 - len(turns) - 1)}
            turns.append(turn)
        elif turn is not None and kind == "model_attempt_finished":
            turn.update(valid_tool_calls=payload.get("valid_tool_call_count"),
                        invalid_tool_calls=payload.get("invalid_tool_call_count"))
        elif turn is not None and kind == "tool_call_requested":
            turn["tools"].append({"name": safe_code(payload.get("tool_name"), TOOLS),
                                  "repeated": bool(payload.get("repeated"))})
        elif turn is not None and kind in {"planning_reliability", "fact_recorded", "finalization"}:
            if "status" in payload:
                turn["observed_statuses"].append(safe_code(payload["status"]))
    diagnostics = []
    for row in metrics.get("reliability_diagnostics", []):
        if row.get("kind") not in {"required_resolution", "semantic_intent_updated", "deferred", "research_blocked",
                                   "research_result", "research_deduplicated"}:
            continue
        item = {"kind": row["kind"], "turn": row.get("turn") if type(row.get("turn")) is int else None}
        for key in ("status", "reason", "reason_code"):
            if key in row:
                item[key] = safe_code(row[key])
        if row.get("gap_kind") in {"opening_hours", "price", "route"}:
            item["gap_kind"] = row["gap_kind"]
        for key in ("intents", "estimates", "uncertain", "supported", "missing_duration"):
            if type(row.get(key)) is int:
                item[key] = row[key]
        diagnostics.append(item)
    http = read(source / "http_diagnostics.json")
    stages = {"geocoding", "places", "details", "routing", "search", "fetch", "other"}
    outcomes = {"response", "timeout", "empty", "cancelled", "transport_error", "authentication", "rate_limited", "http_error"}
    ledger = [safe_code(n.removeprefix("program_"), TOOLS) if not n.startswith("program_") else
              "program_" + safe_code(n.removeprefix("program_"), TOOLS) for n in metrics["tool_names_called"]]
    return {"source": "PA-05E.3 existing local record", "turns": turns, "diagnostics": diagnostics,
        "charged_tool_ledger": ledger, "http": [{"stage": safe_code(r.get("stage"), stages),
            "outcome": safe_code(r.get("outcome"), outcomes)} for r in http],
        "counts": {"main_attempts": metrics["main_model_attempts"], "tool_calls": metrics["tool_calls"],
            "places": len(checkpoint["grounding"]["places"]), "verified_facts": len(checkpoint["grounding"]["facts"]),
            "routes": len(checkpoint["grounding"]["routes"]), "first_skeleton_turn": metrics["first_skeleton_turn"],
            "first_draft_turn": metrics["first_draft_turn"], "elapsed_ms": metrics["elapsed_ms"]},
        "source_sha256": {str(f.relative_to(source)).replace("\\", "/"): hashlib.sha256(f.read_bytes()).hexdigest()
            for f in sorted(source.rglob("*")) if f.is_file()},
        "limitations": ["Tool arguments and full responses were not retained in the action projection.",
            "Per-turn evidence deltas, exact remaining tool budget and feedback visibility are unavailable.",
            "Observed statuses may describe controller events rather than individual tool results.",
            "No hidden reasoning is available or inferred."]}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "trajectory.json").write_text(json.dumps(project(args.source), indent=2) + "\n", encoding="utf8")
