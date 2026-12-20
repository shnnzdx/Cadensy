"""Preference Experience V2 — Slice 2 backend verification suite."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.agents.planner_agent import capabilities as planner_caps
from app.agents.planner_agent import group_intelligence as gi
from app.api import main as api
from app.db import session as db_session
from app.db.models import (
    DestinationKnowledge,
    FxRate,
    Plan,
    PlanItem,
    Preference,
    TimeCard,
    Trip,
    TripMembership,
    User,
)
from app.domain import auth
from app.domain.destination_knowledge import (
    seed_destination_knowledge,
    seed_fx_rates,
)
from app.domain.plans import generator as plan_generator
from app.domain.preferences import service as pref_service
from app.domain.trips import final_validation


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


def _make_trip(
    db: Session,
    *,
    destination: str = "Tokyo, Japan",
    currency: str = "USD",
    start: date = date(2026, 10, 1),
    end: date = date(2026, 10, 4),
    suffix: str = "a",
) -> tuple[Trip, TripMembership, TripMembership]:
    u1 = User(name="Alice", email=f"alice-{suffix}@example.com")
    u2 = User(name="Bob", email=f"bob-{suffix}@example.com")
    db.add_all([u1, u2])
    db.flush()
    trip = Trip(
        name=f"Trip {suffix}",
        destination=destination,
        preferred_start_date=start,
        preferred_end_date=end,
        expected_group_size=2,
        currency=currency,
        created_by_user_id=u1.id,
    )
    db.add(trip)
    db.flush()
    m1 = TripMembership(
        trip_id=trip.id, user_id=u1.id, role="organizer", join_method="creator", status="joined"
    )
    m2 = TripMembership(
        trip_id=trip.id, user_id=u2.id, role="participant", join_method="invite_account", status="joined"
    )
    db.add_all([m1, m2])
    db.flush()
    return trip, m1, m2


# -------------------- 1. Six seeded cities, idempotency, reuse & miss --------------------


@pytest.mark.parametrize(
    ("raw_dest", "expected_key", "expected_guide_currency"),
    [
        ("Tokyo, Japan", "tokyo", "JPY"),
        ("Kyoto", "kyoto", "JPY"),
        ("Paris, France", "paris", "EUR"),
        ("London, UK", "london", "GBP"),
        ("Chicago, IL", "chicago", "USD"),
        ("NYC", "new_york", "USD"),
    ],
)
def test_six_seeded_cities_catalog_lookup_and_idempotent_seed(
    client: TestClient,
    db: Session,
    raw_dest: str,
    expected_key: str,
    expected_guide_currency: str,
):
    seed_destination_knowledge(db)
    seed_fx_rates(db)
    # Repeat seed must be idempotent without creating duplicate rows.
    seed_destination_knowledge(db)
    seed_fx_rates(db)
    assert db.scalar(select(func.count()).select_from(DestinationKnowledge)) == 6
    assert db.scalar(select(func.count()).select_from(FxRate)) == 30

    trip, org, other = _make_trip(db, destination=raw_dest, currency="USD", suffix=expected_key)
    h_org = _headers_for(client, db, org)
    h_other = _headers_for(client, db, other)

    res_org = client.get(
        f"/api/trips/{trip.id}/destination-knowledge?member_currency=CAD",
        headers=h_org,
    )
    assert res_org.status_code == 200, res_org.text
    body = res_org.json()
    assert body["trip_id"] == trip.id
    assert body["trip_currency"] == "USD"
    assert body["trip_duration_days"] == 4
    assert body["destination"]["destination_key"] == expected_key
    assert body["destination"]["resolution_status"] == "resolved"
    assert body["experience_catalog"]["availability_status"] == "available"
    assert len(body["experience_catalog"]["items"]) == 6
    first_item = body["experience_catalog"]["items"][0]
    for required_key in (
        "experience_id",
        "semantic_key",
        "title",
        "description",
        "icon_key",
        "parent_categories",
        "source_refs",
    ):
        assert required_key in first_item

    guide = body["budget_guide"]
    assert guide["availability_status"] == "available"
    assert guide["currency"] == expected_guide_currency
    assert guide["daily_per_person"]["total_min"] > 0
    assert guide["provenance"]["sources"]
    assert guide["provenance"]["as_of_date"]
    assert body["fx_quotes"]["member_to_trip"]["status"] == "available"
    assert body["supported_currencies"] == ["USD", "CAD", "CNY", "EUR", "GBP", "JPY"]

    # Second member on same trip reuses the exact same public catalog version.
    res_other = client.get(f"/api/trips/{trip.id}/destination-knowledge", headers=h_other)
    assert res_other.status_code == 200
    assert res_other.json()["experience_catalog"]["catalog_version"] == body["experience_catalog"]["catalog_version"]


def test_catalog_miss_returns_200_missing_without_wrong_city(client: TestClient, db: Session):
    seed_destination_knowledge(db)
    seed_fx_rates(db)
    trip, org, _ = _make_trip(db, destination="Reykjavik, Iceland", currency="EUR", suffix="miss")
    headers = _headers_for(client, db, org)

    res = client.get(f"/api/trips/{trip.id}/destination-knowledge", headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["destination"]["resolution_status"] == "missing"
    assert body["experience_catalog"]["availability_status"] == "missing"
    assert body["experience_catalog"]["items"] == []
    assert body["budget_guide"]["availability_status"] == "missing"


def test_stale_budget_guide_is_honestly_marked_stale(client: TestClient, db: Session):
    seed_destination_knowledge(db)
    seed_fx_rates(db)
    tokyo = db.scalar(select(DestinationKnowledge).where(DestinationKnowledge.destination_key == "tokyo"))
    assert tokyo is not None
    tokyo.expires_at = datetime.now(timezone.utc) - timedelta(days=2)
    db.flush()

    trip, org, _ = _make_trip(db, destination="Tokyo", currency="JPY", suffix="stale-guide")
    headers = _headers_for(client, db, org)
    res = client.get(f"/api/trips/{trip.id}/destination-knowledge", headers=headers)
    assert res.status_code == 200
    assert res.json()["budget_guide"]["availability_status"] == "stale"


# -------------------- 2. Structured interest_selections, cap & server validation --------------------


def test_structured_interest_selections_server_validation_and_legacy_compat(
    client: TestClient, db: Session
):
    seed_destination_knowledge(db)
    seed_fx_rates(db)
    trip, org, other = _make_trip(db, destination="Tokyo", currency="JPY", suffix="interests")
    h_org = _headers_for(client, db, org)
    h_other = _headers_for(client, db, other)

    # 1. Valid mixed selection (destination_experience + general + custom); tampered label overwritten by catalog.
    ok = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h_org,
        json={
            "interest_selections": [
                {
                    "kind": "destination_experience",
                    "experience_id": "tokyo.ramen_izakaya",
                    "label": "Client Tampered Label",
                    "semantic_key": "fake_key",
                },
                {"kind": "general", "label": "nature"},
                {"kind": "custom", "label": "  Vinyl   record shops  "},
            ],
            "hard_constraints_confirmation": "none",
        },
    )
    assert ok.status_code == 200, ok.text
    pref = ok.json()["preference"]
    assert len(pref["interest_selections"]) == 3
    assert pref["interest_selections"][0]["label"] == "Ramen & Izakaya Alleys"
    assert pref["interest_selections"][0]["semantic_key"] == "tokyo_ramen_izakaya_culture"
    assert pref["interest_selections"][0]["destination_key"] == "tokyo"
    assert pref["interest_selections"][1]["label"] == "Nature"
    assert pref["interest_selections"][2]["label"] == "Vinyl record shops"
    assert pref["top_interests"] == ["Ramen & Izakaya Alleys", "Nature", "Vinyl record shops"]

    # 2. Read-only projection enters AnonymousMemberPreference in Planner brief.
    brief = planner_caps.SqlAlchemyTripFactsReader(lambda: db).read_in_session(
        db, trip_id=trip.id, actor_membership_id=org.id
    )
    org_profile = next(p for p in brief.member_preferences if p.submitted)
    assert len(org_profile.interest_selections) == 3
    assert org_profile.interest_selections[0]["experience_id"] == "tokyo.ramen_izakaya"

    # 3. Wrong-city experience_id rejected (422).
    wrong_city = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h_org,
        json={
            "interest_selections": [
                {"kind": "destination_experience", "experience_id": "paris.art_museums", "label": "Paris Art"}
            ],
            "hard_constraints_confirmation": "none",
        },
    )
    assert wrong_city.status_code == 422
    assert wrong_city.json()["detail"]["code"] == "invalid_destination_experience"

    # 4. >3 structured selections rejected (422).
    too_many = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h_org,
        json={
            "interest_selections": [
                {"kind": "general", "label": "Food"},
                {"kind": "general", "label": "Culture"},
                {"kind": "general", "label": "Nature"},
                {"kind": "custom", "label": "Coffee"},
            ],
            "hard_constraints_confirmation": "none",
        },
    )
    assert too_many.status_code == 422
    assert too_many.json()["detail"]["code"] == "too_many_interests"

    # 5. Legacy caller sending only top_interests still works & projects structured selections.
    legacy = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h_other,
        json={
            "top_interests": ["Food", "Jazz bars"],
            "hard_constraints_confirmation": "none",
        },
    )
    assert legacy.status_code == 200
    lp = legacy.json()["preference"]
    assert lp["top_interests"] == ["Food", "Jazz bars"]
    assert [s["kind"] for s in lp["interest_selections"]] == ["general", "custom"]


def test_h32_preference_place_requests_roundtrip_privacy_and_legacy_edits(client, db):
    trip, org, other = _make_trip(db, destination="Chicago", suffix="h32-places")
    org_headers = _headers_for(client, db, org)
    other_headers = _headers_for(client, db, other)
    endpoint = f"/api/trips/{trip.id}/preferences/me"
    private_place = "PrivateVenueCanary"
    request = {
        "hard_constraints_confirmation": "none",
        "interest_selections": [
            {"kind": "general", "label": "Culture", "model_disclosure": True},
            {"kind": "custom", "label": "Art Institute of Chicago"},
            {"kind": "custom", "label": "Avoid crowded museums", "model_disclosure": True},
        ],
        "place_requests": [
            {"name": "  Millennium  Park  ", "intent": "must_visit", "model_disclosure": True, "provider_lookup": True},
            {"name": "Art Institute of Chicago", "intent": "prefer_to_visit", "provider_lookup": True},
            {"name": private_place, "intent": "must_visit"},
        ],
    }
    response = client.put(endpoint, headers=org_headers, json=request)
    assert response.status_code == 200, response.text
    saved = response.json()["preference"]
    assert saved["top_interests"] == ["Culture", "Art Institute of Chicago", "Avoid crowded museums"]
    assert [x["model_disclosure"] for x in saved["interest_selections"]] == [True, False, True]
    assert saved["place_requests"] == [
        {"name": "Millennium Park", "intent": "must_visit", "model_disclosure": True, "provider_lookup": True},
        {"name": "Art Institute of Chicago", "intent": "prefer_to_visit", "model_disclosure": False, "provider_lookup": True},
        {"name": private_place, "intent": "must_visit", "model_disclosure": False, "provider_lookup": False},
    ]
    persisted = db.scalar(select(Preference).where(Preference.trip_membership_id == org.id))
    assert len(persisted.interest_selections) == 6
    assert [p for p in persisted.interest_selections if p["kind"] == "place_request"] == [
        dict(p, kind="place_request") for p in saved["place_requests"]
    ]
    assert client.get(endpoint, headers=org_headers).json()["preference"]["place_requests"] == saved["place_requests"]
    assert client.get(endpoint, headers=other_headers).json()["preference"] is None
    assert private_place not in client.get(f"/api/trips/{trip.id}/members", headers=other_headers).text

    # Older client edits ordinary interests without knowledge of requested places.
    old_client = {"hard_constraints_confirmation": "none", "top_interests": ["Food"]}
    legacy = client.put(endpoint, headers=org_headers, json=old_client).json()["preference"]
    assert legacy["place_requests"] == saved["place_requests"]
    assert legacy["interest_selections"][0]["model_disclosure"] is False
    null_edit = client.put(endpoint, headers=org_headers, json=dict(old_client, place_requests=None)).json()["preference"]
    assert null_edit["place_requests"] == saved["place_requests"]

    # A new client explicitly clears place requests, without changing ordinary interests.
    cleared = client.put(endpoint, headers=org_headers, json=dict(old_client, place_requests=[])).json()["preference"]
    assert cleared["place_requests"] == []
    assert cleared["top_interests"] == ["Food"]


def test_h32_preference_duplicate_intent_does_not_expand_authorization(client, db):
    trip, org, _ = _make_trip(db, destination="Paris", suffix="h32-duplicate")
    endpoint = f"/api/trips/{trip.id}/preferences/me"
    headers = _headers_for(client, db, org)
    res = client.put(endpoint, headers=headers, json={
        "hard_constraints_confirmation": "none",
        "interest_selections": [
            {"kind": "general", "label": "Culture", "model_disclosure": True},
            {"kind": "custom", "label": "culture", "model_disclosure": False},
        ],
        "place_requests": [
            {"name": "Louvre Museum", "intent": "prefer_to_visit", "model_disclosure": True, "provider_lookup": False},
            {"name": "louvre  museum", "intent": "must_visit", "model_disclosure": False, "provider_lookup": True},
        ],
    })
    assert res.status_code == 200, res.text
    saved = res.json()["preference"]
    assert saved["top_interests"] == ["Culture"]
    assert saved["interest_selections"][0]["model_disclosure"] is False
    assert saved["place_requests"] == [
        {"name": "Louvre Museum", "intent": "must_visit", "model_disclosure": False, "provider_lookup": False},
    ]


@pytest.mark.parametrize(("place_requests", "code"), [
    ([{"name": "   ", "intent": "must_visit"}], "invalid_place_request_name"),
    ([{"name": "!!!", "intent": "must_visit"}], "invalid_place_request_name"),
    ([{"name": "__", "intent": "must_visit"}], "invalid_place_request_name"),
    ([{"name": "a" * 161, "intent": "must_visit"}], "invalid_place_request_name"),
    ([{"name": "Louvre", "intent": "already_booked"}], "invalid_place_request_intent"),
    ([{"name": str(i), "intent": "must_visit"} for i in range(7)], "too_many_place_requests"),
    ([{"name": "Louvre", "intent": "must_visit", "model_disclosure": "true"}], None),
    ([{"name": "Louvre", "intent": "must_visit", "provider_lookup": 1}], None),
])
def test_h32_invalid_place_request_does_not_persist(client, db, place_requests, code):
    trip, org, _ = _make_trip(db, destination="Paris", suffix="h32-invalid")
    res = client.put(f"/api/trips/{trip.id}/preferences/me", headers=_headers_for(client, db, org), json={
        "hard_constraints_confirmation": "none", "place_requests": place_requests,
    })
    assert res.status_code == 422, res.text
    if code is not None:
        assert res.json()["detail"]["code"] == code
    assert db.scalar(select(Preference).where(Preference.trip_membership_id == org.id)) is None


def test_h32_historical_structured_interests_are_private_without_opt_in(client, db):
    trip, org, _ = _make_trip(db, suffix="h32-historical")
    db.add(Preference(trip_membership_id=org.id, top_interests=["Culture"], interest_selections=[
        {"kind": "general", "label": "Culture"},
        {"kind": "custom", "label": "private text", "model_disclosure": "yes"},
    ]))
    db.flush()
    response = client.get(f"/api/trips/{trip.id}/preferences/me", headers=_headers_for(client, db, org))
    assert response.status_code == 200, response.text
    saved = response.json()["preference"]
    assert [i["model_disclosure"] for i in saved["interest_selections"]] == [False, False]
    assert saved["place_requests"] == []


# -------------------- 3. FX conversion, conservative floor, precision, missing/stale FX --------------------


def test_fx_conversion_conservative_floor_decimal_precision_and_unresolved_states(
    client: TestClient, db: Session
):
    seed_destination_knowledge(db)
    # Synthetic test rate isolated to this test transaction: 1 EUR = 1.0999 USD
    db.add(
        FxRate(
            base_currency="EUR",
            quote_currency="USD",
            rate=Decimal("1.0999"),
            source_name="Synthetic Test Fixture",
            source_url="https://example.invalid/fx",
            as_of_date=date(2026, 12, 17),
            expires_at=datetime.now(timezone.utc) + timedelta(days=30),
        )
    )
    db.flush()

    trip, org, other = _make_trip(db, destination="Chicago", currency="USD", suffix="fx-conv")
    h_org = _headers_for(client, db, org)
    h_other = _headers_for(client, db, other)

    # 1. Cross-currency save with decimal precision preserved (123.45 ideal, 100.00 max):
    # 100.00 * 1.0999 = 109.99; try 10.01 * 1.0999 = 11.009999 -> ROUND_FLOOR = 11.00 (never 11.01!)
    res = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h_org,
        json={
            "ideal_budget": 9.99,
            "maximum_budget": 10.01,
            "currency": "EUR",
            "hard_constraints_confirmation": "none",
        },
    )
    assert res.status_code == 200, res.text
    pref = res.json()["preference"]
    assert pref["ideal_budget"] == 9.99
    assert pref["maximum_budget"] == 10.01
    assert pref["currency"] == "EUR"
    conv = pref["budget_conversion"]
    assert conv["conversion_status"] == "resolved"
    assert conv["raw_currency"] == "EUR"
    assert conv["trip_currency"] == "USD"
    # 10.01 * 1.0999 = 11.009999 -> conservatively floored to 11.00
    assert conv["converted_maximum_budget"] == 11.00
    # 9.99 * 1.0999 = 10.988001 -> rounded HALF_UP to 10.99
    assert conv["converted_ideal_budget"] == 10.99

    # Planner brief receives converted USD budgets (never raw EUR!).
    brief = planner_caps.SqlAlchemyTripFactsReader(lambda: db).read_in_session(
        db, trip_id=trip.id, actor_membership_id=org.id
    )
    hc_ceiling = next(c for c in brief.hard_constraints if c.constraint_id == "hc-budget-ceiling")
    assert hc_ceiling.params["max_total_per_person"] == 11.00
    assert not any(c.constraint_id == "hc-budget-currency" for c in brief.hard_constraints)
    dev = gi.budget_deviation(brief, lower=12.0, upper=15.0)
    assert dev["status"] == "known"
    assert round(dev["lower"], 2) == 1.01

    # 2. Missing FX (JPY -> USD not seeded in this test): save STILL succeeds, status=unresolved!
    res_missing = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h_other,
        json={
            "ideal_budget": 20000,
            "maximum_budget": 30000,
            "currency": "JPY",
            "hard_constraints_confirmation": "none",
        },
    )
    assert res_missing.status_code == 200, res_missing.text
    mp = res_missing.json()["preference"]
    assert mp["ideal_budget"] == 20000
    assert mp["maximum_budget"] == 30000
    assert mp["currency"] == "JPY"
    assert mp["budget_conversion"]["conversion_status"] == "unresolved"
    assert mp["budget_conversion"]["unresolved_reason"] == "fx_missing"
    assert mp["budget_conversion"]["converted_maximum_budget"] is None

    # 3. Planner brief MUST mark unresolved max budget as currency_unverified (never certify!).
    brief2 = planner_caps.SqlAlchemyTripFactsReader(lambda: db).read_in_session(
        db, trip_id=trip.id, actor_membership_id=org.id
    )
    unverified = [c for c in brief2.hard_constraints if c.constraint_id == "hc-budget-currency"]
    assert len(unverified) == 1
    assert unverified[0].params["currency_unverified"] is True
    assert unverified[0].params["reason"] == "fx_missing"

    # 4. Legacy generator MUST block with BUDGET_UNVERIFIED when a member has unresolved max budget.
    gen_result = plan_generator.generate_plan(db, trip.id, org)
    assert gen_result.status == "blocked"
    assert gen_result.blocked_code == "BUDGET_UNVERIFIED"


def test_final_validation_blocks_unresolved_and_expired_fx_snapshots(
    client: TestClient, db: Session
):
    # Synthetic EUR -> USD rate that will later expire.
    fx_row = FxRate(
        base_currency="EUR",
        quote_currency="USD",
        rate=Decimal("1.1000"),
        source_name="Synthetic Test Fixture",
        source_url="https://example.invalid/fx",
        as_of_date=date(2026, 12, 17),
        expires_at=datetime.now(timezone.utc) + timedelta(days=5),
    )
    db.add(fx_row)
    db.flush()

    trip, org, _ = _make_trip(db, destination="Chicago", currency="USD", suffix="final-val")
    h_org = _headers_for(client, db, org)

    # Save 100 EUR max -> 110.00 USD converted ceiling.
    saved = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=h_org,
        json={
            "maximum_budget": 100,
            "currency": "EUR",
            "hard_constraints_confirmation": "none",
        },
    )
    assert saved.status_code == 200

    # Create a minimal active published workspace plan costing 120 USD (> 110 USD ceiling).
    plan = Plan(
        trip_id=trip.id,
        status="active",
        currency="USD",
        estimated_total_per_person=120.0,
        workspace_cards_initialized=True,
        needs_refresh=False,
    )
    db.add(plan)
    db.flush()
    tc = TimeCard(
        plan_id=plan.id,
        day_index=1,
        day_date=trip.preferred_start_date,
        time_value=10.0,
        position_key="a0",
    )
    item = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=trip.preferred_start_date,
        start_hour=10.0,
        duration_min=90,
        title="Museum",
        place="Art Institute",
        price_per_person=120.0,
        settledness="loose",
        position_key="a0",
    )
    db.add_all([tc, item])
    db.flush()

    # 1. With fresh FX, 120 USD > 110 USD converted ceiling -> required_budget_exceeded!
    val1 = final_validation.validate_current_plan(db, trip, plan)
    codes1 = {i["code"] for i in val1["issues"]}
    assert "required_budget_exceeded" in codes1

    # 2. Lower plan cost to 90 USD (<= 110 USD) -> passes budget check while FX is fresh.
    plan.estimated_total_per_person = 90.0
    item.price_per_person = 90.0
    db.flush()
    val2 = final_validation.validate_current_plan(db, trip, plan)
    codes2 = {i["code"] for i in val2["issues"]}
    assert "required_budget_exceeded" not in codes2
    assert "required_budget_currency_unverified" not in codes2

    # 3. Expire both the FX row and the persisted snapshot -> MUST NOT stay resolved!
    expired_at = datetime.now(timezone.utc) - timedelta(hours=1)
    fx_row.expires_at = expired_at
    pref_row = db.scalar(select(Preference).where(Preference.trip_membership_id == org.id))
    assert pref_row is not None
    snap = dict(pref_row.budget_conversion_snapshot)
    snap_quote = dict(snap["fx_quote"])
    snap_quote["expires_at"] = expired_at.isoformat()
    snap["fx_quote"] = snap_quote
    pref_row.budget_conversion_snapshot = snap
    db.flush()

    val3 = final_validation.validate_current_plan(db, trip, plan)
    codes3 = {i["code"] for i in val3["issues"]}
    assert "required_budget_currency_unverified" in codes3
    # Privacy check: issue message must not reveal member name or private amount.
    issue_text = repr(val3["issues"])
    assert "Alice" not in issue_text
    assert "100" not in issue_text
