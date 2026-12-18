"""Preference Experience V2 Slice 1 regressions:
- Non-USD currency propagation into TripPlanningBrief and group_intelligence.budget_deviation()
- Blank pace and empty interests neutrality + persistence round-trip
- Mandatory hard-constraint confirmation (422 on missing/invalid/specific-without-constraint; 'none' preserves saved constraints; historical NULL stays unconfirmed)
- Budget validation: ideal <= maximum, 0 vs None preserved
- Two-level equal privacy: legacy 'organizer' normalized to 'planning_only' on reads & Planner projections, rejected on new writes; ConstraintPatch updates visibility
"""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agents.planner_agent import capabilities as planner_caps
from app.agents.planner_agent import group_intelligence as gi
from app.agents.planner_agent.contracts import (
    AnonymousMemberPreference,
    FactProvenance,
    FactSourceKind,
    PlaceEvidence,
    TripPlanningBrief,
)
from app.api import main as api
from app.db import session as db_session
from app.db.models import (
    MemberConstraint,
    MemberConstraintPrivate,
    Preference,
    Trip,
    TripMembership,
    User,
)
from app.domain import auth
from app.domain.preferences import service as pref_service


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


def _make_trip_with_members(
    db: Session,
    *,
    currency: str = "CAD",
    start: date = date(2026, 9, 10),
    end: date = date(2026, 9, 13),
) -> tuple[Trip, TripMembership, TripMembership]:
    organizer_user = User(name="Alice", email=f"alice-{currency.lower()}@example.com")
    guest_user = User(name="Bob", email=f"bob-{currency.lower()}@example.com")
    db.add_all([organizer_user, guest_user])
    db.flush()

    trip = Trip(
        name=f"{currency} Trip",
        destination="Toronto, Canada",
        preferred_start_date=start,
        preferred_end_date=end,
        expected_group_size=2,
        currency=currency,
        created_by_user_id=organizer_user.id,
    )
    db.add(trip)
    db.flush()

    org_member = TripMembership(
        trip_id=trip.id,
        user_id=organizer_user.id,
        role="organizer",
        join_method="creator",
        status="joined",
    )
    other_member = TripMembership(
        trip_id=trip.id,
        user_id=guest_user.id,
        role="participant",
        join_method="invite_account",
        status="joined",
    )
    db.add_all([org_member, other_member])
    db.flush()
    return trip, org_member, other_member


# -------------------- Non-USD currency propagation --------------------


@pytest.mark.parametrize("currency", ["CAD", "CNY", "EUR"])
def test_non_usd_currency_propagates_to_brief_and_budget_deviation(
    client: TestClient, db: Session, currency: str
):
    trip, org, _other = _make_trip_with_members(db, currency=currency)
    headers = _headers_for(client, db, org)

    # Omit currency in request: server must default to trip.currency, not USD.
    res = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={
            "ideal_budget": 400,
            "maximum_budget": 600,
            "hard_constraints_confirmation": "none",
        },
    )
    assert res.status_code == 200, res.text
    saved = res.json()
    assert saved["preference"]["currency"] == currency

    # Invalid ISO 4217 currency code is rejected with typed 422.
    bad = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={
            "ideal_budget": 400,
            "maximum_budget": 600,
            "currency": "US1",
            "hard_constraints_confirmation": "none",
        },
    )
    assert bad.status_code == 422
    assert bad.json()["detail"]["code"] == "preference_currency_invalid"

    # Build Planner brief from DB and verify currency reaches budget_deviation().
    brief = planner_caps.SqlAlchemyTripFactsReader(lambda: db).read_in_session(db, trip_id=trip.id, actor_membership_id=org.id)
    assert brief.currency == currency
    assert not any(
        getattr(c, "constraint_id", None) == "hc-budget-currency"
        or c.params.get("currency_unverified")
        for c in brief.hard_constraints
    )
    submitted_profiles = [p for p in brief.member_preferences if p.submitted]
    assert len(submitted_profiles) == 1
    assert submitted_profiles[0].budget_currency == currency

    deviation = gi.budget_deviation(brief, lower=450.0, upper=520.0)
    assert deviation == {"status": "known", "lower": 50.0, "upper": 120.0}


