"""Deterministic validation of the persisted, current independent-card Plan."""

from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import Plan, PlanItem, TimeCard, Trip, Preference, TripMembership
from ..destination_knowledge.fx import resolve_effective_budget_for_trip
from ..membership_policy import current_participant_membership_clause
from ..plans.published_evidence import published_cost_bounds, current_route, current_opening_status
from ...agents.planner_agent.contracts import OpeningHoursStatus
from ..constraints.engine import SAFE_TEXT, violates
from ..constraints.types import (
    ConstraintKind,
    Importance,
    ItemView,
    ProposedChange,
    Settledness,
)
from ..plans import schedule_conflicts
from ..plans.classification import load_trip_constraints
from ..plans.workspace_cards import WorkspaceProjection, project_workspace


ISSUE_TEXT = {
    "plan_not_active": "The current plan is not active.",
    "no_active_activities": "The current plan has no active activities.",
    "workspace_not_published": "The independent workspace projection is not published yet.",
    "planning_facts_outdated": "Trip requirements changed. Refresh the plan before final validation.",
    "invalid_trip_date_bounds": "The trip date range is invalid.",
    "invalid_date_bounds": "An itinerary card falls outside the trip date range.",
    "invalid_time_bounds": "A time card contains a time outside the supported day range.",
    "invalid_duration": "An activity has an invalid duration.",
    "activity_end_outside_day": "An activity ends after the supported day boundary.",
    "duplicate_time_value": "Two time cards have the same start time.",
    "schedule_order_mismatch": "Time cards are not in increasing order in the activity lane.",
    "schedule_overlap": "These activities overlap.",
    "activity_without_time": "An activity does not have a paired time card.",
    "time_without_activity": "A time card does not have a paired activity.",
    "missing_duration_evidence": "An activity duration is unknown, so this schedule cannot be fully checked.",
    "walking_distance_unknown": "Required walking-distance evidence is not available for this trip.",
    "required_budget_exceeded": "The current itinerary exceeds a required budget.",
    "required_budget_currency_unverified": "A required budget in another currency cannot be verified with current exchange rates.",
    "route_evidence_unavailable": "Current travel time between activities cannot be verified.",
    "place_closed": "An activity falls outside its verified opening hours.",
    "opening_hours_unverified": "Required opening hours cannot be verified for this activity.",
    "trip_total_unknown": "The total cost cannot be verified from the current activity price evidence.",
    "avoid_tag_evidence_missing": "Activity tags are missing, so a required avoid rule cannot be checked.",
    "dietary_evidence_missing": "Meal dietary evidence is missing for a required dietary rule.",
    "optional_duration_unknown": "An activity has no duration estimate.",
    "optional_price_unknown": "An activity has no price estimate.",
    "optional_place_missing": "An activity has no location listed.",
    "estimated_total_unknown": "A complete itinerary total is not available.",
}


