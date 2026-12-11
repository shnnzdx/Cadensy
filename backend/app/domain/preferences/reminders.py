"""Private preference-collection reminders sent by the trip organizer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import TripMembership, UpdateNotice

REMIND_COOLDOWN = timedelta(hours=24)


class OrganizerOnly(Exception):
    """Organizer-only action."""


class NothingToDo(Exception):
    """Target membership is missing or already submitted."""


class TooSoonToRemind(Exception):
    """Member was already reminded within the cooldown window."""


def remind(db: Session, organizer: TripMembership, target_id: str) -> UpdateNotice:
    """Send a private preference reminder to one member (at most once per 24h)."""
    if organizer.role != "organizer":
        raise OrganizerOnly("Only the organizer can do this")
    target = db.get(TripMembership, target_id)
    if target is None or target.trip_id != organizer.trip_id:
        raise NothingToDo("Member not found")
    if target.status == "preferences_submitted":
        raise NothingToDo("This member has already submitted")

    recent = db.scalar(
        select(UpdateNotice)
        .where(
            UpdateNotice.trip_id == organizer.trip_id,
            UpdateNotice.recipient_membership_id == target_id,
            UpdateNotice.kind == "reminder",
        )
        .order_by(UpdateNotice.created_at.desc())
    )
    if recent is not None and recent.created_at > datetime.now(timezone.utc) - REMIND_COOLDOWN:
        raise TooSoonToRemind("This member was reminded in the last 24 hours")

    notice = UpdateNotice(
        trip_id=organizer.trip_id,
        recipient_membership_id=target_id,
        kind="reminder",
        title="Your preferences are still open",
        body=(
            "The plan is checked against what everyone needs. Yours is not in yet, "
            "so nothing of yours is being protected."
        ),
    )
    db.add(notice)
    db.flush()
    return notice
