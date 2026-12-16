"""Bounded alternatives for the current draft. No authoritative writes."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from time import monotonic

from . import group_intelligence as group
from .contracts import DraftItinerary, PlannedLeg
from .effective_facts import reproject_draft_with_effective_facts
from .optimization import _route
from .validator import validate_draft_itinerary


@dataclass(frozen=True)
class KeyAlternative:
    replaced_place_id: str
    replacement_place_id: str
    day: date
    draft: DraftItinerary
    validated: bool
    validation_codes: tuple[str, ...]
    cost_change: float | None
    travel_minutes_change: int | None
    coverage_change: int
    pace_change: int
    source_fingerprint: str


def _travel_minutes(draft, problem):
    total = 0
    for day in draft.days:
        combined = [(a.place_id, a.start_hour, a.duration_min) for a in day.activities]
        combined += [(c.item_id, c.start_hour, c.duration_min) for c in problem.brief.protected_commitments
                     if c.day_date == day.day_date]
        combined.sort(key=lambda row: (row[1] if row[1] is not None else -1, row[0]))
        for (a, start, duration), (b, _, _) in zip(combined, combined[1:]):
            if start is None or duration is None:
                return None
            edge = _route(problem, a, b, day.day_date, round(start * 60 + duration))
            if edge is None:
                return None
            total += round(edge.estimated_duration_sec / 60)
    return total


def key_alternatives(problem, primary, *, current_brief=None, limit=2, deadline_at=None):
    """Try at most 24 single replacements in the full trip, preserving selections."""
    if primary is None or primary.optimization_source_fingerprint != problem.fingerprint:
        return ()
    if current_brief is None or _brief_state(current_brief) != _brief_state(problem.brief):
        return ()
    used = {a.place_id for d in primary.days for a in d.activities}
    pool = sorted(p for p, place in problem.places.items()
                  if p not in used and place.provenance.verified and problem.decisions.get(p) != "discarded")
    baseline = group.group_score(problem.brief, problem.places, tuple(used), tuple(problem.places))
    base_travel = _travel_minutes(primary, problem)
    def pace(draft):
        minutes = [sum(a.duration_min or 0 for a in d.activities)
                   + sum(c.duration_min or 0 for c in problem.brief.protected_commitments
                         if c.day_date == d.day_date) for d in draft.days]
        return group.pace_cost(problem.brief, minutes)
    base_pace = pace(primary)
    results, attempts = [], 0
    for di, day in enumerate(primary.days):
        for ai, activity in enumerate(day.activities):
            if problem.decisions.get(activity.place_id) == "selected":
                continue
            for pid in pool:
                if attempts >= 24 or (deadline_at is not None and monotonic() >= deadline_at):
                    return tuple(results[:limit])
                attempts += 1
                place = problem.places[pid]
                if not place.duration_min or place.duration_min <= 0:
                    continue
                replacement = replace(activity, place_id=pid, place_name=place.name,
                                      duration_min=place.duration_min, is_meal=place.is_meal_venue,
                                      rationale="Alternative candidate for review.")
                activities = list(day.activities)
                activities[ai] = replacement
                combined = [(a.place_id, a.start_hour, a.duration_min) for a in activities]
                combined += [(c.item_id, c.start_hour, c.duration_min) for c in problem.brief.protected_commitments
                             if c.day_date == day.day_date]
                combined.sort(key=lambda row: (row[1] if row[1] is not None else -1, row[0]))
                legs = []
                for (a, start, duration), (b, _, _) in zip(combined, combined[1:]):
                    if start is None or duration is None:
                        continue
                    edge = _route(problem, a, b, day.day_date, round(start * 60 + duration))
                    if edge:
                        legs.append(PlannedLeg(a, b, edge.mode, edge.route_evidence_id))
                days = list(primary.days)
                days[di] = replace(day, activities=tuple(activities), planned_legs=tuple(legs))
                draft = reproject_draft_with_effective_facts(
                    draft=replace(primary, days=tuple(days)), brief=problem.brief,
                    verified_places=problem.places, evidence_store=problem.evidence_store)
                report = validate_draft_itinerary(
                    brief=problem.brief, draft=draft, verified_places=problem.places,
                    evidence_store=problem.evidence_store, route_evidence_by_id=problem.routes,
                    planning_skeleton=problem.skeleton, candidate_decisions=problem.decisions,
                    current_optimization_fingerprint=problem.fingerprint,
                    current_brief=current_brief, require_current_brief=True)
                codes = tuple(sorted({f.code for f in report.errors}))
                # Never offer a known hard violation. Missing evidence remains provisional.
                if any("UNVERIFIED" not in code and "UNKNOWN" not in code
                       and code not in {"ROUTE_EVIDENCE_MISSING", "CURRENCY_CONVERSION_MISSING"} for code in codes):
                    continue
                ids = (used - {activity.place_id}) | {pid}
                delta = group.group_score(problem.brief, problem.places, tuple(ids), tuple(problem.places)) - baseline
                cost = (draft.estimated_known_cost_per_person - primary.estimated_known_cost_per_person
                        if not draft.has_unknown_prices and not primary.has_unknown_prices
                        and draft.estimated_known_cost_per_person is not None
                        and primary.estimated_known_cost_per_person is not None else None)
                travel = _travel_minutes(draft, problem)
                travel_delta = travel - base_travel if travel is not None and base_travel is not None else None
                pace_delta = pace(draft) - base_pace
                if (delta <= 0 and not (cost is not None and cost < 0)
                        and not (travel_delta is not None and travel_delta < 0) and pace_delta >= 0):
                    continue
                results.append(KeyAlternative(activity.place_id, pid, day.day_date, draft, report.is_valid,
                                              codes, cost, travel_delta, delta, pace_delta, problem.fingerprint))
                if len(results) >= limit:
                    return tuple(results)
    return tuple(results)


def _brief_state(brief):
    # Reader timestamps change on every read. All planning and visibility fields remain relevant.
    return replace(brief, provenance=replace(brief.provenance, retrieved_at_iso=None))
