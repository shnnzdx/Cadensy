"""Run-scoped, framework-neutral itinerary optimization.

The model is deliberately a candidate generator. Its status describes the
bounded mathematical model; only ``validate_draft_itinerary`` can certify a
business itinerary. No provider requests or authoritative Plan writes occur.
"""

from __future__ import annotations

import hashlib
import math
import time
import threading
from functools import lru_cache
from dataclasses import dataclass, replace
from datetime import date
from enum import Enum
from typing import Callable, Mapping

from .execution_measurements import measured_execution
from app.domain.constraints.walking import DayWalking, WalkingStatus, walking_transfer_for_route, evaluate_walking_limit
from .contracts import (
    DraftActivity, DraftDay, DraftItinerary, EvidenceStatus, PlaceEvidence,
    PlannedLeg, PlanningSkeleton, ProtectedCommitment, RouteEvidence,
    TransportMode, TripPlanningBrief,
    route_evidence_applies,
)
from .effective_facts import resolve_effective_activity_facts, reproject_draft_with_effective_facts
from .duration_resolution import resolve_duration
from .opening_hours import evaluate_opening_hours
from .contracts import OpeningHoursStatus
from . import group_intelligence as group


class OptimizationStatus(str, Enum):
    OPTIMAL = "optimal"
    FEASIBLE = "feasible"
    INFEASIBLE = "infeasible"
    UNKNOWN = "unknown"
    MODEL_INVALID = "model_invalid"
    ERROR = "error"


@dataclass(frozen=True)
class RepairBounds:
    frozen: tuple[tuple[str, int, int, int], ...]
    days: tuple[int, ...]
    original: tuple[tuple[str, int, int, int], ...]
    mutable_limit: int | None = None


@dataclass(frozen=True)
class OptimizationProblem:
    brief: TripPlanningBrief
    places: Mapping[str, PlaceEvidence]
    routes: Mapping[str, RouteEvidence]
    skeleton: PlanningSkeleton | None
    decisions: Mapping[str, str]
    evidence_store: object | None = None
    group_aware: bool = True
    repair_bounds: RepairBounds | None = None
    category_estimates_enabled: bool = False

    def __post_init__(self):
        if self.evidence_store is not None and self.evidence_store.invalidated_place_ids:
            eligible = self.evidence_store.is_place_eligible
            object.__setattr__(self, "places", {k: p for k, p in self.places.items() if eligible(k)})
            object.__setattr__(self, "routes", {k: r for k, r in self.routes.items()
                               if eligible(r.origin_place_id) and eligible(r.destination_place_id)})

    @property
    def fingerprint(self) -> str:
        # A run-local revision token: source facts, route evidence, Plan revision,
        # skeleton and decisions all contribute. Never trust it across runs.
        facts = self.evidence_store
        fact_rows = tuple(sorted((repr(x) for x in facts.query(limit=10000).get("facts", ()))) ) if facts is not None else ()
        payload = repr((self.brief, tuple(sorted(self.places.items())),
                        tuple(sorted(self.routes.items())), self.skeleton,
                        tuple(sorted(self.decisions.items())), fact_rows, self.group_aware))
        if facts is not None and facts.invalidated_place_ids:
            payload += repr(tuple(sorted(facts.invalidated_place_ids)))
        if self.repair_bounds is not None:
            payload += repr(self.repair_bounds)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


@dataclass(frozen=True)
class _Option:
    place_id: str
    day_index: int
    start_min: int
    duration_min: int
    score: int
    cost_upper_cents: int | None
    cost_lower_cents: int

    @property
    def end_min(self) -> int:
        return self.start_min + self.duration_min


@dataclass(frozen=True)
class OptimizationResult:
    status: OptimizationStatus
    draft: DraftItinerary | None
    source_fingerprint: str
    method: str
    elapsed_ms: int
    candidate_count: int
    route_edges_considered: int
    route_verification_needed: tuple[tuple[str, str], ...]
    blockers: tuple[str, ...] = ()
    provisional_reasons: tuple[str, ...] = ()
    objective_components: tuple[tuple[str, int], ...] = ()
    time_granularity_min: int = 15
    omitted_optional_reasons: tuple[tuple[str, str], ...] = ()


def _distance_km(a: PlaceEvidence | ProtectedCommitment, b: PlaceEvidence | ProtectedCommitment) -> float | None:
    if a.latitude is None or a.longitude is None or b.latitude is None or b.longitude is None:
        return None
    lat1, lat2 = math.radians(a.latitude), math.radians(b.latitude)
    dlat = lat2 - lat1
    dlon = math.radians(b.longitude - a.longitude)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6371.0 * 2 * math.asin(min(1.0, math.sqrt(h)))


def _route(problem: OptimizationProblem, origin: str, destination: str,
           day_date: date, depart_min: int) -> RouteEvidence | None:
    matches = [r for r in problem.routes.values()
               if r.origin_place_id == origin and r.destination_place_id == destination
               and route_evidence_applies(r, day_date=day_date, departure_hour=depart_min / 60)]
    return min(matches, key=lambda r: (r.estimated_duration_sec, r.route_evidence_id)) if matches else None


def _hard_window(problem: OptimizationProblem) -> tuple[int, int]:
    earliest, latest = 9 * 60, 20 * 60
    for hc in problem.brief.hard_constraints:
        if hc.kind == "time_window":
            if hc.params.get("earliest_hour") is not None:
                earliest = max(earliest, math.ceil(float(hc.params["earliest_hour"]) * 60))
            if hc.params.get("latest_hour") is not None:
                latest = min(latest, math.floor(float(hc.params["latest_hour"]) * 60))
    return earliest, latest


def _pace_target(problem: OptimizationProblem) -> int:
    paces = [(m.travel_style or "").casefold() for m in problem.brief.member_preferences if m.submitted]
    if not paces:
        paces = [s.strip().casefold() for s in problem.brief.soft_preferences.travel_styles if s.strip()]
    # A preliminary group compromise, never a group-utility or fairness score.
    if "relaxed" in paces:
        return 2
    if paces and all(p in {"full schedule", "full"} for p in paces):
        return 4
    return 3


def _soft_pace_spec(problem: OptimizationProblem) -> tuple[str, int, int, int] | None:
    """Return (style, soft_primary_target, soft_total_target, soft_active_min) when explicit pace is set."""
    paces = [
        (m.travel_style or "").strip().casefold()
        for m in problem.brief.member_preferences
        if m.submitted and (m.travel_style or "").strip()
    ]
    if not paces:
        paces = [s.strip().casefold() for s in problem.brief.soft_preferences.travel_styles if s.strip()]
    if not paces:
        return None
    if "relaxed" in paces:
        return ("relaxed", 2, 3, 225)
    if all(p in {"full schedule", "full"} for p in paces):
        return ("full", 4, 5, 450)
    if "balanced" in paces:
        return ("balanced", 3, 4, 330)
    return None