# -------------------- Blank pace & empty interests neutrality --------------------


def test_blank_pace_and_empty_interests_round_trip_and_neutral_in_planner(
    client: TestClient, db: Session
):
    trip, org, other = _make_trip_with_members(db, currency="EUR")
    org_headers = _headers_for(client, db, org)
    other_headers = _headers_for(client, db, other)

    # Member 1 submits blank pace and empty interests.
    r1 = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=org_headers,
        json={
            "travel_style": "   ",
            "top_interests": [],
            "hard_constraints_confirmation": "none",
        },
    )
    assert r1.status_code == 200, r1.text
    pref1 = r1.json()["preference"]
    assert pref1["travel_style"] is None
    assert pref1["top_interests"] == []

    # Round-trip read confirms neutrality persisted.
    mine = client.get(f"/api/trips/{trip.id}/preferences/me", headers=org_headers).json()
    assert mine["preference"]["travel_style"] is None
    assert mine["preference"]["top_interests"] == []

    # Unsubmitted member 2 stays unknown; member 1 has zero pace cost and zero interest weight.
    brief = planner_caps.SqlAlchemyTripFactsReader(lambda: db).read_in_session(db, trip_id=trip.id, actor_membership_id=org.id)
    assert len(brief.member_preferences) == 2
    assert sum(1 for p in brief.member_preferences if p.submitted) == 1
    assert sum(1 for p in brief.member_preferences if not p.submitted) == 1
    assert gi.pace_cost(brief, [240, 360]) == 0
    assert gi.known_profiles(brief) == ()

    # Now member 2 submits concrete interest + pace; member 1's empty interests add zero weight.
    r2 = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=other_headers,
        json={
            "travel_style": "Relaxed",
            "top_interests": ["Food"],
            "hard_constraints_confirmation": "none",
        },
    )
    assert r2.status_code == 200, r2.text
    brief_both = planner_caps.SqlAlchemyTripFactsReader(lambda: db).read_in_session(db, trip_id=trip.id, actor_membership_id=org.id)
    assert len(gi.known_profiles(brief_both)) == 1
    assert gi.known_profiles(brief_both)[0].interests == ("Food",)

    # Compare group_score with and without the neutral member: identical.
    prov = brief_both.provenance
    place = PlaceEvidence(
        place_id="p1",
        name="Bistro",
        destination="Toronto, Canada",
        address="123 Queen St",
        latitude=43.65,
        longitude=-79.38,
        category="restaurant",
        price_per_person=35.0,
        duration_min=90,
        opens_hour=11.0,
        closes_hour=22.0,
        opening_hours_text="11:00-22:00",
        is_meal_venue=True,
        tags=("food",),
        provenance=prov,
    )
    places = {"p1": place}
    score_with_neutral = gi.group_score(brief_both, places, ["p1"], ["p1"])
    brief_only_other = TripPlanningBrief(
        trip_id=trip.id,
        trip_name=trip.name,
        destination=trip.destination,
        start_date=trip.preferred_start_date,
        end_date=trip.preferred_end_date,
        currency=trip.currency,
        participant_count=1,
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="only_other",
                interests=("Food",),
                travel_style="Relaxed",
                submitted=True,
            ),
        ),
        provenance=prov,
    )
    assert score_with_neutral == gi.group_score(brief_only_other, places, ["p1"], ["p1"])
    assert gi.pace_cost(brief_both, [180, 180]) == gi.pace_cost(brief_only_other, [180, 180])


# -------------------- Mandatory hard-constraint confirmation --------------------


