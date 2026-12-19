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
from math import isfinite
import unicodedata
from urllib.parse import urlparse

from .contracts import (
    EntityResolutionStatus,
    PlaceEntityMatch,
    PlaceEvidence,
    FactSourceKind,
    FactProvenance,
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
    require_entity_evidence: bool = False,
) -> PlaceEntityMatch:
    """Resolve a web-discovered place name against verified geographic PlaceEvidence."""
    if require_entity_evidence:
        return _resolve_with_entity_evidence(candidate_name, destination, known_places, source_url,
                                             address_hint, latitude, longitude)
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


def _identity_text(value: str | None) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold()))


_ADDRESS_WORDS = {"rd": "road", "st": "street", "ave": "avenue", "blvd": "boulevard",
                  "ln": "lane", "dr": "drive", "hwy": "highway"}
# Matches the existing resolver's 350 m proximity threshold. This permits
# entrance/centroid variation while rejecting materially different locations.
_IDENTITY_HINT_TOLERANCE_KM = 0.35


def _address_words(value):
    return {_ADDRESS_WORDS.get(word, word) for word in _identity_text(value).split()}


def _resolve_with_entity_evidence(name, destination, places, source_url, address_hint, latitude, longitude):
    """Resolve only independently identified POIs. Provider ranking never breaks ties."""
    target = _identity_text(name).removeprefix("the ")
    parts = [_identity_text(part) for part in destination.split(",")]
    city = parts[0] if parts else ""
    region = parts[1:] if len(parts) > 1 else []
    identities = {}
    matches = {}
    conflicts = set()
    incomplete = False
    contradictions = set()
    invalid_address = address_hint is not None and (
        not isinstance(address_hint, str) or not _identity_text(address_hint))
    has_coordinates = latitude is not None or longitude is not None
    invalid_coordinates = has_coordinates and (
        type(latitude) not in (int, float) or type(longitude) not in (int, float)
        or not isfinite(latitude) or not isfinite(longitude)
        or not -90 <= latitude <= 90 or not -180 <= longitude <= 180)
    for place in places:
        if not isinstance(place, PlaceEvidence):
            continue
        if _identity_text(place.destination) != _identity_text(destination):
            continue
        pid = place.place_id
        if not isinstance(pid, str) or not pid.partition(":")[0] or not pid.partition(":")[2].strip():
            continue
        signature = (place.name, place.address, place.latitude, place.longitude,
                     place.city, place.country, place.country_code, place.state, place.state_code,
                     place.street, place.result_type)
        if pid in identities and identities[pid] != signature:
            conflicts.add(pid)
        identities[pid] = signature
        if (not isinstance(place.provenance, FactProvenance) or not place.provenance.verified or place.provenance.source not in
                (FactSourceKind.GEOAPIFY_GEOCODING, FactSourceKind.GEOAPIFY_PLACES,
                 FactSourceKind.GEOAPIFY_PLACE_DETAILS)
                or place.provenance.source_ref != pid
                or not pid.startswith("geoapify:")):
            continue
        names = (place.name, place.local_name, *place.aliases)
        if not target or not any(_identity_text(n).removeprefix("the ") == target for n in names if n):
            continue
        if place.city and _identity_text(place.city) != city:
            continue
        if region and place.country and any(
            part not in {_identity_text(place.country), _identity_text(place.country_code),
                         _identity_text(place.state), _identity_text(place.state_code)} for part in region
        ):
            continue
        if place.result_type == "city":
            continue
        if not city or _identity_text(place.city) != city:
            incomplete = True
            continue
        if region and any(part not in {_identity_text(place.country), _identity_text(place.country_code),
                                       _identity_text(place.state), _identity_text(place.state_code)}
                          for part in region):
            continue
        if (place.result_type not in {"amenity", "building", "poi"} or
                not _identity_text(place.address) or not _identity_text(place.street)
                or _identity_text(place.street) == city
                or _identity_text(place.street) not in _identity_text(place.address)
                or city not in _identity_text(place.address)):
            incomplete = True
            continue
        lat, lon = place.latitude, place.longitude
        if (type(lat) not in (float, int) or type(lon) not in (float, int)
                or not isfinite(lat) or not isfinite(lon)
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            incomplete = True
            continue
        if not _identity_text(place.country) or not _identity_text(place.city):
            incomplete = True
            continue
        if place.confidence is not None and (
            type(place.confidence) not in (float, int) or not 0 <= place.confidence <= 1
        ):
            incomplete = True
            continue
        if invalid_address or invalid_coordinates:
            contradictions.add(pid)
            continue
        if address_hint and not _address_words(address_hint).issubset(_address_words(place.address)):
            contradictions.add(pid)
            continue
        if latitude is not None and _haversine_km(latitude, longitude, lat, lon) > _IDENTITY_HINT_TOLERANCE_KM:
            contradictions.add(pid)
            continue
        matches[pid] = place
    ids = tuple(sorted(matches))
    if len(ids) > 1 or any(pid in conflicts for pid in (*ids, *contradictions)) or (ids and incomplete) or contradictions:
        return PlaceEntityMatch(name, EntityResolutionStatus.AMBIGUOUS,
                                candidate_place_ids=tuple(sorted(set(ids) | contradictions)), source_url=source_url,
                                reason="Conflicting or multiple matching geographic records.")
    if not ids:
        return PlaceEntityMatch(name, EntityResolutionStatus.WEB_ONLY_UNLOCATED,
                                source_url=source_url, reason="Insufficient geographic identity evidence.")
    return PlaceEntityMatch(name, EntityResolutionStatus.RESOLVED, ids[0], ids, True, True,
                            source_url, "Verified name, destination and geographic evidence.")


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
    return 2 * r * asin(sqrt(min(1.0, max(0.0, a))))
