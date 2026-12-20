"""Bounded, finding-driven repair of run-local drafts. All diagnostics are internal."""
from dataclasses import dataclass, replace
from collections import Counter
import hashlib
from time import monotonic

from . import group_intelligence as group
from .optimization import RepairBounds, optimize_itinerary
from .validator import validate_draft_itinerary


def rows(draft):
    if not draft:
        return ()
    return tuple(sorted((a.place_id, d.day_index, round(a.start_hour * 60), a.duration_min or 0)
                        for d in draft.days for a in d.activities))


def digest(value):
    return hashlib.sha256(repr(value).encode()).hexdigest()


@dataclass(frozen=True)
class Difference:
    added: tuple
    removed: tuple
    replaced: tuple
    moved: tuple
    shifted: tuple
    duration_changed: tuple
    changed_days: tuple
    preserved: tuple


def duplicate_places(draft):
    return any(n > 1 for n in Counter(r[0] for r in rows(draft)).values())


def difference(before, after):
    # Match identical occurrences first, then pair remaining occurrences in
    # chronological order. Never collapse repeated meal venues into a dict.
    a, b = Counter(rows(before)), Counter(rows(after))
    same = a & b
    left, right = list((a - same).elements()), list((b - same).elements())
    moved, shifted, durations, days = [], [], [], set()
    for pid in sorted({r[0] for r in left + right}):
        old = sorted(r for r in left if r[0] == pid)
        new = sorted(r for r in right if r[0] == pid)
        for x, y in zip(old, new):
            days.update((x[1], y[1]))
            if x[1] != y[1]: moved.append(pid)
            if x[2] != y[2]: shifted.append(pid)
            if x[3] != y[3]: durations.append(pid)
        for r in old[len(new):] + new[len(old):]: days.add(r[1])
    removed = tuple(sorted(r[0] for r in left if not any(x[0] == r[0] for x in right)))
    added = tuple(sorted(r[0] for r in right if not any(x[0] == r[0] for x in left)))
    # Include excess occurrences even when the place remains in the draft.
    for pid in sorted({r[0] for r in left + right}):
        nl, nr = sum(r[0] == pid for r in left), sum(r[0] == pid for r in right)
        if nl > nr and nr: removed += (pid,) * (nl - nr)
        if nr > nl and nl: added += (pid,) * (nr - nl)
    replacements = tuple(sorted((x, y) for x in removed for y in added
        if sum(r[0] == x for r in left) == sum(r[0] == y for r in right) == 1
        and next(r[1:] for r in left if r[0] == x) == next(r[1:] for r in right if r[0] == y)))
    return Difference(added, removed, replacements, tuple(moved), tuple(shifted),
                      tuple(durations), tuple(sorted(days)), tuple(sorted(r[0] for r in same.elements())))


@dataclass(frozen=True)
class Diagnosis:
    kind: str
    state: str
    severity: str
    day: int | None
    place: str | None
    strategy: str
    scope: int
    automatic: bool


# Explicit mapping of Validator codes. Unknown codes require human review.
# Values are kind, evidence state, action, minimum scope, automatic permission.
_FINDINGS = {}
def _map(codes, value):
    for code in codes.split():
        _FINDINGS[code] = value

_map("STALE_AUTHORIZED_TRIP_FACTS STALE_OPTIMIZATION_RESULT",
     ("authorization", "insufficient_data", "reauthorize", 0, False))
_map("CONFLICTING_FACT_EVIDENCE FACT_NOT_SEMANTICALLY_VERIFIED FACT_MISMATCH INVALIDATED_ENTITY INVALID_DURATION_ESTIMATE CONFLICTING_DURATION_FACT CONFLICTING_FIXED_DURATION",
     ("facts", "insufficient_data", "resolve_facts", 0, False))
_map("UNVERIFIED_PLACE UNKNOWN_OPENING_HOURS UNKNOWN_PRICE UNKNOWN_DURATION ROUTE_EVIDENCE_MISSING "
     "PROTECTED_COST_UNKNOWN HARD_CONSTRAINT_UNVERIFIED_BUDGET HARD_CONSTRAINT_UNVERIFIED_WALK_LIMIT "
     "HARD_CONSTRAINT_UNVERIFIED_TIME_WINDOW HARD_CONSTRAINT_UNVERIFIED_DIETARY CURRENCY_CONVERSION_MISSING",
     ("evidence", "insufficient_data", "research", 0, False))
