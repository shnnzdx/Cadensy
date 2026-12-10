"""Lightweight Trip-locked idempotent mutation helper without B2C HMAC keys.

Used by active membership operations (remove, quarantine) so they serialize on
the Trip root, re-verify credentials and Organizer role inside a fresh session,
enforce expected ``trip.planning_facts_revision``, and replay/deduplicate via
``MutationIdempotency`` using SHA-256 canonical request fingerprints (matching
``direct_edits.py``).  Does not require ``CADENSY_B2C_HMAC_KEY``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import MutationIdempotency
from ..idempotency import CanonicalPayloadError, canonical_request_json
from .durable import (
    CommandResponse,
    IdempotencyKeyReused,
    IdempotencyRecordExpired,
    InvalidDurableCommand,
    InvalidIdempotencyKey,
    PlanRevisionOverflow,
    _MAX_PLAN_REVISION,
)
from .kernel import CredentialProof, PreliminaryActorScope
from .trip_durable import (
    StaleTripPlanningFactsRevision,
    TripDurableCommandResult,
    TripPlanningFactsRevisionOverflow,
    _MAX_TRIP_FACTS_REVISION,
)
from .trip_kernel import LockedTripContext, TripTransactionKernel

_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_FINGERPRINT_KIND = "trip-v1-sha256"
_FINGERPRINT_VERSION = 1
_IDEMPOTENCY_WINDOW = timedelta(hours=24)


@dataclass(frozen=True)
class TripCommandSpec:
    operation_code: str
    resource_kind: str
    resource_id: str
    idempotency_key: str
    expected_trip_facts_revision: int
    command_fields: Mapping[str, object]
    expires_at: datetime | None = None


def _fingerprint(spec: TripCommandSpec, trip_id: str) -> str:
    try:
        encoded = canonical_request_json(
            spec.operation_code,
            {
                "trip_id": trip_id,
                "resource_kind": spec.resource_kind,
                "resource_id": spec.resource_id,
                "expected_trip_facts_revision": spec.expected_trip_facts_revision,
                "fields": dict(spec.command_fields),
            },
            fingerprint_version=_FINGERPRINT_VERSION,
        )
    except CanonicalPayloadError as exc:
        raise InvalidDurableCommand("Command payload has an invalid representation") from exc
    return hashlib.sha256(encoded).hexdigest()


def execute_trip_idempotent_mutation(
    *,
    session_factory: Callable[[], Session],
    scope: PreliminaryActorScope,
    credential: CredentialProof,
    spec: TripCommandSpec,
    required_role: str | None = None,
    lock_all_trip_memberships: bool = False,
    mutation: Callable[[Session, LockedTripContext], CommandResponse],
) -> TripDurableCommandResult:
    if not _IDEMPOTENCY_KEY.fullmatch(spec.idempotency_key):
        raise InvalidIdempotencyKey("Idempotency key has an invalid representation")
    if spec.expected_trip_facts_revision < 0:
        raise InvalidDurableCommand("Expected trip facts revision must be non-negative")
    now = datetime.now(timezone.utc)
    expires_at = spec.expires_at or (now + _IDEMPOTENCY_WINDOW)
    if expires_at <= now:
        raise InvalidDurableCommand("Idempotency expiration must be in the future")

    kernel = TripTransactionKernel(session_factory)
    fingerprint = _fingerprint(spec, scope.trip_id)

    def operation(session: Session, context: LockedTripContext) -> TripDurableCommandResult:
        stored = session.scalar(
            select(MutationIdempotency)
            .where(
                MutationIdempotency.trip_id == context.trip.id,
                MutationIdempotency.actor_membership_id == context.actor.membership_id,
                MutationIdempotency.idempotency_key == spec.idempotency_key,
            )
            .execution_options(populate_existing=True)
            .with_for_update()
        )
        if stored is not None:
            if stored.expires_at <= now:
                raise IdempotencyRecordExpired("Idempotency record has expired")
            if (
                stored.operation_code != spec.operation_code
                or stored.resource_kind != spec.resource_kind
                or stored.resource_id != spec.resource_id
                or stored.request_hmac != fingerprint
                or stored.hmac_key_version != _FINGERPRINT_KIND
                or stored.fingerprint_version != _FINGERPRINT_VERSION
            ):
                raise IdempotencyKeyReused("Idempotency key belongs to another command")
            return TripDurableCommandResult(
                status=stored.response_status,
                payload=dict(stored.outcome_json),
                trip_planning_facts_revision=stored.resulting_trip_planning_facts_revision or 0,
                replayed=True,
            )

        if context.trip.planning_facts_revision != spec.expected_trip_facts_revision:
            raise StaleTripPlanningFactsRevision(
                expected=spec.expected_trip_facts_revision,
                current=context.trip.planning_facts_revision,
            )

        response = mutation(session, context)
        if response.state_changed:
            if context.trip.planning_facts_revision >= _MAX_TRIP_FACTS_REVISION:
                raise TripPlanningFactsRevisionOverflow("Trip facts revision overflow")
            context.trip.planning_facts_revision += 1
            if context.plan is not None:
                if context.plan.revision >= _MAX_PLAN_REVISION:
                    raise PlanRevisionOverflow("Plan revision overflow")
                context.plan.revision += 1

        resulting_trip_rev = context.trip.planning_facts_revision
        payload = dict(response.payload)
        session.add(
            MutationIdempotency(
                trip_id=context.trip.id,
                actor_membership_id=context.actor.membership_id,
                idempotency_key=spec.idempotency_key,
                operation_code=spec.operation_code,
                resource_kind=spec.resource_kind,
                resource_id=spec.resource_id,
                fingerprint_version=_FINGERPRINT_VERSION,
                request_hmac=fingerprint,
                hmac_key_version=_FINGERPRINT_KIND,
                outcome_contract_version=1,
                response_status=response.status,
                outcome_json=payload,
                aggregate_scope="trip_planning_facts",
                resulting_trip_planning_facts_revision=resulting_trip_rev,
                resulting_plan_revision=None,
                completed_at=now,
                expires_at=expires_at,
            )
        )
        session.flush()
        return TripDurableCommandResult(
            status=response.status,
            payload=payload,
            trip_planning_facts_revision=resulting_trip_rev,
            replayed=False,
        )

    return kernel._run_locked_command(
        scope=scope,
        credential=credential,
        required_role=required_role,
        lock_all_trip_memberships=lock_all_trip_memberships,
        operation=operation,
    )
