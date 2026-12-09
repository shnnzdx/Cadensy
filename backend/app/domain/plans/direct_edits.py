"""Small, authoritative write path for Collaboration V2 direct plan edits.

This module deliberately owns only the new direct-edit contract. It does not
activate the retired B2C/B3 adapters, require an HMAC configuration value, or
create legacy decision rounds. The request session is already authenticated by
the API dependency; this writer rechecks Trip scope while holding the Plan and
its active items, then performs one short conditional transaction.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import MutationIdempotency, Plan, PlanItem, Trip, TripMembership
from ..decisions import orchestrator as orch
from ..idempotency import CanonicalPayloadError, canonical_request_json
from ..membership_policy import is_current_participant
from . import manual_items


_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_OPERATION_CODE = "direct_plan_edit"
_FINGERPRINT_VERSION = 1
_FINGERPRINT_KIND = "direct-v1-sha256"
_IDEMPOTENCY_WINDOW = timedelta(hours=24)


class DirectEditError(Exception):
    """Base error for an intentional direct-edit rejection."""


class DirectEditNotFound(DirectEditError):
    pass


class DirectEditInvalid(DirectEditError):
    pass


class DirectEditIdempotencyConflict(DirectEditError):
    pass


class DirectEditStaleRevision(DirectEditError):
    def __init__(self, *, expected: int, current: int):
        self.expected = expected
        self.current = current
        super().__init__("The Plan has changed. Refresh before editing again.")


class DirectEditBlocked(DirectEditError):
    def __init__(self, *, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class DirectEditOperation:
    action: str
    item_id: str | None = None
    patch: Mapping[str, object] = field(default_factory=dict)
    title: str | None = None
    after_item_id: str | None = None
    before_item_id: str | None = None
    start_hour: float | None = None


@dataclass(frozen=True)
class DirectEditCommand:
    plan_id: str
    actor_membership_id: str
    expected_plan_revision: int
    idempotency_key: str
    operations: Sequence[DirectEditOperation]


@dataclass(frozen=True)
class DirectEditResult:
    payload: dict[str, object]
    plan_revision: int
    replayed: bool


def execute_direct_edits(db: Session, command: DirectEditCommand) -> DirectEditResult:
    """Apply ordinary typed operations, or atomically reject them.

    A Plan row serializes V2 direct writes for one trip. Every command locks its
    active item set before constraint classification, so an accepted direct
    patch and its audit rows share the same transaction and revision advance.
    """

    _validate_command(command)
    trip = db.scalar(
        select(Trip)
        .join(Plan, Plan.trip_id == Trip.id)
        .where(Plan.id == command.plan_id)
        .with_for_update()
    )
    if trip is None:
        raise DirectEditNotFound("Direct edit Plan does not exist")

    actor = db.scalar(
        select(TripMembership)
        .where(TripMembership.id == command.actor_membership_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if actor is None or actor.trip_id != trip.id or not is_current_participant(actor):
        raise DirectEditNotFound("Direct edit membership is not available")

    plan = db.scalar(
        select(Plan)
        .where(Plan.id == command.plan_id, Plan.trip_id == trip.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if plan is None:
        raise DirectEditNotFound("Direct edit Plan scope is not available")

    active_items = db.scalars(
        select(PlanItem)
        .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
        .order_by(PlanItem.day_index, PlanItem.start_hour, PlanItem.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    ).all()
    items_by_id = {item.id: item for item in active_items}
    fingerprint = _fingerprint(command)
    stored = db.scalar(
        select(MutationIdempotency)
        .where(
            MutationIdempotency.trip_id == trip.id,
            MutationIdempotency.actor_membership_id == actor.id,
            MutationIdempotency.idempotency_key == command.idempotency_key,
        )
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if stored is not None:
        return _replay(stored, fingerprint)

    if plan.revision != command.expected_plan_revision:
        raise DirectEditStaleRevision(
            expected=command.expected_plan_revision,
            current=plan.revision,
        )

    projected_total = _projected_trip_total(active_items, command.operations)
    for operation in command.operations:
        if operation.action == "add":
            continue
        item = _active_item(items_by_id, operation.item_id)
        patch = dict(operation.patch) if operation.action == "update" else {"remove": True}
        _validate_patch_in_trip_window(trip, patch)
        _require_directly_editable(
            db,
            item,
            actor.id,
            patch,
            trip_total_after=projected_total,
            check_schedule=False,
        )

    requested_items: list[PlanItem] = []
    deleted_item_ids: list[str] = []
    pending_logs: list[tuple[PlanItem, dict[str, object]]] = []
    state_changed = False
    for operation in command.operations:
        if operation.action == "update":
            item = _active_item(items_by_id, operation.item_id)
            patch = dict(operation.patch)
            before = _item_state(item)
            applied = orch._apply(db, item, patch)
            if _item_state(item) != before:
                pending_logs.append((item, applied))
                state_changed = True
            requested_items.append(item)
            continue

        if operation.action == "add":
            try:
                item = manual_items.add_manual_plan_item(
                    db,
                    plan,
                    manual_items.ManualPlanItemCommand(
                        title=operation.title or "",
                        after_item_id=operation.after_item_id or "",
                        before_item_id=operation.before_item_id or "",
                        start_hour=operation.start_hour,
                    ),
                    lock_children=False,
                )
            except manual_items.ManualPlanItemInvalid as exc:
                raise DirectEditInvalid(str(exc)) from exc
            except manual_items.ManualPlanItemConflict as exc:
                raise DirectEditBlocked(code="schedule_conflict", message=str(exc)) from exc
            _require_directly_editable(
                db,
                item,
                actor.id,
                {},
                trip_total_after=projected_total,
                check_schedule=False,
            )
            pending_logs.append(
                (item, {"add": True, "item": manual_items.manual_plan_item_out(item)})
            )
            items_by_id[item.id] = item
            requested_items.append(item)
            state_changed = True
            continue

        item = _active_item(items_by_id, operation.item_id)
        patch = {"remove": True}
        before = _item_state(item)
        applied = orch._apply(db, item, patch)
        if _item_state(item) != before:
            pending_logs.append((item, applied))
            state_changed = True
            deleted_item_ids.append(item.id)
        items_by_id.pop(item.id, None)

    if state_changed:
        _validate_final_schedule(items_by_id.values())
        if _command_changes_price_knowledge(command.operations):
            plan.estimated_total_per_person = projected_total
        for item, applied in pending_logs:
            orch._log(db, item, "direct_edit", applied, actor_membership_id=actor.id)
        plan.revision += 1
    db.flush()
    payload = {
        "plan_id": plan.id,
        "plan_revision": plan.revision,
        "items": [_item_out(item) for item in requested_items],
        "deleted_item_ids": deleted_item_ids,
    }
    now = datetime.now(timezone.utc)
    db.add(
        MutationIdempotency(
            trip_id=trip.id,
            actor_membership_id=actor.id,
            idempotency_key=command.idempotency_key,
            operation_code=_OPERATION_CODE,
            resource_kind="plan",
            resource_id=plan.id,
            fingerprint_version=_FINGERPRINT_VERSION,
            request_hmac=fingerprint,
            hmac_key_version=_FINGERPRINT_KIND,
            outcome_contract_version=1,
            response_status=200,
            outcome_json=payload,
            aggregate_scope="plan",
            resulting_plan_revision=plan.revision,
            completed_at=now,
            expires_at=now + _IDEMPOTENCY_WINDOW,
        )
    )
    db.flush()
    return DirectEditResult(payload=payload, plan_revision=plan.revision, replayed=False)


def _validate_command(command: DirectEditCommand) -> None:
    if command.expected_plan_revision < 0:
        raise DirectEditInvalid("Expected Plan revision must be non-negative")
    if not _IDEMPOTENCY_KEY.fullmatch(command.idempotency_key):
        raise DirectEditInvalid("Idempotency key has an invalid representation")
    if not command.operations:
        raise DirectEditInvalid("At least one direct edit operation is required")
    used_item_ids: set[str] = set()
    for operation in command.operations:
        if operation.action not in {"update", "add", "delete"}:
            raise DirectEditInvalid("Direct edit action is not supported")
        if operation.action == "add":
            if not operation.title or not operation.after_item_id or not operation.before_item_id:
                raise DirectEditInvalid("A direct add needs a title and adjacent items")
            continue
        if not operation.item_id:
            raise DirectEditInvalid("This direct edit needs a Plan item")
        if operation.item_id in used_item_ids:
            raise DirectEditInvalid("Each Plan item may appear only once in one direct edit")
        used_item_ids.add(operation.item_id)
        if operation.action == "update" and not operation.patch:
            raise DirectEditInvalid("Each direct update needs a patch")


def _fingerprint(command: DirectEditCommand) -> str:
    try:
        encoded = canonical_request_json(
            _OPERATION_CODE,
            {
                "plan_id": command.plan_id,
                "expected_plan_revision": command.expected_plan_revision,
                "operations": [
                    {
                        "action": operation.action,
                        "item_id": operation.item_id,
                        "patch": dict(operation.patch),
                        "title": operation.title,
                        "after_item_id": operation.after_item_id,
                        "before_item_id": operation.before_item_id,
                        "start_hour": operation.start_hour,
                    }
                    for operation in command.operations
                ],
            },
            fingerprint_version=_FINGERPRINT_VERSION,
        )
    except CanonicalPayloadError as exc:
        raise DirectEditInvalid("Direct edit has an invalid representation") from exc
    return hashlib.sha256(encoded).hexdigest()


def _replay(stored: MutationIdempotency, fingerprint: str) -> DirectEditResult:
    if (
        stored.operation_code != _OPERATION_CODE
        or stored.request_hmac != fingerprint
        or stored.hmac_key_version != _FINGERPRINT_KIND
        or stored.fingerprint_version != _FINGERPRINT_VERSION
        or stored.expires_at <= datetime.now(timezone.utc)
    ):
        raise DirectEditIdempotencyConflict("Idempotency key belongs to another direct edit")
    if stored.resulting_plan_revision is None:
        raise DirectEditIdempotencyConflict("Stored direct edit result is incomplete")
    return DirectEditResult(
        payload=dict(stored.outcome_json),
        plan_revision=stored.resulting_plan_revision,
        replayed=True,
    )


def _require_directly_editable(
    db: Session,
    item: PlanItem,
    actor_membership_id: str,
    patch: dict[str, object],
    *,
    trip_total_after: float | None = None,
    check_schedule: bool = True,
) -> None:
    try:
        orch.require_no_pending_decision(db, item)
    except orch.AlreadyPending as exc:
        raise DirectEditBlocked(code="pending_decision", message="This item has a pending decision.") from exc
    verdict = orch.classify_change(
        db,
        item,
        patch,
        actor_membership_id,
        trip_total_after=trip_total_after,
        # No route-distance source is available in this bounded writer. Passing
        # None prevents the classifier's historical 0.0 default from posing as
        # a measured walking total.
        day_walk_km_after=None,
        check_schedule=check_schedule,
    )
    if verdict.path.value == "notice":
        return
    if verdict.path.value == "confirm":
        code = "hard_constraint" if verdict.findings else "protected_item"
    elif verdict.path.value == "round" and "time already has another plan" in verdict.headline.lower():
        code = "schedule_conflict"
    else:
        code = "protected_item"
    raise DirectEditBlocked(code=code, message=verdict.headline)


def _projected_trip_total(
    active_items: Sequence[PlanItem], operations: Sequence[DirectEditOperation]
) -> float | None:
    """Return a reliable final per-person total, or None when any price is unknown."""

    projected_prices: dict[str, float | None] = {
        item.id: item.price_per_person for item in active_items
    }
    for operation in operations:
        if operation.action == "add":
            # The current manual-add contract does not collect a price.
            return None
        if not operation.item_id:
            continue
        if operation.action == "delete":
            projected_prices.pop(operation.item_id, None)
            continue
        if "price_per_person" in operation.patch:
            value = operation.patch["price_per_person"]
            projected_prices[operation.item_id] = float(value) if value is not None else None
    if any(price is None for price in projected_prices.values()):
        return None
    return float(sum(price for price in projected_prices.values() if price is not None))


def _command_changes_price_knowledge(operations: Sequence[DirectEditOperation]) -> bool:
    return any(
        operation.action in {"add", "delete"}
        or "price_per_person" in operation.patch
        for operation in operations
    )


def _validate_final_schedule(items: Sequence[PlanItem]) -> None:
    """Reject overlap only in the command's final active itinerary state."""

    previous_by_day: dict[object, tuple[PlanItem, float]] = {}
    for item in sorted(items, key=lambda value: (value.day_date, value.start_hour, value.id)):
        start = float(item.start_hour)
        duration = item.duration_min or orch.DEFAULT_BLOCK_MINUTES
        end = start + duration / 60
        previous = previous_by_day.get(item.day_date)
        if previous is not None and start < previous[1]:
            raise DirectEditBlocked(
                code="schedule_conflict",
                message="This time already has another plan",
            )
        if previous is None or end > previous[1]:
            previous_by_day[item.day_date] = (item, end)


