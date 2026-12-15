from __future__ import annotations

from datetime import date, datetime, timezone
from contextlib import contextmanager
from queue import Queue
from threading import Barrier, Event, Thread

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api import main as api
from app.db.models import (
    ItemApproval,
    Plan,
    PlanItem,
    TimeCard,
    Trip,
    TripMembership,
    User,
)
from app.domain.plans import card_operations, item_approvals
from app.domain.plans.workspace_cards import initialize_workspace_cards
from tests._db_test_harness import purge_roots_created_since, snapshot_root_ids


def _factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture(autouse=True)
def _remove_committed_rows(test_engine):
    factory = _factory(test_engine)
    with factory.begin() as session:
        before = snapshot_root_ids(session)
    yield
    with factory.begin() as session:
        purge_roots_created_since(session, before)


def _seed(engine, *, with_member: bool = False) -> dict[str, str]:
    factory = _factory(engine)
    stamp = f"{datetime.now(timezone.utc).timestamp():.6f}"
    with factory.begin() as db:
        users = [
            User(name=f"Card user {index}", email=f"card-{index}-{stamp}@example.test")
            for index in range(2 if with_member else 1)
        ]
        db.add_all(users)
        db.flush()
        trip = Trip(
            name="Card operations",
            destination="Chicago",
            created_by_user_id=users[0].id,
            preferred_start_date=date(2026, 12, 20),
            preferred_end_date=date(2026, 12, 22),
        )
        db.add(trip)
        db.flush()
        members = [
            TripMembership(
                trip_id=trip.id,
                user_id=user.id,
                role="organizer" if index == 0 else "participant",
                status="joined",
            )
            for index, user in enumerate(users)
        ]
        db.add_all(members)
        plan = Plan(trip_id=trip.id)
        db.add(plan)
        db.flush()
        first = PlanItem(
            plan_id=plan.id,
            day_index=1,
            day_date=date(2026, 12, 20),
            start_hour=9.0,
            duration_min=90,
            title="Aquarium",
            place="Pier",
        )
        second = PlanItem(
            plan_id=plan.id,
            day_index=1,
            day_date=date(2026, 12, 20),
            start_hour=12.0,
            duration_min=90,
            title="Museum",
            place="Loop",
        )
        db.add_all((first, second))
        db.flush()
        times = initialize_workspace_cards(db, plan=plan)
        return {
            "trip_id": trip.id,
            "plan_id": plan.id,
            "organizer_id": members[0].id,
            "participant_id": members[1].id if len(members) > 1 else members[0].id,
            "first_activity_id": first.id,
            "second_activity_id": second.id,
            "first_time_id": times[0].id,
            "second_time_id": times[1].id,
        }


def _command(seed, key, *operations, actor_id=None):
    return card_operations.CardCommand(
        plan_id=seed["plan_id"],
        actor_membership_id=actor_id or seed["organizer_id"],
        idempotency_key=key,
        operations=operations,
    )


def _time(action, card_id, version=1, **kwargs):
    return card_operations.CardOperation(
        action=action, card_id=card_id, expected_version=version, **kwargs
    )


@contextmanager
def _client(engine, membership_id: str):
    factory = _factory(engine)
    db = factory()
    membership = db.get(TripMembership, membership_id)
    api.app.dependency_overrides[api.get_session] = lambda: db
    api.app.dependency_overrides[api.current_membership] = lambda: membership
    try:
        with TestClient(api.app) as client:
            yield client
    finally:
        api.app.dependency_overrides.clear()
        db.close()


