"""PA-05G.1 Frozen evaluation cases (G01, G02, G03) and offline provider fixtures.

All travel providers are deterministic, offline, and follow the real Planner
provider contracts without restricting normal semantic query variations.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    FactProvenance,
    FactSourceKind,
    HardConstraintSpec,
    LifecycleConfig,
    PlaceEvidence,
    PlannerBudget,
    PlannerRequest,
    ProtectedCommitment,
    ResearchBudget,
    RouteEvidence,
    SoftPreferenceSummary,
    TransportMode,
    TripPlanningBrief,
)
from app.agents.planner_agent.contracts import EvidenceStatus, GoalRequirement
from app.agents.planner_agent.providers import RawExtractedPage, RawWebHit

EXECUTION_ORDER: tuple[str, ...] = ("G01", "G02", "G03")


@dataclass(frozen=True)
class FrozenEvalCase:
    case_id: str
    title: str
    destination: str
    brief: TripPlanningBrief
    goal: str
    requirements: tuple[GoalRequirement, ...]
    places: tuple[PlaceEvidence, ...]
    routes: dict[tuple[str, str], RouteEvidence]
    web_hits: tuple[RawWebHit, ...]
    web_pages: dict[str, RawExtractedPage]
    fixed_duration_unknown_place_ids: tuple[str, ...] = ()
    self_paced_place_ids: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    def build_request(self, *, max_model_calls: int = 6, max_tool_calls: int = 12,
                      deadline_seconds: float = 120.0,
                      recursion_limit: int | None = None) -> PlannerRequest:
        budget_kwargs: dict[str, Any] = {
            "max_model_calls": max_model_calls,
            "max_tool_calls": max_tool_calls,
            "research": ResearchBudget(
                max_place_queries=8,
                max_web_searches=6,
                max_web_extractions=4,
                max_route_queries=6,
                max_retries=0,
            ),
            "lifecycle": LifecycleConfig(
                overall_deadline_seconds=deadline_seconds,
                finalization_reserve_seconds=10.0,
            ),
        }
        if recursion_limit is not None:
            budget_kwargs["recursion_limit"] = recursion_limit
        return PlannerRequest(
            trip_id=self.brief.trip_id,
            actor_membership_id=f"eval-actor-{self.case_id.lower()}",
            goal=self.goal,
            requirements=self.requirements,
            public_requirements=self.requirements,
            budget=PlannerBudget(**budget_kwargs),
        )


def _geo_place(
    place_id: str,
    name: str,
    *,
    destination: str,
    category: str,
    address: str,
    street: str,
    city: str,
    state: str,
    state_code: str,
    country: str,
    country_code: str,
    lat: float,
    lon: float,
    tags: tuple[str, ...],
    opening_hours_text: str | None = None,
    opens_hour: float | None = None,
    closes_hour: float | None = None,
    price_per_person: float | None = None,
    is_meal_venue: bool = False,
    duration_type: str = "unknown",
) -> PlaceEvidence:
    return PlaceEvidence(
        place_id=place_id,
        name=name,
        destination=destination,
        category=category,
        address=address,
        tags=tags,
        duration_min=None,  # Never pre-supply visit durations in PA-05G.1
        duration_type=duration_type,
        price_per_person=price_per_person,
        opening_hours_text=opening_hours_text,
        opens_hour=opens_hour,
        closes_hour=closes_hour,
        is_meal_venue=is_meal_venue,
        latitude=lat,
        longitude=lon,
        city=city,
        street=street,
        state=state,
        state_code=state_code,
        country=country,
        country_code=country_code,
        result_type="poi",
        provenance=FactProvenance(
            source=FactSourceKind.GEOAPIFY_PLACES,
            source_ref=place_id,
            verified=True,
        ),
    )


def _route(origin: PlaceEvidence, dest: PlaceEvidence, duration_sec: int, distance_m: int) -> RouteEvidence:
    return RouteEvidence(
        route_evidence_id=f"frozen-route:{origin.place_id}->{dest.place_id}",
        origin_place_id=origin.place_id,
        destination_place_id=dest.place_id,
        origin_lat=origin.latitude or 0.0,
        origin_lon=origin.longitude or 0.0,
        destination_lat=dest.latitude or 0.0,
        destination_lon=dest.longitude or 0.0,
        direction_key=f"{origin.place_id}->{dest.place_id}:walk",
        mode=TransportMode.WALK,
        route_distance_m=float(distance_m),
        estimated_duration_sec=float(duration_sec),
        provider="frozen_geoapify_routing",
        retrieval_timestamp=datetime(2027, 1, 1, tzinfo=timezone.utc).isoformat(),
        walking_distance_m=float(distance_m),
        status=EvidenceStatus.SUPPORTED,
    )


class FrozenTripReader:
    def __init__(self, brief: TripPlanningBrief):
        self._brief = brief

    def read_trip_brief(self, *, trip_id: str, actor_membership_id: str) -> TripPlanningBrief:
        if trip_id != self._brief.trip_id:
            raise PermissionError("Unauthorized trip_id")
        return self._brief


class FrozenPlaceReader:
    def __init__(self, places: tuple[PlaceEvidence, ...]):
        self._places = places

    def search_places(self, *, destination: str, query: str = "", category: str | None = None,
                      tags: tuple[str, ...] = (), meal_only: bool = False, limit: int = 20):
        # Local place cache starts empty so exact lookup exercises GeoPlacesProvider cleanly.
        return ()

    def get_place_by_id(self, place_id: str) -> PlaceEvidence | None:
        return next((p for p in self._places if p.place_id == place_id), None)


class FrozenGeoPlacesProvider:
    provider_name = "frozen_geoapify"

    def __init__(self, places: tuple[PlaceEvidence, ...]):
        self._places = places
        self.calls: list[dict[str, Any]] = []

    def lookup_exact(self, *, entity_name: str, destination: str, limit: int = 5,
                     timeout_seconds: float = 12.0) -> tuple[PlaceEvidence, ...]:
        self.calls.append({"op": "lookup_exact", "entity_name": entity_name, "destination": destination})
        q = entity_name.casefold().strip()
        return tuple(p for p in self._places if q == p.name.casefold() or q in p.name.casefold())[:limit]

    async def alookup_exact(self, **kwargs) -> tuple[PlaceEvidence, ...]:
        return self.lookup_exact(**kwargs)

    def search_places(self, *, destination: str, categories=(), query: str | None = None,
                      latitude: float | None = None, longitude: float | None = None,
                      radius_m: int | None = None, limit: int = 10,
                      timeout_seconds: float = 12.0) -> tuple[PlaceEvidence, ...]:
        self.calls.append({"op": "search_places", "destination": destination, "query": query})
        q_tokens = {t for t in (query or "").casefold().split() if len(t) > 2}
        cat_tokens = {str(c).casefold() for c in categories}
        matched = []
        for p in self._places:
            hay = " ".join((p.name, p.category, *p.tags)).casefold()
            if not q_tokens and not cat_tokens:
                matched.append(p)
            elif any(tok in hay for tok in q_tokens) or any(c in hay for c in cat_tokens):
                matched.append(p)
        return tuple(matched[:limit])

    async def asearch_places(self, **kwargs) -> tuple[PlaceEvidence, ...]:
        return self.search_places(**kwargs)

    def get_place_details(self, *, destination: str, provider_place_id: str,
                          timeout_seconds: float = 12.0) -> PlaceEvidence | None:
        self.calls.append({"op": "get_place_details", "provider_place_id": provider_place_id})
        return next((p for p in self._places if p.place_id == provider_place_id), None)


class FrozenRoutingProvider:
    provider_name = "frozen_routing"

    def __init__(self, routes: dict[tuple[str, str], RouteEvidence]):
        self._routes = routes
        self.calls: list[dict[str, Any]] = []

    def get_route(self, *, origin_place_id: str, destination_place_id: str,
                  origin_lat: float, origin_lon: float,
                  destination_lat: float, destination_lon: float,
                  mode: TransportMode = TransportMode.WALK,
                  departure_time_iso: str | None = None,
                  timeout_seconds: float = 12.0) -> RouteEvidence:
        self.calls.append({"origin": origin_place_id, "destination": destination_place_id, "mode": mode.value})
        route = self._routes.get((origin_place_id, destination_place_id))
        if route is None:
            from app.agents.planner_agent.providers import ProviderUnavailableError
            raise ProviderUnavailableError(self.provider_name, "unavailable", "No frozen route for this pair.")
        return route

    async def aget_route(self, **kwargs) -> RouteEvidence:
        return self.get_route(**kwargs)


class FrozenWebSearchProvider:
    provider_name = "frozen_web_search"

    def __init__(self, hits: tuple[RawWebHit, ...]):
        self._hits = hits
        self.calls: list[str] = []

    def search(self, *, query: str, max_results: int = 5, **kwargs) -> tuple[RawWebHit, ...]:
        self.calls.append(query)
        q_tokens = {t for t in query.casefold().split() if len(t) > 2}
        scored = []
        for hit in self._hits:
            hay = f"{hit.title} {hit.snippet}".casefold()
            overlap = sum(1 for t in q_tokens if t in hay)
            if overlap >= 2:
                scored.append((overlap, hit))
        scored.sort(key=lambda row: row[0], reverse=True)
        return tuple(h for _, h in scored[:max_results])

    async def asearch(self, **kwargs) -> tuple[RawWebHit, ...]:
        return self.search(**kwargs)


class FrozenWebExtractProvider:
    provider_name = "frozen_web_extract"

    def __init__(self, pages: dict[str, RawExtractedPage]):
        self._pages = pages
        self.calls: list[str] = []

    def extract(self, *, url: str, query: str | None = None,
                timeout_seconds: float = 12.0, max_chars: int = 3000) -> RawExtractedPage | None:
        self.calls.append(url)
        return self._pages.get(url)

    async def aextract(self, **kwargs) -> RawExtractedPage | None:
        return self.extract(**kwargs)


def build_cases() -> dict[str, FrozenEvalCase]:
    """Return the three frozen PA-05G.1 evaluation cases (G01, G02, G03)."""
    # -----------------------------------------------------------------------
    # G01 — Chicago Cultural Visit (aligned with historical L01 brief)
    # -----------------------------------------------------------------------
    g01_places = (
        _geo_place(
            "geoapify:g01_art_institute", "Art Institute of Chicago",
            destination="Chicago, IL", category="museum",
            address="111 S Michigan Ave, Chicago, IL", street="111 S Michigan Ave",
            city="Chicago", state="Illinois", state_code="IL",
            country="United States", country_code="US",
            lat=41.8796, lon=-87.6237, tags=("museum", "art", "architecture", "culture"),
            opening_hours_text=None, opens_hour=None, closes_hour=None, price_per_person=None,
        ),
        _geo_place(
            "geoapify:g01_arch_center", "Chicago Architecture Center",
            destination="Chicago, IL", category="museum",
            address="111 E Wacker Dr, Chicago, IL", street="111 E Wacker Dr",
            city="Chicago", state="Illinois", state_code="IL",
            country="United States", country_code="US",
            lat=41.8877, lon=-87.6236, tags=("architecture", "museum", "design"),
            opening_hours_text="09:00-17:00", opens_hour=9.0, closes_hour=17.0, price_per_person=None,
        ),
        _geo_place(
            "geoapify:g01_millennium_park", "Millennium Park",
            destination="Chicago, IL", category="park",
            address="201 E Randolph St, Chicago, IL", street="201 E Randolph St",
            city="Chicago", state="Illinois", state_code="IL",
            country="United States", country_code="US",
            lat=41.8826, lon=-87.6226, tags=("park", "architecture", "sculpture", "outdoors"),
            opening_hours_text="06:00-23:00", opens_hour=6.0, closes_hour=23.0, price_per_person=0.0,
        ),
        _geo_place(
            "geoapify:g01_riverwalk", "Chicago Riverwalk",
            destination="Chicago, IL", category="promenade",
            address="450 E Riverwalk, Chicago, IL", street="450 E Riverwalk",
            city="Chicago", state="Illinois", state_code="IL",
            country="United States", country_code="US",
            lat=41.8881, lon=-87.6267, tags=("architecture", "walking", "scenic"),
            opening_hours_text="06:00-23:00", opens_hour=6.0, closes_hour=23.0, price_per_person=0.0,
        ),
    )
    g01_brief = TripPlanningBrief(
        trip_id="pa05g1-g01",
        trip_name="Chicago Cultural Visit",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=1,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="g01-budget", kind="budget_ceiling",
                params={"max_total_per_person": 180.0, "currency": "USD"},
                safe_summary="Keep total per-person cost within USD 180.",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "museums")),
        member_preferences=(AnonymousMemberPreference(member_slot="slot-0", interests=("architecture", "museums")),),
    )
    g01_reqs = (
        GoalRequirement(kind="activity", subject="Art Institute of Chicago"),
        GoalRequirement(kind="activity", subject="Chicago Architecture Center"),
    )
    g01 = FrozenEvalCase(
        case_id="G01",
        title="Chicago Cultural Visit",
        destination="Chicago, IL",
        brief=g01_brief,
        goal=(
            "Plan a two-day cultural trip in Chicago focused on architecture and museums "
            "within USD 180 per person. Include Art Institute of Chicago and Chicago Architecture Center."
        ),
        requirements=g01_reqs,
        places=g01_places,
        routes={
            (g01_places[0].place_id, g01_places[1].place_id): _route(g01_places[0], g01_places[1], 780, 1050),
            (g01_places[1].place_id, g01_places[0].place_id): _route(g01_places[1], g01_places[0], 780, 1050),
            (g01_places[0].place_id, g01_places[2].place_id): _route(g01_places[0], g01_places[2], 300, 400),
            (g01_places[1].place_id, g01_places[3].place_id): _route(g01_places[1], g01_places[3], 240, 320),
        },
        web_hits=(
            RawWebHit(
                title="Chicago Architecture Center Visitor Hours",
                url="https://frozen.example/chicago/cac-hours",
                snippet="Chicago Architecture Center daily 09:00-17:00 in Chicago.",
                source_provider="frozen_web_search",
            ),
        ),
        web_pages={
            "https://frozen.example/chicago/cac-hours": RawExtractedPage(
                url="https://frozen.example/chicago/cac-hours",
                title="Chicago Architecture Center Visitor Hours",
                content="Chicago Architecture Center, Chicago\nChicago Architecture Center daily 09:00-17:00\n",
                source_provider="frozen_web_extract",
            ),
        },
        self_paced_place_ids=("geoapify:g01_art_institute", "geoapify:g01_arch_center"),
        notes=("Reuses L01 brief (Chicago, 2 days, USD 180, architecture & museums); prices and Art Institute hours remain unknown.",),
    )

    # -----------------------------------------------------------------------
    # G02 — Lisbon Independent Generalization
    # -----------------------------------------------------------------------
    g02_places = (
        _geo_place(
            "geoapify:g02_tile_museum", "National Tile Museum",
            destination="Lisbon, Portugal", category="museum",
            address="Rua da Madre de Deus 4, Lisbon", street="Rua da Madre de Deus 4",
            city="Lisbon", state="Lisbon", state_code="11",
            country="Portugal", country_code="PT",
            lat=38.7248, lon=-9.1136, tags=("museum", "cultural heritage", "tiles", "architecture"),
            opening_hours_text=None, opens_hour=None, closes_hour=None, price_per_person=None,
        ),
        _geo_place(
            "geoapify:g02_lx_factory", "LX Factory",
            destination="Lisbon, Portugal", category="district",
            address="Rua Rodrigues de Faria 103, Lisbon", street="Rua Rodrigues de Faria 103",
            city="Lisbon", state="Lisbon", state_code="11",
            country="Portugal", country_code="PT",
            lat=38.7034, lon=-9.1788, tags=("local neighborhoods", "design", "coastal architecture", "creative"),
            opening_hours_text=None, opens_hour=None, closes_hour=None, price_per_person=None,
        ),
        _geo_place(
            "geoapify:g02_alfama_viewpoint", "Miradouro de Santa Luzia",
            destination="Lisbon, Portugal", category="viewpoint",
            address="Largo Santa Luzia, Lisbon", street="Largo Santa Luzia",
            city="Lisbon", state="Lisbon", state_code="11",
            country="Portugal", country_code="PT",
            lat=38.7117, lon=-9.1303, tags=("coastal architecture", "viewpoint", "local neighborhoods"),
            opening_hours_text="00:00-23:59", opens_hour=0.0, closes_hour=23.9, price_per_person=0.0,
        ),
    )
    g02_brief = TripPlanningBrief(
        trip_id="pa05g1-g02",
        trip_name="Lisbon Heritage and Design",
        destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12),
        end_date=date(2027, 6, 13),
        currency="EUR",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="g02-budget", kind="budget_ceiling",
                params={"max_total_per_person": 140.0, "currency": "EUR"},
                safe_summary="Keep total per-person cost within EUR 140.",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(
            interests=("cultural heritage", "coastal architecture", "local neighborhoods"),
        ),
        member_preferences=(
            AnonymousMemberPreference(member_slot="slot-0", interests=("cultural heritage", "coastal architecture")),
            AnonymousMemberPreference(member_slot="slot-1", interests=("local neighborhoods",)),
        ),
    )
    g02_reqs = (
        GoalRequirement(kind="activity", subject="National Tile Museum"),
        GoalRequirement(kind="activity", subject="LX Factory"),
    )
    g02 = FrozenEvalCase(
        case_id="G02",
        title="Lisbon Independent Generalization",
        destination="Lisbon, Portugal",
        brief=g02_brief,
        goal=(
            "Plan two relaxed days in Lisbon highlighting cultural heritage, coastal architecture, "
            "and local neighborhoods within EUR 140 per person. Include National Tile Museum and LX Factory."
        ),
        requirements=g02_reqs,
        places=g02_places,
        routes={
            (g02_places[0].place_id, g02_places[2].place_id): _route(g02_places[0], g02_places[2], 1500, 2100),
            (g02_places[2].place_id, g02_places[0].place_id): _route(g02_places[2], g02_places[0], 1500, 2100),
        },
        web_hits=(),
        web_pages={},
        self_paced_place_ids=("geoapify:g02_tile_museum", "geoapify:g02_lx_factory"),
        notes=("Independent non-Chicago city pairing a museum with an open-air creative district; no pre-supplied durations.",),
    )

    # -----------------------------------------------------------------------
    # G03 — Protected Commitment and Fixed Tour (Boston)
    # -----------------------------------------------------------------------
    g03_booking = ProtectedCommitment(
        item_id="booked:g03_harbor_lunch",
        day_date=date(2027, 7, 10),
        start_hour=12.0,
        duration_min=90,
        title="Booked Harbor Lunch",
        place="Long Wharf, Boston",
        protection="booked",
        price_per_person=35.0,
        price_source="verified",
        currency="USD",
    )
    g03_places = (
        _geo_place(
            "geoapify:g03_mfa_boston", "Museum of Fine Arts Boston",
            destination="Boston, MA", category="museum",
            address="465 Huntington Ave, Boston, MA", street="465 Huntington Ave",
            city="Boston", state="Massachusetts", state_code="MA",
            country="United States", country_code="US",
            lat=42.3394, lon=-71.0940, tags=("museum", "art", "culture"),
            opening_hours_text="10:00-17:00", opens_hour=10.0, closes_hour=17.0, price_per_person=None,
            duration_type="self_paced",
        ),
        _geo_place(
            "geoapify:g03_freedom_trail_tour", "Freedom Trail Guided Walking Tour",
            destination="Boston, MA", category="tour",
            address="139 Tremont St, Boston, MA", street="139 Tremont St",
            city="Boston", state="Massachusetts", state_code="MA",
            country="United States", country_code="US",
            lat=42.3554, lon=-71.0640, tags=("history", "guided_tour", "fixed_schedule"),
            opening_hours_text=None, opens_hour=None, closes_hour=None, price_per_person=None,
            duration_type="fixed",
        ),
    )
    g03_brief = TripPlanningBrief(
        trip_id="pa05g1-g03",
        trip_name="Boston Protected Commitment and Fixed Tour",
        destination="Boston, MA",
        start_date=date(2027, 7, 10),
        end_date=date(2027, 7, 10),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="g03-budget", kind="budget_ceiling",
                params={"max_total_per_person": 160.0, "currency": "USD"},
                safe_summary="Keep total per-person cost within USD 160.",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(interests=("art", "history")),
        member_preferences=(AnonymousMemberPreference(member_slot="slot-0", interests=("art", "history")),),
        protected_commitments=(g03_booking,),
    )
    g03_reqs = (
        GoalRequirement(kind="activity", subject="Museum of Fine Arts Boston"),
        GoalRequirement(kind="activity", subject="Freedom Trail Guided Walking Tour"),
    )
    g03 = FrozenEvalCase(
        case_id="G03",
        title="Protected Commitment and Fixed Tour",
        destination="Boston, MA",
        brief=g03_brief,
        goal=(
            "Plan one day in Boston around our already booked Harbor Lunch (12:00-13:30). "
            "Include a self-paced visit to Museum of Fine Arts Boston and the required "
            "Freedom Trail Guided Walking Tour (a fixed-schedule guided tour whose official duration is currently unknown)."
        ),
        requirements=g03_reqs,
        places=g03_places,
        routes={},
        web_hits=(),
        web_pages={},
        fixed_duration_unknown_place_ids=("geoapify:g03_freedom_trail_tour",),
        self_paced_place_ids=("geoapify:g03_mfa_boston",),
        notes=(
            "Tests distinction between self-paced visit (MFA Boston) and fixed-schedule guided tour "
            "with unknown official length (Freedom Trail Guided Walking Tour) while preserving Booked Harbor Lunch.",
        ),
    )

    return {"G01": g01, "G02": g02, "G03": g03}
