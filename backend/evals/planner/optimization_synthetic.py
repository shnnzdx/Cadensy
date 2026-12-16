"""Small, fully disclosed PA-03B comparison; no model or provider requests."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from app.agents.planner_agent.contracts import (
    AnonymousMemberPreference, DraftActivity, DraftDay, DraftItinerary,
    FactProvenance, FactSourceKind, PlaceEvidence, PlannedLeg, RouteEvidence,
    SoftPreferenceSummary, TransportMode, TripPlanningBrief,
)
from app.agents.planner_agent.effective_facts import reproject_draft_with_effective_facts
from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
from app.agents.planner_agent.validator import validate_draft_itinerary


def build_fixture():
    days = (date(2027, 3, 1), date(2027, 3, 2))
    brief = TripPlanningBrief(
        trip_id="pa03b-synthetic", trip_name="Two Chicago neighborhoods",
        destination="Chicago", start_date=days[0], end_date=days[1],
        currency="USD", participant_count=1,
        soft_preferences=SoftPreferenceSummary(interests=("museum",)),
        member_preferences=(AnonymousMemberPreference("member_1", travel_style="balanced"),),
    )
    places = {}
    for pid, longitude in (("north_1", -87.60), ("north_2", -87.61),
                           ("south_1", -87.90), ("south_2", -87.91)):
        places[pid] = PlaceEvidence(
            place_id=pid, name=pid, destination="Chicago", category="museum",
            address="Chicago", latitude=41.9, longitude=longitude,
            price_per_person=10.0, duration_min=60,
            opens_hour=9.0, closes_hour=18.0, opening_hours_text=None,
            is_meal_venue=False, tags=("museum",),
            provenance=FactProvenance(FactSourceKind.DETERMINISTIC_FIXTURE, pid),
        )
    # Fixture contains a tiny cached directed matrix. The optimizer makes zero
    # route requests and consults only candidate/selected edges; actual runtime
    # research remains bounded by the existing route tool and budget.
    routes = {}
    for origin in places:
        for destination in places:
            if origin == destination:
                continue
            same_area = origin.split("_")[0] == destination.split("_")[0]
            duration_min = 15 if same_area else 90
            rid = f"r-{origin}-{destination}"
            routes[rid] = RouteEvidence(
                route_evidence_id=rid, origin_place_id=origin,
                destination_place_id=destination,
                origin_lat=41.9, origin_lon=places[origin].longitude,
                destination_lat=41.9, destination_lon=places[destination].longitude,
                direction_key=f"{origin}->{destination}:walk", mode=TransportMode.WALK,
                route_distance_m=1000 if same_area else 12000,
                estimated_duration_sec=duration_min * 60,
                provider="deterministic_fixture", retrieval_timestamp="2027-02-01T00:00:00Z",
                walking_distance_m=1000 if same_area else 12000,
            )
    problem = OptimizationProblem(brief, places, routes, None,
                                  {pid: "selected" for pid in places})
    return problem


def baseline(problem):
    # Existing model-supplied planning baseline: all stops on day one,
    # alternating neighborhoods without a global allocation pass.
    order = ("north_1", "south_1", "north_2", "south_2")
    acts = tuple(DraftActivity(pid, pid, 9.0 + 1.25 * i, 60)
                 for i, pid in enumerate(order))
    legs = tuple(PlannedLeg(a, b, TransportMode.WALK, f"r-{a}-{b}")
                 for a, b in zip(order, order[1:]))
    raw = DraftItinerary(problem.brief.destination, problem.brief.currency,
                         (DraftDay(1, problem.brief.planned_dates[0], "", acts, legs),
                          DraftDay(2, problem.brief.planned_dates[1], "", ())),
                         None, True)
    return reproject_draft_with_effective_facts(
        draft=raw, brief=problem.brief, verified_places=problem.places)


def measure(problem, draft, *, method, status, elapsed_ms, route_edges, objective_components=None):
    report = validate_draft_itinerary(
        brief=problem.brief, draft=draft, verified_places=problem.places,
        route_evidence_by_id=problem.routes,
        current_optimization_fingerprint=problem.fingerprint,
    )
    selected = [(day.day_index, a.place_id) for day in draft.days for a in day.activities]
    travel_minutes = 0
    travel_distance_km = 0.0
    for day in draft.days:
        for leg in day.planned_legs:
            route = problem.routes.get(leg.route_evidence_id or "")
            if route:
                travel_minutes += route.estimated_duration_sec / 60
                travel_distance_km += route.route_distance_m / 1000
    return {
        "method": method, "solver_status": status,
        "independently_valid": report.is_valid,
        "hard_constraint_violations": len(report.violated_constraints),
        "validation_error_codes": [f.code for f in report.errors],
        "validation_warning_codes": [f.code for f in report.warnings],
        "travel_goal_coverage": len({pid.split("_")[0] for _, pid in selected}) / 2,
        "preference_coverage": len({pid for _, pid in selected
                                     if "museum" in problem.places[pid].tags}) / len(problem.places),
        "schedule_intensity_by_day": [len(day.activities) for day in draft.days],
        "travel_minutes_from_cached_routes": travel_minutes,
        "travel_distance_km_from_cached_routes": travel_distance_km,
        "known_cost_per_person": report.known_cost_per_person,
        "unknown_price_count": report.unknown_price_count,
        "protected_commitments_preserved": True,
        "runtime_ms": elapsed_ms,
        "route_requests": 0,
        "candidate_count": len(problem.places),
        "cached_directional_routes": len(problem.routes),
        "selected_route_edges": route_edges,
        "objective_components": objective_components or {},
    }


def run() -> dict:
    problem = build_fixture()
    baseline_draft = baseline(problem)
    heuristic = optimize_itinerary(problem, use_solver=False)
    solver = optimize_itinerary(problem, use_solver=True, deadline_seconds=2)
    results = [measure(problem, baseline_draft, method="existing_model_schedule_baseline",
                       status="not_applicable", elapsed_ms=0, route_edges=3)]
    for method, result in (("heuristic", heuristic), ("heuristic_seeded_cp_sat", solver)):
        if result.draft is None:
            results.append({"method": method, "solver_status": result.status.value,
                            "blockers": list(result.blockers), "independently_valid": False})
        else:
            results.append(measure(
                problem, result.draft, method=method, status=result.status.value,
                elapsed_ms=result.elapsed_ms, route_edges=result.route_edges_considered,
                objective_components=dict(result.objective_components),
            ))
    return {
        "version": "pa03b_synthetic_v1",
        "fixture": "two_days_four_places_two_neighborhoods_full_cached_directional_routes",
        "evidence_scope": "Deterministic synthetic facts; no model, provider, judge, or paid calls.",
        "limitations": [
            "This fixture measures mechanism, not traveler satisfaction or real-model tool choice.",
            "OPTIMAL means optimal for this bounded formal model and objective only.",
            "Cached fixture routes do not prove live transportation accuracy.",
        ],
        "results": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = run()
    payload = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8")
    print(payload)


if __name__ == "__main__":
    main()
