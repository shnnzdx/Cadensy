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
from app.domain.trips.final_plan import FinalPlanNotParticipant, approve_final_plan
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
    assert client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=organizer_headers).json()["validation_status"] == "pending_approval"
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

    current_item.title = "Edited after approval"
    api_session.flush()
    stale_export = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=organizer_headers)
    assert stale_export.status_code == 409
    assert stale_export.json()["detail"] == "final_approval_pending"


def test_final_validation_accepts_adjacent_and_blocks_known_overlap(
    client: TestClient, api_session: Session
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
    api_session.flush()
    revision = _revision(api_session, plan.id)
    for member_headers_value in (headers, participant_headers):
        approved = client.post(
            f"/api/trips/{trip.id}/final-plan/approve",
            headers=member_headers_value,
            json={"plan_id": plan.id, "itinerary_revision": revision},
        )
        assert approved.status_code == 200, approved.text
    overlapping = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=headers)
    assert overlapping.status_code == 200
    assert overlapping.json()["validation_status"] == "blocked"
    assert any(issue["code"] == "schedule_overlap" for issue in overlapping.json()["blocking_issues"])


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
            seen = [" ".join((row[0] or "").split())[:180] for row in rows]
            for row in rows:
                compact = " ".join((row[0] or "").split()).lower()
                if "from trip where" in compact and "for update" in compact and "trip_membership" not in compact:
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
                    PreferenceData(preferred_start_date=datetime(2026, 8, 14).date()),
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
