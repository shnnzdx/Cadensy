"""Independent synthetic evaluation. Exact tag coverage is the evaluation oracle.

Run with python -m evals.planner.group_evaluation --output PATH.
No model, search, routing provider or database is called.
"""
from __future__ import annotations

import argparse
import json
import time
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

from app.agents.planner_agent.contracts import (
    AnonymousMemberPreference as Member, FactProvenance, FactSourceKind,
    FlexibleConstraintSpec, HardConstraintSpec, PlaceEvidence, ProtectedCommitment,
    RouteEvidence, SoftPreferenceSummary, TransportMode, TripPlanningBrief,
)
from app.agents.planner_agent.group_alternatives import key_alternatives
from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
from app.agents.planner_agent.validator import validate_draft_itinerary

DAY = date(2027, 3, 1)


def fixture(name, members, *, days=1, tags=("culture", "culture", "nature"),
            prices=None, hard=(), flexible=(), anchors=(), hours=(9, 11), decisions=None):
    prices = prices or [10] * len(tags)
    places = {}
    for i, (tag, price) in enumerate(zip(tags, prices)):
        pid = f"p{i}"
        places[pid] = PlaceEvidence(
            pid, f"Fixture {i}", "Test City", tag, "Test City", 40.0, -80.0 + i / 100,
            price, 60, *hours, None, False, tags=(tag,),
            provenance=FactProvenance(FactSourceKind.DETERMINISTIC_FIXTURE, pid))
    brief = TripPlanningBrief(
        trip_id=name, trip_name=name, destination="Test City", start_date=DAY,
        end_date=DAY + timedelta(days=days - 1), currency="USD", participant_count=len(members),
        member_preferences=tuple(members), hard_constraints=hard, flexible_constraints=flexible,
        protected_commitments=anchors,
        soft_preferences=SoftPreferenceSummary(
            interests=tuple(dict.fromkeys(t for m in members for t in m.interests)),
            travel_styles=tuple(m.travel_style for m in members if m.travel_style)))
    ids = list(places) + [a.item_id for a in anchors]
    routes = {}
    for a in ids:
        for b in ids:
            if a == b:
                continue
            r = RouteEvidence(
                route_evidence_id=f"{a}-{b}", origin_place_id=a, destination_place_id=b,
                origin_lat=40, origin_lon=-80, destination_lat=40, destination_lon=-80,
                direction_key=f"{a}->{b}:walk", mode=TransportMode.WALK,
                route_distance_m=1000, estimated_duration_sec=0, provider="fixture",
                retrieval_timestamp="2027-02-01T00:00:00Z", walking_distance_m=1000)
            routes[r.route_evidence_id] = r
    return OptimizationProblem(brief, places, routes, None, decisions or {})


def dataset():
    def m(slot, interests=(), pace=None, budget=None, **kw):
        return Member(slot, tuple(interests), pace, budget, **kw)
    culture = m("a", ("culture",))
    nature = m("b", ("nature",))
    flex = FlexibleConstraintSpec("f", "time_window", {"earliest_hour": 10}, "preferred")
    ceiling = HardConstraintSpec("h", "budget_ceiling", {"max_total_per_person": 20}, "required")
    anchor = ProtectedCommitment("booked", DAY, 12, 60, "Booking", "Test City", "booked",
                                 price_per_person=15, price_source="verified", currency="USD",
                                 latitude=40, longitude=-80)
    return [
        fixture("majority", (culture, replace(culture, member_slot="c"), nature)),
        fixture("shared", (m("a", ("culture", "nature")), m("b", ("culture", "food"))),
                tags=("culture", "nature", "food")),
        fixture("repeated", (culture, nature), tags=("culture", "culture", "culture", "nature")),
        fixture("unequal", (m("a", ("culture", "food", "art")), nature)),
        fixture("missing", (culture, m("b", submitted=False), nature)),
        fixture("budget", (m("a", ("culture",), budget=15), m("b", ("nature",), budget=80),
                           m("c", ("culture",), budget=80)), prices=(25, 20, 5)),
        fixture("pace", (m("a", ("culture",), "Relaxed"), m("b", ("nature",), "Full schedule")),
                days=2, hours=(9, 17)),
        fixture("unavailable", (culture, m("b", ("mountaineering",)))),
        fixture("hard", (culture, nature), hard=(ceiling,), prices=(15, 15, 5)),
        fixture("protected", (culture, nature), anchors=(anchor,), hours=(9, 11)),
        fixture("privacy", (m("a", ("culture",), budget=37, budget_visibility="planning_only"),
                            m("b", ("nature",), budget=91)), flexible=(flex,)),
        fixture("alternative", (culture, nature), tags=("culture", "nature", "food"),
                prices=(20, 20, 2)),
        fixture("stale", (culture, nature)),
        fixture("unknown_cost", (m("a", ("culture",), budget=25), nature), prices=(None, 10, 10)),
    ]


