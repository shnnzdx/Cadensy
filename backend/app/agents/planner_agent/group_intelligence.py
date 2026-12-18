"""Deterministic, server-only preference coverage and whole-trip diagnostics.

Scores describe evidence of coverage, never a person's satisfaction. No function
in this module makes a product authorization decision.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .contracts import (
    AnonymousMemberPreference,
    InterestMatchClassification,
    InterestMatchResult,
    PlaceEvidence,
    TripPlanningBrief,
)
from .experience_semantics import (
    GENERAL_FAMILIES as _FAMILIES,
    build_candidate_search_hints,
    evaluate_commitment_selection_match,
    evaluate_selection_match,
    member_interest_selections,
    search_candidates_for_brief,
    selection_identity_key,
)


def _terms(place: PlaceEvidence) -> set[str]:
    return {str(x).strip().casefold() for x in (*place.tags, place.category or "") if str(x).strip()}


def match_interest(interest: str | Mapping[str, Any], place: PlaceEvidence) -> int:
    """Match an interest string or structured selection against a verified PlaceEvidence.

    - Specific destination_experience / custom: 100 ONLY on verified specific evidence;
      broad parent category matches return 0 (BROAD_RECALL_ONLY, never certified).
    - General / legacy string: 100 on exact verified tag, 50 on explicit family match.
    - Unverified places always score 0.
    """
    return evaluate_selection_match(interest, place).score


def commitment_match(interest: str | Mapping[str, Any], commitment) -> int:
    return evaluate_commitment_selection_match(interest, commitment).score


def _anchor_match(brief, term):
    return max((commitment_match(term, c) for c in brief.protected_commitments
                if c.day_date in brief.planned_dates), default=0)


def _anchor_classification(brief, sel) -> InterestMatchClassification:
    best = InterestMatchClassification.UNVERIFIED
    for c in brief.protected_commitments:
        if c.day_date in brief.planned_dates:
            res = evaluate_commitment_selection_match(sel, c)
            best = _better_classification(best, res.classification)
    return best


_CLASSIFICATION_RANK: dict[InterestMatchClassification, int] = {
    InterestMatchClassification.UNVERIFIED: 0,
    InterestMatchClassification.BROAD_RECALL_ONLY: 1,
    InterestMatchClassification.VERIFIED_GENERAL: 2,
    InterestMatchClassification.VERIFIED_SPECIFIC: 3,
}


def _better_classification(
    left: InterestMatchClassification, right: InterestMatchClassification
) -> InterestMatchClassification:
    return right if _CLASSIFICATION_RANK[right] > _CLASSIFICATION_RANK[left] else left


def known_profiles(brief: TripPlanningBrief) -> tuple[AnonymousMemberPreference, ...]:
    return tuple(
        p for p in brief.member_preferences if p.submitted and member_interest_selections(p)
    )


def interests(profile: AnonymousMemberPreference) -> tuple[str, ...]:
    if profile.interests:
        return tuple(sorted({i.strip().casefold() for i in profile.interests if i.strip()}))
    return tuple(
        sorted({sel["label"].strip().casefold() for sel in member_interest_selections(profile) if sel["label"].strip()})
    )


@dataclass(frozen=True)
class Coverage:
    mean: int
    minimum: int | None
    unserved: int
    shared: int
    distinct: int
    missing_profiles: int
    # Internal only. Never serialize this field into model or shared output.
    member_scores: tuple[int, ...]
    available_unserved: int


def evaluate_experience_coverage(
    brief: TripPlanningBrief,
    places: Mapping[str, PlaceEvidence],
    selected: Sequence[str],
    pool: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Return machine-readable, privacy-safe coverage classification per selection.

    Explicitly separates ``verified_specific`` and ``verified_general`` from
    ``broad_recall_only`` and ``unverified`` so callers never mistake broad
    category recall for verified coverage or measured traveler satisfaction.
    """
    selected_places = [places[p] for p in dict.fromkeys(selected) if p in places]
    pool_ids = tuple(places) if pool is None else tuple(dict.fromkeys(pool))
    pool_places = [places[p] for p in pool_ids if p in places]

    unique_selections: dict[tuple[str, str], dict[str, Any]] = {}
    for profile in known_profiles(brief):
        for sel in member_interest_selections(profile):
            unique_selections.setdefault(selection_identity_key(sel), sel)

    items: list[dict[str, Any]] = []
    counts = {
        InterestMatchClassification.VERIFIED_SPECIFIC.value: 0,
        InterestMatchClassification.VERIFIED_GENERAL.value: 0,
        InterestMatchClassification.BROAD_RECALL_ONLY.value: 0,
        InterestMatchClassification.UNVERIFIED.value: 0,
    }
    for sel in unique_selections.values():
        sel_cls = _anchor_classification(brief, sel)
        verified_ids: list[str] = []
        broad_only_ids: list[str] = []
        for place in selected_places:
            res = evaluate_selection_match(sel, place)
            sel_cls = _better_classification(sel_cls, res.classification)
            if res.certified:
                verified_ids.append(place.place_id)
            elif res.classification is InterestMatchClassification.BROAD_RECALL_ONLY:
                broad_only_ids.append(place.place_id)

        pool_cls = _anchor_classification(brief, sel)
        for place in pool_places:
            res = evaluate_selection_match(sel, place)
            pool_cls = _better_classification(pool_cls, res.classification)
            if (
                res.classification is InterestMatchClassification.BROAD_RECALL_ONLY
                and place.place_id not in broad_only_ids
            ):
                broad_only_ids.append(place.place_id)

        counts[sel_cls.value] += 1
        items.append(
            {
                "kind": sel["kind"],
                "label": sel["label"],
                "semantic_key": sel.get("semantic_key"),
                "experience_id": sel.get("experience_id"),
                "selected_classification": sel_cls.value,
                "pool_classification": pool_cls.value,
                "certified": sel_cls
                in (
                    InterestMatchClassification.VERIFIED_SPECIFIC,
                    InterestMatchClassification.VERIFIED_GENERAL,
                ),
                "verified_place_ids": tuple(verified_ids),
                "broad_recall_only_place_ids": tuple(broad_only_ids),
            }
        )

    return {
        "selections": tuple(items),
        "counts": counts,
        "note": "Coverage reflects verified place evidence only and never equals measured traveler satisfaction.",
    }


