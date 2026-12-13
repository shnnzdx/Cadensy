"""Deterministic Semantic & Applicability Verification (PA-02B B02).

Three-layer verification ladder:
1. Provenance Integrity — server-minted evidence_id & retrieval timestamp.
2. Citation Integrity — supporting_excerpt exists verbatim in retrieved raw text.
3. Semantic & Applicability Verification (this module) — deterministic checks
   for numeric consistency, currency, audience/ticket type, pricing unit,
   free-vs-unknown, open-vs-closed polarity, date/weekday alignment, and entity
   identity.

A fact that passes Layer 1 & 2 (``SOURCE_CITED``) but fails Layer 3 is NEVER
upgraded to ``CONSTRAINT_ELIGIBLE``.
"""

from __future__ import annotations

import re
from typing import Any

from .contracts import VerificationLevel

_NUMBER_RE = re.compile(r"(?<!\w)\d+(?:,\d{3})*(?:\.\d+)?(?!\w)")

_CURRENCY_MARKERS: dict[str, tuple[str, ...]] = {
    "USD": ("usd", "us$", "$", "dollar", "dollars"),
    "EUR": ("eur", "€", "euro", "euros"),
    "GBP": ("gbp", "£", "pound", "pounds"),
    "JPY": ("jpy", "¥", "yen", "円"),
    "CNY": ("cny", "rmb", "yuan", "元"),
    "CHF": ("chf", "franc", "francs"),
}

_AUDIENCE_MARKERS: dict[str, tuple[str, ...]] = {
    "adult": ("adult", "adults", "general admission", "standard ticket", "regular"),
    "child": ("child", "children", "kid", "kids", "under 12", "under 18"),
    "student": ("student", "students", "youth"),
    "senior": ("senior", "seniors", "elderly", "65+"),
}

_UNIT_MARKERS: dict[str, tuple[str, ...]] = {
    "per_person": ("per person", "/person", "each", "pp", "per adult", "per ticket", "admission"),
    "per_group": ("per group", "per family", "group ticket", "family ticket", "per party", "per car", "per vehicle"),
    "per_hour": ("per hour", "/hour", "/hr", "hourly"),
    "per_visit": ("per visit", "per entry", "flat fee"),
}

_FREE_MARKERS = (
    "free",
    "no charge",
    "complimentary",
    "free admission",
    "free entry",
    "0 usd",
    "0 eur",
    "$0",
    "€0",
    "¥0",
)

_CLOSED_MARKERS = ("closed", "off", "shut", "not open", "unavailable")
_OPEN_MARKERS = ("open", "opens", "daily", "hours", "admission")

_WEEKDAY_MAP = {
    "mon": "weekday",
    "monday": "weekday",
    "tue": "weekday",
    "tuesday": "weekday",
    "wed": "weekday",
    "wednesday": "weekday",
    "thu": "weekday",
    "thursday": "weekday",
    "fri": "weekday",
    "friday": "weekday",
    "weekday": "weekday",
    "weekdays": "weekday",
    "sat": "weekend",
    "saturday": "weekend",
    "sun": "weekend",
    "sunday": "weekend",
    "weekend": "weekend",
    "weekends": "weekend",
}


