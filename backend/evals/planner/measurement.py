"""Evaluation-only observations derived from existing trace boundaries."""

from typing import Any


def interval_union_ms(intervals: list[tuple[int, int]]) -> int | None:
    """Elapsed time covered by intervals, including parallel calls only once."""
    if not intervals:
        return None
    total = 0
    start, end = sorted(intervals)[0]
    for left, right in sorted(intervals)[1:]:
        if left > end:
            total += end - start
            start, end = left, right
        else:
            end = max(end, right)
    return total + end - start


def trace_measurements(events: list[dict[str, Any]]) -> dict[str, Any]:
    model, research, optimization, repair = [], [], [], []
    attempts = 0
    before_draft = None
    draft_seen = False
    first_draft = None
    schema_rejections = skeleton_rejections = outstanding_tasks = stale_notes = 0
    counts = {"optimize_itinerary": 0, "repair_itinerary": 0}
    research_tools = {"search_places", "get_place_details", "search_web", "read_web_page", "get_route"}
    for event in events:
        kind = event.get("event_type")
        payload = event.get("payload") or {}
        elapsed = event.get("elapsed_ms")
        if kind in {"model_attempt_started", "summary_attempt_started"}:
            attempts += 1
        if kind == "draft_updated" and payload.get("activity_count", 0) > 0:
            draft_seen = True
            if first_draft is None:
                first_draft = attempts
        if kind == "tool_call_schema_error":
            schema_rejections += int(payload.get("error_category") == "schema_validation_error")
        if kind == "tool_call_finished" and payload.get("tool_name") == "update_planning_skeleton":
            skeleton_rejections += int((payload.get("result") or {}).get("status") == "rejected")
        if kind == "tool_call_finished" and payload.get("tool_name") == "validate_draft_itinerary":
            result = payload.get("result") or {}
            outstanding_tasks = len(result.get("outstanding_required_tasks") or [])
            stale_notes += int(bool(result.get("planning_state_review")))
        if kind == "validation_completed" and payload.get("is_valid") and draft_seen and before_draft is None:
            before_draft = (elapsed, attempts)
        if kind in {"model_attempt_finished", "summary_attempt_finished", "model_attempt_failed", "summary_attempt_failed"}:
            latency = payload.get("latency_ms")
            if isinstance(elapsed, int) and isinstance(latency, int) and 0 <= latency <= elapsed:
                model.append((elapsed - latency, elapsed))
        if kind == "tool_call_requested" and payload.get("tool_name") in counts:
            counts[payload["tool_name"]] += 1
        if kind in {"tool_call_finished", "tool_call_error"}:
            latency = payload.get("latency_ms")
            name = payload.get("tool_name")
            if isinstance(elapsed, int) and isinstance(latency, int) and 0 <= latency <= elapsed:
                interval = (elapsed - latency, elapsed)
                if name in research_tools:
                    research.append(interval)
                elif name == "optimize_itinerary":
                    optimization.append(interval)
                elif name == "repair_itinerary":
                    repair.append(interval)
    return {
        "time_to_first_valid_draft_ms": before_draft[0] if before_draft else None,
        "model_attempts_before_valid_draft": before_draft[1] if before_draft else None,
        "model_attempts_before_first_draft": first_draft,
        "tool_schema_rejections": schema_rejections,
        "rejected_skeleton_mutations": skeleton_rejections,
        "outstanding_required_tasks_last_observed": outstanding_tasks,
        "planning_note_review_findings": stale_notes,
        "model_wall_ms_observed": interval_union_ms(model),
        "research_tool_wall_ms_observed": interval_union_ms(research),
        "optimization_tool_wall_ms_observed": interval_union_ms(optimization),
        "repair_tool_wall_ms_observed": interval_union_ms(repair),
        "optimization_invocations": counts["optimize_itinerary"],
        "repair_invocations": counts["repair_itinerary"],
        "provider_wall_ms": None,
        "no_progress_repetition": None,
        "provider_cost_usd": None,
    }
