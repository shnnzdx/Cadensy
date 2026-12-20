"""Option C slice 2: itinerary revision, readiness, and early close on PostgreSQL."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.api import main as api
from app.db.itinerary_revision_trigger import FUNCTION_NAMES, TRIGGER_NAMES
from app.db.models import (
    Base,
    FinalPlanApproval,
    MemberConstraint,
    Plan,
    PlanChange,
    PlanItem,
    Preference,
    Trip,
    TripMembership,
    TimeCard,
    User,
)
from app.domain.preferences.service import PreferenceData, save_mine
from app.domain.plans.card_operations import CardCommand, CardOperation, execute_card_operations
from app.domain.trips.final_plan import (
    FinalPlanNotParticipant,
    approve_final_plan,
    lock_finalization_context,
    read_final_plan,
)
from app.domain.trips.final_validation import export_projection, validate_current_plan
from app.domain.plans.workspace_cards import initialize_workspace_cards
from tests._db_test_harness import quote_ident, require_safe_test_database_name


BACKEND_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def api_session(test_engine):
    connection = test_engine.connect()
    transaction = connection.begin()
    db = Session(bind=connection, expire_on_commit=False, future=True)
    try:
        yield db
    finally:
        db.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()


@pytest.fixture
def client(api_session: Session, monkeypatch):
    factory = sessionmaker(
        bind=api_session.connection(),
        future=True,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    monkeypatch.setattr(api, "SessionLocal", factory)
    api.app.dependency_overrides[api.get_session] = lambda: api_session
    with TestClient(api.app) as test_client:
        test_client.app_state["cadensy_test_db"] = api_session
        yield test_client
    api.app.dependency_overrides.clear()


def _revision(db: Session, plan_id: str) -> int:
    db.expire_all()
    return db.get(Plan, plan_id).itinerary_revision


def _item(db: Session, plan: Plan, title: str = "Museum") -> PlanItem:
    row = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=datetime(2026, 8, 14).date(),
        start_hour=10,
        duration_min=60,
        title=title,
        place="Chicago",
        tags=["walk"],
        dietary_tags=["none"],
        settledness="loose",
    )
    db.add(row)
    db.flush()
    return row


def _seed(db: Session):
    user = User(name="Final", email=f"final-{time.time_ns()}@example.invalid")
    db.add(user)
    db.flush()
    trip = Trip(
        name="Final",
        destination="Chicago",
        created_by_user_id=user.id,
        expected_group_size=2,
        currency="USD",
    )
    db.add(trip)
    db.flush()
    organizer = TripMembership(
        trip_id=trip.id, user_id=user.id, role="organizer", join_method="creator", status="joined"
    )
    db.add(organizer)
    db.flush()
    plan = Plan(trip_id=trip.id, currency="USD", status="active")
    db.add(plan)
    db.flush()
    return trip, organizer, plan


def test_itinerary_trigger_bumps_content_and_ignores_non_content(test_engine):
    factory = sessionmaker(bind=test_engine, expire_on_commit=False, future=True)
    with factory() as db:
        trip, _organizer, plan = _seed(db)
        other = Plan(trip_id=trip.id, currency="USD", status="active")
        db.add(other)
        db.flush()
        item = _item(db, plan)
        assert _revision(db, plan.id) == 1

        item.title = "Riverwalk"
        db.flush()
        assert _revision(db, plan.id) == 2

        item.tags = ["walk"]
        db.flush()
        assert _revision(db, plan.id) == 2
        item.tags = ["food"]
        db.flush()
        assert _revision(db, plan.id) == 3
        item.dietary_tags = ["none"]
        db.flush()
        assert _revision(db, plan.id) == 3
        item.dietary_tags = ["vegetarian"]
        db.flush()
        assert _revision(db, plan.id) == 4

        item.settledness = "booked"
        db.flush()
        assert _revision(db, plan.id) == 5

        item.plan_id = other.id
        db.flush()
        assert _revision(db, plan.id) == 6
        assert _revision(db, other.id) == 1

        db.delete(item)
        db.flush()
        assert _revision(db, other.id) == 2
        db.rollback()


def test_bulk_delete_bumps_once_per_row(test_engine):
    factory = sessionmaker(bind=test_engine, expire_on_commit=False, future=True)
    with factory() as db:
        _trip, _organizer, plan = _seed(db)
        _item(db, plan, "One")
        _item(db, plan, "Two")
        before = _revision(db, plan.id)
        db.execute(delete(PlanItem).where(PlanItem.plan_id == plan.id))
        db.flush()
        assert _revision(db, plan.id) == before + 2
        db.rollback()


def test_readiness_reasons_and_early_close(client: TestClient, api_session: Session):
    from tests.test_invites import _member_headers, _trip

    trip, organizer, participant = _trip(api_session)
    headers = _member_headers(client, organizer, trip)
    participant_headers = _member_headers(client, participant, trip)
    missing = client.get(f"/api/trips/{trip.id}/final-plan", headers=headers)
    assert missing.status_code == 200
    assert missing.json()["ready"] is False
    assert missing.json()["reasons"] == ["plan_not_active", "no_plan_items"]

    plan = Plan(trip_id=trip.id, currency="USD", status="blocked")
    api_session.add(plan)
    api_session.flush()
    blocked = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=headers,
        json={"plan_id": plan.id, "itinerary_revision": 0},
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "final_plan_not_ready"
    assert "plan_not_active" in blocked.json()["reasons"]


    plan.status = "active"
    item = _item(api_session, plan)
    initialize_workspace_cards(api_session, plan=plan)
    api_session.flush()
    revision = _revision(api_session, plan.id)
    ready = client.get(f"/api/trips/{trip.id}/final-plan", headers=headers)
    assert ready.json()["ready"] is True
    assert ready.json()["participants"]
    assert "membership_id" not in ready.json()["participants"][0]

    stale = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=headers,
        json={"plan_id": plan.id, "itinerary_revision": revision + 99},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"] == "final_plan_stale"

    first = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=headers,
        json={"plan_id": plan.id, "itinerary_revision": revision},
    )
    assert first.status_code == 200, first.text
    assert first.json()["final_plan_approved"] is False
    again = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=headers,
        json={"plan_id": plan.id, "itinerary_revision": revision},
    )
    assert again.status_code == 200
    created = client.post(f"/api/trips/{trip.id}/invite", headers=headers)
    assert created.status_code == 200
    second = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=participant_headers,
        json={"plan_id": plan.id, "itinerary_revision": revision},
    )
    assert second.status_code == 200, second.text
    assert second.json()["final_plan_approved"] is True
    closed = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=headers,
        json={"plan_id": plan.id, "itinerary_revision": revision},
    )
    assert closed.status_code == 200
    assert closed.json()["invite_closed"] is True
    joined = client.post(
        f"/api/invites/{created.json()['token']}/join",
        json={"display_name": "Late Guest"},
    )
    assert joined.status_code == 410
    assert joined.json()["detail"] == "invite_closed"
    assert (
        api_session.scalar(
            select(func.count()).select_from(TripMembership).where(TripMembership.trip_id == trip.id)
        )
        == 2
    )


def test_workspace_and_final_plan_select_same_plan_with_multiple_rows(
    client: TestClient, api_session: Session
):
    """Pin the existing first-published Plan contract across both read paths."""
    from tests.test_invites import _member_headers, _trip

    trip, organizer, _participant = _trip(api_session)
    headers = _member_headers(client, organizer, trip)
    first_inserted = Plan(
        trip_id=trip.id,
        currency="USD",
        status="active",
        created_at=datetime(2026, 8, 15, tzinfo=timezone.utc),
    )
    first_published = Plan(
        trip_id=trip.id,
        currency="USD",
        status="active",
        created_at=datetime(2026, 8, 14, tzinfo=timezone.utc),
    )
    api_session.add(first_inserted)
    api_session.flush()
    api_session.add(first_published)
    api_session.flush()

    workspace = client.get(f"/api/trips/{trip.id}/plans/current", headers=headers)
    final_plan = client.get(f"/api/trips/{trip.id}/final-plan", headers=headers)

    assert workspace.status_code == 200
    assert final_plan.status_code == 200
    assert workspace.json()["plan_id"] == first_published.id
    assert final_plan.json()["plan_id"] == first_published.id


def test_version_bound_approval_and_export_use_only_current_plan(
    client: TestClient, api_session: Session
):
    from tests.test_invites import _member_headers, _trip

    trip, organizer, participant = _trip(api_session)
    organizer_headers = _member_headers(client, organizer, trip)
    participant_headers = _member_headers(client, participant, trip)
    current = Plan(
        trip_id=trip.id,
        currency="USD",
        status="active",
        created_at=datetime(2026, 8, 14, tzinfo=timezone.utc),
    )
    replacement = Plan(
        trip_id=trip.id,
        currency="USD",
        status="active",
        created_at=datetime(2026, 8, 15, tzinfo=timezone.utc),
    )
    api_session.add_all([current, replacement])
    api_session.flush()
    current_item = _item(api_session, current, "<Museum & Park>")
    initialize_workspace_cards(api_session, plan=current)
    _item(api_session, replacement, "Wrong plan")
    initialize_workspace_cards(api_session, plan=replacement)
    api_session.flush()
    revision = _revision(api_session, current.id)

    status = client.get(f"/api/trips/{trip.id}/final-plan", headers=organizer_headers)
    assert status.status_code == 200
    assert status.json()["plan_id"] == current.id
    assert status.json()["validation"] is None
    assert client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers).status_code == 409

    wrong_plan = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=organizer_headers,
        json={"plan_id": replacement.id, "itinerary_revision": revision},
    )
    assert wrong_plan.status_code == 409
    assert wrong_plan.json()["detail"] == "final_plan_stale"
    current_status = client.get(f"/api/trips/{trip.id}/final-plan", headers=organizer_headers)
    assert current_status.json()["plan_id"] == current.id
    assert current_status.json()["itinerary_revision"] == revision

    approved_a = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=organizer_headers,
        json={"plan_id": current.id, "itinerary_revision": revision},
    )
    assert approved_a.status_code == 200, approved_a.text
    assert approved_a.json()["approval_complete"] is False
    invite = client.post(f"/api/trips/{trip.id}/invite", headers=organizer_headers)
    assert invite.status_code == 200, invite.text
    validation = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=organizer_headers).json()
    assert validation["validation_status"] == "passed" and not validation["approval_complete"]
    assert client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers).status_code == 409
    approved_b = client.post(
        f"/api/trips/{trip.id}/final-plan/approve",
        headers=participant_headers,
        json={"plan_id": current.id, "itinerary_revision": revision},
    )
    assert approved_b.status_code == 200
    assert approved_b.json()["approval_complete"] is True

    exported = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers)
    assert exported.status_code == 200, exported.text
    assert exported.json()["filename"] == f"itinerary-{current.id}-r{revision}.html"
    assert "&lt;Museum &amp; Park&gt;" in exported.json()["html"]
    assert "Wrong plan" not in exported.json()["html"]
    first_close_at = api_session.get(Trip, trip.id).final_plan_approved_at
    assert first_close_at is not None

    current_item.title = "Edited after approval"
    api_session.flush()
    stale_export = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers)
    assert stale_export.status_code == 409
    assert stale_export.json()["detail"] == "final_approval_pending"

    new_revision = _revision(api_session, current.id)
    for member_headers in (organizer_headers, participant_headers):
        reapproved = client.post(
            f"/api/trips/{trip.id}/final-plan/approve",
            headers=member_headers,
            json={"plan_id": current.id, "itinerary_revision": new_revision},
        )
        assert reapproved.status_code == 200, reapproved.text
        assert reapproved.json()["invite_closed"] is True
    current_status = client.get(f"/api/trips/{trip.id}/final-plan", headers=organizer_headers)
    assert current_status.json()["approval_complete"] is True
    assert current_status.json()["invite_closed"] is True
    assert datetime.fromisoformat(current_status.json()["final_plan_approved_at"]) == first_close_at
    reexported = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers)
    assert reexported.status_code == 200, reexported.text
    assert reexported.json()["filename"] == f"itinerary-{current.id}-r{new_revision}.html"
    assert "Edited after approval" in reexported.json()["html"]
    joined_after_close = client.post(
        f"/api/invites/{invite.json()['token']}/join",
        json={"display_name": "Too Late"},
    )
    assert joined_after_close.status_code == 410
    assert joined_after_close.json()["detail"] == "invite_closed"


def test_h32_required_place_final_validation_needs_current_verified_binding(client, api_session):
    from tests.test_invites import _member_headers, _trip
    from app.agents.planner_agent.preference_projection import (
        required_place_binding_key, required_place_item_identity,
    )

    trip, organizer, participant = _trip(api_session)
    organizer_headers = _member_headers(client, organizer, trip)
    participant_headers = _member_headers(client, participant, trip)
    alias = "PrivateRequestedAliasCanary"
    response = client.put(f"/api/trips/{trip.id}/preferences/me", headers=participant_headers,
        json={"hard_constraints_confirmation": "none", "place_requests": [
            {"name": alias, "intent": "must_visit"},
            {"name": "OptionalPlaceCanary", "intent": "prefer_to_visit"},
        ]})
    assert response.status_code == 200, response.text
    plan = Plan(trip_id=trip.id, currency="USD", status="active",
        planning_publication={"version": 2, "participant_count": 2, "required_budget": False,
            "opening_hours_required": False, "required_hours_item_ids": []})
    api_session.add(plan)
    api_session.flush()
    item = PlanItem(plan_id=plan.id, day_index=1, day_date=trip.preferred_start_date,
        start_hour=10, duration_min=60, title="Verified Museum", place="10 Example Street, Chicago",
        lat=41.81, lng=-87.62, source="verified", settledness="loose",
        planning_evidence={"place_id": "test-place-id", "opening_hours": {"required": False}})
    api_session.add(item)
    api_session.flush()
    initialize_workspace_cards(api_session, plan=plan)
    api_session.flush()
    validate_url = f"/api/trips/{trip.id}/final-plan/validate"
    approve_url = f"/api/trips/{trip.id}/final-plan/approve"
    export_url = f"/api/trips/{trip.id}/final-plan/export"

    def assert_required_place_blocked():
        response = client.get(validate_url, headers=organizer_headers)
        assert response.status_code == 200, response.text
        assert response.json()["validation_status"] == "blocked"
        problems = [i for i in response.json()["blocking_issues"] if i["code"] == "required_place_unverified"]
        assert len(problems) == 1 and problems[0]["affected_card_ids"] == []
        assert alias not in response.text and participant.id not in response.text and item.id not in str(problems)
        revision = _revision(api_session, plan.id)
        assert client.post(approve_url, headers=organizer_headers,
            json={"plan_id": plan.id, "itinerary_revision": revision}).status_code == 409
        assert client.get(export_url, headers=organizer_headers).status_code == 409

    # A named request cannot pass with even a verified place if evidence has no
    # request-to-place match. Simulate the authoritative publication binding.
    assert_required_place_blocked()
    bindings = {required_place_binding_key(alias): {
        "item_id": item.id, "place_id": "test-place-id", "identity": required_place_item_identity(item),
    }}
    plan.planning_publication = {**plan.planning_publication, "required_place_bindings": bindings}
    api_session.flush()
    booking_url = f"/api/plans/items/{item.id}/booking"
    assert client.patch(booking_url, headers=participant_headers, json={"booked": True}).status_code == 403
    assert client.patch(booking_url, headers=organizer_headers, json={"booked": True}).status_code == 200
    assert api_session.get(PlanItem, item.id).settledness == "booked"
    response = client.get(validate_url, headers=organizer_headers)
    assert response.status_code == 200, response.text
    assert response.json()["validation_status"] == "passed", response.text
    revision = _revision(api_session, plan.id)
    for headers in (organizer_headers, participant_headers):
        response = client.post(approve_url, headers=headers,
            json={"plan_id": plan.id, "itinerary_revision": revision})
        assert response.status_code == 200, response.text
    assert client.get(export_url, headers=organizer_headers).status_code == 200

    # The verified binding does not survive a replacement; even copying the
    # requested name onto a manual item cannot make it a verified place.
    assert client.patch(booking_url, headers=organizer_headers, json={"booked": False}).status_code == 200
    item = api_session.get(PlanItem, item.id)
    item.title = alias
    api_session.flush()
    assert_required_place_blocked()


@pytest.mark.parametrize("extra_obligation", [None, "budget", "hours"])
def test_final_validation_accepts_adjacent_and_blocks_known_overlap(
    client: TestClient, api_session: Session, extra_obligation
):
    from tests.test_invites import _member_headers, _trip

    trip, organizer, _participant = _trip(api_session)
    headers = _member_headers(client, organizer, trip)
    from tests.test_invites import _member_headers as member_headers
    participant = api_session.scalar(
        select(TripMembership).where(
            TripMembership.trip_id == trip.id,
            TripMembership.id != organizer.id,
        )
    )
    assert participant is not None
    participant_headers = member_headers(client, participant, trip)
    plan = Plan(trip_id=trip.id, currency="USD", status="active")
    api_session.add(plan)
    api_session.flush()
    _item(api_session, plan, "First")
    _item(api_session, plan, "Second")
    initialize_workspace_cards(api_session, plan=plan)
    time_cards = list(
        api_session.scalars(
            select(TimeCard).where(TimeCard.plan_id == plan.id).order_by(TimeCard.position_key)
        ).all()
    )
    assert len(time_cards) == 2
    time_cards[0].time_value = 10.0
    time_cards[1].time_value = 11.0
    api_session.flush()
    revision = _revision(api_session, plan.id)

    for member_headers_value in (headers, participant_headers):
        approved = client.post(
            f"/api/trips/{trip.id}/final-plan/approve",
            headers=member_headers_value,
            json={"plan_id": plan.id, "itinerary_revision": revision},
        )
        assert approved.status_code == 200, approved.text

    adjacent = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=headers)
    assert adjacent.status_code == 200
    assert adjacent.json()["validation_status"] == "passed"

    time_cards[1].time_value = 10.5
    if extra_obligation:
        plan.planning_publication = {"version": 2, "participant_count": 2,
            "required_budget": extra_obligation == "budget",
            "required_hours_item_ids": [],
            "opening_hours_required": extra_obligation == "hours"}
    api_session.flush()
    revision = _revision(api_session, plan.id)
    for member_headers_value in (headers, participant_headers):
        approved = client.post(
            f"/api/trips/{trip.id}/final-plan/approve",
            headers=member_headers_value,
            json={"plan_id": plan.id, "itinerary_revision": revision},
        )
        assert approved.status_code == 409, approved.text
    overlapping = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=headers)
    assert overlapping.status_code == 200
    assert overlapping.json()["validation_status"] == "blocked"
    assert any(i["code"] == "schedule_overlap" for i in overlapping.json()["blocking_issues"])
    from app.domain.trips.final_validation import validate_current_plan
    validation = validate_current_plan(api_session, trip, plan)
    assert validation["validation_status"] == "blocked"
    codes = {issue["code"] for issue in validation["blocking_issues"]}
    assert "schedule_overlap" in codes
    if extra_obligation == "budget":
        assert "trip_total_unknown" in codes
    if extra_obligation == "hours":
        assert "opening_hours_unverified" in codes


def test_final_validation_enforces_inclusive_trip_dates_and_activity_day_end(
    api_session: Session,
):
    from tests.test_invites import _trip

    trip, _organizer, _participant = _trip(api_session)
    plan = Plan(trip_id=trip.id, currency="USD", status="active")
    api_session.add(plan)
    api_session.flush()
    item = _item(api_session, plan)
    item.duration_min = 30
    initialize_workspace_cards(api_session, plan=plan)
    time_card = api_session.scalar(select(TimeCard).where(TimeCard.plan_id == plan.id))
    assert time_card is not None
    time_card.time_value = 23.5
    api_session.flush()

    result = validate_current_plan(api_session, trip, plan)
    assert result["validation_status"] == "passed"
    assert not any(issue["code"] == "activity_end_outside_day" for issue in result["issues"])
    assert not any(issue["code"] == "invalid_date_bounds" for issue in result["issues"])

    item.duration_min = 31
    api_session.flush()
    result = validate_current_plan(api_session, trip, plan)
    assert any(issue["code"] == "activity_end_outside_day" for issue in result["blocking_issues"])

    item.duration_min = 30
    item.day_date = trip.preferred_end_date
    time_card.day_date = trip.preferred_end_date
    api_session.flush()
    result = validate_current_plan(api_session, trip, plan)
    assert not any(issue["code"] == "invalid_date_bounds" for issue in result["issues"])

    item.day_date = trip.preferred_start_date - timedelta(days=1)
    time_card.day_date = item.day_date
    api_session.flush()
    result = validate_current_plan(api_session, trip, plan)
    assert any(issue["code"] == "invalid_date_bounds" for issue in result["blocking_issues"])


def test_required_walking_limit_fails_closed_but_optional_unknowns_are_warnings(
    api_session: Session,
):
    from tests.test_invites import _trip

    trip, organizer, _participant = _trip(api_session)
    plan = Plan(trip_id=trip.id, currency="USD", status="active")
    api_session.add(plan)
    api_session.flush()
    item = _item(api_session, plan)
    item.duration_min = None
    item.price_per_person = None
    item.place = ""
    initialize_workspace_cards(api_session, plan=plan)
    api_session.add(MemberConstraint(
        trip_membership_id=organizer.id,
        kind="walk_limit",
        importance="required",
        params={"max_km_per_day": 3.0},
    ))
    api_session.flush()

    result = validate_current_plan(api_session, trip, plan)
    missing = {issue["code"] for issue in result["missing_required_evidence"]}
    warnings = {issue["code"] for issue in result["warnings"]}
    assert "walking_distance_unknown" in missing
    walking_issue = next(issue for issue in result["blocking_issues"] if issue["code"] == "walking_distance_unknown")
    assert walking_issue["day_date"] == item.day_date.isoformat()
    assert item.id in walking_issue["affected_card_ids"]
    assert {"optional_duration_unknown", "optional_price_unknown", "optional_place_missing"} <= warnings
    assert not (warnings & missing)


def test_export_rechecks_current_membership_and_required_constraints(
    client: TestClient,
    api_session: Session,
):
    from tests.test_invites import _member_headers, _trip

    trip, organizer, participant = _trip(api_session)
    organizer_headers = _member_headers(client, organizer, trip)
    participant_headers = _member_headers(client, participant, trip)
    plan = Plan(trip_id=trip.id, currency="USD", status="active")
    api_session.add(plan)
    api_session.flush()
    _item(api_session, plan, "Export gate")
    initialize_workspace_cards(api_session, plan=plan)
    api_session.flush()
    revision = _revision(api_session, plan.id)
    for headers in (organizer_headers, participant_headers):
        approved = client.post(
            f"/api/trips/{trip.id}/final-plan/approve",
            headers=headers,
            json={"plan_id": plan.id, "itinerary_revision": revision},
        )
        assert approved.status_code == 200, approved.text
    assert client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers).status_code == 200

    late_user = User(
        name="New current participant",
        email=f"final-plan-member-{time.time_ns()}@example.invalid",
    )
    api_session.add(late_user)
    api_session.flush()
    late_membership = TripMembership(
        trip_id=trip.id,
        user_id=late_user.id,
        role="participant",
        join_method="invite_account",
        status="joined",
    )
    api_session.add(late_membership)
    api_session.flush()
    roster_status = client.get(f"/api/trips/{trip.id}/final-plan", headers=organizer_headers)
    assert roster_status.json()["approval_complete"] is False
    roster_blocked_export = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers)
    assert roster_blocked_export.status_code == 409
    assert roster_blocked_export.json()["detail"] == "final_approval_pending"

    late_membership.status = "removed"
    api_session.add(MemberConstraint(
        trip_membership_id=organizer.id,
        kind="time_window",
        importance="required",
        params={"latest_hour": 9.0},
    ))
    api_session.flush()
    constrained = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=organizer_headers)
    assert constrained.json()["approval_complete"] is True
    assert any(issue["code"] == "time_window" for issue in constrained.json()["blocking_issues"])
    constraint_blocked_export = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers)
    assert constraint_blocked_export.status_code == 409
    assert constraint_blocked_export.json()["detail"] == "final_validation_blocked"


def test_finalization_snapshot_serializes_before_a_concurrent_card_mutation(test_engine):
    factory = sessionmaker(bind=test_engine, expire_on_commit=False, future=True)
    with factory.begin() as db:
        trip, organizer, plan = _seed(db)
        participant_user = User(
            name="Finalization Concurrent Member",
            email=f"finalization-concurrent-{time.time_ns()}@example.invalid",
        )
        db.add(participant_user)
        db.flush()
        participant = TripMembership(
            trip_id=trip.id,
            user_id=participant_user.id,
            role="participant",
            join_method="invite_account",
            status="joined",
        )
        db.add(participant)
        db.flush()
        item = _item(db, plan, "Authoritative title")
        initialize_workspace_cards(db, plan=plan)
        db.flush()
        db.refresh(plan)
        revision = plan.itinerary_revision
        for membership in (organizer, participant):
            db.add(FinalPlanApproval(
                trip_id=trip.id,
                membership_id=membership.id,
                bound_plan_id=plan.id,
                bound_itinerary_revision=revision,
                approved_at=datetime.now(timezone.utc),
            ))
        db.flush()
        trip_id, plan_id, item_id = trip.id, plan.id, item.id
        actor_id = organizer.id
        expected_version = item.card_version
        owner_user_id = trip.created_by_user_id
        participant_user_id = participant_user.id

    finalization_db = factory()
    outcome: dict[str, object] = {}

    def mutate_card() -> None:
        try:
            with factory.begin() as db:
                result = execute_card_operations(db, CardCommand(
                    plan_id=plan_id,
                    actor_membership_id=actor_id,
                    idempotency_key=f"concurrent-final-{time.time_ns()}",
                    operations=(CardOperation(
                        action="replace_activity_card",
                        card_id=item_id,
                        expected_version=expected_version,
                        patch={"title": "Mutation committed after export read"},
                    ),),
                ))
                outcome["result"] = result.payload
        except BaseException as exc:  # noqa: BLE001
            outcome["error"] = exc

    worker = threading.Thread(target=mutate_card)
    try:
        member = finalization_db.get(TripMembership, actor_id)
        assert member is not None
        trip, _current, plan, status = lock_finalization_context(finalization_db, trip_id, member)
        assert status["approval_complete"] is True
        assert status["validation"]["validation_status"] == "passed"
        projection, activities, _times = export_projection(finalization_db, plan)
        assert projection.activities
        assert activities[0].title == "Authoritative title"

        worker.start()
        waiting = _wait_for_trip_row_lock(test_engine)
        assert "for update" in waiting
        assert "error" not in outcome
        finalization_db.commit()
        worker.join(15)
        assert not worker.is_alive()
        assert "error" not in outcome, outcome.get("error")
        assert outcome["result"]["results"][0]["card_version"] == expected_version + 1

        with factory() as db:
            refreshed_plan = db.get(Plan, plan_id)
            refreshed_item = db.get(PlanItem, item_id)
            current_status = read_final_plan(db, trip_id, db.get(TripMembership, actor_id))
            assert refreshed_item.title == "Mutation committed after export read"
            assert refreshed_plan.itinerary_revision > revision
            assert current_status["approval_complete"] is False
    finally:
        if finalization_db.in_transaction():
            finalization_db.rollback()
        finalization_db.close()
        if worker.is_alive():
            worker.join(15)
        with test_engine.begin() as connection:
            connection.execute(text("DELETE FROM mutation_idempotency WHERE trip_id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM plan_change WHERE plan_id = :plan"), {"plan": plan_id})
            connection.execute(text("DELETE FROM final_plan_approval WHERE trip_id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM time_card WHERE plan_id = :plan"), {"plan": plan_id})
            connection.execute(text("DELETE FROM plan_item WHERE plan_id = :plan"), {"plan": plan_id})
            connection.execute(text("DELETE FROM plan WHERE id = :plan"), {"plan": plan_id})
            connection.execute(text("DELETE FROM trip_membership WHERE trip_id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM trip WHERE id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM user_account WHERE id = :user"), {"user": owner_user_id})
            connection.execute(text("DELETE FROM user_account WHERE id = :user"), {"user": participant_user_id})


def _database_url(suffix: str) -> URL:
    source_url = make_url(os.environ["TEST_DATABASE_URL"])
    database = f"{source_url.database}_{suffix}"
    require_safe_test_database_name(database)
    return source_url.set(database=database)


def _recreate(url: URL) -> None:
    admin = create_engine(url.set(database="postgres"), future=True, isolation_level="AUTOCOMMIT")
    database = quote_ident(url.database or "")
    try:
        with admin.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :database AND pid <> pg_backend_pid()"
                ),
                {"database": url.database},
            )
            connection.execute(text(f"DROP DATABASE IF EXISTS {database}"))
            connection.execute(
                text(f"CREATE DATABASE {database} TEMPLATE template0 ENCODING 'UTF8'")
            )
    finally:
        admin.dispose()


def _defs(engine) -> dict[str, str]:
    found = {}
    with engine.connect() as connection:
        for name in FUNCTION_NAMES:
            found[f"fn:{name}"] = connection.execute(
                text("SELECT pg_get_functiondef(p.oid) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public' AND p.proname = :name"),
                {"name": name},
            ).scalar_one()
        for trigger, table in TRIGGER_NAMES:
            found[f"tg:{trigger}"] = connection.execute(
                text("SELECT pg_get_triggerdef(t.oid) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid WHERE c.relname = :table AND t.tgname = :name"),
                {"table": table, "name": trigger},
            ).scalar_one()
    return {key: " ".join(value.split()) for key, value in found.items()}


def test_alembic_and_create_all_trigger_definitions_match():
    alembic_url = _database_url("option_c_alembic_test")
    create_url = _database_url("option_c_create_all_test")
    _recreate(alembic_url)
    _recreate(create_url)
    environment = os.environ.copy()
    environment.update(
        {
            "DATABASE_URL": alembic_url.render_as_string(hide_password=False),
            "DISABLE_SCHEDULER": "1",
        }
    )
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    create_engine_obj = create_engine(create_url, future=True)
    alembic_engine = create_engine(alembic_url, future=True)
    try:
        Base.metadata.create_all(create_engine_obj)
        assert _defs(alembic_engine) == _defs(create_engine_obj)
    finally:
        create_engine_obj.dispose()
        alembic_engine.dispose()


def _wait_for_lock(engine, needle: str) -> str:
    deadline = time.time() + 5
    seen: list[str] = []
    while time.time() < deadline:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT pid, wait_event_type, state, left(query, 180) "
                    "FROM pg_stat_activity WHERE datname = current_database() "
                    "AND pid <> pg_backend_pid()"
                )
            ).all()
            seen = [f"{row[0]} {row[1]} {row[2]} {row[3]}" for row in rows]
            query = connection.execute(
                text(
                    "SELECT query FROM pg_stat_activity "
                    "WHERE wait_event_type = 'Lock' AND query ILIKE :needle "
                    "AND pid <> pg_backend_pid()"
                ),
                {"needle": f"%{needle}%"},
            ).scalar()
        if query:
            return query
        time.sleep(0.05)
    raise AssertionError(f"no session waited on {needle}; activity={seen}")


def _wait_for_trip_row_lock(engine) -> str:
    """Return the waiting query that locks the trip row, not a membership read."""

    deadline = time.time() + 5
    seen: list[str] = []
    while time.time() < deadline:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT query FROM pg_stat_activity "
                    "WHERE wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
                )
            ).all()
            seen = [" ".join((row[0] or "").split())[:240] for row in rows]
            for row in rows:
                compact = " ".join((row[0] or "").split()).lower()
                if "from trip" in compact and "for update" in compact and "trip_membership" not in compact:
                    return compact
        time.sleep(0.05)
    raise AssertionError(f"approve did not wait on the trip row lock; activity={seen}")


def test_approve_waiting_on_the_trip_lock_rejects_a_removed_member(test_engine):
    """A removal that commits while approve waits must not write an approval."""

    factory = sessionmaker(bind=test_engine, expire_on_commit=False, future=True)
    with factory.begin() as db:
        trip, organizer, plan = _seed(db)
        _item(db, plan)
        trip_id = trip.id
        plan_id = plan.id
        membership_id = organizer.id
        user_id = trip.created_by_user_id
        revision = plan.itinerary_revision

    holder = test_engine.connect()
    transaction = holder.begin()
    holder.execute(text("SELECT id FROM trip WHERE id = :id FOR UPDATE"), {"id": trip_id})
    outcome: dict[str, object] = {}

    def _approve() -> None:
        try:
            with factory() as db:
                db.execute(text("SET LOCAL lock_timeout = '8s'"))
                membership = db.get(TripMembership, membership_id)
                assert membership is not None
                assert membership.status == "joined"
                outcome["result"] = approve_final_plan(db, trip_id, membership, plan_id, revision)
                db.commit()
        except BaseException as exc:  # noqa: BLE001
            outcome["error"] = exc

    worker = threading.Thread(target=_approve)
    try:
        worker.start()
        waiting = _wait_for_trip_row_lock(test_engine)
        assert "from trip where" in waiting
        holder.execute(
            text("UPDATE trip_membership SET status = 'removed' WHERE id = :id"),
            {"id": membership_id},
        )
        transaction.commit()
        worker.join(15)
        assert worker.is_alive() is False
        assert isinstance(outcome.get("error"), FinalPlanNotParticipant)
        assert str(outcome["error"]) == "Only a current participant can approve the final plan"
        assert "result" not in outcome
        with factory() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(FinalPlanApproval)
                    .where(FinalPlanApproval.membership_id == membership_id)
                )
                == 0
            )
    finally:
        if transaction.is_active:
            transaction.rollback()
        holder.close()
        worker.join(15)
        with test_engine.begin() as connection:
            connection.execute(text("DELETE FROM final_plan_approval WHERE trip_id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM plan_item WHERE plan_id = :plan"), {"plan": plan_id})
            connection.execute(text("DELETE FROM plan WHERE trip_id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM trip_membership WHERE trip_id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM trip WHERE id = :trip"), {"trip": trip_id})
            connection.execute(text("DELETE FROM user_account WHERE id = :user"), {"user": user_id})


def test_n3_n4_and_n5a_wait_on_the_trip_lock_without_deadlock(test_engine):
    factory = sessionmaker(bind=test_engine, expire_on_commit=False, future=True)
    with factory.begin() as db:
        trip, organizer, plan = _seed(db)
        item = _item(db, plan)
        trip_id = trip.id
        plan_id = plan.id
        item_id = item.id
        membership_id = organizer.id

    holder = test_engine.connect()
    transaction = holder.begin()
    holder.execute(text("SELECT id FROM trip WHERE id = :id FOR UPDATE"), {"id": trip_id})
    errors: list[BaseException] = []

    def _insert_item() -> None:
        connection = test_engine.connect()
        try:
            with connection.begin():
                connection.execute(text("SET lock_timeout = '8s'"))
            with connection.begin():
                connection.execute(
                    text(
                            "INSERT INTO plan_item (id, plan_id, day_index, day_date, position_key, start_hour, "
                            "title, place, tags, dietary_tags, is_meal, settledness, source, created_at) "
                        "VALUES ('n3item00000000000000000000000001', :plan, 1, DATE '2026-08-15', "
                            "'a0', 11, 'Insert', 'Chicago', '[]'::json, '[]'::json, false, 'loose', 'mock', now())"
                    ),
                    {"plan": plan_id},
                )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    def _insert_change() -> None:
        connection = test_engine.connect()
        try:
            with connection.begin():
                connection.execute(text("SET lock_timeout = '8s'"))
            with connection.begin():
                connection.execute(
                    text(
                        "INSERT INTO plan_change (id, plan_id, plan_item_id, origin, patch, applied_at) "
                        "VALUES ('n4change0000000000000000000001', :plan, :item, 'notice', '{}'::json, now())"
                    ),
                    {"plan": plan_id, "item": item_id},
                )
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            connection.close()

    def _save_preferences() -> None:
        try:
            with factory() as db:
                db.execute(text("SET lock_timeout = '8s'"))
                membership = db.get(TripMembership, membership_id)
                save_mine(
                    db,
                    membership,
                    PreferenceData(preferred_start_date=datetime(2026, 8, 14).date(), hard_constraints_confirmation="none"),
                )
                db.commit()
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    item_thread = threading.Thread(target=_insert_item)
    item_thread.start()
    item_thread.join(0.4)
    if not item_thread.is_alive():
        raise AssertionError(errors)
    _wait_for_lock(test_engine, "INSERT INTO plan_item")
    change_thread = threading.Thread(target=_insert_change)
    change_thread.start()
    _wait_for_lock(test_engine, "INSERT INTO plan_change")
    preference_thread = threading.Thread(target=_save_preferences)
    preference_thread.start()
    waiting = _wait_for_lock(test_engine, "FOR KEY SHARE")
    assert "trip" in waiting.lower()
    transaction.commit()
    holder.close()
    item_thread.join(15)
    change_thread.join(15)
    preference_thread.join(15)
    assert errors == []
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(Preference).where(Preference.trip_membership_id == membership_id)) == 1
    with test_engine.begin() as connection:
        connection.execute(text("DELETE FROM activation_event WHERE trip_id = :trip"), {"trip": trip_id})
        connection.execute(text("DELETE FROM plan_change WHERE plan_id = :plan"), {"plan": plan_id})
        connection.execute(text("DELETE FROM preference WHERE trip_membership_id = :member"), {"member": membership_id})
        connection.execute(text("DELETE FROM plan_item WHERE plan_id = :plan"), {"plan": plan_id})
        connection.execute(text("DELETE FROM plan WHERE trip_id = :trip"), {"trip": trip_id})
        connection.execute(text("DELETE FROM trip_membership WHERE trip_id = :trip"), {"trip": trip_id})
        user_id = connection.execute(
            text("SELECT created_by_user_id FROM trip WHERE id = :trip"),
            {"trip": trip_id},
        ).scalar_one()
        connection.execute(text("DELETE FROM trip WHERE id = :trip"), {"trip": trip_id})
        connection.execute(text("DELETE FROM user_account WHERE id = :user"), {"user": user_id})
