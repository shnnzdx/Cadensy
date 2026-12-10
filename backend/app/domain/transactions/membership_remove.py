"""Trip-locked organizer member removal (no B2C HMAC key required)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import GuestSession, TripMembership
from ..trips import service as trips
from ._trip_idempotent import TripCommandSpec, execute_trip_idempotent_mutation
from .durable import CommandResponse, HmacKeyring
from .kernel import CredentialProof, PreliminaryActorScope
from .trip_durable import TripDurableCommandResult
from .trip_kernel import LockedTripContext


OPERATION = "membership.remove.v1"


class MembershipTargetMissing(Exception):
    pass


@dataclass(frozen=True)
class ProtectedMembershipRemove:
    membership_id: str
    idempotency_key: str
    expected_trip_facts_revision: int


def execute_protected_membership_remove(
    *,
    session_factory: Callable[[], Session],
    scope: PreliminaryActorScope,
    credential: CredentialProof,
    command: ProtectedMembershipRemove,
    keyring: HmacKeyring | None = None,
    expires_at: datetime | None = None,
) -> TripDurableCommandResult:
    del keyring  # Retired B2C HMAC keyring is no longer required.
    spec = TripCommandSpec(
        operation_code=OPERATION,
        resource_kind="trip_membership",
        resource_id=command.membership_id,
        idempotency_key=command.idempotency_key,
        expected_trip_facts_revision=command.expected_trip_facts_revision,
        command_fields={"intent": "remove"},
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
            raise MembershipTargetMissing("Trip membership not found")
        if target.status == "removed":
            return CommandResponse(200, {"removed": True}, state_changed=False)
        session.scalars(
            select(GuestSession)
            .where(GuestSession.membership_id == target.id)
            .order_by(GuestSession.id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).all()
        trips.remove_membership(
            session, trip_id=context.trip.id, organizer=actor, membership_id=target.id
        )
        if context.plan is not None:
            from ..plans import item_approvals

            item_approvals.persist_majority_protection_after_membership_change(
                session, plan=context.plan
            )
        from ..trips.final_plan import maybe_close_final_plan

        maybe_close_final_plan(session, context.trip)
        return CommandResponse(200, {"removed": True})

    return execute_trip_idempotent_mutation(
        session_factory=session_factory,
        scope=scope,
        credential=credential,
        spec=spec,
        required_role="organizer",
        lock_all_trip_memberships=True,
        mutation=mutation,
    )