def test_same_card_first_commit_wins_and_distinct_cards_remain_independent(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        card_operations.execute_card_operations(
            db,
            _command(seed, "same-card-one", _time("update_time_card", seed["first_time_id"], patch={"time_value": 10})),
        )
    with factory.begin() as db:
        with pytest.raises(card_operations.CardConflict, match="current version") as conflict:
            card_operations.execute_card_operations(
                db,
                _command(seed, "same-card-two", _time("update_time_card", seed["first_time_id"], patch={"time_value": 11})),
            )
        assert conflict.value.current_version == 2
    with factory.begin() as db:
        card_operations.execute_card_operations(
            db,
            _command(seed, "different-card", _time("update_time_card", seed["second_time_id"], patch={"time_value": 15})),
        )
        db.flush()
        versions = db.scalars(
            select(TimeCard.card_version).where(TimeCard.plan_id == seed["plan_id"])
        ).all()
    assert sorted(versions) == [2, 2]


def test_independent_postgresql_sessions_serialize_same_card_but_accept_different_cards(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)

    def race(commands):
        barrier = Barrier(len(commands))
        outcomes: Queue = Queue()

        def worker(command):
            try:
                barrier.wait(timeout=5)
                with factory.begin() as db:
                    result = card_operations.execute_card_operations(db, command)
                outcomes.put(("ok", result.payload))
            except card_operations.CardConflict as exc:
                outcomes.put(("conflict", exc.code))
            except Exception as exc:
                outcomes.put(("error", exc))

        threads = [Thread(target=worker, args=(command,)) for command in commands]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=15)
            assert not thread.is_alive()
        return [outcomes.get(timeout=2) for _ in threads]

    same_card = race(
        [
            _command(seed, "race-same-a", _time("update_time_card", seed["first_time_id"], patch={"time_value": 10})),
            _command(seed, "race-same-b", _time("update_time_card", seed["first_time_id"], patch={"time_value": 11})),
        ]
    )
    assert sorted(status for status, _ in same_card) == ["conflict", "ok"]

    different_cards = race(
        [
            _command(seed, "race-different-a", _time("update_time_card", seed["first_time_id"], version=2, patch={"time_value": 10})),
            _command(seed, "race-different-b", _time("update_time_card", seed["second_time_id"], patch={"time_value": 15})),
        ]
    )
    assert [status for status, _ in different_cards] == ["ok", "ok"]


def test_same_gap_concurrent_time_inserts_get_unique_server_keys(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    barrier = Barrier(2)
    results: Queue = Queue()

    def insert(index: int):
        try:
            barrier.wait(timeout=5)
            with factory.begin() as db:
                result = card_operations.execute_card_operations(
                    db,
                    _command(
                        seed,
                        f"same-gap-{index}",
                        card_operations.CardOperation(
                            action="create_time_card",
                            day_date=date(2026, 12, 20),
                            time_value=10.0 + index,
                            before_card_id=seed["second_time_id"],
                        ),
                    ),
                )
                results.put(("ok", result.payload["results"][0]["card_id"]))
        except Exception as exc:  # surfaced in the joining test thread
            results.put(("error", exc))

    threads = [Thread(target=insert, args=(index,)) for index in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=15)
        assert not thread.is_alive()
    outcomes = [results.get(timeout=2) for _ in threads]
    assert all(status == "ok" for status, _ in outcomes), outcomes
    inserted_ids = [card_id for _, card_id in outcomes]
    with factory() as db:
        lane = db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == seed["plan_id"], TimeCard.day_date == date(2026, 12, 20))
            .order_by(TimeCard.position_key, TimeCard.id)
        ).all()
    keys = [row.position_key for row in lane]
    assert len(keys) == len(set(keys))
    anchor_index = next(index for index, row in enumerate(lane) if row.id == seed["second_time_id"])
    assert {row.id for row in lane[anchor_index - 2 : anchor_index]} == set(inserted_ids)


