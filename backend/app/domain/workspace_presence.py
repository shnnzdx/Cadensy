"""Small PostgreSQL-backed, advisory workspace-presence lifecycle."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from .membership_policy import access_authorized_membership_clause, is_membership_access_authorized
from ..db.models import Plan, PlanItem, TimeCard, TripMembership, User, WorkspacePresence


PRESENCE_TTL = timedelta(seconds=30)
MAX_EXPIRED_ROWS_PER_CLEANUP = 100


class WorkspacePresenceError(Exception):
    """A private/revoked resource must not leak presence metadata."""


def database_now(db: Session) -> datetime:
    """Use PostgreSQL's clock for expiry and rate calculations."""
    now = db.scalar(select(func.now()))
    if now is None:
        raise RuntimeError("Database clock is unavailable")
    return now


def cleanup_expired_presence(
    db: Session,
    *,
    trip_id: str,
    now: datetime,
    limit: int = MAX_EXPIRED_ROWS_PER_CLEANUP,
) -> int:
    expired_ids = (
        select(WorkspacePresence.id)
        .where(
            WorkspacePresence.trip_id == trip_id,
            WorkspacePresence.expires_at <= now,
        )
        .order_by(WorkspacePresence.expires_at, WorkspacePresence.id)
        .limit(max(1, min(int(limit), MAX_EXPIRED_ROWS_PER_CLEANUP)))
    )
    result = db.execute(delete(WorkspacePresence).where(WorkspacePresence.id.in_(expired_ids)))
    return int(result.rowcount or 0)


def _require_current_membership(membership: TripMembership, trip_id: str) -> None:
    if membership.trip_id != trip_id or not is_membership_access_authorized(membership):
        raise WorkspacePresenceError("Presence not found")


def _require_current_plan(db: Session, *, trip_id: str, plan_id: str) -> Plan:
    plan = db.scalar(
        select(Plan)
        .where(Plan.trip_id == trip_id)
        .order_by(Plan.created_at.desc(), Plan.id.desc())
        .limit(1)
    )
    if plan is None or plan.id != plan_id:
        raise WorkspacePresenceError("Presence not found")
    return plan


def _require_card(
    db: Session,
    *,
    plan_id: str,
    card_type: str,
    card_id: str,
) -> None:
    if card_type == "time":
        found = db.scalar(
            select(TimeCard.id).where(TimeCard.id == card_id, TimeCard.plan_id == plan_id)
        )
    elif card_type == "activity":
        found = db.scalar(
            select(PlanItem.id).where(
                PlanItem.id == card_id,
                PlanItem.plan_id == plan_id,
                PlanItem.settledness != "removed",
            )
        )
    else:
        found = None
    if found is None:
        raise WorkspacePresenceError("Presence not found")


def start_or_renew_presence(
    db: Session,
    *,
    trip_id: str,
    membership: TripMembership,
    plan_id: str,
    session_id: str,
    card_type: str,
    card_id: str,
    activity_kind: str,
    now: datetime | None = None,
) -> WorkspacePresence:
    """Upsert one tab's advisory activity with a server-owned fixed TTL."""
    _require_current_membership(membership, trip_id)
    _require_current_plan(db, trip_id=trip_id, plan_id=plan_id)
    _require_card(db, plan_id=plan_id, card_type=card_type, card_id=card_id)
    if activity_kind not in {"editing", "moving"}:
        raise WorkspacePresenceError("Presence not found")

    now_value = now or database_now(db)
    cleanup_expired_presence(db, trip_id=trip_id, now=now_value)
    expires_at = now_value + PRESENCE_TTL
    statement = insert(WorkspacePresence).values(
        trip_id=trip_id,
        membership_id=membership.id,
        plan_id=plan_id,
        session_id=session_id,
        card_type=card_type,
        card_id=card_id,
        activity_kind=activity_kind,
        updated_at=now_value,
        expires_at=expires_at,
    )
    statement = statement.on_conflict_do_update(
        constraint="uq_workspace_presence_session",
        set_={
            "plan_id": statement.excluded.plan_id,
            "card_type": statement.excluded.card_type,
            "card_id": statement.excluded.card_id,
            "activity_kind": statement.excluded.activity_kind,
            "updated_at": statement.excluded.updated_at,
            "expires_at": statement.excluded.expires_at,
        },
    )
    row_id = db.execute(statement.returning(WorkspacePresence.id)).scalar_one()
    db.flush()
    return db.get(WorkspacePresence, row_id)


def end_presence(
    db: Session,
    *,
    trip_id: str,
    membership: TripMembership,
    session_id: str,
) -> bool:
    _require_current_membership(membership, trip_id)
    result = db.execute(
        delete(WorkspacePresence).where(
            WorkspacePresence.trip_id == trip_id,
            WorkspacePresence.membership_id == membership.id,
            WorkspacePresence.session_id == session_id,
        )
    )
    return bool(result.rowcount)


def list_active_presence(
    db: Session,
    *,
    trip_id: str,
    plan_id: str,
    now: datetime | None = None,
) -> list[dict[str, object]]:
    now_value = now or database_now(db)
    cleanup_expired_presence(db, trip_id=trip_id, now=now_value)
    _require_current_plan(db, trip_id=trip_id, plan_id=plan_id)

    time_card_exists = exists(
        select(TimeCard.id).where(
            TimeCard.id == WorkspacePresence.card_id,
            TimeCard.plan_id == plan_id,
        )
    )
    activity_card_exists = exists(
        select(PlanItem.id).where(
            PlanItem.id == WorkspacePresence.card_id,
            PlanItem.plan_id == plan_id,
            PlanItem.settledness != "removed",
        )
    )
    statement = (
        select(
            WorkspacePresence,
            func.coalesce(User.name, TripMembership.guest_display_name, "Guest").label("member_name"),
        )
        .join(TripMembership, TripMembership.id == WorkspacePresence.membership_id)
        .outerjoin(User, User.id == TripMembership.user_id)
        .where(
            WorkspacePresence.trip_id == trip_id,
            WorkspacePresence.plan_id == plan_id,
            WorkspacePresence.expires_at > now_value,
            access_authorized_membership_clause(),
            or_(
                and_(WorkspacePresence.card_type == "time", time_card_exists),
                and_(WorkspacePresence.card_type == "activity", activity_card_exists),
            ),
        )
        .order_by(WorkspacePresence.updated_at.desc(), WorkspacePresence.id)
        .limit(500)
    )
    rows = db.execute(statement).all()
    return [
        {
            "membership_id": presence.membership_id,
            "member_name": member_name,
            "plan_id": presence.plan_id,
            "card_type": presence.card_type,
            "card_id": presence.card_id,
            "activity_kind": presence.activity_kind,
            "updated_at": presence.updated_at,
            "expires_at": presence.expires_at,
        }
        for presence, member_name in rows
    ]
