"""Authoritative Decimal FX lookup, conversion, and freshness evaluation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from ...db.models import FxRate, Preference
from .catalog_data import SUPPORTED_CURRENCIES

ZERO_DECIMAL_CURRENCIES = frozenset({"JPY"})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_datetime(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return _ensure_utc(value)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return _ensure_utc(parsed)
        except ValueError:
            return None
    return None


def _currency_quantizer(currency: str) -> Decimal:
    return Decimal("1") if currency.upper() in ZERO_DECIMAL_CURRENCIES else Decimal("0.01")


def _to_decimal(value: float | int | Decimal | str) -> Decimal:
    return Decimal(str(value))


def lookup_fx_quote(
    db: Session,
    base_currency: str,
    quote_currency: str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Read a reference FX quote from `fx_rate` with explicit freshness status."""
    base = (base_currency or "").strip().upper()
    quote = (quote_currency or "").strip().upper()
    current_time = _ensure_utc(now) or _now()

    if not base or not quote:
        return {
            "status": "unavailable",
            "base_currency": base,
            "quote_currency": quote,
            "rate": None,
            "source_name": None,
            "source_url": None,
            "as_of_date": None,
            "expires_at": None,
        }

    if base == quote:
        return {
            "status": "same_currency",
            "base_currency": base,
            "quote_currency": quote,
            "rate": "1",
            "source_name": None,
            "source_url": None,
            "as_of_date": None,
            "expires_at": None,
        }

    try:
        row = db.scalar(
            select(FxRate).where(
                FxRate.base_currency == base,
                FxRate.quote_currency == quote,
            )
        )
    except SQLAlchemyError:
        return {
            "status": "unavailable",
            "base_currency": base,
            "quote_currency": quote,
            "rate": None,
            "source_name": None,
            "source_url": None,
            "as_of_date": None,
            "expires_at": None,
        }
    if row is None:
        return {
            "status": "missing",
            "base_currency": base,
            "quote_currency": quote,
            "rate": None,
            "source_name": None,
            "source_url": None,
            "as_of_date": None,
            "expires_at": None,
        }

    expires_at = _ensure_utc(row.expires_at)
    is_stale = expires_at is None or expires_at <= current_time
    rate_dec = _to_decimal(row.rate)
    if rate_dec <= 0:
        return {
            "status": "unavailable",
            "base_currency": base,
            "quote_currency": quote,
            "rate": None,
            "source_name": row.source_name,
            "source_url": row.source_url,
            "as_of_date": row.as_of_date.isoformat() if row.as_of_date else None,
            "expires_at": expires_at.isoformat() if expires_at else None,
        }

    return {
        "status": "stale" if is_stale else "available",
        "base_currency": base,
        "quote_currency": quote,
        "rate": format(rate_dec.normalize(), "f"),
        "source_name": row.source_name,
        "source_url": row.source_url,
        "as_of_date": row.as_of_date.isoformat() if row.as_of_date else None,
        "expires_at": expires_at.isoformat() if expires_at else None,
    }


def _convert_amount(
    amount: float | None,
    rate: Decimal,
    target_currency: str,
    *,
    conservative_floor: bool,
) -> float | None:
    if amount is None:
        return None
    quantizer = _currency_quantizer(target_currency)
    raw = _to_decimal(amount) * rate
    rounding = ROUND_FLOOR if conservative_floor else ROUND_HALF_UP
    return float(raw.quantize(quantizer, rounding=rounding))


