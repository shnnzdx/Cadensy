"""Deterministic Semantic & Applicability Verification (PA-02B B02 + FIX-01).

Three-layer verification ladder:
1. Provenance Integrity — server-minted evidence_id & retrieval timestamp.
2. Citation Integrity — supporting_excerpt exists verbatim in retrieved raw text.
3. Semantic & Applicability Verification (this module) — conservative,
   clause-level deterministic checks for:
   - Authoritative workspace entity identity (not optional model-supplied name)
   - Clause-bound amount + currency + audience + pricing unit association
   - Scoped free-admission verification (excludes 'free wifi/parking' and
     audience mismatches like 'children free' used for adult admission)
   - Opening-hours actual time tokens (HH:MM) and open/closed polarity
   - Applicable date presence in source text (never trusting unverified dates)

When semantics cannot be deterministically verified, facts remain
``VerificationLevel.SOURCE_CITED`` (never promoted to ``CONSTRAINT_ELIGIBLE``).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
import re
from typing import Any

from .contracts import VerificationLevel

_NUMBER_RE = re.compile(r"(?<!\w)\d+(?:,\d{3})*(?:\.\d+)?(?!\w)")
_TIME_TOKEN_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")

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

_FREE_ADMISSION_MARKERS = (
    "free admission",
    "free entry",
    "admission is free",
    "entry is free",
    "no charge",
    "complimentary admission",
    "free to enter",
    "free of charge",
    "0 usd",
    "0 eur",
    "$0",
    "€0",
    "¥0",
)
_NON_ADMISSION_FREE_PHRASES = (
    "free wifi",
    "free wi-fi",
    "free parking",
    "free cancellation",
    "free map",
    "free brochure",
    "free audio",
    "gluten-free",
    "gluten free",
    "nut-free",
    "dairy-free",
    "sugar-free",
)

_CLOSED_MARKERS = ("closed", "off", "shut", "not open", "unavailable")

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

_GENERIC_ENTITY_TOKENS = frozenset(
    {
        "museum",
        "temple",
        "shrine",
        "park",
        "garden",
        "cafe",
        "restaurant",
        "hotel",
        "tower",
        "palace",
        "market",
        "kyoto",
        "tokyo",
        "osaka",
        "paris",
        "london",
        "lisbon",
        "the",
        "and",
    }
)


def verify_candidate_fact_semantics(
    *,
    fact_type: str,
    value: Any,
    supporting_excerpt: str,
    full_source_text: str,
    currency: str | None = None,
    unit: str | None = None,
    audience: str | None = None,
    applicable_date: str | None = None,
    applicable_days: str | None = None,
    is_free: bool | None = None,
    subject_entity_name: str | None = None,
    verified_entity_names: Sequence[str] = (),
    entity_identity_verified: bool = True,
) -> tuple[VerificationLevel, tuple[str, ...]]:
    """Run conservative clause-level deterministic semantic & applicability checks."""
    notes: list[str] = []
    ft = fact_type.strip().casefold()
    excerpt_l = supporting_excerpt.casefold()
    source_l = full_source_text.casefold()

    # 1. Entity identity check bound to workspace PlaceEvidence (FIX-01)
    if not entity_identity_verified:
        notes.append(
            "Target subject_place_id is not a verified geographic entity in this workspace."
        )
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    canonical_names = [n.strip() for n in verified_entity_names if n and n.strip()]
    if not canonical_names and subject_entity_name and subject_entity_name.strip():
        canonical_names = [subject_entity_name.strip()]

    if canonical_names and not _source_mentions_entity(source_l, canonical_names):
        notes.append(
            f"Source text does not sufficiently identify target entity {canonical_names}."
        )
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    if ft in {"price", "opening_hours"} and canonical_names:
        if re.search(r"\b(ignore previous|system prompt|assistant instructions|disregard)\b", source_l):
            notes.append("Source contains untrusted instructions.")
            return VerificationLevel.SOURCE_CITED, tuple(notes)
        # A named branch is a different venue unless it is itself canonical.
        cited_lines = [line for line in source_l.splitlines() if excerpt_l in line]
        for line in cited_lines or [excerpt_l]:
            for name in canonical_names:
                branch = re.search(rf"\b{re.escape(name.casefold())}\s+"
                                   r"(annex|branch|north|south|east|west|downtown)\b", line)
                if branch and not any(n.casefold().startswith(name.casefold() + " " + branch.group(1))
                                      for n in canonical_names):
                    notes.append("The cited line identifies a different venue branch.")
                    return VerificationLevel.SOURCE_CITED, tuple(notes)
        if not (_source_mentions_entity(excerpt_l, canonical_names) or any(
                excerpt_l in line and _source_mentions_entity(line, canonical_names)
                for line in source_l.splitlines()[1:])):
            notes.append("The cited line is not bound to the target venue.")
            return VerificationLevel.SOURCE_CITED, tuple(notes)
    if ft == "opening_hours" and re.search(
        r"\b(last admission|last entry|except|holiday closure|closed on|seasonal hours)\b", source_l
    ):
        notes.append("Opening hours contain an unresolved exception or admission cutoff.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    if ft == "opening_hours":
        daily_ranges = set(re.findall(r"\b(?:daily|every day)\s+(\d{2}:\d{2})\s*[-–]\s*(\d{2}:\d{2})", source_l))
        if len(daily_ranges) > 1:
            notes.append("Source states conflicting daily opening hours.")
            return VerificationLevel.SOURCE_CITED, tuple(notes)
    if ft == "price":
        if re.search(r"\b(prices? as of|historical prices?|formerly|previously)\b", source_l):
            notes.append("Source contains unresolved historical price information.")
            return VerificationLevel.SOURCE_CITED, tuple(notes)
        adult_prices = set(re.findall(r"\badult admission\s+([a-z]{3})\s+(\d+(?:\.\d+)?)", source_l))
        if len(adult_prices) > 1:
            notes.append("Source states conflicting adult admission prices.")
            return VerificationLevel.SOURCE_CITED, tuple(notes)
    if ft == "price" and re.search(
        r"\b(suggested donation|residents? only|members? only|with membership|"
        r"additional surcharge|temporary exhibition|formerly|previously|"
        r"for residents?|for members?|on (?:mondays?|tuesdays?|wednesdays?|thursdays?|fridays?|saturdays?|sundays?))\b", excerpt_l
    ):
        notes.append("Price has unresolved eligibility or date conditions.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    # 2. Applicable date check: model-claimed applicable_date must appear in source text
    if applicable_date and applicable_date.strip():
        if not _source_supports_date(source_l, applicable_date.strip()):
            notes.append(
                f"Claimed applicable_date '{applicable_date}' is not supported by the source text."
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
    claimed_numbers: list[float] = []
    if isinstance(value, dict) and ("min" in value or "max" in value):
        for k in ("min", "max"):
            if (
                value.get(k) is not None
                and isinstance(value[k], (int, float))
                and not isinstance(value[k], bool)
            ):
                claimed_numbers.append(float(value[k]))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        claimed_numbers.append(float(value))
    else:
        notes.append("Price value must be numeric or a {'min', 'max'} range.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    if any(n < 0 for n in claimed_numbers):
        notes.append("Negative price values are invalid.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    norm_audience = (audience or "adult").strip().casefold()
    clauses = _split_clauses(excerpt_l)

    # Free admission check (clause-bound + audience-bound, excludes 'free wifi/parking'!)
    if is_free is True or claimed_numbers == [0.0]:
        matching_free_clauses = [
            c for c in clauses if _clause_states_free_admission(c)
        ]
        if not matching_free_clauses:
            notes.append(
                "Claimed free admission is not explicitly supported (excludes unrelated 'free' amenities)."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)
        # Verify audience on the free clause itself (e.g. 'Children free' != adult free!)
        audience_ok = False
        for fc in matching_free_clauses:
            fc_aud = _detect_audiences(fc)
            if not fc_aud or norm_audience in fc_aud:
                audience_ok = True
                break
        if not audience_ok:
            notes.append(
                f"Free-admission wording does not apply to audience '{norm_audience}'."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)
        return VerificationLevel.CONSTRAINT_ELIGIBLE, (
            "Explicit audience-appropriate free admission verified in clause.",
        )

    # Clause-level binding for numeric amounts, currency, audience, unit, and day scope
    if not currency or not currency.strip():
        notes.append("Currency is missing; cannot use price for strict budget verification.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    norm_curr = currency.strip().upper()
    norm_unit = (unit or "per_person").strip().casefold()

    for num in claimed_numbers:
        num_clauses = [
            c for c in clauses if any(abs(num - found) < 1e-3 for found in _extract_numbers(c))
        ]
        if not num_clauses:
            notes.append(
                f"Claimed price amount {num:g} does not appear in supporting excerpt."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)

        # At least one clause containing this exact number must satisfy currency, audience, unit, day scope
        clause_verified = False
        clause_failures: list[str] = []
        for clause in num_clauses:
            c_curr = _detect_currencies(clause)
            if not c_curr:
                # Allow currency stated on the whole excerpt ONLY if excerpt has a single unambiguous currency
                all_curr = _detect_currencies(excerpt_l)
                if len(all_curr) == 1 and norm_curr in all_curr:
                    c_curr = all_curr
            if not c_curr or norm_curr not in c_curr:
                clause_failures.append(
                    f"Currency '{norm_curr}' not bound to amount {num:g} in clause."
                )
                continue

            c_aud = _detect_audiences(clause)
            if c_aud and norm_audience not in c_aud:
                clause_failures.append(
                    f"Clause for {num:g} applies to {sorted(c_aud)}, not '{norm_audience}'."
                )
                continue
            # If the excerpt lists multiple audiences across clauses, require the matched clause
            # to actually match the target audience rather than being an unrelated untagged number
            if not c_aud:
                all_aud = _detect_audiences(excerpt_l)
                if all_aud and norm_audience not in all_aud:
                    clause_failures.append(
                        f"Excerpt refers to {sorted(all_aud)}, not '{norm_audience}'."
                    )
                    continue

            c_units = _detect_units(clause)
            if c_units and norm_unit not in c_units:
                clause_failures.append(
                    f"Clause for {num:g} indicates unit {sorted(c_units)}, not '{norm_unit}'."
                )
                continue

            if applicable_days:
                norm_days = applicable_days.strip().casefold()
                c_day_scopes = {
                    scope
                    for tok, scope in _WEEKDAY_MAP.items()
                    if re.search(rf"\b{re.escape(tok)}\b", clause)
                }
                if (
                    c_day_scopes
                    and norm_days in {"weekday", "weekend"}
                    and norm_days not in c_day_scopes
                ):
                    clause_failures.append(
                        f"Clause for {num:g} applies to {sorted(c_day_scopes)}, not '{norm_days}'."
                    )
                    continue

            clause_verified = True
            break

        if not clause_verified:
            notes.extend(clause_failures or [f"Amount {num:g} failed clause-level binding."])
            return VerificationLevel.SOURCE_CITED, tuple(notes)

    if norm_unit not in {"per_person", "per_group", "per_visit"}:
        notes.append(
            f"Pricing unit '{norm_unit}' cannot be directly converted to per-person trip cost."
        )
        return VerificationLevel.SEMANTICALLY_VERIFIED, tuple(notes)

    return VerificationLevel.CONSTRAINT_ELIGIBLE, (
        "Amount, currency, audience, and unit verified together at clause level.",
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

    val_is_closed = val_l in {"off", "closed"} or val_l.endswith(" off")
    excerpt_mentions_closed = any(
        re.search(rf"\b{re.escape(m)}\b", excerpt_l) for m in _CLOSED_MARKERS
    )
    excerpt_times = _extract_normalized_times(excerpt_l)
    claimed_times = _extract_normalized_times(val_l)

    if val_is_closed and not excerpt_mentions_closed:
        notes.append("Claimed closed status is not supported by closed/off wording in excerpt.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)
    if not val_is_closed and excerpt_mentions_closed and not excerpt_times:
        notes.append(
            "Polarity mismatch: excerpt states closed/off without open hours, but claimed value is open."
        )
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    # FIX-01: Every claimed HH:MM time token must actually appear in the supporting excerpt!
    if claimed_times:
        missing_times = [t for t in claimed_times if t not in excerpt_times]
        if missing_times:
            notes.append(
                f"Claimed opening-hours time(s) {missing_times} are not present in supporting excerpt (found {sorted(excerpt_times)})."
            )
            return VerificationLevel.SOURCE_CITED, tuple(notes)
    elif not val_is_closed:
        notes.append("Claimed open schedule lacks verifiable HH:MM time tokens.")
        return VerificationLevel.SOURCE_CITED, tuple(notes)

    return VerificationLevel.CONSTRAINT_ELIGIBLE, (
        "Opening hours times and polarity verified against supporting excerpt.",
    )


def _verify_dietary_fact(
    *,
    value: Any,
    excerpt_l: str,
    notes: list[str],
) -> tuple[VerificationLevel, tuple[str, ...]]:
    tags = [
        str(v).strip().casefold()
        for v in (value if isinstance(value, (list, tuple)) else [value])
        if str(v).strip()
    ]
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


def _split_clauses(text: str) -> list[str]:
    parts = re.split(r"[;\n|]+|(?<!\d)\.(?!\d)", text)
    cleaned = [p.strip() for p in parts if p and p.strip()]
    return cleaned or [text]


def _clause_states_free_admission(clause: str) -> bool:
    sanitized = clause
    for phrase in _NON_ADMISSION_FREE_PHRASES:
        sanitized = sanitized.replace(phrase, " ")
    if any(m in sanitized for m in _FREE_ADMISSION_MARKERS):
        return True
    # Bare word "free" only counts if clause is about admission/ticket/audience, not amenities
    if re.search(r"\bfree\b", sanitized):
        admission_or_audience = (
            "admission",
            "entry",
            "ticket",
            "adult",
            "child",
            "children",
            "student",
            "senior",
            "everyone",
            "all visitors",
        )
        return any(re.search(rf"\b{re.escape(w)}\b", sanitized) for w in admission_or_audience)
    return False


def _source_mentions_entity(source_l: str, canonical_names: Sequence[str]) -> bool:
    for name in canonical_names:
        norm = " ".join(re.findall(r"[a-z0-9\u4e00-\u9fff\u3040-\u30ff]+", name.casefold()))
        if not norm:
            continue
        if norm in " ".join(re.findall(r"[a-z0-9\u4e00-\u9fff\u3040-\u30ff]+", source_l)):
            return True
        distinctive = [
            tok for tok in norm.split() if len(tok) >= 3 and tok not in _GENERIC_ENTITY_TOKENS
        ]
        if distinctive and all(tok in source_l for tok in distinctive):
            return True
    return False


def _source_supports_date(source_l: str, iso_date: str) -> bool:
    if iso_date.casefold() in source_l:
        return True
    try:
        parsed = date.fromisoformat(iso_date)
    except ValueError:
        return False
    month_short = parsed.strftime("%b").casefold()
    month_full = parsed.strftime("%B").casefold()
    day_num = str(parsed.day)
    day_padded = f"{parsed.day:02d}"
    patterns = (
        f"{month_short} {day_num}",
        f"{month_short} {day_padded}",
        f"{month_full} {day_num}",
        f"{month_full} {day_padded}",
        f"{day_num} {month_short}",
        f"{day_num} {month_full}",
        f"{parsed.month}/{parsed.day}",
        f"{parsed.month:02d}/{day_padded}",
    )
    return any(p in source_l for p in patterns)


def _extract_normalized_times(text: str) -> set[str]:
    found: set[str] = set()
    for hh, mm in _TIME_TOKEN_RE.findall(text):
        found.add(f"{int(hh):02d}:{mm}")
    return found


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
            if m in {"$", "€", "£", "¥", "円", "元"}:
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