def coverage(brief: TripPlanningBrief, places: Mapping[str, PlaceEvidence],
             selected: Sequence[str], pool: Sequence[str]) -> Coverage:
    profiles = known_profiles(brief)
    selected_places = [places[p] for p in set(selected) if p in places]
    pool_places = [places[p] for p in set(pool) if p in places]
    scores, unserved_available = [], 0
    all_selections: dict[tuple[str, str], dict[str, Any]] = {}
    shared_keys: set[tuple[str, str]] | None = None
    for profile in profiles:
        sels = member_interest_selections(profile)
        keys = set()
        for sel in sels:
            k = selection_identity_key(sel)
            keys.add(k)
            all_selections.setdefault(k, sel)
        shared_keys = set(keys) if shared_keys is None else shared_keys & keys
        values = [max(_anchor_match(brief, sel), max((match_interest(sel, p) for p in selected_places), default=0)) for sel in sels]
        scores.append(sum(values) * 10 // len(sels))
        if not any(values) and any(match_interest(sel, p) for sel in sels for p in pool_places):
            unserved_available += 1
    shared_keys = shared_keys or set()
    return Coverage(
        mean=sum(scores) // len(scores) if scores else 0,
        minimum=min(scores) if scores else None,
        unserved=sum(s == 0 for s in scores),
        shared=sum(max(_anchor_match(brief, all_selections[k]), max((match_interest(all_selections[k], p) for p in selected_places), default=0)) for k in shared_keys),
        distinct=sum(max(_anchor_match(brief, sel), max((match_interest(sel, p) for p in selected_places), default=0)) for sel in all_selections.values()),
        missing_profiles=max(0, brief.participant_count - len(profiles)),
        member_scores=tuple(scores), available_unserved=unserved_available,
    )


def group_score(brief: TripPlanningBrief, places: Mapping[str, PlaceEvidence],
                selected: Sequence[str], pool: Sequence[str]) -> int:
    c = coverage(brief, places, selected, pool)
    available = sum(any(_anchor_match(brief, sel) or any(match_interest(sel, places[p])
                        for p in set(pool) if p in places) for sel in member_interest_selections(profile)) for profile in known_profiles(brief))
    served = available - c.available_unserved
    return (8 * (c.minimum or 0) + 8 * c.mean
            + 4 * (served * 1000 // available if available else 0)) // 10


PUBLIC_RESEARCH_CATEGORIES = ("museum", "park", "restaurant")


def research_feedback(brief, places, selected, attempted=()):
    """Suggest a fixed public search sequence without exposing preference ownership.

    The sequence is independent of the missing interest. Searches still use the
    normal provider guard, budget and deadline.
    """
    c = coverage(brief, places, selected, tuple(places))
    if c.unserved <= c.available_unserved:
        return []
    return [{"tool": "search_places", "category": category,
             "reason": "Explore public categories for additional experience options."}
            for category in PUBLIC_RESEARCH_CATEGORIES if category not in attempted]


def shared_preferences(brief):
    """Only explicitly everyone-visible structured constraints may be shared."""
    constraints = {}
    for profile in brief.member_preferences:
        if not profile.submitted:
            continue
        for c in (*profile.required_constraints, *profile.flexible_constraints):
            if c.visibility == "everyone":
                key = (c.kind, repr(sorted(c.params.items())))
                constraints[key] = {"kind": c.kind, "params": dict(c.params)}
    for c in (*brief.hard_constraints, *brief.flexible_constraints):
        if c.visibility == "everyone":
            key = (c.kind, repr(sorted(c.params.items())))
            constraints[key] = {"kind": c.kind, "params": dict(c.params)}
    return list(constraints.values())


def coverage_objective(brief, places, pool):
    """Compile evidence matches once for repeated insertion evaluations."""
    profiles = known_profiles(brief)
    matrix = [
        [({pid: match_interest(sel, places[pid]) for pid in pool}, _anchor_match(brief, sel)) for sel in member_interest_selections(p)]
        for p in profiles
    ]
    available = [any(anchor or any(m.values()) for m, anchor in row) for row in matrix]
    denominator = sum(available)
    def evaluate(selected):
        scores = [sum(max(anchor, max((m.get(pid, 0) for pid in selected), default=0)) for m, anchor in row)
                  * 10 // len(row) for row in matrix]
        if not scores:
            return 0
        served = sum(a and s > 0 for a, s in zip(available, scores))
        return (8 * min(scores) + 8 * (sum(scores) // len(scores))
                + 4 * (served * 1000 // denominator if denominator else 0)) // 10
    return evaluate


def budget_deviation(brief: TripPlanningBrief, lower: float | None,
                     upper: float | None) -> dict:
    """Report overspend intervals in the trip currency. Unknown remains unknown."""
    targets = [p.ideal_budget_per_person for p in brief.member_preferences
               if p.submitted and p.ideal_budget_per_person is not None
               and math.isfinite(p.ideal_budget_per_person) and p.ideal_budget_per_person >= 0
               and (p.budget_currency or brief.currency) == brief.currency]
    if not targets or lower is None or upper is None:
        return {"status": "unknown", "lower": None, "upper": None}
    return {"status": "known", "lower": sum(max(0, lower - t) for t in targets) / len(targets),
            "upper": sum(max(0, upper - t) for t in targets) / len(targets)}


def pace_cost(brief: TripPlanningBrief, daily_minutes: Sequence[int],
              travel_minutes=None, window_minutes=660) -> int:
    targets = [{"relaxed": 180, "balanced": 300, "full schedule": 420}.get(
        (p.travel_style or "").casefold()) for p in brief.member_preferences if p.submitted]
    targets = [t for t in targets if t is not None]
    if not targets or not daily_minutes:
        return 0
    deviation = sum(abs(min(720, minutes) - target)
                    for minutes in daily_minutes for target in targets)
    consecutive = sum(a > 420 and b > 420 for a, b in zip(daily_minutes, daily_minutes[1:]))
    base = deviation // (len(targets) * len(daily_minutes) * 5) + 20 * consecutive
    if travel_minutes is None:
        return base
    rest_targets = [{"relaxed": 180, "balanced": 120, "full schedule": 60}.get(
        (p.travel_style or "").casefold()) for p in brief.member_preferences if p.submitted]
    rest_targets = [t for t in rest_targets if t is not None]
    shortfall = sum(max(0, t - max(0, window_minutes - a - r))
                    for a, r in zip(daily_minutes, travel_minutes) for t in rest_targets)
    return (base + sum(travel_minutes) // (len(daily_minutes) * 5)
            + shortfall // (len(rest_targets) * len(daily_minutes) * 5))


def pace_profile(problem, nodes_by_day):
    """Measure activity, verified travel and remaining time in the planning day."""
    from .optimization import _hard_window, _route
    start, end = _hard_window(problem)
    result = []
    for day in problem.brief.planned_dates:
        nodes = list(nodes_by_day.get(day, ()))
        nodes += [(c.item_id, round(c.start_hour * 60), c.duration_min)
                  for c in problem.brief.protected_commitments
                  if c.day_date == day and c.start_hour is not None and c.duration_min is not None]
        unknown = any(n[2] is None for n in nodes) or any(c.day_date == day and (c.start_hour is None or c.duration_min is None)
                      for c in problem.brief.protected_commitments)
        nodes.sort(key=lambda n: (n[1], n[0]))
        activity = sum(n[2] or 0 for n in nodes)
        travel = 0
        for (a, minute, duration), (b, _, _) in zip(nodes, nodes[1:]):
            edge = _route(problem, a, b, day, minute + (duration or 0))
            if edge is None:
                unknown = True
            else:
                travel += math.ceil(edge.estimated_duration_sec / 60)
        result.append({"activity_minutes": activity, "known_travel_minutes": travel,
                       "rest_opportunity_minutes": None if unknown else max(0, end - start - activity - travel),
                       "status": "unknown" if unknown else "known"})
    return result


def pace_for_rows(problem, rows):
    if not any(p.submitted and (p.travel_style or "").casefold() in
               {"relaxed", "balanced", "full schedule"} for p in problem.brief.member_preferences):
        return 0
    days = problem.brief.planned_dates
    nodes = {}
    for row in rows:
        nodes.setdefault(days[row.day_index - 1], []).append((row.place_id, row.start_min, row.duration_min))
    profile = pace_profile(problem, nodes)
    # Missing travel is a lower bound for intensity, never a confirmed rest estimate.
    return _profile_pace_cost(problem, profile)


def pace_for_draft(problem, draft):
    nodes = {d.day_date: [(a.place_id, round(a.start_hour * 60), a.duration_min)
                         for a in d.activities] for d in draft.days}
    profile = pace_profile(problem, nodes)
    return profile, _profile_pace_cost(problem, profile)


def _profile_pace_cost(problem, profile):
    from .optimization import _hard_window
    start, end = _hard_window(problem)
    return pace_cost(problem.brief, [p["activity_minutes"] for p in profile],
                     [p["known_travel_minutes"] for p in profile], end - start)


def solver_pace_routes(model, variables, options, problem, expired):
    """Build adjacency travel terms for known routes between selected activities."""
    from .optimization import _route
    if not any(p.submitted and (p.travel_style or "").casefold() in
               {"relaxed", "balanced", "full schedule"} for p in problem.brief.member_preferences):
        return {}
    result = {}
    pairs = {(r.origin_place_id, r.destination_place_id) for r in problem.routes.values()}
    for day_index, day in enumerate(problem.brief.planned_dates, 1):
        nodes = [(o.start_min, o.end_min, o.place_id, variables[i]) for i, o in enumerate(options)
                 if o.day_index == day_index]
        for c in problem.brief.protected_commitments:
            if c.day_date == day and c.start_hour is not None and c.duration_min is not None:
                fixed = model.new_bool_var(f"pace_anchor_{day_index}_{len(nodes)}")
                model.add(fixed == 1)
                nodes.append((round(c.start_hour * 60), round(c.start_hour * 60) + c.duration_min, c.item_id, fixed))
        nodes.sort(key=lambda n: (n[0], n[2]))
        prefix = [0]
        for i, node in enumerate(nodes):
            count = model.new_int_var(0, len(nodes), f"pace_prefix_{day_index}_{i}")
            model.add(count == prefix[-1] + node[3])
            prefix.append(count)
        terms = []
        for i, (_, end, origin, left) in enumerate(nodes):
            if expired():
                return None
            for j in range(i + 1, len(nodes)):
                if j % 64 == 0 and expired():
                    return None
                start, _, dest, right = nodes[j]
                if end > start or (origin, dest) not in pairs:
                    continue
                edge = _route(problem, origin, dest, day, end)
                if edge is None:
                    continue
                adjacent = model.new_bool_var(f"pace_edge_{day_index}_{i}_{j}")
                middle = prefix[j] - prefix[i + 1]
                model.add_bool_and([left, right]).only_enforce_if(adjacent)
                model.add(middle == 0).only_enforce_if(adjacent)
                model.add(middle >= 1).only_enforce_if([left, right, adjacent.Not()])
                terms.append(math.ceil(edge.estimated_duration_sec / 60) * adjacent)
        result[day_index] = terms
    return result


def flexible_alignment(brief, places, activities):
    """Evaluate supported preferences without turning missing evidence into failure."""
    results = []
    for constraint in brief.flexible_constraints:
        p, kind = constraint.params, constraint.kind
        values = []
        for day, activity in activities:
            place = places.get(activity.place_id)
            if kind == "time_window" and activity.duration_min is not None:
                values.append((p.get("earliest_hour") is None or activity.start_hour >= float(p["earliest_hour"]))
                    and (p.get("latest_hour") is None or activity.start_hour + activity.duration_min / 60 <= float(p["latest_hour"])))
            elif kind == "date_range":
                values.append((not p.get("start") or day.isoformat() >= str(p["start"]))
                    and (not p.get("end") or day.isoformat() <= str(p["end"])))
            elif kind == "avoid_tag" and place and place.provenance.verified:
                values.append(not set(map(str.casefold, place.tags)) & set(map(str.casefold, p.get("tags", ()))))
            elif kind == "dietary" and place and place.is_meal_venue and place.dietary_tags:
                values.append(set(map(str.casefold, p.get("required_tags", ()))) <= set(map(str.casefold, place.dietary_tags)))
        results.append({"kind": kind, "status": "known" if values else "unknown",
                        "aligned": sum(values), "evaluated": len(values)})
    return tuple(results)


def weighted_flexible(brief):
    """Give each member a bounded share even when they submit many constraints."""
    groups = [p.flexible_constraints for p in brief.member_preferences if p.flexible_constraints]
    if not groups:
        return tuple((f, 35) for f in brief.flexible_constraints)
    return tuple((f, max(1, round(35 / len(groups) / len(group))))
                 for group in groups for f in group)


def diagnostics(brief, places, selected, pool, daily_minutes, lower, upper, validation=None) -> dict:
    """Internal diagnostics for evaluation and repair. Never pass to an LLM."""
    c = coverage(brief, places, selected, pool)
    selected_places = [places[p] for p in set(selected) if p in places]
    pool_places = [places[p] for p in set(pool) if p in places]
    reasons = []
    for profile in known_profiles(brief):
        for sel in member_interest_selections(profile):
            if not _anchor_match(brief, sel) and not any(match_interest(sel, p) for p in selected_places):
                if any(match_interest(sel, p) for p in pool_places):
                    reasons.append("matching_candidate_unselected")
                elif any(
                    evaluate_selection_match(sel, p).classification
                    is InterestMatchClassification.BROAD_RECALL_ONLY
                    for p in pool_places
                ):
                    reasons.append("broad_recall_only_in_pool")
                else:
                    reasons.append("no_matching_candidate_in_pool")
    exp_coverage = evaluate_experience_coverage(brief, places, selected, pool)
    styles = {(p.travel_style or "").casefold() for p in brief.member_preferences if p.submitted}
    targets = _targets(brief)
    flexible = tuple(f.kind for f in brief.flexible_constraints)
    conflicts = []
    def conflict(kind, dimension, handling, evidence=()):
        conflicts.append({"kind": kind, "dimension": dimension, "handling": handling,
                          "candidate_ids": tuple(evidence), "needs_review": True,
                          "alternative_available": None, "needed_evidence": ()})
    if reasons:
        conflict("interest", "coverage", "Review unfulfilled preference reasons",
                 (p.place_id for p in pool_places))
    if len(set(targets)) > 1:
        conflict("budget", "cost", "Compare individual targets against cost bounds")
    if len(styles - {""}) > 1:
        conflict("pace", "intensity", "Coordinate daily minutes and rest")
    if flexible and reasons:
        conflict("flexible_constraint", "schedule", "Evaluate supported preferences separately")
    errors = {f.code for f in validation.errors} if validation else set()
    if any("HARD_CONSTRAINT" in code for code in errors):
        conflict("hard_constraint", "feasibility", "Independent validation required")
    if any("PROTECTED" in code for code in errors):
        conflict("protected_commitment", "schedule", "Preserve existing arrangements")
    if upper is None or c.missing_profiles or reasons:
        conflict("evidence_gap", "evidence", "Gather missing facts or preferences")
    return {"coverage": c, "experience_coverage": exp_coverage,
            "budget_deviation": budget_deviation(brief, lower, upper),
            "pace_cost": pace_cost(brief, daily_minutes), "unfulfilled_reasons": tuple(reasons),
            "flexible_kinds": flexible, "conflicts": tuple(conflicts)}


def analyze_draft(problem, draft, validation=None):
    """Server-only handoff. Its fingerprint must be checked before reuse."""
    activities = [(day.day_date, a) for day in draft.days for a in day.activities]
    selected = [a.place_id for _, a in activities]
    minutes = [sum(a.duration_min or 0 for a in day.activities)
               + sum(c.duration_min or 0 for c in problem.brief.protected_commitments
                     if c.day_date == day.day_date) for day in draft.days]
    result = diagnostics(problem.brief, problem.places, selected, tuple(problem.places),
                         minutes, draft.cost_lower_bound, draft.cost_upper_bound, validation)
    result["flexible_alignment"] = flexible_alignment(problem.brief, problem.places, activities)
    result["pace_profile"], result["pace_cost"] = pace_for_draft(problem, draft)
    # Report conflicts observed in this draft. Feasibility of an unselected
    # candidate is unknown until it has been checked in the complete trip.
    conflicts = [c for c in result["conflicts"] if c["kind"] not in
                 {"budget", "pace", "flexible_constraint"}]
    def add(kind, dimension, handling, candidates=(), evidence=()):
        conflicts.append({"kind": kind, "dimension": dimension, "handling": handling,
                          "candidate_ids": tuple(candidates), "needs_review": True,
                          "alternative_available": None, "needed_evidence": tuple(evidence)})
    targets = _targets(problem.brief)
    lower, upper = draft.cost_lower_bound, draft.cost_upper_bound
    if targets and lower is not None and any(lower > t for t in targets):
        add("budget", "cost", "Compare verified cost bounds with individual targets",
            selected, () if upper is not None else ("complete_cost_bounds",))
    styles = {(p.travel_style or "").casefold() for p in problem.brief.member_preferences
              if p.submitted and p.travel_style}
    if len(styles) > 1 and pace_cost(problem.brief, minutes) > 0:
        add("pace", "intensity", "Review daily intensity and rest across the trip", selected)
    if any(row["aligned"] < row["evaluated"] for row in result["flexible_alignment"]):
        add("flexible_constraint", "schedule", "Review unsupported or misaligned preferences", selected)
    result["conflicts"] = tuple(conflicts)
    result["source_fingerprint"] = problem.fingerprint
    result["primary_place_ids"] = tuple(selected)
    result["validation_findings"] = tuple(f.code for f in validation.findings) if validation else ()
    return result


def _targets(brief):
    return [p.ideal_budget_per_person for p in brief.member_preferences
            if p.submitted and p.ideal_budget_per_person is not None
            and math.isfinite(p.ideal_budget_per_person) and p.ideal_budget_per_person >= 0
            and (p.budget_currency or brief.currency) == brief.currency]


def transport_uncertain(problem, rows) -> bool:
    from .optimization import _route
    from .contracts import TransportMode
    for i, day in enumerate(problem.brief.planned_dates, 1):
        nodes = [(r.place_id, r.start_min, r.end_min) for r in rows if r.day_index == i]
        nodes += [(a.item_id, round(a.start_hour * 60), round(a.start_hour * 60) + a.duration_min)
                  for a in problem.brief.protected_commitments
                  if a.day_date == day and a.start_hour is not None and a.duration_min is not None]
        if any(c.day_date == day and (c.start_hour is None or c.duration_min is None)
               for c in problem.brief.protected_commitments):
            return True
        nodes.sort(key=lambda n: (n[1], n[0]))
        for (origin, _, departure), (dest, _, _) in zip(nodes, nodes[1:]):
            route = _route(problem, origin, dest, day, departure)
            if route is None or route.mode not in {TransportMode.WALK, TransportMode.BICYCLE}:
                return True
    return False


def budget_cost(problem, rows) -> int:
    brief = problem.brief
    targets = _targets(brief)
    if not targets:
        return 0
    anchors = brief.protected_commitments
    known = [c.price_per_person for c in anchors if c.price_per_person is not None
             and math.isfinite(c.price_per_person) and c.price_per_person >= 0
             and c.price_source == "verified" and c.currency == brief.currency]
    unknown = (len(known) != len(anchors) or any(r.cost_upper_cents is None for r in rows)
               or transport_uncertain(problem, rows))
    lower = sum(known) + sum((r.cost_upper_cents if r.cost_upper_cents is not None
                              else r.cost_lower_cents) for r in rows) / 100
    return min(1000, int(sum(max(0, lower - t) for t in targets) / len(targets))) + 250 * unknown


def daily_activity_minutes(brief, rows) -> list[int]:
    return [sum(r.duration_min for r in rows if r.day_index == i)
            + sum(c.duration_min or 0 for c in brief.protected_commitments if c.day_date == day)
            for i, day in enumerate(brief.planned_dates, 1)]


def add_solver_terms(model, variables, options, problem, uncertain_routes=(), fixed_unknown=False,
                     pace_routes=None) -> tuple[list, bool]:
    """Add the same bounded coverage, budget and pace terms used by insertion."""
    brief, places = problem.brief, problem.places
    terms = []
    profiles = known_profiles(brief)
    pool = sorted({o.place_id for o in options})
    scores, served = [], []
    for pi, profile in enumerate(profiles):
        sels = member_interest_selections(profile)
        values = []
        for ti, sel in enumerate(sels):
            matches = [match_interest(sel, places[o.place_id]) * variables[i]
                       for i, o in enumerate(options) if match_interest(sel, places[o.place_id])]
            value = model.new_int_var(0, 100, f"interest_{pi}_{ti}")
            model.add_max_equality(value, [*matches, _anchor_match(brief, sel)])
            values.append(value)
        score = model.new_int_var(0, 1000, f"coverage_{pi}")
        model.add_division_equality(score, sum(values) * 10, len(values))
        scores.append(score)
        if any(_anchor_match(brief, sel) or any(match_interest(sel, places[p]) for p in pool)
               for sel in sels):
            active = model.new_bool_var(f"served_{pi}")
            model.add(score > 0).only_enforce_if(active)
            model.add(score == 0).only_enforce_if(active.Not())
            served.append(active)
    if scores:
        minimum = model.new_int_var(0, 1000, "minimum_coverage")
        mean = model.new_int_var(0, 1000, "mean_coverage")
        model.add_min_equality(minimum, scores)
        model.add_division_equality(mean, sum(scores), len(scores))
        served_score = model.new_int_var(0, 1000, "served_coverage")
        if served:
            model.add_division_equality(served_score, sum(served) * 1000, len(served))
        else:
            model.add(served_score == 0)
        # Multiplication by ten keeps the integer objective equivalent to group_score.
        group = model.new_int_var(0, 2000, "group_coverage")
        model.add_division_equality(group, 8 * minimum + 8 * mean + 4 * served_score, 10)
        terms.append(group)

    targets = _targets(brief)
    if targets:
        anchors = brief.protected_commitments
        known = [c.price_per_person for c in anchors if c.price_per_person is not None
                 and math.isfinite(c.price_per_person) and c.price_per_person >= 0
                 and c.price_source == "verified" and c.currency == brief.currency]
        anchor_cents = sum(math.ceil(c * 100 - 1e-9) for c in known)
        costs = [(o.cost_upper_cents if o.cost_upper_cents is not None else o.cost_lower_cents) * variables[i]
                 for i, o in enumerate(options)]
        ceiling = anchor_cents + sum(max(o.cost_upper_cents or 0, o.cost_lower_cents) for o in options)
        penalties = []
        for index, target in enumerate(targets):
            excess = model.new_int_var(0, max(1, ceiling), f"group_excess_{index}")
            model.add_max_equality(excess, [0, sum(costs) + anchor_cents - int(target * 100)])
            dollars = model.new_int_var(0, max(1, ceiling // 100 + 1), f"group_dollars_{index}")
            model.add_division_equality(dollars, excess, 100)
            penalties.append(dollars)
        average = model.new_int_var(0, max(1, ceiling // 100 + 1), "average_excess")
        model.add_division_equality(average, sum(penalties), len(penalties))
        bounded = model.new_int_var(0, 1000, "bounded_group_excess")
        model.add_min_equality(bounded, [average, 1000])
        terms.append(-bounded)
        unknown = model.new_bool_var("unknown_group_cost")
        unknown_vars = [variables[i] for i, o in enumerate(options) if o.cost_upper_cents is None] + list(uncertain_routes)
        if len(known) != len(anchors) or fixed_unknown:
            model.add(unknown == 1)
        elif unknown_vars:
            model.add_max_equality(unknown, unknown_vars)
        else:
            model.add(unknown == 0)
        terms.append(-250 * unknown)

    pace_targets = [{"relaxed": 180, "balanced": 300, "full schedule": 420}.get(
        (p.travel_style or "").casefold()) for p in brief.member_preferences if p.submitted]
    pace_targets = [t for t in pace_targets if t is not None]
    if pace_targets and brief.planned_dates:
        deviations, intense = [], []
        rest_targets = [{"relaxed": 180, "balanced": 120, "full schedule": 60}.get(
            (p.travel_style or "").casefold()) for p in brief.member_preferences if p.submitted]
        rest_targets = [t for t in rest_targets if t is not None]
        from .optimization import _hard_window
        window_start, window_end = _hard_window(problem)
        travel_terms, rest_penalties = [], []
        for day, day_date in enumerate(brief.planned_dates, 1):
            anchor = sum(c.duration_min or 0 for c in brief.protected_commitments if c.day_date == day_date)
            minutes = model.new_int_var(0, 720, f"pace_minutes_{day}")
            raw = anchor + sum(o.duration_min * variables[i] for i, o in enumerate(options) if o.day_index == day)
            travel = sum((pace_routes or {}).get(day, ()))
            travel_terms.append(travel)
            for j, target in enumerate(rest_targets):
                shortfall = model.new_int_var(0, 10000, f"rest_shortfall_{day}_{j}")
                model.add_max_equality(shortfall, [0, target - (window_end - window_start) + raw + travel])
                rest_penalties.append(shortfall)
            model.add_min_equality(minutes, [raw, 720])
            high = model.new_bool_var(f"intense_{day}")
            model.add(minutes > 420).only_enforce_if(high)
            model.add(minutes <= 420).only_enforce_if(high.Not())
            intense.append(high)
            for j, target in enumerate(pace_targets):
                delta = model.new_int_var(0, 720, f"pace_delta_{day}_{j}")
                model.add_abs_equality(delta, minutes - target)
                deviations.append(delta)
        penalty = model.new_int_var(0, 720, "average_pace_deviation")
        model.add_division_equality(penalty, sum(deviations),
                                    len(pace_targets) * len(brief.planned_dates) * 5)
        terms.append(-penalty)
        travel_penalty = model.new_int_var(0, 10000, "pace_travel_penalty")
        model.add_division_equality(travel_penalty, sum(travel_terms), len(brief.planned_dates) * 5)
        rest_penalty = model.new_int_var(0, 10000, "pace_rest_penalty")
        model.add_division_equality(rest_penalty, sum(rest_penalties),
                                    len(rest_targets) * len(brief.planned_dates) * 5)
        terms.extend((-travel_penalty, -rest_penalty))
        for day, (left, right) in enumerate(zip(intense, intense[1:])):
            both = model.new_bool_var(f"consecutive_intense_{day}")
            model.add_bool_and([left, right]).only_enforce_if(both)
            model.add_bool_or([left.Not(), right.Not()]).only_enforce_if(both.Not())
            terms.append(-20 * both)
    return terms, bool(pace_targets)
