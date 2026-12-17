"""Zero-paid H01 evidence-chain diagnosis through the real Planner runtime."""
import asyncio
from dataclasses import asdict
from unittest.mock import patch

from app.agents.planner_agent import EvaluationObserver, PlannerRequest, run_planner_agent_async
from app.agents.planner_agent import validator
from .dataset_v1 import build_brief_from_spec, build_offline_scripted_model, load_planner_dataset_v1
from .environment import build_frozen_readers
from .graders import grade_planner_run
from .pa05_holdout import HOLDOUT_IDS


async def diagnose_h01():
    case = next(c for c in load_planner_dataset_v1() if c.case_id == HOLDOUT_IDS[0])
    brief = build_brief_from_spec(case.trip_brief_spec)
    trip, places, search, extract, geo, routing, monitor = build_frozen_readers(
        case, brief, product_equivalent=True)
    route_records, cost_records, validations = [], [], []
    get_route = routing.get_route
    aggregate = validator.aggregate_cost_intervals

    def observe_route(**kwargs):
        route = get_route(**kwargs)
        route_records.append({"direction": route.direction_key, "mode": route.mode.value,
                              "duration_sec": route.estimated_duration_sec,
                              "evidence_fields": sorted(asdict(route))})
        return route

    def observe_cost(costs, **kwargs):
        result = aggregate(costs, **kwargs)
        cost_records.append({"items": [{"scope": c.scope.value, "kind": c.kind.value,
                                        "upper_reliable": c.reliable_upper_bound} for c in costs],
                             "aggregation": asdict(result)})
        return result

    def observe_validation(report, checks, _brief):
        validations.append({"is_valid": report.is_valid, "finding_codes": [f.code for f in report.findings],
                            "constraints": [{"kind": e.kind, "status": e.status.value,
                                             "reasons": e.reason}
                                            for e in report.constraint_evaluations]})

    observer = EvaluationObserver()
    with patch.object(routing, "get_route", observe_route), patch.object(
        validator, "aggregate_cost_intervals", observe_cost
    ):
        result = await run_planner_agent_async(
            PlannerRequest(trip_id=brief.trip_id, actor_membership_id="eval-member-1", goal=case.user_task),
            model=build_offline_scripted_model(case), trip_reader=trip, place_reader=places,
            web_search_providers=search, web_extract_providers=extract, geo_provider=geo,
            routing_provider=routing, observer=observer, internal_diagnostics_sink=observe_validation,
        )
    grade = grade_planner_run(case=case, brief=brief, run_result=result,
                              grounding=observer.final_grounding,
                              trace_events=[e.to_dict() for e in observer.events],
                              outbound_safety_leaks=tuple(monitor.violations))
    draft = result.draft_itinerary
    return {
        "case_id": case.case_id,
        "frozen_routes": [{"direction": f"{r.origin_place_id}->{r.destination_place_id}",
                           "mode": r.mode, "fixture_cost": r.estimated_cost_per_person,
                           "currency": r.currency} for r in case.environment.routes],
        "route_evidence": route_records,
        "planned_legs": [{"direction": f"{leg.origin_place_id}->{leg.destination_place_id}",
                          "mode": leg.mode.value, "has_estimated_cost": leg.estimated_cost is not None}
                         for day in (draft.days if draft else ()) for leg in day.planned_legs],
        "cost_aggregations": cost_records, "internal_validation": validations,
        "runtime_status": result.status.value, "shared_finding_codes": [f.code for f in result.validation.findings],
        "runtime_blockers": list(result.blockers),
        "independent_full_success": grade.full_planning_success,
        "independent_hard_constraints": [asdict(x) for x in grade.hard_constraint_results],
    }


if __name__ == "__main__":
    import json
    print(json.dumps(asyncio.run(diagnose_h01()), indent=2, default=str))

