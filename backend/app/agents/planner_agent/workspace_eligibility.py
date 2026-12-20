"""Independent admission for an initial collaborative Workspace."""
from dataclasses import dataclass

from .contracts import ConstraintEvaluationStatus as Status, PlannerOutcomeStatus
from .handoff import revalidate_candidate, validate_candidate


@dataclass(frozen=True)
class WorkspaceEligibility:
    eligible: bool
    blocking_codes: tuple[str, ...] = ()
    review_codes: tuple[str, ...] = ()


def _missing_cost_evidence(candidate):
    from .contracts import CostKind
    from .cost_model import aggregate_cost_intervals
    from .effective_facts import ground_transport_cost_for_leg, resolve_effective_activity_facts

    brief = candidate.brief
    costs = []
    for day in candidate.result.draft_itinerary.days:
        for activity in day.activities:
            place = candidate.places.get(activity.place_id)
            if place is None:
                return False
            costs.append(resolve_effective_activity_facts(place=place, day_date=day.day_date,
                trip_currency=brief.currency, participant_count=max(1, brief.participant_count),
                evidence_store=candidate.evidence).cost)
        costs.extend(ground_transport_cost_for_leg(leg, trip_currency=brief.currency)
                     for leg in day.planned_legs)
    aggregate = aggregate_cost_intervals(costs, trip_currency=brief.currency)
    missing = any(c.kind in (CostKind.UNKNOWN, CostKind.ESTIMATED)
                  or (c.currency and c.currency.upper() == brief.currency.upper()
                      and (not c.reliable_upper_bound or c.max_amount is None)) for c in costs)
    return bool(costs and missing and not aggregate.unconvertible_currencies)


def workspace_eligibility(candidate, current_brief, *, strict_validator=validate_candidate):
    """Only missing cost or opening-hours evidence can defer a blocking finding."""
    r = candidate.result
    m = r.metrics
    if (not m or not m.cleanup_completed or m.unfinished_sync_operations or m.failed_model_attempts
            or m.cancellation_state.value != "none"
            or (m.deadline_seconds is not None and m.elapsed_ms >= m.deadline_seconds * 1000)):
        return WorkspaceEligibility(False, ("EXECUTION_UNSAFE",))
    # The general validator permits some manual-plan warnings. Initial
    # publication requires verified transitions and usable durations.
    if r.draft_itinerary:
        from .duration_resolution import fixed_duration, resolve_duration
        for day in r.draft_itinerary.days:
            if len(day.planned_legs) != max(0, len(day.activities) - 1):
                return WorkspaceEligibility(False, ("ROUTE_EVIDENCE_REQUIRED",))
            for activity in day.activities:
                place = candidate.places.get(activity.place_id)
                if (not activity.duration_min or activity.duration_min <= 0 or not place or
                        (fixed_duration(place) and not resolve_duration(place))):
                    return WorkspaceEligibility(False, ("DURATION_UNRESOLVED",))
    if r.status is PlannerOutcomeStatus.COMPLETED:
        if any(f.code in {"ROUTE_EVIDENCE_MISSING", "PROTECTED_ROUTE_UNVERIFIED"}
               for f in r.validation.findings):
            return WorkspaceEligibility(False, ("ROUTE_EVIDENCE_REQUIRED",))
        return (WorkspaceEligibility(True) if strict_validator(candidate, current_brief)
                else WorkspaceEligibility(False, ("CANDIDATE_REJECTED",)))
    if r.status is not PlannerOutcomeStatus.INCOMPLETE:
        return WorkspaceEligibility(False, ("OUTCOME_REJECTED",))
    normal = m.termination_reason.value == "normal_completion" and not m.budget_exhausted
    limit = (m.termination_reason.value == "budget_exhausted" and m.budget_exhausted
             and m.termination_detail == "main_model_call_limit"
             and m.first_draft_turn is not None and 0 < m.first_draft_turn <= m.main_model_attempts)
    if not (normal or limit):
        return WorkspaceEligibility(False, ("TERMINATION_REJECTED",))
    checked = revalidate_candidate(candidate, current_brief)
    if not checked:
        return WorkspaceEligibility(False, ("CANDIDATE_REJECTED",))
    report, checks = checked
    blockers, review = [], []
    if any(f.code in {"ROUTE_EVIDENCE_MISSING", "PROTECTED_ROUTE_UNVERIFIED",
                       "SCHEDULE_OVERLAP", "PROTECTED_SCHEDULE_OVERLAP",
                       "INSUFFICIENT_TRAVEL_TIME"} for f in report.findings):
        blockers.append("SCHEDULE_OR_ROUTE_REJECTED")
    if not report.is_valid and not report.errors:
        blockers.append("UNCLASSIFIED_VALIDATION_FAILURE")
    if report.has_known_safety_conflict:
        blockers.append("SAFETY_CONFLICT")
    if any(c.status is not Status.SATISFIED for c in checks):
        blockers.append("REQUIRED_CHECK_UNRESOLVED")
    for c in report.constraint_evaluations:
        if c.status is Status.SATISFIED:
            continue
        if (c.kind == "budget_ceiling" and c.status is Status.INSUFFICIENT_DATA
                and _missing_cost_evidence(candidate)):
            review.append("required_budget_unverified")
        else:
            blockers.append("CONSTRAINT_REJECTED")
    for f in report.errors:
        if f.code == "UNKNOWN_OPENING_HOURS":
            review.append("opening_hours_unverified")
        elif (f.code == "HARD_CONSTRAINT_UNVERIFIED_BUDGET"
              and _missing_cost_evidence(candidate)
              and any(c.kind == "budget_ceiling" and c.status is Status.INSUFFICIENT_DATA
                      for c in report.constraint_evaluations)):
            review.append("required_budget_unverified")
        else:
            blockers.append(f.code)
    if any(f.code == "UNKNOWN_PRICE" for f in report.findings):
        review.append("price_unverified")
    if limit:
        review.append("model_call_limit")
    if not report.checked_activity_count:
        blockers.append("EMPTY_ITINERARY")
    return WorkspaceEligibility(not blockers, tuple(dict.fromkeys(blockers)), tuple(dict.fromkeys(review)))
