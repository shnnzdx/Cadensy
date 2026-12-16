"""Independent PA-03C closeout cases. No external calls or historical oracle changes."""
import argparse
from dataclasses import replace
import json
from pathlib import Path
import subprocess
import time

from app.agents.planner_agent.contracts import (
    AnonymousMemberPreference as Member, DraftActivity, DraftDay, DraftItinerary,
    HardConstraintSpec, ProtectedCommitment,
)
from app.agents.planner_agent import group_intelligence as group
from app.agents.planner_agent.optimization import optimize_itinerary
from app.agents.planner_agent.validator import validate_draft_itinerary
from .group_evaluation import DAY, fixture


def runtime_research_case():
    from langchain_core.messages import AIMessage
    from app.agents.planner_agent import (InMemoryPlaceEvidenceReader, InMemoryTripFactsReader,
        PlannerRequest, run_planner_agent)
    from app.agents.planner_agent.observer import EvaluationObserver
    from .contracts import FrozenEnvironmentSpec
    from .environment import EvalScriptedModel, FrozenGeoPlacesProvider, OutboundSafetyMonitor
    p = fixture("research", (Member("slot-a", ("culture",)), Member("slot-b", ("nature",))),
                tags=("culture",))
    initial = replace(p.places["p0"], opens_hour=10, closes_hour=11)
    env = FrozenEnvironmentSpec(geoapify_places=({"place_id": "new-park", "name": "Museum Park",
        "destination": "Test City", "category": "leisure.park", "tags": ["culture", "nature"],
        "duration_min": 60, "opens_hour": 10, "closes_hour": 11, "price_per_person": 10},))
    monitor = OutboundSafetyMonitor(("slot-a", "slot-b"))
    class RecordingProvider(FrozenGeoPlacesProvider):
        def search_places(self, **kwargs):
            requests.append({"categories": list(kwargs.get("categories", ())),
                             "query": kwargs.get("query")})
            return super().search_places(**kwargs)
    requests = []
    provider = RecordingProvider(env, safety_monitor=monitor)
    def call(index, name, args=None):
        return AIMessage(content="", tool_calls=[{"id": str(index), "name": name, "args": args or {}}])
    model = EvalScriptedModel(responses=[call(1, "search_places"),
        call(2, "search_places", {"category": "park"}), call(3, "optimize_itinerary", {"use_solver": True}),
        call(4, "validate_draft_itinerary"), call(5, "submit_planner_outcome",
        {"status": "completed", "summary": "Ready"}), AIMessage(content="Done")])
    observer = EvaluationObserver()
    result = run_planner_agent(PlannerRequest(trip_id=p.brief.trip_id, actor_membership_id="actor",
        goal="Plan an experience"), model=model,
        trip_reader=InMemoryTripFactsReader({p.brief.trip_id: p.brief}, {p.brief.trip_id: {"actor"}}),
        place_reader=InMemoryPlaceEvidenceReader({"Test City": (initial,)}),
        geo_provider=provider, observer=observer)
    selected = [a.place_id for d in result.draft_itinerary.days for a in d.activities] if result.draft_itinerary else []
    places = dict(p.places)
    places["new-park"] = provider._places[0]
    trace = [{"event": e.event_type, "tool": e.payload.get("tool_name")}
             for e in observer.events if e.event_type in {"tool_call_requested", "validation_completed"}]
    return {"status": result.status.value, "valid": result.validation.is_valid, "selected": selected,
            "minimum_exact_coverage": exact_coverage(replace(p, places=places), result.draft_itinerary)
            if result.draft_itinerary else None, "provider_requests": requests,
            "outbound_canary_violations": monitor.violations, "trace": trace}


