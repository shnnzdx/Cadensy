"""HTTP integration coverage for the A1 direct-editing contract."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from queue import Queue
from threading import Barrier, Thread

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api import main as api
from app.db.models import MemberConstraint, Plan, PlanChange, PlanItem, TimeCard, Trip, TripMembership, User
from app.domain.plans import direct_edits
from tests._db_test_harness import purge_roots_created_since, snapshot_root_ids


@dataclass(frozen=True)
class DirectEditSeed:
    trip_id: str
    plan_id: str
    membership_id: str
    item_id: str
    second_item_id: str


def _factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture(autouse=True)
def _remove_committed_rows(test_engine):
    """Remove every Trip/User (and dependents) this module commits.

    These tests seed through independent sessions, which the rolled-back ``db``
    fixture cannot undo.  Left behind, they leak plan items and ledger rows into
    later tests on the session-scoped database.  Teardown runs even when the
    test fails and touches only rows created after the test started.
    """

    factory = _factory(test_engine)
    with factory.begin() as session:
        before = snapshot_root_ids(session)
    yield
    api.app.dependency_overrides.clear()
    with factory.begin() as session:
        purge_roots_created_since(session, before)


def _seed(engine) -> DirectEditSeed:
    stamp = f"{datetime.now(timezone.utc).timestamp():.6f}"
    factory = _factory(engine)
    with factory.begin() as db:
        user = User(name="Direct editor", email=f"direct-{stamp}@example.com")
        db.add(user)
        db.flush()
        trip = Trip(
            name="Direct edit trip",
            destination="Chicago",
            created_by_user_id=user.id,
            preferred_start_date=date(2026, 8, 15),
            preferred_end_date=date(2026, 8, 17),
        )
        db.add(trip)
        db.flush()
        membership = TripMembership(
            trip_id=trip.id,
            user_id=user.id,
            role="organizer",
            status="joined",
        )
        plan = Plan(trip_id=trip.id)
        db.add_all([membership, plan])
        db.flush()
        item = PlanItem(
            plan_id=plan.id,
            day_index=1,
            day_date=date(2026, 8, 15),
            start_hour=10.0,
            duration_min=90,
            title="Art Institute",
            place="Michigan Avenue",
            settledness="loose",
        )
        second_item = PlanItem(
            plan_id=plan.id,
            day_index=1,
            day_date=date(2026, 8, 15),
            start_hour=14.0,
            duration_min=90,
            title="Millennium Park",
            place="Loop",
            settledness="loose",
        )
        db.add_all([item, second_item])
        db.flush()
        return DirectEditSeed(
            trip_id=trip.id,
            plan_id=plan.id,
            membership_id=membership.id,
            item_id=item.id,
            second_item_id=second_item.id,
        )


def _empty_seed(engine) -> DirectEditSeed:
    stamp = f"{datetime.now(timezone.utc).timestamp():.6f}"
    factory = _factory(engine)
    with factory.begin() as db:
        user = User(name="Empty direct editor", email=f"empty-direct-{stamp}@example.com")
        db.add(user)
        db.flush()
        trip = Trip(
            name="Empty direct edit trip",
            destination="Chicago",
            created_by_user_id=user.id,
            preferred_start_date=date(2026, 8, 15),
            preferred_end_date=date(2026, 8, 17),
        )
        db.add(trip)
        db.flush()
        membership = TripMembership(
            trip_id=trip.id, user_id=user.id, role="organizer", status="joined"
        )
        plan = Plan(trip_id=trip.id)
        db.add_all((membership, plan))
        db.flush()
        return DirectEditSeed(
            trip_id=trip.id,
            plan_id=plan.id,
            membership_id=membership.id,
            item_id="",
            second_item_id="",
        )


@contextmanager
def _client(engine, membership_id: str):
    factory = _factory(engine)
    request_db = factory()
    membership = request_db.get(TripMembership, membership_id)
    api.app.dependency_overrides[api.get_session] = lambda: request_db
    api.app.dependency_overrides[api.current_membership] = lambda: membership
    try:
        with TestClient(api.app) as client:
            yield client
    finally:
        api.app.dependency_overrides.clear()
        request_db.close()


def test_member_can_directly_change_an_ordinary_item_time(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
        assert current.status_code == 200
        assert current.json()["plan_revision"] == 0

        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-time-1",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 11.5},
                    }
                ]
            },
        )

    assert response.status_code == 200, response.text
    assert response.json()["plan_revision"] == 1
    assert response.json()["items"][0]["start_hour"] == 11.5


def test_first_manual_add_initializes_an_empty_workspace_once(test_engine):
    seed = _empty_seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        first = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={"Idempotency-Key": "empty-first-add", "X-Expected-Plan-Revision": "0"},
            json={"operations": [{"action": "add", "title": "First stop", "day_date": "2026-08-15", "start_hour": 10.0, "duration_min": 60}]},
        )
        assert first.status_code == 200, first.text
        item_id = first.json()["items"][0]["id"]
        second = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={"Idempotency-Key": "empty-follow-up", "X-Expected-Plan-Revision": "1"},
            json={"operations": [{"action": "update", "item_id": item_id, "patch": {"start_hour": 11.0}}]},
        )
        assert second.status_code == 200, second.text

    with _factory(test_engine)() as db:
        plan = db.get(Plan, seed.plan_id)
        assert plan.workspace_cards_initialized is True
        assert len(db.scalars(select(TimeCard).where(TimeCard.plan_id == plan.id)).all()) == 1


def test_direct_edit_allows_two_ordinary_items_to_exchange_times(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-exchange-times",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 14.0},
                    },
                    {
                        "action": "update",
                        "item_id": seed.second_item_id,
                        "patch": {"start_hour": 10.0},
                    },
                ]
            },
        )

    assert response.status_code == 200, response.text
    assert response.json()["plan_revision"] == 1
    assert [item["start_hour"] for item in response.json()["items"]] == [14.0, 10.0]


def test_direct_edit_allows_multiple_moves_when_only_the_intermediate_state_overlaps(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        third_item = PlanItem(
            plan_id=seed.plan_id,
            day_index=1,
            day_date=date(2026, 8, 15),
            start_hour=18.0,
            duration_min=90,
            title="Navy Pier",
            place="Streeterville",
            settledness="loose",
        )
        db.add(third_item)
        db.flush()
        third_item_id = third_item.id

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-rotate-times",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 14.0}},
                    {"action": "update", "item_id": seed.second_item_id, "patch": {"start_hour": 18.0}},
                    {"action": "update", "item_id": third_item_id, "patch": {"start_hour": 10.0}},
                ]
            },
        )

    assert response.status_code == 200, response.text
    assert response.json()["plan_revision"] == 1
    assert [item["start_hour"] for item in response.json()["items"]] == [14.0, 18.0, 10.0]


def test_direct_edit_saves_a_final_time_conflict_and_returns_a_persistent_warning(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-final-conflict",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 14.0}},
                ]
            },
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert response.status_code == 200, response.text
    assert any(issue["code"] == "schedule_overlap" for issue in response.json()["issues"])
    assert current.json()["plan_revision"] == 1
    assert any(issue["code"] == "schedule_overlap" for issue in current.json()["issues"])
    assert [item["start_hour"] for item in current.json()["days"][0]["items"]] == [14.0, 14.0]


def test_direct_edit_replays_a_retry_and_rejects_a_stale_revision(test_engine):
    seed = _seed(test_engine)
    body = {
        "operations": [
            {
                "action": "update",
                "item_id": seed.item_id,
                "patch": {"start_hour": 11.5},
            }
        ]
    }

    with _client(test_engine, seed.membership_id) as client:
        headers = {
            "Idempotency-Key": "direct-time-retry",
            "X-Expected-Plan-Revision": "0",
        }
        first = client.post(f"/api/plans/{seed.plan_id}/direct-edits", headers=headers, json=body)
        replay = client.post(f"/api/plans/{seed.plan_id}/direct-edits", headers=headers, json=body)
        stale = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-time-stale",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 12.5},
                    }
                ]
            },
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert first.status_code == 200, first.text
    assert replay.status_code == 200, replay.text
    assert replay.json() == first.json()
    assert stale.status_code == 409, stale.text
    assert stale.json()["detail"] == {
        "code": "stale_plan_revision",
        "current_plan_revision": 1,
    }
    assert current.json()["plan_revision"] == 1
    assert current.json()["days"][0]["items"][0]["start_hour"] == 11.5


def test_direct_edit_atomically_adds_and_removes_ordinary_items(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-add-remove",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "add",
                        "title": "Coffee break",
                        "day_date": "2026-08-15",
                        "start_hour": 12.0,
                        "duration_min": 30,
                    },
                    {"action": "delete", "item_id": seed.second_item_id},
                ]
            },
        )

    assert response.status_code == 200, response.text
    assert response.json()["plan_revision"] == 1
    assert response.json()["deleted_item_ids"] == [seed.second_item_id]
    assert [item["title"] for item in response.json()["items"]] == ["Coffee break"]


def test_direct_edit_can_replace_place_and_change_date_and_duration(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-replace-date-duration",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {
                            "title": "Field Museum",
                            "place": "Museum Campus",
                            "day_date": "2026-08-16",
                            "duration_min": 120,
                        },
                    }
                ]
            },
        )

    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert item["title"] == "Field Museum"
    assert item["place"] == "Museum Campus"
    assert item["day_date"] == "2026-08-16"
    assert item["day_index"] == 2
    assert item["duration_min"] == 120


def test_legacy_cross_day_move_skips_retained_destination_position_keys(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.add(
            PlanItem(
                plan_id=seed.plan_id,
                day_index=2,
                day_date=date(2026, 8, 16),
                position_key="a0",
                start_hour=8.0,
                duration_min=30,
                title="Removed history",
                place="Old place",
                settledness="removed",
            )
        )
    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "legacy-cross-day-history-key",
                "X-Expected-Plan-Revision": "0",
            },
            json={"operations": [{
                "action": "update",
                "item_id": seed.item_id,
                "patch": {"day_date": "2026-08-16"},
            }]},
        )
    assert response.status_code == 200, response.text
    with factory() as db:
        moved = db.get(PlanItem, seed.item_id)
        historical = db.scalar(
            select(PlanItem).where(
                PlanItem.plan_id == seed.plan_id,
                PlanItem.day_date == date(2026, 8, 16),
                PlanItem.settledness == "removed",
            )
        )
        active_keys = db.scalars(
            select(PlanItem.position_key).where(
                PlanItem.plan_id == seed.plan_id,
                PlanItem.day_date == date(2026, 8, 16),
                PlanItem.settledness != "removed",
            )
        ).all()
    assert moved.day_date == date(2026, 8, 16)
    assert moved.position_key != historical.position_key
    assert len(active_keys) == len(set(active_keys))


def test_direct_edit_rejects_a_date_outside_the_trip_window(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-invalid-date",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"day_date": "2026-08-20"},
                    }
                ]
            },
        )

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "invalid_direct_edit"


def test_manual_add_route_requires_the_direct_edit_protocol(test_engine):
    seed = _seed(test_engine)
    body = {
        "title": "Manual stop",
        "day_date": "2026-08-15",
        "start_hour": 12.0,
        "duration_min": 45,
    }

    with _client(test_engine, seed.membership_id) as client:
        missing_protocol = client.post(f"/api/plans/{seed.plan_id}/items", json=body)
        response = client.post(
            f"/api/plans/{seed.plan_id}/items",
            headers={
                "Idempotency-Key": "manual-direct-add",
                "X-Expected-Plan-Revision": "0",
            },
            json=body,
        )
        replay = client.post(
            f"/api/plans/{seed.plan_id}/items",
            headers={
                "Idempotency-Key": "manual-direct-add",
                "X-Expected-Plan-Revision": "0",
            },
            json=body,
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert missing_protocol.status_code == 428, missing_protocol.text
    assert response.status_code == 200, response.text
    assert replay.status_code == 200, replay.text
    assert replay.json() == response.json()
    assert response.json()["plan_revision"] == 1
    assert response.json()["items"][0]["title"] == "Manual stop"
    assert response.json()["items"][0]["duration_min"] == 45
    assert response.json()["items"][0]["day_index"] == 1
    assert [item["title"] for item in current.json()["days"][0]["items"]].count("Manual stop") == 1


def test_direct_edit_rejects_hard_constraints_without_mutating_the_plan(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="time_window",
                importance="required",
                params={"earliest_hour": 9.0},
            )
        )

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-hard-constraint",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 8.0},
                    }
                ]
            },
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "hard_constraint"
    assert current.json()["plan_revision"] == 0
    assert current.json()["days"][0]["items"][0]["start_hour"] == 10.0


def test_direct_edit_uses_the_final_known_item_prices_for_budget_constraints(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        plan = db.get(Plan, seed.plan_id)
        db.get(PlanItem, seed.item_id).price_per_person = 20.0
        db.get(PlanItem, seed.second_item_id).price_per_person = 30.0
        plan.estimated_total_per_person = 50.0
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="budget_ceiling",
                importance="required",
                params={"max_total_per_person": 75.0},
            )
        )

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-budget-final-total",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"price_per_person": 80.0},
                    }
                ]
            },
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "hard_constraint"
    assert current.json()["plan_revision"] == 0
    assert current.json()["estimated_total_per_person"] == 50.0


def test_direct_edit_applies_a_stored_date_range_constraint_to_the_new_date(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="date_range",
                importance="required",
                # This is the persisted JSON representation written by the
                # constraint endpoint, not an in-memory date fixture.
                params={"end": "2026-08-15"},
            )
        )

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-date-range",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"day_date": "2026-08-16"},
                    }
                ]
            },
        )

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "hard_constraint"


def test_direct_edit_applies_an_avoid_tag_constraint_to_the_new_tags(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="avoid_tag",
                importance="required",
                params={"tags": ["museum"]},
            )
        )

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-avoid-tag",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"tags": ["museum"]},
                    }
                ]
            },
        )

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "hard_constraint"


def test_direct_edit_transaction_rolls_back_all_operations_after_a_rejection(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="time_window",
                importance="required",
                params={"earliest_hour": 9.0},
            )
        )

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-rollback",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 11.0},
                    },
                    {
                        "action": "update",
                        "item_id": seed.second_item_id,
                        "patch": {"start_hour": 8.0},
                    },
                ]
            },
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert response.status_code == 409, response.text
    assert current.json()["plan_revision"] == 0
    assert current.json()["days"][0]["items"][0]["start_hour"] == 10.0
    assert current.json()["days"][0]["items"][1]["start_hour"] == 14.0


def test_direct_edits_with_the_same_revision_do_not_silently_overwrite(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    start = Barrier(2)
    outcomes: Queue[object] = Queue()

    def write(key: str, start_hour: float) -> None:
        db = factory()
        try:
            start.wait(timeout=5)
            result = direct_edits.execute_direct_edits(
                db,
                direct_edits.DirectEditCommand(
                    plan_id=seed.plan_id,
                    actor_membership_id=seed.membership_id,
                    expected_plan_revision=0,
                    idempotency_key=key,
                    operations=(
                        direct_edits.DirectEditOperation(
                            action="update",
                            item_id=seed.item_id,
                            patch={"start_hour": start_hour},
                        ),
                    ),
                ),
            )
            db.commit()
            outcomes.put(result)
        except BaseException as exc:
            db.rollback()
            outcomes.put(exc)
        finally:
            db.close()

    first = Thread(target=write, args=("direct-concurrent-a", 11.0), daemon=True)
    second = Thread(target=write, args=("direct-concurrent-b", 12.0), daemon=True)
    first.start()
    second.start()
    first.join(10)
    second.join(10)

    results = [outcomes.get_nowait(), outcomes.get_nowait()]
    assert sum(isinstance(result, direct_edits.DirectEditResult) for result in results) == 1
    assert sum(isinstance(result, direct_edits.DirectEditStaleRevision) for result in results) == 1
    with factory() as db:
        assert db.get(Plan, seed.plan_id).revision == 1
        assert db.query(PlanChange).filter(PlanChange.plan_id == seed.plan_id).count() == 1


def test_direct_edit_advances_plan_revision_before_a_later_stale_edit(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        first = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-edit-before-stale",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 11.0}}
                ]
            },
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
        stale_direct = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-after-first-change",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 12.0}}
                ]
            },
        )

    assert first.status_code == 200, first.text
    assert first.json()["plan_revision"] == 1
    assert current.json()["plan_revision"] == 1
    assert stale_direct.status_code == 409, stale_direct.text
    assert stale_direct.json()["detail"]["code"] == "stale_plan_revision"


def test_legacy_booking_writer_advances_plan_revision_before_a_direct_edit(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        booking = client.patch(
            f"/api/plans/items/{seed.item_id}/booking",
            json={"booked": True},
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
        stale_direct = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-after-legacy-booking",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 11.0}}
                ]
            },
        )

    assert booking.status_code == 200, booking.text
    assert current.json()["plan_revision"] == 1
    assert stale_direct.status_code == 409, stale_direct.text
    assert stale_direct.json()["detail"]["code"] == "stale_plan_revision"


def test_idempotency_replay_keeps_its_original_revision_after_a_later_writer(test_engine):
    seed = _seed(test_engine)
    direct_headers = {
        "Idempotency-Key": "direct-historical-replay",
        "X-Expected-Plan-Revision": "0",
    }
    direct_body = {
        "operations": [
            {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 11.0}}
        ]
    }

    with _client(test_engine, seed.membership_id) as client:
        first = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers=direct_headers,
            json=direct_body,
        )
        later_writer = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "v2-change-after-direct",
                "X-Expected-Plan-Revision": "1",
            },
            json={
                "operations": [
                    {"action": "update", "item_id": seed.second_item_id, "patch": {"start_hour": 15.0}}
                ]
            },
        )
        replay = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers=direct_headers,
            json=direct_body,
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert first.status_code == 200, first.text
    assert later_writer.status_code == 200, later_writer.text
    assert replay.status_code == 200, replay.text
    assert replay.json()["plan_revision"] == 1
    assert current.json()["plan_revision"] == 2


def test_guest_can_edit_its_trip_but_cannot_edit_another_trip(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        guest = TripMembership(trip_id=seed.trip_id, role="guest", status="joined")
        owner_id = db.get(TripMembership, seed.membership_id).user_id
        other_trip = Trip(name="Other trip", destination="Boston", created_by_user_id=owner_id)
        db.add_all([guest, other_trip])
        db.flush()
        other_plan = Plan(trip_id=other_trip.id)
        db.add(other_plan)
        db.flush()
        guest_id = guest.id
        other_plan_id = other_plan.id

    with _client(test_engine, guest_id) as client:
        allowed = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "guest-direct-edit",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 11.0},
                    }
                ]
            },
        )
        denied = client.post(
            f"/api/plans/{other_plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "guest-cross-trip",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 12.0},
                    }
                ]
            },
        )

    assert allowed.status_code == 200, allowed.text
    assert denied.status_code == 404, denied.text


def test_participant_can_edit_an_ordinary_item(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        participant_user = User(name="Participant", email=f"participant-{datetime.now(timezone.utc).timestamp()}@example.com")
        db.add(participant_user)
        db.flush()
        participant = TripMembership(
            trip_id=seed.trip_id,
            user_id=participant_user.id,
            role="participant",
            status="joined",
        )
        db.add(participant)
        db.flush()
        participant_id = participant.id

    with _client(test_engine, participant_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "participant-direct-edit",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 11.0},
                    }
                ]
            },
        )

    assert response.status_code == 200, response.text


def test_direct_edit_rejects_booked_and_consensus_protected_items(test_engine):
    for mode in ("booked", "consensus_protected"):
        seed = _seed(test_engine)
        factory = _factory(test_engine)
        with factory.begin() as db:
            item = db.get(PlanItem, seed.item_id)
            if mode == "booked":
                item.settledness = "booked"
            else:
                item.consensus_protected_at = datetime.now(timezone.utc)
            user = User(name="Protected member", email=f"protected-{mode}-{datetime.now(timezone.utc).timestamp()}@example.com")
            db.add(user)
            db.flush()
            member = TripMembership(
                trip_id=seed.trip_id,
                user_id=user.id,
                role="participant",
                status="joined",
            )
            db.add(member)
            db.flush()
            member_id = member.id

        with _client(test_engine, member_id) as client:
            response = client.post(
                f"/api/plans/{seed.plan_id}/direct-edits",
                headers={
                    "Idempotency-Key": f"direct-protected-{mode}",
                    "X-Expected-Plan-Revision": "0",
                },
                json={
                    "operations": [
                        {
                            "action": "update",
                            "item_id": seed.item_id,
                            "patch": {"start_hour": 11.0},
                        }
                    ]
                },
            )

        assert response.status_code == 409, response.text
        assert response.json()["detail"]["code"] == "protected_item"


def test_direct_item_change_advances_the_option_c_itinerary_revision(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory() as db:
        before = db.get(Plan, seed.plan_id).itinerary_revision

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-option-c-revision",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": seed.item_id,
                        "patch": {"start_hour": 11.0},
                    }
                ]
            },
        )

    assert response.status_code == 200, response.text
    with factory() as db:
        # A legacy plan is converted to independently persisted lanes on its
        # first direct edit.  Those activity/time writes are real itinerary
        # changes and each trigger intentionally advances the revision.
        assert db.get(Plan, seed.plan_id).itinerary_revision > before


# ---------------------------------------------------------------------------
# A1 completion: explicit-placement Manual Add, replacement semantics.
# ---------------------------------------------------------------------------

_ADD_HEADERS = {"X-Expected-Plan-Revision": "0"}


def _add(client, seed, key, revision=0, **body):
    payload = {"title": "Tokyo Tower", "day_date": "2026-08-15", "start_hour": 12.0}
    payload.update(body)
    return client.post(
        f"/api/plans/{seed.plan_id}/items",
        headers={"Idempotency-Key": key, "X-Expected-Plan-Revision": str(revision)},
        json=payload,
    )


def _direct(client, seed, key, operations, revision=0):
    return client.post(
        f"/api/plans/{seed.plan_id}/direct-edits",
        headers={"Idempotency-Key": key, "X-Expected-Plan-Revision": str(revision)},
        json={"operations": operations},
    )


def _current(client, seed):
    response = client.get(f"/api/trips/{seed.trip_id}/plans/current")
    assert response.status_code == 200, response.text
    return response.json()


def test_manual_add_supports_an_empty_day_either_end_and_explicit_duration(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        empty_day = _add(client, seed, "add-empty-day", 0, day_date="2026-08-16", start_hour=10.5, duration_min=90)
        before_first = _add(client, seed, "add-before-first", 1, title="Early walk", start_hour=8.0, duration_min=60)
        between = _add(client, seed, "add-between", 2, title="Coffee", start_hour=12.0, duration_min=30)
        after_last = _add(client, seed, "add-after-last", 3, title="Late dinner", start_hour=19.0, duration_min=120)
        current = _current(client, seed)

    assert empty_day.status_code == 200, empty_day.text
    assert empty_day.headers["X-Plan-Revision"] == "1"
    assert empty_day.json()["items"][0]["day_index"] == 2
    assert empty_day.json()["items"][0]["day_date"] == "2026-08-16"
    assert empty_day.json()["items"][0]["duration_min"] == 90
    assert empty_day.json()["items"][0]["source"] == "manual"
    assert all(r.status_code == 200 for r in (before_first, between, after_last))
    assert current["plan_revision"] == 4
    day_one = [(i["title"], i["start_hour"]) for i in current["days"][0]["items"]]
    assert day_one == [
        ("Early walk", 8.0),
        ("Art Institute", 10.0),
        ("Coffee", 12.0),
        ("Millennium Park", 14.0),
        ("Late dinner", 19.0),
    ]
    assert [d["day_index"] for d in current["days"]] == [1, 2, 3]
    assert [i["title"] for i in current["days"][1]["items"]] == ["Tokyo Tower"]


def test_manual_add_defaults_to_thirty_minutes(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/items",
            headers={"Idempotency-Key": "add-default-duration", "X-Expected-Plan-Revision": "0"},
            json={"title": "Snack", "day_date": "2026-08-15", "start_hour": 12.0},
        )
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["duration_min"] == 30


def test_manual_add_rejects_invalid_placement_without_writing(test_engine):
    seed = _seed(test_engine)
    cases = {
        "outside-window": ({"day_date": "2026-08-20"}, 422, "invalid_direct_edit"),
        "before-window": ({"day_date": "2026-08-14"}, 422, "invalid_direct_edit"),
        "past-midnight": ({"start_hour": 23.5, "duration_min": 60}, 422, "invalid_direct_edit"),
    }
    with _client(test_engine, seed.membership_id) as client:
        for key, (override, status, code) in cases.items():
            response = _add(client, seed, f"invalid-{key}", **override)
            assert response.status_code == status, (key, response.text)
            assert response.json()["detail"]["code"] == code, (key, response.text)
        for key, override in {
            "zero-duration": {"duration_min": 0},
            "negative-hour": {"start_hour": -1},
            "hour-24": {"start_hour": 24},
            "bad-date": {"day_date": "not-a-date"},
            "blank-title": {"title": ""},
        }.items():
            assert _add(client, seed, f"invalid-{key}", **override).status_code == 422, key
        legacy = client.post(
            f"/api/plans/{seed.plan_id}/items",
            headers={"Idempotency-Key": "legacy-adjacent", "X-Expected-Plan-Revision": "0"},
            json={"title": "Old", "after_item_id": seed.item_id, "before_item_id": seed.second_item_id},
        )
        current = _current(client, seed)

    assert legacy.status_code == 422
    assert current["plan_revision"] == 0
    assert len(current["days"][0]["items"]) == 2


def test_manual_add_allows_and_reports_an_ordinary_time_overlap(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        added = _add(client, seed, "add-overlap", start_hour=10.5, duration_min=30)
        current = _current(client, seed)

    assert added.status_code == 200, added.text
    assert any(issue["code"] == "schedule_overlap" for issue in added.json()["issues"])
    assert current["plan_revision"] == 1
    assert any(issue["code"] == "schedule_overlap" for issue in current["issues"])


def test_manual_add_allows_a_stop_that_touches_its_neighbour(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        # Art Institute ends exactly at 11:30; Millennium Park starts at 14:00.
        response = _add(client, seed, "add-touching", start_hour=11.5, duration_min=150)
    assert response.status_code == 200, response.text


def test_manual_add_requires_membership_headers_and_current_revision(test_engine):
    seed = _seed(test_engine)
    outsider = _seed(test_engine)
    with _client(test_engine, outsider.membership_id) as client:
        cross_trip = _add(client, seed, "add-cross-trip")
    with _client(test_engine, seed.membership_id) as client:
        no_revision = client.post(
            f"/api/plans/{seed.plan_id}/items",
            headers={"Idempotency-Key": "add-no-revision"},
            json={"title": "x", "day_date": "2026-08-15", "start_hour": 12.0},
        )
        no_key = client.post(
            f"/api/plans/{seed.plan_id}/items",
            headers={"X-Expected-Plan-Revision": "0"},
            json={"title": "x", "day_date": "2026-08-15", "start_hour": 12.0},
        )
        first = _add(client, seed, "add-fresh")
        stale = _add(client, seed, "add-stale", 0, title="Another", start_hour=17.0)
        replay = _add(client, seed, "add-fresh")
        conflicting_replay = _add(client, seed, "add-fresh", title="Different")
        current = _current(client, seed)

    assert cross_trip.status_code == 404, cross_trip.text
    assert no_revision.status_code == 428
    assert no_key.status_code == 428
    assert first.status_code == 200, first.text
    assert stale.status_code == 409
    assert stale.json()["detail"] == {"code": "stale_plan_revision", "current_plan_revision": 1}
    assert replay.status_code == 200 and replay.json() == first.json()
    assert conflicting_replay.status_code == 409
    assert conflicting_replay.json()["detail"]["code"] == "idempotency_key_conflict"
    assert [i["title"] for i in current["days"][0]["items"]].count("Tokyo Tower") == 1


def test_manual_add_applies_hard_constraints_and_pending_protection(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.add_all(
            [
                MemberConstraint(
                    trip_membership_id=seed.membership_id,
                    kind="time_window",
                    importance="required",
                    params={"earliest_hour": 9.0},
                ),
                MemberConstraint(
                    trip_membership_id=seed.membership_id,
                    kind="date_range",
                    importance="required",
                    params={"end": "2026-08-15"},
                ),
            ]
        )
    with _client(test_engine, seed.membership_id) as client:
        too_early = _add(client, seed, "add-too-early", start_hour=7.0, duration_min=30)
        too_late_date = _add(client, seed, "add-bad-date", day_date="2026-08-16")
        allowed = _add(client, seed, "add-allowed", start_hour=12.0)
        current = _current(client, seed)

    assert too_early.status_code == 409 and too_early.json()["detail"]["code"] == "hard_constraint"
    assert too_late_date.status_code == 409 and too_late_date.json()["detail"]["code"] == "hard_constraint"
    assert allowed.status_code == 200, allowed.text
    assert current["plan_revision"] == 1
    assert len(current["days"][0]["items"]) == 3


def test_manual_add_advances_the_option_c_itinerary_revision_and_audit(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory() as db:
        before = db.get(Plan, seed.plan_id).itinerary_revision
    with _client(test_engine, seed.membership_id) as client:
        response = _add(client, seed, "add-option-c")
    assert response.status_code == 200, response.text
    with factory() as db:
        assert db.get(Plan, seed.plan_id).itinerary_revision > before
        changes = db.query(PlanChange).filter(PlanChange.plan_id == seed.plan_id).all()
        assert [change.origin for change in changes] == ["direct_edit"]
        assert changes[0].patch["add"] is True


def test_empty_trip_dates_stay_available_after_the_last_stop_is_deleted(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        before = _current(client, seed)
        deleted = _direct(
            client,
            seed,
            "delete-whole-day",
            [
                {"action": "delete", "item_id": seed.item_id},
                {"action": "delete", "item_id": seed.second_item_id},
            ],
        )
        after = _current(client, seed)

    assert [d["day_date"] for d in before["days"]] == ["2026-08-15", "2026-08-16", "2026-08-17"]
    assert deleted.status_code == 200, deleted.text
    assert [d["day_date"] for d in after["days"]] == ["2026-08-15", "2026-08-16", "2026-08-17"]
    assert [d["items"] for d in after["days"]] == [[], [], []]
    assert [d["day_index"] for d in after["days"]] == [1, 2, 3]


def _seed_rich_item(engine, seed, **overrides):
    values = {
        "local_title": "美术馆",
        "price_per_person": 40.0,
        "tags": ["art"],
        "dietary_tags": ["vegetarian"],
        "lat": 41.88,
        "lng": -87.62,
        "photo_url": "https://example.test/old.jpg",
        "source": "ai_estimate",
        "is_meal": False,
    }
    values.update(overrides)
    with _factory(engine).begin() as db:
        item = db.get(PlanItem, seed.item_id)
        for name, value in values.items():
            setattr(item, name, value)


def _stored_item(engine, item_id):
    with _factory(engine)() as db:
        item = db.get(PlanItem, item_id)
        return {
            "title": item.title,
            "place": item.place,
            "local_title": item.local_title,
            "price": item.price_per_person,
            "tags": item.tags,
            "dietary": item.dietary_tags,
            "lat": item.lat,
            "lng": item.lng,
            "photo": item.photo_url,
            "source": item.source,
            "is_meal": item.is_meal,
            "start_hour": item.start_hour,
            "duration_min": item.duration_min,
            "day_date": item.day_date,
        }


def _replace(client, seed, key, patch, revision=0):
    return _direct(
        client, seed, key, [{"action": "update", "item_id": seed.item_id, "patch": patch}], revision
    )


def test_replacement_clears_stale_place_facts_but_keeps_slot_identity(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed, is_meal=True)

    with _client(test_engine, seed.membership_id) as client:
        response = _replace(client, seed, "replace-clears", {"title": "Hidden Noodle Bar", "place": "Nowhere Alley 9"})
        current = _current(client, seed)

    assert response.status_code == 200, response.text
    stored = _stored_item(test_engine, seed.item_id)
    assert stored == {
        "title": "Hidden Noodle Bar",
        "place": "Nowhere Alley 9",
        "local_title": None,
        "price": None,
        "tags": [],
        "dietary": [],
        "lat": None,
        "lng": None,
        "photo": None,
        "source": "not_verified",
        "is_meal": True,  # meal intent belongs to the slot
        "start_hour": 10.0,
        "duration_min": 90,
        "day_date": date(2026, 8, 15),
    }
    out = current["days"][0]["items"][0]
    assert out["id"] == seed.item_id
    assert out["price_per_person"] is None
    assert out["coords"] is None and out["photoUrl"] is None and out["local_title"] is None
    # The old price is gone, and the stored plan total is unknown, not a stale number.
    assert current["estimated_total_per_person"] is None


def test_replacement_uses_the_known_price_and_supplied_facts(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed)

    with _client(test_engine, seed.membership_id) as client:
        response = _replace(
            client,
            seed,
            "replace-known",
            {
                "title": "Hidden Noodle Bar",
                "place": "Nowhere Alley 9",
                "local_title": "隐面",
                "price_per_person": 18.5,
                "lat": 41.9,
                "lng": -87.7,
                "photo_url": "https://example.test/new.jpg",
                "tags": ["food"],
                "start_hour": 11.0,
            },
        )

    assert response.status_code == 200, response.text
    stored = _stored_item(test_engine, seed.item_id)
    assert (stored["price"], stored["lat"], stored["lng"], stored["tags"]) == (18.5, 41.9, -87.7, ["food"])
    assert stored["local_title"] == "隐面" and stored["photo"] == "https://example.test/new.jpg"
    assert stored["dietary"] == [] and stored["source"] == "not_verified"
    assert stored["start_hour"] == 11.0 and stored["duration_min"] == 90


def test_replacement_fills_only_missing_coordinates_from_the_curated_library(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed)

    with _client(test_engine, seed.membership_id) as client:
        response = _replace(client, seed, "replace-poi", {"title": "Field Museum", "place": "Museum Campus"})

    assert response.status_code == 200, response.text
    stored = _stored_item(test_engine, seed.item_id)
    assert (stored["lat"], stored["lng"]) == (41.8663, -87.6170)
    assert stored["price"] is None  # library prices are estimates; never imported silently
    assert stored["source"] == "not_verified"


def test_replacement_rejects_a_half_coordinate_pair(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        response = _replace(client, seed, "replace-half-pair", {"title": "Hidden Noodle Bar", "lat": 41.9})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "invalid_direct_edit"


def test_ordinary_updates_and_identical_text_preserve_metadata(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed)
    before = _stored_item(test_engine, seed.item_id)

    with _client(test_engine, seed.membership_id) as client:
        timed = _replace(client, seed, "ordinary-time", {"start_hour": 11.0, "duration_min": 60, "day_date": "2026-08-16"})
        # Same title/place (case and spacing ignored) is not a replacement.
        identical = _replace(
            client, seed, "identical-text", {"title": " art  institute ", "place": "Michigan Avenue"}, revision=1
        )
        retitled_price = _replace(
            client, seed, "identical-with-price", {"title": "Art Institute", "price_per_person": 35.0}, revision=1
        )

    assert timed.status_code == 200, timed.text
    assert identical.status_code == 200, identical.text
    assert identical.json()["plan_revision"] == 1  # no-op: nothing written, revision unchanged
    assert retitled_price.status_code == 200, retitled_price.text
    after = _stored_item(test_engine, seed.item_id)
    expected = dict(before, start_hour=11.0, duration_min=60, day_date=date(2026, 8, 16), price=35.0)
    assert after == expected


def test_explicit_null_clears_only_clearable_fields_on_an_ordinary_update(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed)
    with _client(test_engine, seed.membership_id) as client:
        response = _replace(client, seed, "ordinary-null-price", {"price_per_person": None, "photo_url": None})
    assert response.status_code == 200, response.text
    stored = _stored_item(test_engine, seed.item_id)
    assert stored["price"] is None and stored["photo"] is None
    assert stored["lat"] == 41.88 and stored["tags"] == ["art"] and stored["source"] == "ai_estimate"


def _budget_fixture(engine, seed, *, ceiling, first_price, second_price, total):
    with _factory(engine).begin() as db:
        db.get(PlanItem, seed.item_id).price_per_person = first_price
        db.get(PlanItem, seed.second_item_id).price_per_person = second_price
        db.get(Plan, seed.plan_id).estimated_total_per_person = total
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="budget_ceiling",
                importance="required",
                params={"max_total_per_person": ceiling},
            )
        )


def test_replacement_does_not_inherit_the_previous_venue_price_for_the_budget(test_engine):
    seed = _seed(test_engine)
    # 40 + 30 = 70 would break the 50 ceiling; the new venue's price is unknown.
    _budget_fixture(test_engine, seed, ceiling=50.0, first_price=40.0, second_price=30.0, total=70.0)
    with _client(test_engine, seed.membership_id) as client:
        response = _replace(client, seed, "budget-clear", {"title": "Hidden Noodle Bar", "place": "Nowhere Alley 9"})
        current = _current(client, seed)
    assert response.status_code == 200, response.text
    assert _stored_item(test_engine, seed.item_id)["price"] is None
    assert current["estimated_total_per_person"] is None  # 30 known + 1 unknown: not a validated total


def test_known_replacement_price_is_checked_even_when_another_price_is_unknown(test_engine):
    seed = _seed(test_engine)
    _budget_fixture(test_engine, seed, ceiling=50.0, first_price=None, second_price=30.0, total=None)
    with _client(test_engine, seed.membership_id) as client:
        over = _replace(
            client, seed, "budget-over", {"title": "Hidden Noodle Bar", "place": "Nowhere Alley 9", "price_per_person": 60.0}
        )
        within = _replace(
            client,
            seed,
            "budget-within",
            {"title": "Hidden Noodle Bar", "place": "Nowhere Alley 9", "price_per_person": 15.0},
        )
        current = _current(client, seed)
    assert over.status_code == 409, over.text
    assert over.json()["detail"]["code"] == "hard_constraint"
    assert within.status_code == 200, within.text
    assert current["estimated_total_per_person"] == 45.0


def test_manual_add_keeps_the_total_unknown_instead_of_zero(test_engine):
    seed = _seed(test_engine)
    _budget_fixture(test_engine, seed, ceiling=100.0, first_price=20.0, second_price=30.0, total=50.0)
    with _client(test_engine, seed.membership_id) as client:
        response = _add(client, seed, "budget-add")
        current = _current(client, seed)
    assert response.status_code == 200, response.text
    assert response.json()["items"][0]["price_per_person"] is None
    assert current["estimated_total_per_person"] is None


def test_replaced_meal_is_unverified_for_a_required_dietary_need(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed, is_meal=True, dietary_tags=["vegetarian"])
    with _factory(test_engine).begin() as db:
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="dietary",
                importance="required",
                params={"required_tags": ["vegetarian"]},
            )
        )
    with _client(test_engine, seed.membership_id) as client:
        # A time-only edit keeps the verified dietary facts and is allowed.
        moved = _replace(client, seed, "dietary-time", {"start_hour": 11.0})
        # A new venue has no verified dietary facts: the existing policy blocks it.
        replaced = _replace(
            client, seed, "dietary-replace", {"title": "Hidden Noodle Bar", "place": "Nowhere Alley 9"}, revision=1
        )

    assert moved.status_code == 200, moved.text
    assert replaced.status_code == 409, replaced.text
    assert replaced.json()["detail"]["code"] == "hard_constraint"
    assert _stored_item(test_engine, seed.item_id)["dietary"] == ["vegetarian"]


def test_replacement_does_not_copy_curated_coords_from_neighborhood_name(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed)

    with _client(test_engine, seed.membership_id) as client:
        # "Michigan Avenue" is the area of Art Institute in POIS, but this is a
        # different unknown venue and must not borrow Art Institute's coords.
        response = _replace(
            client, seed, "replace-same-neighborhood", {"title": "Hidden Noodle Bar", "place": "Michigan Avenue"}
        )

    assert response.status_code == 200, response.text
    stored = _stored_item(test_engine, seed.item_id)
    assert stored["lat"] is None and stored["lng"] is None
    assert stored["tags"] == [] and stored["dietary"] == [] and stored["price"] is None


def test_replacement_with_curated_chicago_meal_uses_trusted_dietary_and_tags(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed, is_meal=True, dietary_tags=[])
    with _factory(test_engine).begin() as db:
        db.add(
            MemberConstraint(
                trip_membership_id=seed.membership_id,
                kind="dietary",
                importance="required",
                params={"required_tags": ["vegetarian"]},
            )
        )

    with _client(test_engine, seed.membership_id) as client:
        response = _replace(
            client, seed, "replace-curated-meal", {"title": "Lou Malnati's Pizzeria", "place": "River North"}
        )

    assert response.status_code == 200, response.text
    stored = _stored_item(test_engine, seed.item_id)
    assert stored["dietary"] == ["vegetarian"]
    assert "food" in stored["tags"]
    assert (stored["lat"], stored["lng"]) == (41.8925, -87.6316)
    assert stored["price"] is None
    assert stored["source"] == "not_verified"


def test_ordinary_update_rejects_clearing_only_one_coordinate(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed)
    with _client(test_engine, seed.membership_id) as client:
        response = _replace(client, seed, "half-clear-lat", {"lat": None})
    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "invalid_direct_edit"


def test_title_only_replacement_does_not_keep_stale_place_address(test_engine):
    seed = _seed(test_engine)
    _seed_rich_item(test_engine, seed)
    with _client(test_engine, seed.membership_id) as client:
        response = _replace(client, seed, "title-only-replace", {"title": "Hidden Noodle Bar"})
    assert response.status_code == 200, response.text
    stored = _stored_item(test_engine, seed.item_id)
    assert stored["title"] == "Hidden Noodle Bar"
    assert stored["place"] == "Hidden Noodle Bar"
    assert stored["lat"] is None and stored["lng"] is None and stored["price"] is None


def test_constraint_create_and_update_ignore_removed_direct_edit_items(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        deleted = _direct(
            client, seed, "delete-before-constraint",
            [{"action": "delete", "item_id": seed.item_id}],
        )
        assert deleted.status_code == 200, deleted.text

        created = client.post(
            f"/api/trips/{seed.trip_id}/constraints",
            json={"kind": "time_window", "params": {"earliest_hour": 15.0}},
        )
        assert created.status_code == 200, created.text
        payload = created.json()
        assert [conflict["item_id"] for conflict in payload["conflicts"]] == [
            seed.second_item_id
        ]

        updated = client.patch(
            f"/api/constraints/{payload['id']}",
            json={"params": {"earliest_hour": 12.0}},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["conflicts"] == []

    with _factory(test_engine)() as db:
        assert db.get(PlanItem, seed.item_id).settledness == "removed"


def test_trip_level_constraint_scan_after_removing_all_items(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed.membership_id) as client:
        deleted = _direct(
            client, seed, "delete-all-before-budget-constraint",
            [
                {"action": "delete", "item_id": seed.item_id},
                {"action": "delete", "item_id": seed.second_item_id},
            ],
        )
        assert deleted.status_code == 200, deleted.text

        created = client.post(
            f"/api/trips/{seed.trip_id}/constraints",
            json={"kind": "budget_ceiling", "params": {"max_total_per_person": 100.0}},
        )
        assert created.status_code == 200, created.text
        assert created.json()["conflicts"] == []