def measure(problem, result, elapsed_ms):
    """Measure exact verified tags independently of the optimizer's utility."""
    brief, places, draft = problem.brief, problem.places, result.draft
    if draft is None:
        return {"valid": False, "status": result.status.value, "runtime_ms": elapsed_ms}
    selected = [a for d in draft.days for a in d.activities]
    tags = set().union(*(set(t.casefold() for t in places[a.place_id].tags)
                         for a in selected)) if selected else set()
    profiles = [set(t.casefold() for t in p.interests) for p in brief.member_preferences
                if p.submitted and p.interests]
    coverage = [len(p & tags) / len(p) for p in profiles]
    distinct = set().union(*profiles) if profiles else set()
    shared = set.intersection(*profiles) if profiles else set()
    report = validate_draft_itinerary(brief=brief, draft=draft, verified_places=places,
        route_evidence_by_id=problem.routes, current_optimization_fingerprint=problem.fingerprint)
    distance = minutes = 0
    route_complete = True
    for day in draft.days:
        nodes = [(a.place_id, a.start_hour, a.duration_min or 0) for a in day.activities]
        nodes += [(a.item_id, a.start_hour or 0, a.duration_min or 0)
                  for a in brief.protected_commitments if a.day_date == day.day_date]
        nodes.sort(key=lambda x: x[1])
        for (a, _, _), (b, _, _) in zip(nodes, nodes[1:]):
            r = next((r for r in problem.routes.values()
                      if r.origin_place_id == a and r.destination_place_id == b), None)
            if r is None:
                route_complete = False
            else:
                distance += r.route_distance_m or 0
                minutes += r.estimated_duration_sec / 60
    targets = [p.ideal_budget_per_person for p in brief.member_preferences
               if p.submitted and p.ideal_budget_per_person is not None]
    cost_known = report.unknown_price_count == 0
    deviations = [max(0, report.known_cost_per_person - t) for t in targets] if cost_known else []
    pace_targets = [{"relaxed": 180, "balanced": 300, "full schedule": 420}.get(
        (p.travel_style or "").casefold()) for p in brief.member_preferences if p.submitted]
    pace_targets = [p for p in pace_targets if p]
    minutes_by_day = [sum(a.duration_min or 0 for a in day.activities)
        + sum(a.duration_min or 0 for a in brief.protected_commitments if a.day_date == day.day_date)
        for day in draft.days]
    flex = [f for f in brief.flexible_constraints if f.kind == "time_window"]
    aligned = [all(a.start_hour >= float(f.params.get("earliest_hour", 0)) for a in selected)
               for f in flex]
    alternatives = key_alternatives(problem, draft, current_brief=brief)
    stale_rejected = not key_alternatives(problem, draft, current_brief=replace(brief, participant_count=999))
    # Inspect the actual model-facing projection independently of utility scores.
    from app.agents.planner_agent.tools import _serialize_brief
    projected = _serialize_brief(brief)
    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for child in value.values():
                yield from strings(child)
        elif isinstance(value, (list, tuple)):
            for child in value:
                yield from strings(child)
    values = set(strings(projected))
    private_tokens = [p.member_slot for p in brief.member_preferences]
    private_tokens += [f"${p.ideal_budget_per_person:g}" for p in brief.member_preferences
                       if p.ideal_budget_per_person is not None and p.budget_visibility == "planning_only"]
    privacy_violations = sum(token in values for token in private_tokens)
    return {
        "status": result.status.value, "mean_coverage": sum(coverage) / len(coverage) if coverage else None,
        "minimum_coverage": min(coverage) if coverage else None,
        "unserved": sum(c == 0 for c in coverage), "missing_profiles": len(brief.member_preferences) - len(profiles),
        "shared_coverage": len(shared & tags) / len(shared) if shared else None,
        "distinct_coverage": len(distinct & tags) / len(distinct) if distinct else None,
        "flexible_alignment": sum(aligned) / len(aligned) if aligned else None,
        "ideal_budget_deviation": sum(deviations) / len(deviations) if deviations else None,
        "pace_deviation_minutes": (sum(abs(a - b) for a in minutes_by_day for b in pace_targets)
            / (len(minutes_by_day) * len(pace_targets))) if pace_targets and minutes_by_day else None,
        "hard_violations": len(report.violated_constraints), "valid": report.is_valid,
        "known_cost": report.known_cost_per_person, "unknown_price_count": report.unknown_price_count,
        "travel_minutes": minutes if route_complete else None,
        "travel_distance_m": distance if route_complete else None, "runtime_ms": elapsed_ms,
        "model_calls": 0, "tool_calls": 0, "research_calls": 0,
        "privacy_violations": privacy_violations,
        "validated_alternatives": sum(a.validated for a in alternatives),
        "stale_result_rejected": stale_rejected,
    }


def run():
    rows = []
    for problem in dataset():
        modes = {}
        for name, aware, solver in (("pa03b_aggregate", False, True),
                                     ("group_heuristic", True, False), ("group_cp_sat", True, True)):
            p = replace(problem, group_aware=aware)
            started = time.monotonic()
            result = optimize_itinerary(p, use_solver=solver, deadline_seconds=5)
            modes[name] = measure(p, result, round((time.monotonic() - started) * 1000, 2))
        rows.append({"case": problem.brief.trip_id, "modes": modes})
    return {"dataset": "pa03c_group_v1", "oracle": "independent exact verified tags and validator",
            "limitations": "Synthetic coverage is not satisfaction. Privacy count checks the brief projection only. Scripted boundary tests cover model requests, tools, snapshots, traces and outbound guards.",
            "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(run(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
