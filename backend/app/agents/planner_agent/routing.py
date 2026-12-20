"""Geoapify Routing Adapter & Directional Run-scoped Route Cache (PA-02B B04-B06).

Official API contract verified 2026-12-13:
- Endpoint: ``GET https://api.geoapify.com/v1/routing``
- Auth: ``x-api-key`` header (server-to-server)
- Parameters: ``waypoints=lat1,lon1|lat2,lon2``, ``mode=walk|drive|approximated_transit|bicycle``, ``format=geojson``
- Response: GeoJSON FeatureCollection with ``features[0].properties.distance`` (meters),
  ``features[0].properties.time`` (seconds), and ``legs``.

Reserved for future evaluation (NOT implemented in PA-02B):
- Google Routes API
- HERE Transit API
- Geoapify Route Matrix (deferred to PA-03)

Safety & honesty invariants:
- Directional cache key: A->B is NEVER treated as identical to B->A.
- Driving / bicycle routes leave ``walking_distance_m = None`` (never treat
  driving distance as walking distance).
- ``approximated_transit`` always records an explicit limitation stating that it
  is an OSM-approximated estimate, NOT verified against live departure schedules.
- Route estimates are never described as guaranteed arrival times.
"""

from __future__ import annotations

import math
from decimal import Decimal
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol

import httpx

from .contracts import EvidenceStatus, RouteEvidence, TransportMode
from .providers import (
    ProviderAuthError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    _make_async_client,
    _make_client,
    _raise_for_provider_status,
)

GEOAPIFY_ROUTING_URL = "https://api.geoapify.com/v1/routing"


class RoutingProvider(Protocol):
    provider_name: str

    def get_route(
        self,
        *,
        origin_place_id: str,
        destination_place_id: str,
        origin_lat: float,
        origin_lon: float,
        destination_lat: float,
        destination_lon: float,
        mode: TransportMode,
        departure_time_iso: str | None = None,
        timeout_seconds: float = 12.0,
    ) -> RouteEvidence: ...


class GeoapifyRoutingAdapter:
    """Lightweight httpx adapter for ``GET https://api.geoapify.com/v1/routing``."""

    provider_name = "geoapify_routing"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = GEOAPIFY_ROUTING_URL,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._url = base_url
        self._transport = transport
        self._async_transport = async_transport

    async def aget_route(
        self,
        *,
        origin_place_id: str,
        destination_place_id: str,
        origin_lat: float,
        origin_lon: float,
        destination_lat: float,
        destination_lon: float,
        mode: TransportMode,
        departure_time_iso: str | None = None,
        timeout_seconds: float = 12.0,
    ) -> RouteEvidence:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Geoapify API key is missing."
            )
        waypoints = f"{origin_lat:.6f},{origin_lon:.6f}|{destination_lat:.6f},{destination_lon:.6f}"
        params: dict[str, Any] = {
            "waypoints": waypoints,
            "mode": mode.value,
            "format": "geojson",
        }
        try:
            async with _make_async_client(
                timeout_seconds=timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.get(
                    self._url,
                    headers={"x-api-key": self._api_key},
                    params=params,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Geoapify Routing request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Geoapify Routing network failure."
            ) from exc
        _raise_for_provider_status(self.provider_name, resp)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Geoapify Routing returned invalid JSON."
            ) from exc
        return _parse_geoapify_routing_payload(
            payload=payload,
            provider_name=self.provider_name,
            origin_place_id=origin_place_id,
            destination_place_id=destination_place_id,
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            destination_lat=destination_lat,
            destination_lon=destination_lon,
            mode=mode,
            departure_time_iso=departure_time_iso,
        )

    def get_route(
        self,
        *,
        origin_place_id: str,
        destination_place_id: str,
        origin_lat: float,
        origin_lon: float,
        destination_lat: float,
        destination_lon: float,
        mode: TransportMode,
        departure_time_iso: str | None = None,
        timeout_seconds: float = 12.0,
    ) -> RouteEvidence:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Geoapify API key is missing."
            )

        waypoints = f"{origin_lat:.6f},{origin_lon:.6f}|{destination_lat:.6f},{destination_lon:.6f}"
        params: dict[str, Any] = {
            "waypoints": waypoints,
            "mode": mode.value,
            "format": "geojson",
        }
        try:
            with _make_client(
                timeout_seconds=timeout_seconds, transport=self._transport
            ) as client:
                resp = client.get(
                    self._url,
                    headers={"x-api-key": self._api_key},
                    params=params,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Geoapify Routing request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Geoapify Routing network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, resp)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Geoapify Routing returned invalid JSON."
            ) from exc

        return _parse_geoapify_routing_payload(
            payload=payload,
            provider_name=self.provider_name,
            origin_place_id=origin_place_id,
            destination_place_id=destination_place_id,
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            destination_lat=destination_lat,
            destination_lon=destination_lon,
            mode=mode,
            departure_time_iso=departure_time_iso,
        )