_map("MISSING_DRAFT EMPTY_ITINERARY UNFILLED_PLANNING_NEEDS MISSING_TRIP_DATES",
     ("planning", "insufficient_data", "plan", 0, False))
_map("EMPTY_DAY INCOMPLETE_DAY_COVERAGE",
     ("planning", "violated", "plan", 0, False))
_map("DUPLICATE_PROTECTED_COMMITMENT PROTECTED_DATE_OUT_OF_RANGE PROTECTED_COMMITMENTS_NOT_IN_DRAFT "
     "PROTECTED_COMMITMENT_DUPLICATED_IN_DRAFT PROTECTED_TIME_INCOMPLETE PROTECTED_TIME_INVALID "
     "PROTECTED_HARD_CONSTRAINT PROTECTED_SCHEDULE_OVERLAP",
     ("protected", "violated", "clarify", 0, False))
_map("PROTECTED_ROUTE_UNVERIFIED PROTECTED_HARD_CONSTRAINT_UNVERIFIED",
     ("protected", "insufficient_data", "clarify", 0, False))
_map("HARD_CONSTRAINT_BUDGET_CEILING HARD_CONSTRAINT_WALK_LIMIT",
     ("global_constraint", "violated", "replan", 4, True))
_map("INSUFFICIENT_TRAVEL_TIME SCHEDULE_OVERLAP ACTIVITY_END_OUTSIDE_DAY",
     ("schedule", "violated", "repair_day", 2, True))
_map("PLACE_CLOSED HARD_CONSTRAINT_DATE_RANGE",
     ("activity", "violated", "repair_activity", 1, True))
_map("INVALID_START_HOUR INVALID_DURATION HARD_CONSTRAINT_TIME_WINDOW HARD_CONSTRAINT_AVOID_TAG "
     "HARD_CONSTRAINT_DIETARY DISCARDED_DRAFT_CANDIDATE",
     ("activity", "violated", "repair_activity", 1, True))
_map("DUPLICATE_DAY_INDEX DUPLICATE_DAY_DATE DATE_OUT_OF_RANGE DUPLICATE_PLACE",
     ("structure", "violated", "review", 0, False))
_map("APPROXIMATED_TRANSIT_LIMITATION", ("evidence", "insufficient_data", "research", 0, False))


def diagnose(report, *, draft_exists=True, group_regression=False, provider_failure=False, problem=None, draft=None):
    if not draft_exists:
        return (Diagnosis("planning", "no_draft", "info", None, None, "plan", 0, False),)
    result = []
    errors = report.errors if report else ()
    # An empty day and a closed activity provide a concrete cross-day dependency.
    cross_day = any(f.code in {"EMPTY_DAY", "INCOMPLETE_DAY_COVERAGE"} for f in errors) and any(
        f.code in {"PLACE_CLOSED", "HARD_CONSTRAINT_DATE_RANGE"} for f in errors)
    findings = list(errors)
    findings.extend(f for f in (report.warnings if report else ())
                    if f.code in {"CONFLICTING_FACT_EVIDENCE", "FACT_NOT_SEMANTICALLY_VERIFIED"})
    for f in findings:
        kind, state, action, scope, auto = _FINDINGS.get(
            f.code, ("unsupported", "insufficient_data", "review", 0, False))
        if f.code == "ROUTE_EVIDENCE_MISSING" and problem and draft:
            # A missing *link* can be rebuilt from already supported directional
            # evidence. Missing provider evidence still requires research.
            from .contracts import EvidenceStatus
            day = next((d for d in draft.days if d.day_index == f.day_index), None)
            if day:
                ids = [a.place_id for a in sorted(day.activities, key=lambda a: a.start_hour)]
                pairs = list(zip(ids, ids[1:]))
                if pairs and all(any(r.origin_place_id == a and r.destination_place_id == b
                        and r.status is EvidenceStatus.SUPPORTED for r in problem.routes.values())
                        for a, b in pairs):
                    kind, state, action = "route_link", "violated", "rebuild_link"
        if cross_day and f.code in {"PLACE_CLOSED", "HARD_CONSTRAINT_DATE_RANGE", "EMPTY_DAY",
                                   "INCOMPLETE_DAY_COVERAGE"}:
            kind, state, action, scope, auto = "date", "violated", "repair_cross_day", 3, True
        result.append(Diagnosis(kind, state, f.severity.value, f.day_index, f.place_id, action, scope, auto))
    if provider_failure:
        result.append(Diagnosis("provider", "insufficient_data", "warning", None, None, "research", 0, False))
    if group_regression:
        result.append(Diagnosis("coverage", "suboptimal", "info", None, None, "review", 0, False))
    return tuple(result)


