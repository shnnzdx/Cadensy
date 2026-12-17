"""Final-plan approval and the early-close write.

Readiness is a read of existing rows. It does not settle rounds, resolve
proposals, or change the decision engine.

A PlanItem counts toward readiness when it belongs to the selected plan and
``settledness != 'removed'``. PlanItem has no soft-delete, quarantine, or
non-itinerary flag. An open decision is ``DecisionRound.status == 'open'``.
A pending proposal is ``ChangeProposal.status == 'waiting_affected_members'``.

Close is written only when G-1 holds: an HMAC invite exists, at least two
current participants include a non-organizer, and every current participant
has an approval bound to the locked ``plan.itinerary_revision``. Join does
not call this module.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ...db.models import (
    FinalPlanApproval,
    Plan,
    PlanItem,
    Trip,
    TripMembership,
    new_id,
)
from ..plans.current_plan import current_plan_for_trip
from ..membership_policy import is_current_participant
from .final_validation import validate_current_plan


REASON_TEXT = {
    "plan_not_active": "The plan is not active.",
    "no_plan_items": "The itinerary has no items yet.",
    "open_decision_round": "A decision round is still open.",
    "pending_change_proposal": "A change proposal is still pending.",
    "final_validation_blocked": "The current itinerary has unresolved validation issues.",
}


class FinalPlanNotParticipant(Exception):
    """The caller is not a current participant of this trip."""


class FinalPlanClosed(Exception):
    """final_plan_approved_at is already set. No further approval write."""


class FinalPlanStale(Exception):
    """The client revision is not the locked itinerary_revision."""


class FinalPlanNotReady(Exception):
    def __init__(self, reasons: list[str], message: str) -> None:
        super().__init__(message)
        self.reasons = reasons
        self.message = message


def readiness(db: Session, plan: Plan | None) -> tuple[bool, list[str], str]:
    """Read-only. ``plan`` may be None when the trip has no plan row."""

    reasons: list[str] = []
    if plan is None or plan.status != "active":
        reasons.append("plan_not_active")
    if plan is None or not _has_valid_item(db, plan.id):
        reasons.append("no_plan_items")
    message = " ".join(REASON_TEXT[reason] for reason in reasons)
    return (not reasons, reasons, message)


def read_final_plan(db: Session, trip_id: str, membership: TripMembership) -> dict:
    trip = _require_participant_trip(db, trip_id, membership)
    plan = _selected_plan(db, trip.id, lock=False)
    ready, reasons, message = readiness(db, plan)
    revision = plan.itinerary_revision if plan is not None else 0
    status = _status_body(db, trip, plan, membership, revision, ready, reasons, message, None)
    if status["approval_complete"] and plan is not None:
        status["validation"] = validate_current_plan(db, trip, plan)
    return status


def lock_finalization_context(
    db: Session, trip_id: str, membership: TripMembership
) -> tuple[Trip, TripMembership, Plan | None, dict]:
    """Lock the trip and electorate before an authoritative validation/export read."""

    trip = _lock_trip(db, trip_id)
    members = _lock_memberships(db, trip.id)
    current = next((row for row in members if row.id == membership.id), None)
    if current is None or current.trip_id != trip.id or not is_current_participant(current):
        raise FinalPlanNotParticipant("Only a current participant can view the final plan")
    plan = _selected_plan(db, trip.id, lock=True)
    ready, reasons, message = readiness(db, plan)
    revision = plan.itinerary_revision if plan is not None else 0
    status = _status_body(db, trip, plan, current, revision, ready, reasons, message, None)
    if status["approval_complete"] and plan is not None:
        status["validation"] = validate_current_plan(db, trip, plan)
    return trip, current, plan, status


def approve_final_plan(
    db: Session, trip_id: str, membership: TripMembership, plan_id: str, itinerary_revision: int
) -> dict:
    trip = _lock_trip(db, trip_id)
    # The request identity was read before this lock. Re-read it while the
    # trip lock is held so a removal or quarantine that committed during the
    # wait is visible. The non-participant error is the same either way.
    current = _locked_caller(db, trip.id, membership.id)
    if current is None or not is_current_participant(current):
        raise FinalPlanNotParticipant("Only a current participant can approve the final plan")
    plan = _selected_plan(db, trip.id, lock=True)
    ready, reasons, message = readiness(db, plan)
    if not ready:
        raise FinalPlanNotReady(reasons, message)
    assert plan is not None
    if plan.id != plan_id or plan.itinerary_revision != itinerary_revision:
        raise FinalPlanStale("final_plan_stale")
    if plan.planning_publication:
        validation = validate_current_plan(db, trip, plan)
        # A temporary schedule overlap can be approved as a human decision.
        # Export still requires fresh passing validation. Other publication
        # evidence failures retain the existing approval gate.
        codes = {issue['code'] for issue in validation['blocking_issues']}
        overlap = 'schedule_overlap' in codes and codes <= {
            'schedule_overlap', 'route_evidence_unavailable', 'trip_total_unknown',
            'opening_hours_unverified',
        }
        if validation['validation_status'] != 'passed' and not overlap:
            raise FinalPlanNotReady(['final_validation_blocked'], REASON_TEXT['final_validation_blocked'])
    now = datetime.now(timezone.utc)
    statement = pg_insert(FinalPlanApproval).values(
        id=new_id(),
        trip_id=trip.id,
        membership_id=current.id,
        approved_at=now,
        bound_plan_id=plan.id,
        bound_itinerary_revision=plan.itinerary_revision,
    )
    statement = statement.on_conflict_do_update(
        constraint="uq_final_plan_approval_trip_membership",
        set_={
            "bound_plan_id": statement.excluded.bound_plan_id,
            "bound_itinerary_revision": statement.excluded.bound_itinerary_revision,
            "approved_at": statement.excluded.approved_at,
        },
    )
    db.execute(statement)
    db.flush()
    maybe_close_final_plan(db, trip)
    db.refresh(trip)
    ready, reasons, message = readiness(db, plan)
    status = _status_body(
        db,
        trip,
        plan,
        current,
        plan.itinerary_revision,
        ready,
        reasons,
        message,
        None,
    )
    if status["approval_complete"]:
        status["validation"] = validate_current_plan(db, trip, plan)
    return {
        "approved": True,
        "membership_id": membership.id,
        "bound_plan_id": plan.id,
        "bound_itinerary_revision": plan.itinerary_revision,
        "itinerary_revision": plan.itinerary_revision,
        "approval_complete": status["approval_complete"],
        "invite_closed": status["invite_closed"],
        "final_plan_approved": status["approval_complete"],
        "final_plan_approved_at": _iso(trip.final_plan_approved_at),
    }


def maybe_close_final_plan(db: Session, trip: Trip) -> bool:
    """Write early close when G-1 holds. Caller already holds the trip lock."""

    # Invitation closure is a one-time lifecycle event, independent from the
    # current Plan/revision approval state. Later re-approval must not rewrite
    # the historical timestamp or reopen/reclose the invite.
    if trip.first_invite_created_at is None or trip.final_plan_approved_at is not None:
        return False
    plan = _selected_plan(db, trip.id, lock=True)
    if plan is None:
        return False
    participants = [
        row for row in _lock_memberships(db, trip.id) if is_current_participant(row)
    ]
    if len(participants) < 2 or not any(row.role != "organizer" for row in participants):
        return False
    approvals = {
        row.membership_id: row
        for row in db.scalars(
            select(FinalPlanApproval).where(FinalPlanApproval.trip_id == trip.id)
        )
    }
    revision = plan.itinerary_revision
    if not all(
        (approval := approvals.get(row.id)) is not None
        and approval.bound_plan_id == plan.id
        and approval.bound_itinerary_revision == revision
        for row in participants
    ):
        return False
    trip.final_plan_approved_at = datetime.now(timezone.utc)
    db.flush()
    return True


def _status_body(
    db: Session,
    trip: Trip,
    plan: Plan | None,
    membership: TripMembership,
    revision: int,
    ready: bool,
    reasons: list[str],
    message: str,
    validation: dict[str, object] | None,
) -> dict:
    participants = [
        row
        for row in db.scalars(
            select(TripMembership)
            .where(TripMembership.trip_id == trip.id)
            .order_by(TripMembership.id)
        )
        if is_current_participant(row)
    ]
    approvals = {
        row.membership_id: row
        for row in db.scalars(
            select(FinalPlanApproval).where(FinalPlanApproval.trip_id == trip.id)
        )
    }
    own = approvals.get(membership.id)
    approved_current = 0
    anonymous = []
    for row in participants:
        approval = approvals.get(row.id)
        if (
            approval is not None
            and plan is not None
            and approval.bound_plan_id == plan.id
            and approval.bound_itinerary_revision == revision
        ):
            state = "approved_current"
            approved_current += 1
        elif approval is not None:
            state = "approved_earlier"
        else:
            state = "not_approved"
        anonymous.append({"role": row.role, "approval_state": state})
    complete = bool(participants) and approved_current == len(participants)
    return {
        "plan_id": plan.id if plan is not None else None,
        "itinerary_revision": revision,
        "ready": ready,
        "reasons": reasons,
        "message": message,
        "self_approved": (
            own is not None
            and plan is not None
            and own.bound_plan_id == plan.id
            and own.bound_itinerary_revision == revision
        ),
        "self_bound_itinerary_revision": own.bound_itinerary_revision if own else None,
        "self_bound_plan_id": own.bound_plan_id if own else None,
        "approved_current_count": approved_current,
        "current_participant_count": len(participants),
        "participants": anonymous,
        "approval_complete": complete,
        "invite_closed": trip.final_plan_approved_at is not None,
        "final_plan_approved": complete,
        "final_plan_approved_at": _iso(trip.final_plan_approved_at),
        "validation": validation if complete else None,
    }


def _has_valid_item(db: Session, plan_id: str) -> bool:
    item_id = db.scalar(
        select(PlanItem.id)
        .where(PlanItem.plan_id == plan_id, PlanItem.settledness != "removed")
        .limit(1)
    )
    return item_id is not None



def _require_participant_trip(db: Session, trip_id: str, membership: TripMembership) -> Trip:
    trip = db.get(Trip, trip_id)
    if trip is None:
        raise FinalPlanNotParticipant("Trip not found")
    if membership.trip_id != trip_id or not is_current_participant(membership):
        raise FinalPlanNotParticipant("Only a current participant can view the final plan")
    return trip


def _lock_trip(db: Session, trip_id: str) -> Trip:
    trip = db.scalar(
        select(Trip)
        .where(Trip.id == trip_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if trip is None:
        raise FinalPlanNotParticipant("Trip not found")
    return trip


def _locked_caller(db: Session, trip_id: str, membership_id: str) -> TripMembership | None:
    locked = _lock_memberships(db, trip_id)
    return next((row for row in locked if row.id == membership_id), None)


def _lock_memberships(db: Session, trip_id: str) -> list[TripMembership]:
    return list(
        db.scalars(
            select(TripMembership)
            .where(TripMembership.trip_id == trip_id)
            .order_by(TripMembership.id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).all()
    )


def _selected_plan(db: Session, trip_id: str, *, lock: bool) -> Plan | None:
    return current_plan_for_trip(db, trip_id, lock=lock)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()
