"""Translate historical offline scripts at the mocked HTTP boundary only."""
from __future__ import annotations

import json

import httpx


def reference_map(body, pool):
    places = {}
    for p in pool:
        places.setdefault(p.name, p.place_id)
    marker = "Authorized candidate context (JSON):\n"
    for msg in body.get("messages", ()):
        content = msg.get("content")
        if isinstance(content, str) and marker in content:
            context = json.loads(content.split(marker, 1)[1].split("\n", 1)[0])
            return {
                row["place_id"]: places[row["name"]]
                for row in (*context.get("required_anchors", ()), *context.get("optional_shortlist", ()))
                if row["name"] in places
            }
    return {}


def compact_fixture_response(response, body, pool, brief):
    """Keep historical fixture intent while exercising the current production schema."""
    refs = {pid: ref for ref, pid in reference_map(body, pool).items()}
    data = response.json()
    for choice in data.get("choices", ()):
        for call in choice.get("message", {}).get("tool_calls", ()):
            fn = call["function"]
            if fn["name"] != "update_planning_skeleton":
                continue
            old = json.loads(fn["arguments"])
            if not any(k in old for k in ("objectives", "candidate_decisions")) and not any(
                "day_date" in d for d in old.get("days", ())
            ):
                continue
            days = []
            for d in old.get("days", ()):
                intents = {i["place_id"]: i for i in d.get("activity_intents", ())}
                activities = []
                for pid in d.get("candidate_place_ids", ()) or intents:
                    i = intents.get(pid, {})
                    a = {"id": refs.get(pid, "P99"), "purpose": i.get("purpose") or "Visit"}
                    for source, target in (("priority", "priority"), ("estimated_duration_min", "duration"),
                                           ("uncertainty", "uncertainty")):
                        if i.get(source) is not None:
                            a[target] = i[source]
                    if i.get("preferred_start_hour") is not None and i.get("preferred_end_hour") is not None:
                        a["window"] = [i["preferred_start_hour"], i["preferred_end_hour"]]
                    activities.append(a)
                day = {"day": [x.isoformat() for x in brief.planned_dates].index(d["day_date"]) + 1,
                       "theme": d.get("theme", ""), "activities": activities,
                       "free": d.get("intentional_free_time", []), "unfilled": d.get("unfilled_slots", [])}
                days.append(day)
            decisions = [{"id": refs.get(d["place_id"], "P99"), "status": d["status"]}
                         for d in old.get("candidate_decisions", ())
                         if d["status"] in ("shortlisted", "discarded")]
            compact = {"days": days, "decisions": decisions}
            if old.get("reconcile_model_notes"):
                compact = {"reconcile_model_notes": True}
            fn["arguments"] = json.dumps(compact)
    return httpx.Response(response.status_code, json=data)
