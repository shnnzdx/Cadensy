"""Independent deterministic validator for Planner Agent candidate drafts.

Design invariants:
- Pure deterministic logic: zero LLM calls, zero DB writes, zero network I/O.
- Runs OUTSIDE model discretion: the Planner Harness always runs this validator
  independently before accepting a ``completed`` outcome.
- Tri-state hard constraint semantics: every applicable hard constraint is
  explicitly evaluated as ``satisfied``, ``violated``, or ``insufficient_data``.
  Unknown facts (unknown prices, missing coordinates, missing duration when a
  latest-hour window applies, missing dietary tags on meal venues) NEVER cause
  an applicable hard constraint to be reported as ``satisfied``.
- Non-critical missing fields (e.g. unknown price when no budget ceiling
  constraint applies, or unknown opening hours) emit warnings without
  unnecessarily blocking completion.
- All findings are anonymized and never expose member identity or private text.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from math import asin, cos, radians, sin, sqrt
from typing import TYPE_CHECKING

from .contracts import (
    ConstraintEvaluation,
    ConstraintEvaluationStatus,
    DraftItinerary,
    HardConstraintSpec,
    PlaceEvidence,
    TripPlanningBrief,
    ValidationFinding,
    ValidationReport,
    ValidationSeverity,
)

if TYPE_CHECKING:
    from .evidence import EvidenceStore

DEFAULT_ASSUMED_DURATION_MIN = 90


def validate_draft_itinerary(
    *,
    brief: TripPlanningBrief,
    draft: DraftItinerary | None,
    verified_places: Mapping[str, PlaceEvidence],
    evidence_store: EvidenceStore | None = None,
) -> ValidationReport:
    """Validate a candidate DraftItinerary against trip facts and verified places."""
    findings: list[ValidationFinding] = []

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

    planned_dates = brief.planned_dates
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

    total_known_cost = 0.0
    unknown_price_count = 0
    checked_activities = 0
    walk_km_by_day: dict[int, float | None] = {}

    # Per-constraint tri-state trackers:
    # violated takes precedence over insufficient_data, which takes precedence over satisfied.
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

        if not day.activities:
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
        prev_end: float | None = None
        day_coords: list[tuple[float, float] | None] = []

        for act in sorted_activities:
            checked_activities += 1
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
                # Unverified places leave all hard constraints unverified on this activity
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

            # Opening hours check (unknown hours produce a warning, never silent pass)
            if evidence.opens_hour is None or evidence.closes_hour is None:
                findings.append(
                    ValidationFinding(
                        code="UNKNOWN_OPENING_HOURS",
                        severity=ValidationSeverity.WARNING,
                        message=f"Opening hours for '{evidence.name}' are unknown.",
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )
            else:
                if act.start_hour < evidence.opens_hour - 1e-6:
                    findings.append(
                        ValidationFinding(
                            code="BEFORE_OPENING_HOURS",
                            severity=ValidationSeverity.ERROR,
                            message=(
                                f"'{evidence.name}' starts at {act.start_hour:.2f}, "
                                f"before it opens at {evidence.opens_hour:.2f}."
                            ),
                            day_index=day.day_index,
                            place_id=act.place_id,
                        )
                    )
                if end_hour > evidence.closes_hour + 1e-6:
                    findings.append(
                        ValidationFinding(
                            code="AFTER_CLOSING_HOURS",
                            severity=ValidationSeverity.ERROR,
                            message=(
                                f"'{evidence.name}' ends at {end_hour:.2f}, "
                                f"after it closes at {evidence.closes_hour:.2f}."
                            ),
                            day_index=day.day_index,
                            place_id=act.place_id,
                        )
                    )

            # Cost accumulation (never treat None as $0)
            if evidence.price_per_person is None:
                unknown_price_count += 1
                findings.append(
                    ValidationFinding(
                        code="UNKNOWN_PRICE",
                        severity=ValidationSeverity.WARNING,
                        message=f"Price per person for '{evidence.name}' is unknown.",
                        day_index=day.day_index,
                        place_id=act.place_id,
                    )
                )
            else:
                total_known_cost += float(evidence.price_per_person)

            if evidence.latitude is not None and evidence.longitude is not None:
                day_coords.append((evidence.latitude, evidence.longitude))
            else:
                day_coords.append(None)

            # Per-activity hard constraints
            _check_activity_hard_constraints(
                constraints=brief.hard_constraints,
                day_index=day.day_index,
                day_date=day.day_date,
                start_hour=act.start_hour,
                end_hour=end_hour,
                duration_is_known=duration_is_known,
                evidence=evidence,
                findings=findings,
                constraint_violated=constraint_violated,
                constraint_insufficient=constraint_insufficient,
            )

            # Fact-level unresolved conflicts affecting this activity (PA-02A)
            if evidence_store is not None:
                _check_activity_fact_conflicts(
                    constraints=brief.hard_constraints,
                    day_index=day.day_index,
                    evidence=evidence,
                    evidence_store=evidence_store,
                    findings=findings,
                    constraint_insufficient=constraint_insufficient,
                )

        day_walk_km = _estimate_day_walk_km(day_coords)
        walk_km_by_day[day.day_index] = day_walk_km
        _check_day_walk_constraints(
            constraints=brief.hard_constraints,
            day_index=day.day_index,
            day_walk_km=day_walk_km,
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

    # Whole-trip budget ceiling hard constraints
    _check_trip_budget_constraints(
        constraints=brief.hard_constraints,
        known_total=total_known_cost,
        unknown_price_count=unknown_price_count,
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
        known_cost_per_person=round(total_known_cost, 2),
        unknown_price_count=unknown_price_count,
        estimated_walk_km_by_day=walk_km_by_day,
    )


def _check_activity_hard_constraints(
    *,
    constraints: tuple[HardConstraintSpec, ...],
    day_index: int,
    day_date: date,
    start_hour: float,
    end_hour: float,
    duration_is_known: bool,
    evidence: PlaceEvidence,
    findings: list[ValidationFinding],
    constraint_violated: dict[str, list[str]],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    evidence_tags = {t.casefold() for t in evidence.tags}
    evidence_diet = {t.casefold() for t in evidence.dietary_tags}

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
                # Unknown dietary metadata: cannot be declared satisfied!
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
    day_walk_km: float | None,
    findings: list[ValidationFinding],
    constraint_violated: dict[str, list[str]],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    """Evaluate strict walking limits using Haversine as a lower-bound estimate only.

    Straight-line Haversine distance can prove a violation when it already
    exceeds the limit (real pedestrian distance >= straight-line distance), but
    it CANNOT prove that real walking distance satisfies the limit without
    actual pedestrian route evidence (deferred to PA-02).
    """
    for constraint in constraints:
        if constraint.kind != "walk_limit":
            continue
        limit = constraint.params.get("max_km_per_day")
        if limit is None:
            continue
        cid = constraint.constraint_id
        if day_walk_km is None:
            msg = (
                f"Day {day_index} walking distance cannot be verified against the "
                "required walking limit because place coordinates are missing."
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
        elif day_walk_km > float(limit) + 1e-6:
            msg = (
                f"Day {day_index} straight-line geographic distance ({day_walk_km:.2f} km) "
                f"already exceeds a required walking limit ({constraint.safe_summary})."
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
        else:
            msg = (
                f"Day {day_index} straight-line geographic estimate ({day_walk_km:.2f} km) "
                "cannot prove real pedestrian walking distance satisfies the required "
                "walking limit without route evidence."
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
    known_total: float,
    unknown_price_count: int,
    findings: list[ValidationFinding],
    constraint_violated: dict[str, list[str]],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    for constraint in constraints:
        if constraint.kind != "budget_ceiling":
            continue
        ceiling = constraint.params.get("max_total_per_person")
        if ceiling is None:
            continue
        cid = constraint.constraint_id
        if known_total > float(ceiling) + 1e-6:
            msg = (
                f"Known itinerary cost ({known_total:.2f} per person) exceeds "
                f"a required budget ceiling ({constraint.safe_summary})."
            )
            findings.append(
                ValidationFinding(
                    code="HARD_CONSTRAINT_BUDGET_CEILING",
                    severity=ValidationSeverity.ERROR,
                    message=msg,
                )
            )
            constraint_violated[cid].append(msg)
        elif unknown_price_count > 0:
            msg = (
                f"Required budget ceiling cannot be verified because "
                f"{unknown_price_count} scheduled activities have unknown prices."
            )
            findings.append(
                ValidationFinding(
                    code="HARD_CONSTRAINT_UNVERIFIED_BUDGET",
                    severity=ValidationSeverity.ERROR,
                    message=msg,
                )
            )
            constraint_insufficient[cid].append(msg)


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


def _check_activity_fact_conflicts(
    *,
    constraints: tuple[HardConstraintSpec, ...],
    day_index: int,
    evidence: PlaceEvidence,
    evidence_store: EvidenceStore,
    findings: list[ValidationFinding],
    constraint_insufficient: dict[str, list[str]],
) -> None:
    """Ensure unresolved fact-level conflicts prevent affected hard constraints from passing."""
    fact_to_constraint_kinds: dict[str, tuple[str, ...]] = {
        "price": ("budget_ceiling",),
        "dietary": ("dietary",),
        "opening_hours": ("time_window",),
    }
    for fact_type, affected_kinds in fact_to_constraint_kinds.items():
        conflicts = evidence_store.conflicting_facts_for(
            subject_place_id=evidence.place_id, fact_type=fact_type
        )
        if not conflicts:
            continue
        msg = (
            f"Day {day_index} '{evidence.name}' has unresolved conflicting "
            f"'{fact_type}' evidence across sources."
        )
        findings.append(
            ValidationFinding(
                code="CONFLICTING_FACT_EVIDENCE",
                severity=ValidationSeverity.WARNING,
                message=msg,
                day_index=day_index,
                place_id=evidence.place_id,
            )
        )
        for hc in constraints:
            if hc.kind in affected_kinds:
                constraint_insufficient[hc.constraint_id].append(msg)
