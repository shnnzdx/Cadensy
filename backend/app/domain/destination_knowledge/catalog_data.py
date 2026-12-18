"""Verifiable public Destination Knowledge catalog and ECB FX reference seed data.

All source URLs point to specific official tourism, municipal transit, or
central bank reference pages. Synthetic test fixtures live exclusively in
backend/tests/ and never enter this module.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, ROUND_HALF_UP

CATALOG_VERSION = "2026.12.v1"
SUPPORTED_CURRENCIES: tuple[str, ...] = ("USD", "CAD", "CNY", "EUR", "GBP", "JPY")

# European Central Bank (ECB) Euro foreign exchange reference rates, 2026-12-17.
# 1 EUR = x currency units.
ECB_FX_SOURCE_NAME = "European Central Bank (ECB) Euro foreign exchange reference rates"
ECB_FX_SOURCE_URL = (
    "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/"
    "euro_reference_exchange_rates/html/index.en.html"
)
ECB_FX_AS_OF_DATE = date(2026, 12, 17)
# Seeded reference window for offline/pre-launch public catalog reuse.
ECB_FX_EXPIRES_AT = datetime(2027, 6, 30, 23, 59, 59, tzinfo=timezone.utc)

ECB_EUR_BASE_RATES: dict[str, Decimal] = {
    "EUR": Decimal("1"),
    "USD": Decimal("1.0711"),
    "CAD": Decimal("1.5465"),
    "CNY": Decimal("7.1818"),
    "GBP": Decimal("0.83848"),
    "JPY": Decimal("172.65"),
}


def build_ecb_cross_rates() -> list[dict]:
    """Compute the full 6x6 cross-rate matrix from official ECB EUR reference rates."""
    rows: list[dict] = []
    for base in SUPPORTED_CURRENCIES:
        for quote in SUPPORTED_CURRENCIES:
            if base == quote:
                continue
            raw_rate = ECB_EUR_BASE_RATES[quote] / ECB_EUR_BASE_RATES[base]
            quantized = raw_rate.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP)
            rows.append(
                {
                    "base_currency": base,
                    "quote_currency": quote,
                    "rate": quantized,
                    "source_name": ECB_FX_SOURCE_NAME,
                    "source_url": ECB_FX_SOURCE_URL,
                    "as_of_date": ECB_FX_AS_OF_DATE,
                    "expires_at": ECB_FX_EXPIRES_AT,
                }
            )
    return rows


BUDGET_GUIDE_AS_OF_DATE = date(2026, 12, 17)
BUDGET_GUIDE_EXPIRES_AT = datetime(2027, 6, 30, 23, 59, 59, tzinfo=timezone.utc)

# Canonical city keys and aliases matched after place_service.normalize_destination.
CITY_KEY_ALIASES: dict[str, str] = {
    "tokyo": "tokyo",
    "tokyocity": "tokyo",
    "kyoto": "kyoto",
    "kyotocity": "kyoto",
    "paris": "paris",
    "london": "london",
    "greaterlondon": "london",
    "chicago": "chicago",
    "newyork": "new_york",
    "newyorkcity": "new_york",
    "nyc": "new_york",
    "manhattan": "new_york",
}


SEEDED_DESTINATIONS: tuple[dict, ...] = (
    {
        "destination_key": "tokyo",
        "canonical_name": "Tokyo",
        "country_code": "JP",
        "catalog_version": CATALOG_VERSION,
        "as_of_date": BUDGET_GUIDE_AS_OF_DATE,
        "expires_at": BUDGET_GUIDE_EXPIRES_AT,
        "experience_catalog": [
            {
                "experience_id": "tokyo.ramen_izakaya",
                "semantic_key": "tokyo_ramen_izakaya_culture",
                "title": "Ramen & Izakaya Alleys",
                "description": "Counter-seat ramen shops, yakitori lanes, and casual neighborhood dining.",
                "icon_key": "utensils",
                "parent_categories": ["food"],
                "source_refs": [
                    {
                        "label": "GO TOKYO — Food & Drink",
                        "url": "https://www.gotokyo.org/en/see-and-do/eating-and-drinking/index.html",
                    }
                ],
            },
            {
                "experience_id": "tokyo.shrines_gardens",
                "semantic_key": "tokyo_shrines_and_gardens",
                "title": "Shrines & Japanese Gardens",
                "description": "Quiet wooded shrines, Edo-period landscape gardens, and temple grounds.",
                "icon_key": "trees",
                "parent_categories": ["culture", "nature"],
                "source_refs": [
                    {
                        "label": "GO TOKYO — Shrines & Temples",
                        "url": "https://www.gotokyo.org/en/see-and-do/attractions/shrines-and-temples/index.html",
                    }
                ],
            },
            {
                "experience_id": "tokyo.anime_pop",
                "semantic_key": "tokyo_anime_manga_subculture",
                "title": "Anime, Manga & Arcades",
                "description": "Specialty manga shops, retro game arcades, and character districts.",
                "icon_key": "sparkles",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "GO TOKYO — Pop Culture",
                        "url": "https://www.gotokyo.org/en/see-and-do/pop-culture/index.html",
                    }
                ],
            },
            {
                "experience_id": "tokyo.neighborhood_strolls",
                "semantic_key": "tokyo_local_neighborhoods",
                "title": "Local Neighborhood Strolls",
                "description": "Backstreet coffee roasters, vintage boutiques, and shotengai shopping streets.",
                "icon_key": "footprints",
                "parent_categories": ["culture", "relaxed"],
                "source_refs": [
                    {
                        "label": "GO TOKYO — Destinations & Areas",
                        "url": "https://www.gotokyo.org/en/destinations/index.html",
                    }
                ],
            },
            {
                "experience_id": "tokyo.art_design",
                "semantic_key": "tokyo_contemporary_art_design",
                "title": "Contemporary Art & Design",
                "description": "Modern art museums, architectural landmarks, and craft galleries.",
                "icon_key": "landmark",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "GO TOKYO — Museums & Galleries",
                        "url": "https://www.gotokyo.org/en/see-and-do/attractions/museums-and-galleries/index.html",
                    }
                ],
            },
            {
                "experience_id": "tokyo.tea_sweets",
                "semantic_key": "tokyo_tea_and_wagashi",
                "title": "Tea Houses & Wagashi",
                "description": "Matcha tasting rooms, traditional confections, and kissaten cafes.",
                "icon_key": "coffee",
                "parent_categories": ["food", "relaxed"],
                "source_refs": [
                    {
                        "label": "GO TOKYO — Japanese Sweets & Tea",
                        "url": "https://www.gotokyo.org/en/story/guide/japanese-sweets/index.html",
                    }
                ],
            },
        ],
        "budget_guide": {
            "currency": "JPY",
            "daily_per_person": {"total_min": 7500, "total_max": 18500},
            "food_drinks": {"min": 4500, "max": 11000},
            "activities_admission": {"min": 1800, "max": 5500},
            "local_transport": {"min": 1200, "max": 2000},
            "provenance": {
                "sources": [
                    {
                        "label": "Tokyo Metro — 24-Hour Ticket & Fares",
                        "url": "https://www.tokyometro.jp/en/ticket/1day/index.html",
                    },
                    {
                        "label": "Tokyo National Museum — Admission Fees",
                        "url": "https://www.tnm.jp/modules/r_free_page/index.php?id=113&lang=en",
                    },
                    {
                        "label": "GO TOKYO — Practical Visitor Information",
                        "url": "https://www.gotokyo.org/en/plan/index.html",
                    },
                ],
                "as_of_date": BUDGET_GUIDE_AS_OF_DATE.isoformat(),
                "expires_at": BUDGET_GUIDE_EXPIRES_AT.isoformat(),
                "assumptions": (
                    "Approximate daily local spend per person covering casual-to-midrange meals, "
                    "1-2 paid admissions, and metro/JR local transit. Excludes flights, lodging, "
                    "intercity Shinkansen, and personal shopping."
                ),
            },
        },
    },
    {
        "destination_key": "kyoto",
        "canonical_name": "Kyoto",
        "country_code": "JP",
        "catalog_version": CATALOG_VERSION,
        "as_of_date": BUDGET_GUIDE_AS_OF_DATE,
        "expires_at": BUDGET_GUIDE_EXPIRES_AT,
        "experience_catalog": [
            {
                "experience_id": "kyoto.temples_zen",
                "semantic_key": "kyoto_temples_zen_gardens",
                "title": "Historic Temples & Zen Gardens",
                "description": "UNESCO temple complexes, dry-landscape rock gardens, and morning visits.",
                "icon_key": "landmark",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Kyoto City Official Travel Guide — Temples & Shrines",
                        "url": "https://kyoto.travel/en/see-and-do/temples-and-shrines.html",
                    }
                ],
            },
            {
                "experience_id": "kyoto.tea_ceremony",
                "semantic_key": "kyoto_uji_tea_culture",
                "title": "Matcha & Tea Ceremony",
                "description": "Traditional tea rooms, Uji matcha tastings, and seasonal wagashi pairings.",
                "icon_key": "coffee",
                "parent_categories": ["food", "culture"],
                "source_refs": [
                    {
                        "label": "Kyoto City Official Travel Guide — Tea Culture",
                        "url": "https://kyoto.travel/en/see-and-do/traditional-culture.html",
                    }
                ],
            },
            {
                "experience_id": "kyoto.historic_lanes",
                "semantic_key": "kyoto_machiya_and_gion_walks",
                "title": "Machiya Lanes & Evening Walks",
                "description": "Preserved wooden townhouse streets, riverside promenades, and quiet alleys.",
                "icon_key": "footprints",
                "parent_categories": ["culture", "relaxed"],
                "source_refs": [
                    {
                        "label": "Kyoto City Official Travel Guide — Areas",
                        "url": "https://kyoto.travel/en/destinations/index.html",
                    }
                ],
            },
            {
                "experience_id": "kyoto.markets_cuisine",
                "semantic_key": "kyoto_obanzai_and_markets",
                "title": "Food Markets & Obanzai Dining",
                "description": "Local market stalls, tofu specialties, and seasonal Kyoto home-style dishes.",
                "icon_key": "utensils",
                "parent_categories": ["food"],
                "source_refs": [
                    {
                        "label": "Kyoto City Official Travel Guide — Dining",
                        "url": "https://kyoto.travel/en/eat-and-drink/index.html",
                    }
                ],
            },
            {
                "experience_id": "kyoto.bamboo_trails",
                "semantic_key": "kyoto_arashiyama_nature_trails",
                "title": "Bamboo Groves & Riverside Trails",
                "description": "Arashiyama paths, hillside shrine trails, and wooded canal walks.",
                "icon_key": "trees",
                "parent_categories": ["nature"],
                "source_refs": [
                    {
                        "label": "Kyoto City Official Travel Guide — Nature",
                        "url": "https://kyoto.travel/en/see-and-do/nature.html",
                    }
                ],
            },
            {
                "experience_id": "kyoto.crafts_pottery",
                "semantic_key": "kyoto_traditional_crafts",
                "title": "Ceramics & Artisan Crafts",
                "description": "Kiyomizu-yaki pottery studios, textile workshops, and craft galleries.",
                "icon_key": "palette",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Kyoto Museum of Crafts and Design",
                        "url": "https://kmtc.jp/en/",
                    }
                ],
            },
        ],
        "budget_guide": {
            "currency": "JPY",
            "daily_per_person": {"total_min": 6800, "total_max": 17000},
            "food_drinks": {"min": 4000, "max": 10000},
            "activities_admission": {"min": 1700, "max": 5200},
            "local_transport": {"min": 1100, "max": 1800},
            "provenance": {
                "sources": [
                    {
                        "label": "Kyoto Municipal Transportation Bureau — Subway & Bus 1-Day Pass",
                        "url": "https://www2.city.kyoto.lg.jp/kotsu/webguide/en/ticket/regular_1day_card_comm.html",
                    },
                    {
                        "label": "Kyoto City Official Travel Guide — Plan Your Trip",
                        "url": "https://kyoto.travel/en/info/index.html",
                    },
                ],
                "as_of_date": BUDGET_GUIDE_AS_OF_DATE.isoformat(),
                "expires_at": BUDGET_GUIDE_EXPIRES_AT.isoformat(),
                "assumptions": (
                    "Approximate daily local spend per person covering casual-to-midrange meals, "
                    "2-3 temple/garden admissions, and subway/bus day transit. Excludes flights, "
                    "lodging, Shinkansen, and personal shopping."
                ),
            },
        },
    },
    {
        "destination_key": "paris",
        "canonical_name": "Paris",
        "country_code": "FR",
        "catalog_version": CATALOG_VERSION,
        "as_of_date": BUDGET_GUIDE_AS_OF_DATE,
        "expires_at": BUDGET_GUIDE_EXPIRES_AT,
        "experience_catalog": [
            {
                "experience_id": "paris.art_museums",
                "semantic_key": "paris_art_museums_galleries",
                "title": "World-Class Art Museums",
                "description": "Impressionist collections, sculpture galleries, and historic palaces.",
                "icon_key": "landmark",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Paris je t'aime — Museums & Monuments",
                        "url": "https://parisjetaime.com/eng/culture/museums-and-monuments",
                    }
                ],
            },
            {
                "experience_id": "paris.boulangeries_bistros",
                "semantic_key": "paris_boulangeries_and_bistros",
                "title": "Boulangeries & Neighborhood Bistros",
                "description": "Morning pastries, open-air food markets, and classic French bistro meals.",
                "icon_key": "utensils",
                "parent_categories": ["food"],
                "source_refs": [
                    {
                        "label": "Paris je t'aime — Gastronomy",
                        "url": "https://parisjetaime.com/eng/dining",
                    }
                ],
            },
            {
                "experience_id": "paris.seine_gardens",
                "semantic_key": "paris_seine_and_formal_gardens",
                "title": "Seine Walks & Formal Gardens",
                "description": "Riverbank bookstalls, Luxembourg-style parks, and shaded promenades.",
                "icon_key": "trees",
                "parent_categories": ["nature", "relaxed"],
                "source_refs": [
                    {
                        "label": "Paris je t'aime — Parks & Gardens",
                        "url": "https://parisjetaime.com/eng/discover-paris/walks-and-gardens",
                    }
                ],
            },
            {
                "experience_id": "paris.cafe_terraces",
                "semantic_key": "paris_cafe_terrace_culture",
                "title": "Cafe Terraces & Slow Afternoons",
                "description": "Sidewalk espresso breaks, people-watching, and unhurried neighborhood squares.",
                "icon_key": "coffee",
                "parent_categories": ["food", "relaxed"],
                "source_refs": [
                    {
                        "label": "Paris je t'aime — Cafes & Tea Rooms",
                        "url": "https://parisjetaime.com/eng/dining/cafes-and-tea-rooms",
                    }
                ],
            },
            {
                "experience_id": "paris.historic_quarters",
                "semantic_key": "paris_historic_arrondissements",
                "title": "Historic Quarters & Covered Passages",
                "description": "Cobblestone alleys, 19th-century glass arcades, and independent bookshops.",
                "icon_key": "footprints",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Paris je t'aime — Districts of Paris",
                        "url": "https://parisjetaime.com/eng/discover-paris/districts-of-paris",
                    }
                ],
            },
            {
                "experience_id": "paris.music_evening",
                "semantic_key": "paris_jazz_and_evening_culture",
                "title": "Jazz Cellars & Evening Culture",
                "description": "Intimate live jazz venues, twilight viewpoints, and late-night wine bars.",
                "icon_key": "music",
                "parent_categories": ["culture", "active"],
                "source_refs": [
                    {
                        "label": "Paris je t'aime — Going Out & Nightlife",
                        "url": "https://parisjetaime.com/eng/going-out",
                    }
                ],
            },
        ],
        "budget_guide": {
            "currency": "EUR",
            "daily_per_person": {"total_min": 65, "total_max": 155},
            "food_drinks": {"min": 35, "max": 85},
            "activities_admission": {"min": 20, "max": 55},
            "local_transport": {"min": 10, "max": 15},
            "provenance": {
                "sources": [
                    {
                        "label": "Ile-de-France Mobilites — Metro/Train-RER Ticket Fares",
                        "url": "https://www.iledefrance-mobilites.fr/en/tickets-fares",
                    },
                    {
                        "label": "Musee du Louvre — Hours & Admission",
                        "url": "https://www.louvre.fr/en/visit/hours-admission",
                    },
                    {
                        "label": "Paris je t'aime — Practical Information",
                        "url": "https://parisjetaime.com/eng/practical-paris",
                    },
                ],
                "as_of_date": BUDGET_GUIDE_AS_OF_DATE.isoformat(),
                "expires_at": BUDGET_GUIDE_EXPIRES_AT.isoformat(),
                "assumptions": (
                    "Approximate daily local spend per person covering bakery breakfast, bistro/casual "
                    "meals, 1-2 museum/monument entries, and inner-Paris metro/bus rides. Excludes "
                    "flights, lodging, airport transfers, and personal shopping."
                ),
            },
        },
    },
    {
        "destination_key": "london",
        "canonical_name": "London",
        "country_code": "GB",
        "catalog_version": CATALOG_VERSION,
        "as_of_date": BUDGET_GUIDE_AS_OF_DATE,
        "expires_at": BUDGET_GUIDE_EXPIRES_AT,
        "experience_catalog": [
            {
                "experience_id": "london.national_museums",
                "semantic_key": "london_museums_and_galleries",
                "title": "Museums & Art Galleries",
                "description": "Free national collections, modern art spaces, and special exhibitions.",
                "icon_key": "landmark",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Visit London — Museums",
                        "url": "https://www.visitlondon.com/things-to-do/sightseeing/london-attraction/museum",
                    }
                ],
            },
            {
                "experience_id": "london.food_markets_pubs",
                "semantic_key": "london_food_markets_and_pubs",
                "title": "Food Markets & Historic Pubs",
                "description": "Artisan street-food halls, global neighborhood dining, and classic pubs.",
                "icon_key": "utensils",
                "parent_categories": ["food"],
                "source_refs": [
                    {
                        "label": "Visit London — Food Markets",
                        "url": "https://www.visitlondon.com/things-to-do/food-and-drink/food-market",
                    }
                ],
            },
            {
                "experience_id": "london.royal_parks",
                "semantic_key": "london_royal_parks_and_canals",
                "title": "Royal Parks & Canal Walks",
                "description": "Expansive green spaces, Regent's Canal towpaths, and Thames viewpoints.",
                "icon_key": "trees",
                "parent_categories": ["nature", "relaxed"],
                "source_refs": [
                    {
                        "label": "The Royal Parks — Parks & Visitor Info",
                        "url": "https://www.royalparks.org.uk/visit/parks",
                    }
                ],
            },
            {
                "experience_id": "london.west_end_theatre",
                "semantic_key": "london_theatre_and_live_stage",
                "title": "West End Theatre & Live Stage",
                "description": "Plays, musicals, fringe stages, and historic riverside performances.",
                "icon_key": "music",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Visit London — Theatre",
                        "url": "https://www.visitlondon.com/things-to-do/whats-on/theatre",
                    }
                ],
            },
            {
                "experience_id": "london.neighborhood_villages",
                "semantic_key": "london_neighborhood_villages",
                "title": "Neighborhood Villages & Markets",
                "description": "Independent bookshops, weekend vintage markets, and distinct local high streets.",
                "icon_key": "footprints",
                "parent_categories": ["culture", "relaxed"],
                "source_refs": [
                    {
                        "label": "Visit London — London Areas",
                        "url": "https://www.visitlondon.com/discover-london/london-areas",
                    }
                ],
            },
            {
                "experience_id": "london.afternoon_tea",
                "semantic_key": "london_cafes_and_afternoon_tea",
                "title": "Specialty Coffee & Tea Rooms",
                "description": "Independent roasteries, bakery counters, and classic afternoon tea.",
                "icon_key": "coffee",
                "parent_categories": ["food", "relaxed"],
                "source_refs": [
                    {
                        "label": "Visit London — Afternoon Tea",
                        "url": "https://www.visitlondon.com/things-to-do/food-and-drink/afternoon-tea",
                    }
                ],
            },
        ],
        "budget_guide": {
            "currency": "GBP",
            "daily_per_person": {"total_min": 55, "total_max": 145},
            "food_drinks": {"min": 32, "max": 80},
            "activities_admission": {"min": 14, "max": 52},
            "local_transport": {"min": 9, "max": 13},
            "provenance": {
                "sources": [
                    {
                        "label": "Transport for London (TfL) — Pay As You Go Daily Caps",
                        "url": "https://tfl.gov.uk/fares/find-fares/tube-and-rail-fares/caps-and-travelcard-prices",
                    },
                    {
                        "label": "Visit London — Free & Paid Attractions",
                        "url": "https://www.visitlondon.com/things-to-do/sightseeing/london-attraction",
                    },
                ],
                "as_of_date": BUDGET_GUIDE_AS_OF_DATE.isoformat(),
                "expires_at": BUDGET_GUIDE_EXPIRES_AT.isoformat(),
                "assumptions": (
                    "Approximate daily local spend per person covering market/pub/casual meals, "
                    "mix of free museums and paid attractions/exhibitions, and Zone 1-2 TfL daily "
                    "contactless cap. Excludes flights, lodging, and personal shopping."
                ),
            },
        },
    },
    {
        "destination_key": "chicago",
        "canonical_name": "Chicago",
        "country_code": "US",
        "catalog_version": CATALOG_VERSION,
        "as_of_date": BUDGET_GUIDE_AS_OF_DATE,
        "expires_at": BUDGET_GUIDE_EXPIRES_AT,
        "experience_catalog": [
            {
                "experience_id": "chicago.architecture_river",
                "semantic_key": "chicago_architecture_and_riverwalk",
                "title": "Architecture & Riverwalk",
                "description": "Skyscraper history, architectural river cruises, and downtown bridges.",
                "icon_key": "landmark",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Choose Chicago — Architecture",
                        "url": "https://www.choosechicago.com/things-to-do/architecture-and-tours/",
                    }
                ],
            },
            {
                "experience_id": "chicago.neighborhood_dining",
                "semantic_key": "chicago_neighborhood_food_scene",
                "title": "Neighborhood Eats & Classic Pizza",
                "description": "Deep-dish & tavern-style pizza, West Loop dining, and global neighborhood spots.",
                "icon_key": "utensils",
                "parent_categories": ["food"],
                "source_refs": [
                    {
                        "label": "Choose Chicago — Food & Drink",
                        "url": "https://www.choosechicago.com/things-to-do/food-and-drink/",
                    }
                ],
            },
            {
                "experience_id": "chicago.lakefront_parks",
                "semantic_key": "chicago_lakefront_trail_and_parks",
                "title": "Lakefront Trail & City Parks",
                "description": "Lake Michigan shoreline paths, Millennium Park, and urban gardens.",
                "icon_key": "trees",
                "parent_categories": ["nature", "active"],
                "source_refs": [
                    {
                        "label": "Choose Chicago — Parks & Outdoors",
                        "url": "https://www.choosechicago.com/things-to-do/parks-and-outdoors/",
                    }
                ],
            },
            {
                "experience_id": "chicago.museums_campus",
                "semantic_key": "chicago_art_and_science_museums",
                "title": "Art & Science Museums",
                "description": "Major art galleries, natural history collections, and lakefront museum campus.",
                "icon_key": "palette",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "Choose Chicago — Museums",
                        "url": "https://www.choosechicago.com/things-to-do/museums/",
                    }
                ],
            },
            {
                "experience_id": "chicago.blues_comedy",
                "semantic_key": "chicago_blues_jazz_and_comedy",
                "title": "Live Blues, Jazz & Comedy",
                "description": "Historic blues clubs, jazz rooms, and improv comedy stages.",
                "icon_key": "music",
                "parent_categories": ["culture", "active"],
                "source_refs": [
                    {
                        "label": "Choose Chicago — Music & Nightlife",
                        "url": "https://www.choosechicago.com/things-to-do/nightlife/",
                    }
                ],
            },
            {
                "experience_id": "chicago.coffee_neighborhoods",
                "semantic_key": "chicago_local_neighborhood_walks",
                "title": "Neighborhood Cafes & Strolls",
                "description": "Tree-lined residential districts, indie coffee roasters, and record shops.",
                "icon_key": "coffee",
                "parent_categories": ["relaxed", "food"],
                "source_refs": [
                    {
                        "label": "Choose Chicago — Neighborhoods",
                        "url": "https://www.choosechicago.com/neighborhoods/",
                    }
                ],
            },
        ],
        "budget_guide": {
            "currency": "USD",
            "daily_per_person": {"total_min": 70, "total_max": 175},
            "food_drinks": {"min": 42, "max": 100},
            "activities_admission": {"min": 23, "max": 65},
            "local_transport": {"min": 5, "max": 10},
            "provenance": {
                "sources": [
                    {
                        "label": "CTA — Fares & 1-Day Pass",
                        "url": "https://www.transitchicago.com/fares/",
                    },
                    {
                        "label": "Art Institute of Chicago — Visit & Tickets",
                        "url": "https://www.artic.edu/visit",
                    },
                    {
                        "label": "Choose Chicago — Plan Your Trip",
                        "url": "https://www.choosechicago.com/plan-your-trip/",
                    },
                ],
                "as_of_date": BUDGET_GUIDE_AS_OF_DATE.isoformat(),
                "expires_at": BUDGET_GUIDE_EXPIRES_AT.isoformat(),
                "assumptions": (
                    "Approximate daily local spend per person covering casual-to-midrange meals "
                    "(before/with typical tax & tip), 1-2 paid museum or tour admissions, and CTA "
                    "day pass transit. Excludes flights, lodging, rideshares, and personal shopping."
                ),
            },
        },
    },
    {
        "destination_key": "new_york",
        "canonical_name": "New York City",
        "country_code": "US",
        "catalog_version": CATALOG_VERSION,
        "as_of_date": BUDGET_GUIDE_AS_OF_DATE,
        "expires_at": BUDGET_GUIDE_EXPIRES_AT,
        "experience_catalog": [
            {
                "experience_id": "new_york.museums_galleries",
                "semantic_key": "nyc_art_museums_and_galleries",
                "title": "Museums & Art Galleries",
                "description": "Encyclopedic art collections, contemporary galleries, and cultural institutions.",
                "icon_key": "landmark",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "NYC Tourism — Museums & Galleries",
                        "url": "https://www.nyctourism.com/things-to-do/museums-galleries/",
                    }
                ],
            },
            {
                "experience_id": "new_york.global_eats",
                "semantic_key": "nyc_global_neighborhood_food",
                "title": "Global Neighborhood Dining",
                "description": "Classic delis, slice shops, food halls, and diverse borough cuisines.",
                "icon_key": "utensils",
                "parent_categories": ["food"],
                "source_refs": [
                    {
                        "label": "NYC Tourism — Dining",
                        "url": "https://www.nyctourism.com/dining/",
                    }
                ],
            },
            {
                "experience_id": "new_york.parks_waterfronts",
                "semantic_key": "nyc_parks_and_waterfront_walks",
                "title": "Parks, Bridges & Waterfronts",
                "description": "Central Park loops, elevated greenways, and iconic bridge walks.",
                "icon_key": "trees",
                "parent_categories": ["nature", "active"],
                "source_refs": [
                    {
                        "label": "NYC Parks — Parks & Trails",
                        "url": "https://www.nycgovparks.org/parks",
                    }
                ],
            },
            {
                "experience_id": "new_york.broadway_live",
                "semantic_key": "nyc_broadway_and_live_music",
                "title": "Broadway, Jazz & Live Shows",
                "description": "Stage productions, Greenwich Village jazz clubs, and comedy cellars.",
                "icon_key": "music",
                "parent_categories": ["culture"],
                "source_refs": [
                    {
                        "label": "NYC Tourism — Broadway & Performing Arts",
                        "url": "https://www.nyctourism.com/broadway/",
                    }
                ],
            },
            {
                "experience_id": "new_york.borough_strolls",
                "semantic_key": "nyc_neighborhood_exploration",
                "title": "Neighborhood & Borough Strolls",
                "description": "Brownstone streets, independent bookstores, and lively local plazas.",
                "icon_key": "footprints",
                "parent_categories": ["culture", "relaxed"],
                "source_refs": [
                    {
                        "label": "NYC Tourism — Five Boroughs",
                        "url": "https://www.nyctourism.com/boroughs-neighborhoods/",
                    }
                ],
            },
            {
                "experience_id": "new_york.coffee_bakeries",
                "semantic_key": "nyc_cafes_and_bakeries",
                "title": "Bakeries & Specialty Coffee",
                "description": "Bagel counters, neighborhood patisseries, and third-wave coffee bars.",
                "icon_key": "coffee",
                "parent_categories": ["food", "relaxed"],
                "source_refs": [
                    {
                        "label": "NYC Tourism — Coffee & Bakeries",
                        "url": "https://www.nyctourism.com/dining/coffee-tea/",
                    }
                ],
            },
        ],
        "budget_guide": {
            "currency": "USD",
            "daily_per_person": {"total_min": 85, "total_max": 210},
            "food_drinks": {"min": 50, "max": 120},
            "activities_admission": {"min": 25, "max": 75},
            "local_transport": {"min": 10, "max": 15},
            "provenance": {
                "sources": [
                    {
                        "label": "MTA — Subway & Bus Fares and OMNY Cap",
                        "url": "https://new.mta.info/fares",
                    },
                    {
                        "label": "The Metropolitan Museum of Art — Tickets & Admission",
                        "url": "https://www.metmuseum.org/plan-your-visit",
                    },
                    {
                        "label": "NYC Tourism — Visitor Information",
                        "url": "https://www.nyctourism.com/plan-your-trip/",
                    },
                ],
                "as_of_date": BUDGET_GUIDE_AS_OF_DATE.isoformat(),
                "expires_at": BUDGET_GUIDE_EXPIRES_AT.isoformat(),
                "assumptions": (
                    "Approximate daily local spend per person covering casual-to-midrange meals "
                    "(with typical NYC tax & tip), 1-2 museum/observation admissions, and MTA "
                    "subway/bus rides. Excludes flights, lodging, Broadway tickets, and shopping."
                ),
            },
        },
    },
)
