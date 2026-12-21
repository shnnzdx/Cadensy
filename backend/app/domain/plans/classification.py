"""Deterministic read-only constraint and schedule classification for plan edits."""

from __future__ import annotations

from datetime import date
from dataclasses import replace
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import MemberConstraint, PlanItem, Preference, Trip, TripMembership, TimeCard
from ..constraints.engine import classify
from ..constraints.types import (
    Classification,
    Constraint,
    ConstraintKind,
    Importance,
    ItemView,
    Path,
    ProposedChange,
    Settledness,
)
from ..destination_knowledge.fx import resolve_effective_budget_for_trip
from ..membership_policy import current_participant_membership_clause
from ..trips.probing_defense import public_category_for_code

# Generated itineraries do not always carry a duration. The planner already
# treats a missing one as 90 minutes, so overlap detection uses the same
# assumption instead of silently skipping the block it cannot measure.
DEFAULT_BLOCK_MINUTES = 90
_AUTO_TRIP_TOTAL = object()

_VIEW_FIELDS = {
    "day_date",
    "start_hour",
    "duration_min",
    "price_per_person",
    "tags",
    "dietary_tags",
    "is_meal",
}


def _view(item: PlanItem, **overrides) -> ItemView:
    settledness = item.settledness
    if settledness not in {member.value for member in Settledness}:
        settledness = Settledness.LOOSE.value
    base = dict(
        id=item.id,
        day_date=item.day_date,
        start_hour=item.start_hour,
        duration_min=item.duration_min,
        price_per_person=item.price_per_person,
        tags=frozenset(item.tags or ()),
        dietary_tags=frozenset(item.dietary_tags or ()),
        is_meal=item.is_meal,
        settledness=Settledness(settledness),
    )
    base.update(overrides)
    return ItemView(**base)


def _constraint_params(row: MemberConstraint) -> dict:
    """Convert the JSON storage shape into the engine's typed date values."""
    params = dict(row.params or {})
    if row.kind == ConstraintKind.DATE_RANGE.value:
        for key in ("start", "end"):
            value = params.get(key)
            if isinstance(value, str):
                params[key] = date.fromisoformat(value)
    return params


def load_trip_constraints(
    db: Session,
    trip_id: str,
    *,
    include_preferences: bool = False,
    trip_currency: str | None = None,
) -> list[Constraint]:
    """Read the group's hard constraints without touching private wording."""
    rows = db.scalars(
        select(MemberConstraint)
        .join(TripMembership, TripMembership.id == MemberConstraint.trip_membership_id)
        .where(
            TripMembership.trip_id == trip_id,
            current_participant_membership_clause(),
        )
    ).all()
    result = [
        Constraint(
            id=row.id,
            membership_id=row.trip_membership_id,
            kind=ConstraintKind(row.kind),
            importance=Importance(row.importance),
            params=_constraint_params(row),
        )
        for row in rows
    ]
    if include_preferences:
        currency = (trip_currency or "USD").strip().upper()
        prefs = db.scalars(
            select(Preference)
            .join(TripMembership, TripMembership.id == Preference.trip_membership_id)
            .where(
                TripMembership.trip_id == trip_id,
                current_participant_membership_clause(),
                Preference.submitted_at.is_not(None),
            )
        ).all()
        for pref in prefs:
            if pref.maximum_budget is not None and pref.maximum_budget >= 0:
                eff = resolve_effective_budget_for_trip(db, pref, currency)
                if (
                    eff.conversion_status in ("same_currency", "resolved")
                    and eff.maximum_budget is not None
                ):
                    result.append(
                        Constraint(
                            id=f"pref-budget-{pref.trip_membership_id}",
                            membership_id=pref.trip_membership_id,
                            kind=ConstraintKind.BUDGET_CEILING,
                            importance=Importance.REQUIRED,
                            params={"max_total_per_person": float(eff.maximum_budget)},
                        )
                    )
            if pref.available_start_date is not None or pref.available_end_date is not None:
                params: dict[str, object] = {}
                if pref.available_start_date is not None:
                    params["start"] = pref.available_start_date
                if pref.available_end_date is not None:
                    params["end"] = pref.available_end_date
                result.append(
                    Constraint(
                        id=f"pref-dates-{pref.trip_membership_id}",
                        membership_id=pref.trip_membership_id,
                        kind=ConstraintKind.DATE_RANGE,
                        importance=Importance.REQUIRED,
                        params=params,
                    )
                )
    return result


def trip_required_categories(
    db: Session, trip_id: str, *, trip_currency: str | None = None
) -> frozenset[str]:
    """Return the set of public constraint categories active for this trip."""
    categories: set[str] = set()
    for constraint in load_trip_constraints(
        db, trip_id, include_preferences=True, trip_currency=trip_currency
    ):
        if constraint.importance is not Importance.REQUIRED:
            continue
        category = public_category_for_code(constraint.kind.value)
        if category:
            categories.add(category)
    return frozenset(categories)


def _is_remove_patch(patch: dict | None) -> bool:
    return bool((patch or {}).get("remove"))


def _changed_item_window(item: PlanItem, patch: dict) -> tuple[date, float, float]:
    day_date = patch.get("day_date", item.day_date)
    start_hour = float(patch.get("start_hour", item.start_hour))
    duration_value = patch.get("duration_min", item.duration_min)
    duration_min = int(duration_value) if duration_value is not None else DEFAULT_BLOCK_MINUTES
    return day_date, start_hour, start_hour + duration_min / 60


def _overlaps(left_start: float, left_end: float, right_start: float, right_end: float) -> bool:
    return left_start < right_end and left_end > right_start


