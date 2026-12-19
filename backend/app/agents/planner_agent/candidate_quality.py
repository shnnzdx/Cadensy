"""Deterministic comparison of candidates against the same current evidence."""
from collections import Counter
from dataclasses import replace

from .completion import evaluate_requirements
from .contracts import ConstraintEvaluationStatus, EvidenceStatus

_MISSING = {
    "MISSING_DRAFT", "UNKNOWN_OPENING_HOURS", "UNKNOWN_PRICE", "UNKNOWN_DURATION",
    "ROUTE_EVIDENCE_MISSING", "PROTECTED_ROUTE_UNVERIFIED", "FACT_NOT_SEMANTICALLY_VERIFIED",
    "HARD_CONSTRAINT_UNVERIFIED_BUDGET", "HARD_CONSTRAINT_UNVERIFIED_WALK_LIMIT",
    "HARD_CONSTRAINT_UNVERIFIED_TIME_WINDOW", "HARD_CONSTRAINT_UNVERIFIED_DIETARY",
    "CURRENCY_CONVERSION_MISSING", "PROTECTED_COST_UNKNOWN",
    "INCOMPLETE_DAY_COVERAGE", "UNFILLED_PLANNING_NEEDS", "EMPTY_DAY", "EMPTY_ITINERARY",
}


def experience(problem, draft):
    """Keep unmeasured travel and idle time unknown while tracking verified vs unverified legs."""
    if not draft:
        return {"window_misses": 0, "priority_misses": 0, "travel_minutes": None,
                "rest_minutes": 0, "meal_minutes": 0, "idle_minutes": None,
                "estimated_durations": 0, "gap_minutes": 0, "exploration_minutes": 0,
                "verified_legs": 0, "unverified_legs": 0}
    intents = {(d.day_date, i.place_id): i for d in (problem.skeleton.days if problem.skeleton else ())
               for i in d.activity_intents}
    scheduled = {(d.day_date, a.place_id) for d in draft.days for a in d.activities}
    misses = priority = rest = meals = exploration = estimates = gaps = travel = idle = 0
    verified_legs = unverified_legs = 0
    unknown = False
    for day in draft.days:
        acts = sorted(day.activities, key=lambda a: a.start_hour)
        for a in acts:
            intent = intents.get((day.day_date, a.place_id))
            if intent and intent.preferred_start_hour is not None and (
                a.duration_min is None or a.start_hour < intent.preferred_start_hour or
                a.start_hour + a.duration_min / 60 > intent.preferred_end_hour):
                misses += 1
            if a.is_meal:
                meals += a.duration_min or 0
            elif intent and intent.purpose.strip().casefold() in {"rest", "intentional rest"}:
                rest += a.duration_min or 0
            elif intent and intent.purpose.strip().casefold() in {"flexible exploration", "free exploration"}:
                exploration += a.duration_min or 0
            estimates += a.duration_source in {"model_estimate", "category_estimate"}
        for a, b in zip(acts, acts[1:]):
            gap = max(0, round((b.start_hour - a.start_hour) * 60 - (a.duration_min or 0)))
            gaps += gap
            leg = next((l for l in day.planned_legs if l.origin_place_id == a.place_id
                        and l.destination_place_id == b.place_id), None)
            route = problem.routes.get(leg.route_evidence_id) if leg else None
            from .contracts import route_evidence_applies
            if (not route or route.status != EvidenceStatus.SUPPORTED or a.duration_min is None
                    or route.origin_place_id != a.place_id or route.destination_place_id != b.place_id
                    or not route_evidence_applies(route, day_date=day.day_date,
                        departure_hour=a.start_hour + a.duration_min / 60)):
                unknown = True
                unverified_legs += 1
            else:
                verified_legs += 1
                minutes = round(route.estimated_duration_sec / 60)
                travel += minutes
                idle += max(0, gap - minutes - (leg.buffer_min or 0))
    priority = sum(i.priority for key, i in intents.items() if key not in scheduled)
    return {"window_misses": misses, "priority_misses": priority, "travel_minutes": None if unknown else travel,
            "rest_minutes": rest, "meal_minutes": meals, "idle_minutes": None if unknown else idle,
            "estimated_durations": estimates, "gap_minutes": gaps, "exploration_minutes": exploration,
            "verified_legs": verified_legs, "unverified_legs": unverified_legs}


def assess(workspace, problem, before, after, validate):
    """Return an explainable decision. New safety findings veto replacement."""
    if before is None:
        report = validate(after)
        severe = [f.code for f in report.errors if f.code not in _MISSING]
        return (not severe, "initial_candidate" if not severe else "unsafe_candidate")
    old, new = validate(before), validate(after)
    def safety(report):
        return Counter((f.code, f.day_index, f.place_id) for f in report.errors if f.code not in _MISSING)
    if safety(new) - safety(old):
        return False, "new_safety_conflict"
    if safety(new):
        if sum(safety(new).values()) >= sum(safety(old).values()):
            return False, "unresolved_safety_conflict"
        return True, "reduced_safety_conflict"
    if safety(old):
        return True, "removed_safety_conflict"
    def task(draft, report):
        checks = evaluate_requirements(workspace.completion_requirements or (), replace(workspace, draft_itinerary=draft))
        missing = sum(c.status != ConstraintEvaluationStatus.SATISFIED for c in checks)
        return (missing, not report.is_valid, len({f.code for f in report.errors if f.code in _MISSING}))
    a, b = task(before, old), task(after, new)
    if a != b:
        return (b < a, "better_task_coverage" if b < a else "worse_task_coverage")
    def score(draft, report):
        e = experience(problem, draft)
        activities = [a for d in draft.days for a in d.activities]
        unknown_facts = sum(len(set(a.unknown_fields) & {"opening_hours", "price_per_person"})
                            for a in activities)
        missing_count = sum(1 for f in report.errors if f.code in _MISSING)
        # Keep priority/window quality ahead of evidence counts so a weaker draft
        # never replaces a superior one merely by dropping stops to lower missing legs,
        # while partial verified route/evidence reductions break ties honestly.
        return (e["priority_misses"], e["window_misses"], e["estimated_durations"],
                unknown_facts, e["unverified_legs"], missing_count,
                e["travel_minutes"] if e["travel_minutes"] is not None else float("inf"),
                e["idle_minutes"] if e["idle_minutes"] is not None else float("inf"))
    # Avoid treating a missing route as zero travel or idle.
    return (True, "better_experience") if score(after, new) < score(before, old) else (False, "preserve_existing")


def classify_result(result) -> str:
    """Classify a PlannerRunResult into the four Draft-first evaluation tiers.

    Returns one of: ``completed``, ``verified_feasible``, ``provisional_draft``,
    ``semantic_proposal``, or ``none``. Does not alter outcome enums or persistence.
    """
    if result.draft_itinerary is not None:
        if result.validation.is_valid:
            return "completed" if result.status.value == "completed" else "verified_feasible"
        if not getattr(result.validation, "has_known_safety_conflict", False):
            severe = [
                f.code for f in result.validation.errors
                if f.code not in _MISSING and f.code != "REQUIRED_CONSTRAINT_REVIEW"
            ]
            if not severe:
                return "provisional_draft"
    if result.semantic_plan and result.semantic_plan.get("days"):
        return "semantic_proposal"
    return "none"

