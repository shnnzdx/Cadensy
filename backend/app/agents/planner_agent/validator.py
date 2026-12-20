"""Independent deterministic validator for Planner Agent candidate drafts (PA-02B B08).

Design invariants:
- Pure deterministic logic: zero LLM calls, zero DB writes, zero network I/O.
- Runs OUTSIDE model discretion: the Planner Harness always runs this validator
  independently before accepting a ``completed`` outcome.
- Uses ``resolve_effective_activity_facts`` (B01), ``evaluate_opening_hours`` (B03),
  ``RouteEvidence`` (B04-B06), and ``aggregate_cost_intervals`` (B07) so Draft
  projections and strict validation always agree on the same effective facts.
- Tri-state hard constraint semantics: every applicable hard constraint is
  explicitly evaluated as ``satisfied``, ``violated``, or ``insufficient_data``.
- All findings are anonymized and never expose member identity or private text.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from math import asin, cos, isfinite, radians, sin, sqrt
from typing import TYPE_CHECKING
from .duration_resolution import fixed_duration, resolve_duration
from app.schedule_time import activity_ends_after_day

from .execution_measurements import measured_execution
from .contracts import (
    ConstraintEvaluation,
    ConstraintEvaluationStatus,
    CostEstimate,
    CostKind,
    CostScope,
    DraftItinerary,
    EvidenceStatus,
    HardConstraintSpec,
    OpeningHoursStatus,
    PlaceEvidence,
    PlannedLeg,
    PricingUnit,
    PlanningSkeleton,
    RouteEvidence,
    TransportMode,
    TripPlanningBrief,
    ValidationFinding,
    ValidationReport,
    ValidationSeverity,
    VerificationLevel,
    route_evidence_applies,
)
from .cost_model import aggregate_cost_intervals, evaluate_interval_budget_ceiling
from .effective_facts import ground_transport_cost_for_leg, resolve_effective_activity_facts
from .opening_hours import evaluate_opening_hours


def effective_route_buffer(leg, buffers=None):
    """Use the same transition allowance for validation and persistence."""
    return max(0, int(leg.buffer_min if leg.buffer_min is not None else
                      (buffers or {}).get(leg.mode.value, 0)))

if TYPE_CHECKING:
    from .evidence import EvidenceStore

DEFAULT_ASSUMED_DURATION_MIN = 90


@measured_execution("validation")
def validate_draft_itinerary(
    *,
    brief: TripPlanningBrief,
    draft: DraftItinerary | None,
    verified_places: Mapping[str, PlaceEvidence],
    evidence_store: EvidenceStore | None = None,
    route_evidence_by_id: Mapping[str, RouteEvidence] | None = None,
    planning_buffer_min_by_mode: Mapping[str, int] | None = None,
    planning_skeleton: PlanningSkeleton | None = None,
    candidate_decisions: Mapping[str, str] | None = None,
    current_optimization_fingerprint: str | None = None,
    current_brief: TripPlanningBrief | None = None,
    require_current_brief: bool = False,
) -> ValidationReport:
    """Validate a candidate DraftItinerary against effective facts, routes, and hard constraints."""
    findings: list[ValidationFinding] = []
    routes = {key: route for key, route in (route_evidence_by_id or {}).items()
              if evidence_store is None or (
                  evidence_store.is_place_eligible(route.origin_place_id)
                  and evidence_store.is_place_eligible(route.destination_place_id))}
    buffers = planning_buffer_min_by_mode or {}

    # Unsupported or malformed required constraints cannot be silently satisfied.
    def valid_constraint(hc):
        p = hc.params
        def number(key, minimum=0, maximum=float("inf")):
            v = p.get(key)
            return isinstance(v, (int, float)) and not isinstance(v, bool) and isfinite(v) and minimum <= v <= maximum
        if hc.kind == "budget_ceiling":
            return bool(p.get("currency_unverified")) or number("max_total_per_person")
        if hc.kind == "walk_limit":
            return number("max_km_per_day")
        if hc.kind == "time_window":
            keys = [k for k in ("earliest_hour", "latest_hour") if p.get(k) is not None]
            return bool(keys) and all(number(k, 0, 24) for k in keys) and (
                len(keys) < 2 or p["earliest_hour"] <= p["latest_hour"])
        if hc.kind == "date_range":
            return any(p.get(k) is not None for k in ("start", "end")) and all(
                p.get(k) is None or _parse_date(p[k]) is not None for k in ("start", "end"))
        if hc.kind in {"dietary", "avoid_tag"}:
            tags = p.get("required_tags" if hc.kind == "dietary" else "tags")
            return isinstance(tags, (list, tuple)) and bool(tags) and all(isinstance(t, str) and t.strip() for t in tags)
        return False
    if any(not valid_constraint(hc) for hc in brief.hard_constraints):
        return ValidationReport(False, (ValidationFinding("UNSUPPORTED_REQUIRED_CONSTRAINT",
            ValidationSeverity.ERROR, "A required constraint needs clarification."),),
            tuple(ConstraintEvaluation(hc.constraint_id, hc.kind, ConstraintEvaluationStatus.INSUFFICIENT_DATA,
                "Required constraint inputs need review.") for hc in brief.hard_constraints))

    if draft is None:
        findings.append(
            ValidationFinding(
                code="MISSING_DRAFT",
                severity=ValidationSeverity.ERROR,
                message="No draft itinerary has been created.",
            )
        )
        unverified_evals = tuple(
            ConstraintEvaluation(
                constraint_id=hc.constraint_id,
                kind=hc.kind,
                status=ConstraintEvaluationStatus.INSUFFICIENT_DATA,
                reason="No draft itinerary exists to evaluate this constraint.",
            )
            for hc in brief.hard_constraints
        )
        return ValidationReport(
            is_valid=False,
            findings=tuple(findings),
            constraint_evaluations=unverified_evals,
        )

    if not draft.days:
        findings.append(
            ValidationFinding(
                code="EMPTY_ITINERARY",
                severity=ValidationSeverity.ERROR,
                message="Draft itinerary contains no days.",
            )
        )
        unverified_evals = tuple(
            ConstraintEvaluation(
                constraint_id=hc.constraint_id,
                kind=hc.kind,
                status=ConstraintEvaluationStatus.INSUFFICIENT_DATA,
                reason="Draft itinerary is empty.",
            )
            for hc in brief.hard_constraints
        )
        return ValidationReport(
            is_valid=False,
            findings=tuple(findings),
            constraint_evaluations=unverified_evals,
        )

    if draft.optimization_source_fingerprint is not None and draft.optimization_source_fingerprint != current_optimization_fingerprint:
        findings.append(ValidationFinding(
            code="STALE_OPTIMIZATION_RESULT", severity=ValidationSeverity.ERROR,
            message="Optimization inputs changed; optimize the current planning state again.",
        ))
    if require_current_brief:
        if current_brief is None or (
            current_brief.trip_id != brief.trip_id
            or current_brief.authoritative_plan != brief.authoritative_plan
            or current_brief.protected_commitments != brief.protected_commitments
            or current_brief.hard_constraints != brief.hard_constraints
            or current_brief.flexible_constraints != brief.flexible_constraints
            or current_brief.soft_preferences != brief.soft_preferences
            or current_brief.member_preferences != brief.member_preferences
            or current_brief.currency != brief.currency
            or current_brief.start_date != brief.start_date
            or current_brief.end_date != brief.end_date
            or current_brief.participant_count != brief.participant_count
        ):
            findings.append(ValidationFinding(
                code="STALE_AUTHORIZED_TRIP_FACTS", severity=ValidationSeverity.ERROR,
                message="Authorized trip or Plan facts changed or could not be refreshed.",
            ))

    planned_dates = brief.planned_dates
    for day in draft.days:
        for activity in day.activities:
            if (candidate_decisions or {}).get(activity.place_id) == "discarded":
                findings.append(ValidationFinding(
                    code="DISCARDED_DRAFT_CANDIDATE",
                    severity=ValidationSeverity.ERROR,
                    message="The draft contains a candidate discarded by the current planning decision.",
                    day_index=day.day_index,
                    place_id=activity.place_id,
                ))
    if planning_skeleton is not None and (
        planning_skeleton.outstanding_blockers
        or any(day.unfilled_slots for day in planning_skeleton.days)
    ):
        findings.append(ValidationFinding(
            code="UNFILLED_PLANNING_NEEDS",
            severity=ValidationSeverity.ERROR,
            message="The planning skeleton still lists unfilled slots or outstanding blockers.",
        ))
    protected_by_date: dict[date, list] = {}
    seen_commitment_ids: set[str] = set()
    for commitment in brief.protected_commitments:
        if commitment.item_id in seen_commitment_ids:
            findings.append(ValidationFinding(
                code="DUPLICATE_PROTECTED_COMMITMENT", severity=ValidationSeverity.ERROR,
                message="A protected activity appears more than once in the authorized Plan snapshot.",
            ))
        seen_commitment_ids.add(commitment.item_id)
        protected_by_date.setdefault(commitment.day_date, []).append(commitment)
        if commitment.day_date not in planned_dates:
            findings.append(ValidationFinding(
                code="PROTECTED_DATE_OUT_OF_RANGE", severity=ValidationSeverity.ERROR,
                message="A protected activity is outside the current trip dates.",
                place_id=commitment.item_id,
            ))
        if (commitment.start_hour is None or commitment.duration_min is None
                or commitment.price_per_person is None or not isfinite(commitment.price_per_person)
                or commitment.price_per_person < 0 or commitment.price_source != "verified"
                or commitment.currency != brief.currency):
            findings.append(ValidationFinding(
                code="PROTECTED_COMMITMENTS_NOT_IN_DRAFT", severity=ValidationSeverity.ERROR,
                message="Protected Plan activity lacks verified time, duration, or cost for joint validation.",
                place_id=commitment.item_id,
            ))
    planned_date_set = set(planned_dates)
    if not planned_dates:
        findings.append(
            ValidationFinding(
                code="MISSING_TRIP_DATES",
                severity=ValidationSeverity.ERROR,
                message="Trip dates are missing or invalid; a complete schedule cannot be verified.",
            )
        )

    seen_day_indices: set[int] = set()
    seen_day_dates: set[date] = set()
    seen_non_meal_places: set[str] = set()

    collected_costs: list[CostEstimate] = []
    checked_activities = 0
    walk_km_by_day: dict[int, float | None] = {}

    constraint_violated: dict[str, list[str]] = {
        hc.constraint_id: [] for hc in brief.hard_constraints
    }
    constraint_insufficient: dict[str, list[str]] = {
        hc.constraint_id: [] for hc in brief.hard_constraints
    }

    for day in draft.days:
        if day.day_index in seen_day_indices:
            findings.append(
                ValidationFinding(
                    code="DUPLICATE_DAY_INDEX",
                    severity=ValidationSeverity.ERROR,
                    message=f"Day index {day.day_index} appears more than once.",
                    day_index=day.day_index,
                )
            )
        seen_day_indices.add(day.day_index)

        if day.day_date in seen_day_dates:
            findings.append(
                ValidationFinding(
                    code="DUPLICATE_DAY_DATE",
                    severity=ValidationSeverity.ERROR,
                    message=f"Date {day.day_date.isoformat()} appears more than once.",
                    day_index=day.day_index,
                )
            )
        seen_day_dates.add(day.day_date)

        if planned_date_set and day.day_date not in planned_date_set:
            findings.append(
                ValidationFinding(
                    code="DATE_OUT_OF_RANGE",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        f"Day {day.day_index} date {day.day_date.isoformat()} is outside "
                        "the trip's scheduled date range."
                    ),
                    day_index=day.day_index,
                )
            )

        day_commitments = protected_by_date.get(day.day_date, ())
        if not day.activities and not day_commitments:
            findings.append(
                ValidationFinding(
                    code="EMPTY_DAY",
                    severity=ValidationSeverity.ERROR,
                    message=f"Day {day.day_index} has no scheduled activities.",
                    day_index=day.day_index,
                )
            )
            walk_km_by_day[day.day_index] = 0.0
            continue

        sorted_activities = sorted(day.activities, key=lambda a: a.start_hour)
        activity_windows: list[tuple[str, float, float]] = []
        prev_end: float | None = None
        day_coords: list[tuple[float, float] | None] = []

        for act in sorted_activities:
            if act.place_id in seen_commitment_ids:
                findings.append(ValidationFinding(
                    code="PROTECTED_COMMITMENT_DUPLICATED_IN_DRAFT",
                    severity=ValidationSeverity.ERROR,
                    message="The Draft must not recreate an existing protected Plan activity.",
                    day_index=day.day_index, place_id=act.place_id,
                ))
            checked_activities += 1
            if evidence_store is not None and not evidence_store.is_place_eligible(act.place_id):
                findings.append(ValidationFinding(
                    code="INVALIDATED_ENTITY", severity=ValidationSeverity.ERROR,
                    message="Identity evidence conflicts. Resolve the identity and replace this activity before completing.",
                    day_index=day.day_index, place_id=act.place_id,
                ))
                day_coords.append(None)
                for hc in brief.hard_constraints:
                    constraint_insufficient[hc.constraint_id].append("Activity identity requires review.")
                continue
            evidence = verified_places.get(act.place_id)
            if evidence is None or not evidence.provenance.verified:
                findings.append(
                    ValidationFinding(
                        code="UNVERIFIED_PLACE",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Place '{act.place_id}' ({act.place_name}) is not in the "
                            "verified place evidence for this trip."
                        ),
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )
                day_coords.append(None)
                for hc in brief.hard_constraints:
                    constraint_insufficient[hc.constraint_id].append(
                        f"Day {day.day_index} place '{act.place_id}' is unverified."
                    )
                continue

            if act.place_name.strip().casefold() != evidence.name.strip().casefold():
                findings.append(
                    ValidationFinding(
                        code="FACT_MISMATCH",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Draft activity name '{act.place_name}' does not match "
                            f"verified canonical place name '{evidence.name}'."
                        ),
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )

            if not evidence.is_meal_venue:
                if act.place_id in seen_non_meal_places:
                    findings.append(
                        ValidationFinding(
                            code="DUPLICATE_PLACE",
                            severity=ValidationSeverity.ERROR,
                            message=(
                                f"Place '{evidence.name}' is scheduled more than once."
                            ),
                            day_index=day.day_index,
                            place_id=act.place_id,
                        )
                    )
                seen_non_meal_places.add(act.place_id)

            if not (0.0 <= act.start_hour < 24.0):
                findings.append(
                    ValidationFinding(
                        code="INVALID_START_HOUR",
                        severity=ValidationSeverity.ERROR,
                        message=f"Start hour {act.start_hour} is outside 0..24.",
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )

            if act.duration_source in {"model_estimate", "category_estimate"}:
                intent = next((i for d in (planning_skeleton.days if planning_skeleton else ())
                               if d.day_date == day.day_date for i in d.activity_intents
                               if i.place_id == act.place_id), None)
                resolution = resolve_duration(evidence, intent)
                if (resolution is None or resolution.source != act.duration_source
                        or resolution.minutes != act.duration_min
                        or resolution.uncertainty != act.duration_uncertainty):
                    findings.append(ValidationFinding(
                        code="INVALID_DURATION_ESTIMATE", severity=ValidationSeverity.ERROR,
                        message="The proposed duration estimate lacks matching current intent.",
                        day_index=day.day_index, place_id=act.place_id))
            elif act.duration_source in {"place_fact", "user_provided"}:
                resolution = resolve_duration(evidence)
                if (resolution is None or resolution.source != act.duration_source
                        or resolution.minutes != act.duration_min):
                    findings.append(ValidationFinding(
                        code="CONFLICTING_DURATION_FACT", severity=ValidationSeverity.ERROR,
                        message="The proposed duration conflicts with the current place duration.",
                        day_index=day.day_index, place_id=act.place_id))
            if fixed_duration(evidence):
                resolution = resolve_duration(evidence)
                if resolution is None or act.duration_min != resolution.minutes:
                    findings.append(ValidationFinding(
                        code="CONFLICTING_FIXED_DURATION", severity=ValidationSeverity.ERROR,
                        message="The activity must match its verified fixed duration.",
                        day_index=day.day_index, place_id=act.place_id))
            duration_min = (
                act.duration_min
                if act.duration_min is not None
                else evidence.duration_min
            )
            duration_is_known = duration_min is not None
            if duration_min is None:
                effective_duration = DEFAULT_ASSUMED_DURATION_MIN
                findings.append(
                    ValidationFinding(
                        code="UNKNOWN_DURATION",
                        severity=ValidationSeverity.WARNING,
                        message=(
                            f"Duration for '{evidence.name}' is unknown; overlap check "
                            f"assumed {DEFAULT_ASSUMED_DURATION_MIN} minutes."
                        ),
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )
            else:
                effective_duration = duration_min
                if effective_duration <= 0:
                    findings.append(
                        ValidationFinding(
                            code="INVALID_DURATION",
                            severity=ValidationSeverity.ERROR,
                            message=f"Duration for '{evidence.name}' must be positive.",
                            day_index=day.day_index,
                            place_id=act.place_id,
                        )
                    )

            end_hour = act.start_hour + max(effective_duration, 0) / 60.0
            if duration_is_known and activity_ends_after_day(act.start_hour, effective_duration):
                findings.append(ValidationFinding(
                    code="ACTIVITY_END_OUTSIDE_DAY", severity=ValidationSeverity.ERROR,
                    message="The activity ends after the local trip day.",
                    day_index=day.day_index, place_id=act.place_id))
            if prev_end is not None and act.start_hour < prev_end - 1e-6:
                findings.append(
                    ValidationFinding(
                        code="SCHEDULE_OVERLAP",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"'{evidence.name}' at {act.start_hour:.2f} overlaps the "
                            f"previous activity ending at {prev_end:.2f}."
                        ),
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )
            prev_end = max(prev_end or 0.0, end_hour)
            activity_windows.append((act.place_id, act.start_hour, end_hour))

            # B01: Resolve Effective Activity Facts deterministically
            eff = resolve_effective_activity_facts(
                place=evidence,
                day_date=day.day_date,
                trip_currency=brief.currency,
                participant_count=max(1, brief.participant_count),
                evidence_store=evidence_store,
            )

            # B03: Date-aware Opening Hours Evaluation
            oh_eval = evaluate_opening_hours(
                schedule_expr=eff.opening_hours_schedule,
                day_date=day.day_date,
                start_hour=act.start_hour,
                end_hour=end_hour,
                source_evidence_id=eff.opening_hours_source_id,
                reservation_required=eff.reservation_required,
                opens_hour_fallback=eff.opens_hour,
                closes_hour_fallback=eff.closes_hour,
            )
            if oh_eval.status is OpeningHoursStatus.CLOSED:
                findings.append(
                    ValidationFinding(
                        code="PLACE_CLOSED",
                        severity=ValidationSeverity.ERROR,
                        message=f"Day {day.day_index} '{evidence.name}': {oh_eval.reason}",
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )
            elif oh_eval.status is OpeningHoursStatus.UNKNOWN:
                findings.append(
                    ValidationFinding(
                        code="UNKNOWN_OPENING_HOURS",
                        severity=(ValidationSeverity.ERROR if (draft.optimization_source_fingerprint is not None
                                                                or draft.optimization_required_validation)
                                  else ValidationSeverity.WARNING),
                        message=f"Day {day.day_index} '{evidence.name}': {oh_eval.reason}",
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )

            # B07: Collect effective CostEstimate (never treat None/unknown as $0)
            collected_costs.append(eff.cost)
            if eff.cost.kind is CostKind.UNKNOWN:
                findings.append(
                    ValidationFinding(
                        code="UNKNOWN_PRICE",
                        severity=ValidationSeverity.WARNING,
                        message=f"Price per person for '{evidence.name}' is unknown.",
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )
            elif eff.price_verification_level is VerificationLevel.SOURCE_CITED:
                findings.append(
                    ValidationFinding(
                        code="FACT_NOT_SEMANTICALLY_VERIFIED",
                        severity=ValidationSeverity.WARNING,
                        message=(
                            f"Price for '{evidence.name}' is cited but not semantically "
                            "verified for strict budget enforcement."
                        ),
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )

            if "price" in eff.unresolved_conflict_types:
                findings.append(
                    ValidationFinding(
                        code="CONFLICTING_FACT_EVIDENCE",
                        severity=ValidationSeverity.WARNING,
                        message=(
                            f"Day {day.day_index} '{evidence.name}' has unresolved "
                            "conflicting 'price' evidence across sources."
                        ),
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )

            if evidence.latitude is not None and evidence.longitude is not None:
                day_coords.append((evidence.latitude, evidence.longitude))
            else:
                day_coords.append(None)

            # Per-activity hard constraints (using EffectiveActivityFacts!)
            _check_activity_hard_constraints(
                constraints=brief.hard_constraints,
                day_index=day.day_index,
                day_date=day.day_date,
                start_hour=act.start_hour,
                end_hour=end_hour,
                duration_is_known=duration_is_known,
                evidence=evidence,
                effective_dietary_tags=eff.dietary_tags,
                findings=findings,
                constraint_violated=constraint_violated,
                constraint_insufficient=constraint_insufficient,
            )

            if evidence_store is not None:
                _check_activity_fact_conflicts(
                    constraints=brief.hard_constraints,
                    day_index=day.day_index,
                    evidence=evidence,
                    unresolved_conflict_types=eff.unresolved_conflict_types,
                    findings=findings,
                    constraint_insufficient=constraint_insufficient,
                )

        # B05-B06 + FIX-02 + FIX-04: Planned transportation legs, ground transport cost,
        # travel time feasibility, and walking lower-bound accumulation
        for commitment in day_commitments:
            if commitment.start_hour is None or commitment.duration_min is None or commitment.duration_min <= 0:
                findings.append(ValidationFinding(
                    code="PROTECTED_TIME_INCOMPLETE", severity=ValidationSeverity.ERROR,
                    message="Protected activity lacks a fixed start time or duration.",
                    day_index=day.day_index, place_id=commitment.item_id,
                ))
                continue
            start = commitment.start_hour
            end = start + commitment.duration_min / 60.0
            if not (0 <= start < 24) or end > 24:
                findings.append(ValidationFinding(
                    code="PROTECTED_TIME_INVALID", severity=ValidationSeverity.ERROR,
                    message="Protected activity has an invalid time interval.",
                    day_index=day.day_index, place_id=commitment.item_id,
                ))
            activity_windows.append((commitment.item_id, start, end))
            _check_protected_hard_constraints(
                commitment=commitment, start_hour=start, end_hour=end,
                constraints=brief.hard_constraints, day_index=day.day_index,
                findings=findings, violated=constraint_violated,
                insufficient=constraint_insufficient,
            )
            if (commitment.price_per_person is not None and isfinite(commitment.price_per_person)
                    and commitment.price_per_person >= 0 and commitment.price_source == "verified"
                    and commitment.currency == brief.currency):
                collected_costs.append(CostEstimate(
                    kind=CostKind.EXACT, scope=CostScope.ACTIVITY,
                    currency=brief.currency, unit=PricingUnit.PER_PERSON,
                    min_amount=commitment.price_per_person,
                    max_amount=commitment.price_per_person,
                    reliable_lower_bound=True, reliable_upper_bound=True,
                ))
            else:
                collected_costs.append(CostEstimate(
                    kind=CostKind.UNKNOWN, scope=CostScope.ACTIVITY,
                    currency=brief.currency, unit=PricingUnit.PER_PERSON,
                ))
                findings.append(ValidationFinding(
                    code="PROTECTED_COST_UNKNOWN", severity=ValidationSeverity.WARNING,
                    message="Protected activity cost is unknown or not reliably verified.",
                    day_index=day.day_index, place_id=commitment.item_id,
                ))
        activity_windows.sort(key=lambda row: (row[1], row[0]))
        for previous, following in zip(activity_windows, activity_windows[1:]):
            if following[1] < previous[2] - 1e-6:
                findings.append(ValidationFinding(
                    code="PROTECTED_SCHEDULE_OVERLAP" if (previous[0] in seen_commitment_ids or following[0] in seen_commitment_ids) else "SCHEDULE_OVERLAP",
                    severity=ValidationSeverity.ERROR,
                    message="A protected activity overlaps another scheduled activity.",
                    day_index=day.day_index, place_id=following[0],
                ))

        leg_by_pair: dict[tuple[str, str], PlannedLeg] = {
            (leg.origin_place_id, leg.destination_place_id): leg
            for leg in day.planned_legs
        }
        known_walk_lower_bound_m = 0.0
        has_any_walk_lower_bound = False
        all_legs_walk_known = True

        for idx in range(len(activity_windows) - 1):
            orig_id, _, orig_end = activity_windows[idx]
            dest_id, dest_start, _ = activity_windows[idx + 1]
            leg = leg_by_pair.get((orig_id, dest_id))
            involves_protected = orig_id in seen_commitment_ids or dest_id in seen_commitment_ids
            if involves_protected and leg is None:
                matching = [r for r in routes.values()
                            if r.origin_place_id == orig_id and r.destination_place_id == dest_id
                            and route_evidence_applies(r, day_date=day.day_date, departure_hour=orig_end)]
                if matching:
                    chosen = min(matching, key=lambda r: (r.estimated_duration_sec, r.route_evidence_id))
                    leg = PlannedLeg(orig_id, dest_id, chosen.mode, chosen.route_evidence_id)

            # FIX-02: Every consecutive activity pair contributes its ground transport cost
            # (free for explicit walk/bicycle, explicit estimated_cost if provided, or UNKNOWN!)
            if leg is None:
                collected_costs.append(ground_transport_cost_for_leg(None, trip_currency=brief.currency))
                if involves_protected or draft.optimization_source_fingerprint is not None or draft.optimization_required_validation:
                    findings.append(ValidationFinding(
                        code="PROTECTED_ROUTE_UNVERIFIED" if involves_protected else "ROUTE_EVIDENCE_MISSING",
                        severity=ValidationSeverity.ERROR,
                        message="Travel between adjacent activities lacks directional route evidence.",
                        day_index=day.day_index, place_id=dest_id,
                    ))
                if day.planned_legs:
                    findings.append(
                        ValidationFinding(
                            code="ROUTE_EVIDENCE_MISSING",
                            severity=ValidationSeverity.WARNING,
                            message=(
                                f"Day {day.day_index} leg {orig_id}->{dest_id} has no "
                                "planned transport or route evidence."
                            ),
                            day_index=day.day_index,
                        )
                    )
                # FIX-04: Unspecified transport mode != walking; do NOT erase known lower bounds
                # from other legs, just mark that not all legs have known walking distance!
                all_legs_walk_known = False
                continue

            route = routes.get(leg.route_evidence_id or "")
            if (
                route is None
                or route.origin_place_id != orig_id
                or route.destination_place_id != dest_id
                or route.mode is not leg.mode
                or route.status is not EvidenceStatus.SUPPORTED
                or not route_evidence_applies(route, day_date=day.day_date, departure_hour=orig_end)
            ):
                # A manually chosen walking/bicycle mode has no fare. Protected
                # and optimized transitions require verified directional evidence.
                cost_leg = None if (involves_protected or draft.optimization_source_fingerprint is not None
                                    or draft.optimization_required_validation) else leg
                collected_costs.append(ground_transport_cost_for_leg(cost_leg, trip_currency=brief.currency))
                findings.append(
                    ValidationFinding(
                        code="ROUTE_EVIDENCE_MISSING",
                        severity=ValidationSeverity.ERROR if involves_protected or draft.optimization_source_fingerprint is not None or draft.optimization_required_validation else ValidationSeverity.WARNING,
                        message=(
                            f"Day {day.day_index} leg {orig_id}->{dest_id} ({leg.mode.value}) "
                            "is missing verified directional route evidence."
                        ),
                        day_index=day.day_index,
                    )
                )
                # FIX-04: Haversine lower bound applies ONLY to explicitly chosen WALK legs!
                if leg.mode is TransportMode.WALK:
                    orig_ev = verified_places.get(orig_id)
                    dest_ev = verified_places.get(dest_id)
                    if (
                        orig_ev is not None
                        and dest_ev is not None
                        and orig_ev.latitude is not None
                        and orig_ev.longitude is not None
                        and dest_ev.latitude is not None
                        and dest_ev.longitude is not None
                    ):
                        known_walk_lower_bound_m += (
                            _haversine_km(
                                orig_ev.latitude,
                                orig_ev.longitude,
                                dest_ev.latitude,
                                dest_ev.longitude,
                            )
                            * 1000.0
                        )
                        has_any_walk_lower_bound = True
                    all_legs_walk_known = False
                elif leg.mode is TransportMode.DRIVE:
                    # Driving leg contributes 0 inter-activity road walking distance
                    pass
                else:
                    all_legs_walk_known = False
                continue

            collected_costs.append(ground_transport_cost_for_leg(leg, trip_currency=brief.currency))
            if route.mode is TransportMode.APPROXIMATED_TRANSIT:
                findings.append(
                    ValidationFinding(
                        code="APPROXIMATED_TRANSIT_LIMITATION",
                        severity=ValidationSeverity.WARNING,
                        message=(
                            f"Day {day.day_index} leg {orig_id}->{dest_id} uses "
                            "approximated OSM transit (not live schedule-verified)."
                        ),
                        day_index=day.day_index,
                    )
                )

            buffer_min = effective_route_buffer(leg, buffers)
            available_min = (dest_start - orig_end) * 60.0
            required_min = (route.estimated_duration_sec / 60.0) + max(0, buffer_min)
            if available_min < required_min - 1e-3:
                deficit_min = round(required_min - available_min, 1)
                findings.append(
                    ValidationFinding(
                        code="INSUFFICIENT_TRAVEL_TIME",
                        severity=ValidationSeverity.ERROR,
                        message=(
                            f"Day {day.day_index} leg {orig_id}->{dest_id} ({leg.mode.value}) "
                            f"needs ~{required_min:.1f} min (route {route.estimated_duration_sec / 60.0:.1f} min "
                            f"+ {buffer_min} min buffer), but only {available_min:.1f} min available "
                            f"(short by {deficit_min:.1f} min)."
                        ),
                        day_index=day.day_index,
                        place_id=dest_id,
                    )
                )

            # FIX-04: Accumulate ONLY genuine walking distance lower bounds (never driving distance!)
            if route.walking_distance_m is not None:
                known_walk_lower_bound_m += route.walking_distance_m
                has_any_walk_lower_bound = True
            elif route.mode is TransportMode.DRIVE:
                # Driving leg contributes 0 inter-activity road walking distance
                pass
            else:
                all_legs_walk_known = False

        haversine_km = _estimate_day_walk_km(day_coords)
        known_walk_lb_km = (
            round(known_walk_lower_bound_m / 1000.0, 2)
            if has_any_walk_lower_bound
            else None
        )
        walk_km_by_day[day.day_index] = (
            known_walk_lb_km if known_walk_lb_km is not None else haversine_km
        )
        _check_day_walk_constraints(
            constraints=brief.hard_constraints,
            day_index=day.day_index,
            known_walk_lower_bound_km=known_walk_lb_km,
            all_legs_walk_known=all_legs_walk_known and bool(day.planned_legs),
            findings=findings,
            constraint_violated=constraint_violated,
            constraint_insufficient=constraint_insufficient,
        )

    # Whole-trip date coverage check
    if planned_dates and seen_day_dates != planned_date_set:
        missing_dates = sorted(planned_date_set - seen_day_dates)
        if missing_dates:
            findings.append(
                ValidationFinding(
                    code="INCOMPLETE_DAY_COVERAGE",
                    severity=ValidationSeverity.ERROR,
                    message=(
                        "Draft itinerary does not cover all trip dates; missing: "
                        + ", ".join(d.isoformat() for d in missing_dates)
                    ),
                )
            )

    # B07: Interval-based hard budget evaluation
    cost_agg = aggregate_cost_intervals(collected_costs, trip_currency=brief.currency)
    _check_trip_budget_constraints(
        constraints=brief.hard_constraints,
        cost_agg=cost_agg,
        findings=findings,
        constraint_violated=constraint_violated,
        constraint_insufficient=constraint_insufficient,
    )

    # Build explicit tri-state evaluation for every applicable hard constraint
    evaluations: list[ConstraintEvaluation] = []
    for hc in brief.hard_constraints:
        v_reasons = constraint_violated[hc.constraint_id]
        u_reasons = constraint_insufficient[hc.constraint_id]
        if v_reasons:
            evaluations.append(
                ConstraintEvaluation(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    status=ConstraintEvaluationStatus.VIOLATED,
                    reason="; ".join(v_reasons),
                )
            )
        elif u_reasons:
            evaluations.append(
                ConstraintEvaluation(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    status=ConstraintEvaluationStatus.INSUFFICIENT_DATA,
                    reason="; ".join(u_reasons),
                )
            )
        else:
            evaluations.append(
                ConstraintEvaluation(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    status=ConstraintEvaluationStatus.SATISFIED,
                    reason="Verified against all scheduled activities.",
                )
            )

    has_errors = any(f.severity is ValidationSeverity.ERROR for f in findings)
    has_unverified_hard = any(
        e.status is ConstraintEvaluationStatus.INSUFFICIENT_DATA for e in evaluations
    )
    return ValidationReport(
        is_valid=(not has_errors and not has_unverified_hard),
        findings=tuple(findings),
        constraint_evaluations=tuple(evaluations),
        checked_activity_count=checked_activities,
        known_cost_per_person=cost_agg.lower_bound,
        unknown_price_count=cost_agg.unknown_count,
        estimated_walk_km_by_day=walk_km_by_day,
    )


def _check_protected_hard_constraints(
    *, commitment, start_hour: float, end_hour: float,
    constraints: tuple[HardConstraintSpec, ...], day_index: int,
    findings: list[ValidationFinding], violated: dict[str, list[str]],
    insufficient: dict[str, list[str]],
) -> None:
    """Check the existing Plan anchor against the same applicable hard facts."""
    for hc in constraints:
        cid = hc.constraint_id
        reason = None
        unknown = False
        if hc.kind == "time_window":
            earliest = hc.params.get("earliest_hour")
            latest = hc.params.get("latest_hour")
            if (earliest is not None and start_hour < float(earliest) - 1e-6) or (
                latest is not None and end_hour > float(latest) + 1e-6
            ):
                reason = "Protected activity conflicts with a required time window."
        elif hc.kind == "date_range":
            first = _parse_date(hc.params.get("start"))
            last = _parse_date(hc.params.get("end"))
            if (first and commitment.day_date < first) or (last and commitment.day_date > last):
                reason = "Protected activity conflicts with a required date range."
        elif hc.kind == "avoid_tag":
            avoided = {str(t).casefold() for t in hc.params.get("tags", ())}
            if avoided & {t.casefold() for t in commitment.tags}:
                reason = "Protected activity conflicts with a required avoidance tag."
            elif commitment.price_source != "verified":
                unknown = True
        elif hc.kind == "dietary" and commitment.is_meal:
            required = {str(t).casefold() for t in hc.params.get("required_tags", ())}
            if required and commitment.price_source == "verified":
                if not required <= {t.casefold() for t in commitment.dietary_tags}:
                    reason = "Protected meal does not satisfy a required dietary tag."
            elif required:
                unknown = True
        if reason:
            violated[cid].append(reason)
            findings.append(ValidationFinding(
                code="PROTECTED_HARD_CONSTRAINT", severity=ValidationSeverity.ERROR,
                message=reason, day_index=day_index, place_id=commitment.item_id,
            ))
        elif unknown:
            insufficient[cid].append("Protected activity attributes are not verified.")
            findings.append(ValidationFinding(
                code="PROTECTED_HARD_CONSTRAINT_UNVERIFIED", severity=ValidationSeverity.ERROR,
                message="Protected activity attributes are insufficient for a required constraint.",
                day_index=day_index, place_id=commitment.item_id,
            ))


def _check_activity_hard_constraints(
    *,
    constraints: tuple[HardConstraintSpec, ...],
    day_index: int,
    day_date: date,
    start_hour: float,
    end_hour: float,
    duration_is_known: bool,
    evidence: PlaceEvidence,
    effective_dietary_tags: tuple[str, ...],
    findings: list[ValidationFinding],
    constraint_violated: dict[str, list[str]],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    evidence_tags = {t.casefold() for t in evidence.tags}
    evidence_diet = {t.casefold() for t in effective_dietary_tags}

    for constraint in constraints:
        params = constraint.params
        kind = constraint.kind
        cid = constraint.constraint_id

        if kind == "time_window":
            earliest = params.get("earliest_hour")
            latest = params.get("latest_hour")
            if earliest is not None and start_hour < float(earliest) - 1e-6:
                msg = (
                    f"Day {day_index} '{evidence.name}' at {start_hour:.2f} "
                    f"violates a required time window ({constraint.safe_summary})."
                )
                findings.append(
                    ValidationFinding(
                        code="HARD_CONSTRAINT_TIME_WINDOW",
                        severity=ValidationSeverity.ERROR,
                        message=msg,
                        day_index=day_index,
                        place_id=evidence.place_id,
                    )
                )
                constraint_violated[cid].append(msg)
            if latest is not None:
                if start_hour >= float(latest) - 1e-6 or (
                    duration_is_known and end_hour > float(latest) + 1e-6
                ):
                    msg = (
                        f"Day {day_index} '{evidence.name}' ending at {end_hour:.2f} "
                        f"violates a required time window ({constraint.safe_summary})."
                    )
                    findings.append(
                        ValidationFinding(
                            code="HARD_CONSTRAINT_TIME_WINDOW",
                            severity=ValidationSeverity.ERROR,
                            message=msg,
                            day_index=day_index,
                            place_id=evidence.place_id,
                        )
                    )
                    constraint_violated[cid].append(msg)
                elif not duration_is_known:
                    msg = (
                        f"Day {day_index} '{evidence.name}' has unknown duration, so "
                        f"required latest-hour window ({float(latest):.2f}) cannot be verified."
                    )
                    findings.append(
                        ValidationFinding(
                            code="HARD_CONSTRAINT_UNVERIFIED_TIME_WINDOW",
                            severity=ValidationSeverity.ERROR,
                            message=msg,
                            day_index=day_index,
                            place_id=evidence.place_id,
                        )
                    )
                    constraint_insufficient[cid].append(msg)

        elif kind == "date_range":
            start_raw = params.get("start")
            end_raw = params.get("end")
            start_d = _parse_date(start_raw)
            end_d = _parse_date(end_raw)
            if (start_d is not None and day_date < start_d) or (
                end_d is not None and day_date > end_d
            ):
                msg = (
                    f"Day {day_index} ({day_date.isoformat()}) violates a "
                    f"required availability window ({constraint.safe_summary})."
                )
                findings.append(
                    ValidationFinding(
                        code="HARD_CONSTRAINT_DATE_RANGE",
                        severity=ValidationSeverity.ERROR,
                        message=msg,
                        day_index=day_index,
                    )
                )
                constraint_violated[cid].append(msg)

        elif kind == "avoid_tag":
            avoided = {str(t).casefold() for t in params.get("tags", ())}
            if avoided & evidence_tags:
                msg = (
                    f"Day {day_index} '{evidence.name}' violates a required "
                    f"avoidance constraint ({constraint.safe_summary})."
                )
                findings.append(
                    ValidationFinding(
                        code="HARD_CONSTRAINT_AVOID_TAG",
                        severity=ValidationSeverity.ERROR,
                        message=msg,
                        day_index=day_index,
                        place_id=evidence.place_id,
                    )
                )
                constraint_violated[cid].append(msg)

        elif kind == "dietary" and evidence.is_meal_venue:
            required_diet = {
                str(t).casefold() for t in params.get("required_tags", ())
            }
            if not required_diet:
                continue
            if not evidence_diet:
                msg = (
                    f"Day {day_index} meal venue '{evidence.name}' has unknown dietary "
                    f"attributes; required dietary constraint cannot be verified."
                )
                findings.append(
                    ValidationFinding(
                        code="HARD_CONSTRAINT_UNVERIFIED_DIETARY",
                        severity=ValidationSeverity.ERROR,
                        message=msg,
                        day_index=day_index,
                        place_id=evidence.place_id,
                    )
                )
                constraint_insufficient[cid].append(msg)
            elif not required_diet.issubset(evidence_diet):
                msg = (
                    f"Day {day_index} meal venue '{evidence.name}' does not meet "
                    f"a required dietary need ({constraint.safe_summary})."
                )
                findings.append(
                    ValidationFinding(
                        code="HARD_CONSTRAINT_DIETARY",
                        severity=ValidationSeverity.ERROR,
                        message=msg,
                        day_index=day_index,
                        place_id=evidence.place_id,
                    )
                )
                constraint_violated[cid].append(msg)


def _check_day_walk_constraints(
    *,
    constraints: tuple[HardConstraintSpec, ...],
    day_index: int,
    known_walk_lower_bound_km: float | None,
    all_legs_walk_known: bool,
    findings: list[ValidationFinding],
    constraint_violated: dict[str, list[str]],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    """Evaluate strict daily walking limits (FIX-04 conservative semantics).

    - Unspecified transport mode is NOT assumed to be walking.
    - ``known_walk_lower_bound_km`` sums ONLY verified walking legs (and
      Haversine lower bounds for explicitly chosen ``TransportMode.WALK`` legs
      lacking route evidence); unknown legs never erase known lower bounds.
    - If ``known_walk_lower_bound_km > limit`` -> ``VIOLATED``.
    - Otherwise -> ``INSUFFICIENT_DATA`` (whole-day walking includes in-venue
      walking and/or unplanned legs).
    """
    for constraint in constraints:
        if constraint.kind != "walk_limit":
            continue
        limit = constraint.params.get("max_km_per_day")
        if limit is None:
            continue
        cid = constraint.constraint_id
        limit_f = float(limit)

        if known_walk_lower_bound_km is not None and known_walk_lower_bound_km > limit_f + 1e-6:
            msg = (
                f"Day {day_index} known walking lower bound "
                f"({known_walk_lower_bound_km:.2f} km) exceeds required walking limit "
                f"({constraint.safe_summary})."
            )
            findings.append(
                ValidationFinding(
                    code="HARD_CONSTRAINT_WALK_LIMIT",
                    severity=ValidationSeverity.ERROR,
                    message=msg,
                    day_index=day_index,
                )
            )
            constraint_violated[cid].append(msg)
            continue

        if known_walk_lower_bound_km is not None and all_legs_walk_known:
            msg = (
                f"Day {day_index} inter-activity walking distance ({known_walk_lower_bound_km:.2f} km) "
                "is within limit, but whole-day walking limit also includes in-venue walking "
                "which is unverified."
            )
        else:
            msg = (
                f"Day {day_index} whole-day walking distance cannot be verified against the "
                "required walking limit (unplanned transport modes, missing walking route "
                "evidence, or unverified in-venue walking)."
            )
        findings.append(
            ValidationFinding(
                code="HARD_CONSTRAINT_UNVERIFIED_WALK_LIMIT",
                severity=ValidationSeverity.ERROR,
                message=msg,
                day_index=day_index,
            )
        )
        constraint_insufficient[cid].append(msg)


def _check_trip_budget_constraints(
    *,
    constraints: tuple[HardConstraintSpec, ...],
    cost_agg: Any,
    findings: list[ValidationFinding],
    constraint_violated: dict[str, list[str]],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    for constraint in constraints:
        if constraint.kind != "budget_ceiling":
            continue
        if constraint.params.get("currency_unverified"):
            msg = "A required budget uses a currency without verified conversion."
            constraint_insufficient[constraint.constraint_id].append(msg)
            findings.append(ValidationFinding(code="CURRENCY_CONVERSION_MISSING",
                severity=ValidationSeverity.ERROR, message=msg))
            continue
        ceiling = constraint.params.get("max_total_per_person")
        if ceiling is None:
            continue
        cid = constraint.constraint_id
        status, msg = evaluate_interval_budget_ceiling(cost_agg, ceiling=float(ceiling))
        if status is ConstraintEvaluationStatus.VIOLATED:
            findings.append(
                ValidationFinding(
                    code="HARD_CONSTRAINT_BUDGET_CEILING",
                    severity=ValidationSeverity.ERROR,
                    message=msg,
                )
            )
            constraint_violated[cid].append(msg)
        elif status is ConstraintEvaluationStatus.INSUFFICIENT_DATA:
            code = (
                "CURRENCY_CONVERSION_MISSING"
                if cost_agg.unconvertible_currencies
                else "HARD_CONSTRAINT_UNVERIFIED_BUDGET"
            )
            findings.append(
                ValidationFinding(
                    code=code,
                    severity=ValidationSeverity.ERROR,
                    message=msg,
                )
            )
            constraint_insufficient[cid].append(msg)


def _check_activity_fact_conflicts(
    *,
    constraints: tuple[HardConstraintSpec, ...],
    day_index: int,
    evidence: PlaceEvidence,
    unresolved_conflict_types: tuple[str, ...],
    findings: list[ValidationFinding],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    """Ensure unresolved fact-level conflicts prevent affected hard constraints from passing."""
    fact_to_constraint_kinds: dict[str, tuple[str, ...]] = {
        "price": ("budget_ceiling",),
        "dietary": ("dietary",),
        "opening_hours": ("time_window",),
    }
    for fact_type in unresolved_conflict_types:
        affected_kinds = fact_to_constraint_kinds.get(fact_type, ())
        if not affected_kinds:
            continue
        msg = (
            f"Day {day_index} '{evidence.name}' has unresolved conflicting "
            f"'{fact_type}' evidence across sources."
        )
        for hc in constraints:
            if hc.kind in affected_kinds:
                constraint_insufficient[hc.constraint_id].append(msg)


def _estimate_day_walk_km(coords: list[tuple[float, float] | None]) -> float | None:
    if len(coords) <= 1:
        return 0.0
    if any(c is None for c in coords):
        return None
    total = 0.0
    for idx in range(len(coords) - 1):
        c1 = coords[idx]
        c2 = coords[idx + 1]
        assert c1 is not None and c2 is not None
        total += _haversine_km(c1[0], c1[1], c2[0], c2[1])
    return round(total, 2)


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    dlat = radians(lat2 - lat1)
    dlng = radians(lng2 - lng1)
    a = (
        sin(dlat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlng / 2) ** 2
    )
    return 2 * r * asin(sqrt(a))


def _parse_date(raw: object) -> date | None:
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return date.fromisoformat(raw.strip())
        except ValueError:
            return None
    return None
