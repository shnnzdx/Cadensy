"""Destination identity resolution and public knowledge read service."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import DestinationKnowledge, Trip
from ..places import service as place_service
from .catalog_data import CITY_KEY_ALIASES, SUPPORTED_CURRENCIES
from .fx import _ensure_utc, _parse_iso_datetime, lookup_fx_quote


def _now() -> datetime:
    return datetime.now(timezone.utc)


def resolve_destination_key(destination: str | None) -> str | None:
    """Resolve a free-text trip destination into a stable public destination_key.

    Reuses `place_service.normalize_destination` first, then matches only
    explicitly recognized city keys. Unknown or ambiguous destinations return
    None so we never match the wrong city.
    """
    if not destination or not str(destination).strip():
        return None
    normalized = place_service.normalize_destination(str(destination))
    city = normalized.split(",", 1)[0].strip()
    if not city:
        return None
    compact = re.sub(r"[^a-z0-9]", "", city.casefold())
    return CITY_KEY_ALIASES.get(compact)


def _trip_duration_days(trip: Trip) -> int | None:
    if trip.preferred_start_date is None or trip.preferred_end_date is None:
        return None
    if trip.preferred_end_date < trip.preferred_start_date:
        return None
    return (trip.preferred_end_date - trip.preferred_start_date).days + 1


def _budget_guide_payload(
    row: DestinationKnowledge | None, *, now: datetime
) -> dict[str, Any]:
    if row is None or not isinstance(row.budget_guide, dict):
        return {
            "availability_status": "missing",
            "currency": None,
            "daily_per_person": None,
            "food_drinks": None,
            "activities_admission": None,
            "local_transport": None,
            "provenance": None,
        }

    guide = row.budget_guide
    provenance = guide.get("provenance") if isinstance(guide.get("provenance"), dict) else {}
    sources = provenance.get("sources") if isinstance(provenance.get("sources"), list) else []
    guide_currency = str(guide.get("currency") or "").strip().upper()
    daily = guide.get("daily_per_person")
    if not guide_currency or not isinstance(daily, dict) or not sources:
        return {
            "availability_status": "unavailable",
            "currency": guide_currency or None,
            "daily_per_person": None,
            "food_drinks": None,
            "activities_admission": None,
            "local_transport": None,
            "provenance": provenance or None,
        }

    expires_at = _ensure_utc(row.expires_at) or _parse_iso_datetime(
        provenance.get("expires_at")
    )
    status = "stale" if (expires_at is None or expires_at <= now) else "available"
    return {
        "availability_status": status,
        "currency": guide_currency,
        "daily_per_person": daily,
        "food_drinks": guide.get("food_drinks"),
        "activities_admission": guide.get("activities_admission"),
        "local_transport": guide.get("local_transport"),
        "provenance": {
            "sources": sources,
            "as_of_date": provenance.get("as_of_date")
            or (row.as_of_date.isoformat() if row.as_of_date else None),
            "expires_at": expires_at.isoformat() if expires_at else None,
            "assumptions": provenance.get("assumptions") or "",
        },
    }


def get_destination_knowledge_for_trip(
    db: Session,
    trip: Trip,
    *,
    member_currency: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the public Destination Knowledge + Budget Guide + FX response for a trip.

    Never triggers external/paid research and never includes private member data.
    """
    current_time = _ensure_utc(now) or _now()
    trip_currency = (trip.currency or "USD").strip().upper()
    effective_member_currency = (
        str(member_currency).strip().upper()
        if member_currency and str(member_currency).strip()
        else trip_currency
    )
    normalized_dest = place_service.normalize_destination(trip.destination or "")
    dest_key = resolve_destination_key(trip.destination)

    row: DestinationKnowledge | None = None
    if dest_key is not None:
        row = db.scalar(
            select(DestinationKnowledge).where(
                DestinationKnowledge.destination_key == dest_key
            )
        )

    if row is None:
        catalog_payload = {
            "availability_status": "missing",
            "destination_key": dest_key,
            "catalog_version": None,
            "items": [],
        }
    else:
        items = list(row.experience_catalog or [])
        catalog_payload = {
            "availability_status": "available" if items else "missing",
            "destination_key": row.destination_key,
            "catalog_version": row.catalog_version,
            "items": items,
        }

    guide_payload = _budget_guide_payload(row, now=current_time)
    guide_currency = guide_payload.get("currency")
    guide_to_member = (
        lookup_fx_quote(
            db, guide_currency, effective_member_currency, now=current_time
        )
        if guide_currency
        else {
            "status": "missing",
            "base_currency": None,
            "quote_currency": effective_member_currency,
            "rate": None,
            "source_name": None,
            "source_url": None,
            "as_of_date": None,
            "expires_at": None,
        }
    )
    member_to_trip = lookup_fx_quote(
        db, effective_member_currency, trip_currency, now=current_time
    )

    return {
        "trip_id": trip.id,
        "trip_currency": trip_currency,
        "trip_duration_days": _trip_duration_days(trip),
        "destination": {
            "raw": trip.destination,
            "normalized": normalized_dest,
            "destination_key": row.destination_key if row else dest_key,
            "canonical_name": row.canonical_name if row else normalized_dest,
            "country_code": row.country_code if row else None,
            "resolution_status": "resolved" if row is not None else "missing",
        },
        "experience_catalog": catalog_payload,
        "budget_guide": guide_payload,
        "fx_quotes": {
            "guide_to_member": guide_to_member,
            "member_to_trip": member_to_trip,
        },
        "supported_currencies": list(SUPPORTED_CURRENCIES),
    }


def validate_experience_reference(
    db: Session,
    *,
    trip_destination: str | None,
    experience_id: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Validate an experience_id against the public catalog for the trip's destination.

    Returns (catalog_item, destination_key) if found, or (None, resolved_key) if not.
    """
    dest_key = resolve_destination_key(trip_destination)
    if not dest_key:
        return None, None
    row = db.scalar(
        select(DestinationKnowledge).where(
            DestinationKnowledge.destination_key == dest_key
        )
    )
    if row is None:
        return None, dest_key
    for item in row.experience_catalog or ():
        if isinstance(item, dict) and item.get("experience_id") == experience_id:
            return item, row.destination_key
    return None, row.destination_key
