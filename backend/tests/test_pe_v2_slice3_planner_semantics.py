"""Preference Experience V2 — Slice 3 (PE-11) Planner experience semantics suite.

Verifies deterministic, zero-paid-call integration of structured
``interest_selections`` into Planner projection, candidate search/retrieval,
strict tiered matching, honest coverage classification, optimization, and
continuity/privacy boundaries.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    FactProvenance,
    FactSourceKind,
    InMemoryPlaceEvidenceReader,
    InterestMatchClassification,
    PlaceEvidence,
    ProtectedDataRegistry,
    SecurityBoundaryError,
    TripPlanningBrief,
    build_candidate_search_hints,
    evaluate_selection_match,
    sanitize_and_guard_outbound_query,
    search_candidates_for_brief,
)
from app.agents.planner_agent import capabilities as planner_caps
from app.agents.planner_agent import group_intelligence as gi
from app.agents.planner_agent.evidence import EvidenceStore
from app.agents.planner_agent.optimization import OptimizationProblem, optimize_itinerary
from app.api import main as api
from app.db import session as db_session
from app.db.models import (
    Plan,
    PlanItem,
    Trip,
    TripMembership,
    User,
)
from app.domain import auth
from app.domain.destination_knowledge import seed_destination_knowledge, seed_fx_rates


def _place(
    place_id: str,
    name: str,
    *,
    destination: str = "Tokyo",
    category: str | None = "landmark",
    tags: tuple[str, ...] = (),
    is_meal: bool = False,
    price: float = 20.0,
    duration_min: int = 90,
    verified: bool = True,
) -> PlaceEvidence:
    return PlaceEvidence(
        place_id=place_id,
        name=name,
        destination=destination,
        category=category,
        address=f"1-1 {destination}",
        latitude=35.68,
        longitude=139.76,
        price_per_person=price,
        duration_min=duration_min,
        opens_hour=9.0,
        closes_hour=20.0,
        opening_hours_text="09:00-20:00",
        is_meal_venue=is_meal,
        tags=tags,
        dietary_tags=(),
        provenance=FactProvenance(
            source=FactSourceKind.DETERMINISTIC_FIXTURE,
            source_ref=f"fixture:{place_id}",
            verified=verified,
        ),
    )


def _brief(
    members: tuple[AnonymousMemberPreference, ...],
    *,
    destination: str = "Tokyo",
    currency: str = "JPY",
    participant_count: int | None = None,
) -> TripPlanningBrief:
    return TripPlanningBrief(
        trip_id="trip-pe11",
        trip_name="Tokyo Trip",
        destination=destination,
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 11),
        currency=currency,
        participant_count=participant_count if participant_count is not None else len(members),
        member_preferences=members,
    )


@pytest.fixture
def client(db: Session):
    def override_session():
        yield db

    api.app.dependency_overrides[db_session.get_session] = override_session
    try:
        with TestClient(api.app) as test_client:
            yield test_client
    finally:
        api.app.dependency_overrides.clear()


def _headers_for(client: TestClient, db: Session, membership: TripMembership) -> dict[str, str]:
    user = db.get(User, membership.user_id)
    assert user is not None
    user.password_hash = auth.hash_password("correct-horse")
    db.flush()
    login = client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "correct-horse"},
    )
    assert login.status_code == 200, login.text
    return {
        "Authorization": f"Bearer {login.json()['token']}",
        "X-Trip-Id": membership.trip_id,
    }


def _make_tokyo_trip(db: Session, *, currency: str = "JPY"):
    seed_destination_knowledge(db)
    seed_fx_rates(db)
    organizer_user = User(name="Organizer", email="pe11-org@example.com")
    guest_user = User(name="MemberTwo", email="pe11-mem@example.com")
    db.add_all([organizer_user, guest_user])
    db.flush()

    trip = Trip(
        name="PE-11 Tokyo Test",
        destination="Tokyo",
        currency=currency,
        preferred_start_date=date(2026, 10, 10),
        preferred_end_date=date(2026, 10, 12),
        expected_group_size=2,
        created_by_user_id=organizer_user.id,
    )
    db.add(trip)
    db.flush()

    m1 = TripMembership(
        trip_id=trip.id,
        user_id=organizer_user.id,
        role="organizer",
        join_method="creator",
        status="joined",
    )
    m2 = TripMembership(
        trip_id=trip.id,
        user_id=guest_user.id,
        role="participant",
        join_method="invite_account",
        status="joined",
    )
    db.add_all([m1, m2])
    db.flush()
    return trip, m1, m2


# ---------------------------------------------------------------------------
# 1. Core PE-11 Invariant: Tea Culture vs Ordinary Museum
# ---------------------------------------------------------------------------


def test_tea_culture_verified_tea_house_vs_ordinary_museum_broad_recall_only():
    tea_sel = {
        "kind": "destination_experience",
        "experience_id": "kyoto.tea_ceremony",
        "semantic_key": "kyoto_uji_tea_culture",
        "label": "Tea Culture",
        "parent_categories": ("culture", "food"),
        "destination_key": "kyoto",
    }
    tea_house = _place(
        "p-tea",
        "Uji Matcha Tea House & Ceremony Salon",
        destination="Kyoto",
        category="catering.cafe",
        tags=("tea house", "matcha", "culture"),
        is_meal=True,
    )
    unverified_tea = _place(
        "p-tea-unverified",
        "Unverified Matcha Tea House",
        destination="Kyoto",
        category="catering.cafe",
        tags=("tea house", "matcha"),
        is_meal=True,
        verified=False,
    )
    ordinary_museum = _place(
        "p-museum",
        "National History & Art Museum",
        destination="Kyoto",
        category="entertainment.museum",
        tags=("culture", "museum"),
    )
    steakhouse = _place(
        "p-steak",
        "Steakhouse Central",
        destination="Kyoto",
        category="catering.restaurant",
        tags=("food", "restaurant"),
        is_meal=True,
    )

    tea_res = evaluate_selection_match(tea_sel, tea_house)
    assert tea_res.classification is InterestMatchClassification.VERIFIED_SPECIFIC
    assert tea_res.score == 100
    assert tea_res.certified is True

    unver_res = evaluate_selection_match(tea_sel, unverified_tea)
    assert unver_res.classification is InterestMatchClassification.UNVERIFIED
    assert unver_res.score == 0
    assert unver_res.certified is False

    museum_res = evaluate_selection_match(tea_sel, ordinary_museum)
    assert museum_res.classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert museum_res.score == 0
    assert museum_res.certified is False
    assert "culture" in museum_res.broad_recall_categories

    # Word-boundary guard: "tea" inside "steakhouse" must NEVER match Tea Culture.
    steak_res = evaluate_selection_match(tea_sel, steakhouse)
    assert steak_res.classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert steak_res.score == 0
    assert steak_res.certified is False

    # Coverage & diagnostics must NOT certify Tea Culture when only museum is selected.
    brief = _brief(
        (AnonymousMemberPreference("m1", ("Tea Culture",), interest_selections=(tea_sel,)),),
        destination="Kyoto",
    )
    places = {"p-tea": tea_house, "p-museum": ordinary_museum}
    museum_cov = gi.coverage(brief, places, ["p-museum"], ["p-museum"])
    assert museum_cov.unserved == 1
    assert museum_cov.mean == 0
    assert museum_cov.available_unserved == 0

    exp_cov = gi.evaluate_experience_coverage(brief, places, ["p-museum"], ["p-museum"])
    assert exp_cov["counts"]["broad_recall_only"] == 1
    assert exp_cov["counts"]["verified_specific"] == 0
    assert exp_cov["selections"][0]["certified"] is False
    assert exp_cov["selections"][0]["selected_classification"] == "broad_recall_only"
    assert "never equals measured traveler satisfaction" in exp_cov["note"]

    diag = gi.diagnostics(brief, places, ["p-museum"], ["p-museum"], [90], 20.0, 20.0)
    assert "broad_recall_only_in_pool" in diag["unfulfilled_reasons"]
    assert diag["experience_coverage"]["selections"][0]["certified"] is False

    tea_cov = gi.coverage(brief, places, ["p-tea"], ["p-tea", "p-museum"])
    assert tea_cov.unserved == 0
    assert tea_cov.mean == 1000
    tea_exp_cov = gi.evaluate_experience_coverage(brief, places, ["p-tea"], ["p-tea", "p-museum"])
    assert tea_exp_cov["counts"]["verified_specific"] == 1
    assert tea_exp_cov["selections"][0]["certified"] is True


# ---------------------------------------------------------------------------
# 2. Additional Concrete Pairs: Ramen Culture, Japanese Gardens, Anime & Manga
# ---------------------------------------------------------------------------


def test_broad_parent_categories_never_certify_ramen_gardens_or_anime():
    ramen_sel = {
        "kind": "destination_experience",
        "experience_id": "tokyo.ramen_izakaya",
        "semantic_key": "tokyo_ramen_izakaya_culture",
        "label": "Ramen Culture",
        "parent_categories": ("food",),
        "destination_key": "tokyo",
    }
    generic_bistro = _place(
        "p-bistro",
        "Downtown Bistro & Grill",
        category="catering.restaurant",
        tags=("food", "restaurant", "dining"),
        is_meal=True,
    )
    ramen_shop = _place(
        "p-ramen",
        "Shinjuku Tonkotsu Ramen Shop",
        category="catering.restaurant",
        tags=("food", "ramen"),
        is_meal=True,
    )
    assert evaluate_selection_match(ramen_sel, generic_bistro).classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert gi.match_interest(ramen_sel, generic_bistro) == 0
    assert evaluate_selection_match(ramen_sel, ramen_shop).classification is InterestMatchClassification.VERIFIED_SPECIFIC
    assert gi.match_interest(ramen_sel, ramen_shop) == 100

    # Dedicated ramen_culture semantic_key must NOT certify generic noodle shops or izakayas.
    ramen_culture_sel = {
        "kind": "destination_experience",
        "experience_id": "tokyo.ramen_culture",
        "semantic_key": "ramen_culture",
        "label": "Ramen Culture",
        "parent_categories": ("food",),
        "destination_key": "tokyo",
    }
    generic_noodle_shop = _place(
        "p-udon",
        "Sanuki Udon Noodle House",
        category="catering.restaurant",
        tags=("food", "noodle", "noodles"),
        is_meal=True,
    )
    generic_izakaya = _place(
        "p-izakaya",
        "Yurakucho Craft Izakaya",
        category="catering.restaurant",
        tags=("food", "izakaya"),
        is_meal=True,
    )
    assert evaluate_selection_match(ramen_culture_sel, generic_noodle_shop).classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert gi.match_interest(ramen_culture_sel, generic_noodle_shop) == 0
    assert evaluate_selection_match(ramen_culture_sel, generic_izakaya).classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert gi.match_interest(ramen_culture_sel, generic_izakaya) == 0
    assert evaluate_selection_match(ramen_culture_sel, ramen_shop).classification is InterestMatchClassification.VERIFIED_SPECIFIC
    assert gi.match_interest(ramen_culture_sel, ramen_shop) == 100

    gardens_sel = {
        "kind": "destination_experience",
        "experience_id": "tokyo.japanese_gardens",
        "semantic_key": "japanese_gardens",
        "label": "Japanese Gardens",
        "parent_categories": ("nature",),
        "destination_key": "tokyo",
    }
    generic_park = _place(
        "p-park",
        "Central City Park & Lawn",
        category="leisure.park",
        tags=("nature", "park"),
    )
    generic_botanical = _place(
        "p-botanical",
        "City Rose & Botanical Garden",
        category="leisure.park",
        tags=("nature", "garden", "gardens", "botanical garden"),
    )
    jp_garden = _place(
        "p-garden",
        "Rikugien Japanese Garden",
        category="leisure.park",
        tags=("nature", "japanese garden"),
    )
    assert evaluate_selection_match(gardens_sel, generic_park).classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert gi.match_interest(gardens_sel, generic_park) == 0
    assert evaluate_selection_match(gardens_sel, generic_botanical).classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert gi.match_interest(gardens_sel, generic_botanical) == 0
    assert evaluate_selection_match(gardens_sel, jp_garden).classification is InterestMatchClassification.VERIFIED_SPECIFIC
    assert gi.match_interest(gardens_sel, jp_garden) == 100

    anime_sel = {
        "kind": "destination_experience",
        "experience_id": "tokyo.anime_pop",
        "semantic_key": "tokyo_anime_manga_subculture",
        "label": "Anime, Manga & Arcades",
        "parent_categories": ("culture",),
        "destination_key": "tokyo",
    }
    generic_museum = _place(
        "p-hist-museum",
        "Metropolitan History Museum",
        category="entertainment.museum",
        tags=("culture", "museum"),
    )
    manga_arcade = _place(
        "p-akiba",
        "Akihabara Retro Arcade & Manga Center",
        category="tourism.attraction",
        tags=("anime", "manga", "arcade"),
    )
    assert evaluate_selection_match(anime_sel, generic_museum).classification is InterestMatchClassification.BROAD_RECALL_ONLY
    assert gi.match_interest(anime_sel, generic_museum) == 0
    assert evaluate_selection_match(anime_sel, manga_arcade).classification is InterestMatchClassification.VERIFIED_SPECIFIC
    assert gi.match_interest(anime_sel, manga_arcade) == 100


@pytest.mark.parametrize("use_solver", [False, True])
def test_optimizer_prefers_verified_tea_house_over_broad_museum(use_solver: bool):
    from app.agents.planner_agent.contracts import HardConstraintSpec

    tea_sel = {
        "kind": "destination_experience",
        "experience_id": "tokyo.tea_sweets",
        "semantic_key": "tokyo_tea_and_wagashi",
        "label": "Tea Houses & Wagashi",
        "parent_categories": ("culture", "food"),
        "destination_key": "tokyo",
    }
    # Budget allows at most 1 activity (max 25, each costs 20).
    museum = _place("p-museum", "Ordinary Art Museum", category="entertainment.museum", tags=("culture", "museum"), price=20.0)
    tea_house = _place("p-tea", "Matcha Tea House", category="catering.cafe", tags=("tea house", "matcha"), price=20.0)
    brief = TripPlanningBrief(
        trip_id="trip-opt",
        trip_name="Tokyo Tea",
        destination="Tokyo",
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 10),
        currency="USD",
        participant_count=1,
        hard_constraints=(
            HardConstraintSpec("hc-b", "budget_ceiling", {"max_total_per_person": 25.0}, "Budget ceiling"),
        ),
        member_preferences=(
            AnonymousMemberPreference("m1", ("Tea Houses & Wagashi",), interest_selections=(tea_sel,)),
        ),
    )
    problem = OptimizationProblem(
        brief=brief,
        places={"p-museum": museum, "p-tea": tea_house},
        routes={},
        skeleton=None,
        decisions={},
        evidence_store=EvidenceStore(),
    )
    res = optimize_itinerary(problem, use_solver=use_solver, deadline_seconds=5)
    assert res.draft is not None
    picked = [a.place_id for d in res.draft.days for a in d.activities]
    assert picked == ["p-tea"]


# ---------------------------------------------------------------------------
# 3. Custom Interest Verbatim & General Legacy Compatibility
# ---------------------------------------------------------------------------


def test_custom_interest_preserved_verbatim_and_general_legacy_intact():
    custom_sel = {
        "kind": "custom",
        "experience_id": None,
        "semantic_key": None,
        "label": "Jazz Vinyl Listening Bar",
        "parent_categories": (),
        "destination_key": None,
    }
    matching_bar = _place(
        "p-jazz",
        "Blue Note Jazz Vinyl Listening Bar",
        category="catering.cafe",
        tags=("jazz", "vinyl", "music"),
    )
    generic_culture = _place(
        "p-gen",
        "City Cultural Center",
        category="entertainment.museum",
        tags=("culture", "museum"),
    )
    unverified_bar = _place(
        "p-jazz-unv",
        "Jazz Vinyl Listening Bar",
        category="catering.cafe",
        tags=("jazz", "vinyl"),
        verified=False,
    )

    hit = evaluate_selection_match(custom_sel, matching_bar)
    assert hit.classification is InterestMatchClassification.VERIFIED_SPECIFIC
    assert hit.score == 100
    assert hit.certified is True

    miss = evaluate_selection_match(custom_sel, generic_culture)
    assert miss.classification is InterestMatchClassification.UNVERIFIED
    assert miss.score == 0
    assert miss.certified is False

    unv = evaluate_selection_match(custom_sel, unverified_bar)
    assert unv.classification is InterestMatchClassification.UNVERIFIED
    assert unv.score == 0

    # General & legacy bare string retain 100 (exact) and 50 (synonym family).
    gen_exact = evaluate_selection_match("culture", generic_culture)
    assert gen_exact.classification is InterestMatchClassification.VERIFIED_GENERAL
    assert gen_exact.score == 100

    gen_family = evaluate_selection_match(
        {"kind": "general", "label": "art museum", "parent_categories": ()},
        generic_culture,
    )
    assert gen_family.classification is InterestMatchClassification.VERIFIED_GENERAL
    assert gen_family.score == 50


# ---------------------------------------------------------------------------
# 4. Candidate Search / Retrieval Integration (Deterministic, Zero Paid Calls)
# ---------------------------------------------------------------------------


def test_candidate_search_hints_and_retrieval_separate_specific_from_broad_recall():
    tea_sel = {
        "kind": "destination_experience",
        "experience_id": "tokyo.tea_sweets",
        "semantic_key": "tokyo_tea_and_wagashi",
        "label": "Tea Houses & Wagashi",
        "parent_categories": ("culture", "food"),
        "destination_key": "tokyo",
    }
    custom_sel = {
        "kind": "custom",
        "experience_id": None,
        "semantic_key": None,
        "label": "Stationery Workshops",
        "parent_categories": (),
        "destination_key": None,
    }
    brief = _brief(
        (
            AnonymousMemberPreference(
                "m1",
                ("Tea Houses & Wagashi", "Stationery Workshops"),
                interest_selections=(tea_sel, custom_sel),
            ),
            AnonymousMemberPreference("m2", (), submitted=True),  # empty soft preference
            AnonymousMemberPreference("m3", ("nature",), submitted=False),  # unsubmitted
        )
    )

    hints = build_candidate_search_hints(brief)
    assert len(hints) == 2
    tea_hint = next(h for h in hints if h.selection_kind == "destination_experience")
    custom_hint = next(h for h in hints if h.selection_kind == "custom")

    assert "Tea Houses & Wagashi" in tea_hint.specific_queries
    assert any(q in ("tea", "tea house", "matcha", "wagashi") for q in tea_hint.specific_queries)
    assert set(tea_hint.recall_categories) == {"museum", "restaurant"}
    assert tea_hint.certifies_coverage_from_recall_categories is False

    assert custom_hint.specific_queries == ("Stationery Workshops",)
    assert custom_hint.recall_categories == ()
    assert custom_hint.certifies_coverage_from_recall_categories is False

    # Run deterministic candidate search against InMemoryPlaceEvidenceReader (zero paid calls).
    tea_house = _place("p-tea", "Ginza Matcha Tea House", category="catering.cafe", tags=("tea house", "matcha"))
    museum = _place("p-museum", "Tokyo Art Museum", category="entertainment.museum", tags=("culture", "museum"))
    stationery = _place("p-stat", "Kuramae Stationery Workshops", category="tourism.attraction", tags=("stationery", "workshop"))
    reader = InMemoryPlaceEvidenceReader({"Tokyo": (museum, tea_house, stationery)})

    search_res = search_candidates_for_brief(reader, brief, limit=10, include_broad_recall=True)
    assert "p-tea" in search_res.specific_candidate_ids
    assert "p-stat" in search_res.specific_candidate_ids
    assert "p-museum" not in search_res.specific_candidate_ids
    assert "p-museum" in search_res.broad_recall_only_candidate_ids
    # Certified specific candidates rank ahead of broad-recall-only candidates.
    returned_ids = [p.place_id for p in search_res.candidates]
    assert returned_ids.index("p-tea") < returned_ids.index("p-museum")


# ---------------------------------------------------------------------------
# 5. End-to-End DB Projection, Neutrality, Privacy, FX & Plan Continuity
# ---------------------------------------------------------------------------


def test_end_to_end_projection_neutrality_privacy_fx_and_plan_continuity(
    client: TestClient, db: Session
):
    trip, m1, m2 = _make_tokyo_trip(db, currency="JPY")
    h1 = _headers_for(client, db, m1)
    h2 = _headers_for(client, db, m2)

    # Seed an existing authoritative plan to verify continuity (no mutation on preference save).
    existing_plan = Plan(
        trip_id=trip.id,
        status="draft",
        revision=3,
        currency="JPY",
        needs_refresh=False,
    )
    db.add(existing_plan)
    db.flush()
    existing_item = PlanItem(
        plan_id=existing_plan.id,
        day_index=0,
        day_date=date(2026, 10, 10),
        start_hour=9.0,
        duration_min=90,
        title="Existing Senso-ji Visit",
        place="Senso-ji",
        position_key="a0",
        settledness="proposed",
    )
    db.add(existing_item)
    db.flush()

    # Member 1 submits a specific Tokyo catalog experience + custom interest + unresolved FX currency (CHF).
    put1 = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h1,
        json={
            "interest_selections": [
                {
                    "kind": "destination_experience",
                    "experience_id": "tokyo.tea_sweets",
                    "label": "Tea Houses & Wagashi",
                },
                {
                    "kind": "custom",
                    "label": "SecretKintsugiStudio",
                },
            ],
            "travel_style": None,
            "currency": "CHF",
            "ideal_budget": 100,
            "maximum_budget": 200,
            "budget_visibility": "planning_only",
            "hard_constraints_confirmation": "none",
        },
    )
    assert put1.status_code == 200, put1.text

    # Continuity check: existing plan items & revision unchanged, needs_refresh flagged.
    db.refresh(existing_plan)
    assert existing_plan.revision == 3
    assert existing_plan.needs_refresh is True
    items = db.scalars(select(PlanItem).where(PlanItem.plan_id == existing_plan.id)).all()
    assert len(items) == 1 and items[0].title == "Existing Senso-ji Visit"

    # Read detached Planner brief BEFORE Member 2 submits.
    reader = planner_caps.SqlAlchemyTripFactsReader(lambda: db)
    brief = reader.read_in_session(db, trip_id=trip.id, actor_membership_id=m1.id)

    # Unresolved FX protection from Slice 2 remains intact.
    assert any(
        hc.constraint_id == "hc-budget-currency" and hc.params.get("currency_unverified") is True
        for hc in brief.hard_constraints
    )

    # Structured interest_selections projected cleanly into both member_preferences and soft_preferences.
    submitted_profiles = [p for p in brief.member_preferences if p.submitted]
    unsubmitted_profiles = [p for p in brief.member_preferences if not p.submitted]
    assert len(submitted_profiles) == 1
    assert len(unsubmitted_profiles) == 1  # Member 2 remains unknown (not treated as "none").
    assert len(submitted_profiles[0].interest_selections) == 2
    assert submitted_profiles[0].interest_selections[0]["semantic_key"] == "tokyo_tea_and_wagashi"
    assert submitted_profiles[0].interest_selections[1]["kind"] == "custom"
    assert submitted_profiles[0].interest_selections[1]["label"] == "SecretKintsugiStudio"
    assert len(brief.soft_preferences.interest_selections) == 2

    # Privacy boundary: unique custom interest is registered and blocked at outbound query guard.
    registry = ProtectedDataRegistry()
    registry.register_group(brief)
    with pytest.raises(SecurityBoundaryError):
        sanitize_and_guard_outbound_query("Tokyo SecretKintsugiStudio", protected_registry=registry)

    # Blank pace on Member 1 adds zero pace cost.
    assert gi.pace_cost(brief, [240, 300]) == 0

    # Now Member 2 submits empty soft preferences (blank pace, empty interests) with "none" confirmation.
    put2 = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h2,
        json={
            "interest_selections": [],
            "travel_style": None,
            "hard_constraints_confirmation": "none",
        },
    )
    assert put2.status_code == 200, put2.text

    brief2 = reader.read_in_session(db, trip_id=trip.id, actor_membership_id=m1.id)
    assert all(p.submitted for p in brief2.member_preferences)
    # Empty soft preferences on Member 2 add zero weight to coverage (only Member 1 is in known_profiles).
    assert len(gi.known_profiles(brief2)) == 1
    assert gi.pace_cost(brief2, [240, 300]) == 0