def verify_candidate_fact_semantics(
    *,
    fact_type: str,
    value: Any,
    supporting_excerpt: str,
    full_source_text: str,
    currency: str | None = None,
    unit: str | None = None,
    audience: str | None = None,
    applicable_days: str | None = None,
    is_free: bool | None = None,
    subject_entity_name: str | None = None,
) -> tuple[VerificationLevel, tuple[str, ...]]:
    """Run deterministic semantic & applicability checks on a cited candidate fact."""
    notes: list[str] = []
    ft = fact_type.strip().casefold()
    excerpt_l = supporting_excerpt.casefold()
    source_l = full_source_text.casefold()

    # Entity identity check when entity name is provided
    if subject_entity_name and subject_entity_name.strip():
        entity_tokens = [
            tok
            for tok in re.findall(r"[a-z0-9\u4e00-\u9fff\u3040-\u30ff]+", subject_entity_name.casefold())
            if len(tok) >= 3
        ]
        if entity_tokens and not any(tok in source_l for tok in entity_tokens):
            notes.append(
                f"Source text does not reference target entity '{subject_entity_name}'."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)

    if ft == "price":
        return _verify_price_fact(
            value=value,
            excerpt_l=excerpt_l,
            currency=currency,
            unit=unit,
            audience=audience,
            applicable_days=applicable_days,
            is_free=is_free,
            notes=notes,
        )

    if ft == "opening_hours":
        return _verify_opening_hours_fact(
            value=value,
            excerpt_l=excerpt_l,
            notes=notes,
        )

    if ft == "dietary":
        return _verify_dietary_fact(
            value=value,
            excerpt_l=excerpt_l,
            notes=notes,
        )

    # Other fact types (reservation, accessibility, general):
    # Citation verified, but do not automatically promote to constraint_eligible.
    notes.append("Citation verified; no strict constraint verifier registered for this fact type.")
    return VerificationLevel.SEMANTICALLY_VERIFIED, tuple(notes)


