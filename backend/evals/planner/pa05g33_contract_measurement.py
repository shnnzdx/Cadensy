"""Reconstruct equivalent semantic payloads from public G.3.2 evidence. No network calls."""
import json
from pathlib import Path

from langchain_core.utils.function_calling import convert_to_openai_tool

from app.agents.planner_agent.context_management import estimate_text_tokens
from app.agents.planner_agent.runtime import SEMANTIC_SELECTION_SYSTEM_PROMPT
from app.agents.planner_agent.semantic_refs import SemanticPlaceRefs
from app.agents.planner_agent.tools import CompactSemanticArgs, DiscoverySemanticSkeletonArgs


def serialized(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def measure():
    path = Path(__file__).resolve().parents[1] / "reports/pa05g3_2_real_provider_live_v1/summary.json"
    case = json.loads(path.read_text(encoding="utf8"))["cases"]["G31-A"]
    # The Art Institute ID occurs in the recorded geographic group label.
    # Treat it as an anchor for this reconstruction only.
    art_id = next(k.removeprefix("near:") for k in case["discovery_funnel"]["geo_distribution"]
                  if k.startswith("near:") and b"Art Institute of Chicago" in
                  bytes.fromhex(k.removeprefix("near:geoapify:")))
    anchors = [*case["required_anchors_resolved"], {"place_id": art_id, "name": "The Art Institute of Chicago"}]
    places = list(dict.fromkeys(p["place_id"] for p in [*anchors, *case["shortlist_shown_to_model"]]))
    names = {p["place_id"]: p["name"] for p in
             [*anchors, *case["shortlist_shown_to_model"]]}
    refs = SemanticPlaceRefs.create(places)
    by_id = {pid: ref for ref, pid in refs.by_ref.items()}
    old_schema = convert_to_openai_tool(DiscoverySemanticSkeletonArgs)
    new_schema = convert_to_openai_tool(CompactSemanticArgs)
    rows = []
    for count in (4, 6, 8, 12):
        chosen = places[:count]
        old_days, compact_days = [], []
        for day, day_date in enumerate(case["planned_dates"], 1):
            subset = chosen[(day - 1)::len(case["planned_dates"])]
            intents = [{"place_id": pid, "purpose": "Explore " + names[pid], "priority": 3 if i == 0 else 2,
                        "estimated_duration_min": 90 if i == 0 else 60, "uncertainty": "medium",
                        "preferred_start_hour": 10.0, "preferred_end_hour": 12.0}
                       for i, pid in enumerate(subset)]
            free = [{"kind": "rest", "window_label": "afternoon", "duration_min": 45}]
            old_days.append({"day_date": day_date, "theme": "Art and architecture",
                "candidate_place_ids": subset, "activity_intents": intents, "intentional_free_time": free})
            compact_days.append({"day": day, "theme": "Art and architecture", "free": free,
                "activities": [{"id": by_id[a["place_id"]], "purpose": a["purpose"],
                    "priority": a["priority"], "duration": a["estimated_duration_min"],
                    "uncertainty": a["uncertainty"], "window": [10.0, 12.0]} for a in intents]})
        rejected = next(p for p in reversed(places) if p not in chosen)
        old = {"objectives": ["Plan the requested trip"], "days": old_days,
               "candidate_decisions": [{"place_id": pid, "status": "shortlisted"} for pid in chosen[2:]]
               + [{"place_id": rejected, "status": "discarded"}]}
        short = refs.project(old)
        compact = {"days": compact_days, "decisions": [{"id": by_id[rejected], "status": "discarded"}]}
        for label, payload, identifiers, schema in (
            ("A_full", old, [*chosen, rejected], old_schema),
            ("B_refs", short, [by_id[p] for p in [*chosen, rejected]], old_schema),
            ("C_compact", compact, [by_id[p] for p in [*chosen, rejected]], new_schema),
        ):
            body = serialized(payload)
            stripped = body
            for identifier in sorted(identifiers, key=len, reverse=True):
                stripped = stripped.replace('"' + identifier + '"', '""')
            tokens = estimate_text_tokens(body)
            context = {"required_anchors": anchors,
                       "optional_shortlist": case["shortlist_shown_to_model"], "dates": case["planned_dates"]}
            if label != "A_full":
                context = refs.project(context)
            rows.append({"activities": count, "contract": label, "json_chars": len(body),
                "estimated_output_tokens": tokens,
                "identifier_occurrences": sum(body.count(i) for i in identifiers),
                "identifier_token_delta": tokens - estimate_text_tokens(stripped),
                "estimated_input_context_tokens": estimate_text_tokens(
                    SEMANTIC_SELECTION_SYSTEM_PROMPT + serialized(context)),
                "estimated_tool_schema_tokens": estimate_text_tokens(serialized(schema)),
                "margin_to_2048": 2048 - tokens})
    return rows


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
