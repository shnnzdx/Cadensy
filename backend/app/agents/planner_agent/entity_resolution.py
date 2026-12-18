"""Place Entity Resolution between Semantic-first Web candidates and Geographic places.

Invariants (PA-02A §6):
- Same name alone does NOT guarantee same entity (checks destination, address,
  coordinates, local-name aliases, and website host when available).
- Provider IDs from different providers are never mixed or conflated.
- Ambiguous matches stay ``AMBIGUOUS`` (never force-merged).
- Web-discovered places without a verified geographic match stay
  ``WEB_ONLY_UNLOCATED`` with ``navigable=False, coordinates_verified=False``.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from math import asin, cos, radians, sin, sqrt
from urllib.parse import urlparse

from .contracts import (
    EntityResolutionStatus,
    PlaceEntityMatch,
    PlaceEvidence,
)


def resolve_web_candidate_to_places(
    *,
    candidate_name: str,
    destination: str,
    known_places: Sequence[PlaceEvidence],
    address_hint: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
    source_url: str | None = None,
) -> PlaceEntityMatch:
    """Resolve a web-discovered place name against verified geographic PlaceEvidence."""
    norm_target = _normalize_name(candidate_name)
    norm_dest = destination.strip().casefold()
    addr_tokens = _tokens(address_hint or "")
    url_host = (urlparse(source_url or "").hostname or "").lower()

    scored: list[tuple[int, PlaceEvidence, str]] = []
    for place in known_places:
        if norm_dest and place.destination.strip().casefold() != norm_dest:
            continue
        if not place.provenance.verified:
            continue

        name_match = _names_match(norm_target, place.name, place.local_name)
        if not name_match:
            continue

        score = 1  # Name match alone is NOT sufficient if ambiguous
        reasons = ["name_match"]

        if addr_tokens and not place.address:
            continue
        if addr_tokens and place.address:
            hint_numbers = set(re.findall(r"\b\d+\b", address_hint or ""))
            place_numbers = set(re.findall(r"\b\d+\b", place.address))
            if hint_numbers and place_numbers and not hint_numbers & place_numbers:
                continue
            overlap = (addr_tokens & _tokens(place.address)) - _tokens(destination)
            if not overlap:
                continue
            if overlap:
                score += 2 * len(overlap)
                reasons.append(f"address_overlap({len(overlap)})")

        if (
            latitude is not None
            and longitude is not None
            and place.latitude is not None
            and place.longitude is not None
        ):
            dist_km = _haversine_km(latitude, longitude, place.latitude, place.longitude)
            if dist_km <= 0.35:
                score += 3
                reasons.append(f"coords_within_{dist_km:.2f}km")
            elif dist_km > 3.0:
                # Same name far apart in the same city -> different entity!
                continue

        if url_host and place.provenance.source_ref and url_host in place.provenance.source_ref.lower():
            score += 2
            reasons.append("source_host_match")

        scored.append((score, place, "+".join(reasons)))

    if not scored:
        return PlaceEntityMatch(
            candidate_name=candidate_name,
            status=EntityResolutionStatus.WEB_ONLY_UNLOCATED,
            navigable=False,
            coordinates_verified=False,
            source_url=source_url,
            reason=(
                "No matching verified geographic place found; retained as web-only "
                "unlocated candidate (not navigable)."
            ),
        )

    scored.sort(key=lambda item: item[0], reverse=True)
    top_score = scored[0][0]
    top_matches = [item for item in scored if item[0] == top_score]

    if len(top_matches) > 1:
        return PlaceEntityMatch(
            candidate_name=candidate_name,
            status=EntityResolutionStatus.AMBIGUOUS,
            candidate_place_ids=tuple(item[1].place_id for item in top_matches),
            navigable=False,
            coordinates_verified=False,
            source_url=source_url,
            reason=(
                f"Multiple verified places match '{candidate_name}' equally; "
                "kept ambiguous rather than force-merging."
            ),
        )

    best_place = top_matches[0][1]
    coords_ok = (best_place.latitude is not None and best_place.longitude is not None
                 and -90 <= best_place.latitude <= 90 and -180 <= best_place.longitude <= 180)
    return PlaceEntityMatch(
        candidate_name=candidate_name,
        status=EntityResolutionStatus.RESOLVED,
        matched_place_id=best_place.place_id,
        candidate_place_ids=(best_place.place_id,),
        navigable=coords_ok,
        coordinates_verified=coords_ok,
        source_url=source_url,
        reason=f"Resolved to {best_place.place_id} ({top_matches[0][2]}).",
    )


def _normalize_name(raw: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff\u3040-\u30ff]+", " ", raw.casefold()).strip()


_GENERIC_ADDRESS_TOKENS = frozenset(
    {"district", "ward", "street", "road", "avenue", "city", "area", "block"}
)


def _tokens(raw: str) -> set[str]:
    return {
        t
        for t in _normalize_name(raw).split()
        if len(t) >= 3 and t not in _GENERIC_ADDRESS_TOKENS
    }


def _names_match(norm_target: str, canonical: str, local_name: str | None) -> bool:
    if not norm_target:
        return False
    candidates = [_normalize_name(canonical)]
    if local_name:
        candidates.append(_normalize_name(local_name))
    for cand in candidates:
        if not cand:
            continue
        if norm_target.removeprefix("the ") == cand.removeprefix("the "):
            return True
    return False


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    dlat = radians(lat2 - lat1)
    dlng = radians(lng2 - lng1)
    a = (
        sin(dlat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlng / 2) ** 2
    )
    return 2 * r * asin(sqrt(a))
