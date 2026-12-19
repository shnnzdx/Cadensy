"""Independent PA-05G.2 frozen destination pools (Chicago & Lisbon) and offline retriever.

All fixture facts are synthetic and clearly identified as synthetic.
Historical PA-05G.1 fixtures (pa05g1_cases.py) remain untouched.
Expected relevance labels live strictly in this eval module, never in production code.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Sequence

from app.agents.planner_agent import (
    FactProvenance,
    FactSourceKind,
    PlaceEvidence,
    RouteEvidence,
    TransportMode,
)
from app.agents.planner_agent.contracts import EvidenceStatus
from app.agents.planner_agent.optimization import _distance_km


def _synth_place(
    place_id: str,
    name: str,
    *,
    destination: str,
    city: str,
    country: str,
    country_code: str,
    category: str,
    lat: float,
    lon: float,
    tags: tuple[str, ...],
    address: str,
    opens_hour: float | None = None,
    closes_hour: float | None = None,
    price_per_person: float | None = None,
    duration_min: int | None = None,
    duration_type: str = "self_paced",
    is_meal_venue: bool = False,
    aliases: tuple[str, ...] = (),
    verified: bool = True,
) -> PlaceEvidence:
    return PlaceEvidence(
        place_id=place_id,
        name=name,
        destination=destination,
        category=category,
        address=address,
        latitude=lat,
        longitude=lon,
        price_per_person=price_per_person,
        duration_min=duration_min,
        opens_hour=opens_hour,
        closes_hour=closes_hour,
        opening_hours_text=(
            f"{int(opens_hour):02d}:00-{int(closes_hour):02d}:00"
            if opens_hour is not None and closes_hour is not None else None
        ),
        is_meal_venue=is_meal_venue,
        tags=tags,
        city=city,
        country=country,
        country_code=country_code,
        result_type="poi",
        aliases=aliases,
        duration_type=duration_type,
        provenance=FactProvenance(
            source=FactSourceKind.DETERMINISTIC_FIXTURE,
            source_ref=f"synthetic:pa05g2:{place_id}",
            verified=verified,
        ),
    )


def _synth_route(origin: PlaceEvidence, dest: PlaceEvidence, duration_sec: int, distance_m: int) -> RouteEvidence:
    return RouteEvidence(
        route_evidence_id=f"synth-route:{origin.place_id}->{dest.place_id}",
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
        provider="synthetic_pa05g2_routing",
        retrieval_timestamp=datetime(2027, 1, 1, tzinfo=timezone.utc).isoformat(),
        walking_distance_m=float(distance_m),
        status=EvidenceStatus.SUPPORTED,
    )


class FrozenDiscoveryRetriever:
    """Offline retriever exercising destination, query, category, coordinate, and radius_m semantics."""

    def __init__(self, places: tuple[PlaceEvidence, ...]):
        self._places = places
        self.calls: list[dict[str, Any]] = []

    def search_places(
        self,
        *,
        destination: str,
        categories: Sequence[str] = (),
        category: str | None = None,
        query: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 20,
    ) -> tuple[PlaceEvidence, ...]:
        self.calls.append({
            "destination": destination,
            "categories": tuple(categories),
            "category": category,
            "query": query,
            "latitude": latitude,
            "longitude": longitude,
            "radius_m": radius_m,
            "limit": limit,
        })
        dest_city = destination.split(",")[0].strip().casefold()
        cat_filters: set[str] = set()
        if category and category.strip():
            cat_filters.add(category.strip().casefold())
        for raw_cat in categories:
            c = str(raw_cat).strip().casefold()
            if not c:
                continue
            cat_filters.add(c)
            # Support Geoapify dotted taxonomy IDs against canonical fixture tags
            for part in c.split("."):
                if part:
                    cat_filters.add(part)
            if c.startswith("tourism.sights") or c.startswith("tourism.attraction"):
                cat_filters.update({"landmark", "architecture", "neighborhood", "tour", "viewpoint"})
            elif c.startswith("building.historic") or c == "heritage":
                cat_filters.update({"architecture", "landmark", "neighborhood", "history"})
            elif c == "commercial.marketplace":
                cat_filters.add("market")
            elif c.startswith("entertainment.culture"):
                cat_filters.update({"gallery", "museum", "art"})
        q_norm = query.strip().casefold() if query else None
        ref = None
        if latitude is not None and longitude is not None:
            ref = PlaceEvidence(
                place_id="__ref__", name="", destination=destination, category=None,
                address=None, latitude=latitude, longitude=longitude,
                price_per_person=None, duration_min=None, opens_hour=None,
                closes_hour=None, opening_hours_text=None, is_meal_venue=False,
            )

        matched: list[PlaceEvidence] = []
        for p in self._places:
            p_city = (p.city or p.destination.split(",")[0]).strip().casefold()
            if dest_city and p_city != dest_city:
                continue
            if cat_filters:
                p_terms = {t.casefold() for t in p.tags} | ({p.category.casefold()} if p.category else set())
                if not (p_terms & cat_filters):
                    continue
            if q_norm is not None:
                haystack = " ".join([p.name, p.category or "", *p.tags, *p.aliases]).casefold()
                if q_norm not in haystack:
                    continue
            if ref is not None and radius_m is not None:
                dist_km = _distance_km(ref, p)
                if dist_km is None or dist_km * 1000.0 > float(radius_m):
                    continue
            matched.append(p)
        return tuple(matched[:limit])


def build_chicago_pool() -> tuple[tuple[PlaceEvidence, ...], tuple[PlaceEvidence, ...], dict[tuple[str, str], RouteEvidence]]:
    """Return (required_anchors, raw_candidate_pool_15, sparse_routes) for Chicago."""
    kw = dict(destination="Chicago, IL", city="Chicago", country="United States", country_code="US")
    aic = _synth_place(
        "chi:art_institute", "Art Institute of Chicago", category="museum",
        lat=41.8796, lon=-87.6237, tags=("museum", "art", "architecture", "history"),
        address="111 S Michigan Ave, Chicago, IL",
        opens_hour=10.0, closes_hour=17.0, price_per_person=None, duration_type="self_paced", **kw,
    )
    cac = _synth_place(
        "chi:arch_center", "Chicago Architecture Center", category="museum",
        lat=41.8879, lon=-87.6236, tags=("architecture", "museum", "history"),
        address="111 E Wacker Dr, Chicago, IL",
        opens_hour=9.5, closes_hour=17.0, price_per_person=None, duration_type="self_paced", **kw,
    )
    anchors = (aic, cac)

    raw_pool = (
        aic,
        cac,
        # Duplicate alias of required anchor (within 100m)
        _synth_place(
            "chi:art_institute_alias", "The Art Institute of Chicago", category="museum",
            lat=41.8798, lon=-87.6235, tags=("museum", "art"),
            address="111 South Michigan Ave, Chicago, IL", aliases=("Art Institute of Chicago",), **kw,
        ),
        # Complementary photography + architecture near Loop
        _synth_place(
            "chi:millennium_park", "Millennium Park", category="park",
            lat=41.8826, lon=-87.6226, tags=("park", "photography", "architecture", "public_art"),
            address="201 E Randolph St, Chicago, IL",
            opens_hour=6.0, closes_hour=23.0, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        # Duplicate alias of Millennium Park (within 120m)
        _synth_place(
            "chi:millennium_park_dup", "Millennium Park", category="park",
            lat=41.8829, lon=-87.6224, tags=("park",),
            address="201 E Randolph St, Chicago, IL", **kw,
        ),
        # Complementary local food near Loop / West Loop
        _synth_place(
            "chi:fulton_market_food", "Fulton Market Local Food Hall", category="restaurant",
            lat=41.8867, lon=-87.6515, tags=("local food", "food", "neighborhoods", "market"),
            address="900 W Fulton Market, Chicago, IL",
            opens_hour=11.0, closes_hour=21.0, price_per_person=None, is_meal_venue=True,
            duration_type="self_paced", **kw,
        ),
        # Complementary photography + riverwalk near CAC
        _synth_place(
            "chi:chicago_riverwalk", "Chicago Riverwalk Promenade", category="viewpoint",
            lat=41.8884, lon=-87.6260, tags=("photography", "architecture", "waterfront", "neighborhoods"),
            address="Chicago Riverwalk, Chicago, IL",
            opens_hour=6.0, closes_hour=23.0, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        # Similar architecture landmark (tests R0 vs R1 diversity!)
        _synth_place(
            "chi:rookery_building", "The Rookery Building", category="architecture",
            lat=41.8789, lon=-87.6320, tags=("architecture", "history", "landmark"),
            address="209 S LaSalle St, Chicago, IL",
            opens_hour=9.0, closes_hour=17.0, price_per_person=None, duration_type="self_paced", **kw,
        ),
        # Another similar architecture landmark (near-duplicate descriptor set)
        _synth_place(
            "chi:marquette_building", "Marquette Building Lobby", category="architecture",
            lat=41.8799, lon=-87.6297, tags=("architecture", "history", "landmark"),
            address="140 S Dearborn St, Chicago, IL",
            opens_hour=9.0, closes_hour=17.0, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        # Local food neighborhood spot (Pilsen / River North)
        _synth_place(
            "chi:revival_food_hall", "Revival Food Hall", category="restaurant",
            lat=41.8797, lon=-87.6311, tags=("local food", "food", "cafe"),
            address="125 S Clark St, Chicago, IL",
            opens_hour=11.0, closes_hour=19.0, price_per_person=22.0, is_meal_venue=True,
            duration_type="self_paced", **kw,
        ),
        # Attractive museum distractor (for G21-C negative preference exclusion)
        _synth_place(
            "chi:mca_museum", "Museum of Contemporary Art Chicago", category="museum",
            lat=41.8972, lon=-87.6213, tags=("museum", "art", "architecture", "photography"),
            address="220 E Chicago Ave, Chicago, IL",
            opens_hour=10.0, closes_hour=17.0, price_per_person=18.0, duration_type="self_paced", **kw,
        ),
        # Fixed-duration tour with UNKNOWN duration (must remain unscheduled)
        _synth_place(
            "chi:river_cruise_fixed", "Chicago Architecture River Cruise", category="tour",
            lat=41.8888, lon=-87.6244, tags=("architecture", "photography", "tour"),
            address="465 N McClurg Ct, Chicago, IL",
            opens_hour=10.0, closes_hour=18.0, price_per_person=None,
            duration_min=None, duration_type="fixed", **kw,
        ),
        # Neighborhood photography spot (Lincoln Park, ~4.5 km north)
        _synth_place(
            "chi:lincoln_park_conservatory", "Lincoln Park Conservatory & Neighborhood", category="neighborhood",
            lat=41.9242, lon=-87.6352, tags=("photography", "neighborhoods", "park"),
            address="2391 N Stockton Dr, Chicago, IL",
            opens_hour=10.0, closes_hour=17.0, price_per_person=None, duration_type="self_paced", **kw,
        ),
        # Distant distractor (~14 km away, outside 8km radius)
        _synth_place(
            "chi:distant_botanic_outlet", "Far North Suburban Architecture Center", category="architecture",
            lat=42.0150, lon=-87.7100, tags=("architecture", "photography", "local food"),
            address="9900 Skokie Blvd, Chicago, IL",
            opens_hour=9.0, closes_hour=18.0, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        # Irrelevant shopping distractor (zero interest match for cultural/food users)
        _synth_place(
            "chi:generic_mall", "Loop Electronics & Outlet Mall", category="landmark",
            lat=41.8835, lon=-87.6275, tags=("shopping", "electronics"),
            address="108 N State St, Chicago, IL",
            opens_hour=10.0, closes_hour=20.0, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
    )

    routes = {
        (aic.place_id, raw_pool[3].place_id): _synth_route(aic, raw_pool[3], 360, 420),
        (raw_pool[3].place_id, aic.place_id): _synth_route(raw_pool[3], aic, 360, 420),
        (cac.place_id, raw_pool[6].place_id): _synth_route(cac, raw_pool[6], 300, 350),
        (raw_pool[6].place_id, cac.place_id): _synth_route(raw_pool[6], cac, 300, 350),
    }
    return anchors, raw_pool, routes


def build_lisbon_pool() -> tuple[tuple[PlaceEvidence, ...], dict[tuple[str, str], RouteEvidence]]:
    """Return (raw_candidate_pool_15, sparse_routes) for Lisbon (open-ended & counterfactuals)."""
    kw = dict(destination="Lisbon, Portugal", city="Lisbon", country="Portugal", country_code="PT")
    raw_pool = (
        _synth_place(
            "lis:alfama_lanes", "Alfama Historic Lanes & Viewpoints", category="neighborhood",
            lat=38.7117, lon=-9.1303, tags=("historical neighborhoods", "neighborhoods", "photography", "history"),
            address="Largo das Portas do Sol, Lisbon",
            opens_hour=None, closes_hour=None, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        # Duplicate alias of Alfama within 150m
        _synth_place(
            "lis:alfama_alias", "Alfama Historic Lanes & Viewpoints", category="neighborhood",
            lat=38.7120, lon=-9.1301, tags=("neighborhoods",),
            address="Alfama, Lisbon", **kw,
        ),
        _synth_place(
            "lis:timeout_market", "Time Out Market Lisboa", category="market",
            lat=38.7069, lon=-9.1459, tags=("local food", "food", "market"),
            address="Av. 24 de Julho 49, Lisbon",
            opens_hour=10.0, closes_hour=22.0, price_per_person=None, is_meal_venue=True,
            duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:miradouro_graca", "Miradouro da Graca", category="viewpoint",
            lat=38.7165, lon=-9.1316, tags=("photography", "viewpoint", "neighborhoods", "historical neighborhoods"),
            address="Calçada da Graça, Lisbon",
            opens_hour=None, closes_hour=None, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:miradouro_santa_luzia", "Miradouro de Santa Luzia", category="viewpoint",
            lat=38.7118, lon=-9.1305, tags=("photography", "viewpoint", "neighborhoods", "historical neighborhoods"),
            address="Largo Santa Luzia, Lisbon",
            opens_hour=None, closes_hour=None, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:carmo_convent", "Carmo Archaeological Convent", category="architecture",
            lat=38.7121, lon=-9.1403, tags=("architecture", "history", "art", "landmark"),
            address="Largo do Carmo, Lisbon",
            opens_hour=10.0, closes_hour=18.0, price_per_person=7.0, duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:tile_museum", "National Tile Museum", category="museum",
            lat=38.7248, lon=-9.1136, tags=("museum", "art", "history", "architecture"),
            address="Rua da Madre de Deus 4, Lisbon",
            opens_hour=10.0, closes_hour=18.0, price_per_person=None, duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:gulbenkian_museum", "Calouste Gulbenkian Museum", category="museum",
            lat=38.7372, lon=-9.1544, tags=("museum", "art", "architecture", "history"),
            address="Av. de Berna 45A, Lisbon",
            opens_hour=10.0, closes_hour=18.0, price_per_person=10.0, duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:principe_real_food", "Principe Real Petiscos & Pastry Walk", category="restaurant",
            lat=38.7163, lon=-9.1489, tags=("local food", "food", "neighborhoods", "photography"),
            address="Praca do Principe Real, Lisbon",
            opens_hour=11.0, closes_hour=21.0, price_per_person=20.0, is_meal_venue=True,
            duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:lx_factory", "LX Factory Creative Courtyard", category="neighborhood",
            lat=38.7036, lon=-9.1788, tags=("neighborhoods", "photography", "local food", "art"),
            address="Rua Rodrigues de Faria 103, Lisbon",
            opens_hour=10.0, closes_hour=21.0, price_per_person=None, duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:baixa_pombaline", "Baixa Pombaline Architecture Walk", category="architecture",
            lat=38.7105, lon=-9.1368, tags=("architecture", "history", "landmark"),
            address="Rua Augusta, Lisbon",
            opens_hour=None, closes_hour=None, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
        _synth_place(
            "lis:mouraria_tasca", "Mouraria Traditional Tasca Corner", category="restaurant",
            lat=38.7152, lon=-9.1342, tags=("local food", "food", "historical neighborhoods"),
            address="Rua da Mouraria, Lisbon",
            opens_hour=12.0, closes_hour=22.0, price_per_person=18.0, is_meal_venue=True,
            duration_type="self_paced", **kw,
        ),
        # Fixed-duration tram/guided tour with unknown duration
        _synth_place(
            "lis:guided_tile_workshop", "Fixed Guided Azulejo Heritage Tour", category="tour",
            lat=38.7130, lon=-9.1325, tags=("history", "art", "architecture", "tour"),
            address="Rua de Sao Tome, Lisbon",
            opens_hour=10.0, closes_hour=17.0, price_per_person=None,
            duration_min=None, duration_type="fixed", **kw,
        ),
        # Distant outlier (~16 km away)
        _synth_place(
            "lis:distant_beach_club", "Cascais Outer Coast Resort", category="viewpoint",
            lat=38.6979, lon=-9.4215, tags=("photography", "local food", "neighborhoods"),
            address="Cascais, Lisbon",
            opens_hour=9.0, closes_hour=20.0, price_per_person=None, duration_type="self_paced", **kw,
        ),
        # Irrelevant distractor
        _synth_place(
            "lis:airport_business_park", "Lisbon Logistics Business Park", category="landmark",
            lat=38.7650, lon=-9.1280, tags=("business", "conference"),
            address="Av. Berlim, Lisbon",
            opens_hour=9.0, closes_hour=18.0, price_per_person=0.0, duration_type="self_paced", **kw,
        ),
    )

    routes = {
        (raw_pool[0].place_id, raw_pool[3].place_id): _synth_route(raw_pool[0], raw_pool[3], 480, 620),
        (raw_pool[3].place_id, raw_pool[0].place_id): _synth_route(raw_pool[3], raw_pool[0], 480, 620),
        (raw_pool[5].place_id, raw_pool[2].place_id): _synth_route(raw_pool[5], raw_pool[2], 600, 780),
    }
    return raw_pool, routes


# Hidden evaluation-only ground truth relevance labels (never imported by production code).
EXPECTED_RELEVANT_IDS: dict[str, frozenset[str]] = {
    "G21-A": frozenset({
        "chi:millennium_park", "chi:fulton_market_food", "chi:chicago_riverwalk",
        "chi:revival_food_hall", "chi:rookery_building", "chi:marquette_building",
        "chi:lincoln_park_conservatory", "chi:mca_museum",
    }),
    "G21-B": frozenset({
        "lis:alfama_lanes", "lis:timeout_market", "lis:miradouro_graca",
        "lis:miradouro_santa_luzia", "lis:principe_real_food", "lis:lx_factory",
        "lis:mouraria_tasca",
    }),
}
