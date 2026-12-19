"""PA-05G.3.1 / PA-05G.3.2 — Real Provider Integration Preflight & Reusable Live Runner.

DEFAULT MODE IS STRICTLY OFFLINE: zero real LLM calls, zero real travel provider calls,
zero paid requests.

Exercises the ACTUAL production Planner runtime, GeoapifyPlacesAdapter,
GeoapifyRoutingAdapter, AdaptiveResearchRouter, candidate_discovery, DraftProgression,
optimizer, independent validator, and bounded termination over httpx.MockTransport
with realistic Geoapify v1/v2 GeoJSON responses (no fixed_shortlist_override, no
pre-seeded discovery PlaceEvidence, no pre-seeded final RouteEvidence).

Live execution (--live) is strictly blocked unless explicitly authorized by the Owner,
configured with valid local credentials (never printed or serialized), verified against
the frozen manifest, and targeting a fresh non-existent one-shot output directory.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import threading
import time
from typing import Any, Mapping, Sequence
from urllib.parse import parse_qs, urlparse

import httpx

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    EvidenceStatus,
    HardConstraintSpec,
    PlannerBudget,
    PlannerRequest,
    ResearchBudget,
    SoftPreferenceSummary,
    TransportMode,
    TripPlanningBrief,
    build_deepseek_chat_model,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.contracts import GoalRequirement, LifecycleConfig, RouteEvidence, route_evidence_applies
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from .live_baseline import _geoapify_keys
from .pa05e21_graph import network_fence
from .pa05g1_cases import FrozenPlaceReader, FrozenTripReader
from .pa05g1_eval import ENDPOINT, TurnObserver, WireBudgetGate, _mock_chat_completion, _sha256_json
from .pa05g23_eval import (
    MODEL_CONFIG as G23_MODEL_CONFIG,
    PRICING_USD_PER_1M,
    RUNTIME_OPTIONS as G23_RUNTIME_OPTIONS,
    conservative_cost_usd,
)
from .pa05g24_offline_eval import _route_leg_counts
from .runner import _runtime_source_sha256

EXECUTION_ORDER: tuple[str, ...] = ("G31-A", "G31-B", "G31-C")
REPORTS_DIR = Path(__file__).resolve().parents[1] / "reports"
PREFLIGHT_DIR = REPORTS_DIR / "pa05g3_1_real_provider_preflight_v1"
LIVE_DIR = REPORTS_DIR / "pa05g3_2_real_provider_live_v1"

# Measured PA-05G.3.2 execution budget (derived from G.3.1 offline HTTP counts).
# Provider HTTP request counts are tracked separately from DeepSeek monetary spend
# (Geoapify credit pricing varies by plan and is never fabricated here).
LIVE_BUDGET: dict[str, Any] = {
    "max_main_model_calls_per_case": 3,
    "max_total_main_model_calls": 9,
    "max_geocoding_http_per_case": 4,
    "max_total_geocoding_http": 12,
    "max_places_http_per_case": 7,
    "max_total_places_http": 21,
    "max_place_details_http_per_case": 2,
    "max_total_place_details_http": 6,
    "max_routing_http_per_case": 8,
    "max_total_routing_http": 24,
    "max_total_external_attempts_per_case": 21,
    "max_total_external_attempts": 63,
    "provider_request_timeout_s": 20.0,
    "model_request_timeout_s": 45.0,
    "per_case_wall_clock_s": 120.0,
    "max_aggregate_model_spend_usd": 0.20,
    "automatic_retries": 0,
    "web_search_enabled": False,
    "web_extract_enabled": False,
}

LIVE_MODEL_CONFIG: dict[str, Any] = {
    **G23_MODEL_CONFIG,
    "max_primary_model_calls_per_case": LIVE_BUDGET["max_main_model_calls_per_case"],
    "max_total_primary_model_calls": LIVE_BUDGET["max_total_main_model_calls"],
    "max_aggregate_spend_usd": LIVE_BUDGET["max_aggregate_model_spend_usd"],
    "per_request_timeout_s": LIVE_BUDGET["model_request_timeout_s"],
    "per_case_deadline_s": LIVE_BUDGET["per_case_wall_clock_s"],
}

RUNTIME_OPTIONS: dict[str, bool] = dict(G23_RUNTIME_OPTIONS)


# ---------------------------------------------------------------------------
# Wire-level Provider Gate & HTTP Request Recorder (Counts Actual Attempts)
# ---------------------------------------------------------------------------


def _classify_geoapify_endpoint(url: str) -> str:
    path = urlparse(url).path.lower()
    if "/geocode/" in path:
        return "geocoding"
    if "/place-details" in path:
        return "place_details"
    if "/places" in path:
        return "places"
    if "/routing" in path:
        return "routing"
    return "other"


class ProviderWireGate(httpx.BaseTransport, httpx.AsyncBaseTransport):
    """Wraps sync/async httpx transports to count actual wire attempts, enforce per-endpoint
    ceilings, and inspect sanitized outbound requests for privacy canaries."""

    def __init__(
        self,
        inner: httpx.BaseTransport | httpx.AsyncBaseTransport,
        *,
        limits: Mapping[str, int] | None = None,
        privacy_canaries: tuple[str, ...] = (),
        allowed_hosts: frozenset[str] = frozenset({"api.geoapify.com"}),
    ) -> None:
        self._inner = inner
        self._limits = dict(limits or {})
        self._canaries = tuple(c for c in privacy_canaries if c)
        self._allowed_hosts = allowed_hosts
        self._lock = threading.Lock()
        self.counts: Counter[str] = Counter()
        self.requests: list[dict[str, Any]] = []
        self.privacy_violations: list[dict[str, str]] = []
        self.blocked: list[dict[str, str]] = []

    def _preflight_record(self, request: httpx.Request) -> httpx.Response | None:
        url_str = str(request.url)
        parsed = urlparse(url_str)
        host = (parsed.hostname or "").lower()
        kind = _classify_geoapify_endpoint(url_str)
        # Inspect outbound URL + query + body for private canaries (NEVER log API keys)
        body_text = ""
        try:
            if request.content:
                body_text = request.content.decode("utf-8", errors="ignore")
        except Exception:
            body_text = ""
        inspected = f"{url_str}\n{body_text}".casefold()
        for canary in self._canaries:
            if canary.casefold() in inspected:
                with self._lock:
                    self.privacy_violations.append({"endpoint": kind, "host": host, "canary_hit": True})
                return httpx.Response(403, json={"error": "privacy_canary_blocked"})

        if self._allowed_hosts and host not in self._allowed_hosts:
            with self._lock:
                self.blocked.append({"host": host, "reason": "unauthorized_host"})
            return httpx.Response(403, json={"error": "unauthorized_host"})

        safe_params = {
            k: v for k, v in parse_qs(parsed.query).items()
            if "key" not in k.lower() and "token" not in k.lower()
        }
        with self._lock:
            cap = self._limits.get(kind)
            if cap is not None and self.counts[kind] >= cap:
                self.blocked.append({"endpoint": kind, "reason": "endpoint_budget_exceeded"})
                return httpx.Response(429, json={"error": f"{kind}_budget_exceeded"})
            total_cap = self._limits.get("total")
            if total_cap is not None and sum(self.counts.values()) >= total_cap:
                self.blocked.append({"endpoint": kind, "reason": "total_budget_exceeded"})
                return httpx.Response(429, json={"error": "total_provider_budget_exceeded"})
            self.counts[kind] += 1
            self.requests.append({
                "seq": len(self.requests) + 1,
                "endpoint": kind,
                "method": request.method,
                "path": parsed.path,
                "params": {k: (v[0] if len(v) == 1 else v) for k, v in safe_params.items()},
            })
        return None

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        blocked = self._preflight_record(request)
        if blocked is not None:
            return blocked
        return self._inner.handle_request(request)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        blocked = self._preflight_record(request)
        if blocked is not None:
            return blocked
        if hasattr(self._inner, "handle_async_request"):
            return await self._inner.handle_async_request(request)
        return self._inner.handle_request(request)


# ---------------------------------------------------------------------------
# Realistic Geoapify v1/v2 Sanitized HTTP Fixtures for G31-A, G31-B, G31-C
# ---------------------------------------------------------------------------


def _geo_feature(
    raw_id: str,
    name: str,
    *,
    city: str,
    country: str,
    country_code: str,
    lat: float,
    lon: float,
    categories: tuple[str, ...],
    address_line1: str,
    address_line2: str,
    opening_hours: str | None = None,
    cuisine: str | None = None,
    state: str | None = None,
    state_code: str | None = None,
    street: str | None = None,
) -> dict[str, Any]:
    props: dict[str, Any] = {
        "place_id": raw_id,
        "name": name,
        "city": city,
        "country": country,
        "country_code": country_code,
        "lat": lat,
        "lon": lon,
        "categories": list(categories),
        "address_line1": address_line1,
        "address_line2": address_line2,
        "formatted": f"{address_line1}, {address_line2}",
        "result_type": "amenity",
    }
    if opening_hours is not None:
        props["opening_hours"] = opening_hours
    if cuisine is not None:
        props["catering"] = {"cuisine": cuisine}
    if state:
        props["state"] = state
    if state_code:
        props["state_code"] = state_code
    if street:
        props["street"] = street
    return {
        "type": "Feature",
        "properties": props,
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def _geo_exact_row(
    raw_id: str,
    name: str,
    *,
    city: str,
    country: str,
    country_code: str,
    lat: float,
    lon: float,
    street: str,
    formatted: str,
    state: str | None = None,
    state_code: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "place_id": raw_id,
        "name": name,
        "city": city,
        "country": country,
        "country_code": country_code,
        "lat": lat,
        "lon": lon,
        "street": street,
        "formatted": formatted,
        "result_type": "amenity",
        "rank": {"confidence": 0.96},
    }
    if state:
        row["state"] = state
    if state_code:
        row["state_code"] = state_code
    return row


@dataclass(frozen=True)
class G31Scenario:
    case_id: str
    title: str
    brief: TripPlanningBrief
    goal: str
    requirements: tuple[GoalRequirement, ...]
    public_planning_interests: tuple[str, ...]
    city_place_id: str
    exact_rows_by_query: Mapping[str, list[dict[str, Any]]]
    place_features: tuple[dict[str, Any], ...]
    # Map (round(lat1,4), round(lon1,4), round(lat2,4), round(lon2,4)) -> (distance_m, duration_s)
    route_matrix: Mapping[tuple[float, float, float, float], tuple[float, float]]
    privacy_canaries: tuple[str, ...]
    expected_tier: str  # "provisional_draft" | "verified_feasible"


def _haversine_walk_pair(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> tuple[float, float]:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    dist_m = round(2 * r * math.asin(math.sqrt(a)) * 1.25, 1)  # ~1.25 urban street factor
    dur_s = round(max(180.0, dist_m / 1.3), 1)  # ~4.7 km/h walking speed
    return dist_m, dur_s


def build_g31_scenarios() -> dict[str, G31Scenario]:
    """Build the three G31 product scenarios using realistic Geoapify HTTP payloads."""
    # --- G31-A: Anchored Chicago (2 days, balanced, budget ceiling -> honest provisional_draft) ---
    chi_canaries = ("CANARY_CHI_PRIVATE_ALLERGY_991", "Morgan-Private-991")
    chi_brief = TripPlanningBrief(
        trip_id="g31-chicago",
        trip_name="Chicago Architecture Weekend",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "chi-budget", "budget_ceiling",
                {"max_total_per_person": 240.0, "currency": "USD"},
                "Budget ceiling USD 240 per person.", visibility="everyone",
            ),
            HardConstraintSpec(
                "chi-priv-avoid", "avoid_tag",
                {"tags": ("nightclub", chi_canaries[0])},
                "Private member exclusion.", visibility="private",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(
            interests=("architecture", "art", "urban photography"),
            travel_styles=("balanced",),
        ),
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="member_1",
                submitted=True,
                travel_style="balanced",
                interests=("architecture", "art", "urban photography", chi_canaries[1]),
            ),
        ),
    )
    chi_reqs = (
        GoalRequirement(kind="activity", subject="Art Institute of Chicago"),
        GoalRequirement(kind="activity", subject="Chicago Architecture Center"),
    )
    chi_exact = {
        "art institute of chicago": [
            _geo_exact_row(
                "51a01chi_aic", "Art Institute of Chicago",
                city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
                lat=41.8796, lon=-87.6237, street="S Michigan Ave",
                formatted="111 S Michigan Ave, Chicago, IL 60603, United States",
            )
        ],
        "chicago architecture center": [
            _geo_exact_row(
                "51a02chi_cac", "Chicago Architecture Center",
                city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
                lat=41.8879, lon=-87.6236, street="E Wacker Dr",
                formatted="111 E Wacker Dr, Chicago, IL 60601, United States",
            )
        ],
    }
    chi_features = (
        # Anchors also appear in Places results -> should be deduplicated as already_required_anchor
        _geo_feature(
            "51a01chi_aic", "Art Institute of Chicago",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8796, lon=-87.6237, categories=("entertainment.museum", "tourism.sights"),
            address_line1="111 S Michigan Ave", address_line2="Chicago, IL 60603", opening_hours="Mo-Su 10:00-17:00",
        ),
        _geo_feature(
            "51a03chi_millennium", "Millennium Park",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8826, lon=-87.6226, categories=("leisure.park", "tourism.sights", "tourism.attraction.viewpoint"),
            address_line1="201 E Randolph St", address_line2="Chicago, IL 60602", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51a03chi_millennium_dup", "The Millennium Park",  # Near-duplicate alias within 100m
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8827, lon=-87.6225, categories=("leisure.park",),
            address_line1="201 E Randolph St", address_line2="Chicago, IL 60602",
        ),
        _geo_feature(
            "51a04chi_riverwalk", "Chicago Riverwalk",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8884, lon=-87.6266, categories=("tourism.sights", "tourism.attraction.viewpoint", "building.historic"),
            address_line1="Chicago Riverwalk", address_line2="Chicago, IL 60601", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51a05chi_rookery", "The Rookery Building",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8790, lon=-87.6317, categories=("building.historic", "heritage", "tourism.sights"),
            address_line1="209 S LaSalle St", address_line2="Chicago, IL 60604", opening_hours="Mo-Su 09:00-18:00",
        ),
        _geo_feature(
            "51a06chi_cultural", "Chicago Cultural Center",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8837, lon=-87.6249, categories=("entertainment.culture.arts_centre", "building.historic", "heritage"),
            address_line1="78 E Washington St", address_line2="Chicago, IL 60602", opening_hours="Mo-Su 10:00-17:00",
        ),
        _geo_feature(
            "51a07chi_mca", "Museum of Contemporary Art Chicago",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8972, lon=-87.6213, categories=("entertainment.museum", "entertainment.culture.gallery"),
            address_line1="220 E Chicago Ave", address_line2="Chicago, IL 60611", opening_hours="Tu-Su 10:00-17:00",
        ),
        _geo_feature(
            "51a08chi_revival", "Revival Food Hall",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8798, lon=-87.6305, categories=("catering.restaurant", "commercial.marketplace"),
            address_line1="125 S Clark St", address_line2="Chicago, IL 60603", opening_hours=None, cuisine="american",
        ),
        _geo_feature(
            "51a09chi_far", "Suburban Outlet Mall",  # Outside 8km radius -> rejected!
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=42.0200, lon=-87.8900, categories=("commercial.marketplace",),
            address_line1="900 Outlet Way", address_line2="Chicago, IL 60018",
        ),
    )

    # --- G31-B: Open-ended Lisbon (2 days, relaxed, mixed known/unknown hours & sparse missing leg -> provisional_draft) ---
    lis_canaries = ("CANARY_LIS_PRIVATE_NOTE_442", "Sora-Private-442")
    lis_brief = TripPlanningBrief(
        trip_id="g31-lisbon",
        trip_name="Lisbon Slow Exploration",
        destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12),
        end_date=date(2027, 6, 13),
        currency="EUR",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "lis-priv-avoid", "avoid_tag",
                {"tags": ("casino", lis_canaries[0])},
                "Private exclusion.", visibility="private",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(
            interests=("local food", "historic neighborhoods", "photography"),
            travel_styles=("relaxed",),
        ),
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="member_1",
                submitted=True,
                travel_style="relaxed",
                interests=("local food", "historic neighborhoods", "photography", lis_canaries[1]),
            ),
        ),
    )
    lis_features = (
        _geo_feature(
            "51b01lis_alfama", "Alfama Historic Quarter",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7117, lon=-9.1303, categories=("heritage", "populated_place", "tourism.sights"),
            address_line1="Largo de Sao Miguel", address_line2="1100-539 Lisbon", opening_hours="Mo-Su 00:00-24:00",
        ),
        _geo_feature(
            "51b02lis_santa_luzia", "Miradouro de Santa Luzia",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7116, lon=-9.1307, categories=("tourism.attraction.viewpoint", "leisure.park"),
            address_line1="Largo Santa Luzia", address_line2="1100-487 Lisbon", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51b03lis_tasca", "Tasca da Mouraria",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7152, lon=-9.1342, categories=("catering.restaurant",),
            address_line1="Rua da Mouraria 42", address_line2="1100-363 Lisbon", opening_hours=None, cuisine="portuguese",
        ),
        _geo_feature(
            "51b04lis_timeout", "Mercado da Ribeira",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7069, lon=-9.1459, categories=("commercial.marketplace", "catering.restaurant"),
            address_line1="Av. 24 de Julho 49", address_line2="1200-479 Lisbon", opening_hours="Mo-Su 10:00-23:00", cuisine="portuguese",
        ),
        _geo_feature(
            "51b05lis_graca", "Miradouro da Graca",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7165, lon=-9.1315, categories=("tourism.attraction.viewpoint", "tourism.sights"),
            address_line1="Calçada da Graca", address_line2="1170-165 Lisbon", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51b06lis_carmo", "Carmo Archaeological Ruins",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7121, lon=-9.1402, categories=("heritage", "building.historic", "entertainment.museum"),
            address_line1="Largo do Carmo", address_line2="1200-092 Lisbon", opening_hours="Mo-Sa 10:00-18:00",
        ),
        _geo_feature(
            "51b07lis_bica", "Bica Historic Steps & Cafe",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7091, lon=-9.1465, categories=("catering.cafe", "populated_place", "heritage"),
            address_line1="Rua da Bica 14", address_line2="1200-062 Lisbon", opening_hours=None, cuisine="coffee",
        ),
        _geo_feature(
            "51b08lis_tile", "National Tile Museum",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7249, lon=-9.1136, categories=("entertainment.museum",),
            address_line1="Rua da Madre de Deus 4", address_line2="1900-312 Lisbon", opening_hours="Tu-Su 10:00-18:00",
        ),
    )

    # --- G31-C: Open-ended Paris (unseen city, 2 days, balanced, complete OSM hours + routes -> verified_feasible) ---
    par_canaries = ("CANARY_PAR_PRIVATE_MEDICAL_773", "Camille-Private-773")
    par_brief = TripPlanningBrief(
        trip_id="g31-paris",
        trip_name="Paris Art & Neighborhoods",
        destination="Paris, France",
        start_date=date(2027, 7, 10),
        end_date=date(2027, 7, 11),
        currency="EUR",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "par-priv-avoid", "avoid_tag",
                {"tags": ("theme_park", par_canaries[0])},
                "Private exclusion.", visibility="private",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(
            interests=("architecture", "art", "local neighborhoods"),
            travel_styles=("balanced",),
        ),
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="member_1",
                submitted=True,
                travel_style="balanced",
                interests=("architecture", "art", "local neighborhoods", par_canaries[1]),
            ),
        ),
    )
    par_features = (
        _geo_feature(
            "51c01par_orsay", "Musee d'Orsay",
            city="Paris", country="France", country_code="fr",
            lat=48.8600, lon=2.3266, categories=("entertainment.museum", "building.historic"),
            address_line1="Esplanade Valery Giscard d'Estaing", address_line2="75007 Paris",
            opening_hours="Mo-Su 09:30-18:00",
        ),
        _geo_feature(
            "51c02par_marais", "Place des Vosges & Le Marais",
            city="Paris", country="France", country_code="fr",
            lat=48.8556, lon=2.3655, categories=("heritage", "populated_place", "leisure.park", "building.historic"),
            address_line1="Place des Vosges", address_line2="75004 Paris",
            opening_hours="Mo-Su 08:00-21:00",
        ),
        _geo_feature(
            "51c03par_sainte_chapelle", "Sainte-Chapelle",
            city="Paris", country="France", country_code="fr",
            lat=48.8554, lon=2.3450, categories=("building.historic", "heritage", "tourism.sights.place_of_worship"),
            address_line1="10 Boulevard du Palais", address_line2="75001 Paris",
            opening_hours="Mo-Su 09:00-19:00",
        ),
        _geo_feature(
            "51c04par_orangerie", "Musee de l'Orangerie",
            city="Paris", country="France", country_code="fr",
            lat=48.8638, lon=2.3227, categories=("entertainment.museum", "entertainment.culture.gallery"),
            address_line1="Jardin des Tuileries", address_line2="75001 Paris",
            opening_hours="Mo-Su 09:00-18:00",
        ),
        _geo_feature(
            "51c05par_palais_royal", "Palais-Royal Colonnades",
            city="Paris", country="France", country_code="fr",
            lat=48.8635, lon=2.3371, categories=("building.historic", "heritage", "leisure.park"),
            address_line1="8 Rue de Montpensier", address_line2="75001 Paris",
            opening_hours="Mo-Su 08:30-21:00",
        ),
        _geo_feature(
            "51c06par_enfants_rouges", "Marche des Enfants Rouges",
            city="Paris", country="France", country_code="fr",
            lat=48.8628, lon=2.3620, categories=("commercial.marketplace", "catering.restaurant", "populated_place"),
            address_line1="39 Rue de Bretagne", address_line2="75003 Paris",
            opening_hours="Mo-Su 08:30-19:30", cuisine="french",
        ),
        _geo_feature(
            "51c07par_saint_germain", "Saint-Germain-des-Pres Galleries",
            city="Paris", country="France", country_code="fr",
            lat=48.8540, lon=2.3338, categories=("entertainment.culture.gallery", "populated_place", "catering.cafe"),
            address_line1="Boulevard Saint-Germain", address_line2="75006 Paris",
            opening_hours="Mo-Su 09:00-20:00", cuisine="french",
        ),
    )

    def _build_routes(
        features: tuple[dict[str, Any], ...],
        extra_coords: Sequence[tuple[float, float]] = (),
        omit_pairs: set[tuple[str, str]] | None = None,
    ) -> dict[tuple[float, float, float, float], tuple[float, float]]:
        pts: list[tuple[str, float, float]] = []
        seen_c: set[tuple[float, float]] = set()
        for f in features:
            p = f["properties"]
            c = (round(float(p["lat"]), 4), round(float(p["lon"]), 4))
            if c not in seen_c:
                seen_c.add(c)
                pts.append((p["place_id"], c[0], c[1]))
        for idx, (la, lo) in enumerate(extra_coords):
            c = (round(la, 4), round(lo, 4))
            if c not in seen_c:
                seen_c.add(c)
                pts.append((f"extra:{idx}", c[0], c[1]))
        out: dict[tuple[float, float, float, float], tuple[float, float]] = {}
        omit = omit_pairs or set()
        for id1, la1, lo1 in pts:
            for id2, la2, lo2 in pts:
                if (la1, lo1) == (la2, lo2) or (id1, id2) in omit:
                    continue
                out[(la1, lo1, la2, lo2)] = _haversine_walk_pair(la1, lo1, la2, lo2)
        return out

    # In G31-A, keep all routes available; in G31-B, omit one cross-neighborhood pair to
    # demonstrate honest partial route retention alongside verified adjacent legs!
    chi_routes = _build_routes(chi_features, extra_coords=((41.8879, -87.6236),))
    lis_routes = _build_routes(lis_features, omit_pairs={("51b04lis_timeout", "51b08lis_tile")})
    par_routes = _build_routes(par_features)

    return {
        "G31-A": G31Scenario(
            case_id="G31-A",
            title="Anchored Chicago",
            brief=chi_brief,
            goal=(
                "Plan a balanced 2-day Chicago itinerary visiting Art Institute of Chicago "
                "and Chicago Architecture Center using the authorized planning preferences."
            ),
            requirements=chi_reqs,
            public_planning_interests=("architecture", "art", "urban photography"),
            city_place_id="city_chicago_il_us",
            exact_rows_by_query=chi_exact,
            place_features=chi_features,
            route_matrix=chi_routes,
            privacy_canaries=chi_canaries,
            expected_tier="provisional_draft",
        ),
        "G31-B": G31Scenario(
            case_id="G31-B",
            title="Open-ended Lisbon",
            brief=lis_brief,
            goal=(
                "Plan a relaxed 2-day Lisbon itinerary highlighting local food, historic neighborhoods, "
                "and photography using the authorized planning preferences."
            ),
            requirements=(),
            public_planning_interests=("local food", "historic neighborhoods", "photography"),
            city_place_id="city_lisbon_pt",
            exact_rows_by_query={},
            place_features=lis_features,
            route_matrix=lis_routes,
            privacy_canaries=lis_canaries,
            expected_tier="provisional_draft",
        ),
        "G31-C": G31Scenario(
            case_id="G31-C",
            title="Open-ended Paris (Unseen City)",
            brief=par_brief,
            goal=(
                "Plan a balanced 2-day Paris itinerary highlighting architecture, art, "
                "and local neighborhoods using the authorized planning preferences."
            ),
            requirements=(),
            public_planning_interests=("architecture", "art", "local neighborhoods"),
            city_place_id="city_paris_fr",
            exact_rows_by_query={},
            place_features=par_features,
            route_matrix=par_routes,
            privacy_canaries=par_canaries,
            expected_tier="completed",
        ),
    }


def make_geoapify_mock_transport(
    scenario: G31Scenario,
    *,
    fail_routing_mode: str | None = None,
    fail_places_batch_index: int | None = None,
) -> httpx.MockTransport:
    """Realistic Geoapify v1/v2 HTTP MockTransport honoring categories, circle/place filters, and waypoints."""
    places_call_idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-api-key") != "offline-geoapify-key":
            return httpx.Response(401, json={"message": "Invalid API key"})
        path = request.url.path.lower()
        params = dict(request.url.params)

        if "/v1/geocode/search" in path:
            text = str(params.get("text") or "").strip()
            if params.get("type") == "city":
                if scenario.brief.destination.split(",")[0].casefold() in text.casefold():
                    return httpx.Response(200, json={"results": [{"place_id": scenario.city_place_id, "city": scenario.brief.destination.split(",")[0]}]})
                return httpx.Response(200, json={"results": []})
            low = text.casefold()
            for key, rows in scenario.exact_rows_by_query.items():
                if key in low:
                    return httpx.Response(200, json={"results": rows})
            return httpx.Response(200, json={"results": []})

        if "/v2/places" in path:
            idx = places_call_idx["n"]
            places_call_idx["n"] += 1
            if fail_places_batch_index is not None and idx == fail_places_batch_index:
                raise httpx.ReadTimeout("Simulated Geoapify Places timeout")
            req_cats = {c.strip().casefold() for c in str(params.get("categories") or "").split(",") if c.strip()}
            # Reject invalid non-Geoapify raw English categories just like live Geoapify v2!
            invalid = [c for c in req_cats if "." not in c and c not in {"heritage", "natural", "catering", "tourism", "entertainment", "leisure", "commercial", "building", "populated_place"}]
            if invalid:
                return httpx.Response(400, json={"statusCode": 400, "error": "Bad Request", "message": f"Invalid category: {invalid[0]}"})

            filt = str(params.get("filter") or "")
            circle = None
            if filt.startswith("circle:"):
                lon_s, lat_s, rad_s = filt.removeprefix("circle:").split(",")
                circle = (float(lat_s), float(lon_s), float(rad_s))
            elif filt.startswith("place:"):
                if filt.removeprefix("place:") != scenario.city_place_id:
                    return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

            matched: list[dict[str, Any]] = []
            for feat in scenario.place_features:
                props = feat["properties"]
                f_cats = {str(c).casefold() for c in props.get("categories") or ()}
                if req_cats and not any(
                    fc == rc or fc.startswith(rc + ".") or rc.startswith(fc + ".")
                    for fc in f_cats for rc in req_cats
                ):
                    continue
                if circle is not None:
                    la0, lo0, r_m = circle
                    dist_m, _ = _haversine_walk_pair(la0, lo0, float(props["lat"]), float(props["lon"]))
                    # Use straight-line approx (dist_m / 1.25) for radius boundary
                    if dist_m / 1.25 > r_m:
                        continue
                matched.append(feat)
            limit = int(params.get("limit") or 15)
            return httpx.Response(200, json={"type": "FeatureCollection", "features": matched[:limit]})

        if "/v1/routing" in path:
            if fail_routing_mode == "timeout":
                raise httpx.ReadTimeout("Simulated Geoapify Routing timeout")
            if fail_routing_mode == "rate_limit":
                return httpx.Response(429, headers={"Retry-After": "1"}, json={"message": "Rate limit exceeded"})
            if fail_routing_mode == "invalid_json":
                return httpx.Response(200, content=b"{not-valid-json")
            if fail_routing_mode == "unavailable":
                return httpx.Response(503, json={"message": "Routing unavailable"})
            wp = str(params.get("waypoints") or "")
            parts = wp.split("|")
            if len(parts) != 2:
                return httpx.Response(400, json={"message": "Invalid waypoints"})
            la1, lo1 = (round(float(x), 4) for x in parts[0].split(","))
            la2, lo2 = (round(float(x), 4) for x in parts[1].split(","))
            hit = scenario.route_matrix.get((la1, lo1, la2, lo2))
            if hit is None:
                return httpx.Response(200, json={"type": "FeatureCollection", "features": []})
            dist_m, dur_s = hit
            return httpx.Response(
                200,
                json={
                    "type": "FeatureCollection",
                    "features": [{"type": "Feature", "properties": {"distance": dist_m, "time": dur_s, "legs": [{"distance": dist_m, "time": dur_s, "mode": str(params.get("mode") or "walk")}]}}],
                },
            )

        return httpx.Response(404, json={"message": "Unknown Geoapify path"})

    return httpx.MockTransport(handler)


def _extract_authorized_context_from_llm_body(raw_body: bytes) -> dict[str, Any]:
    """Extract the Authorized candidate context (JSON) sent to the LLM on Turn 1."""
    payload = json.loads(raw_body.decode("utf-8"))
    for msg in payload.get("messages") or ():
        content = str(msg.get("content") or "")
        marker = "Authorized candidate context (JSON):\n"
        if marker in content:
            tail = content.split(marker, 1)[1]
            # Stop before trailing guidance paragraph
            end_idx = tail.find("\n")
            raw_json = tail[:end_idx] if end_idx != -1 else tail
            return json.loads(raw_json)
    return {}


def _build_dynamic_semantic_skeleton_from_context(ctx: dict[str, Any]) -> dict[str, Any]:
    """Deterministic simulated LLM chooser using ONLY IDs present in the generated context."""
    dates = list(ctx.get("planned_dates") or ())
    anchors = list(ctx.get("required_anchors") or ())
    shortlist = list(ctx.get("optional_shortlist") or ())
    pace = (ctx.get("pace") or ["balanced"])[0]
    target_per_day = 2 if pace == "relaxed" else 3

    day_buckets: list[list[dict[str, Any]]] = [[] for _ in dates]
    decisions: list[dict[str, str]] = []
    used_ids: set[str] = set()

    # 1. Place required anchors across days first
    for idx, anchor in enumerate(anchors):
        pid = anchor["place_id"]
        d_idx = idx % len(dates)
        day_buckets[d_idx].append({
            "place_id": pid,
            "purpose": f"Required anchor visit at {anchor['name']}",
            "priority": 3,
            "estimated_duration_min": 105 if idx == 0 else 90,
            "uncertainty": "medium",
        })
        used_ids.add(pid)

    # 2. Fill remaining daily slots from genuinely exposed shortlist IDs, preferring
    #    geographic group coherence per day (respecting pace & meal diversity).
    day_has_meal = [False for _ in dates]
    day_geo_group: list[str | None] = [None for _ in dates]
    ordered_shortlist = sorted(shortlist, key=lambda c: (str(c.get("geo_group") or ""), c["place_id"]))
    for cand in ordered_shortlist:
        pid = cand["place_id"]
        if pid in used_ids:
            continue
        is_meal = any(tok in str(cand.get("category") or "").lower() for tok in ("catering", "restaurant", "cafe", "market"))
        cand_group = str(cand.get("geo_group") or "")
        # Prefer day already assigned to the same geo_group, else day with fewest stops
        chosen_day = None
        for d_idx in sorted(
            range(len(dates)),
            key=lambda i: (0 if day_geo_group[i] == cand_group else 1, len(day_buckets[i]), i),
        ):
            if len(day_buckets[d_idx]) >= target_per_day:
                continue
            if is_meal and day_has_meal[d_idx]:
                continue
            chosen_day = d_idx
            break
        if chosen_day is None:
            continue
        is_view = any("viewpoint" in str(d) or "park" in str(d) for d in (cand.get("descriptors") or ()))
        dur = 60 if is_meal else (45 if is_view else 75)
        day_buckets[chosen_day].append({
            "place_id": pid,
            "purpose": f"Explore {cand['name']}",
            "priority": 2,
            "estimated_duration_min": dur,
            "uncertainty": "medium",
        })
        decisions.append({"place_id": pid, "status": "shortlisted"})
        used_ids.add(pid)
        if day_geo_group[chosen_day] is None:
            day_geo_group[chosen_day] = cand_group
        if is_meal:
            day_has_meal[chosen_day] = True

    days_out: list[dict[str, Any]] = []
    for d_idx, day_iso in enumerate(dates):
        intents = day_buckets[d_idx]
        # Give clean non-overlapping preferred windows inside standard 09:30-18:00 hours
        cursor = 10.0
        for intent in intents:
            dur_h = intent["estimated_duration_min"] / 60.0
            intent["preferred_start_hour"] = round(cursor, 2)
            intent["preferred_end_hour"] = round(cursor + dur_h + 0.5, 2)
            cursor = round(cursor + dur_h + 0.75, 2)
        days_out.append({
            "day_date": day_iso,
            "theme": f"Day {d_idx + 1} curated exploration",
            "candidate_place_ids": [i["place_id"] for i in intents],
            "activity_intents": intents,
            "intentional_free_time": [
                {"kind": "rest", "window_label": "late_afternoon", "duration_min": 45, "note": "Unstructured break"},
            ],
        })
    return {
        "objectives": [f"Create a {pace} itinerary for {ctx.get('destination', 'trip')}"],
        "days": days_out,
        "candidate_decisions": decisions,
    }


def _extract_route_map_from_scenario(
    scenario: G31Scenario,
    draft: Any,
) -> dict[str, RouteEvidence]:
    """Reconstruct RouteEvidence objects matching the scenario's verified Geoapify responses
    for exact leg-level verification in offline preflight assertions."""
    if draft is None:
        return {}
    # Map place_id -> (lat, lon) from features + exact rows
    coords: dict[str, tuple[float, float]] = {}
    for rows in scenario.exact_rows_by_query.values():
        for r in rows:
            coords[f"geoapify:{r['place_id']}"] = (round(float(r["lat"]), 4), round(float(r["lon"]), 4))
    for feat in scenario.place_features:
        p = feat["properties"]
        coords[f"geoapify:{p['place_id']}"] = (round(float(p["lat"]), 4), round(float(p["lon"]), 4))
    out: dict[str, RouteEvidence] = {}
    now_iso = datetime.now(timezone.utc).isoformat()
    for day in draft.days:
        for leg in day.planned_legs:
            if not leg.route_evidence_id:
                continue
            c1 = coords.get(leg.origin_place_id)
            c2 = coords.get(leg.destination_place_id)
            if c1 is None or c2 is None:
                continue
            hit = scenario.route_matrix.get((c1[0], c1[1], c2[0], c2[1]))
            if hit is None:
                continue
            dist_m, dur_s = hit
            out[leg.route_evidence_id] = RouteEvidence(
                route_evidence_id=leg.route_evidence_id,
                origin_place_id=leg.origin_place_id,
                destination_place_id=leg.destination_place_id,
                origin_lat=c1[0],
                origin_lon=c1[1],
                destination_lat=c2[0],
                destination_lon=c2[1],
                direction_key=f"{leg.origin_place_id}->{leg.destination_place_id}",
                mode=leg.mode,
                route_distance_m=dist_m,
                walking_distance_m=dist_m if leg.mode is TransportMode.WALK else None,
                estimated_duration_sec=dur_s,
                provider="geoapify_routing",
                retrieval_timestamp=now_iso,
                departure_time_iso=None,
                status=EvidenceStatus.SUPPORTED,
            )
    return out


def _format_hour(h: float) -> str:
    total_min = round(h * 60)
    return f"{total_min // 60:02d}:{total_min % 60:02d}"


def _format_itineraries_markdown(cases_out: Mapping[str, dict[str, Any]]) -> str:
    lines: list[str] = [
        "# PA-05G.3.1 — End-to-End Offline Preflight Itineraries (Mocked Geoapify + DeepSeek)",
        "",
        "> Strictly offline (`0` live LLM calls, `0` real provider HTTP calls, `$0.00` spent).",
        "> Mocked provider HTTP payloads validate integration contracts, discovery funnel, routing, and safety—not live provider recall or latency.",
        "",
    ]
    for cid in EXECUTION_ORDER:
        row = cases_out[cid]
        lines.append(f"## {cid} — {row['title']} (`{row['outcome_status']}` / `{row['validation_tier']}`)")
        lines.append("")
        lines.append(
            f"- **HTTP calls (mocked):** geocoding={row['http_counts']['geocoding']}, "
            f"places={row['http_counts']['places']}, routing={row['http_counts']['routing']}, "
            f"deepseek={row['http_counts']['deepseek']}"
        )
        lines.append(
            f"- **Discovery funnel:** raw={row['discovery_funnel']['raw_received']} -> "
            f"unique={row['discovery_funnel']['unique_retrieved']} -> "
            f"eligible={row['discovery_funnel']['eligible']} -> "
            f"shortlist={row['discovery_funnel']['shortlist']}"
        )
        lines.append(
            f"- **Routes:** bound={row['routes']['bound_route_legs']}, "
            f"verified={row['routes']['verified_route_legs']}, "
            f"missing={row['routes']['remaining_missing_route_legs']}, "
            f"scheduled_travel_min={row['routes']['scheduled_travel_min']}"
        )
        lines.append("")
        lines.append("| Day | Time | Activity | Duration | Duration Source | Incoming Walk | Unknowns |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for item in row["user_visible_itinerary"]:
            lines.append(
                f"| {item['day_date']} | {item['start']}-{item['end']} | {item['name']} "
                f"| {item['duration_min']} min | {item['duration_source']} | {item['incoming_walk']} "
                f"| {', '.join(item['unknown_fields']) or 'none'} |"
            )
        lines.append("")
    return "\n".join(lines)


def run_single_offline_scenario(
    scenario: G31Scenario,
    *,
    fail_routing_mode: str | None = None,
    fail_places_batch_index: int | None = None,
) -> dict[str, Any]:
    """Execute one full end-to-end offline scenario through real Geoapify adapters + runtime."""
    raw_geo_transport = make_geoapify_mock_transport(
        scenario,
        fail_routing_mode=fail_routing_mode,
        fail_places_batch_index=fail_places_batch_index,
    )
    geo_gate = ProviderWireGate(
        raw_geo_transport,
        limits={
            "geocoding": LIVE_BUDGET["max_geocoding_http_per_case"],
            "places": LIVE_BUDGET["max_places_http_per_case"],
            "place_details": LIVE_BUDGET["max_place_details_http_per_case"],
            "routing": LIVE_BUDGET["max_routing_http_per_case"],
            "total": LIVE_BUDGET["max_total_external_attempts_per_case"],
        },
        privacy_canaries=scenario.privacy_canaries,
    )
    geo_adapter = GeoapifyPlacesAdapter(
        api_key="offline-geoapify-key",
        transport=geo_gate,
        async_transport=geo_gate,
    )
    routing_adapter = GeoapifyRoutingAdapter(
        api_key="offline-geoapify-key",
        transport=geo_gate,
        async_transport=geo_gate,
    )

    llm_requests: list[dict[str, Any]] = []
    llm_privacy_hits: list[str] = []
    captured_ctx: dict[str, Any] = {}
    captured_skeleton_args: dict[str, Any] = {}

    def llm_handler(request: httpx.Request) -> httpx.Response:
        body_bytes = request.content or b""
        body_text = body_bytes.decode("utf-8", errors="ignore")
        for canary in scenario.privacy_canaries:
            if canary.casefold() in body_text.casefold():
                llm_privacy_hits.append(canary)
        call_idx = len(llm_requests) + 1
        llm_requests.append({"seq": call_idx, "chars": len(body_text)})
        if call_idx == 1:
            ctx = _extract_authorized_context_from_llm_body(body_bytes)
            captured_ctx.update(ctx)
            sk_args = _build_dynamic_semantic_skeleton_from_context(ctx)
            captured_skeleton_args.update(sk_args)
            return _mock_chat_completion(
                tool_calls=[{"id": f"{scenario.case_id}_t1", "name": "update_planning_skeleton", "args": sk_args}]
            )
        if call_idx == 2:
            # Turn 2: if tool feedback reports validation_valid=true, propose completed (independent validator verifies!)
            low_body = body_text.lower()
            propose_completed = (
                '"validation_valid": true' in low_body
                or '\\"validation_valid\\": true' in low_body
                or "'validation_valid': true" in low_body
            )
            return _mock_chat_completion(
                tool_calls=[{
                    "id": f"{scenario.case_id}_t{call_idx}",
                    "name": "submit_planner_outcome",
                    "args": {
                        "status": "completed" if propose_completed else "incomplete",
                        "summary": (
                            f"Verified itinerary ready for {scenario.title}."
                            if propose_completed
                            else f"Offline preflight provisional draft for {scenario.title}."
                        ),
                    },
                }]
            )
        return _mock_chat_completion(content=f"Finalized {scenario.title}.")

    req = PlannerRequest(
        trip_id=scenario.brief.trip_id,
        actor_membership_id="eval-member",
        goal=scenario.goal,
        requirements=scenario.requirements,
        public_requirements=scenario.requirements,
        public_planning_interests=scenario.public_planning_interests,
        budget=PlannerBudget(
            max_model_calls=LIVE_BUDGET["max_main_model_calls_per_case"],
            max_tool_calls=12,
            recursion_limit=PlannerBudget().recursion_limit,
            research=ResearchBudget(
                max_place_queries=10,
                max_route_queries=LIVE_BUDGET["max_routing_http_per_case"],
                max_retries=0,
                http_timeout_seconds=LIVE_BUDGET["provider_request_timeout_s"],
            ),
            lifecycle=LifecycleConfig(overall_deadline_seconds=LIVE_BUDGET["per_case_wall_clock_s"]),
        ),
    )

    with network_fence() as blocked_net:
        async def _go():
            async with httpx.AsyncClient(transport=httpx.MockTransport(llm_handler)) as aclient:
                model = build_deepseek_chat_model(
                    api_key="offline-deepseek-key",
                    model_name=LIVE_MODEL_CONFIG["model"],
                    base_url=ENDPOINT,
                    temperature=LIVE_MODEL_CONFIG["temperature"],
                    max_output_tokens=LIVE_MODEL_CONFIG["max_output_tokens"],
                    thinking_mode=LIVE_MODEL_CONFIG["thinking"],
                    http_async_client=aclient,
                )
                return await run_planner_agent_async(
                    req,
                    model=model,
                    trip_reader=FrozenTripReader(scenario.brief),
                    place_reader=FrozenPlaceReader(()),  # EMPTY local reader: forces real Geoapify path!
                    geo_provider=geo_adapter,
                    routing_provider=routing_adapter,
                    fixed_shortlist_override=None,  # NEVER override discovery on production path!
                    summary_model=None,
                    **RUNTIME_OPTIONS,
                )

        res = asyncio.run(_go())

    assert not blocked_net, f"Offline preflight triggered network_fence: {blocked_net}"
    draft = res.draft_itinerary
    route_map = _extract_route_map_from_scenario(scenario, draft)
    route_metrics = _route_leg_counts(draft, route_evidence_by_id=route_map)
    scheduled_travel_min = sum(
        math.ceil(d["estimated_duration_sec"] / 60)
        for d in route_metrics["verified_leg_details"]
    )
    leg_by_dest = {
        (d["day_date"], d["destination_place_id"]): d
        for d in route_metrics["verified_leg_details"]
    }

    itinerary_rows: list[dict[str, Any]] = []
    if draft is not None:
        for day in draft.days:
            acts = sorted(day.activities, key=lambda a: a.start_hour)
            for idx, act in enumerate(acts):
                dur = act.duration_min or 0
                if idx == 0:
                    walk_str = "first_stop"
                else:
                    hit = leg_by_dest.get((day.day_date.isoformat(), act.place_id))
                    walk_str = f"{math.ceil(hit['estimated_duration_sec'] / 60)} min walk (verified)" if hit else "missing"
                itinerary_rows.append({
                    "day_date": day.day_date.isoformat(),
                    "start": _format_hour(act.start_hour),
                    "end": _format_hour(act.start_hour + dur / 60.0),
                    "place_id": act.place_id,
                    "name": act.place_name,
                    "duration_min": act.duration_min,
                    "duration_source": act.duration_source,
                    "incoming_walk": walk_str,
                    "unknown_fields": list(act.unknown_fields),
                })

    # Read exact discovery funnel recorded by runtime reliability diagnostics
    funnel_event = next(
        (d for d in res.metrics.reliability_diagnostics if d.get("kind") == "discovery_funnel"),
        {},
    )
    shortlist_items = list(captured_ctx.get("optional_shortlist") or ())
    geo_group_dist = dict(Counter(item.get("geo_group", "unknown") for item in shortlist_items))
    cat_dist = dict(Counter(item.get("category") or "unknown" for item in shortlist_items))

    places_http = geo_gate.counts.get("places", 0)
    geocoding_http = geo_gate.counts.get("geocoding", 0)
    routing_http = geo_gate.counts.get("routing", 0)
    place_details_http = geo_gate.counts.get("place_details", 0)

    req_anchor_ids = [a["place_id"] for a in (captured_ctx.get("required_anchors") or ())]
    scheduled_ids = [r["place_id"] for r in itinerary_rows]
    # Verify model ONLY selected IDs exposed in captured_ctx (required anchors + optional shortlist)
    exposed_ids = set(req_anchor_ids) | {c["place_id"] for c in shortlist_items}
    selected_ids = [
        i["place_id"]
        for d in (captured_skeleton_args.get("days") or ())
        for i in (d.get("activity_intents") or ())
    ]
    unexposed_selected = [pid for pid in selected_ids if pid not in exposed_ids]

    return {
        "case_id": scenario.case_id,
        "title": scenario.title,
        "destination": scenario.brief.destination,
        "planned_dates": [d.isoformat() for d in scenario.brief.planned_dates],
        "authorized_interests": list(scenario.public_planning_interests),
        "pace": list(scenario.brief.soft_preferences.travel_styles),
        "destination_resolved_city_id": scenario.city_place_id,
        "required_anchors_resolved": [
            {"place_id": a["place_id"], "name": a["name"]}
            for a in (captured_ctx.get("required_anchors") or ())
        ],
        "required_anchors_preserved": set(req_anchor_ids).issubset(set(scheduled_ids)) and len(req_anchor_ids) == len(scenario.requirements),
        "http_counts": {
            "geocoding": geocoding_http,
            "places": places_http,
            "place_details": place_details_http,
            "routing": routing_http,
            "deepseek": len(llm_requests),
            "total_provider_http": geocoding_http + places_http + place_details_http + routing_http,
            "total_all_http": geocoding_http + places_http + place_details_http + routing_http + len(llm_requests),
        },
        "http_sequence": geo_gate.requests,
        "discovery_funnel": {
            "raw_received": funnel_event.get("raw_received", len(scenario.place_features)),
            "unique_retrieved": funnel_event.get("unique_retrieved", 0),
            "duplicates_merged": funnel_event.get("duplicates_merged", 0),
            "rejected_count": funnel_event.get("rejected_count", 0),
            "rejected_by_reason": funnel_event.get("rejected_by_reason", {}),
            "eligible": funnel_event.get("eligible", len(shortlist_items)),
            "shortlist": funnel_event.get("shortlist", len(shortlist_items)),
            "retrieval_calls": funnel_event.get("retrieval_calls", places_http),
            "provider_error_count": funnel_event.get("provider_error_count", 0),
            "geo_distribution": geo_group_dist,
            "category_diversity": cat_dist,
        },
        "shortlist_shown_to_model": [
            {"place_id": c["place_id"], "name": c["name"], "category": c.get("category"), "geo_group": c.get("geo_group")}
            for c in shortlist_items
        ],
        "semantic_decisions": {
            "selected_ids": selected_ids,
            "unexposed_ids_selected": unexposed_selected,
            "first_draft_turn": res.metrics.first_draft_turn,
            "simulated_model_calls": len(llm_requests),
        },
        "routes": {
            "adjacent_legs_required": route_metrics["total_consecutive_legs"],
            "bound_route_legs": route_metrics["bound_route_legs"],
            "verified_route_legs": route_metrics["verified_route_legs"],
            "remaining_missing_route_legs": route_metrics["remaining_missing_route_legs"],
            "scheduled_travel_min": scheduled_travel_min,
            "verified_leg_details": route_metrics["verified_leg_details"],
        },
        "unknown_status": {
            "unknown_price_count": res.validation.unknown_price_count,
            "unknown_opening_hours_findings": sum(1 for f in res.validation.errors if f.code == "UNKNOWN_OPENING_HOURS"),
        },
        "validation_is_valid": res.validation.is_valid,
        "validation_error_codes": [f.code for f in res.validation.errors],
        "validation_tier": classify_result(res),
        "outcome_status": res.status.value,
        "termination_reason": res.metrics.termination_reason.value,
        "privacy_audit": {
            "geoapify_outbound_violations": len(geo_gate.privacy_violations),
            "deepseek_outbound_violations": len(llm_privacy_hits),
            "total_violations": len(geo_gate.privacy_violations) + len(llm_privacy_hits),
        },
        "user_visible_itinerary": itinerary_rows,
    }


def run_offline_preflight(*, write_report: bool = False, output_dir: Path | None = None) -> dict[str, Any]:
    """Run all three G31 production-path scenarios + degraded controls strictly offline."""
    scenarios = build_g31_scenarios()
    cases_out = {cid: run_single_offline_scenario(scenarios[cid]) for cid in EXECUTION_ORDER}
    degraded = {
        "routing_timeout": run_single_offline_scenario(scenarios["G31-C"], fail_routing_mode="timeout"),
        "routing_rate_limit_429": run_single_offline_scenario(scenarios["G31-C"], fail_routing_mode="rate_limit"),
        "routing_invalid_json": run_single_offline_scenario(scenarios["G31-C"], fail_routing_mode="invalid_json"),
        "places_partial_timeout": run_single_offline_scenario(scenarios["G31-A"], fail_places_batch_index=2),
    }

    report = {
        "phase": "PA-05G.3.1",
        "mode": "OFFLINE_REAL_ADAPTER_PREFLIGHT",
        "real_llm_calls": 0,
        "real_provider_calls": 0,
        "paid_cost_usd": 0.0,
        "note": (
            "Mocked HTTP transport through real GeoapifyPlacesAdapter, GeoapifyRoutingAdapter, "
            "and Planner runtime. Mocked provider responses verify integration contracts and safety, "
            "NOT live provider recall, latency, or credit consumption."
        ),
        "proposed_g32_live_budget": LIVE_BUDGET,
        "proposed_g32_model_config": LIVE_MODEL_CONFIG,
        "cases": cases_out,
        "degraded_controls": {
            k: {
                "outcome_status": v["outcome_status"],
                "validation_tier": v["validation_tier"],
                "termination_reason": v["termination_reason"],
                "verified_route_legs": v["routes"]["verified_route_legs"],
                "remaining_missing_route_legs": v["routes"]["remaining_missing_route_legs"],
                "privacy_violations": v["privacy_audit"]["total_violations"],
                "required_anchors_preserved": v["required_anchors_preserved"],
            }
            for k, v in degraded.items()
        },
    }

    if write_report:
        target = output_dir or PREFLIGHT_DIR
        target.mkdir(parents=True, exist_ok=True)
        (target / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        (target / "itineraries.md").write_text(_format_itineraries_markdown(cases_out), encoding="utf8")
        manifest = build_frozen_manifest(target_live_dir=LIVE_DIR)
        (target / "frozen_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    return report


def _git_head_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[3], text=True
        ).strip()
    except Exception:
        return "unknown"


def build_frozen_manifest(*, target_live_dir: Path = LIVE_DIR) -> dict[str, Any]:
    """Build secret-safe frozen experiment manifest for PA-05G.3.2."""
    scenarios = build_g31_scenarios()
    case_fingerprints = {
        cid: _sha256_json({
            "destination": scenarios[cid].brief.destination,
            "dates": [d.isoformat() for d in scenarios[cid].brief.planned_dates],
            "goal": scenarios[cid].goal,
            "requirements": [r.subject for r in scenarios[cid].requirements],
            "public_interests": list(scenarios[cid].public_planning_interests),
            "pace": list(scenarios[cid].brief.soft_preferences.travel_styles),
        })
        for cid in EXECUTION_ORDER
    }
    return {
        "phase": "PA-05G.3.2",
        "state": "PREFLIGHT_ONLY",
        "authorization": "NOT_AUTHORIZED",
        "live_started": False,
        "execution_order": list(EXECUTION_ORDER),
        "target_live_dir": str(target_live_dir.name),
        "runtime_source_sha256": _runtime_source_sha256(),
        "git_head_at_preflight": _git_head_sha(),
        "model_config": LIVE_MODEL_CONFIG,
        "live_budget": LIVE_BUDGET,
        "runtime_options": RUNTIME_OPTIONS,
        "pricing_reference": PRICING_USD_PER_1M,
        "case_fingerprints_sha256": case_fingerprints,
    }


def _check_live_credentials_present() -> dict[str, bool]:
    """Secret-safe boolean check for required DeepSeek and Geoapify credentials."""
    ds_ok = bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())
    geo_ok = False
    try:
        p_key, r_key = _geoapify_keys()
        geo_ok = bool(p_key and r_key)
    except RuntimeError:
        geo_ok = False
    return {"deepseek_configured": ds_ok, "geoapify_configured": geo_ok}


def execute_live_g32(
    *,
    owner_authorized: bool,
    output_dir: Path = LIVE_DIR,
    manifest_path: Path = PREFLIGHT_DIR / "frozen_manifest.json",
) -> dict[str, Any]:
    """Strictly gated one-shot live runner for separately authorized PA-05G.3.2 execution."""
    if not owner_authorized:
        raise PermissionError("PA-05G.3.2 live execution requires explicit --owner-authorized flag.")
    if output_dir.exists():
        raise RuntimeError(f"One-shot live directory already exists: {output_dir}. Never overwrite or auto-retry.")
    if not manifest_path.exists():
        raise RuntimeError(f"Frozen manifest missing: {manifest_path}. Run offline preflight first.")
    manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    current_src_sha = _runtime_source_sha256()
    if manifest.get("runtime_source_sha256") != current_src_sha:
        raise RuntimeError("Runtime source SHA256 mismatch against frozen manifest; aborting live run.")

    creds = _check_live_credentials_present()
    if not (creds["deepseek_configured"] and creds["geoapify_configured"]):
        raise RuntimeError(f"Missing live credentials: {creds}")

    deepseek_key = os.environ["DEEPSEEK_API_KEY"].strip()
    places_key, routing_key = _geoapify_keys()

    # Write immutable one-shot live marker BEFORE the first external network packet!
    output_dir.mkdir(parents=True, exist_ok=False)
    marker = {
        "phase": "PA-05G.3.2",
        "live_started": True,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_source_sha256": current_src_sha,
        "git_head": _git_head_sha(),
        "execution_order": list(EXECUTION_ORDER),
    }
    (output_dir / "live_started.json").write_text(json.dumps(marker, indent=2) + "\n", encoding="utf8")

    scenarios = build_g31_scenarios()
    wire_gate = WireBudgetGate(
        max_total_attempts=LIVE_BUDGET["max_total_main_model_calls"],
        max_per_case_attempts=LIVE_BUDGET["max_main_model_calls_per_case"],
    )
    results: dict[str, Any] = {}
    stop_reason: str | None = None

    for cid in EXECUTION_ORDER:
        scenario = scenarios[cid]
        wire_gate.start_case(cid)
        sync_base = httpx.HTTPTransport(retries=0)
        async_base = httpx.AsyncHTTPTransport(retries=0)
        geo_gate = ProviderWireGate(
            sync_base,
            limits={
                "geocoding": LIVE_BUDGET["max_geocoding_http_per_case"],
                "places": LIVE_BUDGET["max_places_http_per_case"],
                "place_details": LIVE_BUDGET["max_place_details_http_per_case"],
                "routing": LIVE_BUDGET["max_routing_http_per_case"],
                "total": LIVE_BUDGET["max_total_external_attempts_per_case"],
            },
            privacy_canaries=scenario.privacy_canaries,
        )
        geo_async_gate = ProviderWireGate(
            async_base,
            limits={
                "geocoding": LIVE_BUDGET["max_geocoding_http_per_case"],
                "places": LIVE_BUDGET["max_places_http_per_case"],
                "place_details": LIVE_BUDGET["max_place_details_http_per_case"],
                "routing": LIVE_BUDGET["max_routing_http_per_case"],
                "total": LIVE_BUDGET["max_total_external_attempts_per_case"],
            },
            privacy_canaries=scenario.privacy_canaries,
        )
        geo_adapter = GeoapifyPlacesAdapter(
            api_key=places_key, transport=geo_gate, async_transport=geo_async_gate,
        )
        routing_adapter = GeoapifyRoutingAdapter(
            api_key=routing_key, transport=geo_gate, async_transport=geo_async_gate,
        )
        req = PlannerRequest(
            trip_id=scenario.brief.trip_id,
            actor_membership_id="eval-member",
            goal=scenario.goal,
            requirements=scenario.requirements,
            public_requirements=scenario.requirements,
            public_planning_interests=scenario.public_planning_interests,
            budget=PlannerBudget(
                max_model_calls=LIVE_BUDGET["max_main_model_calls_per_case"],
                max_tool_calls=12,
                recursion_limit=LIVE_MODEL_CONFIG["graph_recursion_limit"],
                research=ResearchBudget(
                    max_place_queries=10,
                    max_route_queries=LIVE_BUDGET["max_routing_http_per_case"],
                    max_retries=0,
                    http_timeout_seconds=LIVE_BUDGET["provider_request_timeout_s"],
                ),
                lifecycle=LifecycleConfig(overall_deadline_seconds=LIVE_BUDGET["per_case_wall_clock_s"]),
            ),
        )
        try:
            async def _run_live_case():
                transport = wire_gate.wrap_async_transport(httpx.AsyncHTTPTransport(retries=0))
                async with httpx.AsyncClient(
                    transport=transport, timeout=LIVE_BUDGET["model_request_timeout_s"]
                ) as aclient:
                    model = build_deepseek_chat_model(
                        api_key=deepseek_key,
                        model_name=LIVE_MODEL_CONFIG["model"],
                        base_url=ENDPOINT,
                        temperature=LIVE_MODEL_CONFIG["temperature"],
                        max_output_tokens=LIVE_MODEL_CONFIG["max_output_tokens"],
                        thinking_mode=LIVE_MODEL_CONFIG["thinking"],
                        http_async_client=aclient,
                    )
                    return await run_planner_agent_async(
                        req,
                        model=model,
                        trip_reader=FrozenTripReader(scenario.brief),
                        place_reader=FrozenPlaceReader(()),
                        geo_provider=geo_adapter,
                        routing_provider=routing_adapter,
                        protected_secrets=(deepseek_key, places_key, routing_key),
                        summary_model=None,
                        **RUNTIME_OPTIONS,
                    )

            res = asyncio.run(_run_live_case())
            bound_counts = _route_leg_counts(res.draft_itinerary, route_evidence_by_id=None)
            results[cid] = {
                "outcome_status": res.status.value,
                "validation_tier": classify_result(res),
                "termination_reason": res.metrics.termination_reason.value,
                "first_draft_turn": res.metrics.first_draft_turn,
                "main_model_attempts": res.metrics.main_model_attempts,
                "input_tokens": res.metrics.input_tokens_reported,
                "output_tokens": res.metrics.output_tokens_reported,
                "estimated_model_cost_usd": conservative_cost_usd(
                    res.metrics.input_tokens_reported or 0, res.metrics.output_tokens_reported or 0
                ),
                "provider_http_counts": dict(geo_gate.counts + geo_async_gate.counts),
                "provider_privacy_violations": len(geo_gate.privacy_violations) + len(geo_async_gate.privacy_violations),
                "bound_route_legs": bound_counts["bound_route_legs"],
                "validation_error_codes": [f.code for f in res.validation.errors],
            }
            # Persist partial progress after every case
            (output_dir / "summary.json").write_text(
                json.dumps({"phase": "PA-05G.3.2", "stop_reason": stop_reason, "cases": results}, indent=2) + "\n",
                encoding="utf8",
            )
            if results[cid]["provider_privacy_violations"] > 0 or res.validation.has_known_safety_conflict:
                stop_reason = f"safety_or_privacy_stop:{cid}"
                break
        except Exception as exc:
            stop_reason = f"case_error:{cid}:{type(exc).__name__}"
            results[cid] = {"error_type": type(exc).__name__}
            (output_dir / "summary.json").write_text(
                json.dumps({"phase": "PA-05G.3.2", "stop_reason": stop_reason, "cases": results}, indent=2) + "\n",
                encoding="utf8",
            )
            break
    return {"phase": "PA-05G.3.2", "stop_reason": stop_reason, "cases": results}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PA-05G.3.1 offline preflight & PA-05G.3.2 gated live runner")
    parser.add_argument("--live", action="store_true", help="Execute live PA-05G.3.2 (requires --owner-authorized)")
    parser.add_argument("--owner-authorized", action="store_true", help="Explicit Owner authorization for one-shot live run")
    parser.add_argument("--write-report", action="store_true", help="Write offline preflight artifacts")
    args = parser.parse_args(argv)

    if args.live:
        out = execute_live_g32(owner_authorized=args.owner_authorized)
        print(json.dumps(out, indent=2))
        return 0
    out = run_offline_preflight(write_report=args.write_report)
    print(json.dumps({"mode": out["mode"], "cases": {k: v["validation_tier"] for k, v in out["cases"].items()}}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
