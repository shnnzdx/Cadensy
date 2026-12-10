"""HTTP coverage for the A2 item-approval and consensus contract."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from queue import Queue
from threading import Barrier, Thread

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.api import main as api
from app.db.models import DecisionRound, Plan, PlanChange, PlanItem, Trip, TripMembership, UpdateNotice, User
from app.domain.plans import direct_edits, item_approvals
from tests._db_test_harness import purge_roots_created_since, snapshot_root_ids


@dataclass(frozen=True)
class ApprovalSeed:
    trip_id: str
    plan_id: str
    item_id: str
    member_ids: tuple[str, ...]


def _factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture(autouse=True)
def _remove_committed_rows(test_engine):
    factory = _factory(test_engine)
    with factory.begin() as session:
        before = snapshot_root_ids(session)
    yield
    api.app.dependency_overrides.clear()
    with factory.begin() as session:
        purge_roots_created_since(session, before)


def _seed_four_members(engine) -> ApprovalSeed:
    stamp = f"{datetime.now(timezone.utc).timestamp():.6f}"
    factory = _factory(engine)
    with factory.begin() as db:
        organizer = User(name="Member 0", email=f"a2-{stamp}-0@example.com")
        db.add(organizer)
        db.flush()
        trip = Trip(
            name="Approval trip",
            destination="Chicago",
            preferred_start_date=date(2026, 9, 1),
            preferred_end_date=date(2026, 9, 3),
            created_by_user_id=organizer.id,
        )
        db.add(trip)
        db.flush()
        memberships = []
        for index in range(4):
            user = organizer if index == 0 else User(
                name=f"Member {index}", email=f"a2-{stamp}-{index}@example.com"
            )
            if index:
                db.add(user)
                db.flush()
            memberships.append(
                TripMembership(
                    trip_id=trip.id,
                    user_id=user.id,
                    role="organizer" if index == 0 else "participant",
                    status="joined",
                )
            )
        plan = Plan(trip_id=trip.id)
        db.add_all([*memberships, plan])
        db.flush()
        item = PlanItem(
            plan_id=plan.id,
            day_index=1,
            day_date=date(2026, 9, 1),
            start_hour=10.0,
            duration_min=90,
            title="Art Institute",
            place="Michigan Avenue",
            settledness="loose",
        )
        db.add(item)
        db.flush()
        return ApprovalSeed(
            trip_id=trip.id,
            plan_id=plan.id,
            item_id=item.id,
            member_ids=tuple(member.id for member in memberships),
        )


@contextmanager
def _client(engine, membership_id: str):
    session = _factory(engine)()
    membership = session.get(TripMembership, membership_id)
    api.app.dependency_overrides[api.get_session] = lambda: session
    api.app.dependency_overrides[api.current_membership] = lambda: membership
    try:
        with TestClient(api.app) as client:
            yield client
    finally:
        api.app.dependency_overrides.clear()
        session.close()


def _approve(client: TestClient, item_id: str):
    return client.put(
        f"/api/plan-items/{item_id}/approval",
        json={"approved": True, "item_content_version": 1},
    )


def _move_item(client: TestClient, seed: ApprovalSeed, revision: int, key: str):
    return client.post(
        f"/api/plans/{seed.plan_id}/direct-edits",
        headers={"Idempotency-Key": key, "X-Expected-Plan-Revision": str(revision)},
        json={
            "operations": [
                {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 11.0}}
            ]
        },
    )


def test_strict_majority_protects_at_three_of_four_current_members(test_engine):
    seed = _seed_four_members(test_engine)

    for member_id in seed.member_ids[:2]:
        with _client(test_engine, member_id) as client:
            response = _approve(client, seed.item_id)
        assert response.status_code == 200, response.text

    with _client(test_engine, seed.member_ids[3]) as client:
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
    assert current.status_code == 200
    item = current.json()["days"][0]["items"][0]
    assert item["approval"] == {
        "count": 2,
        "eligible_member_count": 4,
        "threshold": 3,
        "approved_by_me": False,
    }
    assert item["protection"] == {"protected": False, "reason": None}

    with _client(test_engine, seed.member_ids[2]) as client:
        response = _approve(client, seed.item_id)
    assert response.status_code == 200, response.text
    assert response.json()["approval"]["count"] == 3
    assert response.json()["protection"] == {
        "protected": True,
        "reason": "majority_consensus",
    }


def test_protected_item_blocks_member_and_organizer_edit_reopens_approval(test_engine):
    seed = _seed_four_members(test_engine)
    for member_id in seed.member_ids[:3]:
        with _client(test_engine, member_id) as client:
            assert _approve(client, seed.item_id).status_code == 200

    with _client(test_engine, seed.member_ids[3]) as client:
        blocked = _move_item(client, seed, revision=1, key="member-protected-edit")
    assert blocked.status_code == 409
    assert blocked.json()["detail"]["code"] == "protected_item"

    with _client(test_engine, seed.member_ids[0]) as client:
        updated = _move_item(client, seed, revision=1, key="organizer-protected-edit")
    assert updated.status_code == 200, updated.text
    assert updated.json()["plan_revision"] == 2

    with _client(test_engine, seed.member_ids[3]) as client:
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
        notices = client.get(f"/api/trips/{seed.trip_id}/updates")
    item = current.json()["days"][0]["items"][0]
    assert item["item_content_version"] == 2
    assert item["approval"]["count"] == 0
    assert item["protection"] == {"protected": False, "reason": None}
    notice = next(row for row in notices.json() if row["plan_item_id"] == seed.item_id)
    assert notice["title"] == "Art Institute was updated"
    assert "Time changed" in notice["body"]


def test_booking_is_organizer_only_and_cannot_restore_removed_item(test_engine):
    seed = _seed_four_members(test_engine)

    with _client(test_engine, seed.member_ids[1]) as client:
        denied = client.patch(f"/api/plans/items/{seed.item_id}/booking", json={"booked": True})
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
    assert denied.status_code == 403
    assert current.json()["days"][0]["items"][0]["permissions"]["can_manage_booking"] is False

    with _client(test_engine, seed.member_ids[0]) as client:
        booked = client.patch(f"/api/plans/items/{seed.item_id}/booking", json={"booked": True})
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
    assert booked.status_code == 200, booked.text
    assert current.json()["days"][0]["items"][0]["permissions"]["can_manage_booking"] is True

    factory = _factory(test_engine)
    with factory.begin() as db:
        db.get(PlanItem, seed.item_id).settledness = "removed"
    with _client(test_engine, seed.member_ids[0]) as client:
        rejected = client.patch(f"/api/plans/items/{seed.item_id}/booking", json={"booked": True})
    # The ordinary scoped lookup hides removed activities; the protected
    # adapter also rejects them in the domain service before any restoration.
    assert rejected.status_code == 404
    with factory() as db:
        assert db.get(PlanItem, seed.item_id).settledness == "removed"


def test_membership_majority_is_persisted_and_new_member_cannot_unlock_it(test_engine):
    seed = _seed_four_members(test_engine)
    for member_id in seed.member_ids[:2]:
        with _client(test_engine, member_id) as client:
            assert _approve(client, seed.item_id).status_code == 200

    factory = _factory(test_engine)
    with factory.begin() as db:
        db.get(TripMembership, seed.member_ids[3]).status = "removed"
        item_approvals.persist_majority_protection_after_membership_change(
            db, plan=db.get(Plan, seed.plan_id)
        )
        item = db.get(PlanItem, seed.item_id)
        assert item.consensus_protected_at is not None
        later_user = User(name="Later member", email=f"a2-later-{seed.item_id}@example.com")
        db.add(later_user)
        db.flush()
        later = TripMembership(
            trip_id=seed.trip_id,
            user_id=later_user.id,
            role="participant",
            status="joined",
        )
        db.add(later)
        db.flush()
        later_id = later.id

    with _client(test_engine, later_id) as client:
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
        locked = _approve(client, seed.item_id)
    item = current.json()["days"][0]["items"][0]
    assert item["protection"] == {"protected": True, "reason": "majority_consensus"}
    assert item["permissions"]["can_approve"] is False
    assert locked.status_code == 409


def test_change_request_and_offline_summary_are_trip_scoped_and_acknowledged(test_engine):
    seed = _seed_four_members(test_engine)
    for member_id in seed.member_ids[:3]:
        with _client(test_engine, member_id) as client:
            assert _approve(client, seed.item_id).status_code == 200

    # Member 3 initializes baseline on first visit (empty PlanChange history).
    with _client(test_engine, seed.member_ids[3]) as client:
        initial = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
        assert initial.status_code == 200
        assert initial.json() == {"initialized": False, "count": 0, "through": None}
        init_ack = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": initial.json()["through"]},
        )
        assert init_ack.status_code == 200
        assert init_ack.json() == {"initialized": True, "acknowledged_through": None}

        created = client.post(
            f"/api/plan-items/{seed.item_id}/change-requests",
            json={"body": "Could we move this later?"},
        )
        own_open = client.get(f"/api/trips/{seed.trip_id}/change-requests")
        self_handle = client.patch(
            f"/api/change-requests/{created.json()['id']}", json={"handled": True}
        )
    assert created.status_code == 200, created.text
    assert [row["id"] for row in own_open.json()] == [created.json()["id"]]
    assert self_handle.status_code == 403

    # Another participant cannot see Member 3's request.
    with _client(test_engine, seed.member_ids[1]) as client:
        other_open = client.get(f"/api/trips/{seed.trip_id}/change-requests")
    assert other_open.status_code == 200
    assert other_open.json() == []

    with _client(test_engine, seed.member_ids[0]) as client:
        pending = client.get(f"/api/trips/{seed.trip_id}/change-requests")
        handled = client.patch(
            f"/api/change-requests/{created.json()['id']}", json={"handled": True}
        )
        assert _move_item(client, seed, revision=1, key="offline-summary-change").status_code == 200
    assert len(pending.json()) == 1
    assert handled.status_code == 200
    assert handled.json()["status"] == "handled"

    with _client(test_engine, seed.member_ids[3]) as client:
        own_after_handle_open = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=open")
        own_after_handle = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=handled")
        summary = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
        acknowledged = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": summary.json()["through"]},
        )
        after = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
    assert own_after_handle_open.json() == []
    assert [row["id"] for row in own_after_handle.json()] == [created.json()["id"]]
    assert own_after_handle.json()[0]["status"] == "handled"
    assert summary.json()["initialized"] is True
    assert summary.json()["count"] == 1
    assert acknowledged.status_code == 200, acknowledged.text
    assert acknowledged.json() == {
        "initialized": True,
        "acknowledged_through": summary.json()["through"],
    }
    assert after.json() == {"initialized": True, "count": 0, "through": None}


def test_approval_is_idempotent_withdrawable_before_consensus_and_stale_by_content(test_engine):
    seed = _seed_four_members(test_engine)
    with _client(test_engine, seed.member_ids[0]) as client:
        first = _approve(client, seed.item_id)
        replay = _approve(client, seed.item_id)
        withdrawn = client.put(
            f"/api/plan-items/{seed.item_id}/approval",
            json={"approved": False, "item_content_version": 1},
        )
        changed = _move_item(client, seed, revision=0, key="content-version-change")
    assert first.json()["approval"]["count"] == 1
    assert replay.json()["approval"]["count"] == 1
    assert withdrawn.json()["approval"]["count"] == 0
    assert changed.status_code == 200

    with _client(test_engine, seed.member_ids[1]) as client:
        stale = _approve(client, seed.item_id)
    assert stale.status_code == 409
    assert stale.json()["detail"] == {
        "code": "stale_item_content_version",
        "current_item_content_version": 2,
    }


def test_single_member_approval_never_creates_group_consensus(test_engine):
    seed = _seed_four_members(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        for membership_id in seed.member_ids[1:]:
            db.get(TripMembership, membership_id).status = "removed"

    with _client(test_engine, seed.member_ids[0]) as client:
        approved = _approve(client, seed.item_id)
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
    assert approved.status_code == 200
    assert approved.json()["approval"] == {
        "count": 1,
        "eligible_member_count": 1,
        "threshold": 1,
        "approved_by_me": True,
    }
    assert current.json()["days"][0]["items"][0]["protection"] == {
        "protected": False,
        "reason": None,
    }


def test_organizer_edit_retains_actual_booking_protection_and_cannot_delete_it(test_engine):
    seed = _seed_four_members(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.get(PlanItem, seed.item_id).settledness = "booked"

    with _client(test_engine, seed.member_ids[0]) as client:
        changed = _move_item(client, seed, revision=0, key="booked-organizer-edit")
        deleted = client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={"Idempotency-Key": "booked-organizer-delete", "X-Expected-Plan-Revision": "1"},
            json={"operations": [{"action": "delete", "item_id": seed.item_id}]},
        )
        current = client.get(f"/api/trips/{seed.trip_id}/plans/current")
    assert changed.status_code == 200, changed.text
    assert deleted.status_code == 409
    assert deleted.json()["detail"]["code"] == "booked_item_delete"
    assert current.json()["days"][0]["items"][0]["protection"] == {
        "protected": True,
        "reason": "actual_booking",
    }


def test_last_approval_and_direct_edit_serialize_to_one_consistent_outcome(test_engine):
    seed = _seed_four_members(test_engine)
    for member_id in seed.member_ids[:2]:
        with _client(test_engine, member_id) as client:
            assert _approve(client, seed.item_id).status_code == 200

    barrier = Barrier(2)
    results: Queue[object] = Queue()
    factory = _factory(test_engine)

    def approve_last() -> None:
        session = factory()
        try:
            barrier.wait()
            item_approvals.approve_item(
                session,
                item_id=seed.item_id,
                actor_membership_id=seed.member_ids[2],
                item_content_version=1,
                approved=True,
            )
            session.commit()
            results.put("approval")
        except Exception as exc:  # Intentional race outcome is inspected below.
            session.rollback()
            results.put(exc)
        finally:
            session.close()

    def edit_item() -> None:
        session = factory()
        try:
            barrier.wait()
            direct_edits.execute_direct_edits(
                session,
                direct_edits.DirectEditCommand(
                    plan_id=seed.plan_id,
                    actor_membership_id=seed.member_ids[3],
                    expected_plan_revision=0,
                    idempotency_key="approval-edit-race",
                    operations=(
                        direct_edits.DirectEditOperation(
                            action="update", item_id=seed.item_id, patch={"start_hour": 11.0}
                        ),
                    ),
                ),
            )
            session.commit()
            results.put("edit")
        except Exception as exc:  # Intentional race outcome is inspected below.
            session.rollback()
            results.put(exc)
        finally:
            session.close()

    threads = [Thread(target=approve_last), Thread(target=edit_item)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
        assert not thread.is_alive(), "A2 approval/edit race deadlocked"
    outcomes = [results.get_nowait(), results.get_nowait()]
    assert sum(outcome == "approval" for outcome in outcomes) + sum(outcome == "edit" for outcome in outcomes) == 1
    assert any(
        isinstance(outcome, (item_approvals.ItemApprovalStaleVersion, direct_edits.DirectEditStaleRevision, direct_edits.DirectEditBlocked))
        for outcome in outcomes
        if outcome not in {"approval", "edit"}
    )

    with factory() as db:
        item = db.get(PlanItem, seed.item_id)
        plan = db.get(Plan, seed.plan_id)
        state = item_approvals.state_for_item(db, item, actor_membership_id=seed.member_ids[3])
    assert plan.revision == 1
    if "approval" in outcomes:
        assert item.content_version == 1
        assert state.protection_out() == {"protected": True, "reason": "majority_consensus"}
    else:
        assert item.content_version == 2
        assert state.approval_out()["count"] == 0


def test_legacy_changes_entrypoint_adapts_to_direct_edit_without_new_decision_rows(test_engine):
    seed = _seed_four_members(test_engine)
    with _client(test_engine, seed.member_ids[1]) as client:
        response = client.post(
            f"/api/plans/items/{seed.item_id}/changes",
            headers={"Idempotency-Key": "legacy-route-v2", "X-Expected-Plan-Revision": "0"},
            json={"start_hour": 11.0},
        )
    assert response.status_code == 200, response.text
    assert response.json()["plan_revision"] == 1
    with _factory(test_engine)() as db:
        assert db.query(DecisionRound).count() == 0
        assert db.query(UpdateNotice).count() == 0
        changes = db.query(PlanChange).filter(PlanChange.plan_id == seed.plan_id).all()
    assert [change.origin for change in changes] == ["direct_edit"]


def test_legacy_notice_objection_is_frozen_without_creating_a_decision(test_engine):
    seed = _seed_four_members(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        notice = UpdateNotice(
            trip_id=seed.trip_id,
            plan_item_id=seed.item_id,
            kind="plan",
            title="Legacy notice",
            body="Legacy interaction",
            can_object=True,
        )
        db.add(notice)
        db.flush()
        notice_id = notice.id

    with _client(test_engine, seed.member_ids[1]) as client:
        response = client.post(f"/api/updates/{notice_id}/object")
    assert response.status_code == 410
    with factory() as db:
        assert db.query(DecisionRound).count() == 0


def test_change_request_visibility_isolates_participants_guests_organizer_and_trips(test_engine):
    seed = _seed_four_members(test_engine)
    other_seed = _seed_four_members(test_engine)
    factory = _factory(test_engine)
    with factory.begin() as db:
        db.get(PlanItem, seed.item_id).settledness = "booked"
        guest = TripMembership(
            trip_id=seed.trip_id,
            user_id=None,
            guest_display_name="Guest requester",
            role="participant",
            join_method="invite_guest",
            status="joined",
        )
        db.add(guest)
        db.flush()
        guest_id = guest.id

    with _client(test_engine, seed.member_ids[1]) as client:
        blank = client.post(
            f"/api/plan-items/{seed.item_id}/change-requests",
            json={"body": "   "},
        )
        participant_req = client.post(
            f"/api/plan-items/{seed.item_id}/change-requests",
            json={"body": "Could we shift this by 30 minutes?"},
        )
    assert blank.status_code == 422
    assert participant_req.status_code == 200

    with _client(test_engine, guest_id) as client:
        guest_req = client.post(
            f"/api/plan-items/{seed.item_id}/change-requests",
            json={"body": "Guest asks for an earlier slot"},
        )
        guest_open = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=open")
        guest_handle_attempt = client.patch(
            f"/api/change-requests/{guest_req.json()['id']}", json={"handled": True}
        )
    assert guest_req.status_code == 200
    assert [row["id"] for row in guest_open.json()] == [guest_req.json()["id"]]
    assert guest_open.json()[0]["requested_by"] == "Guest requester"
    assert guest_handle_attempt.status_code == 403

    # Participant 1 sees only their own request; Participant 2 sees none; cross-Trip is isolated.
    with _client(test_engine, seed.member_ids[1]) as client:
        p1_open = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=open")
        cross_trip_list = client.get(f"/api/trips/{other_seed.trip_id}/change-requests")
    with _client(test_engine, seed.member_ids[2]) as client:
        p2_open = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=open")
    with _client(test_engine, other_seed.member_ids[0]) as client:
        cross_trip_create = client.post(
            f"/api/plan-items/{seed.item_id}/change-requests",
            json={"body": "Cross-trip create"},
        )
        cross_trip_handle = client.patch(
            f"/api/change-requests/{participant_req.json()['id']}", json={"handled": True}
        )
    assert [row["id"] for row in p1_open.json()] == [participant_req.json()["id"]]
    assert p2_open.json() == []
    assert cross_trip_list.status_code == 403
    assert cross_trip_create.status_code == 404
    assert cross_trip_handle.status_code == 404

    # Organizer sees all open requests and marks one handled without mutating the itinerary.
    with _client(test_engine, seed.member_ids[0]) as client:
        org_open = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=open")
        before_plan = client.get(f"/api/trips/{seed.trip_id}/plans/current").json()
        handled_first = client.patch(
            f"/api/change-requests/{participant_req.json()['id']}", json={"handled": True}
        )
        handled_repeat = client.patch(
            f"/api/change-requests/{participant_req.json()['id']}", json={"handled": True}
        )
        after_plan = client.get(f"/api/trips/{seed.trip_id}/plans/current").json()
        org_open_after = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=open")
        org_handled_after = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=handled")

    assert [row["id"] for row in org_open.json()] == [
        participant_req.json()["id"],
        guest_req.json()["id"],
    ]
    assert handled_first.status_code == handled_repeat.status_code == 200
    assert handled_first.json()["handled_at"] == handled_repeat.json()["handled_at"]
    assert after_plan["plan_revision"] == before_plan["plan_revision"]
    assert after_plan["days"][0]["items"][0]["start_hour"] == 10.0
    assert [row["id"] for row in org_open_after.json()] == [guest_req.json()["id"]]
    assert [row["id"] for row in org_handled_after.json()] == [participant_req.json()["id"]]

    # Participant 1 now sees their request under handled, while Guest still sees theirs under open.
    with _client(test_engine, seed.member_ids[1]) as client:
        assert client.get(f"/api/trips/{seed.trip_id}/change-requests?status=open").json() == []
        p1_handled = client.get(f"/api/trips/{seed.trip_id}/change-requests?status=handled")
    assert [row["id"] for row in p1_handled.json()] == [participant_req.json()["id"]]


def test_offline_summary_first_visit_with_history_browsing_and_monotonic_acknowledge(test_engine):
    seed = _seed_four_members(test_engine)

    # Pre-visit history exists before Member 1 ever enters the Trip.
    with _client(test_engine, seed.member_ids[0]) as client:
        assert _move_item(client, seed, revision=0, key="previsit-1").status_code == 200
        assert client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={"Idempotency-Key": "previsit-2", "X-Expected-Plan-Revision": "1"},
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 12.0}}
                ]
            },
        ).status_code == 200

    # First visit for Member 1: initialized is False, count is 0 (history not shown as offline),
    # and through carries the latest committed boundary so the client can establish its baseline.
    with _client(test_engine, seed.member_ids[1]) as client:
        first_visit = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
        assert first_visit.status_code == 200
        baseline_through = first_visit.json()["through"]
        assert first_visit.json() == {
            "initialized": False,
            "count": 0,
            "through": baseline_through,
        }
        assert baseline_through is not None
        established = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": baseline_through},
        )
        steady = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
    assert established.status_code == 200
    assert established.json() == {"initialized": True, "acknowledged_through": baseline_through}
    assert steady.json() == {"initialized": True, "count": 0, "through": None}

    # Normal browsing: a live-displayed change (hour -> 13.0) advances the seen boundary.
    with _client(test_engine, seed.member_ids[0]) as client:
        assert client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={"Idempotency-Key": "browsing-live", "X-Expected-Plan-Revision": "2"},
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 13.0}}
                ]
            },
        ).status_code == 200
    with _client(test_engine, seed.member_ids[1]) as client:
        live_summary = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
        live_through = live_summary.json()["through"]
        assert live_summary.json() == {"initialized": True, "count": 1, "through": live_through}
        assert client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": live_through},
        ).status_code == 200

    # Member 1 leaves. Change A happens (14.0); Member 1 returns and reads summary (through=T_A);
    # BEFORE Member 1 acknowledges T_A, Change B happens (15.0). Acknowledging T_A must NOT swallow Change B!
    with _client(test_engine, seed.member_ids[0]) as client:
        assert client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={"Idempotency-Key": "offline-a", "X-Expected-Plan-Revision": "3"},
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 14.0}}
                ]
            },
        ).status_code == 200
    with _client(test_engine, seed.member_ids[1]) as client:
        upon_return = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
        through_a = upon_return.json()["through"]
        assert upon_return.json() == {"initialized": True, "count": 1, "through": through_a}

    with _client(test_engine, seed.member_ids[0]) as client:
        assert client.post(
            f"/api/plans/{seed.plan_id}/direct-edits",
            headers={"Idempotency-Key": "offline-b", "X-Expected-Plan-Revision": "4"},
            json={
                "operations": [
                    {"action": "update", "item_id": seed.item_id, "patch": {"start_hour": 15.0}}
                ]
            },
        ).status_code == 200

    with _client(test_engine, seed.member_ids[1]) as client:
        ack_a = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": through_a},
        )
        remaining = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")
        through_b = remaining.json()["through"]
        assert ack_a.status_code == 200
        assert remaining.json() == {"initialized": True, "count": 1, "through": through_b}

        # Monotonic & duplicate-safe: acknowledging T_B, repeating T_B, sending older T_A,
        # or sending through=None never regresses the boundary; future/forged timestamps return 422.
        ack_b = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": through_b},
        )
        repeat_b = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": through_b},
        )
        older_a = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": through_a},
        )
        null_regress = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": None},
        )
        forged_future = client.post(
            f"/api/trips/{seed.trip_id}/offline-change-summary/acknowledge",
            json={"through": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
        )
        final_summary = client.get(f"/api/trips/{seed.trip_id}/offline-change-summary")

    for resp in (ack_b, repeat_b, older_a, null_regress):
        assert resp.status_code == 200
        assert resp.json() == {"initialized": True, "acknowledged_through": through_b}
    assert forged_future.status_code == 422
    assert final_summary.json() == {"initialized": True, "count": 0, "through": None}

