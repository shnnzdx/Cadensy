"""Activation events: dedup, rollback, isolation, privacy, and decision mapping."""

from __future__ import annotations

import hashlib
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.api import main as api
from app.db.models import (
    ActivationEvent,
    InviteLink,
    PlanItem,
    Preference,
    Trip,
    TripMembership,
    User,
)
from app.domain import auth
from app.domain.analytics import activation
from app.domain.analytics.activation import ActivationEventRejected
from app.domain.constraints.types import Classification
from app.domain.constraints.types import Path as DecisionPath
from app.domain.plans import booking as plan_booking
from app.domain.plans import generator
from app.domain.preferences import service as pref_service
from app.domain.trips import service as trip_service

FUNNEL_SQL = (
    Path(__file__).resolve().parents[1] / "analytics" / "activation_funnel.sql"
).read_text(encoding="utf-8")


def _events(db: Session, name: str | None = None, trip_id: str | None = None) -> list[ActivationEvent]:
    query = select(ActivationEvent)
    if name is not None:
        query = query.where(ActivationEvent.event_name == name)
    if trip_id is not None:
        query = query.where(ActivationEvent.trip_id == trip_id)
    return list(db.scalars(query.order_by(ActivationEvent.occurred_at, ActivationEvent.dedup_key)))


def _user(db: Session, name: str = "Mia") -> User:
    user = User(name=name, email=f"{name.lower()}-{uuid4().hex}@example.com")
    db.add(user)
    db.flush()
    return user


def _create(db: Session, user: User | None = None):
    owner = user or _user(db)
    created = trip_service.create_trip(
        db,
        owner,
        trip_service.TripCreateData(
            name="Activation trip",
            destination="Chicago",
            preferred_start_date=date(2026, 8, 14),
            preferred_end_date=date(2026, 8, 17),
            expected_group_size=4,
            currency="USD",
        ),
    )
    db.flush()
    return created


def _invite_row(db: Session, trip_id: str, raw: str) -> InviteLink:
    db.execute(
        update(InviteLink)
        .where(InviteLink.trip_id == trip_id, InviteLink.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc), is_primary=False)
    )
    invite = InviteLink(
        trip_id=trip_id,
        token_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
        is_primary=False,
    )
    db.add(invite)
    db.flush()
    return invite


def _guest(db: Session, trip_id: str, name: str) -> TripMembership:
    membership = TripMembership(
        trip_id=trip_id,
        guest_display_name=name,
        role="participant",
        join_method="invite_guest",
        status="joined",
    )
    db.add(membership)
    db.flush()
    return membership




def _options(title: str = "Approved Group Choice ZZZ") -> list[dict]:
    return [
        {"id": "keep", "title": "Keep current"},
        {"id": "requested", "title": title, "patch": {"title": title}},
    ]


@pytest.fixture
def api_session(test_engine):
    connection = test_engine.connect()
    transaction = connection.begin()
    session = sessionmaker(bind=connection, future=True, join_transaction_mode="create_savepoint")()
    try:
        yield session
    finally:
        session.close()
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


def test_activation_event_dedup_on_retry(db: Session):
    created = _create(db)
    activation.record_trip_created(
        db, trip_id=created.trip.id, membership_id=created.membership.id
    )
    db.flush()

    assert len(_events(db, "trip_created", created.trip.id)) == 1


def test_activation_event_rolls_back_with_business_action(db: Session):
    user = _user(db)
    nested = db.begin_nested()
    created = _create(db, user)
    trip_id = created.trip.id
    nested.rollback()

    assert _events(db, "trip_created", trip_id) == []
    assert db.get(Trip, trip_id) is None

    created = _create(db, user)
    db.flush()
    assert len(_events(db, "trip_created", created.trip.id)) == 1


def test_activation_events_are_isolated_across_trips(db: Session):
    first = _create(db)
    second = _create(db)
    with pytest.raises(ActivationEventRejected):
        activation.record_activation_event(
            db,
            event_name="preferences_submitted",
            trip_id=first.trip.id,
            membership_id=second.membership.id,
            actor_kind="account",
            dedup_key=f"preferences_submitted:{second.membership.id}",
        )

    assert _events(db, trip_id=first.trip.id) == [
        event for event in _events(db, trip_id=first.trip.id) if event.event_name == "trip_created"
    ]
    assert all(event.trip_id == first.trip.id for event in _events(db, trip_id=first.trip.id))
    assert all(event.membership_id in {None, first.membership.id} for event in _events(db, trip_id=first.trip.id))


