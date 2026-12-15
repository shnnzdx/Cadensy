"""Authoritative semantic commands for independent Time and Activity cards."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import hashlib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import (
    ItemApproval,
    MutationIdempotency,
    Plan,
    PlanItem,
    TimeCard,
    Trip,
    TripMembership,
    UpdateNotice,
)
from ..idempotency import CanonicalPayloadError, canonical_request_json
from ..membership_policy import is_current_participant
from . import direct_edits, helpers, item_approvals
from .card_ordering import PositionKeyError, key_between
from .schedule_conflicts import advisory_issues
from .workspace_cards import WorkspaceProjection, initialize_workspace_cards, project_workspace


_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_OPERATION_CODE = "workspace_card_operations"
_FINGERPRINT_VERSION = 1
_FINGERPRINT_KIND = "card-v1-sha256"
_IDEMPOTENCY_WINDOW = timedelta(hours=24)


class CardOperationError(Exception):
    """Base class for a rejected workspace card command."""


class CardNotFound(CardOperationError):
    pass


class CardInvalid(CardOperationError):
    pass


class CardConflict(CardOperationError):
    def __init__(self, code: str, message: str, *, current_version: int | None = None):
        self.code = code
        self.current_version = current_version
        super().__init__(message)


class CardIdempotencyConflict(CardOperationError):
    pass


@dataclass(frozen=True)
class CardOperation:
    action: str
    card_id: str | None = None
    expected_version: int | None = None
    patch: Mapping[str, object] = field(default_factory=dict)
    day_date: date | None = None
    time_value: float | None = None
    title: str | None = None
    place: str | None = None
    before_card_id: str | None = None


@dataclass(frozen=True)
class CardCommand:
    plan_id: str
    actor_membership_id: str
    idempotency_key: str
    operations: Sequence[CardOperation]


@dataclass(frozen=True)
class CardCommandResult:
    payload: dict[str, object]
    replayed: bool


def execute_card_operations(db: Session, command: CardCommand) -> CardCommandResult:
    """Apply one atomic batch with card-level first-commit-wins versions."""

    _validate_command(command)
    trip = db.scalar(
        select(Trip)
        .join(Plan, Plan.trip_id == Trip.id)
        .where(Plan.id == command.plan_id)
        .with_for_update()
    )
    if trip is None:
        raise CardNotFound("Workspace Plan is not available")
    actor = db.scalar(
        select(TripMembership)
        .where(TripMembership.id == command.actor_membership_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if actor is None or actor.trip_id != trip.id or not is_current_participant(actor):
        raise CardNotFound("Workspace membership is not available")
    plan = db.scalar(
        select(Plan)
        .where(Plan.id == command.plan_id, Plan.trip_id == trip.id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if plan is None:
        raise CardNotFound("Workspace Plan is not available")

    activities = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).all()
    )
    time_cards = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan.id)
            .order_by(TimeCard.id)
            .execution_options(populate_existing=True)
            .with_for_update()
        ).all()
    )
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

    initialized = not plan.workspace_cards_initialized
    if initialized:
        time_cards.extend(initialize_workspace_cards(db, plan=plan, activities=activities))
    before_projection = project_workspace(time_cards, activities, plan_id=plan.id)
    before_signature = _schedule_signature(before_projection)
    protections = {
        item.id: item_approvals.state_for_item(
            db, item, actor_membership_id=actor.id, lock=True
        )
        for item in activities
    }

    changed = initialized
    invalidated_ids: set[str] = set()
    results: list[dict[str, object]] = []
    for operation in command.operations:
        result, operation_changed, invalidated = _apply_operation(
            db, plan, trip, actor, operation, protections
        )
        results.append(result)
        changed = changed or operation_changed
        invalidated_ids.update(invalidated)
        db.flush()

    activities_after = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.id)
            .execution_options(populate_existing=True)
        ).all()
    )
    times_after = list(
        db.scalars(
            select(TimeCard).where(TimeCard.plan_id == plan.id).order_by(TimeCard.id)
        ).all()
    )
    after_projection = project_workspace(times_after, activities_after, plan_id=plan.id)
    after_signature = _schedule_signature(after_projection)
    schedule_affected = {
        item_id
        for item_id in set(before_signature) | set(after_signature)
        if before_signature.get(item_id) != after_signature.get(item_id)
    }
    before_by_id = {item.id: item for item in activities}
    after_by_id = {item.id: item for item in activities_after}

    for item_id in sorted(schedule_affected):
        old_state = protections.get(item_id)
        item = after_by_id.get(item_id)
        if item is None or old_state is None:
            continue
        if old_state.reason == "actual_booking":
            raise CardConflict(
                "booked_schedule_change",
                "A booked activity's projected date or time cannot be changed by a card operation.",
            )
        if old_state.protected and actor.role != "organizer":
            raise CardConflict(
                "protected_item",
                "This operation changes the projected schedule of a protected activity.",
            )
        projection_entry = after_signature[item_id]
        projected_time = projection_entry[1]
        if projected_time is not None and item.start_hour != projected_time:
            item.start_hour = projected_time
        if item_id not in invalidated_ids:
            item_approvals.invalidate_for_content_change(db, item)
            invalidated_ids.add(item_id)
        if old_state.protected and actor.role == "organizer":
            db.add(
                UpdateNotice(
                    trip_id=trip.id,
                    plan_item_id=item.id,
                    kind="plan",
                    title=f"{item.title} was rescheduled",
                    body="The organizer changed this activity's projected date or time. Review the Current Plan.",
                )
            )
        helpers.log_plan_change(
            db,
            item,
            "card_operation",
            {"projected_schedule_changed": True},
            actor_membership_id=actor.id,
        )

    if changed or schedule_affected:
        plan.revision += 1
    db.flush()
    current_issues = advisory_issues(times_after, activities_after, after_projection)
    payload: dict[str, object] = {
        "plan_id": plan.id,
        "workspace_revision": plan.revision,
        "results": results,
        "issues": current_issues,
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
    return CardCommandResult(payload=payload, replayed=False)


def workspace_snapshot(db: Session, *, plan_id: str, actor: TripMembership) -> dict[str, object]:
    plan = db.scalar(select(Plan).where(Plan.id == plan_id))
    if plan is None or plan.trip_id != actor.trip_id or not is_current_participant(actor):
        raise CardNotFound("Workspace Plan is not available")
    trip = db.get(Trip, plan.trip_id)
    if trip is None:
        raise CardNotFound("Workspace Trip is not available")
    activities = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.day_date, PlanItem.position_key, PlanItem.id)
        ).all()
    )
    time_cards = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan.id)
            .order_by(TimeCard.day_date, TimeCard.position_key, TimeCard.id)
        ).all()
    )
    projection = project_workspace(time_cards, activities, plan_id=plan.id)
    projected = _schedule_signature(projection)
    activity_by_id = {item.id: item for item in activities}
    projected_cards = []
    rank_by_day: dict[date, int] = {}
    for entry in projection.activities:
        rank = rank_by_day.get(entry.day_date, 0)
        rank_by_day[entry.day_date] = rank + 1
        item = activity_by_id[entry.activity_card_id]
        approval = item_approvals.state_for_item(db, item, actor_membership_id=actor.id)
        projected_cards.append(
            {
                "activity_card_id": item.id,
                "day_date": entry.day_date.isoformat(),
                "position": rank,
                "time_card_id": entry.time_card_id,
                "time_value": entry.time_value,
                "activity_card_version": item.card_version,
                "content_version": item.content_version,
                "title": item.title,
                "place": item.place,
                "duration_min": item.duration_min,
                "settledness": item.settledness,
                "approval": approval.approval_out(),
                "protection": approval.protection_out(),
            }
        )
    return {
        "plan_id": plan.id,
        "workspace_revision": plan.revision,
        "time_cards": [_time_card_out(card) for card in time_cards],
        "activity_cards": [_activity_card_out(item) for item in activities],
        "projection": projected_cards,
        "issues": advisory_issues(time_cards, activities, projection),
    }


def _apply_operation(
    db: Session,
    plan: Plan,
    trip: Trip,
    actor: TripMembership,
    operation: CardOperation,
    protections: dict[str, item_approvals.ApprovalState],
) -> tuple[dict[str, object], bool, set[str]]:
    action = operation.action
    invalidated: set[str] = set()
    if action == "create_time_card":
        target_date = _required_date(operation.day_date)
        _validate_date_in_trip(trip, target_date)
        value = _valid_time(operation.time_value)
        position_key = _insertion_key(
            db, TimeCard, plan.id, target_date, operation.before_card_id, exclude_id=None
        )
        card = TimeCard(
            plan_id=plan.id,
            day_index=_day_index(trip, target_date),
            day_date=target_date,
            time_value=value,
            position_key=position_key,
        )
        db.add(card)
        db.flush()
        plan.workspace_cards_initialized = True
        return {"action": action, "card_id": card.id, "card_version": card.card_version}, True, invalidated

    if action == "create_activity_card":
        target_date = _required_date(operation.day_date)
        _validate_date_in_trip(trip, target_date)
        title = (operation.title or "").strip()
        place = (operation.place or title).strip()
        if not title or not place:
            raise CardInvalid("Creating an Activity Card requires a title and place")
        position_key = _insertion_key(
            db, PlanItem, plan.id, target_date, operation.before_card_id, exclude_id=None
        )
        item = PlanItem(
            plan_id=plan.id,
            day_index=_day_index(trip, target_date),
            day_date=target_date,
            position_key=position_key,
            start_hour=0.0,
            duration_min=None,
            title=title,
            local_title=None,
            place=place,
            price_per_person=None,
            tags=[],
            dietary_tags=[],
            is_meal=False,
            lat=None,
            lng=None,
            photo_url=None,
            source="manual",
            settledness="loose",
        )
        db.add(item)
        db.flush()
        protections[item.id] = item_approvals.state_for_item(
            db, item, actor_membership_id=actor.id, lock=True
        )
        direct_edits._require_directly_editable(
            db, item, actor, {}, check_schedule=False
        )
        plan.workspace_cards_initialized = True
        return {"action": action, "card_id": item.id, "card_version": item.card_version}, True, invalidated

    if action in {"update_time_card", "move_time_card", "delete_time_card"}:
        card = _locked_card(db, TimeCard, plan.id, operation)
        if action == "update_time_card":
            patch = dict(operation.patch)
            if set(patch) != {"time_value"}:
                raise CardInvalid("UpdateTimeCard accepts only time_value")
            value = _valid_time(patch["time_value"])
            changed = card.time_value != value
            if changed:
                card.time_value = value
                card.card_version += 1
            return {"action": action, "card_id": card.id, "card_version": card.card_version}, changed, invalidated
        if action == "move_time_card":
            target_date = _required_date(operation.day_date)
            _validate_date_in_trip(trip, target_date)
            changed = _move_card(
                db, TimeCard, card, target_date, operation.before_card_id, trip
            )
            if changed:
                card.card_version += 1
            return {"action": action, "card_id": card.id, "card_version": card.card_version}, changed, invalidated
        db.delete(card)
        plan.workspace_cards_initialized = True
        return {"action": action, "card_id": card.id, "deleted": True}, True, invalidated

    if action in {"replace_activity_card", "move_activity_card", "delete_activity_card"}:
        item = _locked_card(db, PlanItem, plan.id, operation)
        state = protections.get(item.id) or item_approvals.state_for_item(
            db, item, actor_membership_id=actor.id, lock=True
        )
        if action == "replace_activity_card":
            patch = dict(operation.patch)
            allowed = {
                "title", "local_title", "place", "duration_min", "price_per_person",
                "lat", "lng", "photo_url", "tags",
            }
            if not patch or set(patch) - allowed:
                raise CardInvalid("ReplaceActivityCard accepts activity content fields only")
            normalized, _replacement = direct_edits._normalize_update_patch(trip, item, patch)
            direct_edits._require_directly_editable(
                db, item, actor, normalized, check_schedule=False
            )
            before = direct_edits._item_state(item)
            applied = direct_edits._apply_update(db, item, normalized)
            changed = direct_edits._item_state(item) != before
            if changed:
                item.card_version += 1
                item_approvals.invalidate_for_content_change(db, item)
                invalidated.add(item.id)
                helpers.log_plan_change(
                    db, item, "card_operation", applied, actor_membership_id=actor.id
                )
                if state.protected and actor.role == "organizer":
                    db.add(
                        UpdateNotice(
                            trip_id=trip.id,
                            plan_item_id=item.id,
                            kind="plan",
                            title=f"{item.title} was updated",
                            body=direct_edits._protected_update_notice_body(applied),
                        )
                    )
            return {"action": action, "card_id": item.id, "card_version": item.card_version}, changed, invalidated
        if action == "move_activity_card":
            target_date = _required_date(operation.day_date)
            _validate_date_in_trip(trip, target_date)
            direct_edits._require_directly_editable(db, item, actor, {}, check_schedule=False)
            changed = _move_card(
                db, PlanItem, item, target_date, operation.before_card_id, trip
            )
            if changed:
                item.card_version += 1
            return {"action": action, "card_id": item.id, "card_version": item.card_version}, changed, invalidated
        direct_edits._require_directly_editable(
            db, item, actor, {"remove": True}, check_schedule=False
        )
        item.settledness = "removed"
        item.card_version += 1
        item_approvals.invalidate_for_content_change(db, item)
        invalidated.add(item.id)
        helpers.log_plan_change(
            db, item, "card_operation", {"remove": True}, actor_membership_id=actor.id
        )
        if state.protected and actor.role == "organizer":
            db.add(
                UpdateNotice(
                    trip_id=trip.id,
                    plan_item_id=item.id,
                    kind="plan",
                    title=f"{item.title} was removed",
                    body=direct_edits._protected_update_notice_body({"remove": True}),
                )
            )
        return {"action": action, "card_id": item.id, "deleted": True}, True, invalidated

    raise CardInvalid("Card operation is not supported")


def _locked_card(db: Session, model, plan_id: str, operation: CardOperation):
    if not operation.card_id or operation.expected_version is None:
        raise CardInvalid("Existing card operations require card_id and expected_version")
    card = db.scalar(
        select(model)
        .where(model.id == operation.card_id, model.plan_id == plan_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    if card is None or isinstance(card, PlanItem) and card.settledness == "removed":
        raise CardNotFound("Card is no longer available")
    if card.card_version != operation.expected_version:
        raise CardConflict(
            "stale_card_version",
            "This card changed. Refresh and retry with its current version.",
            current_version=card.card_version,
        )
    return card


def _move_card(db: Session, model, card, target_date: date, before_card_id: str | None, trip: Trip) -> bool:
    _validate_date_in_trip(trip, target_date)
    lane = list(
        db.scalars(
            select(model)
            .where(model.plan_id == card.plan_id, model.day_date == target_date, model.id != card.id)
            .order_by(model.position_key, model.id)
            .with_for_update()
        ).all()
    )
    insertion = _anchor_index(lane, before_card_id)
    if card.day_date == target_date:
        current_lane = list(
            db.scalars(
                select(model)
                .where(model.plan_id == card.plan_id, model.day_date == target_date)
                .order_by(model.position_key, model.id)
            ).all()
        )
        current_index = next(i for i, row in enumerate(current_lane) if row.id == card.id)
        if current_index == insertion:
            return False
    left = lane[insertion - 1].position_key if insertion > 0 else None
    right = lane[insertion].position_key if insertion < len(lane) else None
    try:
        key = key_between(left, right)
    except PositionKeyError as exc:
        raise CardConflict("ordering_conflict", "The requested card position is no longer available.") from exc
    changed = card.day_date != target_date or card.position_key != key
    if changed:
        card.day_date = target_date
        card.day_index = _day_index(trip, target_date)
        card.position_key = key
    return changed


def _insertion_key(db: Session, model, plan_id: str, day_date: date, before_card_id: str | None, exclude_id: str | None) -> str:
    lane = list(
        db.scalars(
            select(model)
            .where(model.plan_id == plan_id, model.day_date == day_date)
            .order_by(model.position_key, model.id)
            .with_for_update()
        ).all()
    )
    if exclude_id:
        lane = [card for card in lane if card.id != exclude_id]
    insertion = _anchor_index(lane, before_card_id)
    left = lane[insertion - 1].position_key if insertion > 0 else None
    right = lane[insertion].position_key if insertion < len(lane) else None
    try:
        return key_between(left, right)
    except PositionKeyError as exc:
        raise CardConflict("ordering_conflict", "The requested card position is no longer available.") from exc


def _anchor_index(lane: Sequence[object], before_card_id: str | None) -> int:
    if before_card_id is None:
        return len(lane)
    index = next((i for i, card in enumerate(lane) if card.id == before_card_id), None)
    if index is None:
        raise CardConflict("stale_target_anchor", "The target card no longer belongs to this Plan and date.")
    return index


def _projection(db: Session, plan_id: str) -> tuple[list[TimeCard], list[PlanItem], WorkspaceProjection]:
    times = list(db.scalars(select(TimeCard).where(TimeCard.plan_id == plan_id)).all())
    activities = list(
        db.scalars(
            select(PlanItem).where(PlanItem.plan_id == plan_id, PlanItem.settledness != "removed")
        ).all()
    )
    return times, activities, project_workspace(times, activities, plan_id=plan_id)


def _schedule_signature(projection: WorkspaceProjection) -> dict[str, tuple[date, float | None]]:
    return {
        entry.activity_card_id: (entry.day_date, entry.time_value)
        for entry in projection.activities
    }


def _required_date(value: date | None) -> date:
    if value is None or isinstance(value, datetime):
        raise CardInvalid("Card operation requires a calendar date")
    return value


def _validate_date_in_trip(trip: Trip, day_date: date) -> None:
    if trip.preferred_start_date and day_date < trip.preferred_start_date:
        raise CardInvalid("Card date is before this Trip starts")
    if trip.preferred_end_date and day_date > trip.preferred_end_date:
        raise CardInvalid("Card date is after this Trip ends")


def _valid_time(value: object) -> float:
    try:
        hour = float(value)
    except (TypeError, ValueError) as exc:
        raise CardInvalid("Time value must be numeric") from exc
    if not 0 <= hour < 24:
        raise CardInvalid("Time value must be within 0..24")
    return hour


def _day_index(trip: Trip, day_date: date) -> int:
    return (day_date - trip.preferred_start_date).days + 1 if trip.preferred_start_date else 1


def _time_card_out(card: TimeCard) -> dict[str, object]:
    return {
        "id": card.id,
        "day_date": card.day_date.isoformat(),
        "time_value": card.time_value,
        "position_key": card.position_key,
        "card_version": card.card_version,
    }


def _activity_card_out(item: PlanItem) -> dict[str, object]:
    return {
        "id": item.id,
        "day_date": item.day_date.isoformat(),
        "position_key": item.position_key,
        "card_version": item.card_version,
        "content_version": item.content_version,
        "title": item.title,
        "local_title": item.local_title,
        "place": item.place,
        "duration_min": item.duration_min,
        "price_per_person": item.price_per_person,
        "tags": item.tags or [],
        "dietary_tags": item.dietary_tags or [],
        "is_meal": item.is_meal,
        "lat": item.lat,
        "lng": item.lng,
        "photo_url": item.photo_url,
        "settledness": item.settledness,
    }


def _validate_command(command: CardCommand) -> None:
    if not _IDEMPOTENCY_KEY.fullmatch(command.idempotency_key):
        raise CardInvalid("Idempotency key has an invalid representation")
    if not command.operations:
        raise CardInvalid("At least one card operation is required")
    allowed = {
        "create_time_card", "update_time_card", "move_time_card", "delete_time_card",
        "create_activity_card", "replace_activity_card", "move_activity_card", "delete_activity_card",
    }
    targets: set[str] = set()
    for operation in command.operations:
        if operation.action not in allowed:
            raise CardInvalid("Card operation is not supported")
        if operation.action.startswith("create_"):
            if operation.card_id is not None or operation.expected_version is not None:
                raise CardInvalid("Create operations cannot carry an existing card version")
            if operation.patch:
                raise CardInvalid("Create operations do not accept a patch")
            if operation.action == "create_time_card":
                if operation.day_date is None or operation.time_value is None:
                    raise CardInvalid("CreateTimeCard requires a date and time value")
                if operation.title is not None or operation.place is not None:
                    raise CardInvalid("CreateTimeCard cannot carry activity fields")
            elif operation.day_date is None or not (operation.title or "").strip():
                raise CardInvalid("CreateActivityCard requires a date and title")
            if operation.action == "create_activity_card" and operation.time_value is not None:
                raise CardInvalid("CreateActivityCard cannot carry a time value")
            continue
        if (
            not operation.card_id
            or isinstance(operation.expected_version, bool)
            or operation.expected_version is None
            or operation.expected_version < 1
        ):
            raise CardInvalid("Existing card operations require card_id and positive expected_version")
        if operation.title is not None or operation.place is not None:
            raise CardInvalid("Existing card operations cannot carry create fields")
        if operation.card_id in targets:
            raise CardInvalid("Each card may be targeted only once per batch")
        targets.add(operation.card_id)
        if operation.action == "update_time_card" and set(operation.patch) != {"time_value"}:
            raise CardInvalid("UpdateTimeCard accepts only time_value")
        if operation.action == "replace_activity_card":
            allowed_patch = {
                "title", "local_title", "place", "duration_min", "price_per_person",
                "lat", "lng", "photo_url", "tags",
            }
            if not operation.patch or set(operation.patch) - allowed_patch:
                raise CardInvalid("ReplaceActivityCard accepts activity content fields only")
        if operation.action in {"move_time_card", "move_activity_card"} and operation.day_date is None:
            raise CardInvalid("Move operations require a target date")
        if operation.action in {"move_time_card", "move_activity_card"} and operation.patch:
            raise CardInvalid("Move operations do not accept content patches")
        if operation.action != "update_time_card" and operation.time_value is not None:
            raise CardInvalid("This card operation cannot carry a time value")
        if operation.action in {"update_time_card", "replace_activity_card", "delete_time_card", "delete_activity_card"} and operation.day_date is not None:
            raise CardInvalid("This card operation cannot carry a target date")
        if operation.action not in {"move_time_card", "move_activity_card"} and operation.before_card_id is not None:
            raise CardInvalid("Only move and create operations accept a target anchor")
        if operation.action in {"update_time_card", "move_time_card", "delete_time_card"} and (operation.title is not None or operation.place is not None):
            raise CardInvalid("Time Card operations cannot carry activity fields")
        if operation.action in {"move_time_card", "move_activity_card", "delete_time_card", "delete_activity_card"} and operation.patch:
            raise CardInvalid("This card operation does not accept a patch")


def _fingerprint(command: CardCommand) -> str:
    try:
        encoded = canonical_request_json(
            _OPERATION_CODE,
            {
                "plan_id": command.plan_id,
                "operations": [
                    {
                        "action": operation.action,
                        "card_id": operation.card_id,
                        "expected_version": operation.expected_version,
                        "patch": dict(operation.patch),
                        "day_date": operation.day_date,
                        "time_value": operation.time_value,
                        "title": operation.title,
                        "place": operation.place,
                        "before_card_id": operation.before_card_id,
                    }
                    for operation in command.operations
                ],
            },
            fingerprint_version=_FINGERPRINT_VERSION,
        )
    except (CanonicalPayloadError, TypeError, ValueError) as exc:
        raise CardInvalid("Card operation has an invalid representation") from exc
    return hashlib.sha256(encoded).hexdigest()


def _replay(stored: MutationIdempotency, fingerprint: str) -> CardCommandResult:
    if (
        stored.operation_code != _OPERATION_CODE
        or stored.request_hmac != fingerprint
        or stored.hmac_key_version != _FINGERPRINT_KIND
        or stored.fingerprint_version != _FINGERPRINT_VERSION
        or stored.expires_at <= datetime.now(timezone.utc)
    ):
        raise CardIdempotencyConflict("Idempotency key belongs to a different or expired operation")
    if stored.resulting_plan_revision is None:
        raise CardIdempotencyConflict("Stored card operation result is incomplete")
    return CardCommandResult(payload=dict(stored.outcome_json), replayed=True)
