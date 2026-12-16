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


def difference(before, after):
    a, b = ({r[0]: r for r in rows(d)} for d in (before, after))
    common = a.keys() & b.keys()
    changed = {pid for pid in common if a[pid] != b[pid]}
    days = {a[p][1] for p in changed | (a.keys() - b.keys())}
    days.update(b[p][1] for p in changed | (b.keys() - a.keys()))
    added, removed = b.keys()-a.keys(), a.keys()-b.keys()
    # Only call a change a replacement when both occupy the same unique slot.
    replacements = tuple(sorted((old, new) for old in removed for new in added
        if a[old][1:] == b[new][1:]
        and sum(a[x][1:] == a[old][1:] for x in removed) == 1
        and sum(b[x][1:] == b[new][1:] for x in added) == 1))
    return Difference(tuple(sorted(added)), tuple(sorted(removed)), replacements,
        tuple(sorted(p for p in common if a[p][1] != b[p][1])),
        tuple(sorted(p for p in common if a[p][2] != b[p][2])),
        tuple(sorted(p for p in common if a[p][3] != b[p][3])),
        tuple(sorted(days)), tuple(sorted(common-changed)))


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


def diagnose(report, *, draft_exists=True, group_regression=False, provider_failure=False):
    if not draft_exists:
        return (Diagnosis("planning", "no_draft", "info", None, None, "plan", 0, False),)
    result = []
    errors = report.errors if report else ()
    empty_day = any(f.code == "EMPTY_DAY" for f in errors)
    for f in errors:
        code = f.code
        if "STALE" in code:
            kind, state, action, scope, auto = "authorization", "insufficient_data", "reauthorize", 0, False
        elif "UNVERIFIED" in code or "MISSING" in code or "UNKNOWN" in code:
            kind, state, action, scope, auto = "evidence", "insufficient_data", "research", 0, False
        elif "BUDGET" in code or "WALK_LIMIT" in code:
            kind, state, action, scope, auto = "global_constraint", "violated", "replan", 4, True
        elif "TRAVEL" in code or "ROUTE" in code:
            kind, state, action, scope, auto = "route", "violated", "repair_day", 2, True
        elif "OVERLAP" in code:
            kind, state, action, scope, auto = "overlap", "violated", "repair_day", 2, True
        elif empty_day and code in {"PLACE_CLOSED", "EMPTY_DAY"}:
            kind, state, action, scope, auto = "date", "violated", "repair_cross_day", 3, True
        elif "DATE" in code:
            kind, state, action, scope, auto = "date", "violated", "repair_cross_day", 3, True
        elif "PROTECTED" in code:
            kind, state, action, scope, auto = "protected", "violated", "clarify", 0, False
        else:
            kind, state, action, scope, auto = "activity", "violated", "repair_activity", 1, True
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
    if not actionable or any(d.kind in {"authorization", "protected"} for d in diagnoses):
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
        frozen = tuple(r for r in original if r[0] not in affected)
        days = {r[1] for r in original if r[0] in affected}
        limit = len(affected)
    elif scope == 2:
        frozen = tuple(r for r in original if r[1] not in days)
        limit = len(original) - len(frozen)
    elif scope == 3:
        frozen = tuple(r for r in original if r[0] not in affected)
        limit = len(original) - len(frozen)
        days = set(range(1, len(draft.days) + 1))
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
    if stale or not permitted or not changed or new_issues - old_issues:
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
    if status == "partial" and any("BUDGET" in f.code for f in new.errors):
        if (new.known_cost_per_person > old.known_cost_per_person
                or new.unknown_price_count > old.unknown_price_count):
            status = "rejected"
    if regression and not progress:
        status = "rejected"
    return status, old, new, diff, regression