def _active_item(items_by_id: Mapping[str, PlanItem], item_id: str | None) -> PlanItem:
    if not item_id or item_id not in items_by_id:
        raise DirectEditNotFound("Direct edit Plan item is not available")
    return items_by_id[item_id]


def _validate_patch_in_trip_window(trip: Trip, patch: Mapping[str, object]) -> None:
    day_date = patch.get("day_date")
    if day_date is None:
        return
    if not hasattr(day_date, "isoformat"):
        raise DirectEditInvalid("Direct edit day_date must be a calendar date")
    if trip.preferred_start_date and day_date < trip.preferred_start_date:
        raise DirectEditInvalid("Direct edit date is before this Trip starts")
    if trip.preferred_end_date and day_date > trip.preferred_end_date:
        raise DirectEditInvalid("Direct edit date is after this Trip ends")


def _item_state(item: PlanItem) -> tuple[object, ...]:
    return (
        item.day_index,
        item.day_date,
        item.start_hour,
        item.duration_min,
        item.title,
        item.local_title,
        item.place,
        item.price_per_person,
        item.tags,
        item.lat,
        item.lng,
        item.photo_url,
        item.settledness,
    )


def _item_out(item: PlanItem) -> dict[str, object]:
    return {
        "id": item.id,
        "day_index": item.day_index,
        "day_date": item.day_date.isoformat(),
        "start_hour": item.start_hour,
        "duration_min": item.duration_min,
        "title": item.title,
        "local_title": item.local_title,
        "place": item.place,
        "price_per_person": item.price_per_person,
        "source": item.source,
        "settledness": item.settledness,
        "tags": item.tags or [],
        "is_meal": item.is_meal,
        "meal_type": "lunch" if item.is_meal and item.start_hour < 14.0 else "dinner" if item.is_meal else None,
        "coords": [item.lat, item.lng] if item.lat is not None else None,
        "photoUrl": item.photo_url,
    }