def test_activation_event_rows_and_logs_exclude_sensitive_fields(db: Session, caplog):
    created = _create(db)
    sentinel = "leak-token-not-stored@example.com"
    caplog.set_level(logging.DEBUG)
    with pytest.raises(ActivationEventRejected):
        activation.record_activation_event(
            db,
            event_name="member_joined",
            trip_id=created.trip.id,
            membership_id=created.membership.id,
            invite_id=None,
            actor_kind="account",
            dedup_key=f"member_joined:{created.membership.id}",
            metadata={
                "join_method": "invite_account",
                "email": sentinel,
                "token": "raw-invite-token",
                "original_text": "private constraint",
                "ideal_budget": "800",
            },
        )

    blob = " ".join(
        f"{event.event_name} {event.dedup_key} {event.event_metadata}"
        for event in _events(db)
    )
    assert sentinel not in blob
    assert "raw-invite-token" not in blob
    assert "private constraint" not in blob
    assert sentinel not in caplog.text
    assert "raw-invite-token" not in caplog.text

    with pytest.raises(IntegrityError):
        with db.begin_nested():
            db.execute(
                text(
                    """
                    INSERT INTO activation_event (
                        id, event_name, trip_id, actor_kind, occurred_at, dedup_key, metadata
                    ) VALUES (
                        :id, 'trip_created', :trip_id, 'system', now(), :dedup_key,
                        CAST(:metadata AS jsonb)
                    )
                    """
                ),
                {
                    "id": uuid4().hex,
                    "trip_id": created.trip.id,
                    "dedup_key": f"trip_created:privacy:{created.trip.id}",
                    "metadata": '{"email":"hidden@example.com"}',
                },
            )


def test_invite_sent_is_not_emitted(db: Session):
    created = _create(db)
    with pytest.raises(ActivationEventRejected):
        activation.record_activation_event(
            db,
            event_name="invite_sent",
            trip_id=created.trip.id,
            actor_kind="system",
            dedup_key=f"invite_sent:{created.trip.id}",
        )
    assert _events(db, "invite_sent") == []


def test_invite_opened_dedup_without_browser_id(db: Session, client: TestClient, api_session: Session):
    created = _create(api_session)
    user = api_session.get(User, created.membership.user_id)
    user.password_hash = auth.hash_password("correct-horse")
    api_session.flush()
    login = client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "correct-horse"},
    )
    assert login.status_code == 200
    headers = {
        "Authorization": f"Bearer {login.json()['token']}",
        "X-Trip-Id": created.trip.id,
        "X-Membership-Id": created.membership.id,
    }
    created_invite = client.post(f"/api/trips/{created.trip.id}/invite", headers=headers)
    assert created_invite.status_code == 200
    token = created_invite.json()["token"]

    assert client.get(f"/api/invites/{token}").status_code == 200
    assert client.get(f"/api/invites/{token}").status_code == 200
    anonymous = _events(api_session, "invite_opened", created.trip.id)
    assert len(anonymous) == 1
    assert anonymous[0].dedup_key == f"invite_opened:{created_invite.json()['invite_id']}"
    assert anonymous[0].event_metadata == {"auth_state": "anonymous"}
    assert token not in anonymous[0].dedup_key
    assert token not in str(anonymous[0].event_metadata)

    authed = client.get(f"/api/invites/{token}", headers={"Authorization": f"Bearer {login.json()['token']}"})
    assert authed.status_code == 200
    client.get(f"/api/invites/{token}", headers={"Authorization": f"Bearer {login.json()['token']}"})
    opened = _events(api_session, "invite_opened", created.trip.id)
    assert len(opened) == 2
    assert {event.dedup_key for event in opened} == {
        f"invite_opened:{created_invite.json()['invite_id']}",
        f"invite_opened:{created_invite.json()['invite_id']}:account:{user.id}",
    }
    stored = " ".join(f"{event.dedup_key} {event.event_metadata}" for event in opened)
    assert token not in stored
    assert hashlib.sha256(token.encode("utf-8")).hexdigest() not in stored
    assert not hasattr(ActivationEvent, "browser_id")


