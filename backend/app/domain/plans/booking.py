"""Organizer-only booking state transitions for itinerary items."""

from __future__ import annotations

from sqlalchemy.orm import Session

from ...db.models import PlanItem, Trip, TripMembership, UpdateNotice
from ..constraints.types import Settledness
from .helpers import log_plan_change


class WrongTrip(Exception):
    """Caller attempted to operate on an item from another trip."""


class BookingOrganizerRequired(Exception):
    """Only the trip organizer may mark or unmark an actual booking."""


class BookingRemovedItem(Exception):
    """A removed activity cannot be marked booked."""


def set_booking_status(
    db: Session, item: PlanItem, membership: TripMembership, booked: bool
) -> PlanItem:
    """Mark an item as booked or remove its booking marker.

    Removing the booking marker returns ``settledness`` to ``loose`` while
    retaining any independently applicable governance protection (such as
    ``consensus_protected_at``).
    """
    trip = db.get(Trip, item.plan.trip_id)
    if membership.trip_id != trip.id:
        raise WrongTrip("Membership does not belong to this trip")

    return set_booking_status_for_actor(
        db,
        item,
        trip_id=trip.id,
        actor_membership_id=membership.id,
        booked=booked,
    )


def set_booking_status_for_actor(
    db: Session,
    item: PlanItem,
    *,
    trip_id: str,
    actor_membership_id: str,
    booked: bool,
) -> PlanItem:
    """Apply booking state changes for an already-scoped actor."""
    actor = db.get(TripMembership, actor_membership_id)
    if actor is None or actor.trip_id != trip_id or actor.role != "organizer":
        raise BookingOrganizerRequired("Only the organizer can manage bookings")
    if item.settledness == "removed":
        raise BookingRemovedItem("A removed activity cannot be booked")

    before = item.settledness
    after = Settledness.BOOKED.value if booked else Settledness.LOOSE.value
    if before == after:
        return item

    item.settledness = after
    patch = {"settledness": after}
    log_plan_change(db, item, "booking", patch, actor_membership_id=actor_membership_id)
    db.add(
        UpdateNotice(
            trip_id=trip_id,
            plan_item_id=item.id,
            kind="plan",
            title=f"{item.title} booking {'added' if booked else 'removed'}",
            body=(
                "This block is now marked as a confirmed booking."
                if booked
                else "The booking marker was removed; the plan itself is still kept."
            ),
        )
    )
    db.flush()
    return item