def validate_current_plan(db: Session, trip: Trip, plan: Plan) -> dict[str, object]:
    """Validate current persisted cards and known facts; never inspect UI overlays."""

    activities = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.day_date, PlanItem.position_key, PlanItem.id)
        ).all()
    )
    time_cards = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan.id)
            .order_by(TimeCard.day_date, TimeCard.position_key, TimeCard.id)
        ).all()
    )
    projection = project_workspace(time_cards, activities, plan_id=plan.id)
    issues: list[dict[str, object]] = []
    seen: set[tuple[str, str | None, tuple[str, ...]]] = set()

    def add_issue(
        code: str,
        severity: str,
        *,
        day_date: str | None = None,
        card_ids: tuple[str, ...] | list[str] = (),
        message: str | None = None,
    ) -> None:
        normalized_ids = tuple(sorted(set(card_ids)))
        identity = (code, day_date, normalized_ids)
        if identity in seen:
            return
        seen.add(identity)
        issue: dict[str, object] = {
            "code": code,
            "severity": severity,
            "affected_card_ids": list(normalized_ids),
            "message": message or ISSUE_TEXT[code],
        }
        if day_date is not None:
            issue["day_date"] = day_date
        issues.append(issue)

    def day_text(value) -> str:
        return value.isoformat() if value is not None else ""

    if plan.status != "active":
        add_issue("plan_not_active", "blocking")
    if not activities:
        add_issue("no_active_activities", "blocking")
    if not plan.workspace_cards_initialized:
        add_issue("workspace_not_published", "blocking")
    if plan.needs_refresh:
        add_issue("planning_facts_outdated", "blocking")

    start_date = trip.preferred_start_date
    end_date = trip.preferred_end_date
    if start_date is not None and end_date is not None and end_date < start_date:
        add_issue("invalid_trip_date_bounds", "blocking")
    for card in [*activities, *time_cards]:
        if (
            start_date is not None
            and card.day_date < start_date
        ) or (end_date is not None and card.day_date > end_date):
            add_issue(
                "invalid_date_bounds",
                "blocking",
                day_date=day_text(card.day_date),
                card_ids=[card.id],
            )
    for card in time_cards:
        value = card.time_value
        if not math.isfinite(float(value)) or value < 0 or value >= 24:
            add_issue(
                "invalid_time_bounds",
                "blocking",
                day_date=day_text(card.day_date),
                card_ids=[card.id],
            )
    for item in activities:
        if item.duration_min is not None and item.duration_min < 0:
            add_issue(
                "invalid_duration",
                "blocking",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )

    for issue in schedule_conflicts.advisory_issues(time_cards, activities, projection):
        code = str(issue["code"])
        if code == "schedule_overlap_uncertain":
            add_issue(
                "missing_duration_evidence",
                "blocking",
                day_date=str(issue["day_date"]),
                card_ids=list(issue["affected_card_ids"]),
            )
        else:
            add_issue(
                code,
                "blocking",
                day_date=str(issue["day_date"]),
                card_ids=list(issue["affected_card_ids"]),
            )

    for projection_issue in projection.issues:
        if projection_issue.code == "duplicate_time_value":
            continue  # advisory_issues includes every duplicate card ID.
        add_issue(
            projection_issue.code,
            "blocking",
            day_date=day_text(projection_issue.day_date),
            card_ids=[projection_issue.card_id] if projection_issue.card_id else [],
        )

    activities_by_id = {item.id: item for item in activities}
    time_by_id = {card.id: card for card in time_cards}
    constraints = [
        constraint
        for constraint in load_trip_constraints(db, trip.id)
        if constraint.importance is Importance.REQUIRED
    ]
    required_budget = any(
        row.kind is ConstraintKind.BUDGET_CEILING for row in constraints
    )
    total = plan.estimated_total_per_person
    walk_by_day = {}
    if plan.planning_publication:
        members = list(db.scalars(select(TripMembership.id).where(
            TripMembership.trip_id == trip.id, current_participant_membership_clause())))
        if len(members) != plan.planning_publication.get("participant_count"):
            add_issue("planning_facts_outdated", "blocking")
        lower, upper, _ = published_cost_bounds(activities, projection, plan.currency)
        total = upper
        prefs = list(db.scalars(select(Preference).join(TripMembership,
            TripMembership.id == Preference.trip_membership_id).where(
            TripMembership.trip_id == trip.id, current_participant_membership_clause(),
            Preference.submitted_at.is_not(None), Preference.maximum_budget.is_not(None))))
        required_budget = required_budget or bool(prefs)
        ceilings: list[tuple[float | None, str, bool]] = []
        for p in prefs:
            eff = resolve_effective_budget_for_trip(db, p, plan.currency)
            if eff.conversion_status == "unresolved" or eff.maximum_budget is None:
                add_issue("required_budget_currency_unverified", "blocking")
            else:
                ceilings.append((float(eff.maximum_budget), plan.currency, True))
        for c in constraints:
            if c.kind is ConstraintKind.BUDGET_CEILING:
                ceilings.append((c.params.get("max_total_per_person"), plan.currency, True))
        unknown_budget = False
        for ceiling, currency, _verified in ceilings:
            if currency != plan.currency or ceiling is None:
                unknown_budget = True
            elif lower is not None and lower > ceiling:
                add_issue("required_budget_exceeded", "blocking")
            elif upper is None or upper > ceiling:
                unknown_budget = True
        # The generic constraint engine accepts a scalar. A range crossing a
        # ceiling cannot be evaluated as an exact amount by that engine.
        if unknown_budget:
            add_issue("trip_total_unknown", "blocking", card_ids=[i.id for i in activities])
        times = {r.activity_card_id: r.time_value for r in projection.activities}
        for day in {i.day_date for i in activities}:
            ordered = [i for i in activities if i.day_date == day]
            walking = 0.0
            for a, b in zip(ordered, ordered[1:]):
                route = current_route(a, b, times.get(a.id), times.get(b.id))
                if (not route or a.duration_min is None or times.get(a.id) is None
                        or times.get(b.id) is None or
                        times[a.id] + (a.duration_min + route.get("buffer_min", 0)) / 60
                        + route["duration_sec"] / 3600 > times[b.id] + 1e-6):
                    add_issue("route_evidence_unavailable", "blocking", day_date=day_text(day),
                              card_ids=[a.id, b.id])
                    walking = None
                    break
                distance = route.get("walking_m")
                if distance is None:
                    walking = None
                elif walking is not None:
                    walking += distance / 1000
            walk_by_day[day] = walking
    if not plan.planning_publication:
        submitted_max_prefs = list(db.scalars(select(Preference).join(TripMembership,
            TripMembership.id == Preference.trip_membership_id).where(
            TripMembership.trip_id == trip.id, current_participant_membership_clause(),
            Preference.submitted_at.is_not(None), Preference.maximum_budget.is_not(None))))
        if submitted_max_prefs:
            required_budget = True
            for p in submitted_max_prefs:
                eff = resolve_effective_budget_for_trip(db, p, plan.currency)
                if eff.conversion_status == "unresolved" or eff.maximum_budget is None:
                    add_issue("required_budget_currency_unverified", "blocking")
                elif total is not None and total > float(eff.maximum_budget):
                    add_issue("required_budget_exceeded", "blocking")
    if required_budget and total is None and not plan.planning_publication:
        add_issue(
            "trip_total_unknown",
            "blocking",
            card_ids=[item.id for item in activities],
        )
    elif not required_budget and total is None:
        add_issue("estimated_total_unknown", "warning")

    for entry in projection.activities:
        item = activities_by_id.get(entry.activity_card_id)
        if item is None:
            continue
        time_card = time_by_id.get(entry.time_card_id or "")
        start_hour = float(time_card.time_value) if time_card is not None else None
        if plan.planning_publication:
            opening = current_opening_status(item, start_hour)
            if opening is OpeningHoursStatus.CLOSED:
                add_issue("place_closed", "blocking", day_date=day_text(item.day_date), card_ids=[item.id])
            elif opening is OpeningHoursStatus.UNKNOWN:
                add_issue("opening_hours_unverified", "blocking", day_date=day_text(item.day_date), card_ids=[item.id])
        if (
            start_hour is not None
            and item.duration_min is not None
            and start_hour + item.duration_min / 60 > 24
        ):
            add_issue(
                "activity_end_outside_day",
                "blocking",
                day_date=day_text(item.day_date),
                card_ids=[item.id, time_card.id],
            )
        item_view = ItemView(
            id=item.id,
            day_date=item.day_date,
            start_hour=start_hour,
            duration_min=item.duration_min,
            price_per_person=item.price_per_person,
            tags=frozenset(item.tags or ()),
            dietary_tags=frozenset(item.dietary_tags or ()),
            is_meal=item.is_meal,
            settledness=Settledness(item.settledness),
        )
        change = ProposedChange(
            before=item_view,
            after=item_view,
            day_walk_km_after=walk_by_day.get(item.day_date),
            trip_total_after=None if plan.planning_publication else total,
            requested_by_membership_id="",
        )
        for constraint in constraints:
            if constraint.kind is ConstraintKind.WALK_LIMIT and walk_by_day.get(item.day_date) is None:
                add_issue(
                    "walking_distance_unknown",
                    "blocking",
                    day_date=day_text(item.day_date),
                    card_ids=[
                        row.activity_card_id
                        for row in projection.activities
                        if row.day_date == item.day_date
                    ],
                )
                continue
            if constraint.kind is ConstraintKind.TIME_WINDOW:
                latest = constraint.params.get("latest_hour")
                if latest is not None and start_hour is not None and item.duration_min is None:
                    add_issue(
                        "missing_duration_evidence",
                        "blocking",
                        day_date=day_text(item.day_date),
                        card_ids=[item.id, time_card.id] if time_card else [item.id],
                    )
                    continue
            if constraint.kind is ConstraintKind.AVOID_TAG and not item.tags:
                add_issue(
                    "avoid_tag_evidence_missing",
                    "blocking",
                    day_date=day_text(item.day_date),
                    card_ids=[item.id],
                )
                continue
            if constraint.kind is ConstraintKind.DIETARY and item.is_meal and not item.dietary_tags:
                add_issue(
                    "dietary_evidence_missing",
                    "blocking",
                    day_date=day_text(item.day_date),
                    card_ids=[item.id],
                )
                continue
            if violates(constraint, change):
                affected = [item.id]
                if time_card is not None:
                    affected.append(time_card.id)
                add_issue(
                    constraint.kind.value,
                    "blocking",
                    day_date=day_text(item.day_date),
                    card_ids=affected,
                    message=SAFE_TEXT[constraint.kind],
                )

        if item.duration_min is None and not any(
            row.code == "missing_duration_evidence"
            and item.id in row.affected_card_ids
            for row in projection.issues
        ):
            add_issue(
                "optional_duration_unknown",
                "warning",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )
        if item.price_per_person is None:
            add_issue(
                "optional_price_unknown",
                "warning",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )
        if not item.place:
            add_issue(
                "optional_place_missing",
                "warning",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )

    issues.sort(
        key=lambda issue: (
            str(issue.get("day_date", "")),
            str(issue["severity"]),
            str(issue["code"]),
            tuple(issue["affected_card_ids"]),
        )
    )
    blocking = [row for row in issues if row["severity"] == "blocking"]
    warnings = [row for row in issues if row["severity"] == "warning"]
    missing = [
        row
        for row in blocking
        if row["code"] in {
            "workspace_not_published",
            "planning_facts_outdated",
            "missing_duration_evidence",
            "walking_distance_unknown",
            "trip_total_unknown",
            "avoid_tag_evidence_missing",
            "dietary_evidence_missing",
        }
    ]
    return {
        "plan_id": plan.id,
        "itinerary_revision": plan.itinerary_revision,
        "validation_status": "blocked" if blocking else "passed",
        "issues": issues,
        "blocking_issues": blocking,
        "warnings": warnings,
        "missing_required_evidence": missing,
        "validated_at": datetime.now(timezone.utc).isoformat(),
    }


def export_projection(db: Session, plan: Plan) -> tuple[WorkspaceProjection, list[PlanItem], list[TimeCard]]:
    """Capture the exact persisted card projection used by validation/export."""

    activities = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.day_date, PlanItem.position_key, PlanItem.id)
        ).all()
    )
    time_cards = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan.id)
            .order_by(TimeCard.day_date, TimeCard.position_key, TimeCard.id)
        ).all()
    )
    return project_workspace(time_cards, activities, plan_id=plan.id), activities, time_cards