def test_member_joined_only_for_new_membership(client: TestClient, api_session: Session):
    created = _create(api_session)
    user = api_session.get(User, created.membership.user_id)
    user.password_hash = auth.hash_password("correct-horse")
    api_session.flush()
    login = client.post("/api/auth/login", json={"email": user.email, "password": "correct-horse"})
    headers = {
        "Authorization": f"Bearer {login.json()['token']}",
        "X-Trip-Id": created.trip.id,
        "X-Membership-Id": created.membership.id,
    }
    invite = client.post(f"/api/trips/{created.trip.id}/invite", headers=headers).json()
    joiner = _user(api_session, "Alex")
    joiner.password_hash = auth.hash_password("correct-horse")
    api_session.flush()
    joiner_login = client.post(
        "/api/auth/login", json={"email": joiner.email, "password": "correct-horse"}
    )
    join_headers = {"Authorization": f"Bearer {joiner_login.json()['token']}"}
    first = client.post(
        f"/api/invites/{invite['token']}/account-join", headers=join_headers, json={}
    )
    second = client.post(
        f"/api/invites/{invite['token']}/account-join", headers=join_headers, json={}
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["membership_id"] == second.json()["membership_id"]
    joined = _events(api_session, "member_joined", created.trip.id)
    assert len(joined) == 1
    assert joined[0].dedup_key == f"member_joined:{first.json()['membership_id']}"
    assert joined[0].invite_id == invite["invite_id"]
    assert joined[0].event_metadata == {"join_method": "invite_account"}

    guest_one = client.post(
        f"/api/invites/{invite['token']}/join", json={"display_name": "Guest One"}
    )
    guest_two = client.post(
        f"/api/invites/{invite['token']}/join", json={"display_name": "Guest Two"}
    )
    assert guest_one.json()["membership_id"] != guest_two.json()["membership_id"]
    assert len(_events(api_session, "member_joined", created.trip.id)) == 3


def test_phase_c_activation_controlled_account_flow_records_deduped_private_safe_rows(
    client: TestClient, api_session: Session
):
    """P0-V: the public HTTP funnel persists only the approved activation facts."""

    organizer = client.post(
        "/api/auth/register",
        json={
            "name": "Phase C Organizer",
            "email": "phase-c-organizer@example.test",
            "password": "12345678",
        },
    )
    assert organizer.status_code == 201
    organizer_token = organizer.json()["token"]
    created = client.post(
        "/api/trips",
        headers={"Authorization": f"Bearer {organizer_token}"},
        json={"name": "Phase C activation", "destination": "Chicago"},
    )
    assert created.status_code == 200
    trip_id = created.json()["id"]
    organizer_membership_id = created.json()["membership_id"]
    organizer_headers = {
        "Authorization": f"Bearer {organizer_token}",
        "X-Trip-Id": trip_id,
        "X-Membership-Id": organizer_membership_id,
    }
    invite = client.post(f"/api/trips/{trip_id}/invite", headers=organizer_headers)
    assert invite.status_code == 200
    invite_body = invite.json()
    raw_token = invite_body["token"]
    assert client.get(f"/api/invites/{raw_token}").status_code == 200
    assert client.get(f"/api/invites/{raw_token}").status_code == 200

    participant = client.post(
        "/api/auth/register",
        json={
            "name": "Phase C Participant",
            "email": "phase-c-participant@example.test",
            "password": "12345678",
        },
    )
    assert participant.status_code == 201
    participant_token = participant.json()["token"]
    joined = client.post(
        f"/api/invites/{raw_token}/account-join",
        headers={"Authorization": f"Bearer {participant_token}"},
        json={},
    )
    replay = client.post(
        f"/api/invites/{raw_token}/account-join",
        headers={"Authorization": f"Bearer {participant_token}"},
        json={},
    )
    assert joined.status_code == replay.status_code == 200
    participant_membership_id = joined.json()["membership_id"]
    assert participant_membership_id == replay.json()["membership_id"]
    participant_headers = {
        "Authorization": f"Bearer {participant_token}",
        "X-Trip-Id": trip_id,
        "X-Membership-Id": participant_membership_id,
    }
    preferences = client.put(
        f"/api/trips/{trip_id}/preferences/me",
        headers=participant_headers,
        json={"ideal_budget": 125, "maximum_budget": 200, "hard_constraints_confirmation": "none"},
    )
    assert preferences.status_code == 200

    events = _events(api_session, trip_id=trip_id)
    event_names = [event.event_name for event in events]
    assert event_names.count("trip_created") == 1
    assert event_names.count("invite_created") == 1
    assert event_names.count("invite_opened") == 1
    assert event_names.count("member_joined") == 1
    assert event_names.count("preferences_submitted") == 1
    assert len({event.dedup_key for event in events}) == len(events)
    stored = " ".join(f"{event.dedup_key} {event.event_metadata}" for event in events)
    metadata_stored = " ".join(str(event.event_metadata) for event in events)
    assert raw_token not in stored
    assert organizer.json()["user"]["email"] not in stored
    assert participant.json()["user"]["email"] not in stored
    assert "125" not in metadata_stored


def test_preferences_submitted_once_and_first_submitted_at_preserved(db: Session):
    created = _create(db)
    first = pref_service.save_mine(
        db,
        created.membership,
        pref_service.PreferenceData(ideal_budget=100, maximum_budget=200, hard_constraints_confirmation="none"),
    )
    pref = db.scalar(
        select(Preference).where(Preference.trip_membership_id == created.membership.id)
    )
    first_at = pref.first_submitted_at
    assert first_at is not None
    assert pref.submitted_at == first_at
    assert len(_events(db, "preferences_submitted", created.trip.id)) == 1
    assert _events(db, "preferences_updated", created.trip.id) == []

    pref.submitted_at = first_at - timedelta(days=1)
    db.flush()
    pref_service.save_mine(
        db,
        created.membership,
        pref_service.PreferenceData(ideal_budget=120, maximum_budget=220, hard_constraints_confirmation="none"),
    )
    db.refresh(pref)
    assert pref.first_submitted_at == first_at
    assert pref.submitted_at > pref.first_submitted_at
    assert len(_events(db, "preferences_submitted", created.trip.id)) == 1
    assert len(_events(db, "preferences_updated", created.trip.id)) == 1
    assert "ideal_budget" not in str(_events(db, "preferences_submitted")[0].event_metadata)
    assert first["preference"]["ideal_budget"] == 100


def test_booking_does_not_emit_first_plan_created(db: Session, trip_setup):
    item = trip_setup["item"]
    organizer = trip_setup["organizer"]
    plan_booking.set_booking_status(db, item, organizer, True)
    db.flush()

    assert _events(db, "first_plan_created", trip_setup["trip"].id) == []


def test_first_plan_created_on_first_generation(db: Session, trip_setup):
    item = trip_setup["item"]
    plan = trip_setup["plan"]
    organizer = trip_setup["organizer"]
    plan_booking.set_booking_status(db, item, organizer, True)
    db.flush()
    assert _events(db, "first_plan_created", trip_setup["trip"].id) == []

    poi = generator.Poi(
        candidate_id="poi-1",
        title="Generated stop",
        category="park",
        place="Lakefront",
        lat=41.88,
        lng=-87.62,
        price=0,
        duration_min=60,
        opens=9,
        closes=18,
        walk=None,
        access=(),
        diet=(),
        tags=(),
        source="mock",
    )
    draft = (
        generator.DraftItem(
            day_index=1,
            day_date=date(2026, 8, 15),
            start_hour=10,
            poi=poi,
            generated_by="rules",
        ),
        generator.DraftItem(
            day_index=1,
            day_date=date(2026, 8, 15),
            start_hour=12,
            poi=poi,
            generated_by="rules",
        ),
    )
    generator._write_items(db, plan, draft)
    generator._write_items(db, plan, draft)
    db.flush()
    generated = _events(db, "first_plan_created", trip_setup["trip"].id)
    assert len(generated) == 1
    assert generated[0].dedup_key == f"first_plan_created:{trip_setup['trip'].id}"
    assert generated[0].event_metadata == {"origin": "rule_generate"}






























def test_client_share_event_is_organizer_only_and_deduped(client: TestClient, api_session: Session):
    created = _create(api_session)
    other = _create(api_session)
    user = api_session.get(User, created.membership.user_id)
    user.password_hash = auth.hash_password("correct-horse")
    participant = TripMembership(
        trip_id=created.trip.id,
        user_id=_user(api_session, "Sam").id,
        role="participant",
        status="joined",
    )
    api_session.add(participant)
    api_session.flush()
    api_session.get(User, participant.user_id).password_hash = auth.hash_password("correct-horse")
    api_session.flush()
    organizer_login = client.post(
        "/api/auth/login", json={"email": user.email, "password": "correct-horse"}
    )
    organizer_headers = {
        "Authorization": f"Bearer {organizer_login.json()['token']}",
        "X-Trip-Id": created.trip.id,
        "X-Membership-Id": created.membership.id,
    }
    invite = client.post(f"/api/trips/{created.trip.id}/invite", headers=organizer_headers).json()
    foreign = _invite_row(api_session, other.trip.id, "foreign-invite-token")

    denied = client.post(
        f"/api/trips/{created.trip.id}/activation-events",
        headers={
            "Authorization": f"Bearer {client.post('/api/auth/login', json={'email': api_session.get(User, participant.user_id).email, 'password': 'correct-horse'}).json()['token']}",
            "X-Trip-Id": created.trip.id,
            "X-Membership-Id": participant.id,
        },
        json={"event_name": "invite_link_copied", "invite_id": invite["invite_id"]},
    )
    assert denied.status_code == 403

    leaked = client.post(
        f"/api/trips/{created.trip.id}/activation-events",
        headers=organizer_headers,
        json={"event_name": "invite_link_copied", "invite_id": foreign.id},
    )
    assert leaked.status_code == 404
    assert _events(api_session, "invite_link_copied", other.trip.id) == []

    extra = client.post(
        f"/api/trips/{created.trip.id}/activation-events",
        headers=organizer_headers,
        json={
            "event_name": "invite_link_copied",
            "invite_id": invite["invite_id"],
            "email": "nope@example.com",
        },
    )
    assert extra.status_code == 422

    copied = client.post(
        f"/api/trips/{created.trip.id}/activation-events",
        headers=organizer_headers,
        json={"event_name": "invite_link_copied", "invite_id": invite["invite_id"]},
    )
    again = client.post(
        f"/api/trips/{created.trip.id}/activation-events",
        headers=organizer_headers,
        json={"event_name": "invite_link_copied", "invite_id": invite["invite_id"]},
    )
    wechat = client.post(
        f"/api/trips/{created.trip.id}/activation-events",
        headers=organizer_headers,
        json={
            "event_name": "invite_shared_wechat_template",
            "invite_id": invite["invite_id"],
        },
    )
    assert copied.status_code == again.status_code == wechat.status_code == 200
    copies = _events(api_session, "invite_link_copied", created.trip.id)
    assert len(copies) == 1
    assert copies[0].event_metadata == {"channel": "clipboard"}
    assert copies[0].actor_kind == "account"
    assert _events(api_session, "invite_shared_wechat_template", created.trip.id)[0].event_metadata == {
        "channel": "wechat_template"
    }
    assert _events(api_session, "invite_sent") == []


def test_activation_funnel_sql_acceptance_and_preference_rates(db: Session):
    now = datetime.now(timezone.utc)
    trip_a = _create(db)
    trip_b = _create(db)
    invites_a = [_invite_row(db, trip_a.trip.id, f"a-{index}") for index in range(3)]
    invite_b = _invite_row(db, trip_b.trip.id, "b-0")
    unopened_b = _invite_row(db, trip_b.trip.id, "b-unopened")
    guest_a = _guest(db, trip_a.trip.id, "Guest A")
    account_a = TripMembership(
        trip_id=trip_a.trip.id,
        user_id=_user(db, "AccountA").id,
        role="participant",
        join_method="invite_account",
        status="joined",
    )
    recent = _guest(db, trip_a.trip.id, "Recent")
    guest_b = _guest(db, trip_b.trip.id, "Guest B")
    db.add(account_a)
    db.flush()

    def open_invite(invite: InviteLink):
        activation.record_invite_opened(
            db, trip_id=invite.trip_id, invite_id=invite.id, opener=None
        )

    def join(invite: InviteLink, membership: TripMembership, method: str, when: datetime):
        actor = "guest" if method == "invite_guest" else "account"
        activation.record_member_joined(
            db,
            trip_id=invite.trip_id,
            membership_id=membership.id,
            invite_id=invite.id,
            actor_kind=actor,
            join_method=method,
        )
        row = db.scalar(
            select(ActivationEvent).where(
                ActivationEvent.dedup_key == f"member_joined:{membership.id}"
            )
        )
        row.occurred_at = when

    def submit(membership: TripMembership, when: datetime):
        activation.record_preferences_submitted(db, membership)
        row = db.scalar(
            select(ActivationEvent).where(
                ActivationEvent.dedup_key == f"preferences_submitted:{membership.id}"
            )
        )
        row.occurred_at = when

    for invite in invites_a:
        open_invite(invite)
    open_invite(invite_b)
    join(invites_a[0], guest_a, "invite_guest", now - timedelta(hours=80))
    join(invites_a[1], account_a, "invite_account", now - timedelta(hours=80))
    join(invites_a[0], recent, "invite_guest", now - timedelta(hours=10))
    join(unopened_b, guest_b, "invite_guest", now - timedelta(hours=90))
    submit(guest_a, now - timedelta(hours=70))
    submit(account_a, now - timedelta(hours=1))
    submit(recent, now - timedelta(hours=9))
    activation.record_preferences_updated(db, account_a)
    updated = db.scalar(
        select(ActivationEvent).where(
            ActivationEvent.dedup_key == f"preferences_updated:{account_a.id}"
        )
    )
    updated.occurred_at = now - timedelta(hours=75)
    db.flush()

    rows = db.execute(text(FUNNEL_SQL)).mappings().all()
    indexed = {(row["metric"], row["scope_trip_id"], row["audience"]): row for row in rows}

    link_rate = "invite_links_with_at_least_one_join_rate"
    acceptance_a = indexed[(link_rate, trip_a.trip.id, None)]
    acceptance_b = indexed[(link_rate, trip_b.trip.id, None)]
    acceptance_all = indexed[(link_rate, None, None)]
    assert (acceptance_a["numerator"], acceptance_a["denominator"]) == (2, 3)
    assert (acceptance_b["numerator"], acceptance_b["denominator"]) == (0, 1)
    assert (acceptance_all["numerator"], acceptance_all["denominator"]) == (2, 4)
    assert acceptance_all["sample_flag"] == "样本不足"
    assert "invitation_acceptance_rate" not in {row["metric"] for row in rows}

    members_a = indexed[("invite_members_joined", trip_a.trip.id, None)]
    members_b = indexed[("invite_members_joined", trip_b.trip.id, None)]
    members_all = indexed[("invite_members_joined", None, None)]
    assert members_a["numerator"] == 3
    assert members_b["numerator"] == 1
    assert members_all["numerator"] == 4
    assert members_all["denominator"] is None
    assert members_all["rate"] is None
    assert members_all["sample_flag"] == "count"

    guest_a_rate = indexed[("preference_completion_72h", trip_a.trip.id, "invite_guest")]
    account_a_rate = indexed[("preference_completion_72h", trip_a.trip.id, "invite_account")]
    combined_a = indexed[("preference_completion_72h", trip_a.trip.id, "combined")]
    combined_all = indexed[("preference_completion_72h", None, "combined")]
    guest_all = indexed[("preference_completion_72h", None, "invite_guest")]
    assert (guest_a_rate["numerator"], guest_a_rate["denominator"]) == (1, 1)
    assert (account_a_rate["numerator"], account_a_rate["denominator"]) == (0, 1)
    assert (combined_a["numerator"], combined_a["denominator"]) == (1, 2)
    assert (combined_all["numerator"], combined_all["denominator"]) == (1, 3)
    assert (guest_all["numerator"], guest_all["denominator"]) == (1, 2)
    assert combined_all["sample_flag"] == "样本不足"
    assert "Duplicate guest" in combined_all["notes"]
    assert acceptance_a["scope_trip_id"] != acceptance_b["scope_trip_id"]
