"""Trip-locked emergency Trip-access quarantine (no B2C HMAC key required).

Quarantine is intentionally distinct from Membership removal: it preserves the
incarnation and historical attribution while immediately denying new Trip use.
Quarantine reason is restricted to an allowlisted enum and is never logged or
exposed in public responses.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ...db.models import GuestSession, InviteLink, TripMembership
from .. import auth as auth_service
from ._trip_idempotent import TripCommandSpec, execute_trip_idempotent_mutation
from .durable import CommandResponse, HmacKeyring
from .kernel import CredentialProof, PreliminaryActorScope
from .trip_durable import TripDurableCommandResult
from .trip_kernel import LockedTripContext


OPERATION = "membership.quarantine.v1"
_REASONS = frozenset(
    {"security_incident", "abuse", "unauthorized_access", "organizer_emergency"}
)


class MembershipQuarantineTargetMissing(Exception):
    pass


class MembershipQuarantineDenied(Exception):
    pass


@dataclass(frozen=True)
class ProtectedMembershipQuarantine:
    membership_id: str
    reason: str
    idempotency_key: str
    expected_trip_facts_revision: int

    def __post_init__(self) -> None:
        if self.reason not in _REASONS:
            raise MembershipQuarantineDenied("Quarantine reason is not allowed")


def execute_protected_membership_quarantine(
    *,
    session_factory: Callable[[], Session],
    scope: PreliminaryActorScope,
    credential: CredentialProof,
    command: ProtectedMembershipQuarantine,
    keyring: HmacKeyring | None = None,
    expires_at: datetime | None = None,
) -> TripDurableCommandResult:
    """Quarantine one participant and revoke its Trip-bound entry paths."""
    del keyring  # Retired B2C HMAC keyring is no longer required.
    spec = TripCommandSpec(
        operation_code=OPERATION,
        resource_kind="trip_membership",
        resource_id=command.membership_id,
        idempotency_key=command.idempotency_key,
        expected_trip_facts_revision=command.expected_trip_facts_revision,
        command_fields={"intent": "quarantine", "reason": command.reason},
        expires_at=expires_at,
    )

    def mutation(session: Session, context: LockedTripContext) -> CommandResponse:
        actor = session.scalar(
            select(TripMembership)
            .where(
                TripMembership.id == context.actor.membership_id,
                TripMembership.trip_id == context.trip.id,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        target = session.scalar(
            select(TripMembership)
            .where(
                TripMembership.id == command.membership_id,
                TripMembership.trip_id == context.trip.id,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if actor is None or target is None:
            raise MembershipQuarantineTargetMissing("Trip membership not found")
        if target.id == actor.id or target.role == "organizer":
            raise MembershipQuarantineDenied("This Membership cannot be quarantined here")
        if target.status == "removed":
            raise MembershipQuarantineDenied("Removed Membership cannot be quarantined")
        if target.quarantined_at is not None:
            return CommandResponse(200, {"quarantined": True}, state_changed=False)

        session.scalars(
            select(GuestSession)
            .where(GuestSession.membership_id == target.id)
            .order_by(GuestSession.id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).all()
        invites = session.scalars(
            select(InviteLink)
            .where(
                InviteLink.trip_id == context.trip.id,
                InviteLink.revoked_at.is_(None),
                or_(
                    InviteLink.expires_at.is_(None),
                    InviteLink.expires_at > datetime.now(timezone.utc),
                ),
            )
            .order_by(InviteLink.id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).all()
        now = datetime.now(timezone.utc)
        target.quarantined_at = now
        target.quarantine_reason = command.reason
        target.quarantined_by_membership_id = actor.id
        auth_service.revoke_guest_sessions_for_membership(session, target.id)
        for invite in invites:
            invite.revoked_at = now
            invite.is_primary = False
        session.flush()
        from ..trips.final_plan import maybe_close_final_plan

        maybe_close_final_plan(session, context.trip)
        return CommandResponse(200, {"quarantined": True})

    return execute_trip_idempotent_mutation(
        session_factory=session_factory,
        scope=scope,
        credential=credential,
        spec=spec,
        required_role="organizer",
        lock_all_trip_memberships=True,
        mutation=mutation,
    )