def _semantic_optional_pace_penalty(
    problem: OptimizationProblem,
    *,
    day_index: int,
    existing_rows: list[_Option],
    anchors_on_day: list[tuple[str, int, int]],
    candidate: _Option,
    intent_priorities: dict[tuple[int, str], int],
    known_travel_min: int,
    spec: tuple[str, int, int, int],
) -> float:
    """Soft pace penalty for adding an optional (non-'selected') activity on a paced day.

    Never drops required ('selected') activities or protected commitments. Low-priority
    optional/backup stops yield first; short complementary stops (<45m) and a single meal
    weigh less than primary experiences; duplicate same-day meals are gently discouraged on
    relaxed/balanced days.
    """
    if problem.decisions.get(candidate.place_id) == "selected":
        return 0.0
    style, primary_target, total_target, active_min_target = spec
    day_rows = [r for r in existing_rows if r.day_index == day_index]
    place = problem.places.get(candidate.place_id)
    if place is None:
        return 0.0

    def _classify(pid: str, dur: int) -> tuple[bool, bool, bool]:
        p = problem.places.get(pid)
        is_meal = bool(p and p.is_meal_venue)
        is_short = dur < 45
        is_primary = not is_meal and not is_short
        return is_primary, is_meal, is_short

    existing_primary = 0
    existing_meals = 0
    existing_active = sum(end - start for _, start, end in anchors_on_day)
    existing_primary += sum(1 for _, start, end in anchors_on_day if (end - start) >= 45)
    for row in day_rows:
        pr, ml, _ = _classify(row.place_id, row.duration_min)
        existing_primary += int(pr)
        existing_meals += int(ml)
        existing_active += row.duration_min

    cand_primary, cand_meal, cand_short = _classify(candidate.place_id, candidate.duration_min)
    new_primary = existing_primary + int(cand_primary)
    new_total = len(day_rows) + len(anchors_on_day) + 1
    new_active = existing_active + candidate.duration_min + known_travel_min

    priority = intent_priorities.get((day_index, candidate.place_id), 1)
    # Low-priority optional backups (p0/p1) yield first; p3 primary picks resist unless clearly dense.
    factor = 1.65 if priority <= 1 else (1.15 if priority == 2 else 0.75)

    penalty = 0.0
    if cand_meal and existing_meals >= 1 and style in {"relaxed", "balanced"}:
        penalty += (260.0 if style == "relaxed" else 150.0) * factor
    if new_primary > primary_target:
        penalty += 240.0 * (new_primary - primary_target) * factor
    if new_total > total_target:
        stop_weight = 0.55 if cand_short else 1.0
        penalty += 210.0 * (new_total - total_target) * stop_weight * factor
    if new_active > active_min_target:
        over_min = new_active - active_min_target
        penalty += (over_min * (3.2 if style == "relaxed" else 2.2)) * factor
    return penalty


def _time_granularity(problem: OptimizationProblem) -> int:
    if any(c.kind == "time_window" and any(
        value is not None and math.isfinite(float(value)) and round(float(value) * 60) % 15 != 0
        for value in (c.params.get("earliest_hour"), c.params.get("latest_hour")))
        for c in problem.brief.hard_constraints):
        return 5
    if any(c.start_hour is not None and math.isfinite(c.start_hour)
           and round(c.start_hour * 60) % 15 != 0
           for c in problem.brief.protected_commitments):
        return 5
    if any(p.opens_hour is not None and p.closes_hour is not None
           and 0 < p.closes_hour - p.opens_hour <= 2
           for p in problem.places.values()):
        return 5
    return 15