def projection(diagnoses):
    # No member, constraint values, private categories, ids or raw messages.
    return [{"type": d.kind, "state": d.state, "action": d.strategy,
             "scope": d.scope} for d in diagnoses][:8]


def bounds_for(draft, diagnoses, requested=None):
    original = rows(draft)
    actionable = [d for d in diagnoses if d.automatic]
    if duplicate_places(draft) or not actionable or any(
        d.kind in {"authorization", "protected", "unsupported", "facts", "evidence", "planning", "structure"}
        for d in diagnoses if not d.automatic and d.severity == "error"
    ):
        return None
    minimum = max(d.scope for d in actionable)
    scope = minimum if requested is None else requested
    if scope < minimum or scope > 4:
        return None
    affected = {d.place for d in actionable if d.place}
    days = {d.day for d in actionable if d.day}
    if scope == 1 and not affected:
        return None
    if scope == 1:
        # One scheduled activity per attempt. Other findings remain available
        # for a later attempt and independent progress assessment.
        first = min(affected)
        affected = {first}
        frozen = tuple(r for r in original if r[0] not in affected)
        days = {r[1] for r in original if r[0] in affected}
        limit = len(affected)
    elif scope == 2:
        frozen = tuple(r for r in original if r[1] not in days)
        limit = len(original) - len(frozen)
    elif scope == 3:
        frozen = tuple(r for r in original if r[0] not in affected)
        limit = len(original) - len(frozen)
        days = {d.day for d in actionable if d.day}
    else:
        frozen, limit = (), None
        days = set(range(1, len(draft.days) + 1))
    return scope, RepairBounds(frozen, tuple(sorted(days)), original, limit)


def report_for(problem, draft, current_brief):
    return validate_draft_itinerary(brief=problem.brief, draft=draft, verified_places=problem.places,
        evidence_store=problem.evidence_store, route_evidence_by_id=problem.routes,
        planning_skeleton=problem.skeleton, candidate_decisions=problem.decisions,
        current_optimization_fingerprint=problem.fingerprint, current_brief=current_brief,
        require_current_brief=True)


def _issues(report):
    return Counter((f.code, f.day_index, f.place_id) for f in report.errors)


def _burden(problem, draft, report, issue):
    """Comparable measurements for remaining violations. None means unknown."""
    code, day_index, place = issue
    if code == "HARD_CONSTRAINT_BUDGET_CEILING":
        return None if report.unknown_price_count else report.known_cost_per_person
    if code == "HARD_CONSTRAINT_WALK_LIMIT":
        return report.estimated_walk_km_by_day.get(day_index)
    day = next((d for d in draft.days if d.day_index == day_index), None)
    if code in {"SCHEDULE_OVERLAP", "PROTECTED_SCHEDULE_OVERLAP", "INSUFFICIENT_TRAVEL_TIME"} and day:
        nodes = [(a.place_id, a.start_hour, a.duration_min) for a in day.activities]
        nodes += [(c.item_id, c.start_hour, c.duration_min) for c in problem.brief.protected_commitments
                  if c.day_date == day.day_date]
        if any(start is None or duration is None for _, start, duration in nodes):
            return None
        nodes.sort(key=lambda x: (x[1], x[0]))
        total = 0.0
        from .contracts import EvidenceStatus, route_evidence_applies
        for (a, start, duration), (b, following, _) in zip(nodes, nodes[1:]):
            if place is not None and b != place:
                continue
            gap = (following - start) * 60 - duration
            if code != "INSUFFICIENT_TRAVEL_TIME":
                total += max(0, -gap)
                continue
            leg = next((l for l in day.planned_legs if l.origin_place_id == a
                        and l.destination_place_id == b), None)
            route = problem.routes.get(leg.route_evidence_id) if leg else None
            if not route or route.status is not EvidenceStatus.SUPPORTED or route.mode != leg.mode or not (
                route.origin_place_id == a and route.destination_place_id == b and
                route_evidence_applies(route, day_date=day.day_date, departure_hour=start + duration / 60)
            ):
                return None
            total += max(0, route.estimated_duration_sec / 60 + (leg.buffer_min or 0) - gap)
        return round(total, 3)
    # For categorical findings, comparison is safe only if their affected
    # schedule is unchanged. A changed schedule needs a measurable bound.
    if day:
        return tuple(r for r in rows(draft) if r[1] == day_index and (place is None or r[0] == place))
    return None