def convert_member_budget(
    db: Session,
    *,
    raw_currency: str,
    trip_currency: str,
    ideal_budget: float | None,
    maximum_budget: float | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Compute an auditable budget conversion snapshot for persistence and responses.

    Maximum budget conversion uses conservative ROUND_FLOOR rounding so a hard
    spending ceiling is never relaxed upward during currency conversion.
    """
    raw_ccy = (raw_currency or "USD").strip().upper()
    trip_ccy = (trip_currency or "USD").strip().upper()
    current_time = _ensure_utc(now) or _now()

    if raw_ccy == trip_ccy:
        return {
            "raw_currency": raw_ccy,
            "trip_currency": trip_ccy,
            "conversion_status": "same_currency",
            "converted_ideal_budget": ideal_budget,
            "converted_maximum_budget": maximum_budget,
            "unresolved_reason": None,
            "fx_quote": None,
            "computed_at": current_time.isoformat(),
        }

    quote = lookup_fx_quote(db, raw_ccy, trip_ccy, now=current_time)
    if quote["status"] != "available" or not quote["rate"]:
        reason_map = {
            "missing": "fx_missing",
            "stale": "fx_stale",
            "unavailable": "fx_unavailable",
        }
        return {
            "raw_currency": raw_ccy,
            "trip_currency": trip_ccy,
            "conversion_status": "unresolved",
            "converted_ideal_budget": None,
            "converted_maximum_budget": None,
            "unresolved_reason": reason_map.get(quote["status"], "fx_unavailable"),
            "fx_quote": quote if quote["status"] == "stale" else None,
            "computed_at": current_time.isoformat(),
        }

    try:
        rate_dec = Decimal(quote["rate"])
    except (InvalidOperation, TypeError):
        return {
            "raw_currency": raw_ccy,
            "trip_currency": trip_ccy,
            "conversion_status": "unresolved",
            "converted_ideal_budget": None,
            "converted_maximum_budget": None,
            "unresolved_reason": "fx_unavailable",
            "fx_quote": None,
            "computed_at": current_time.isoformat(),
        }

    converted_ideal = _convert_amount(
        ideal_budget, rate_dec, trip_ccy, conservative_floor=False
    )
    converted_max = _convert_amount(
        maximum_budget, rate_dec, trip_ccy, conservative_floor=True
    )
    # Guard against rounding ever making converted_ideal > converted_max when raw ideal <= max.
    if (
        converted_ideal is not None
        and converted_max is not None
        and converted_ideal > converted_max
    ):
        converted_ideal = converted_max

    return {
        "raw_currency": raw_ccy,
        "trip_currency": trip_ccy,
        "conversion_status": "resolved",
        "converted_ideal_budget": converted_ideal,
        "converted_maximum_budget": converted_max,
        "unresolved_reason": None,
        "fx_quote": quote,
        "computed_at": current_time.isoformat(),
    }


@dataclass(frozen=True)
class EffectiveBudget:
    """Resolved or unresolved member budget expressed in trip_currency."""

    raw_currency: str
    trip_currency: str
    conversion_status: str  # same_currency | resolved | unresolved
    ideal_budget: float | None
    maximum_budget: float | None
    unresolved_reason: str | None
    fx_quote: dict[str, Any] | None


def resolve_effective_budget_for_trip(
    db: Session,
    pref: Preference,
    trip_currency: str,
    *,
    now: datetime | None = None,
) -> EffectiveBudget:
    """Return authoritative budget values in `trip_currency`, enforcing FX freshness.

    An expired `budget_conversion_snapshot` is never unconditionally treated as
    resolved; it is re-evaluated against current `fx_rate` rows and marked
    `unresolved` if no fresh rate exists.
    """
    trip_ccy = (trip_currency or "USD").strip().upper()
    raw_ccy = (pref.currency or trip_ccy).strip().upper()
    current_time = _ensure_utc(now) or _now()

    if raw_ccy == trip_ccy:
        return EffectiveBudget(
            raw_currency=raw_ccy,
            trip_currency=trip_ccy,
            conversion_status="same_currency",
            ideal_budget=pref.ideal_budget,
            maximum_budget=pref.maximum_budget,
            unresolved_reason=None,
            fx_quote=None,
        )

    snapshot = pref.budget_conversion_snapshot
    if isinstance(snapshot, dict):
        snap_status = snapshot.get("conversion_status")
        snap_raw = str(snapshot.get("raw_currency") or "").strip().upper()
        snap_trip = str(snapshot.get("trip_currency") or "").strip().upper()
        snap_quote = snapshot.get("fx_quote")
        if (
            snap_status == "resolved"
            and snap_raw == raw_ccy
            and snap_trip == trip_ccy
            and isinstance(snap_quote, dict)
        ):
            snap_expires = _parse_iso_datetime(snap_quote.get("expires_at"))
            if snap_expires is not None and snap_expires > current_time:
                return EffectiveBudget(
                    raw_currency=raw_ccy,
                    trip_currency=trip_ccy,
                    conversion_status="resolved",
                    ideal_budget=snapshot.get("converted_ideal_budget"),
                    maximum_budget=snapshot.get("converted_maximum_budget"),
                    unresolved_reason=None,
                    fx_quote=snap_quote,
                )

    # Snapshot missing, mismatched, unresolved, or expired -> re-evaluate against live fx_rate table.
    recomputed = convert_member_budget(
        db,
        raw_currency=raw_ccy,
        trip_currency=trip_ccy,
        ideal_budget=pref.ideal_budget,
        maximum_budget=pref.maximum_budget,
        now=current_time,
    )
    return EffectiveBudget(
        raw_currency=recomputed["raw_currency"],
        trip_currency=recomputed["trip_currency"],
        conversion_status=recomputed["conversion_status"],
        ideal_budget=recomputed["converted_ideal_budget"],
        maximum_budget=recomputed["converted_maximum_budget"],
        unresolved_reason=recomputed["unresolved_reason"],
        fx_quote=recomputed["fx_quote"],
    )