def _sample_feasible_starts(starts: list[int], *, step_min: int,
                            anchor_targets: list[int], limit: int = 4) -> tuple[list[int], bool]:
    """Bound a fully opening-hours-filtered start domain without hiding its limits."""
    if len(starts) <= limit:
        return starts, False

    segments: list[list[int]] = []
    for minute in starts:
        if not segments or minute != segments[-1][-1] + step_min:
            segments.append([minute])
        else:
            segments[-1].append(minute)

    anchor_samples = sorted({
        min(starts, key=lambda minute: (abs(minute - target), minute))
        for target in anchor_targets
    }, key=lambda minute: (min(abs(minute - target) for target in anchor_targets), minute)) if anchor_targets else []
    selected = anchor_samples[:limit]

    # Keep at least one representative from each feasible opening segment when
    # the bounded option budget permits; prefer segments nearest fixed anchors.
    representatives = [segment[len(segment) // 2] for segment in segments]
    representatives.sort(key=lambda minute: (
        min((abs(minute - target) for target in anchor_targets), default=0), minute
    ))
    for minute in representatives:
        if len(selected) >= limit:
            break
        if minute not in selected:
            selected.append(minute)

    # Endpoints allow adjacent full-duration visits in a narrow opening window.
    for minute in (starts[0], starts[-1]):
        if len(selected) < limit and minute not in selected:
            selected.append(minute)

    # Use any remaining slots to spread options through long feasible segments.
    remaining = [minute for minute in starts if minute not in selected]
    while len(selected) < limit and remaining:
        target_index = round((len(selected) + 1) * (len(remaining) - 1) /
                             max(1, limit - len(selected) + 1))
        selected.append(remaining.pop(min(target_index, len(remaining) - 1)))
    return sorted(selected), len(selected) < len(starts)


def _mandatory_budget_exceeded(problem: OptimizationProblem, options: list[_Option]) -> bool:
    """Prove hard-budget infeasibility using only mandatory, reliable lower costs."""
    selected_ids = {pid for pid, decision in problem.decisions.items() if decision == "selected"}
    selected_cost = 0
    for place_id in selected_ids:
        candidate_options = [option for option in options if option.place_id == place_id]
        if not candidate_options:
            continue
        selected_cost += min(option.cost_lower_cents for option in candidate_options)
    anchor_cost = sum(
        math.ceil(commitment.price_per_person * 100 - 1e-9)
        for commitment in problem.brief.protected_commitments
        if commitment.price_per_person is not None
        and math.isfinite(commitment.price_per_person)
        and commitment.price_per_person >= 0
        and commitment.price_source == "verified"
        and commitment.currency == problem.brief.currency
    )
    for constraint in problem.brief.hard_constraints:
        if constraint.kind != "budget_ceiling":
            continue
        if constraint.params.get("max_total_per_person") is None:
            continue
        limit = math.floor(float(constraint.params["max_total_per_person"]) * 100 + 1e-9)
        if anchor_cost + selected_cost > limit:
            return True
    return False


def _place_terms(place: PlaceEvidence) -> set[str]:
    return {t.casefold() for t in place.tags} | ({place.category.casefold()} if place.category else set())


def _options(problem: OptimizationProblem, should_stop: Callable[[], bool] = lambda: False) -> tuple[list[_Option], list[str]]:
    dates = problem.brief.planned_dates
    earliest, latest = _hard_window(problem)
    interests = {t.casefold() for t in problem.brief.soft_preferences.interests}
    soft_selections = getattr(problem.brief.soft_preferences, "interest_selections", ()) or ()
    options: list[_Option] = []
    gaps: list[str] = []
    step_min = _time_granularity(problem)
    anchors_by_day, _ = _anchors(problem)
    for pid, place in sorted(problem.places.items()):
        if should_stop():
            break
        if problem.decisions.get(pid) == "discarded" or not place.provenance.verified:
            continue
        avoided = {str(t).casefold() for hc in problem.brief.hard_constraints
                   if hc.kind == "avoid_tag" for t in hc.params.get("tags", ())}
        tags = _place_terms(place)
        if tags & avoided:
            continue
        if place.is_meal_venue:
            diets = {str(t).casefold() for hc in problem.brief.hard_constraints
                     if hc.kind == "dietary" for t in hc.params.get("required_tags", ())}
            if diets and not diets <= {t.casefold() for t in place.dietary_tags}:
                gaps.append(f"dietary:{pid}")
                continue
        if problem.group_aware and group.known_profiles(problem.brief):
            interest_bonus = 0
        elif soft_selections:
            matched_soft = sum(1 for sel in soft_selections if group.match_interest(sel, place) > 0)
            interest_bonus = 80 * min(3, matched_soft)
        else:
            interest_bonus = 80 * min(3, len(tags & interests))
        base_score = 100 + interest_bonus
        if problem.decisions.get(pid) == "selected":
            base_score += 500
        elif problem.decisions.get(pid) == "shortlisted":
            base_score += 120
        for day_index, day_date in enumerate(dates, 1):
            if problem.skeleton and any(i.place_id == pid for d in problem.skeleton.days
                                        for i in d.activity_intents) and not any(
                    d.day_date == day_date and any(i.place_id == pid for i in d.activity_intents)
                    for d in problem.skeleton.days):
                continue
            intent = next((i for d in (problem.skeleton.days if problem.skeleton else ())
                           if d.day_date == day_date for i in d.activity_intents
                           if i.place_id == pid), None)
            resolution = resolve_duration(place, intent, allow_category=problem.category_estimates_enabled)
            duration = resolution.minutes if resolution else None
            if duration is None or duration <= 0:
                gaps.append(f"duration:{pid}")
                continue
            if any(hc.kind == "date_range" and
                   ((hc.params.get("start") and day_date < date.fromisoformat(str(hc.params["start"]))) or
                    (hc.params.get("end") and day_date > date.fromisoformat(str(hc.params["end"]))))
                   for hc in problem.brief.hard_constraints):
                continue
            eff = resolve_effective_activity_facts(
                place=place, day_date=day_date, trip_currency=problem.brief.currency,
                participant_count=max(1, problem.brief.participant_count),
                evidence_store=problem.evidence_store,
            )
            upper = (math.ceil(eff.cost.max_amount * 100 - 1e-9)
                     if eff.cost.reliable_upper_bound and eff.cost.max_amount is not None else None)
            lower = (math.ceil(eff.cost.min_amount * 100 - 1e-9)
                     if eff.cost.reliable_lower_bound and eff.cost.min_amount is not None else 0)
            intended = any(d.day_date == day_date and pid in d.candidate_place_ids
                           for d in (problem.skeleton.days if problem.skeleton else ()))
            # Search the effective opening domain on a five-minute grid before
            # compressing it. A broad day window must not hide a short open slot.
            candidate_step = 5 if eff.opening_hours_schedule else step_min
            candidate_starts = list(range((earliest + candidate_step - 1) // candidate_step * candidate_step,
                                          latest - duration + 1, candidate_step))
            if problem.repair_bounds:
                candidate_starts = sorted(set(candidate_starts) | {
                    r[2] for r in problem.repair_bounds.original
                    if r[0] == pid and r[1] == day_index and earliest <= r[2] <= latest - duration
                })
            open_starts: list[int] = []
            unknown_starts: list[int] = []
            for minute in candidate_starts:
                if should_stop():
                    return options, sorted(set(gaps))
                oh = evaluate_opening_hours(
                    schedule_expr=eff.opening_hours_schedule, day_date=day_date,
                    start_hour=minute / 60, end_hour=(minute + duration) / 60,
                    source_evidence_id=eff.opening_hours_source_id,
                    reservation_required=eff.reservation_required,
                    opens_hour_fallback=eff.opens_hour,
                    closes_hour_fallback=eff.closes_hour,
                )
                if oh.status is OpeningHoursStatus.CLOSED:
                    continue
                if oh.status is OpeningHoursStatus.UNKNOWN:
                    unknown_starts.append(minute)
                else:
                    open_starts.append(minute)
            # Prefer verified OPEN starts. Keep UNKNOWN candidates only where
            # no verified-open time exists so incomplete facts remain visible.
            domain_starts = open_starts or unknown_starts
            if not open_starts and unknown_starts:
                gaps.append(f"opening_hours:{pid}:{day_date.isoformat()}")
            anchor_targets = [target for _, anchor_start, anchor_end in anchors_by_day.get(day_index, ())
                              for target in (anchor_start - duration, anchor_end)]
            if intent and intent.preferred_start_hour is not None and intent.preferred_end_hour is not None:
                anchor_targets.extend((round(intent.preferred_start_hour * 60),
                                       round(intent.preferred_end_hour * 60) - duration))
            if problem.repair_bounds:
                anchor_targets.extend(r[2] for r in problem.repair_bounds.original
                                      if r[0] == pid and r[1] == day_index)
            sampled_starts, sample_limited = _sample_feasible_starts(
                domain_starts, step_min=candidate_step, anchor_targets=anchor_targets
            )
            if sample_limited:
                gaps.append(f"time_sampling_limited:{pid}:{day_date.isoformat()}")
            for minute in sampled_starts:
                if should_stop():
                    return options, sorted(set(gaps))
                score = base_score + (30 if intended else 0)
                if intent:
                    score += 20 * intent.priority
                    if (intent.preferred_start_hour is not None
                            and intent.preferred_end_hour is not None):
                        if (minute / 60 >= intent.preferred_start_hour
                                and (minute + duration) / 60 <= intent.preferred_end_hour):
                            score += 80
                flexible_weights = (group.weighted_flexible(problem.brief) if problem.group_aware
                                    else tuple((f, 35) for f in problem.brief.flexible_constraints))
                for flexible, weight in flexible_weights:
                    if flexible.kind == "time_window":
                        preferred_start = flexible.params.get("earliest_hour")
                        preferred_end = flexible.params.get("latest_hour")
                        if ((preferred_start is not None and minute < float(preferred_start) * 60)
                                or (preferred_end is not None and minute + duration > float(preferred_end) * 60)):
                            score -= weight
                    elif flexible.kind == "avoid_tag":
                        soft_avoids = {str(x).casefold() for x in flexible.params.get("tags", ())}
                        if tags & soft_avoids:
                            score -= weight
                    elif flexible.kind == "dietary" and place.is_meal_venue and place.dietary_tags:
                        preferred_tags = {str(x).casefold() for x in flexible.params.get("required_tags", ())}
                        if preferred_tags and not preferred_tags <= {x.casefold() for x in place.dietary_tags}:
                            score -= weight
                    elif flexible.kind == "date_range":
                        start = flexible.params.get("start")
                        end = flexible.params.get("end")
                        if ((start and day_date < date.fromisoformat(str(start))) or
                                (end and day_date > date.fromisoformat(str(end)))):
                            score -= weight
                options.append(_Option(pid, day_index, minute, duration, score, upper, lower))
    return options, sorted(set(gaps))


def _anchors(problem: OptimizationProblem) -> tuple[dict[int, list[tuple[str, int, int]]], list[str]]:
    result: dict[int, list[tuple[str, int, int]]] = {}
    blockers: list[str] = []
    for anchor in problem.brief.protected_commitments:
        if anchor.day_date not in problem.brief.planned_dates:
            blockers.append(f"protected_date_outside_trip:{anchor.item_id}")
            continue
        if (anchor.start_hour is None or not math.isfinite(anchor.start_hour)
                or anchor.duration_min is None or anchor.duration_min <= 0):
            blockers.append(f"protected_time_or_duration_missing:{anchor.item_id}")
            continue
        minute = round(anchor.start_hour * 60)
        if abs(minute - anchor.start_hour * 60) > 1e-4:
            blockers.append(f"protected_time_precision:{anchor.item_id}")
            continue
        day_index = problem.brief.planned_dates.index(anchor.day_date) + 1
        result.setdefault(day_index, []).append((anchor.item_id, minute, minute + anchor.duration_min))
    for day, rows in result.items():
        ordered = sorted(rows, key=lambda r: r[1])
        if any(a[2] > b[1] for a, b in zip(ordered, ordered[1:])):
            blockers.append(f"protected_overlap:day_{day}")
    return result, blockers


def _compatible(problem: OptimizationProblem, option: _Option,
                scheduled: list[tuple[str, int, int]]) -> bool:
    for pid, start, end in scheduled:
        if option.start_min < end and start < option.end_min:
            return False
        if option.end_min <= start:
            route = _route(problem, option.place_id, pid,
                           problem.brief.planned_dates[option.day_index - 1], option.end_min)
            if route is not None and option.end_min + math.ceil(route.estimated_duration_sec / 60) > start:
                return False
        elif end <= option.start_min:
            route = _route(problem, pid, option.place_id,
                           problem.brief.planned_dates[option.day_index - 1], end)
            if route is not None and end + math.ceil(route.estimated_duration_sec / 60) > option.start_min:
                return False
    return True


def _heuristic(problem: OptimizationProblem, options: list[_Option],
               anchors: dict[int, list[tuple[str, int, int]]],
               should_stop: Callable[[], bool] = lambda: False) -> list[_Option]:
    chosen: list[_Option] = []
    by_day = {i: list(anchors.get(i, ())) for i in range(1, len(problem.brief.planned_dates) + 1)}
    used: set[str] = set()
    bounds = problem.repair_bounds
    if bounds:
        for pid, day, start, duration in bounds.frozen:
            row = next((o for o in options if (o.place_id, o.day_index, o.start_min, o.duration_min)
                        == (pid, day, start, duration)), None)
            if row is None:
                return []
            chosen.append(row)
            used.add(pid)
            by_day[day].append((pid, start, start + duration))
    target = _pace_target(problem)
    group_enabled = problem.group_aware
    group_pace = group_enabled and any(
        p.submitted and (p.travel_style or "").casefold() in {"relaxed", "balanced", "full schedule"}
        for p in problem.brief.member_preferences
    )
    pool = tuple(sorted({o.place_id for o in options}))
    evaluate_coverage = group.coverage_objective(problem.brief, problem.places, pool) if group_enabled else None

    @lru_cache(maxsize=8192)
    def coverage_score(ids: frozenset[str]) -> int:
        return evaluate_coverage(ids) if evaluate_coverage else 0

    @lru_cache(maxsize=8192)
    def pace_score(rows: tuple) -> int:
        return group.pace_for_rows(problem, rows)

    def group_adjustment(rows: list[_Option]) -> int:
        if not group_enabled:
            return 0
        return (coverage_score(frozenset(o.place_id for o in rows))
                - group.budget_cost(problem, rows)
                - pace_score(tuple(rows)))
    budget_limits = [math.floor(float(hc.params["max_total_per_person"]) * 100 + 1e-9)
                     for hc in problem.brief.hard_constraints if hc.kind == "budget_ceiling"
                     and hc.params.get("max_total_per_person") is not None]
    flexible_budgets = [(math.floor(float(fc.params["max_total_per_person"]) * 100 + 1e-9),
                         max(1, fc.affected_member_count))
                        for fc in problem.brief.flexible_constraints
                        if fc.kind == "budget_ceiling" and fc.params.get("max_total_per_person") is not None]
    anchor_cost_cents = sum(math.ceil(c.price_per_person * 100 - 1e-9)
                            for c in problem.brief.protected_commitments
                            if c.price_per_person is not None and math.isfinite(c.price_per_person)
                            and c.price_per_person >= 0 and c.price_source == "verified"
                            and c.currency == problem.brief.currency)
    required = {t.casefold() for t in (problem.skeleton.required_experiences if problem.skeleton else ())}
    has_semantic_intents = bool(problem.skeleton and any(d.activity_intents for d in problem.skeleton.days))
    pace_spec = _soft_pace_spec(problem) if has_semantic_intents else None
    intent_priorities: dict[tuple[int, str], int] = {}
    if problem.skeleton:
        date_to_idx = {d: i for i, d in enumerate(problem.brief.planned_dates, 1)}
        for day_intent in problem.skeleton.days:
            d_idx = date_to_idx.get(day_intent.day_date)
            if d_idx is not None:
                for intent in day_intent.activity_intents:
                    intent_priorities[(d_idx, intent.place_id)] = intent.priority
    # Greedy cross-day insertion evaluates every day for each candidate. A
    # small geographic penalty favors clusters without overriding experience.
    while True:
        if should_stop():
            return chosen
        best: tuple[float, _Option] | None = None
        for option_index, opt in enumerate(options):
            if bounds and bounds.mutable_limit is not None and len(chosen) - len(bounds.frozen) >= bounds.mutable_limit:
                break
            if option_index % 16 == 0 and should_stop():
                return chosen
            if opt.place_id in used or not _compatible(problem, opt, by_day[opt.day_index]):
                continue
            if budget_limits and opt.cost_upper_cents is not None and any(
                anchor_cost_cents + sum((row.cost_upper_cents or 0) for row in chosen)
                + opt.cost_upper_cents > limit for limit in budget_limits
            ):
                continue
            neighbors = by_day[opt.day_index]
            covered = set().union(*(_place_terms(problem.places[o.place_id]) for o in chosen)) if chosen else set()
            distance = 0.0
            travel_minutes = 0
            unrouted_ordering_penalty = 0.0
            for pid, existing_start, existing_end in neighbors:
                a = problem.places.get(opt.place_id)
                b = problem.places.get(pid) or next((c for c in problem.brief.protected_commitments if c.item_id == pid), None)
                if a is not None and b is not None:
                    if opt.end_min <= existing_start:
                        edge = _route(problem, opt.place_id, pid,
                                      problem.brief.planned_dates[opt.day_index - 1], opt.end_min)
                    else:
                        edge = _route(problem, pid, opt.place_id,
                                      problem.brief.planned_dates[opt.day_index - 1], existing_end)
                    dist_ij = _distance_km(a, b) or 0.0
                    if edge is not None:
                        travel_minutes += math.ceil(edge.estimated_duration_sec / 60)
                    elif problem.routes:
                        # Never treat missing route evidence as 0-minute travel relative to verified legs.
                        unrouted_ordering_penalty += min(240, max(15, round(dist_ij * 16))) * 4 + 25
                    distance += dist_ij
            sem_pace_pen = (
                _semantic_optional_pace_penalty(
                    problem,
                    day_index=opt.day_index,
                    existing_rows=chosen,
                    anchors_on_day=anchors.get(opt.day_index, []),
                    candidate=opt,
                    intent_priorities=intent_priorities,
                    known_travel_min=travel_minutes,
                    spec=pace_spec,
                )
                if pace_spec is not None
                else 0.0
            )
            utility = (opt.score + 100000 * len((_place_terms(problem.places[opt.place_id]) & required) - covered)
                       + (100000 if not by_day[opt.day_index] else 0)
                       - travel_minutes * 4 - unrouted_ordering_penalty - distance * 0.5
                       - (0 if group_pace else max(0, len(neighbors) - target + 1) * 130)
                       - sem_pace_pen
                       + group_adjustment(chosen + [opt]) - group_adjustment(chosen))
            if flexible_budgets and opt.cost_upper_cents is not None:
                current_cents = anchor_cost_cents + sum((row.cost_upper_cents or row.cost_lower_cents) for row in chosen)
                for limit, weight in flexible_budgets:
                    added_excess = max(0, current_cents + opt.cost_upper_cents - limit) - max(0, current_cents - limit)
                    utility -= added_excess / 100 * weight
            if best is None or (utility, -opt.start_min, opt.place_id) > (best[0], -best[1].start_min, best[1].place_id):
                best = (utility, opt)
        if best is None or best[0] <= 0:
            break
        opt = best[1]
        used.add(opt.place_id)
        chosen.append(opt)
        by_day[opt.day_index].append((opt.place_id, opt.start_min, opt.end_min))
    def quality(rows: list[_Option]) -> float:
        total = sum(o.score for o in rows) + group_adjustment(rows)
        total -= 100000 * sum(not anchors.get(day) and not any(o.day_index == day for o in rows)
                              for day in by_day)
        covered = set().union(*(_place_terms(problem.places[o.place_id]) for o in rows)) if rows else set()
        total += 100000 * len(covered & required)
        ideal = problem.brief.soft_preferences.ideal_budget_per_person
        budget_targets = ([ideal] if not group_enabled and ideal is not None and math.isfinite(ideal) and ideal >= 0 else [])
        budget_targets.extend(float(fc.params["max_total_per_person"])
                              for fc in problem.brief.flexible_constraints
                              if fc.kind == "budget_ceiling"
                              and fc.params.get("max_total_per_person") is not None
                              and math.isfinite(float(fc.params["max_total_per_person"]))
                              and float(fc.params["max_total_per_person"]) >= 0)
        if budget_targets:
            anchor_cost = sum(c.price_per_person for c in problem.brief.protected_commitments
                              if c.price_per_person is not None and math.isfinite(c.price_per_person)
                              and c.price_per_person >= 0 and c.price_source == "verified"
                              and c.currency == problem.brief.currency)
            known_upper = anchor_cost + sum((o.cost_upper_cents or o.cost_lower_cents) for o in rows) / 100
            for budget_target in budget_targets:
                total -= min(1000.0, max(0.0, known_upper - budget_target))
        for day_index in by_day:
            ordered = sorted(
                [(o.place_id, o.start_min) for o in rows if o.day_index == day_index]
                + [(pid, start) for pid, start, _ in anchors.get(day_index, ())],
                key=lambda row: (row[1], row[0]),
            )
            total -= 0 if group_pace else 130 * max(0, len(ordered) - target)
            for (a, a_start), (b, b_start) in zip(ordered, ordered[1:]):
                left = problem.places.get(a) or next((c for c in problem.brief.protected_commitments if c.item_id == a), None)
                right = problem.places.get(b) or next((c for c in problem.brief.protected_commitments if c.item_id == b), None)
                if left is not None and right is not None:
                    left_duration = next((row.duration_min for row in rows if row.place_id == a), None)
                    if left_duration is None:
                        left_duration = next((c.duration_min for c in problem.brief.protected_commitments if c.item_id == a), 0)
                    route = _route(problem, a, b, problem.brief.planned_dates[day_index - 1], a_start + left_duration)
                    dist_ij = _distance_km(left, right) or 0.0
                    if route is not None:
                        total -= 2 * min(240, math.ceil(route.estimated_duration_sec / 60))
                    elif problem.routes:
                        total -= 2 * min(240, max(15, round(dist_ij * 16))) + 25
                    total -= 3 * dist_ij
        return total

    # Two bounded relocation passes improve clustering and gaps without
    # freezing day intentions or perturbing protected anchors.
    for _ in range(2):
        if should_stop():
            return chosen
        improved = False
        for index, current in enumerate(tuple(chosen)):
            if bounds and current.place_id in {r[0] for r in bounds.frozen}:
                continue
            if should_stop():
                return chosen
            other = chosen[:index] + chosen[index + 1:]
            occupied = {day: list(anchors.get(day, ())) for day in by_day}
            for row in other:
                occupied[row.day_index].append((row.place_id, row.start_min, row.end_min))
            best, best_quality = current, quality(chosen)
            for alternative in options:
                if should_stop():
                    return chosen
                if alternative.place_id != current.place_id or alternative == current:
                    continue
                if not _compatible(problem, alternative, occupied[alternative.day_index]):
                    continue
                candidate_quality = quality(other + [alternative])
                if candidate_quality > best_quality + 1e-6:
                    best, best_quality = alternative, candidate_quality
            if best != current:
                chosen[index] = best
                improved = True
        if not improved:
            break
    return chosen


def _solve(problem: OptimizationProblem, options: list[_Option],
           anchors: dict[int, list[tuple[str, int, int]]], hint: list[_Option],
           *, deadline_at: float, cancel_event: object | None) -> tuple[OptimizationStatus, list[_Option]]:
    from ortools.sat.python import cp_model
    started = time.monotonic()
    solver_deadline_at = min(deadline_at, started + 5.0)

    def expired() -> bool:
        return (time.monotonic() >= solver_deadline_at or
                (cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)()))

    if expired():
        return OptimizationStatus.UNKNOWN, []
    model = cp_model.CpModel()
    vars_ = [model.new_bool_var(f"o{i}") for i in range(len(options))]
    by_place: dict[str, list[int]] = {}
    by_day: dict[int, list[int]] = {}
    for i, opt in enumerate(options):
        if i % 16 == 0 and expired():
            return OptimizationStatus.UNKNOWN, []
        by_place.setdefault(opt.place_id, []).append(i)
        by_day.setdefault(opt.day_index, []).append(i)
        for row in anchors.get(opt.day_index, ()):
            if not _compatible(problem, opt, [row]):
                model.add(vars_[i] == 0)
    for pid, indices in by_place.items():
        model.add(sum(vars_[i] for i in indices) <= 1)
        if problem.decisions.get(pid) == "selected":
            model.add(sum(vars_[i] for i in indices) == 1)
    if problem.repair_bounds:
        bounds = problem.repair_bounds
        frozen_ids = {r[0] for r in bounds.frozen}
        for row in bounds.frozen:
            matches = [vars_[i] for i, o in enumerate(options)
                       if (o.place_id, o.day_index, o.start_min, o.duration_min) == row]
            model.add(sum(matches) == 1)
        if bounds.mutable_limit is not None:
            model.add(sum(vars_[i] for i, o in enumerate(options) if o.place_id not in frozen_ids)
                      <= bounds.mutable_limit)
    # The independent Validator requires each trip day to contain an activity
    # or a protected commitment.
    for day in range(1, len(problem.brief.planned_dates) + 1):
        if not anchors.get(day):
            model.add(sum(vars_[i] for i in by_day.get(day, ())) >= 1)
    route_penalties: list[tuple[object, int]] = []
    uncertain_routes = []
    missing_anchor_routes = []
    group_budget = problem.group_aware and bool(group._targets(problem.brief))
    if group_budget or problem.brief.protected_commitments:
        for i, opt in enumerate(options):
            if i % 16 == 0 and expired():
                return OptimizationStatus.UNKNOWN, []
            for pid, start, end in anchors.get(opt.day_index, ()):
                a, b, departure = ((opt.place_id, pid, opt.end_min) if opt.end_min <= start
                                   else (pid, opt.place_id, end))
                edge = _route(problem, a, b, problem.brief.planned_dates[opt.day_index - 1], departure)
                if edge is None:
                    missing_anchor_routes.append(vars_[i])
                if group_budget and (edge is None or edge.mode not in {TransportMode.WALK, TransportMode.BICYCLE}):
                    uncertain_routes.append(vars_[i])
    for day, indices in by_day.items():
        for at, i in enumerate(indices):
            if at % 2 == 0 and expired():
                return OptimizationStatus.UNKNOWN, []
            a = options[i]
            for pair_index, j in enumerate(indices[at + 1:], 1):
                if pair_index % 64 == 0 and expired():
                    return OptimizationStatus.UNKNOWN, []
                b = options[j]
                if a.place_id == b.place_id:
                    continue
                if not _compatible(problem, a, [(b.place_id, b.start_min, b.end_min)]):
                    model.add(vars_[i] + vars_[j] <= 1)
                else:
                    before, after = (a, b) if a.end_min <= b.start_min else (b, a)
                    edge = _route(problem, before.place_id, after.place_id,
                                  problem.brief.planned_dates[day - 1], before.end_min)
                    if edge is not None or group_budget:
                        together = model.new_bool_var(f"route_{i}_{j}")
                        model.add_bool_and([vars_[i], vars_[j]]).only_enforce_if(together)
                        model.add_bool_or([vars_[i].Not(), vars_[j].Not()]).only_enforce_if(together.Not())
                        if edge is not None:
                            route_penalties.append((together, min(240, math.ceil(edge.estimated_duration_sec / 60))))
                        if group_budget and (edge is None or edge.mode not in {TransportMode.WALK, TransportMode.BICYCLE}):
                            uncertain_routes.append(together)
    known_anchor_cost_cents = sum(math.ceil(c.price_per_person * 100 - 1e-9)
                                  for c in problem.brief.protected_commitments
                                  if c.price_per_person is not None and math.isfinite(c.price_per_person)
                                  and c.price_per_person >= 0 and c.price_source == "verified"
                                  and c.currency == problem.brief.currency)
    for hc in problem.brief.hard_constraints:
        if hc.kind == "budget_ceiling" and hc.params.get("max_total_per_person") is not None:
            limit = math.floor(float(hc.params["max_total_per_person"]) * 100 + 1e-9)
            model.add(sum((opt.cost_upper_cents if opt.cost_upper_cents is not None else opt.cost_lower_cents) * vars_[i]
                          for i, opt in enumerate(options)) + known_anchor_cost_cents <= limit)
    required = {t.casefold() for t in (problem.skeleton.required_experiences if problem.skeleton else ())}
    coverage_vars = []
    for goal_index, goal in enumerate(sorted(required)):
        matching = [vars_[i] for i, opt in enumerate(options)
                    if goal in _place_terms(problem.places[opt.place_id])]
        if matching:
            covered = model.new_bool_var(f"goal_{goal_index}")
            model.add_max_equality(covered, matching)
            coverage_vars.append(covered)
    target = _pace_target(problem)
    group_pace = problem.group_aware and any(
        p.submitted and (p.travel_style or "").casefold() in {"relaxed", "balanced", "full schedule"}
        for p in problem.brief.member_preferences
    )
    # Experience dominates efficiency; pace is a nonbinding soft objective.
    penalties = []
    for day, indices in by_day.items():
        if group_pace:
            continue
        excess = model.new_int_var(0, len(indices), f"excess{day}")
        model.add(excess >= sum(vars_[i] for i in indices) + len(anchors.get(day, ())) - target)
        penalties.append(excess)
    geographic_penalties = []
    for day, indices in by_day.items():
        grouped: dict[str, list[int]] = {}
        for i in indices:
            place = problem.places[options[i].place_id]
            if place.latitude is not None and place.longitude is not None:
                # Coarse region screening, never a road-distance claim.
                region = f"{round(place.latitude * 10)}:{round(place.longitude * 10)}"
                grouped.setdefault(region, []).append(i)
        for region, members in grouped.items():
            used_region = model.new_bool_var(f"region_{day}_{region}")
            model.add_max_equality(used_region, [vars_[i] for i in members])
            geographic_penalties.append(used_region)
    ideal = problem.brief.soft_preferences.ideal_budget_per_person
    soft_budget_targets = []
    if not problem.group_aware and ideal is not None and math.isfinite(ideal) and ideal >= 0:
        soft_budget_targets.append((math.floor(ideal * 100 + 1e-9), 1))
    soft_budget_targets.extend((
        math.floor(float(fc.params["max_total_per_person"]) * 100 + 1e-9),
        max(1, fc.affected_member_count),
    ) for fc in problem.brief.flexible_constraints
      if fc.kind == "budget_ceiling"
      and fc.params.get("max_total_per_person") is not None
      and math.isfinite(float(fc.params["max_total_per_person"]))
      and float(fc.params["max_total_per_person"]) >= 0)
    soft_budget_penalties = []
    if soft_budget_targets:
        cost_terms = [(opt.cost_upper_cents if opt.cost_upper_cents is not None else opt.cost_lower_cents) * vars_[i]
                      for i, opt in enumerate(options)]
        max_cost = max(1, known_anchor_cost_cents + sum(max(0, opt.cost_upper_cents or opt.cost_lower_cents) for opt in options))
        for index, (limit_cents, weight) in enumerate(soft_budget_targets):
            excess = model.new_int_var(0, max_cost, f"soft_budget_excess_{index}")
            model.add(excess >= sum(cost_terms) + known_anchor_cost_cents - limit_cents)
            excess_dollars = model.new_int_var(0, max_cost // 100 + 1, f"soft_budget_excess_dollars_{index}")
            model.add_division_equality(excess_dollars, excess, 100)
            penalty = model.new_int_var(0, 1000, f"bounded_soft_budget_penalty_{index}")
            model.add_min_equality(penalty, [excess_dollars, 1000])
            soft_budget_penalties.append(weight * penalty)
    pace_routes = group.solver_pace_routes(model, vars_, options, problem, expired) if problem.group_aware else {}
    if pace_routes is None:
        return OptimizationStatus.UNKNOWN, []
    group_terms, _ = group.add_solver_terms(
        model, vars_, options, problem, uncertain_routes, group.transport_uncertain(problem, []), pace_routes
    ) if problem.group_aware else ([], False)
    model.maximize(100000 * sum(coverage_vars) + sum(group_terms)
                   + sum(opt.score * vars_[i] for i, opt in enumerate(options))
                   - 130 * sum(penalties) - 25 * sum(geographic_penalties)
                   - 500 * sum(missing_anchor_routes)
                   - sum(minutes * 2 * variable for variable, minutes in route_penalties)
                   - sum(soft_budget_penalties))
    hint_set = set(hint)
    for i, opt in enumerate(options):
        model.add_hint(vars_[i], int(opt in hint_set))
    solver = cp_model.CpSolver()
    if expired():
        return OptimizationStatus.UNKNOWN, []
    solver.parameters.max_time_in_seconds = max(0.001, solver_deadline_at - time.monotonic())
    solver.parameters.num_search_workers = 1
    solver.parameters.max_memory_in_mb = 256
    if cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)():
        return OptimizationStatus.UNKNOWN, []
    done = threading.Event()
    def _watch_stop() -> None:
        while not done.is_set():
            cancelled = (cancel_event is not None and
                         getattr(cancel_event, "is_set", lambda: False)())
            if cancelled or time.monotonic() >= solver_deadline_at:
                solver.stop_search()
                return
            done.wait(0.02)
    threading.Thread(target=_watch_stop, daemon=True).start()
    try:
        status = solver.solve(model)
    finally:
        done.set()
    mapped = {cp_model.OPTIMAL: OptimizationStatus.OPTIMAL,
              cp_model.FEASIBLE: OptimizationStatus.FEASIBLE,
              cp_model.INFEASIBLE: OptimizationStatus.INFEASIBLE,
              cp_model.MODEL_INVALID: OptimizationStatus.MODEL_INVALID,
              cp_model.UNKNOWN: OptimizationStatus.UNKNOWN}[status]
    return mapped, [opt for i, opt in enumerate(options) if solver.value(vars_[i])] if status in (cp_model.OPTIMAL, cp_model.FEASIBLE) else []


@measured_execution("optimization")
def optimize_itinerary(problem: OptimizationProblem, *, use_solver: bool | None = None,
                       deadline_seconds: float = 2.0, cancel_event: object | None = None) -> OptimizationResult:
    if problem.evidence_store is not None and problem.evidence_store.invalidated_place_ids:
        problem = replace(problem)
    started = time.monotonic()
    deadline_at = started + max(0.0, deadline_seconds)
    def stopped() -> bool:
        return (time.monotonic() >= deadline_at or
                (cancel_event is not None and getattr(cancel_event, "is_set", lambda: False)()))
    token = problem.fingerprint
    dates = problem.brief.planned_dates
    if problem.repair_bounds:
        from collections import Counter
        if any(n > 1 for n in Counter(r[0] for r in problem.repair_bounds.original).values()):
            return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, "repair_preflight", 0,
                                      len(problem.places), 0, (), ("repeated_place_repair_unsupported",))
    if not dates or len(dates) > 7 or len(problem.places) > 12:
        return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, "preflight", 0,
                                  len(problem.places), 0, (), ("missing_dates_or_problem_limit",))
    if stopped():
        return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, "preflight", 0,
                                  len(problem.places), 0, (), ("deadline_or_cancelled",))
    anchors, anchor_blockers = _anchors(problem)
    if anchor_blockers:
        return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, "preflight", 0,
                                  len(problem.places), 0, (), tuple(anchor_blockers))
    options, gaps = _options(problem, should_stop=stopped)
    if problem.repair_bounds:
        bounds = problem.repair_bounds
        frozen = {r[0]: r for r in bounds.frozen}
        original = {r[0]: r for r in bounds.original}
        filtered = []
        for o in options:
            row = (o.place_id, o.day_index, o.start_min, o.duration_min)
            if o.place_id in frozen and row != frozen[o.place_id]:
                continue
            if o.place_id not in frozen and o.day_index not in bounds.days:
                continue
            old = original.get(o.place_id)
            bonus = (100 + 30 * (old[1] == row[1]) + 15 * (old[2] == row[2])
                     + 5 * (old[3] == row[3])) if old else 0
            filtered.append(replace(o, score=o.score + bonus))
        options = filtered
        if any(not any((o.place_id, o.day_index, o.start_min, o.duration_min) == r for o in options)
               for r in bounds.frozen):
            return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, "repair_preflight", 0,
                                      len(problem.places), 0, (), ("frozen_row_unavailable",))
    if stopped():
        return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, "option_generation", 0,
                                  len(problem.places), 0, (), ("deadline_or_cancelled",), tuple(gaps))
    if _mandatory_budget_exceeded(problem, options):
        return OptimizationResult(
            OptimizationStatus.INFEASIBLE, None, token, "preflight", 0,
            len(problem.places), 0, (), ("mandatory_known_cost_exceeds_hard_budget",), tuple(gaps),
        )
    unplaceable_selected = sorted(pid for pid, decision in problem.decisions.items()
                                  if decision == "selected" and not any(o.place_id == pid for o in options))
    if unplaceable_selected:
        return OptimizationResult(OptimizationStatus.INFEASIBLE, None, token, "preflight", 0,
                                  len(problem.places), 0, (),
                                  tuple(f"selected_candidate_has_no_valid_slot:{pid}" for pid in unplaceable_selected),
                                  tuple(gaps))
    if not options:
        return OptimizationResult(OptimizationStatus.INFEASIBLE, None, token, "preflight", 0,
                                  len(problem.places), 0, (), ("no_schedulable_candidate_in_current_pool",), tuple(gaps))
    heuristic = _heuristic(problem, options, anchors, should_stop=stopped)
    sampling_limited = any(gap.startswith("time_sampling_limited:") for gap in gaps)
    need_solver = use_solver if use_solver is not None else len(problem.places) >= 5 or len(dates) >= 3
    if not need_solver and any(problem.decisions.get(pid) == "selected" and pid not in {o.place_id for o in heuristic}
                               for pid in problem.decisions):
        return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, "heuristic", 0,
                                  len(problem.places), 0, (), ("selected_candidate_not_scheduled",), tuple(gaps))
    if stopped():
        status, chosen, method = OptimizationStatus.UNKNOWN, heuristic, "heuristic_interrupted"
    elif need_solver:
        try:
            status, chosen = _solve(problem, options, anchors, heuristic,
                                    deadline_at=deadline_at, cancel_event=cancel_event)
        except Exception as exc:
            return OptimizationResult(OptimizationStatus.ERROR, None, token, "cp_sat",
                                      round((time.monotonic() - started) * 1000), len(problem.places), 0,
                                      (), (type(exc).__name__,))
        method = "heuristic_seeded_cp_sat"
        if status is OptimizationStatus.UNKNOWN and heuristic:
            chosen = heuristic  # independently validated below, never solver-certified
    else:
        status, chosen, method = OptimizationStatus.FEASIBLE, heuristic, "heuristic"
    if sampling_limited and not chosen and (
        status is OptimizationStatus.INFEASIBLE or not need_solver
    ):
        return OptimizationResult(
            OptimizationStatus.UNKNOWN, None, token, method,
            round((time.monotonic() - started) * 1000), len(problem.places), 0,
            (), ("time_domain_sampling_incomplete",), tuple(gaps),
        )
    selected_ids = {pid for pid, decision in problem.decisions.items() if decision == "selected"}
    chosen_ids = {opt.place_id for opt in chosen}
    if selected_ids - chosen_ids and status is not OptimizationStatus.INFEASIBLE:
        return OptimizationResult(OptimizationStatus.UNKNOWN, None, token, method,
                                  round((time.monotonic() - started) * 1000), len(problem.places), 0,
                                  (), tuple(f"selected_candidate_not_scheduled:{pid}"
                                            for pid in sorted(selected_ids - chosen_ids)), tuple(gaps))
    if status is OptimizationStatus.INFEASIBLE and not chosen:
        return OptimizationResult(status, None, token, method,
                                  round((time.monotonic() - started) * 1000), len(problem.places), 0,
                                  (), ("no_feasible_selection_in_current_pool",), tuple(gaps))
    if not chosen and not anchors:
        return OptimizationResult(status, None, token, method,
                                  round((time.monotonic() - started) * 1000), len(problem.places), 0,
                                  (), (("no_candidate_schedule", "time_domain_sampling_incomplete")
                                       if sampling_limited else ("no_candidate_schedule",)), tuple(gaps))
    needs: list[tuple[str, str]] = []
    draft_days: list[DraftDay] = []
    route_edges = 0
    for day_index, day_date in enumerate(dates, 1):
        ordered = sorted((o for o in chosen if o.day_index == day_index), key=lambda o: (o.start_min, o.place_id))
        activities = tuple(DraftActivity(o.place_id, problem.places[o.place_id].name,
                                         o.start_min / 60, o.duration_min,
                                         is_meal=problem.places[o.place_id].is_meal_venue,
                                         rationale="Deterministic itinerary candidate") for o in ordered)
        combined = sorted([(o.place_id, o.start_min, o.end_min) for o in ordered] +
                          list(anchors.get(day_index, ())), key=lambda r: r[1])
        legs = []
        for (origin, _, origin_end), (destination, _, _) in zip(combined, combined[1:]):
            route_edges += 1
            route = _route(problem, origin, destination, day_date, origin_end)
            if route is None:
                needs.append((origin, destination))
            else:
                legs.append(PlannedLeg(origin, destination, route.mode, route.route_evidence_id))
        draft_days.append(DraftDay(day_index, day_date, "", activities, tuple(legs)))
    raw = DraftItinerary(problem.brief.destination, problem.brief.currency, tuple(draft_days),
                         None, True, assumptions=("Optimization is provisional until independent validation.",),
                         optimization_source_fingerprint=token,
                         optimization_required_validation=True)
    draft = reproject_draft_with_effective_facts(draft=raw, brief=problem.brief,
                                                 verified_places=problem.places,
                                                 evidence_store=problem.evidence_store)
    if problem.skeleton:
        intents = {(d.day_date, i.place_id): i for d in problem.skeleton.days for i in d.activity_intents}
        draft = replace(draft, days=tuple(replace(day, activities=tuple(
            replace(a, duration_source=r.source, duration_uncertainty=r.uncertainty)
            if (r := resolve_duration(problem.places[a.place_id], intents.get((day.day_date, a.place_id)),
                                      allow_category=problem.category_estimates_enabled))
            is not None else a
            for a in day.activities)) for day in draft.days))
    selected_ids = {o.place_id for o in chosen}
    omitted_optional: list[tuple[str, str]] = []
    pace_tradeoffs: list[str] = []
    pace_spec_out = _soft_pace_spec(problem)
    if problem.skeleton and pace_spec_out is not None:
        style, primary_target, total_target, active_min_target = pace_spec_out
        intended_optional = [
            i.place_id
            for d in problem.skeleton.days
            for i in d.activity_intents
            if problem.decisions.get(i.place_id) != "selected"
            and i.place_id in problem.places
            and i.place_id not in selected_ids
        ]
        for pid in dict.fromkeys(intended_optional):
            if any(o.place_id == pid for o in options):
                omitted_optional.append((pid, f"omitted_for_{style}_pace_or_fit"))
        if omitted_optional:
            pace_tradeoffs.append(
                f"Omitted {len(omitted_optional)} lower-priority optional stop(s) to preserve a {style} pace."
            )
        # Expose honest tradeoff if mandatory/required stops alone already exceed soft pace targets.
        for day in draft.days:
            req_acts = [a for a in day.activities if problem.decisions.get(a.place_id) == "selected"]
            if (
                len(req_acts) > total_target
                or sum(a.duration_min or 0 for a in req_acts) > active_min_target
            ):
                pace_tradeoffs.append(
                    f"Required activities on {day.day_date.isoformat()} exceed the preferred {style} pace and were retained."
                )
        if pace_tradeoffs:
            draft = replace(draft, tradeoffs=tuple(dict.fromkeys((*draft.tradeoffs, *pace_tradeoffs))))
    active_gaps = [gap for gap in gaps if gap == "solver_option_limit" or any(
        f":{pid}" in gap for pid in selected_ids)]
    provisional = tuple(active_gaps) + tuple(f"route:{a}->{b}" for a, b in needs)
    walking_limits = [hc.params for hc in problem.brief.hard_constraints if hc.kind == "walk_limit"]
    if walking_limits:
        all_places = {**problem.places, **{c.item_id: c for c in problem.brief.protected_commitments}}
        walk_statuses = set()
        for day in draft_days:
            ordered_ids = sorted(
                [(a.place_id, a.start_hour) for a in day.activities]
                + [(c.item_id, c.start_hour) for c in problem.brief.protected_commitments if c.day_date == day.day_date],
                key=lambda row: (row[1], row[0]))
            legs = {(l.origin_place_id, l.destination_place_id): l for l in day.planned_legs}
            transfers = []
            for (origin, _), (destination, _) in zip(ordered_ids, ordered_ids[1:]):
                leg = legs.get((origin, destination))
                route = problem.routes.get(leg.route_evidence_id or "") if leg else None
                transfers.append(walking_transfer_for_route(route, all_places.get(origin), all_places.get(destination)))
            facts = DayWalking.from_transfers(transfers)
            walk_statuses.update(evaluate_walking_limit(params, facts) for params in walking_limits)
        if WalkingStatus.VIOLATED in walk_statuses:
            provisional += ("hard_walk_limit_exceeded",)
        elif WalkingStatus.INSUFFICIENT_DATA in walk_statuses:
            provisional += ("hard_walk_limit_unverified",)
        if walk_statuses - {WalkingStatus.SATISFIED} and status in {OptimizationStatus.FEASIBLE, OptimizationStatus.OPTIMAL}:
            # The bounded optimizer is not a certification mechanism. Keep
            # the candidate available for repair and route research.
            status = OptimizationStatus.UNKNOWN
    if any(hc.kind == "budget_ceiling" for hc in problem.brief.hard_constraints):
        unknown_budget = any(o.cost_upper_cents is None for o in chosen) or any(
            c.price_per_person is None or not math.isfinite(c.price_per_person)
            or c.price_per_person < 0 or c.price_source != "verified"
            or c.currency != problem.brief.currency
            for c in problem.brief.protected_commitments) or bool(needs)
        if not unknown_budget:
            unknown_budget = any(
                route.mode not in {TransportMode.WALK, TransportMode.BICYCLE}
                for day in draft_days for leg in day.planned_legs
                if (route := problem.routes.get(leg.route_evidence_id or "")) is not None
            )
        if unknown_budget:
            provisional += ("hard_budget_upper_bound_unverified",)
        if unknown_budget and status in {OptimizationStatus.FEASIBLE, OptimizationStatus.OPTIMAL}:
            status = OptimizationStatus.UNKNOWN
    return OptimizationResult(status, draft, token, method,
                              round((time.monotonic() - started) * 1000), len(problem.places),
                              route_edges, tuple(needs), (), tuple(sorted(set(provisional))),
                              (("selected_count", len(chosen)), ("model_score", sum(o.score for o in chosen))),
                              _time_granularity(problem), tuple(omitted_optional))
