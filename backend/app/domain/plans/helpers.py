"""Small PlanItem write, date-index, and POI normalization helpers."""

from __future__ import annotations

from datetime import date
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import PlanChange, PlanItem, Trip


def json_patch(patch: dict) -> dict:
    return {
        key: value.isoformat() if hasattr(value, "isoformat") else value
        for key, value in patch.items()
    }


def log_plan_change(db: Session, item: PlanItem, origin: str, patch: dict, **extra) -> None:
    db.add(
        PlanChange(
            plan_id=item.plan_id,
            plan_item_id=item.id,
            origin=origin,
            patch=json_patch(patch),
            **extra,
        )
    )


def day_index_for_date(db: Session, item: PlanItem, day_date: date) -> int:
    trip = db.get(Trip, item.plan.trip_id)
    if trip and trip.preferred_start_date:
        return max(1, (day_date - trip.preferred_start_date).days + 1)

    dates = list(
        db.scalars(
            select(PlanItem.day_date)
            .where(PlanItem.plan_id == item.plan_id)
            .distinct()
            .order_by(PlanItem.day_date)
        )
    )
    if day_date not in dates:
        dates.append(day_date)
        dates.sort()
    return dates.index(day_date) + 1


def poi_key(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()