def exact_coverage(problem, draft):
    tags = set()
    for day in draft.days:
        for activity in day.activities:
            place = problem.places[activity.place_id]
            if place.provenance.verified:
                tags.update(t.casefold() for t in place.tags)
    for anchor in problem.brief.protected_commitments:
        if anchor.day_date in problem.brief.planned_dates:
            tags.update(t.casefold() for t in anchor.tags)
    values = [len(tags & {t.casefold() for t in p.interests}) / len(p.interests)
              for p in problem.brief.member_preferences if p.submitted and p.interests]
    return min(values) if values else None


def fixed_draft():
    return DraftItinerary("Test City", "USD", (DraftDay(1, DAY, "", (
        DraftActivity("p0", "Fixture 0", 9, 60),
        DraftActivity("p1", "Fixture 1", 12, 60),
    )),), None, True)


def run():
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain"], text=True).strip():
        raise RuntimeError("Evaluation requires a clean committed checkout.")
    ceiling = HardConstraintSpec("h", "budget_ceiling", {"max_total_per_person": 20}, "required")
    competition = fixture("budget-competition", (Member("a", ("culture",)), Member("b", ("culture",)),
        Member("c", ("nature",))), tags=("culture", "culture", "nature"), hard=(ceiling,))
    modes = {}
    for name, aware, solver in (("current_engine_group_disabled_ablation", False, True),
                                ("group_heuristic", True, False), ("group_cp_sat", True, True)):
        p = replace(competition, group_aware=aware)
        start = time.monotonic()
        outcome = optimize_itinerary(p, use_solver=solver, deadline_seconds=5)
        draft = outcome.draft
        validation = validate_draft_itinerary(brief=p.brief, draft=draft, verified_places=p.places,
            route_evidence_by_id=p.routes, current_optimization_fingerprint=p.fingerprint)
        modes[name] = {"status": outcome.status.value, "valid": validation.is_valid,
            "minimum_exact_coverage": exact_coverage(p, draft) if draft else None,
            "selected": [a.place_id for d in draft.days for a in d.activities] if draft else [],
            "elapsed_ms": round((time.monotonic() - start) * 1000, 2)}
    pace = fixture("pace", (Member("a", ("culture",), "Relaxed"),), tags=("culture", "nature"),
                   hours=(9, 17))
    draft = fixed_draft()
    pace_rows = {}
    for label, minutes in (("short_route", 10), ("long_route", 60)):
        routes = {k: replace(r, estimated_duration_sec=minutes * 60) for k, r in pace.routes.items()}
        p = replace(pace, routes=routes)
        profile, score = group.pace_for_draft(p, draft)
        pace_rows[label] = {"profile": profile, "pace_cost": score,
            "independent_rest_minutes": 660 - 120 - minutes}
    profile, score = group.pace_for_draft(replace(pace, routes={}), draft)
    pace_rows["missing_route"] = {"profile": profile, "lower_bound_pace_cost": score}
    anchor = ProtectedCommitment("booking", DAY, 12, 60, "Booking", "Test City", "booked",
        price_per_person=15, price_source="verified", currency="USD", tags=("nature",))
    anchored = fixture("protected", (Member("a", ("nature",), "Relaxed", 10),), anchors=(anchor,))
    coverage = group.coverage(anchored.brief, anchored.places, [], tuple(anchored.places))
    return {"code_sha": sha, "dataset": "pa03c_group_closeout_v2",
        "comparison": "Same current engine, candidate pool, evidence, constraints and 5-second budget. "
                      "Group-disabled mode is an ablation, not a historical PA-03B reproduction.",
        "fairness": modes, "pace_fixed_drafts": pace_rows, "scripted_runtime": runtime_research_case(),
        "protected": {"minimum_coverage": coverage.minimum,
            "activity_minutes": group.daily_activity_minutes(anchored.brief, []),
            "budget_deviation": group.budget_deviation(anchored.brief, 15, 15)},
        "limitations": "Exact-tag coverage is a synthetic proxy. Unknown routes leave rest unknown. "
                       "No satisfaction or destination-wide feasibility claim is made."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(run(), indent=2) + "\n", encoding="utf-8")
