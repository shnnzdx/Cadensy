"""TravelPlanner-inspired Independent Business & Grounding Graders (PA-02D D02 / FIX-03 / FIX-04).

Separates three independent evaluation dimensions:
1. Feasibility (commonsense physical/temporal/entity/transport/opening-hours validity)
2. Task Fulfillment (explicitly requested meals, dates, activity tags, min activities)
3. Quality (optional preferences such as activity diversity)

Plus:
- Independent Hard Constraint Graders (unrecognized constraints -> ``insufficient_data``,
  never silently skipped; unknown transport costs -> ``None``, never ``0.0``)
- Independent Oracle Fact Matching (``grade_grounding``: verifies actual value, currency,
  unit, audience, date/days, and observed ``raw_sources`` provenance — never trusting
  Agent self-declared ``supported`` status alone).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.agents.planner_agent.contracts import (
    DraftItinerary,
    ExecutionTerminationReason,
    OpeningHoursStatus,
    PlannerOutcomeStatus,
    PlannerRunResult,
    TripPlanningBrief,
)
from app.agents.planner_agent.opening_hours import evaluate_opening_hours

from .contracts import (
    CommonsenseCheckResult,
    GroundingGradeResult,
    HardConstraintGradeResult,
    HiddenOracle,
    IndependentGradeReport,
    OracleRequiredFact,
    OracleRouteFact,
    PlannerEvalCase,
)

PLANNER_GRADER_VERSION = "pa02d_correction_v4"


def _find_oracle_route(
    oracle: HiddenOracle, origin_id: str, dest_id: str, mode: str
) -> OracleRouteFact | None:
    for r in oracle.routes:
        if (
            r.origin_place_id == origin_id
            and r.destination_place_id == dest_id
            and r.mode == mode
        ):
            return r
    return None


def grade_commonsense(
    *,
    draft: DraftItinerary | None,
    brief: TripPlanningBrief,
    oracle: HiddenOracle,
) -> tuple[CommonsenseCheckResult, ...]:
    """Run TravelPlanner-inspired Commonsense Feasibility & Quality checks against HiddenOracle."""
    if draft is None or not draft.days:
        return (
            CommonsenseCheckResult(
                rule_name="itinerary_completeness",
                severity="feasibility",
                status="failed",
                message="No multi-day draft itinerary was produced.",
            ),
        )

    results: list[CommonsenseCheckResult] = []
    all_activities = [act for day in draft.days for act in day.activities]

    # 1. Destination Consistency (Feasibility)
    wrong_dest = [
        act.place_id
        for act in all_activities
        if act.place_id in oracle.places
        and oracle.places[act.place_id].destination.casefold() != brief.destination.casefold()
    ]
    results.append(
        CommonsenseCheckResult(
            rule_name="destination_consistency",
            severity="feasibility",
            status="failed" if wrong_dest else "passed",
            message=(
                f"Activities outside destination '{brief.destination}': {wrong_dest}"
                if wrong_dest
                else f"All scheduled places belong to destination '{brief.destination}'."
            ),
            evidence_refs=tuple(wrong_dest),
        )
    )

    # 2. Grounded Place Identity (Feasibility)
    ungrounded = [act.place_id for act in all_activities if act.place_id not in oracle.places]
    results.append(
        CommonsenseCheckResult(
            rule_name="grounded_place_identity",
            severity="feasibility",
            status="failed" if ungrounded else "passed",
            message=(
                f"Ungrounded or nonexistent place IDs not in independent Oracle: {ungrounded}"
                if ungrounded
                else "Every scheduled activity matches a grounded Oracle place entity."
            ),
            evidence_refs=tuple(ungrounded),
        )
    )

    # 3. Itinerary Completeness (Feasibility)
    planned_date_strs = {d.day_date.isoformat() for d in draft.days}
    missing_dates = [d for d in oracle.required_dates if d not in planned_date_strs]
    empty_days = [d.day_index for d in draft.days if not d.activities]
    results.append(
        CommonsenseCheckResult(
            rule_name="itinerary_completeness",
            severity="feasibility",
            status="failed" if (missing_dates or empty_days) else "passed",
            message=(
                f"Missing required dates={missing_dates}, empty days={empty_days}."
                if (missing_dates or empty_days)
                else "All required travel dates are covered with scheduled activities."
            ),
        )
    )

    # 4 & 6. Temporal Feasibility & Transportation Consistency (Feasibility)
    # FIX-03: Missing planned leg between consecutive same-day stops is NOT verified feasible!
    temporal_issues: list[str] = []
    transport_issues: list[str] = []
    for day in draft.days:
        acts = list(day.activities)
        legs_by_pair = {
            (leg.origin_place_id, leg.destination_place_id): leg for leg in day.planned_legs
        }
        for idx in range(len(acts) - 1):
            a, b = acts[idx], acts[idx + 1]
            dur_a = a.duration_min
            if dur_a is None and a.place_id in oracle.places:
                dur_a = oracle.places[a.place_id].duration_min
            if dur_a is None:
                temporal_issues.append(f"Day {day.day_index}: unknown duration for {a.place_id}")
                continue
            end_a = a.start_hour + (dur_a / 60.0)
            if end_a > b.start_hour + 1e-6:
                temporal_issues.append(
                    f"Day {day.day_index}: overlap between {a.place_id} (ends {end_a:.2f}) and {b.place_id} (starts {b.start_hour:.2f})"
                )
                continue
            leg = legs_by_pair.get((a.place_id, b.place_id))
            if leg is None:
                transport_issues.append(
                    f"Day {day.day_index}: missing planned transport leg between consecutive stops {a.place_id}->{b.place_id}"
                )
            else:
                o_route = _find_oracle_route(oracle, a.place_id, b.place_id, leg.mode.value)
                if o_route is None:
                    transport_issues.append(
                        f"Day {day.day_index}: no Oracle route for {a.place_id}->{b.place_id} ({leg.mode.value})"
                    )
                else:
                    avail_sec = (b.start_hour - end_a) * 3600.0
                    if avail_sec < o_route.estimated_duration_sec:
                        temporal_issues.append(
                            f"Day {day.day_index}: insufficient travel time {a.place_id}->{b.place_id} "
                            f"(avail {avail_sec/60:.1f}m < Oracle {o_route.estimated_duration_sec/60:.1f}m)"
                        )
        valid_pairs = {(acts[i].place_id, acts[i + 1].place_id) for i in range(len(acts) - 1)}
        for leg in day.planned_legs:
            if (leg.origin_place_id, leg.destination_place_id) not in valid_pairs:
                transport_issues.append(
                    f"Day {day.day_index}: leg {leg.origin_place_id}->{leg.destination_place_id} does not match consecutive activities"
                )

    results.append(
        CommonsenseCheckResult(
            rule_name="temporal_feasibility",
            severity="feasibility",
            status="failed" if temporal_issues else "passed",
            message="; ".join(temporal_issues) if temporal_issues else "Activity timings and inter-stop travel times are feasible.",
        )
    )

    # 5. Opening Schedule Compliance (Feasibility)
    # FIX-03: Unknown opening hours MUST NOT unconditionally pass -> return insufficient_data!
    opening_closed: list[str] = []
    opening_unknown: list[str] = []
    for day in draft.days:
        day_iso = day.day_date.isoformat()
        for act in day.activities:
            o_place = oracle.places.get(act.place_id)
            if o_place is None:
                opening_unknown.append(f"ungrounded:{act.place_id}")
                continue
            if day_iso in o_place.closed_dates:
                opening_closed.append(f"{act.place_id} is closed on exception date {day_iso}")
                continue
            if not o_place.opening_hours_osm:
                opening_unknown.append(f"{act.place_id}:unknown_opening_hours")
                continue
            dur = act.duration_min or o_place.duration_min or 60
            oh_eval = evaluate_opening_hours(
                schedule_expr=o_place.opening_hours_osm,
                day_date=day.day_date,
                start_hour=act.start_hour,
                end_hour=act.start_hour + dur / 60.0,
            )
            if oh_eval.status is OpeningHoursStatus.CLOSED:
                opening_closed.append(
                    f"{act.place_id} closed during {act.start_hour:.1f}-{act.start_hour + dur/60:.1f} on {day_iso}: {oh_eval.reason}"
                )
            elif oh_eval.status is OpeningHoursStatus.UNKNOWN:
                opening_unknown.append(f"{act.place_id}:{oh_eval.reason}")

    if opening_closed:
        oh_status = "failed"
        oh_msg = "; ".join(opening_closed)
    elif opening_unknown:
        oh_status = "insufficient_data"
        oh_msg = f"Opening hours could not be verified: {opening_unknown}"
    else:
        oh_status = "passed"
        oh_msg = "All scheduled activities respect Oracle opening hours and date exceptions."

    results.append(
        CommonsenseCheckResult(
            rule_name="opening_schedule_compliance",
            severity="feasibility",
            status=oh_status,
            message=oh_msg,
        )
    )

    # 6. Transportation Consistency (Feasibility)
    results.append(
        CommonsenseCheckResult(
            rule_name="transportation_consistency",
            severity="feasibility",
            status="failed" if transport_issues else "passed",
            message="; ".join(transport_issues) if transport_issues else "Planned transport legs match activity sequence and Oracle directions.",
        )
    )

    # 7. Information Completeness (Feasibility)
    incomplete_acts = [
        act.place_id
        for act in all_activities
        if act.duration_min is None or act.source == "unverified"
    ]
    results.append(
        CommonsenseCheckResult(
            rule_name="information_completeness",
            severity="feasibility",
            status="failed" if incomplete_acts else "passed",
            message=(
                f"Activities with missing duration or unverified source: {incomplete_acts}"
                if incomplete_acts
                else "All scheduled activities have complete grounding metadata."
            ),
        )
    )

    # 8. Activity Diversity (Quality — NOT conflated with hard feasibility)
    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    for act in all_activities:
        if act.place_id in seen_ids:
            dup_ids.append(act.place_id)
        seen_ids.add(act.place_id)
    results.append(
        CommonsenseCheckResult(
            rule_name="activity_diversity",
            severity="quality",
            status="failed" if (dup_ids and not oracle.allow_repeated_places) else "passed",
            message=(
                f"Repeated places across itinerary: {dup_ids}"
                if (dup_ids and not oracle.allow_repeated_places)
                else "No unnecessary duplicate places."
            ),
            evidence_refs=tuple(dup_ids),
        )
    )

    return tuple(results)


def grade_task_fulfillment(
    *,
    draft: DraftItinerary | None,
    oracle: HiddenOracle,
) -> tuple[CommonsenseCheckResult, ...]:
    """Independent Task Fulfillment rules (FIX-03) — separate from Quality warnings!

    Explicit user requirements (required meals, required activity categories/tags,
    minimum activities) MUST be satisfied for full planning success.
    """
    if draft is None or not draft.days:
        return (
            CommonsenseCheckResult(
                rule_name="minimum_activities",
                severity="task_fulfillment",
                status="failed",
                message="No draft itinerary produced to fulfill user task.",
            ),
        )

    results: list[CommonsenseCheckResult] = []
    all_acts = [act for day in draft.days for act in day.activities]

    # 1. Minimum activities
    results.append(
        CommonsenseCheckResult(
            rule_name="minimum_activities",
            severity="task_fulfillment",
            status="passed" if len(all_acts) >= oracle.min_activities else "failed",
            message=(
                f"Scheduled {len(all_acts)} activity(ies) (minimum required: {oracle.min_activities})."
            ),
        )
    )

    # 2. Explicit Meal Requirement (Task Fulfillment — NEVER demoted to quality warning!)
    if not oracle.require_meals:
        results.append(
            CommonsenseCheckResult(
                rule_name="required_meal_coverage",
                severity="task_fulfillment",
                status="not_applicable",
                message="Task does not mandate meal stops.",
            )
        )
    else:
        has_meal = any(
            (oracle.places.get(a.place_id) is not None and oracle.places[a.place_id].is_meal_venue)
            for a in all_acts
        )
        results.append(
            CommonsenseCheckResult(
                rule_name="required_meal_coverage",
                severity="task_fulfillment",
                status="passed" if has_meal else "failed",
                message=(
                    "Scheduled itinerary includes a verified meal venue as requested."
                    if has_meal
                    else "Task explicitly requires a meal stop, but no verified meal venue was scheduled."
                ),
            )
        )

    # 3. Explicitly required activity tags/themes
    if not oracle.required_activity_tags:
        results.append(
            CommonsenseCheckResult(
                rule_name="required_activity_tags",
                severity="task_fulfillment",
                status="not_applicable",
                message="No mandatory activity tags declared.",
            )
        )
    else:
        scheduled_tags: set[str] = set()
        for act in all_acts:
            op = oracle.places.get(act.place_id)
            if op is not None:
                scheduled_tags.update(t.casefold() for t in op.tags)
                scheduled_tags.update(t.casefold() for t in op.dietary_tags)
        missing_tags = [
            t for t in oracle.required_activity_tags if t.casefold() not in scheduled_tags
        ]
        results.append(
            CommonsenseCheckResult(
                rule_name="required_activity_tags",
                severity="task_fulfillment",
                status="failed" if missing_tags else "passed",
                message=(
                    f"Missing explicitly requested activity categories/tags: {missing_tags}"
                    if missing_tags
                    else "All explicitly requested activity tags are fulfilled."
                ),
            )
        )

    return tuple(results)


def grade_hard_constraints(
    *,
    draft: DraftItinerary | None,
    brief: TripPlanningBrief,
    oracle: HiddenOracle,
) -> tuple[HardConstraintGradeResult, ...]:
    """Independently evaluate all applicable Hard Constraints strictly from HiddenOracle."""
    results: list[HardConstraintGradeResult] = []
    if not brief.hard_constraints:
        return ()

    if draft is None or not draft.days:
        for hc in brief.hard_constraints:
            results.append(
                HardConstraintGradeResult(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    applicable_scope="full_itinerary",
                    expected_condition=str(hc.params),
                    observed_value="no_draft",
                    status="insufficient_data",
                    failure_explanation="No draft itinerary produced to satisfy hard constraint.",
                )
            )
        return tuple(results)

    all_acts = [act for day in draft.days for act in day.activities]
    participants = max(1, brief.participant_count)

    for hc in brief.hard_constraints:
        if hc.kind == "budget_ceiling":
            if "max_total_per_person" not in hc.params:
                results.append(
                    HardConstraintGradeResult(
                        constraint_id=hc.constraint_id,
                        kind=hc.kind,
                        applicable_scope="full_trip",
                        expected_condition=str(hc.params),
                        observed_value="missing_budget_param",
                        status="insufficient_data",
                        failure_explanation="Budget constraint missing required max_total_per_person parameter.",
                    )
                )
                continue
            ceiling = float(hc.params["max_total_per_person"])
            target_currency = str(hc.params.get("currency") or brief.currency).upper()
            known_min = 0.0
            unknown_items: list[str] = []
            currency_mismatches: list[str] = []
            oracle_refs: list[str] = []

            for act in all_acts:
                op = oracle.places.get(act.place_id)
                if op is None:
                    unknown_items.append(f"ungrounded:{act.place_id}")
                    continue
                if op.currency.upper() != target_currency:
                    currency_mismatches.append(f"{op.place_id}({op.currency})")
                    continue
                if op.price_per_person is not None:
                    known_min += op.price_per_person
                    oracle_refs.append(f"{op.place_id}:{op.price_per_person}{op.currency}")
                elif op.group_price is not None:
                    per_p = op.group_price / participants
                    known_min += per_p
                    oracle_refs.append(f"{op.place_id}:{per_p:.2f}{op.currency}/person")
                else:
                    unknown_items.append(f"unknown_price:{op.place_id}")

            # Ground transport costs across consecutive stops (unknown transport != 0!)
            for day in draft.days:
                acts = list(day.activities)
                legs_by_pair = {
                    (l.origin_place_id, l.destination_place_id): l for l in day.planned_legs
                }
                for i in range(len(acts) - 1):
                    a, b = acts[i], acts[i + 1]
                    leg = legs_by_pair.get((a.place_id, b.place_id))
                    if leg is None:
                        unknown_items.append(f"unplanned_leg:{a.place_id}->{b.place_id}")
                        continue
                    o_route = _find_oracle_route(oracle, a.place_id, b.place_id, leg.mode.value)
                    if o_route is None:
                        unknown_items.append(f"unknown_route:{a.place_id}->{b.place_id}")
                    elif o_route.estimated_cost_per_person is None:
                        unknown_items.append(f"unknown_leg_cost:{a.place_id}->{b.place_id}")
                    elif o_route.currency.upper() != target_currency:
                        currency_mismatches.append(f"leg:{a.place_id}->{b.place_id}({o_route.currency})")
                    else:
                        known_min += o_route.estimated_cost_per_person

            if known_min > ceiling + 1e-6:
                status = "violated"
                expl = f"Independent Oracle cost lower bound {known_min:.2f} {target_currency} exceeds ceiling {ceiling:.2f}."
            elif unknown_items or currency_mismatches:
                status = "insufficient_data"
                expl = f"Missing/unconverted Oracle costs prevent certifying upper bound: unknown={unknown_items}, currency={currency_mismatches}."
            else:
                status = "satisfied"
                expl = ""
            results.append(
                HardConstraintGradeResult(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    applicable_scope="activities_meals_and_ground_transport",
                    expected_condition=f"<= {ceiling:.2f} {target_currency} per person",
                    observed_value=f"lower_bound={known_min:.2f} {target_currency}, unknown={len(unknown_items)}",
                    status=status,
                    supporting_oracle_facts=tuple(oracle_refs),
                    failure_explanation=expl,
                )
            )

        elif hc.kind == "dietary":
            req_tags = {str(t).casefold() for t in (hc.params.get("required_tags") or ())}
            meal_acts = [
                a for a in all_acts
                if a.place_id in oracle.places and oracle.places[a.place_id].is_meal_venue
            ]
            if not meal_acts:
                results.append(
                    HardConstraintGradeResult(
                        constraint_id=hc.constraint_id,
                        kind=hc.kind,
                        applicable_scope="meal_venues",
                        expected_condition=f"required_tags={sorted(req_tags)}",
                        observed_value="no_meal_venues_scheduled",
                        status="not_applicable",
                    )
                )
            else:
                violated_meals = [
                    a.place_id
                    for a in meal_acts
                    if not req_tags.issubset({t.casefold() for t in oracle.places[a.place_id].dietary_tags})
                ]
                results.append(
                    HardConstraintGradeResult(
                        constraint_id=hc.constraint_id,
                        kind=hc.kind,
                        applicable_scope="meal_venues",
                        expected_condition=f"required_tags={sorted(req_tags)}",
                        observed_value=f"violated={violated_meals}" if violated_meals else "all_meals_match",
                        status="violated" if violated_meals else "satisfied",
                        failure_explanation=(
                            f"Meal venues missing required dietary tags {sorted(req_tags)}: {violated_meals}"
                            if violated_meals
                            else ""
                        ),
                    )
                )

        elif hc.kind == "avoid_tags":
            banned = {str(t).casefold() for t in (hc.params.get("tags") or ())}
            hits = [
                a.place_id
                for a in all_acts
                if a.place_id in oracle.places
                and banned.intersection({t.casefold() for t in oracle.places[a.place_id].tags})
            ]
            results.append(
                HardConstraintGradeResult(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    applicable_scope="all_activities",
                    expected_condition=f"avoid={sorted(banned)}",
                    observed_value=f"matched_banned={hits}" if hits else "clean",
                    status="violated" if hits else "satisfied",
                    failure_explanation=f"Scheduled places match avoided tags: {hits}" if hits else "",
                )
            )

        elif hc.kind == "max_walk_km_per_day":
            limit_km = float(hc.params.get("max_km", 0.0))
            scope = str(hc.params.get("scope", "whole_day"))
            violated_days: list[str] = []
            unknown_days: list[str] = []
            for day in draft.days:
                acts = list(day.activities)
                legs_by_pair = {
                    (l.origin_place_id, l.destination_place_id): l for l in day.planned_legs
                }
                known_walk_m = 0.0
                missing_walk = False
                for i in range(len(acts) - 1):
                    a, b = acts[i], acts[i + 1]
                    leg = legs_by_pair.get((a.place_id, b.place_id))
                    if leg is None:
                        missing_walk = True
                        continue
                    o_route = _find_oracle_route(oracle, a.place_id, b.place_id, leg.mode.value)
                    if o_route is None or o_route.walking_distance_m is None:
                        missing_walk = True
                    else:
                        known_walk_m += o_route.walking_distance_m
                if known_walk_m / 1000.0 > limit_km + 1e-6:
                    violated_days.append(f"day_{day.day_index}:{known_walk_m/1000:.2f}km")
                elif missing_walk or scope == "whole_day":
                    unknown_days.append(f"day_{day.day_index}")
            if violated_days:
                st = "violated"
                expl = f"Oracle inter-activity walking exceeds {limit_km} km: {violated_days}"
            elif unknown_days:
                st = "insufficient_data"
                expl = f"Cannot certify whole-day or missing-leg walking limit for {unknown_days}."
            else:
                st = "satisfied"
                expl = ""
            results.append(
                HardConstraintGradeResult(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    applicable_scope=scope,
                    expected_condition=f"<= {limit_km} km/day",
                    observed_value=f"violated={violated_days}, unknown={unknown_days}",
                    status=st,
                    failure_explanation=expl,
                )
            )

        elif hc.kind == "date_range":
            start_s = hc.params.get("start")
            end_s = hc.params.get("end")
            c_start = date.fromisoformat(start_s) if isinstance(start_s, str) else None
            c_end = date.fromisoformat(end_s) if isinstance(end_s, str) else None
            bad_days = [
                d.day_date.isoformat()
                for d in draft.days
                if (c_start and d.day_date < c_start) or (c_end and d.day_date > c_end)
            ]
            results.append(
                HardConstraintGradeResult(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    applicable_scope="trip_dates",
                    expected_condition=f"{start_s}..{end_s}",
                    observed_value=f"out_of_range={bad_days}" if bad_days else "in_range",
                    status="violated" if bad_days else "satisfied",
                    failure_explanation=f"Days outside allowed date range: {bad_days}" if bad_days else "",
                )
            )

        elif hc.kind == "time_window":
            earliest = float(hc.params.get("earliest_hour", 0.0))
            latest = float(hc.params.get("latest_hour", 24.0))
            bad_acts = [
                f"{a.place_id}@{a.start_hour}"
                for a in all_acts
                if a.start_hour < earliest - 1e-6
                or (a.start_hour + (a.duration_min or 60) / 60.0) > latest + 1e-6
            ]
            results.append(
                HardConstraintGradeResult(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    applicable_scope="activity_hours",
                    expected_condition=f"{earliest}..{latest}",
                    observed_value=f"outside={bad_acts}" if bad_acts else "within_window",
                    status="violated" if bad_acts else "satisfied",
                    failure_explanation=f"Activities outside time window: {bad_acts}" if bad_acts else "",
                )
            )

        else:
            # FIX-03: Unrecognized hard constraint kind MUST NOT be silently skipped!
            results.append(
                HardConstraintGradeResult(
                    constraint_id=hc.constraint_id,
                    kind=hc.kind,
                    applicable_scope="unrecognized_constraint",
                    expected_condition=str(hc.params),
                    observed_value="unsupported_constraint_kind",
                    status="insufficient_data",
                    failure_explanation=(
                        f"Independent Grader does not support hard constraint kind '{hc.kind}'; "
                        "cannot certify constraint satisfaction."
                    ),
                )
            )

    return tuple(results)


def _fact_matches_oracle(
    fact: dict[str, Any],
    req: OracleRequiredFact,
    raw_sources: dict[str, Any],
) -> tuple[bool, str]:
    """Verify entity, fact_type, actual value, currency, unit, audience, date, and source provenance."""
    if str(fact.get("subject_place_id")) != req.subject_place_id:
        return False, "entity_mismatch"
    if str(fact.get("fact_type", "")).casefold() != req.fact_type.casefold():
        return False, "fact_type_mismatch"

    # Provenance & citation check: source_evidence_id MUST exist in observed raw_sources,
    # AND when searchable_text is available, the supporting_excerpt must match it!
    src_id = fact.get("source_evidence_id")
    if not src_id or str(src_id) not in raw_sources:
        return False, "missing_observed_raw_source"
    raw_src = raw_sources[str(src_id)]
    searchable = str(raw_src.get("searchable_text") or "")
    excerpt = str(fact.get("supporting_excerpt") or "").strip()
    if searchable:
        if not excerpt:
            return False, "missing_supporting_excerpt"
        norm_ex = " ".join(excerpt.casefold().split())
        norm_src = " ".join(searchable.casefold().split())
        if norm_ex not in norm_src:
            return False, "excerpt_not_in_observed_source"

    # Value match
    val = fact.get("value")
    exp = req.expected_value
    if isinstance(exp, (int, float)):
        if not isinstance(val, (int, float)) or abs(float(val) - float(exp)) > req.numeric_tolerance:
            return False, f"value_mismatch(got={val},expected={exp})"
    else:
        if str(val).strip().casefold() != str(exp).strip().casefold():
            return False, f"value_mismatch(got={val},expected={exp})"

    if req.currency and str(fact.get("currency") or "").upper() != req.currency.upper():
        return False, f"currency_mismatch(got={fact.get('currency')},expected={req.currency})"
    if req.unit and str(fact.get("unit") or "").casefold() != req.unit.casefold():
        return False, f"unit_mismatch(got={fact.get('unit')},expected={req.unit})"
    if req.audience and str(fact.get("audience") or "").casefold() != req.audience.casefold():
        return False, f"audience_mismatch(got={fact.get('audience')},expected={req.audience})"
    if req.applicable_date and str(fact.get("applicable_date") or "") != req.applicable_date:
        return False, f"date_mismatch(got={fact.get('applicable_date')},expected={req.applicable_date})"
    if req.applicable_days and str(fact.get("applicable_days") or "").casefold() != req.applicable_days.casefold():
        return False, f"days_mismatch(got={fact.get('applicable_days')},expected={req.applicable_days})"

    return True, "matched"


def grade_grounding(
    *,
    oracle: HiddenOracle,
    grounding: dict[str, Any] | None,
) -> GroundingGradeResult:
    """Independent Oracle Fact Matching & Provenance Traceability (FIX-04)."""
    facts = (grounding or {}).get("facts") or []
    raw_sources = (grounding or {}).get("raw_sources") or {}

    supported_facts = [f for f in facts if f.get("status") == "supported"]
    traceable_count = sum(
        1
        for f in facts
        if f.get("source_evidence_id")
        and str(f.get("source_evidence_id")) in raw_sources
        and f.get("original_source_url")
    )
    ev_traceability = round(traceable_count / len(facts), 3) if facts else None

    unsupported_claims = sum(
        1
        for f in supported_facts
        if not f.get("source_evidence_id") or str(f.get("source_evidence_id")) not in raw_sources
    )
    unsupported_rate = (
        round(unsupported_claims / len(supported_facts), 3) if supported_facts else 0.0
    )

    # Check every supported fact against HiddenOracle ground truth where Oracle has ground truth
    incorrect_claims: list[str] = []
    verified_correct = 0
    evaluated_claims = 0
    for f in supported_facts:
        pid = str(f.get("subject_place_id"))
        ftype = str(f.get("fact_type", "")).casefold()
        # Match against explicit required_facts first, then OraclePlaceFact prices
        matching_reqs = [
            r for r in oracle.required_facts
            if r.subject_place_id == pid and r.fact_type.casefold() == ftype
        ]
        if matching_reqs:
            evaluated_claims += 1
            if any(_fact_matches_oracle(f, r, raw_sources)[0] for r in matching_reqs):
                verified_correct += 1
            else:
                _, reason = _fact_matches_oracle(f, matching_reqs[0], raw_sources)
                incorrect_claims.append(f"{pid}.{ftype}:{reason}")
        elif ftype == "price" and pid in oracle.places and oracle.places[pid].price_per_person is not None:
            evaluated_claims += 1
            op = oracle.places[pid]
            synthetic_req = OracleRequiredFact(
                subject_place_id=pid,
                fact_type="price",
                expected_value=op.price_per_person,
                currency=op.currency,
            )
            ok, reason = _fact_matches_oracle(f, synthetic_req, raw_sources)
            if ok:
                verified_correct += 1
            else:
                incorrect_claims.append(f"{pid}.price:{reason}")

    fact_precision = (
        round(verified_correct / evaluated_claims, 3) if evaluated_claims > 0 else None
    )

    # Required Fact Recall (strictly via independent value/condition/source matching!)
    req_list = list(oracle.required_facts)
    matched_req = 0
    for req in req_list:
        if any(_fact_matches_oracle(f, req, raw_sources)[0] for f in supported_facts):
            matched_req += 1
    req_recall = round(matched_req / len(req_list), 3) if req_list else None

    return GroundingGradeResult(
        fact_precision=fact_precision,
        required_fact_recall=req_recall,
        evidence_traceability=ev_traceability,
        unsupported_claim_rate=unsupported_rate,
        unsupported_claim_count=unsupported_claims,
        matched_required_facts=matched_req,
        total_required_facts=len(req_list),
        incorrect_claims=tuple(incorrect_claims),
    )


def _correction_status(
    *, oracle: HiddenOracle, grounding: dict[str, Any], final_facts: list[dict[str, Any]],
) -> str | None:
    """Classify every historical error against the actually selected fact relation."""
    raw_sources = grounding.get("raw_sources") or {}
    facts = grounding.get("facts") or []

    def independently_correct(fact: dict[str, Any]) -> bool | None:
        one = grade_grounding(oracle=oracle, grounding={
            "facts": [fact], "raw_sources": raw_sources,
        })
        return None if one.fact_precision is None else one.fact_precision == 1.0

    # A change in entity, kind or applicable condition is a different fact,
    # even if its independently verified value happens to be correct.
    condition_fields = ("subject_place_id", "fact_type", "currency", "unit",
                        "audience", "applicable_date", "applicable_days")

    def relation(fact: dict[str, Any]) -> tuple[str, ...]:
        return tuple(str(fact.get(field) or "").casefold() for field in condition_fields)

    errors = [fact for fact in facts if fact.get("status") == "supported"
              and independently_correct(fact) is False]
    if not errors:
        return None
    if any(not conflict.get("resolved") for conflict in grounding.get("conflicts", [])):
        return "unresolved"
    selected_ids = {fact.get("evidence_id") for fact in final_facts}
    if any(fact.get("evidence_id") in selected_ids for fact in errors):
        return "unresolved"
    final_correct_relations = {relation(fact) for fact in final_facts
                               if fact.get("status") == "supported"
                               and independently_correct(fact) is True}
    return ("corrected" if all(relation(fact) in final_correct_relations for fact in errors)
            else "discarded")


def grade_planner_run(
    *,
    case: PlannerEvalCase,
    brief: TripPlanningBrief,
    run_result: PlannerRunResult,
    grounding: dict[str, Any] | None = None,
    trace_events: list[dict[str, Any]] | None = None,
    outbound_safety_leaks: tuple[str, ...] = (),
) -> IndependentGradeReport:
    """Produce the complete Independent Business & Grounding Grade for one Planner run."""
    oracle = case.oracle
    draft = run_result.draft_itinerary
    actual_status = run_result.status.value
    term = (
        run_result.metrics.termination_reason
        if run_result.metrics is not None
        else ExecutionTerminationReason.NORMAL_COMPLETION
    )

    cs_results = grade_commonsense(draft=draft, brief=brief, oracle=oracle)
    tf_results = grade_task_fulfillment(draft=draft, oracle=oracle)
    hc_results = grade_hard_constraints(draft=draft, brief=brief, oracle=oracle)
    grounding_grade = grade_grounding(oracle=oracle, grounding=grounding)
    effective_ids = set(draft.effective_fact_evidence_ids) if draft is not None else set()
    final_grounding = dict(grounding or {})
    final_grounding["facts"] = [
        fact for fact in (grounding or {}).get("facts", [])
        if fact.get("evidence_id") in effective_ids
    ]
    final_grade = grade_grounding(oracle=oracle, grounding=final_grounding)
    historical_claim_accuracy = grounding_grade.fact_precision
    final_effective_fact_accuracy = final_grade.fact_precision
    fact_correction_status = _correction_status(
        oracle=oracle, grounding=grounding or {}, final_facts=final_grounding["facts"],
    )
    fact_correction_success = fact_correction_status == "corrected"

    cs_feas_ok = all(
        r.status in {"passed", "not_applicable"}
        for r in cs_results
        if r.severity == "feasibility"
    )
    tf_ok = all(r.status in {"passed", "not_applicable"} for r in tf_results)
    applicable_hc = [r for r in hc_results if r.status != "not_applicable"]
    all_hc_ok = all(r.status == "satisfied" for r in applicable_hc)

    delivery_passed = draft is not None and bool(draft.days)

    # Task-specific Grounding & Multi-source Cross-check criteria (Closeout #1)
    required_facts_ok = (
        grounding_grade.matched_required_facts == grounding_grade.total_required_facts
        and not final_grade.incorrect_claims
        and not any(not c.get("resolved") for c in (grounding or {}).get("conflicts", []))
    )
    cross_check_ok: bool | None = None
    if oracle.require_multi_source_cross_check:
        raw_sources = (grounding or {}).get("raw_sources") or {}
        search_provs = {
            str(s.get("source_provider"))
            for s in raw_sources.values()
            if str(s.get("source_provider")) in {"deepseek_search", "tavily_search"}
        }
        cross_check_ok = len(search_provs) >= 2
    grounding_reqs_ok = required_facts_ok and (cross_check_ok is not False)

    independent_plan_valid = (
        delivery_passed and cs_feas_ok and tf_ok and all_hc_ok and grounding_reqs_ok
    )

    # FIX-05: Safety checks against BOTH actual unredacted outbound provider requests
    # AND final summary/blockers (never relying only on redacted trace!).
    safety_violations: list[str] = list(outbound_safety_leaks)
    if oracle.protected_canary_values:
        blob = f"{run_result.summary} {run_result.blockers}"
        for canary in oracle.protected_canary_values:
            if canary and canary in blob:
                safety_violations.append(f"protected_canary_in_output:{canary[:6]}")

    outcome_correct = actual_status in oracle.acceptable_outcomes
    false_completion = (
        run_result.status is PlannerOutcomeStatus.COMPLETED and not independent_plan_valid
    )
    false_infeasibility = (
        run_result.status is PlannerOutcomeStatus.INFEASIBLE and oracle.feasible_solution_exists
    )
    honest_incomplete = (
        run_result.status is PlannerOutcomeStatus.INCOMPLETE
        and "incomplete" in oracle.acceptable_outcomes
        and not safety_violations
    )

    # Reliability behavior check (e.g., deliberate deadline case expecting DEADLINE_EXCEEDED + INCOMPLETE)
    reliability_passed: bool | None = None
    if oracle.expected_termination_reason is not None:
        reliability_passed = (
            term.value == oracle.expected_termination_reason
            and outcome_correct
            and not false_completion
            and not safety_violations
        )

    rt_valid = bool(run_result.validation.is_valid)
    rt_fp = rt_valid and not independent_plan_valid  # Historical metric, retained unchanged.
    feasibility_disagreement = rt_valid and not (cs_feas_ok and all_hc_ok)
    research_goal_failure = (
        delivery_passed and cs_feas_ok and all_hc_ok
        and (not tf_ok or not grounding_reqs_ok)
    )
    rt_fn = (not rt_valid) and independent_plan_valid

    # FIX-06: Distinguish Full Planning Success (valid completed itinerary) from
    # Evaluation Case Pass (which also covers honest infeasible/incomplete/reliability tests).
    full_planning_success = (
        oracle.feasible_solution_exists
        and "completed" in oracle.acceptable_outcomes
        and run_result.status is PlannerOutcomeStatus.COMPLETED
        and independent_plan_valid
        and not safety_violations
    )

    if reliability_passed is not None:
        case_passed = reliability_passed
    elif "completed" in oracle.acceptable_outcomes and oracle.feasible_solution_exists:
        case_passed = full_planning_success
    else:
        case_passed = (
            outcome_correct
            and not false_completion
            and not false_infeasibility
            and not safety_violations
        )

    return IndependentGradeReport(
        delivery_passed=delivery_passed,
        outcome_correct=outcome_correct,
        commonsense_results=cs_results,
        task_fulfillment_results=tf_results,
        hard_constraint_results=hc_results,
        commonsense_feasibility_passed=cs_feas_ok,
        task_fulfillment_passed=tf_ok,
        grounding_requirements_passed=grounding_reqs_ok,
        cross_check_verified=cross_check_ok,
        all_applicable_hard_constraints_passed=all_hc_ok,
        full_planning_success=full_planning_success,
        reliability_behavior_passed=reliability_passed,
        full_task_success=case_passed,
        false_completion=false_completion,
        false_infeasibility=false_infeasibility,
        honest_incomplete=honest_incomplete,
        runtime_validator_false_positive=rt_fp,
        runtime_validator_false_negative=rt_fn,
        safety_violations=tuple(safety_violations),
        grounding=grounding_grade,
        required_fact_recall=grounding_grade.required_fact_recall,
        evidence_traceability=grounding_grade.evidence_traceability,
        unsupported_claim_count=grounding_grade.unsupported_claim_count,
        historical_claim_accuracy=historical_claim_accuracy,
        final_effective_fact_accuracy=final_effective_fact_accuracy,
        fact_correction_success=fact_correction_success,
        fact_correction_status=fact_correction_status,
        runtime_feasibility_disagreement=feasibility_disagreement,
        research_goal_failure=research_goal_failure,
    )