def test_semantic_card_api_covers_independent_time_and_activity_lifecycles(test_engine):
    seed = _seed(test_engine)
    with _client(test_engine, seed["organizer_id"]) as client:
        snapshot = client.get(f"/api/plans/{seed['plan_id']}/workspace")
        create_time = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-create-time"},
            json={
                "operations": [
                    {
                        "action": "create_time_card",
                        "day_date": "2026-12-20",
                        "time_value": 10.0,
                        "before_card_id": seed["second_time_id"],
                    }
                ]
            },
        )
        time_id = create_time.json()["results"][0]["card_id"]
        create_activity = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-create-activity"},
            json={
                "operations": [
                    {
                        "action": "create_activity_card",
                        "day_date": "2026-12-21",
                        "title": "New activity",
                        "place": "Near the river",
                    }
                ]
            },
        )
        activity_id = create_activity.json()["results"][0]["card_id"]
        replace = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-replace-activity"},
            json={
                "operations": [
                    {
                        "action": "replace_activity_card",
                        "card_id": activity_id,
                        "expected_version": 1,
                        "patch": {"duration_min": 120},
                    }
                ]
            },
        )
        move_activity = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-move-activity"},
            json={
                "operations": [
                    {
                        "action": "move_activity_card",
                        "card_id": activity_id,
                        "expected_version": 2,
                        "day_date": "2026-12-22",
                    }
                ]
            },
        )
        move_time = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-move-time"},
            json={
                "operations": [
                    {
                        "action": "move_time_card",
                        "card_id": time_id,
                        "expected_version": 1,
                        "day_date": "2026-12-21",
                    }
                ]
            },
        )
        update_time = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-update-time"},
            json={
                "operations": [
                    {
                        "action": "update_time_card",
                        "card_id": time_id,
                        "expected_version": 2,
                        "patch": {"time_value": 11.0},
                    }
                ]
            },
        )
        delete_time = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-delete-time"},
            json={
                "operations": [
                    {
                        "action": "delete_time_card",
                        "card_id": time_id,
                        "expected_version": 3,
                    }
                ]
            },
        )
        delete_activity = client.post(
            f"/api/plans/{seed['plan_id']}/card-operations",
            headers={"Idempotency-Key": "api-delete-activity"},
            json={
                "operations": [
                    {
                        "action": "delete_activity_card",
                        "card_id": activity_id,
                        "expected_version": 3,
                    }
                ]
            },
        )

    assert snapshot.status_code == 200, snapshot.text
    assert create_time.status_code == 200, create_time.text
    assert create_activity.status_code == 200, create_activity.text
    assert replace.status_code == 200, replace.text
    assert move_activity.status_code == 200, move_activity.text
    assert move_time.status_code == 200, move_time.text
    assert update_time.status_code == 200, update_time.text
    assert delete_time.status_code == 200, delete_time.text
    assert delete_activity.status_code == 200, delete_activity.text
    with _factory(test_engine)() as db:
        assert db.get(PlanItem, seed["first_activity_id"]) is not None
        assert db.get(PlanItem, activity_id).settledness == "removed"
        assert db.get(TimeCard, time_id) is None
        assert db.get(TimeCard, seed["first_time_id"]) is not None


def test_moving_time_card_cannot_indirectly_reschedule_protected_activity(test_engine):
    seed = _seed(test_engine, with_member=True)
    factory = _factory(test_engine)
    with factory.begin() as db:
        for membership_id in (seed["organizer_id"], seed["participant_id"]):
            item_approvals.approve_item(
                db,
                item_id=seed["second_activity_id"],
                actor_membership_id=membership_id,
                item_content_version=1,
                approved=True,
            )
    with factory.begin() as db:
        with pytest.raises(card_operations.CardConflict) as conflict:
            card_operations.execute_card_operations(
                db,
                _command(
                    seed,
                    "protected-indirect-move",
                    _time("move_time_card", seed["first_time_id"], before_card_id=None, day_date=date(2026, 12, 20)),
                    actor_id=seed["participant_id"],
                ),
            )
        assert conflict.value.code == "protected_item"
        db.rollback()
    with factory() as db:
        protected = db.get(PlanItem, seed["second_activity_id"])
        approval_count = db.scalar(
            select(ItemApproval).where(ItemApproval.plan_item_id == protected.id)
        )
    assert protected.consensus_protected_at is not None
    assert approval_count is not None