def test_mandatory_hard_constraint_confirmation_rules(client: TestClient, db: Session):
    trip, org, _other = _make_trip_with_members(db, currency="USD")
    headers = _headers_for(client, db, org)

    # 1. Missing confirmation is rejected with typed 422.
    missing = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={"ideal_budget": 300, "maximum_budget": 500},
    )
    assert missing.status_code == 422
    assert missing.json()["detail"]["code"] == "hard_constraints_confirmation_required"

    # 2. Invalid confirmation value is rejected with typed 422.
    invalid = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={"hard_constraints_confirmation": "maybe"},
    )
    assert invalid.status_code == 422
    assert invalid.json()["detail"]["code"] == "hard_constraints_confirmation_required"

    # 3. 'specific' with no constraints is rejected with typed 422.
    no_constraints = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={"hard_constraints_confirmation": "specific"},
    )
    assert no_constraints.status_code == 422
    assert (
        no_constraints.json()["detail"]["code"]
        == "hard_constraints_specific_requires_constraint"
    )

    # 4. 'specific' with ONLY a flexible constraint is still rejected.
    flex = client.post(
        f"/api/trips/{trip.id}/constraints",
        headers=headers,
        json={
            "kind": "walk_limit",
            "params": {"max_km_per_day": 5},
            "importance": "flexible",
            "visibility": "planning_only",
        },
    )
    assert flex.status_code == 200, flex.text
    still_no_hard = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={"hard_constraints_confirmation": "specific"},
    )
    assert still_no_hard.status_code == 422
    assert (
        still_no_hard.json()["detail"]["code"]
        == "hard_constraints_specific_requires_constraint"
    )

    # 5. Add a required constraint -> 'specific' succeeds.
    req = client.post(
        f"/api/trips/{trip.id}/constraints",
        headers=headers,
        json={
            "kind": "dietary",
            "params": {"required_tags": ["vegetarian"]},
            "importance": "required",
            "visibility": "planning_only",
        },
    )
    assert req.status_code == 200, req.text
    req_id = req.json()["id"]

    ok_specific = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={"hard_constraints_confirmation": "specific"},
    )
    assert ok_specific.status_code == 200, ok_specific.text
    assert ok_specific.json()["preference"]["hard_constraints_confirmation"] == "specific"
    assert ok_specific.json()["preference"]["hard_constraints_confirmed_at"] is not None

    # 6. Submitting 'none' MUST NOT delete or clear existing saved constraints.
    ok_none = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={"hard_constraints_confirmation": "none"},
    )
    assert ok_none.status_code == 200, ok_none.text
    assert ok_none.json()["preference"]["hard_constraints_confirmation"] == "none"
    saved_ids = {c["id"] for c in ok_none.json()["constraints"]}
    assert req_id in saved_ids


def test_historical_null_confirmation_stays_unconfirmed(client: TestClient, db: Session):
    trip, org, _other = _make_trip_with_members(db, currency="USD")
    legacy_pref = Preference(
        trip_membership_id=org.id,
        ideal_budget=250.0,
        maximum_budget=400.0,
        currency="USD",
        budget_visibility="planning_only",
        submitted_at=datetime.now(timezone.utc),
        hard_constraints_confirmation=None,
        hard_constraints_confirmed_at=None,
    )
    org.status = "preferences_submitted"
    db.add(legacy_pref)
    db.flush()

    headers = _headers_for(client, db, org)
    body = client.get(f"/api/trips/{trip.id}/preferences/me", headers=headers).json()
    assert body["preference"]["hard_constraints_confirmation"] is None
    assert body["preference"]["hard_constraints_confirmed_at"] is None


# -------------------- Budget 0 vs None & ideal <= maximum --------------------


def test_budget_zero_vs_null_and_ideal_lte_maximum(client: TestClient, db: Session):
    trip, org, _other = _make_trip_with_members(db, currency="USD")
    headers = _headers_for(client, db, org)

    # ideal=10 > max=0 must be rejected (0 is NOT treated as unset).
    bad = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={
            "ideal_budget": 10,
            "maximum_budget": 0,
            "hard_constraints_confirmation": "none",
        },
    )
    assert bad.status_code == 400
    assert bad.json()["detail"] == "ideal_budget_exceeds_maximum"

    # Explicit 0 / 0 is valid and preserved as 0.0 (not None).
    zero = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={
            "ideal_budget": 0,
            "maximum_budget": 0,
            "hard_constraints_confirmation": "none",
        },
    )
    assert zero.status_code == 200, zero.text
    assert zero.json()["preference"]["ideal_budget"] == 0.0
    assert zero.json()["preference"]["maximum_budget"] == 0.0

    # Clearing both to None is preserved as None (not 0).
    cleared = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=headers,
        json={
            "ideal_budget": None,
            "maximum_budget": None,
            "hard_constraints_confirmation": "none",
        },
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["preference"]["ideal_budget"] is None
    assert cleared.json()["preference"]["maximum_budget"] is None


