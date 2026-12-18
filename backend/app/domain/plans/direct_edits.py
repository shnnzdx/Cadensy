"""Small, authoritative write path for Collaboration V2 direct plan edits.

This module deliberately owns only the new direct-edit contract. It does not
activate the retired B2C/B3 adapters, require an HMAC configuration value, or
create legacy decision rounds. The request session is already authenticated by
the API dependency; this writer rechecks Trip scope while holding the Plan and
its active items, then performs one short conditional transaction.

Every ordinary mutation (update, explicit-placement add, delete) is normalized
into final item values first.  Constraint classification, the projected budget
and persistence all read those same final values.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
import hashlib
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from data.poi_chicago import POIS

from ...db.models import MutationIdempotency, Plan, PlanItem, TimeCard, Trip, TripMembership, UpdateNotice
from ..idempotency import CanonicalPayloadError, canonical_request_json
from ..membership_policy import is_current_participant
from ..trips.probing_defense import (
    DEFAULT_PROBING_TRACKER,
    feasible_alternative_for_category,
    probing_categories_for_patch,
    public_category_for_code,
)
from . import classification, helpers, item_approvals
from .card_ordering import key_between
from .schedule_conflicts import advisory_issues
from .workspace_cards import initialize_workspace_cards
from .workspace_cards import project_workspace


_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_OPERATION_CODE = "direct_plan_edit"
_FINGERPRINT_VERSION = 1
_FINGERPRINT_KIND = "direct-v1-sha256"
_IDEMPOTENCY_WINDOW = timedelta(hours=24)

DEFAULT_ADD_DURATION_MIN = 30
_MAX_DURATION_MIN = 24 * 60
# A replaced place no longer carries the previous place's provenance, and the
# client cannot certify facts it supplies, so the item is honestly unverified.
_REPLACEMENT_SOURCE = "not_verified"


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
    def __init__(
        self,
        *,
        code: str,
        message: str,
        category: str | None = None,
        suggested_alternative: str | None = None,
        probing_mitigated: bool = False,
    ):
        self.code = code
        self.message = message
        self.category = category
        self.suggested_alternative = suggested_alternative
        self.probing_mitigated = probing_mitigated
        super().__init__(message)


@dataclass(frozen=True)
class DirectEditOperation:
    action: str
    item_id: str | None = None
    patch: Mapping[str, object] = field(default_factory=dict)
    # Fields for ``action == "add"``: an explicit slot on an explicit date.
    title: str | None = None
    day_date: date | None = None
    start_hour: float | None = None
    duration_min: int | None = None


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


@dataclass(frozen=True)
class _PlannedUpdate:
    item: PlanItem
    patch: dict[str, object]
    replacement: bool


@dataclass(frozen=True)
class _PlannedAdd:
    title: str
    day_date: date
    day_index: int
    start_hour: float
    duration_min: int


@dataclass(frozen=True)
class _PlannedDelete:
    item: PlanItem


_Planned = _PlannedUpdate | _PlannedAdd | _PlannedDelete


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
    original_card_versions = {item.id: item.card_version for item in active_items}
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

    # Compatibility only: the old combined-item endpoint derives a currently
    # paired TimeCard by rank. It never stores a TimeCard-to-PlanItem link.
    if active_items and not plan.workspace_cards_initialized:
        initialize_workspace_cards(db, plan=plan, activities=active_items)

    planned = _plan_operations(trip, active_items, items_by_id, command.operations)
    known_total, total_is_complete = _projected_trip_total(active_items, planned)
    for step in planned:
        if isinstance(step, _PlannedAdd):
            continue
        patch = step.patch if isinstance(step, _PlannedUpdate) else {"remove": True}
        _validate_patch_in_trip_window(trip, patch)
        _require_directly_editable(
            db,
            step.item,
            actor,
            patch,
            trip_total_after=known_total,
            check_schedule=False,
        )

    time_cards_before = db.scalars(
        select(TimeCard).where(TimeCard.plan_id == plan.id)
    ).all()
    before_projection = project_workspace(time_cards_before, active_items, plan_id=plan.id)
    before_schedule = _projected_schedule_signature(before_projection)
    protection_before_schedule = {
        item.id: item_approvals.state_for_item(
            db, item, actor_membership_id=actor.id, lock=True
        )
        for item in active_items
    }

    requested_items: list[PlanItem] = []
    deleted_item_ids: list[str] = []
    pending_logs: list[tuple[PlanItem, dict[str, object]]] = []
    protected_organizer_edits: list[tuple[PlanItem, dict[str, object]]] = []
    state_changed = False
    invalidated_ids: set[str] = set()
    for step in planned:
        if isinstance(step, _PlannedUpdate):
            item = step.item
            before = _item_state(item)
            paired_time = _legacy_paired_time_card(db, item)
            _adapt_legacy_schedule_change(
                db, item, step.patch, paired_time,
                activity_lane=active_items,
                time_lane=time_cards_before,
            )
            protection_before = item_approvals.state_for_item(
                db, item, actor_membership_id=actor.id
            )
            applied = _apply_update(db, item, step.patch)
            if _item_state(item) != before:
                item.card_version += 1
                item_approvals.invalidate_for_content_change(db, item)
                invalidated_ids.add(item.id)
                pending_logs.append((item, applied))
                if protection_before.protected and actor.role == "organizer":
                    protected_organizer_edits.append((item, applied))
                state_changed = True
            requested_items.append(item)
            continue

        if isinstance(step, _PlannedAdd):
            activity_position_key, time_position_key = _legacy_insert_position_keys(
                db, plan.id, step.day_date, step.start_hour
            )
            item = PlanItem(
                plan_id=plan.id,
                day_index=step.day_index,
                day_date=step.day_date,
                position_key=activity_position_key,
                start_hour=step.start_hour,
                duration_min=step.duration_min,
                title=step.title,
                local_title=None,
                place=step.title,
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
            db.add(
                TimeCard(
                    plan_id=plan.id,
                    day_index=step.day_index,
                    day_date=step.day_date,
                    time_value=step.start_hour,
                    position_key=time_position_key,
                )
            )
            # A direct add publishes both independent lanes atomically.  This
            # also completes the one-time legacy conversion for an empty Plan,
            # so a later edit must not rebuild this already-published card.
            plan.workspace_cards_initialized = True
            _require_directly_editable(
                db,
                item,
                actor,
                {},
                trip_total_after=known_total,
                check_schedule=False,
            )
            pending_logs.append((item, {"add": True, "item": _item_out(item)}))
            items_by_id[item.id] = item
            requested_items.append(item)
            state_changed = True
            continue

        item = step.item
        before = _item_state(item)
        paired_time = _legacy_paired_time_card(db, item)
        protection_before = item_approvals.state_for_item(
            db, item, actor_membership_id=actor.id
        )
        # Keep this writer's content-version invalidation in one place.  The
        # legacy orchestrator also invalidates approvals for its own writers.
        item.settledness = "removed"
        if paired_time is not None:
            db.delete(paired_time)
        applied = {"remove": True}
        if _item_state(item) != before:
            item_approvals.invalidate_for_content_change(db, item)
            invalidated_ids.add(item.id)
            pending_logs.append((item, applied))
            if protection_before.protected and actor.role == "organizer":
                protected_organizer_edits.append((item, applied))
            state_changed = True
            deleted_item_ids.append(item.id)
        items_by_id.pop(item.id, None)

    active_after = list(items_by_id.values())
    time_cards_after = db.scalars(
        select(TimeCard).where(TimeCard.plan_id == plan.id)
    ).all()
    after_projection = project_workspace(time_cards_after, active_after, plan_id=plan.id)
    after_schedule = _projected_schedule_signature(after_projection)
    schedule_affected = {
        item_id
        for item_id in set(before_schedule) | set(after_schedule)
        if before_schedule.get(item_id) != after_schedule.get(item_id)
    }
    directly_rescheduled_ids = {
        step.item.id
        for step in planned
        if isinstance(step, _PlannedUpdate)
        and ({"day_date", "start_hour"} & set(step.patch))
    }
    active_after_by_id = {item.id: item for item in active_after}
    for item_id in sorted(schedule_affected):
        item = active_after_by_id.get(item_id)
        protection = protection_before_schedule.get(item_id)
        if item is None or protection is None:
            continue
        if protection.reason == "actual_booking" and item_id not in directly_rescheduled_ids:
            raise DirectEditBlocked(
                code="booked_schedule_change",
                message="A booked activity's projected date or time cannot be changed through a direct edit.",
            )
        if protection.protected and actor.role != "organizer":
            raise DirectEditBlocked(
                code="protected_item",
                message="This edit changes the projected schedule of a protected activity.",
            )
        projected_time = after_schedule[item_id][1]
        try:
            _require_directly_editable(
                db,
                item,
                actor,
                {"day_date": after_schedule[item_id][0], "start_hour": projected_time},
                trip_total_after=known_total,
                check_schedule=False,
            )
        except DirectEditError:
            raise
        if projected_time is not None and item.start_hour != projected_time:
            item.start_hour = projected_time
        if item.card_version == original_card_versions.get(item_id):
            item.card_version += 1
            state_changed = True
        if item_id not in invalidated_ids:
            item_approvals.invalidate_for_content_change(db, item)
            invalidated_ids.add(item_id)
            pending_logs.append((item, {"projected_schedule_changed": True}))
            state_changed = True
        already_notified = any(
            noticed.id == item_id for noticed, _ in protected_organizer_edits
        )
        if protection.protected and actor.role == "organizer" and not already_notified:
            db.add(
                UpdateNotice(
                    trip_id=trip.id,
                    plan_item_id=item.id,
                    kind="plan",
                    title=f"{item.title} was rescheduled",
                    body="The organizer changed this activity's projected date or time. Review the Current Plan for the updated itinerary.",
                )
            )

    if state_changed:
        if plan.planning_publication:
            plan.estimated_total_per_person = None
        elif _command_changes_price_knowledge(planned):
            # An incomplete price set stays unknown rather than posing as a
            # smaller (or zero) total that was never actually established.
            plan.estimated_total_per_person = known_total if total_is_complete else None
        for item, applied in pending_logs:
            helpers.log_plan_change(db, item, "direct_edit", applied, actor_membership_id=actor.id)
        for item, applied in protected_organizer_edits:
            db.add(
                UpdateNotice(
                    trip_id=trip.id,
                    plan_item_id=item.id,
                    kind="plan",
                    title=f"{item.title} was updated",
                    body=_protected_update_notice_body(applied),
                )
            )
        plan.revision += 1
    db.flush()
    current_items = list(
        db.scalars(
            select(PlanItem).where(
                PlanItem.plan_id == plan.id, PlanItem.settledness != "removed"
            )
        ).all()
    )
    current_times = list(
        db.scalars(select(TimeCard).where(TimeCard.plan_id == plan.id)).all()
    )
    current_projection = project_workspace(current_times, current_items, plan_id=plan.id)
    payload = {
        "plan_id": plan.id,
        "plan_revision": plan.revision,
        "items": [_item_out(item) for item in requested_items],
        "deleted_item_ids": deleted_item_ids,
        "issues": advisory_issues(current_times, current_items, current_projection),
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


def _protected_update_notice_body(applied: Mapping[str, object]) -> str:
    """Describe the public PlanChange patch without exposing private constraints."""

    if applied.get("remove"):
        detail = "Activity removed"
    else:
        labels = {
            "day_date": "Date changed", "start_hour": "Time changed",
            "duration_min": "Duration changed", "title": "Activity details changed",
            "place": "Location changed", "price_per_person": "Price changed",
            "tags": "Activity tags changed", "dietary_tags": "Dietary tags changed",
            "is_meal": "Meal setting changed",
        }
        changes = [label for field, label in labels.items() if field in applied]
        detail = "; ".join(changes) if changes else "Activity details changed"
    return f"{detail}. Review the Current Plan for the updated itinerary."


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
            if not (operation.title or "").strip():
                raise DirectEditInvalid("A direct add needs a title")
            if operation.day_date is None or operation.start_hour is None:
                raise DirectEditInvalid("A direct add needs day_date and start_hour")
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
                        "day_date": operation.day_date.isoformat() if operation.day_date else None,
                        "start_hour": operation.start_hour,
                        "duration_min": operation.duration_min,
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


# ---------------------------------------------------------------------------
# Normalization: turn each requested operation into final, validated values.
# ---------------------------------------------------------------------------


def _plan_operations(
    trip: Trip,
    active_items: Sequence[PlanItem],
    items_by_id: Mapping[str, PlanItem],
    operations: Sequence[DirectEditOperation],
) -> list[_Planned]:
    planned: list[_Planned] = []
    for operation in operations:
        if operation.action == "add":
            planned.append(_plan_add(trip, active_items, operation))
        elif operation.action == "delete":
            planned.append(_PlannedDelete(_active_item(items_by_id, operation.item_id)))
        else:
            item = _active_item(items_by_id, operation.item_id)
            patch, replacement = _normalize_update_patch(trip, item, operation.patch)
            planned.append(_PlannedUpdate(item, patch, replacement))
    return planned


def _plan_add(
    trip: Trip, active_items: Sequence[PlanItem], operation: DirectEditOperation
) -> _PlannedAdd:
    title = (operation.title or "").strip()
    if not title:
        raise DirectEditInvalid("A direct add needs a title")
    day_date = operation.day_date
    if not isinstance(day_date, date) or isinstance(day_date, datetime):
        raise DirectEditInvalid("Direct add day_date must be a calendar date")
    _validate_patch_in_trip_window(trip, {"day_date": day_date})

    start_hour = float(operation.start_hour)
    duration = (
        DEFAULT_ADD_DURATION_MIN if operation.duration_min is None else operation.duration_min
    )
    if not 0 <= start_hour < 24:
        raise DirectEditInvalid("Direct add start_hour must be from 0 up to 24")
    if isinstance(duration, bool) or not isinstance(duration, int) or not 0 < duration <= _MAX_DURATION_MIN:
        raise DirectEditInvalid("Direct add duration_min must be a positive whole number of minutes")
    if start_hour + duration / 60 > 24 + 1e-9:
        raise DirectEditInvalid("A direct add must finish before the day ends")
    return _PlannedAdd(
        title=title,
        day_date=day_date,
        day_index=_new_item_day_index(trip, active_items, day_date),
        start_hour=start_hour,
        duration_min=duration,
    )


def _new_item_day_index(trip: Trip, active_items: Sequence[PlanItem], day_date: date) -> int:
    """Return the canonical day index without persisting a Day entity."""

    if trip.preferred_start_date:
        return max(1, (day_date - trip.preferred_start_date).days + 1)
    for item in active_items:
        if item.day_date == day_date:
            return item.day_index
    if not active_items:
        return 1
    raise DirectEditInvalid("Choose a date that already has plans; this Trip has no start date")


def _same_text(left: object, right: object) -> bool:
    return " ".join(str(left or "").split()).casefold() == " ".join(str(right or "").split()).casefold()


def _match_trusted_curated_poi(trip: Trip, title: str) -> dict[str, object] | None:
    """Return curated Chicago POI facts only on an exact normalized title match.

    Never falls back to fuzzy substring or neighborhood/area matching, which
    would copy an unrelated landmark's coordinates onto an unknown venue.
    """

    if "chicago" not in (trip.destination or "").casefold():
        return None
    title_key = helpers.poi_key(title)
    if not title_key:
        return None
    for raw in POIS:
        if helpers.poi_key(raw[0]) == title_key:
            return {
                "title": raw[0],
                "area": raw[1],
                "lat": raw[2],
                "lng": raw[3],
                "diet": list(raw[10]) if len(raw) > 10 else [],
                "tags": list(raw[11]) if len(raw) > 11 else [],
                "photo_url": raw[12] if len(raw) > 12 else None,
            }
    return None


def _normalize_update_patch(
    trip: Trip, item: PlanItem, raw_patch: Mapping[str, object]
) -> tuple[dict[str, object], bool]:
    """Return the final patch and whether it is a material place replacement.

    Omission semantics (see the task README):

    * A patch without ``title``/``place`` change is *ordinary*: omitted fields
      are preserved; ``null`` clears only the clearable ones.
    * A patch whose ``title`` or ``place`` differs from the item's current text
      is a *replacement*: every place fact is rebuilt from what the patch
      supplies (or an exact curated POI match when available), so omitted and
      ``null`` mean unknown, never "keep the old one".
    * ``title``/``place`` equal to the current text are ignored, so a no-op
      cannot erase valid metadata.
    """

    patch = dict(raw_patch)
    has_lat, has_lng = "lat" in patch, "lng" in patch
    lat, lng = patch.get("lat"), patch.get("lng")
    if has_lat != has_lng or (lat is None) != (lng is None):
        raise DirectEditInvalid("Direct edit lat and lng must be provided together")

    for key in ("title", "place"):
        if key in patch:
            text = str(patch[key]).strip()
            if not text:
                raise DirectEditInvalid(f"Direct edit {key} cannot be blank")
            patch[key] = text
    title_changed = "title" in patch and not _same_text(patch["title"], item.title)
    place_changed = "place" in patch and not _same_text(patch["place"], item.place)
    if not (title_changed or place_changed):
        patch.pop("title", None)
        patch.pop("place", None)
        return patch, False

    title = str(patch["title"]) if title_changed else item.title
    poi = _match_trusted_curated_poi(trip, title) if title_changed else None
    if "place" in patch:
        place = str(patch["place"])
    elif poi is not None:
        place = str(poi["area"])
    else:
        place = title

    if not has_lat and poi is not None:
        lat, lng = poi["lat"], poi["lng"]
    if "photo_url" in patch:
        photo_url = patch["photo_url"]
    elif poi is not None:
        photo_url = poi["photo_url"]
    else:
        photo_url = None

    if "tags" in patch:
        tags = list(patch["tags"] or [])
    elif poi is not None:
        tags = list(poi["tags"])
    else:
        tags = []

    # Meal intent (is_meal) stays with the slot; factual dietary suitability is
    # taken only from an exact curated POI match and otherwise cleared.
    dietary_tags = list(poi["diet"]) if poi is not None else []

    normalized: dict[str, object] = {
        "title": title,
        "place": place,
        "local_title": patch.get("local_title"),
        "price_per_person": patch.get("price_per_person"),
        "tags": tags,
        "dietary_tags": dietary_tags,
        "lat": lat,
        "lng": lng,
        "photo_url": photo_url,
        "source": _REPLACEMENT_SOURCE,
    }
    for key in ("start_hour", "day_date", "duration_min"):
        if key in patch:
            normalized[key] = patch[key]
    return normalized, True


def _apply_update(db: Session, item: PlanItem, patch: Mapping[str, object]) -> dict[str, object]:
    # Not ``orch._apply``: its POI step would re-derive place facts from the
    # fuzzy library and overwrite the already-normalized values.
    applied = dict(patch)
    if "day_date" in applied:
        applied["day_index"] = helpers.day_index_for_date(db, item, applied["day_date"])
    for name, value in applied.items():
        setattr(item, name, value)
    return applied


def _append_position_key(db: Session, model, plan_id: str, day_date: date) -> str:
    last = db.scalar(
        select(model.position_key)
        .where(model.plan_id == plan_id, model.day_date == day_date)
        .order_by(model.position_key.desc())
        .limit(1)
    )
    return key_between(last, None)


def _legacy_insert_position_keys(
    db: Session, plan_id: str, day_date: date, time_value: float
) -> tuple[str, str]:
    """Translate an old combined add to the same explicit rank in both lanes.

    The former API expresses chronological placement. Preserve it only when the
    existing Time lane is chronological and both lanes have the same number of
    active cards; otherwise the request cannot be mapped safely to two
    intentionally independent ranks.
    """

    activities = list(
        db.scalars(
            select(PlanItem)
            .where(
                PlanItem.plan_id == plan_id,
                PlanItem.day_date == day_date,
                PlanItem.settledness != "removed",
            )
            .order_by(PlanItem.position_key, PlanItem.id)
            .with_for_update()
        ).all()
    )
    times = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan_id, TimeCard.day_date == day_date)
            .order_by(TimeCard.position_key, TimeCard.id)
            .with_for_update()
        ).all()
    )
    if len(activities) != len(times):
        raise DirectEditInvalid(
            "The legacy combined add is unavailable while this day's card lanes are unpaired."
        )
    values = [float(card.time_value) for card in times]
    if values != sorted(values):
        raise DirectEditInvalid(
            "The legacy combined add cannot preserve this day's independently ordered Time lane."
        )
    index = next((i for i, value in enumerate(values) if value >= time_value), len(times))
    activity_key = _legacy_rank_key(db, PlanItem, plan_id, day_date, activities, index)
    time_key = _legacy_rank_key(db, TimeCard, plan_id, day_date, times, index)
    return activity_key, time_key


def _legacy_rank_key(db: Session, model, plan_id: str, day_date: date, lane, index: int) -> str:
    left = lane[index - 1].position_key if index else None
    right = lane[index].position_key if index < len(lane) else None
    reserved = set(
        db.scalars(
            select(model.position_key).where(
                model.plan_id == plan_id, model.day_date == day_date
            )
        ).all()
    )
    for _ in range(32):
        try:
            candidate = key_between(left, right)
        except ValueError as exc:
            raise DirectEditInvalid("The legacy insertion position is no longer available.") from exc
        if candidate not in reserved:
            return candidate
        left = candidate
    raise DirectEditInvalid("The legacy insertion position cannot be represented safely.")


def _legacy_paired_time_card(db: Session, item: PlanItem) -> TimeCard | None:
    """Derive a legacy combined-edit pair from current rank, never an FK."""

    activities = db.scalars(
        select(PlanItem)
        .where(
            PlanItem.plan_id == item.plan_id,
            PlanItem.day_date == item.day_date,
            PlanItem.settledness != "removed",
        )
        .order_by(PlanItem.position_key, PlanItem.id)
    ).all()
    rank = next((index for index, card in enumerate(activities) if card.id == item.id), None)
    if rank is None:
        return None
    times = db.scalars(
        select(TimeCard)
        .where(TimeCard.plan_id == item.plan_id, TimeCard.day_date == item.day_date)
        .order_by(TimeCard.position_key, TimeCard.id)
    ).all()
    return times[rank] if rank < len(times) else None


def _adapt_legacy_schedule_change(
    db: Session,
    item: PlanItem,
    patch: dict[str, object],
    paired_time: TimeCard | None,
    *,
    activity_lane: Sequence[PlanItem],
    time_lane: Sequence[TimeCard],
) -> None:
    """Keep the old combined route coherent until CW-02 card commands exist."""

    target_date = patch.get("day_date", item.day_date)
    if not isinstance(target_date, date):
        return
    date_changed = target_date != item.day_date
    if date_changed:
        # Cross-day legacy moves are an explicit combined operation: append
        # both cards together without disturbing either destination lane.
        target_activities = sorted(
            (row for row in activity_lane
             if row.day_date == target_date and row.settledness != "removed"),
            key=lambda row: (row.position_key, row.id),
        )
        patch["position_key"] = _legacy_rank_key(
            db, PlanItem, item.plan_id, target_date, target_activities, len(target_activities)
        )
    if paired_time is None:
        return
    card_changed = False
    if date_changed:
        old_time_state = (paired_time.day_date, paired_time.day_index, paired_time.position_key)
        target_times = sorted(
            (row for row in time_lane
             if row.day_date == target_date and row not in db.deleted),
            key=lambda row: (row.position_key, row.id),
        )
        time_position_key = _legacy_rank_key(
            db, TimeCard, item.plan_id, target_date, target_times, len(target_times)
        )
        paired_time.day_date = target_date
        paired_time.day_index = helpers.day_index_for_date(db, item, target_date)
        paired_time.position_key = time_position_key
        card_changed = old_time_state != (
            paired_time.day_date, paired_time.day_index, paired_time.position_key
        )
    if "start_hour" in patch:
        next_value = float(patch["start_hour"])
        if paired_time.time_value != next_value:
            paired_time.time_value = next_value
            card_changed = True
    if card_changed:
        paired_time.card_version += 1


# ---------------------------------------------------------------------------
# Classification, budget and schedule helpers.
# ---------------------------------------------------------------------------


def _require_directly_editable(
    db: Session,
    item: PlanItem,
    actor: TripMembership,
    patch: dict[str, object],
    *,
    trip_total_after: float | None = None,
    check_schedule: bool = True,
) -> None:
    protection = item_approvals.state_for_item(
        db, item, actor_membership_id=actor.id, lock=True
    )
    if protection.protected and actor.role != "organizer":
        raise DirectEditBlocked(
            code="protected_item",
            message="This activity is protected and can only be changed by the organizer.",
        )
    if protection.reason == "actual_booking" and patch.get("remove"):
        raise DirectEditBlocked(
            code="booked_item_delete",
            message="A booked activity cannot be removed through a normal itinerary edit.",
        )
    verdict = classification.classify_change(
        db,
        item,
        patch,
        actor.id,
        trip_total_after=trip_total_after,
        # No route-distance source is available in this bounded writer. Passing
        # None prevents the classifier's historical 0.0 default from posing as
        # a measured walking total.
        day_walk_km_after=None,
        check_schedule=check_schedule,
    )
    # V2 direct edits no longer open legacy Notice/Round/Confirm workflows.
    # Classification remains authoritative for hard constraints and conflicts.
    plan = item.plan
    trip_id = plan.trip_id
    required_categories = classification.trip_required_categories(
        db, trip_id, trip_currency=plan.currency
    )
    if verdict.path.value == "notice" or not verdict.findings:
        for touched_category in probing_categories_for_patch(patch):
            if touched_category in required_categories:
                DEFAULT_PROBING_TRACKER.record_check(
                    trip_id=trip_id,
                    actor_membership_id=actor.id,
                    category=touched_category,
                    blocked=False,
                    has_category_constraint=True,
                )
        return
    if verdict.path.value == "confirm":
        code = "hard_constraint" if verdict.findings else "protected_item"
    elif verdict.path.value == "round" and "time already has another plan" in verdict.headline.lower():
        code = "schedule_conflict"
    else:
        code = "protected_item"
    if code == "hard_constraint" and verdict.findings:
        primary = verdict.findings[0]
        category = public_category_for_code(primary.code)
        result = (
            DEFAULT_PROBING_TRACKER.record_check(
                trip_id=trip_id,
                actor_membership_id=actor.id,
                category=category,
                blocked=True,
                has_category_constraint=True,
            )
            if category is not None
            else None
        )
        if result is not None and result.probing_mitigated:
            raise DirectEditBlocked(
                code=code,
                message=result.message or primary.safe_text,
                category=category,
                suggested_alternative=result.suggested_alternative
                or feasible_alternative_for_category(category),
                probing_mitigated=True,
            )
        raise DirectEditBlocked(
            code=code,
            message=primary.safe_text,
            category=category,
            suggested_alternative=feasible_alternative_for_category(category),
            probing_mitigated=False,
        )
    raise DirectEditBlocked(code=code, message=verdict.headline)


def _projected_trip_total(
    active_items: Sequence[PlanItem], planned: Sequence[_Planned]
) -> tuple[float | None, bool]:
    """Return ``(sum of known prices or None, whether every price is known)``.

    The known sum is a lower bound of the real total, so it is safe to reject a
    budget ceiling it already exceeds.  ``False`` means the full total is
    unknown and must not be reported as validated or stored as a number.
    """

    prices: dict[object, float | None] = {item.id: item.price_per_person for item in active_items}
    for index, step in enumerate(planned):
        if isinstance(step, _PlannedAdd):
            # An explicit add collects no price: its cost is unknown, not zero.
            prices[("new", index)] = None
        elif isinstance(step, _PlannedDelete):
            prices.pop(step.item.id, None)
        elif "price_per_person" in step.patch:
            value = step.patch["price_per_person"]
            prices[step.item.id] = float(value) if value is not None else None
    if not prices:
        return 0.0, True
    known_values = [price for price in prices.values() if price is not None]
    if not known_values:
        return None, False
    return float(sum(known_values)), len(known_values) == len(prices)


def _command_changes_price_knowledge(planned: Sequence[_Planned]) -> bool:
    return any(
        isinstance(step, (_PlannedAdd, _PlannedDelete))
        or "price_per_person" in step.patch
        for step in planned
    )


def _validate_final_schedule(items: Sequence[PlanItem]) -> None:
    """Reject overlap only in the command's final active itinerary state."""

    previous_by_day: dict[object, tuple[PlanItem, float]] = {}
    for item in sorted(items, key=lambda value: (value.day_date, value.start_hour, value.id)):
        start = float(item.start_hour)
        duration = item.duration_min or classification.DEFAULT_BLOCK_MINUTES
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
        item.position_key,
        item.start_hour,
        item.duration_min,
        item.title,
        item.local_title,
        item.place,
        item.price_per_person,
        item.tags,
        item.dietary_tags,
        item.lat,
        item.lng,
        item.photo_url,
        item.source,
        item.settledness,
    )


def _projected_schedule_signature(projection) -> dict[str, tuple[date, float | None]]:
    return {
        entry.activity_card_id: (entry.day_date, entry.time_value)
        for entry in projection.activities
    }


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
