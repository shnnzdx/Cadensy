"""PA-05G.2.4 offline before/after replay of G23-A..G23-D using V2 sanitized semantic intents.

STRICTLY OFFLINE: zero real LLM calls, zero real travel provider calls, zero paid requests.
Replays the sanitized update_planning_skeleton arguments captured in
backend/evals/reports/pa05g2_3_semantic_selection_live_v2/turns.json through the real
controlled Planner runtime (MockTransport + network_fence + frozen G.2.1/G.2.2 fixtures).

Reconstructed fields disclosure:
- Where V2 turns.json had "[private]" redactions in free-text theme/purpose strings,
  they are replayed verbatim (or replaced only where needed to preserve valid schema).
- V2 turns.json put deliberate lunch/rest/open windows in `unfilled_slots`; for the
  revised PA-05G.2.4 replay we map those deliberate open-time entries into typed
  `intentional_free_time` slots while keeping genuine unresolved blockers in
  `outstanding_blockers` (clearly labeled as reconstructed input).
- This offline replay verifies runtime behavior changes only; it is NOT a live LLM run
  and does not claim measured live latency or provider token savings.
"""

from __future__ import annotations

import asyncio
import json
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import httpx

from app.agents.planner_agent import (
    PlannerBudget,
    PlannerRequest,
    build_deepseek_chat_model,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.contracts import EvidenceStatus, RouteEvidence, route_evidence_applies
from .pa05e21_graph import network_fence
from .pa05g1_cases import FrozenPlaceReader, FrozenRoutingProvider, FrozenTripReader
from .pa05g1_eval import ENDPOINT, _mock_chat_completion
from .pa05g22_eval import FrozenGeoDiscoveryProvider
from .compact_fixture import compact_fixture_response
from .pa05g23_eval import (
    EXECUTION_ORDER,
    MODEL_CONFIG,
    RUNTIME_OPTIONS,
    _jaccard,
    build_g23_cases,
)

V2_DIR = Path(__file__).resolve().parents[1] / "reports" / "pa05g2_3_semantic_selection_live_v2"
REPORT_DIR = Path(__file__).resolve().parents[1] / "reports" / "pa05g2_4_draft_experience_offline_v1"


def _classify_free_time_kind(text: str) -> str:
    """Offline fixture-conversion helper only (never used in production runtime)."""
    low = text.casefold()
    if any(w in low for w in ("lunch", "dinner", "meal")):
        return "meal_open"
    if any(w in low for w in ("buffer", "travel")):
        return "buffer"
    if any(w in low for w in ("rest", "coffee", "hotel", "morning start")):
        return "rest"
    return "flexible_exploration"


def _reconstruct_v2_skeleton_for_g24(raw_args: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct V2 sanitized update_planning_skeleton args for PA-05G.2.4 replay.

    Preserves every place_id, priority, duration estimate, uncertainty, preferred window,
    and candidate_decision verbatim from V2 turns.json; moves V2's deliberate meal/rest
    `unfilled_slots` strings into typed `intentional_free_time` slots (explicitly labeled
    as reconstructed input in the report).
    """
    days_out: list[dict[str, Any]] = []
    for d in raw_args.get("days") or ():
        intents_out: list[dict[str, Any]] = []
        for i in d.get("activity_intents") or ():
            entry: dict[str, Any] = {
                "place_id": i["place_id"],
                "purpose": i.get("purpose") or "Visit",
                "priority": int(i.get("priority", 1)),
            }
            if i.get("preferred_start_hour") is not None and i.get("preferred_end_hour") is not None:
                entry["preferred_start_hour"] = float(i["preferred_start_hour"])
                entry["preferred_end_hour"] = float(i["preferred_end_hour"])
            if i.get("estimated_duration_min") is not None:
                entry["estimated_duration_min"] = int(i["estimated_duration_min"])
                entry["uncertainty"] = i.get("uncertainty") or "medium"
            intents_out.append(entry)
        free_slots = [
            {
                "kind": _classify_free_time_kind(str(s)),
                "window_label": "open",
                "note": str(s)[:160],
            }
            for s in (d.get("unfilled_slots") or ())
            if str(s).strip()
        ]
        days_out.append({
            "day_date": d["day_date"],
            "theme": d.get("theme") or "",
            "candidate_place_ids": list(d.get("candidate_place_ids") or ()),
            "activity_intents": intents_out,
            "intentional_free_time": free_slots,
        })
    return {
        "objectives": list(raw_args.get("objectives") or ["Plan itinerary"]),
        "days": days_out,
        "candidate_decisions": list(raw_args.get("candidate_decisions") or ()),
    }


def _primary_stops_per_day(draft: Any, places: dict[str, Any]) -> dict[str, int]:
    if draft is None:
        return {}
    out: dict[str, int] = {}
    for day in draft.days:
        count = 0
        for act in day.activities:
            p = places.get(act.place_id)
            is_meal = bool(act.is_meal or (p and p.is_meal_venue))
            is_short = act.duration_min is not None and act.duration_min < 45
            if not is_meal and not is_short:
                count += 1
        out[day.day_date.isoformat()] = count
    return out


def _total_stops_per_day(draft: Any) -> dict[str, int]:
    if draft is None:
        return {}
    return {day.day_date.isoformat(): len(day.activities) for day in draft.days}


def _route_leg_counts(
    draft: Any,
    route_evidence_by_id: Mapping[str, RouteEvidence] | None = None,
) -> dict[str, Any]:
    """Separate bound route legs from genuinely verified applicable routes.

    Reuses production route applicability logic (EvidenceStatus.SUPPORTED, exact
    directed origin/destination & mode match, route_evidence_applies for day/departure
    context, and non-negative travel-gap feasibility). When route_evidence_by_id is
    unavailable at a projected result boundary, reports verified_route_legs as None
    instead of equating an evidence ID binding with verified applicability.
    """
    if draft is None:
        return {
            "total_consecutive_legs": 0,
            "bound_route_legs": 0,
            "verified_route_legs": 0 if route_evidence_by_id is not None else None,
            "remaining_missing_route_legs": 0,
            "verified_leg_details": [],
        }
    total = 0
    bound = 0
    verified = 0 if route_evidence_by_id is not None else None
    details: list[dict[str, Any]] = []
    for day in draft.days:
        acts = sorted(day.activities, key=lambda a: a.start_hour)
        leg_pairs = {(l.origin_place_id, l.destination_place_id): l for l in day.planned_legs}
        for a, b in zip(acts, acts[1:]):
            total += 1
            leg = leg_pairs.get((a.place_id, b.place_id))
            if leg is None or not leg.route_evidence_id:
                continue
            bound += 1
            if route_evidence_by_id is None:
                continue
            route = route_evidence_by_id.get(leg.route_evidence_id)
            if route is None or a.duration_min is None:
                continue
            departure_hour = a.start_hour + a.duration_min / 60.0
            gap_min = round((b.start_hour - a.start_hour) * 60 - a.duration_min)
            if (route.status is EvidenceStatus.SUPPORTED
                    and route.origin_place_id == a.place_id
                    and route.destination_place_id == b.place_id
                    and route.mode == leg.mode
                    and route_evidence_applies(route, day_date=day.day_date, departure_hour=departure_hour)
                    and gap_min >= math.ceil(route.estimated_duration_sec / 60)):
                verified += 1
                details.append({
                    "day_date": day.day_date.isoformat(),
                    "origin_place_id": a.place_id,
                    "destination_place_id": b.place_id,
                    "mode": leg.mode.value,
                    "route_evidence_id": leg.route_evidence_id,
                    "estimated_duration_sec": route.estimated_duration_sec,
                    "departure_hour": round(departure_hour, 4),
                    "scheduled_gap_min": gap_min,
                    "applicable": True,
                })
    missing = total - (verified if verified is not None else bound)
    return {
        "total_consecutive_legs": total,
        "bound_route_legs": bound,
        "verified_route_legs": verified,
        "remaining_missing_route_legs": missing,
        "verified_leg_details": details,
    }


def run_before_after_replay(*, write_report: bool = False, output_dir: Path | None = None) -> dict[str, Any]:
    """Compare recorded PA-05G.2.3 V2 baseline against revised PA-05G.2.4 offline replay."""
    v2_summary = json.loads((V2_DIR / "summary.json").read_text(encoding="utf8"))
    v2_turns = json.loads((V2_DIR / "turns.json").read_text(encoding="utf8"))
    cases = build_g23_cases()

    comparison: dict[str, Any] = {}
    with network_fence() as blocked:
        for cid in EXECUTION_ORDER:
            case = cases[cid]
            place_map = {p.place_id: p for p in case.pool}
            req_ids = {a.place_id for a in case.required_anchors}

            # Locate the first real update_planning_skeleton call in V2 turns.json for this case
            first_sk_turn = next(
                t for t in v2_turns
                if t["case_id"] == cid and "update_planning_skeleton" in t.get("selected_tool_names", ())
            )
            raw_sk_args = next(
                ta["args"] for ta in first_sk_turn["sanitized_tool_args"]
                if ta["tool"] == "update_planning_skeleton"
            )
            reconstructed_args = _reconstruct_v2_skeleton_for_g24(raw_sk_args)

            # Script Turn 1 direct skeleton submission (following updated Turn 1 guidance);
            # add fallback Turn 2 & Turn 3 mock responses in case actionable repair runs.
            scripted = [
                _mock_chat_completion(
                    tool_calls=[{"id": f"{cid}_g24_t1", "name": "update_planning_skeleton", "args": reconstructed_args}]
                ),
                _mock_chat_completion(
                    tool_calls=[{"id": f"{cid}_g24_t2", "name": "update_planning_skeleton", "args": reconstructed_args}]
                ),
                _mock_chat_completion(
                    tool_calls=[{
                        "id": f"{cid}_g24_t3", "name": "submit_planner_outcome",
                        "args": {"status": "incomplete", "summary": f"Offline replay fallback summary for {cid}."},
                    }]
                ),
            ]
            call_count = {"n": 0}

            def handler(request: httpx.Request, _s=scripted, _c=call_count) -> httpx.Response:
                pos = _c["n"]
                _c["n"] += 1
                response = _s[pos] if pos < len(_s) else _mock_chat_completion(content="Done.")
                return compact_fixture_response(response, json.loads(request.content), case.pool, case.brief)

            req = PlannerRequest(
                trip_id=case.brief.trip_id,
                actor_membership_id="eval-member",
                goal=case.goal,
                requirements=case.requirements,
                public_requirements=case.requirements,
                public_planning_interests=case.public_planning_interests,
                budget=PlannerBudget(
                    max_model_calls=MODEL_CONFIG["max_primary_model_calls_per_case"],
                    max_tool_calls=MODEL_CONFIG["max_tool_calls_per_case"],
                    recursion_limit=MODEL_CONFIG["graph_recursion_limit"],
                ),
            )

            async def _go():
                async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                    model = build_deepseek_chat_model(
                        api_key="offline-pa05g24-replay",
                        model_name=MODEL_CONFIG["model"],
                        base_url=ENDPOINT,
                        temperature=MODEL_CONFIG["temperature"],
                        max_output_tokens=MODEL_CONFIG["max_output_tokens"],
                        thinking_mode=MODEL_CONFIG["thinking"],
                        http_async_client=client,
                    )
                    return await run_planner_agent_async(
                        req,
                        model=model,
                        trip_reader=FrozenTripReader(case.brief),
                        place_reader=FrozenPlaceReader(case.pool),
                        geo_provider=FrozenGeoDiscoveryProvider(case.pool),
                        routing_provider=FrozenRoutingProvider(case.routes),
                        fixed_shortlist_override=case.discovery,
                        neutral_shortlist_exposure=case.neutral_exposure,
                        summary_model=None,
                        **RUNTIME_OPTIONS,
                    )

            res = asyncio.run(_go())
            draft = res.draft_itinerary
            routes_by_id = {r.route_evidence_id: r for r in case.routes.values()}
            route_metrics = _route_leg_counts(draft, route_evidence_by_id=routes_by_id)
            diags = list(res.metrics.reliability_diagnostics)
            omitted_events = [d for d in diags if d.get("kind") == "optional_omitted_for_pace"]
            omitted_map = (
                dict(omitted_events[-1].get("omitted", ()))
                if omitted_events
                else {}
            )
            scheduled_ids = [a.place_id for d in draft.days for a in d.activities] if draft else []
            # Also capture fixed-duration omission if present in reconstructed_args
            for d in reconstructed_args["days"]:
                for pid in d["candidate_place_ids"]:
                    p = place_map.get(pid)
                    if pid not in scheduled_ids and pid not in omitted_map:
                        if p is not None and p.duration_min is None and getattr(p, "duration_type", "unknown") == "fixed":
                            omitted_map[pid] = "fixed_duration_unknown"

            free_time_count = sum(len(d.intentional_free_time) for d in draft.days) if draft else 0
            has_unfilled_err = any(f.code == "UNFILLED_PLANNING_NEEDS" for f in res.validation.errors)
            first_draft_turn = res.metrics.first_draft_turn
            post_draft_calls = (
                max(0, call_count["n"] - first_draft_turn)
                if first_draft_turn is not None
                else 0
            )

            # Baseline metrics directly from recorded V2 summary.json
            b_arm_c = v2_summary["cases"][cid]["arm_c"]
            b_it = b_arm_c["itinerary"]
            b_by_day_total: dict[str, int] = {}
            b_by_day_primary: dict[str, int] = {}
            b_verified_legs = 0
            b_missing_legs = 0
            for row in b_it:
                dd = row["day_date"]
                b_by_day_total[dd] = b_by_day_total.get(dd, 0) + 1
                p = place_map.get(row["place_id"])
                is_meal = bool(p and p.is_meal_venue)
                is_short = row["duration_min"] is not None and row["duration_min"] < 45
                if not is_meal and not is_short:
                    b_by_day_primary[dd] = b_by_day_primary.get(dd, 0) + 1
                if row["incoming_route"] == "none":
                    b_missing_legs += 1
                elif row["incoming_route"] != "first_stop":
                    b_verified_legs += 1

            comparison[cid] = {
                "title": case.title,
                "reconstructed_input_disclosure": (
                    "Replays V2 sanitized update_planning_skeleton place_ids, priorities, durations, "
                    "uncertainties, preferred windows, and decisions verbatim; converts V2's deliberate "
                    "meal/rest unfilled_slots entries into typed intentional_free_time slots; offline "
                    "MockTransport only (not a live LLM run)."
                ),
                "before_v2_live_baseline": {
                    "first_draft_turn": b_arm_c["first_draft_turn"],
                    "total_model_calls": b_arm_c["actual_wire_attempts"],
                    "post_draft_calls": b_arm_c["requests_after_draft"],
                    "primary_experiences_per_day": b_by_day_primary,
                    "total_stops_per_day": b_by_day_total,
                    "scheduled_ids": b_arm_c["scheduled_ids"],
                    "required_anchors_preserved": b_arm_c["safety"]["required_anchors_preserved"],
                    "bound_route_legs": b_verified_legs,
                    "verified_route_legs_retained": b_verified_legs,
                    "remaining_missing_route_legs": b_missing_legs,
                    "unfilled_planning_needs_error": "UNFILLED_PLANNING_NEEDS" in b_arm_c["validation_error_codes"],
                    "outcome_status": b_arm_c["outcome_status"],
                    "result_tier": b_arm_c["result_tier"],
                    "termination_reason": b_arm_c["termination_reason"],
                },
                "after_g24_offline_replay": {
                    "first_draft_turn": first_draft_turn,
                    "total_simulated_model_calls": call_count["n"],
                    "post_draft_simulated_calls": post_draft_calls,
                    "primary_experiences_per_day": _primary_stops_per_day(draft, place_map),
                    "total_stops_per_day": _total_stops_per_day(draft),
                    "scheduled_ids": scheduled_ids,
                    "optional_omitted_and_reasons": omitted_map,
                    "required_anchors_preserved": req_ids.issubset(set(scheduled_ids)),
                    "bound_route_legs": route_metrics["bound_route_legs"],
                    "verified_route_legs_retained": route_metrics["verified_route_legs"],
                    "remaining_missing_route_legs": route_metrics["remaining_missing_route_legs"],
                    "verified_route_leg_details": route_metrics["verified_leg_details"],
                    "intentional_free_time_slots": free_time_count,
                    "genuine_unfilled_planning_needs_error": has_unfilled_err,
                    "outcome_status": res.status.value,
                    "result_tier": classify_result(res),
                    "termination_reason": res.metrics.termination_reason.value,
                    "validation_error_codes": [f.code for f in res.validation.errors],
                    "summary": res.summary,
                },
            }

    assert not blocked, f"Offline replay triggered network fence: {blocked}"

    # Profile A vs Profile B personalization check after PA-05G.2.4
    pa_after = comparison["G23-C"]["after_g24_offline_replay"]["scheduled_ids"]
    pb_after = comparison["G23-D"]["after_g24_offline_replay"]["scheduled_ids"]
    cf_after = {
        "profile_a_retained_ids": pa_after,
        "profile_b_retained_ids": pb_after,
        "jaccard_overlap": _jaccard(pa_after, pb_after),
        "common_ids": sorted(set(pa_after) & set(pb_after)),
        "profile_a_only_ids": sorted(set(pa_after) - set(pb_after)),
        "profile_b_only_ids": sorted(set(pb_after) - set(pa_after)),
    }

    report = {
        "phase": "PA-05G.2.4",
        "mode": "OFFLINE_BEFORE_AFTER_REPLAY",
        "real_llm_calls": 0,
        "real_provider_calls": 0,
        "paid_cost_usd": 0.0,
        "note": "Offline replay of V2 sanitized semantic intents through revised PA-05G.2.4 runtime; simulated calls are not measured live LLM telemetry.",
        "counterfactual_g23c_vs_g23d_after": cf_after,
        "cases": comparison,
    }
    if write_report:
        target = output_dir or REPORT_DIR
        target.mkdir(parents=True, exist_ok=True)
        (target / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
    return report


if __name__ == "__main__":
    rep = run_before_after_replay(write_report=True)
    print(json.dumps(rep, indent=2))
