"""Offline experiment for exact lookup. Never installed in the production runtime."""
from dataclasses import dataclass, replace
import re
import unicodedata
from urllib.parse import urlsplit

import httpx

from app.agents.planner_agent.contracts import EntityResolutionStatus, PlaceEntityMatch
from app.agents.planner_agent.entity_resolution import resolve_web_candidate_to_places
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter, ProviderUnavailableError, _raise_for_provider_status


def normalized(value):
    if not isinstance(value, str):
        return ""
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", value).casefold())).removeprefix("the ")


class ExperimentalExactAdapter(GeoapifyPlacesAdapter):
    """One request per lookup. A full response is always treated as truncated."""
    def __init__(self, *, candidate_limit=10, **kwargs):
        if type(candidate_limit) is not int or not 1 <= candidate_limit <= 20:
            raise ValueError("candidate_limit must be an integer from 1 to 20")
        super().__init__(**kwargs)
        self.candidate_limit = candidate_limit

    def _exact_params(self, entity_name, destination):
        return {**super()._exact_params(entity_name, destination), "limit": self.candidate_limit}

    def _parse_exact(self, response, destination):
        _raise_for_provider_status(self.provider_name, response)
        try:
            data = response.json()
        except ValueError as exc:
            raise ProviderUnavailableError(self.provider_name, "invalid_json", "Invalid JSON.") from exc
        rows = data.get("results") if isinstance(data, dict) else None
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ProviderUnavailableError(self.provider_name, "invalid_response", "Invalid results.")
        if len(rows) >= self.candidate_limit:
            raise ProviderUnavailableError(self.provider_name, "candidate_saturated", "Results may be truncated.")
        # Reuse the production identity parser without its fixed ten-result threshold.
        parsed = []
        for row in rows:
            place, = super()._parse_exact(httpx.Response(200, json={"results": [row]}), destination)
            extra = tuple(row[k].strip() for k in ("official_name", "short_name", "alt_name")
                          if isinstance(row.get(k), str) and row[k].strip())
            parsed.append(replace(place, aliases=tuple(dict.fromkeys((*place.aliases, *extra)))))
        return tuple(parsed)


@dataclass(frozen=True)
class DestinationBoundary:
    """Explicit, independently established destination fields. Codes are never inferred."""
    city: str
    state: str | None = None
    state_code: str | None = None
    country: str | None = None
    country_code: str | None = None


@dataclass(frozen=True)
class SupportedAlias:
    """A caller-reviewed independent source binding an alias to a canonical entity."""
    canonical: str
    alias: str
    source_url: str

    def usable(self):
        url = urlsplit(self.source_url)
        host = (url.hostname or "").casefold()
        return bool(normalized(self.canonical) and normalized(self.alias) and
                    url.scheme in {"http", "https"} and host and
                    host != "geoapify.com" and not host.endswith(".geoapify.com"))


def _boundary_status(place, boundary):
    pairs = [((boundary.city,), (place.city,))]
    for expected, actual in (((boundary.state, boundary.state_code), (place.state, place.state_code)),
                             ((boundary.country, boundary.country_code), (place.country, place.country_code))):
        if any(expected):
            pairs.append((expected, actual))
    for expected, actual in ((boundary.state, place.state), (boundary.state_code, place.state_code),
                             (boundary.country, place.country), (boundary.country_code, place.country_code)):
        if normalized(expected) and normalized(actual) and normalized(expected) != normalized(actual):
            return "outside"
    unknown = False
    for expected, actual in pairs:
        wanted = {normalized(v) for v in expected if normalized(v)}
        found = {normalized(v) for v in actual if normalized(v)}
        if not wanted or not found:
            unknown = True
        elif not wanted & found:
            return "outside"
    return "unknown" if unknown else "inside"


def resolve_experimental(*, name, destination, places, boundary, supported_aliases=(),
                         address_hint=None, latitude=None, longitude=None):
    """Filter explicit boundaries and require corroboration for noncanonical names."""
    if normalized(destination.split(",")[0]) != normalized(boundary.city) or not normalized(boundary.city):
        raise ValueError("Destination and explicit city must agree")
    target = normalized(name)
    prepared = []
    identities = {}
    unknown_match = False
    for place in places:
        signature = (place.name, place.address, place.latitude, place.longitude, place.city,
                     place.state, place.state_code, place.country, place.country_code, place.street,
                     place.result_type)
        if place.place_id in identities and identities[place.place_id] != signature:
            return PlaceEntityMatch(name, EntityResolutionStatus.AMBIGUOUS,
                                    candidate_place_ids=(place.place_id,), reason="Conflicting provider identity.")
        identities[place.place_id] = signature
        supported = {normalized(a.alias) for a in supported_aliases
                     if a.usable() and normalized(a.canonical) == normalized(place.name)}
        metadata = {normalized(a) for a in (*place.aliases, place.local_name) if normalized(a)}
        aliases = tuple(a for a in (*place.aliases, place.local_name)
                        if normalized(a) in supported & metadata and normalized(a))
        # A named sub-venue cannot inherit its parent museum's identity via an alias.
        qualifiers = {"film", "films", "cinema", "theatre", "theater", "shop", "store", "cafe", "restaurant"}
        if (set(normalized(place.name).split()) - set(target.split())) & qualifiers:
            aliases = ()
        place = replace(place, aliases=aliases, local_name=None)
        matches = bool(target and target in {normalized(place.name), *(normalized(a) for a in aliases)})
        status = _boundary_status(place, boundary)
        if status == "unknown" and matches:
            unknown_match = True
        if status == "inside":
            prepared.append(place)
    if unknown_match:
        return PlaceEntityMatch(name, EntityResolutionStatus.AMBIGUOUS,
                                reason="Matching candidate has incomplete boundary evidence.")
    return resolve_web_candidate_to_places(candidate_name=name, destination=destination,
        known_places=prepared, address_hint=address_hint, latitude=latitude, longitude=longitude,
        require_entity_evidence=True)