# -------------------- Two-level equal privacy & legacy 'organizer' --------------------


def test_two_level_privacy_and_legacy_organizer_normalization(
    client: TestClient, db: Session
):
    trip, org, other = _make_trip_with_members(db, currency="USD")
    org_headers = _headers_for(client, db, org)
    other_headers = _headers_for(client, db, other)

    # Insert legacy 'organizer' rows directly into DB.
    legacy_pref = Preference(
        trip_membership_id=other.id,
        ideal_budget=300.0,
        maximum_budget=450.0,
        currency="USD",
        budget_visibility="organizer",
        submitted_at=datetime.now(timezone.utc),
    )
    other.status = "preferences_submitted"
    legacy_constraint = MemberConstraint(
        trip_membership_id=other.id,
        kind="dietary",
        importance="required",
        params={"required_tags": ["halal"]},
    )
    db.add_all([legacy_pref, legacy_constraint])
    db.flush()
    db.add(
        MemberConstraintPrivate(
            constraint_id=legacy_constraint.id,
            original_text="Halal only",
            visibility="organizer",
        )
    )
    db.flush()

    # 1. Legacy DB rows remain intact for auditability, but read_mine() normalizes to planning_only.
    mine = client.get(f"/api/trips/{trip.id}/preferences/me", headers=other_headers).json()
    assert mine["preference"]["budget_visibility"] == "planning_only"
    assert mine["constraints"][0]["visibility"] == "planning_only"
    assert db.get(Preference, legacy_pref.id).budget_visibility == "organizer"
    assert db.get(MemberConstraintPrivate, legacy_constraint.id).visibility == "organizer"

    # 2. Planner projection also conservatively normalizes legacy 'organizer' -> 'planning_only'.
    brief = planner_caps.SqlAlchemyTripFactsReader(lambda: db).read_in_session(db, trip_id=trip.id, actor_membership_id=org.id)
    other_profile = next(p for p in brief.member_preferences if p.submitted)
    assert other_profile.budget_visibility == "planning_only"
    assert other_profile.required_constraints[0].visibility == "planning_only"
    assert gi.shared_preferences(brief) == []

    # 3. New writes with 'organizer' are rejected on preferences, constraint add, and constraint patch.
    bad_pref = client.put(
        f"/api/trips/{trip.id}/preferences/me",
        headers=org_headers,
        json={
            "budget_visibility": "organizer",
            "hard_constraints_confirmation": "none",
        },
    )
    assert bad_pref.status_code == 422

    bad_add = client.post(
        f"/api/trips/{trip.id}/constraints",
        headers=org_headers,
        json={
            "kind": "walk_limit",
            "params": {"max_km_per_day": 4},
            "visibility": "organizer",
        },
    )
    assert bad_add.status_code == 422

    bad_patch = client.patch(
        f"/api/constraints/{legacy_constraint.id}",
        headers=other_headers,
        json={"visibility": "organizer"},
    )
    assert bad_patch.status_code == 422

    # 4. ConstraintPatch supports updating visibility between 'everyone' and 'planning_only'.
    ok_patch = client.patch(
        f"/api/constraints/{legacy_constraint.id}",
        headers=other_headers,
        json={"visibility": "everyone"},
    )
    assert ok_patch.status_code == 200, ok_patch.text
    assert db.get(MemberConstraintPrivate, legacy_constraint.id).visibility == "everyone"
    mine_after = client.get(f"/api/trips/{trip.id}/preferences/me", headers=other_headers).json()
    assert mine_after["constraints"][0]["visibility"] == "everyone"

    # 5. list_members() never leaks private preferences or constraints.
    roster_text = repr(pref_service.list_members(db, org))
    assert "Halal" not in roster_text
    assert "450" not in roster_text
    assert "budget_visibility" not in roster_text
