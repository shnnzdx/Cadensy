"""HTTP integration coverage for the A1 direct-editing contract."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
from queue import Queue
from threading import Barrier, Thread

from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api import main as api
from app.db.models import DecisionRound, MemberConstraint, Plan, PlanChange, PlanItem, Trip, TripMembership, User
from app.domain.plans import direct_edits


@dataclass(frozen=True)
class DirectEditSeed:
    trip_id: str
    plan_id: str
    membership_id: str
    item_id: str
    second_item_id: str


def _factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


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


def test_direct_edit_rejects_a_final_time_conflict_and_rolls_back_every_operation(test_engine):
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

    assert response.status_code == 409, response.text
    assert response.json()["detail"]["code"] == "schedule_conflict"
    assert current.json()["plan_revision"] == 0
    assert [item["start_hour"] for item in current.json()["days"][0]["items"]] == [10.0, 14.0]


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
                        "after_item_id": seed.item_id,
                        "before_item_id": seed.second_item_id,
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
        "after_item_id": seed.item_id,
        "before_item_id": seed.second_item_id,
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


def test_direct_edit_rejects_an_item_with_an_open_pending_decision(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.add(
            DecisionRound(
                plan_item_id=seed.item_id,
                kind="normal",
                options=[],
                deadline=datetime.now(timezone.utc),
                status="open",
                electorate_count=1,
            )
        )

    with _client(test_engine, seed.membership_id) as client:
        response = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-pending-decision",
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
    assert response.json()["detail"]["code"] == "pending_decision"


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


def test_legacy_change_writer_advances_plan_revision_before_a_direct_edit(test_engine):
    seed = _seed(test_engine)

    with _client(test_engine, seed.membership_id) as client:
        legacy = client.post(
            f"/api/plans/items/{seed.item_id}/changes",
            json={"start_hour": 11.0},
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
        stale_direct = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={
                "Idempotency-Key": "direct-after-legacy-change",
                "X-Expected-Plan-Revision": "0",
            },
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 12.0}}
                ]
            },
        )

    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["applied"] is True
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
        later_legacy_writer = client.post(
            f"/api/plans/items/{seed.second_item_id}/changes",
            json={"start_hour": 15.0},
        )
        replay = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers=direct_headers,
            json=direct_body,
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")

    assert first.status_code == 200, first.text
    assert later_legacy_writer.status_code == 200, later_legacy_writer.text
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


def test_direct_edit_rejects_booked_and_settled_items(test_engine):
    for settledness in ("booked", "settled"):
        seed = _seed(test_engine)
        factory = _factory(test_engine)
        with factory.begin() as db:
            db.get(PlanItem, seed.item_id).settledness = settledness

        with _client(test_engine, seed.membership_id) as client:
            response = client.post(
                f"/api/plans/{seed.plan_id}/direct-edits",
                headers={
                    "Idempotency-Key": f"direct-protected-{settledness}",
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
        assert db.get(Plan, seed.plan_id).itinerary_revision == before + 1