def _schedule_conflict_item(db: Session, item: PlanItem, patch: dict) -> PlanItem | None:
    if _is_remove_patch(patch):
        return None
    day_date, start_hour, end_hour = _changed_item_window(item, patch)
    peers = db.scalars(
        select(PlanItem)
        .where(
            PlanItem.plan_id == item.plan_id,
            PlanItem.id != item.id,
            PlanItem.settledness != "removed",
            PlanItem.day_date == day_date,
        )
        .order_by(PlanItem.start_hour)
    ).all()
    for peer in peers:
        peer_end = peer.start_hour + (peer.duration_min or DEFAULT_BLOCK_MINUTES) / 60
        if _overlaps(start_hour, end_hour, peer.start_hour, peer_end):
            return peer
    return None


def _schedule_conflict_classification(conflict: PlanItem) -> Classification:
    return Classification(
        path=Path.ROUND,
        headline="This time already has another plan",
        detail=(
            f"{conflict.title} is already scheduled at this time. Choose an open "
            "slot instead of overlapping two activities."
        ),
        reason_code="schedule_conflict",
    )


def _with_reason_code(verdict: Classification, *, booked: bool) -> Classification:
    if verdict.reason_code:
        return verdict
    has_required = any(c.id == "required" and c.hit for c in verdict.checks) or bool(
        verdict.findings
    )
    if has_required:
        code = "required_constraint"
    elif verdict.path is Path.CONFIRM and booked:
        code = "booked_item"
    elif verdict.path is Path.NOTICE:
        code = "direct_edit"
    else:
        code = "needs_review"
    return Classification(
        path=verdict.path,
        headline=verdict.headline,
        detail=verdict.detail,
        checks=verdict.checks,
        findings=verdict.findings,
        reason_code=code,
    )


def _projected_walking_after(db: Session, item: PlanItem, patch: dict):
    """Recheck verified transfer facts, retaining unaffected lower bounds.

    A route-changing edit may invalidate evidence without synchronously
    fetching routes. Such unknowns remain editable (Final Plan validation
    will block approval) but a known above-limit transfer is still a conflict.
    """
    from .published_evidence import walking_facts_by_day
    from .workspace_cards import project_workspace
    from ..constraints.walking import DayWalking

    items = list(db.scalars(select(PlanItem).where(
        PlanItem.plan_id == item.plan_id, PlanItem.settledness != "removed")))
    times = list(db.scalars(select(TimeCard).where(TimeCard.plan_id == item.plan_id)))
    projection = project_workspace(times, items, plan_id=item.plan_id)
    day = patch.get("day_date", item.day_date)
    # Model a tiny prospective view, never mutate the ORM rows.
    fields = ("id", "day_date", "duration_min", "place", "lat", "lng",
              "planning_evidence", "incoming_route", "position_key", "title", "price_per_person")
    changed = {f: patch[f] for f in fields if f in patch}
    edited = SimpleNamespace(**{f: changed.get(f, getattr(item, f)) for f in fields})
    if any(f in changed and changed[f] != getattr(item, f)
           for f in ("place", "lat", "lng", "title", "price_per_person")):
        # Mirror the established evidence invalidation event.
        edited.planning_evidence = None
        edited.incoming_route = None
    remove = _is_remove_patch(patch)
    items = [edited if row.id == item.id else row for row in items if not (remove and row.id == item.id)]
    rows = [replace(row, day_date=day, time_value=patch.get("start_hour", row.time_value))
            if row.activity_card_id == item.id else row
            for row in projection.activities if not (remove and row.activity_card_id == item.id)]
    # Before a reschedule commits the activity may move in the time
    # sequence. Unbound routes across the new adjacency become unknown.
    if "start_hour" in patch or "day_date" in patch:
        rows.sort(key=lambda row: (row.day_date, row.time_value if row.time_value is not None else 99,
                                   row.activity_position_key, row.activity_card_id))
    facts = walking_facts_by_day(items, replace(projection, activities=tuple(rows)))
    return facts.get(day, DayWalking.from_transfers(()))


def classify_change(
    db: Session,
    item: PlanItem,
    patch: dict,
    actor_membership_id: str,
    trip_total_after: float | None | object = _AUTO_TRIP_TOTAL,
    day_walk_km_after: float | None = 0.0,
    *,
    check_schedule: bool = True,
) -> Classification:
    """Read-only deterministic classification of a proposed item patch."""
    plan = item.plan
    trip = db.get(Trip, plan.trip_id)
    constraints = load_trip_constraints(db, trip.id, include_preferences=True,
        trip_currency=plan.currency or (trip.currency if trip else "USD"))
    walking = (_projected_walking_after(db, item, patch)
               if any(c.kind is ConstraintKind.WALK_LIMIT and c.importance is Importance.REQUIRED
                      for c in constraints) else None)
    change = ProposedChange(
        before=_view(item),
        after=_view(item, **{k: v for k, v in patch.items() if k in _VIEW_FIELDS}),
        day_walk_km_after=day_walk_km_after,
        trip_total_after=(
            trip_total_after
            if trip_total_after is not _AUTO_TRIP_TOTAL
            else plan.estimated_total_per_person
        ),
        requested_by_membership_id=actor_membership_id,
        day_walking_after=walking,
    )
    verdict = _with_reason_code(
        classify(
            change,
            constraints,
        ),
        booked=(item.settledness == "booked"),
    )
    # Never allow schedule-conflict handling to mask a required-constraint finding.
    if check_schedule and verdict.reason_code != "required_constraint":
        conflict = _schedule_conflict_item(db, item, patch)
        if conflict is not None:
            return _schedule_conflict_classification(conflict)
    return verdict