def _parse_geoapify_routing_payload(
    *,
    payload: Any,
    provider_name: str,
    origin_place_id: str,
    destination_place_id: str,
    origin_lat: float,
    origin_lon: float,
    destination_lat: float,
    destination_lon: float,
    mode: TransportMode,
    departure_time_iso: str | None,
) -> RouteEvidence:
    features = payload.get("features") or []
    if not features or not isinstance(features[0], dict):
        raise ProviderUnavailableError(
            provider_name, "no_route_found", "Geoapify Routing returned no route features."
        )
    props = features[0].get("properties") or {}
    distance_raw = props.get("distance")
    time_raw = props.get("time")
    if (isinstance(distance_raw, bool) or isinstance(time_raw, bool)
            or not isinstance(distance_raw, (int, float)) or not isinstance(time_raw, (int, float))
            or not math.isfinite(float(distance_raw)) or not math.isfinite(float(time_raw))
            or float(distance_raw) < 0.0 or float(time_raw) < 0.0):
        raise ProviderUnavailableError(
            provider_name,
            "invalid_route_metrics",
            "Geoapify Routing response missing valid non-negative numeric distance or time.",
        )

    route_distance_m = float(distance_raw)
    est_duration_sec = float(time_raw)
    limitations: list[str] = [
        "Estimated travel duration is a routing estimate, not a guaranteed arrival time."
    ]

    walking_distance_m: float | None = None
    walking_distance_complete: bool | None = None
    if mode is TransportMode.WALK:
        walking_distance_m = route_distance_m
        walking_distance_complete = True
    elif mode is TransportMode.APPROXIMATED_TRANSIT:
        limitations.append(
            "Approximated OSM transit route; NOT verified against real-time or date-specific transit schedules, departures, or transfers."
        )
        legs = props.get("legs")
        # Keep identifiable pedestrian distances even if another leg is
        # incomplete. A breakdown can certify completeness only when all
        # leg modes and distances are present and cover the reported route.
        known_modes = {"walk", "bus", "tram", "subway", "train", "rail", "ferry", "transit", "drive", "bicycle"}
        walk_legs = []
        covered_m = 0.0
        complete = isinstance(legs, list) and bool(legs)
        for leg in legs if isinstance(legs, list) else ():
            leg_mode = str(leg.get("mode") or "").casefold() if isinstance(leg, dict) else ""
            distance = leg.get("distance") if isinstance(leg, dict) else None
            if (leg_mode not in known_modes or type(distance) not in (int, float)
                    or not math.isfinite(distance) or distance < 0):
                complete = False
                continue
            covered_m += distance
            if leg_mode == "walk":
                walk_legs.append(distance)
        # A small provider rounding allowance is for coverage reconciliation
        # only, not for walking-limit numerical comparison.
        walking_distance_complete = complete and math.isclose(covered_m, route_distance_m, rel_tol=0, abs_tol=1)
        if covered_m > route_distance_m + 1 or not math.isfinite(covered_m):
            # Contradictory distance totals cannot establish a lower bound.
            walking_distance_complete = False
        elif walk_legs or walking_distance_complete:
            walking_distance_m = float(sum((Decimal(str(d)) for d in walk_legs), Decimal(0)))
    now_iso = datetime.now(timezone.utc).isoformat()
    ev_id = f"ev-route-{uuid.uuid4().hex[:10]}"
    direction_key = f"{origin_place_id}->{destination_place_id}"
    return RouteEvidence(
        route_evidence_id=ev_id,
        origin_place_id=origin_place_id,
        destination_place_id=destination_place_id,
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        destination_lat=destination_lat,
        destination_lon=destination_lon,
        direction_key=direction_key,
        mode=mode,
        route_distance_m=route_distance_m,
        walking_distance_m=walking_distance_m,
        walking_distance_complete=walking_distance_complete,
        estimated_duration_sec=est_duration_sec,
        provider=provider_name,
        retrieval_timestamp=now_iso,
        departure_time_iso=departure_time_iso,
        status=EvidenceStatus.SUPPORTED,
        limitations=tuple(limitations),
    )


@dataclass
class RouteOutcome:
    status: str  # ok | route_unavailable | budget_exceeded | invalid_request
    route: RouteEvidence | None = None
    deduplicated_from_cache: bool = False
    errors: tuple[dict[str, str], ...] = ()
    message: str = ""