def _no_worse(problem, before, candidate, old, new):
    for issue in _issues(new):
        a = _burden(problem, before, old, issue)
        b = _burden(problem, candidate, new, issue)
        if a is None or b is None or (b > a + 1e-6 if isinstance(a, (int, float)) else b != a):
            return False
    return True


def group_comparison(problem, before, candidate):
    """Internal evidence only. Both drafts use the same fact snapshot."""
    def metrics(draft):
        report = report_for(problem, draft, problem.brief)
        analysis = group.analyze_draft(problem, draft, report)
        return {k: analysis[k] for k in ("coverage", "budget_deviation", "pace_cost",
                                          "pace_profile", "flexible_alignment")}
    return metrics(before), metrics(candidate)


def _soft_gain(old, new):
    a, b = old["coverage"], new["coverage"]
    if a.minimum is not None and (b.minimum is None or b.minimum < a.minimum):
        return False
    if b.unserved > a.unserved or b.mean < a.mean:
        return False
    if (b.minimum or 0, -b.unserved, b.mean) > (a.minimum or 0, -a.unserved, a.mean):
        return True
    if (all(p["status"] == "known" for p in (*old["pace_profile"], *new["pace_profile"]))
            and new["pace_cost"] < old["pace_cost"]):
        return True
    a_budget, b_budget = old["budget_deviation"], new["budget_deviation"]
    if a_budget["status"] == b_budget["status"] == "known" and b_budget["upper"] < a_budget["lower"]:
        return True
    def alignment(m):
        return tuple((x["kind"], x["evaluated"], x["aligned"]) for x in m["flexible_alignment"])
    a_flex, b_flex = alignment(old), alignment(new)
    same_dimensions = len(a_flex) == len(b_flex) and all(
        a[:2] == b[:2] and b[2] >= a[2] for a, b in zip(a_flex, b_flex))
    return same_dimensions and a_flex != b_flex


def assess(problem, before, candidate, bounds, current_brief, *, allow_partial=True, allow_improvement=False):
    """Compare both drafts against the same current facts. No workspace writes."""
    if problem.evidence_store is not None and problem.evidence_store.invalidated_place_ids:
        problem = replace(problem)
    old, new = report_for(problem, before, current_brief), report_for(problem, candidate, current_brief)
    diff = difference(before, candidate)
    frozen = set(bounds.frozen)
    after = set(rows(candidate))
    frozen_ids = {r[0] for r in frozen}
    mutable = [r for r in after if r[0] not in frozen_ids]
    permitted = (frozen <= after and all(r[1] in bounds.days for r in mutable)
                 and (bounds.mutable_limit is None or len(mutable) <= bounds.mutable_limit))
    stale = any(f.code.startswith("STALE_") for f in (*old.errors, *new.errors))
    old_cov = group.coverage(problem.brief, problem.places, [r[0] for r in rows(before)], tuple(problem.places))
    new_cov = group.coverage(problem.brief, problem.places, [r[0] for r in rows(candidate)], tuple(problem.places))
    old_issues, new_issues = _issues(old), _issues(new)
    progress = bool(old_issues - new_issues) and not bool(new_issues - old_issues)
    changed = rows(before) != rows(candidate)
    if duplicate_places(before) or duplicate_places(candidate) or stale or not permitted or not changed or new_issues - old_issues:
        status = "rejected"
    elif new.is_valid and not old.is_valid:
        status = "accepted"
    elif allow_improvement and old.is_valid and new.is_valid and _soft_gain(*group_comparison(problem, before, candidate)):
        status = "accepted"
    elif allow_partial and progress and not new.is_valid:
        status = "partial"
    else:
        status = "rejected"
    # A coverage loss is recorded as a trade-off, and only accepted for hard progress.
    regression = ((old_cov.minimum or 0) > (new_cov.minimum or 0)
                  or new_cov.unserved > old_cov.unserved or new_cov.mean < old_cov.mean)
    if status == "partial" and not _no_worse(problem, before, candidate, old, new):
        status = "rejected"
    if regression and not progress:
        status = "rejected"
    return status, old, new, diff, regression
