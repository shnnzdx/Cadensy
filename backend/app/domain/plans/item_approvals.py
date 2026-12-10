"""Small A2 service for current-version item approval and edit protection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ...db.models import ItemApproval, Plan, PlanItem, TripMembership
from ..membership_policy import current_participant_membership_clause, is_current_participant


class ItemApprovalError(Exception):
    pass


class ItemApprovalNotFound(ItemApprovalError):
    pass


class ItemApprovalStaleVersion(ItemApprovalError):
    def __init__(self, current: int):
        self.current = current
        super().__init__("This activity changed. Refresh before approving it.")


class ItemApprovalLocked(ItemApprovalError):
    pass


@dataclass(frozen=True)
class ApprovalState:
    count: int
    eligible_member_count: int
    threshold: int
    approved_by_me: bool
    protected: bool
    reason: str | None

    def approval_out(self) -> dict[str, object]:
        return {
            "count": self.count,
            "eligible_member_count": self.eligible_member_count,
            "threshold": self.threshold,
            "approved_by_me": self.approved_by_me,
        }

    def protection_out(self) -> dict[str, object]:
        return {"protected": self.protected, "reason": self.reason}


def _eligible_members(db: Session, trip_id: str, *, lock: bool) -> list[TripMembership]:
    statement = (
        select(TripMembership)
        .where(TripMembership.trip_id == trip_id, current_participant_membership_clause())
        .order_by(TripMembership.id)
    )
    if lock:
        statement = statement.with_for_update()
    return list(db.scalars(statement).all())


def _approvals(db: Session, item: PlanItem, *, lock: bool) -> list[ItemApproval]:
    statement = (
        select(ItemApproval)
        .where(
            ItemApproval.plan_item_id == item.id,
            ItemApproval.item_content_version == item.content_version,
        )
        .order_by(ItemApproval.trip_membership_id)
    )
    if lock:
        statement = statement.with_for_update()
    return list(db.scalars(statement).all())


def state_for_item(
    db: Session,
    item: PlanItem,
    *,
    actor_membership_id: str | None,
    lock: bool = False,
) -> ApprovalState:
    """Return the public state using only current eligible members.

    A stored timestamp makes an already-formed consensus durable.  Before that
    point, current membership changes are reflected in the strict-majority
    calculation without turning a single-person trip into a consensus.
    """

    trip_id = item.plan.trip_id
    members = _eligible_members(db, trip_id, lock=lock)
    member_ids = {member.id for member in members}
    approvals = _approvals(db, item, lock=lock)
    approval_ids = {row.trip_membership_id for row in approvals if row.trip_membership_id in member_ids}
    eligible_count = len(members)
    threshold = eligible_count // 2 + 1
    has_current_majority = eligible_count > 1 and len(approval_ids) >= threshold
    if item.settledness == "booked":
        reason = "actual_booking"
    elif item.settledness == "settled":
        reason = "settled_item"
    elif item.consensus_protected_at is not None or has_current_majority:
        reason = "majority_consensus"
    else:
        reason = None
    return ApprovalState(
        count=len(approval_ids),
        eligible_member_count=eligible_count,
        threshold=threshold,
        approved_by_me=actor_membership_id in approval_ids,
        protected=reason is not None,
        reason=reason,
    )


def approve_item(
    db: Session,
    *,
    item_id: str,
    actor_membership_id: str,
    item_content_version: int,
    approved: bool,
) -> tuple[PlanItem, ApprovalState, bool]:
    """Set the actor's approval state once, atomically and safely on retry."""

    # Match A1's Plan-before-item serialization order.  The initial read is
    # only used to discover the Plan; the locked item is re-read below.
    discovered = db.get(PlanItem, item_id)
    if discovered is None:
        raise ItemApprovalNotFound("Activity not found")
    plan = db.scalar(select(Plan).where(Plan.id == discovered.plan_id).with_for_update())
    if plan is None:
        raise ItemApprovalNotFound("Plan not found")
    item = db.scalar(
        select(PlanItem)
        .where(PlanItem.id == item_id, PlanItem.plan_id == plan.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if item is None or item.settledness == "removed":
        raise ItemApprovalNotFound("Activity not found")
    members = _eligible_members(db, plan.trip_id, lock=True)
    actor = next((member for member in members if member.id == actor_membership_id), None)
    if actor is None or not is_current_participant(actor):
        raise ItemApprovalNotFound("Activity not found")
    if item.content_version != item_content_version:
        raise ItemApprovalStaleVersion(item.content_version)

    existing = _approvals(db, item, lock=True)
    by_member = {row.trip_membership_id: row for row in existing}
    previous = state_for_item(db, item, actor_membership_id=actor.id, lock=False)
    if item.consensus_protected_at is not None:
        # Explicit retry of an already true state is safe; no interaction may
        # withdraw or add approvals after consensus is locked.
        if approved and actor.id in by_member:
            return item, previous, False
        raise ItemApprovalLocked("This activity already has group consensus.")

    changed = False
    if approved and actor.id not in by_member:
        db.add(
            ItemApproval(
                plan_item_id=item.id,
                trip_membership_id=actor.id,
                item_content_version=item.content_version,
            )
        )
        changed = True
    elif not approved and actor.id in by_member:
        db.delete(by_member[actor.id])
        changed = True
    if changed:
        db.flush()
    state = state_for_item(db, item, actor_membership_id=actor.id, lock=False)
    if state.reason == "majority_consensus" and item.consensus_protected_at is None:
        item.consensus_protected_at = datetime.now(timezone.utc)
        # The newly protected edit permission is part of the plan snapshot.
        plan.revision += 1
        db.flush()
        state = state_for_item(db, item, actor_membership_id=actor.id, lock=False)
    return item, state, changed


def persist_majority_protection_after_membership_change(
    db: Session, *, plan: Plan | None
) -> None:
    """Persist consensus newly reached after a protected roster change.

    The membership transaction already owns the Trip, roster and Plan locks and
    advances the Plan revision once.  This helper therefore only locks active
    items and makes the derived protection durable; it deliberately does not
    advance another revision.  Trips without a Plan yet are a no-op.
    """

    if plan is None:
        return

    items = db.scalars(
        select(PlanItem)
        .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
        .order_by(PlanItem.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    ).all()
    for item in items:
        if item.consensus_protected_at is not None:
            continue
        state = state_for_item(db, item, actor_membership_id=None, lock=True)
        if state.reason == "majority_consensus":
            item.consensus_protected_at = datetime.now(timezone.utc)
    db.flush()


def invalidate_for_content_change(db: Session, item: PlanItem) -> None:
    """Discard only this item's old approvals after a material content edit."""

    db.execute(delete(ItemApproval).where(ItemApproval.plan_item_id == item.id))
    item.content_version += 1
    item.consensus_protected_at = None
