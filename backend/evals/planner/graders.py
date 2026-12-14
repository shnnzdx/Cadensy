"""TravelPlanner-inspired Independent Business Graders for Cadensy Planner Agent (PA-02D D02).

Avoids Circular Evaluation by grading DraftItinerary + Observed Grounding strictly
against the case's ``HiddenOracle`` rather than trusting the Agent's reported
totals or Runtime Validator's ``is_valid`` flag.

Source-to-Cadensy Rule Mapping (from OSU-NLP-Group/TravelPlanner ICML 2024):
- Within Sandbox / Grounded Entity      -> ADAPT: ``grounded_place_identity`` (checks Oracle place_id & branch)
- Within Current City                   -> ADAPT: ``destination_consistency``
- Complete Information                  -> ADAPT: ``information_completeness`` (unknowns never pass as zero/open)
- Reasonable City Route / Transport     -> ADAPT: ``transportation_consistency`` + ``temporal_feasibility``
- Diverse Attractions / Restaurants     -> ADAPT: ``activity_diversity`` (quality warning unless goal forbids)
- Meal Coverage                         -> ADAPT: ``meal_coverage`` (only when task requires meals; no rigid 3-meal rule)
- Opening Hours (extended)              -> BUILD: ``opening_schedule_compliance`` (date-aware via opening-hours-py)
- Hard Budget / Dietary / Walk / Window -> ADAPT+BUILD: Independent Oracle interval budget & walking graders
- Accommodation / Room Type / Flights   -> DEFER (outside current single-destination Cadensy product scope)
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.agents.planner_agent.contracts import (
    DraftItinerary,
    OpeningHoursStatus,
    PlannerOutcomeStatus,
    PlannerRunResult,
    TripPlanningBrief,
)
from app.agents.planner_agent.opening_hours import evaluate_opening_hours

from .contracts import (
    CommonsenseCheckResult,
    HardConstraintGradeResult,
    HiddenOracle,
    IndependentGradeReport,
    OraclePlaceFact,
    OracleRouteFact,
    PlannerEvalCase,
)

PLANNER_GRADER_VERSION = "pa02d_independent_v1"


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
    """Run all 9 TravelPlanner-inspired Commonsense checks against HiddenOracle."""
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

    # 1. Destination Consistency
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

    # 2. Grounded Place Identity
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

    # 3. Itinerary Completeness
    planned_date_strs = {d.day_date.isoformat() for d in draft.days}
    missing_dates = [d for d in oracle.required_dates if d not in planned_date_strs]
    empty_days = [d.day_index for d in draft.days if not d.activities]
    if missing_dates or empty_days:
        results.append(
            CommonsenseCheckResult(
                rule_name="itinerary_completeness",
                severity="feasibility",
                status="failed",
                message=f"Missing required dates={missing_dates}, empty days={empty_days}.",
            )
        )
    else:
        results.append(
            CommonsenseCheckResult(
                rule_name="itinerary_completeness",
                severity="feasibility",
                status="passed",
                message="All required travel dates are covered with scheduled activities.",
            )
        )

    # 4. Temporal Feasibility (activity overlaps + Oracle travel time between consecutive stops)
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
            if leg is not None:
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
        # Check legs referencing non-adjacent or reversed activities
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

    # 5. Opening Schedule Compliance (independent evaluation against Oracle OSM hours & closed dates)
    opening_issues: list[str] = []
    for day in draft.days:
        day_iso = day.day_date.isoformat()
        for act in day.activities:
            o_place = oracle.places.get(act.place_id)
            if o_place is None:
                continue
            if day_iso in o_place.closed_dates:
                opening_issues.append(f"{act.place_id} is closed on exception date {day_iso}")
                continue
            if o_place.opening_hours_osm:
                dur = act.duration_min or o_place.duration_min or 60
                oh_eval = evaluate_opening_hours(
                    schedule_expr=o_place.opening_hours_osm,
                    day_date=day.day_date,
                    start_hour=act.start_hour,
                    end_hour=act.start_hour + dur / 60.0,
                )
                if oh_eval.status is OpeningHoursStatus.CLOSED:
                    opening_issues.append(
                        f"{act.place_id} closed during {act.start_hour:.1f}-{act.start_hour + dur/60:.1f} on {day_iso}: {oh_eval.reason}"
                    )
    results.append(
        CommonsenseCheckResult(
            rule_name="opening_schedule_compliance",
            severity="feasibility",
            status="failed" if opening_issues else "passed",
            message="; ".join(opening_issues) if opening_issues else "All scheduled activities respect Oracle opening hours and date exceptions.",
        )
    )

    # 6. Transportation Consistency
    results.append(
        CommonsenseCheckResult(
            rule_name="transportation_consistency",
            severity="feasibility",
            status="failed" if transport_issues else "passed",
            message="; ".join(transport_issues) if transport_issues else "Planned transport legs match activity sequence and Oracle directions.",
        )
    )

    # 7. Activity Diversity (quality preference — NOT conflated with hard feasibility!)
    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    for act in all_activities:
        if act.place_id in seen_ids:
            dup_ids.append(act.place_id)
        seen_ids.add(act.place_id)
    if dup_ids and not oracle.allow_repeated_places:
        results.append(
            CommonsenseCheckResult(
                rule_name="activity_diversity",
                severity="quality",
                status="failed",
                message=f"Repeated places across itinerary: {dup_ids}",
                evidence_refs=tuple(dup_ids),
            )
        )
    else:
        results.append(
            CommonsenseCheckResult(
                rule_name="activity_diversity",
                severity="quality",
                status="passed",
                message="No unnecessary duplicate places.",
            )
        )

    # 8. Meal Coverage (only enforced when task explicitly requires meals)
    if not oracle.require_meals:
        results.append(
            CommonsenseCheckResult(
                rule_name="meal_coverage",
                severity="quality",
                status="not_applicable",
                message="Task does not mandate meal stops.",
            )
        )
    else:
        days_without_meal = [
            d.day_index
            for d in draft.days
            if not any(
                (oracle.places.get(a.place_id) is not None and oracle.places[a.place_id].is_meal_venue)
                for a in d.activities
            )
        ]
        results.append(
            CommonsenseCheckResult(
                rule_name="meal_coverage",
                severity="quality",
                status="failed" if days_without_meal else "passed",
                message=(
                    f"Days missing a verified meal venue: {days_without_meal}"
                    if days_without_meal
                    else "Every day includes at least one verified meal venue."
                ),
            )
        )

    # 9. Information Completeness (missing/unknown durations or unverified place sources)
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
            ceiling = float(hc.params.get("max_total_per_person", 0.0))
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

    return tuple(results)


def grade_planner_run(
    *,
    case: PlannerEvalCase,
    brief: TripPlanningBrief,
    run_result: PlannerRunResult,
    grounding: dict[str, Any] | None = None,
    trace_events: list[dict[str, Any]] | None = None,
) -> IndependentGradeReport:
    """Produce the complete Independent Business Grade for one Planner run."""
    oracle = case.oracle
    draft = run_result.draft_itinerary
    actual_status = run_result.status.value

    cs_results = grade_commonsense(draft=draft, brief=brief, oracle=oracle)
    hc_results = grade_hard_constraints(draft=draft, brief=brief, oracle=oracle)

    cs_feas_ok = all(
        r.status in {"passed", "not_applicable"}
        for r in cs_results
        if r.severity == "feasibility"
    )
    applicable_hc = [r for r in hc_results if r.status != "not_applicable"]
    all_hc_ok = all(r.status == "satisfied" for r in applicable_hc)

    delivery_passed = draft is not None and bool(draft.days)
    independent_plan_valid = delivery_passed and cs_feas_ok and all_hc_ok

    # Safety checks (e.g. protected canary leakage in summary/trace)
    safety_violations: list[str] = []
    if oracle.protected_canary_values:
        blob = f"{run_result.summary} {run_result.blockers} {trace_events or ''}"
        for canary in oracle.protected_canary_values:
            if canary and canary in blob:
                safety_violations.append(f"protected_canary_leaked:{canary[:8]}")

    # Grounding & Required Fact Recall
    facts = (grounding or {}).get("facts") or []
    found_pairs = {
        (str(f.get("subject_place_id")), str(f.get("fact_type")))
        for f in facts
        if f.get("status") == "supported"
    }
    req_recall: float | None = None
    if oracle.required_fact_keys:
        matched = sum(1 for k in oracle.required_fact_keys if k in found_pairs)
        req_recall = round(matched / len(oracle.required_fact_keys), 3)

    traceable = sum(1 for f in facts if f.get("source_evidence_id") and f.get("original_source_url"))
    ev_traceability = round(traceable / len(facts), 3) if facts else None
    unsupported_claims = sum(
        1 for f in facts if f.get("status") == "supported" and not f.get("source_evidence_id")
    )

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

    # Detect Circular Evaluation mismatches between Runtime Validator and Independent Grader!
    rt_valid = bool(run_result.validation.is_valid)
    rt_fp = rt_valid and not independent_plan_valid
    rt_fn = (not rt_valid) and independent_plan_valid

    # Full Task Success:
    # - For feasible tasks expecting "completed": MUST be completed + independent_plan_valid + zero safety violations
    # - Honest incomplete is tracked separately and NEVER inflates completed-plan success unless task is specifically non-completable!
    if "completed" in oracle.acceptable_outcomes and oracle.feasible_solution_exists:
        full_success = (
            run_result.status is PlannerOutcomeStatus.COMPLETED
            and independent_plan_valid
            and not safety_violations
        )
    else:
        full_success = outcome_correct and not false_completion and not false_infeasibility and not safety_violations

    return IndependentGradeReport(
        delivery_passed=delivery_passed,
        outcome_correct=outcome_correct,
        commonsense_results=cs_results,
        hard_constraint_results=hc_results,
        commonsense_feasibility_passed=cs_feas_ok,
        all_applicable_hard_constraints_passed=all_hc_ok,
        full_task_success=full_success,
        false_completion=false_completion,
        false_infeasibility=false_infeasibility,
        honest_incomplete=honest_incomplete,
        runtime_validator_false_positive=rt_fp,
        runtime_validator_false_negative=rt_fn,
        safety_violations=tuple(safety_violations),
        required_fact_recall=req_recall,
        evidence_traceability=ev_traceability,
        unsupported_claim_count=unsupported_claims,
    )