def test_overlap_is_advisory_persists_and_clears_when_resolved(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        result = card_operations.execute_card_operations(
            db,
            _command(
                seed,
                "make-overlap",
                _time("update_time_card", seed["first_time_id"], patch={"time_value": 12}),
            ),
        )
        assert result.payload["issues"]
        assert any(issue["code"] == "schedule_overlap" for issue in result.payload["issues"])
    with factory() as db:
        snapshot = card_operations.workspace_snapshot(
            db,
            plan_id=seed["plan_id"],
            actor=db.get(TripMembership, seed["organizer_id"]),
        )
    assert any(issue["code"] == "schedule_overlap" for issue in snapshot["issues"])
    with factory.begin() as db:
        resolved = card_operations.execute_card_operations(
            db,
            _command(
                seed,
                "resolve-overlap",
                _time("update_time_card", seed["second_time_id"], patch={"time_value": 16}),
            ),
        )
    assert not any(issue["code"] == "schedule_overlap" for issue in resolved.payload["issues"])


def test_idempotent_replay_does_not_advance_card_or_workspace_versions(test_engine):
    seed = _seed(test_engine)
    factory = _factory(test_engine)
    command = _command(
        seed,
        "retry-time-update",
        _time("update_time_card", seed["first_time_id"], patch={"time_value": 10}),
    )
    with factory.begin() as db:
        first = card_operations.execute_card_operations(db, command)
    with factory.begin() as db:
        replay = card_operations.execute_card_operations(db, command)
        card = db.get(TimeCard, seed["first_time_id"])
        plan = db.get(Plan, seed["plan_id"])
    assert not first.replayed
    assert replay.replayed
    assert card.card_version == 2
    assert plan.revision == 1
    assert replay.payload == first.payload


def test_concurrent_approval_and_activity_edit_leave_one_consistent_version(test_engine):
    seed = _seed(test_engine, with_member=True)
    factory = _factory(test_engine)
    approval_applied = Event()
    edit_started = Event()
    release_approval = Event()
    outcomes: Queue = Queue()

    def approve():
        try:
            with factory.begin() as db:
                item_approvals.approve_item(
                    db,
                    item_id=seed["first_activity_id"],
                    actor_membership_id=seed["organizer_id"],
                    item_content_version=1,
                    approved=True,
                )
                approval_applied.set()
                if not release_approval.wait(timeout=10):
                    raise TimeoutError("approval test release was not signaled")
            outcomes.put(("approval", "committed"))
        except Exception as exc:
            outcomes.put(("approval-error", exc))

    def edit():
        try:
            if not approval_applied.wait(timeout=10):
                raise TimeoutError("approval was not staged")
            edit_started.set()
            with factory.begin() as db:
                card_operations.execute_card_operations(
                    db,
                    _command(
                        seed,
                        "approval-race-edit",
                        card_operations.CardOperation(
                            action="replace_activity_card",
                            card_id=seed["first_activity_id"],
                            expected_version=1,
                            patch={"duration_min": 120},
                        ),
                    ),
                )
            outcomes.put(("edit", "committed"))
        except Exception as exc:
            outcomes.put(("edit-error", exc))

    approval_thread = Thread(target=approve)
    edit_thread = Thread(target=edit)
    approval_thread.start()
    edit_thread.start()
    assert edit_started.wait(timeout=10)
    release_approval.set()
    approval_thread.join(timeout=15)
    edit_thread.join(timeout=15)
    assert not approval_thread.is_alive()
    assert not edit_thread.is_alive()
    recorded = [outcomes.get(timeout=2), outcomes.get(timeout=2)]
    assert {status for status, _ in recorded} == {"approval", "edit"}, recorded

    with factory() as db:
        item = db.get(PlanItem, seed["first_activity_id"])
        approvals = db.scalars(
            select(ItemApproval).where(ItemApproval.plan_item_id == item.id)
        ).all()
    assert item.content_version == 2
    assert approvals == []


def test_batch_stale_card_rolls_back_prior_operation_and_cross_trip_is_denied(test_engine):
    seed = _seed(test_engine)
    other = _seed(test_engine)
    factory = _factory(test_engine)
    with factory() as db:
        with pytest.raises(card_operations.CardConflict):
            card_operations.execute_card_operations(
                db,
                _command(
                    seed,
                    "atomic-failure",
                    _time("update_time_card", seed["first_time_id"], patch={"time_value": 11}),
                    _time("update_time_card", seed["second_time_id"], version=9, patch={"time_value": 17}),
                ),
            )
        db.rollback()
    with factory() as db:
        first = db.get(TimeCard, seed["first_time_id"])
        assert first.time_value == 9.0
        with pytest.raises(card_operations.CardNotFound):
            card_operations.execute_card_operations(
                db,
                _command(
                    other,
                    "cross-trip-card",
                    _time("update_time_card", other["first_time_id"], patch={"time_value": 8}),
                    actor_id=seed["organizer_id"],
                ),
            )
