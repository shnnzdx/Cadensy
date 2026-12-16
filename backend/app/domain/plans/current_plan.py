"""Canonical selection for the Trip's already-published current Plan.

Planner publication reuses the first Plan row created for a Trip.  Keep every
reader on that contract, with an ID tie-breaker for deterministic legacy data.
This does not promote a later candidate Plan or change publication behavior.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import Plan


def current_plan_for_trip(
    db: Session, trip_id: str, *, lock: bool = False
) -> Plan | None:
    statement = (
        select(Plan)
        .where(Plan.trip_id == trip_id)
        .order_by(Plan.created_at.asc().nulls_last(), Plan.id.asc())
        .limit(1)
    )
    if lock:
        statement = statement.execution_options(populate_existing=True).with_for_update()
    return db.scalar(statement)