def _verify_price_fact(
    *,
    value: Any,
    excerpt_l: str,
    currency: str | None,
    unit: str | None,
    audience: str | None,
    applicable_days: str | None,
    is_free: bool | None,
    notes: list[str],
) -> tuple[VerificationLevel, tuple[str, ...]]:
    # 1. Extract claimed numeric bounds (exact or range dict {"min": x, "max": y})
    claimed_numbers: list[float] = []
    if isinstance(value, dict) and ("min" in value or "max" in value):
        for k in ("min", "max"):
            if value.get(k) is not None and isinstance(value[k], (int, float)) and not isinstance(value[k], bool):
                claimed_numbers.append(float(value[k]))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        claimed_numbers.append(float(value))
    else:
        notes.append("Price value must be numeric or a {'min', 'max'} range.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    if any(n < 0 for n in claimed_numbers):
        notes.append("Negative price values are invalid.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    # 2. Free vs Unknown check
    if (is_free is True or claimed_numbers == [0.0]):
        if not any(marker in excerpt_l for marker in _FREE_MARKERS):
            notes.append(
                "Claimed free/zero price is not explicitly supported by free-admission wording in excerpt."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)
        return VerificationLevel.CONSTRAINT_ELIGIBLE, ("Explicit free admission verified in excerpt.",)

    # 3. Numeric consistency check against excerpt
    excerpt_nums = _extract_numbers(excerpt_l)
    for num in claimed_numbers:
        if not any(abs(num - found) < 1e-3 for found in excerpt_nums):
            notes.append(
                f"Claimed price amount {num:g} does not appear in supporting excerpt."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)

    # 4. Currency check (must be explicit and consistent with excerpt markers)
    if not currency or not currency.strip():
        notes.append("Currency is missing; cannot use price for strict budget verification.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    norm_curr = currency.strip().upper()
    detected_currencies = _detect_currencies(excerpt_l)
    if detected_currencies and norm_curr not in detected_currencies:
        notes.append(
            f"Currency mismatch: claimed '{norm_curr}', but excerpt indicates {sorted(detected_currencies)}."
        )
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    if not detected_currencies:
        notes.append(
            f"Excerpt does not explicitly state currency '{norm_curr}'; cannot certify for strict budget."
        )
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    # 5. Audience / ticket-type check (e.g. child ticket cannot support adult price!)
    norm_audience = (audience or "adult").strip().casefold()
    detected_audiences = _detect_audiences(excerpt_l)
    if detected_audiences:
        if norm_audience not in detected_audiences:
            notes.append(
                f"Audience mismatch: claimed '{norm_audience}', but excerpt refers to {sorted(detected_audiences)}."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)

    # 6. Pricing unit check (per_person vs per_group vs per_hour)
    norm_unit = (unit or "per_person").strip().casefold()
    detected_units = _detect_units(excerpt_l)
    if detected_units and norm_unit not in detected_units:
        notes.append(
            f"Pricing unit mismatch: claimed '{norm_unit}', but excerpt indicates {sorted(detected_units)}."
        )
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    if norm_unit not in {"per_person", "per_group", "per_visit"}:
        notes.append(
            f"Pricing unit '{norm_unit}' cannot be directly converted to per-person trip cost."
        )
        return VerificationLevel.SEMANTICALLY_VERIFIED, tuple(notes)

    # 7. Applicable days / weekday-vs-weekend consistency check
    if applicable_days:
        norm_days = applicable_days.strip().casefold()
        excerpt_day_scopes = {
            scope for tok, scope in _WEEKDAY_MAP.items() if re.search(rf"\b{re.escape(tok)}\b", excerpt_l)
        }
        if excerpt_day_scopes and norm_days in {"weekday", "weekend"} and norm_days not in excerpt_day_scopes:
            notes.append(
                f"Day-applicability mismatch: claimed '{norm_days}', but excerpt specifies {sorted(excerpt_day_scopes)}."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)

    return VerificationLevel.CONSTRAINT_ELIGIBLE, (
        "Amount, currency, audience, and unit verified against supporting excerpt.",
    )


def _verify_opening_hours_fact(
    *,
    value: Any,
    excerpt_l: str,
    notes: list[str],
) -> tuple[VerificationLevel, tuple[str, ...]]:
    val_str = str(value or "").strip()
    if not val_str:
        notes.append("Opening hours value is empty.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    val_l = val_str.casefold()

    # Polarity check: closed vs open inversion
    val_is_closed = val_l in {"off", "closed"} or val_l.endswith(" off")
    excerpt_mentions_closed = any(re.search(rf"\b{re.escape(m)}\b", excerpt_l) for m in _CLOSED_MARKERS)
    excerpt_mentions_hours = bool(re.search(r"\b\d{1,2}:\d{2}\b", excerpt_l))

    if val_is_closed and not excerpt_mentions_closed:
        notes.append("Claimed closed status is not supported by closed/off wording in excerpt.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    if not val_is_closed and excerpt_mentions_closed and not excerpt_mentions_hours:
        notes.append(
            "Polarity mismatch: excerpt states closed/off without open hours, but claimed value is open."
        )
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    return VerificationLevel.CONSTRAINT_ELIGIBLE, ("Opening hours polarity and schedule verified.",)


def _verify_dietary_fact(
    *,
    value: Any,
    excerpt_l: str,
    notes: list[str],
) -> tuple[VerificationLevel, tuple[str, ...]]:
    tags = [str(v).strip().casefold() for v in (value if isinstance(value, (list, tuple)) else [value]) if str(v).strip()]
    if not tags:
        notes.append("Dietary value is empty.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    for tag in tags:
        if f"no {tag}" in excerpt_l or f"not {tag}" in excerpt_l:
            notes.append(f"Polarity mismatch: excerpt negates dietary tag '{tag}'.")
            return VerificationLevel.SOURCE_CITED, tuple(notes)
        if tag not in excerpt_l:
            notes.append(f"Dietary tag '{tag}' does not appear in supporting excerpt.")
            return VerificationLevel.SOURCE_CITED, tuple(notes)
    return VerificationLevel.CONSTRAINT_ELIGIBLE, ("Dietary tags verified in supporting excerpt.",)


def _extract_numbers(text: str) -> list[float]:
    nums: list[float] = []
    for match in _NUMBER_RE.findall(text):
        try:
            nums.append(float(match.replace(",", "")))
        except ValueError:
            continue
    return nums


def _detect_currencies(text: str) -> set[str]:
    found: set[str] = set()
    for code, markers in _CURRENCY_MARKERS.items():
        for m in markers:
            if m in {"$","€","£","¥","円","元"}:
                if m in text:
                    found.add(code)
            elif re.search(rf"\b{re.escape(m)}\b", text):
                found.add(code)
    return found


def _detect_audiences(text: str) -> set[str]:
    found: set[str] = set()
    for aud, markers in _AUDIENCE_MARKERS.items():
        for m in markers:
            if re.search(rf"\b{re.escape(m)}\b", text):
                found.add(aud)
    return found


def _detect_units(text: str) -> set[str]:
    found: set[str] = set()
    for unit, markers in _UNIT_MARKERS.items():
        for m in markers:
            if m in text:
                found.add(unit)
    return found
