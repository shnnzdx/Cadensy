"""PostgreSQL-backed coverage for Phase B realtime invalidation."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.api import main as api
from app.db.models import Plan, PlanItem, Trip, TripMembership, User
from app.domain import auth as auth_service
from app.domain.plans import direct_edits
from app.realtime.notifications import install_realtime_notification_ddl
from app.realtime.runtime import PostgresTripListener, RealtimeHub
from tests._db_test_harness import purge_roots_created_since, snapshot_root_ids


def _factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


@pytest.fixture(autouse=True)
def _remove_committed_rows(test_engine):
    """The two-process test commits through independent sessions; keep it isolated."""
    factory = _factory(test_engine)
    with factory.begin() as db:
        before = snapshot_root_ids(db)
    yield
    api.app.dependency_overrides.clear()
    with factory.begin() as db:
        purge_roots_created_since(db, before)


def _seed_committed_trip(engine) -> tuple[str, str]:
    stamp = f"{datetime.now(timezone.utc).timestamp():.6f}"
    with _factory(engine).begin() as db:
        user = User(name="Realtime member", email=f"realtime-{stamp}@example.com")
        db.add(user)
        db.flush()
        trip = Trip(name="Realtime trip", destination="Chicago", created_by_user_id=user.id)
        db.add(trip)
        db.flush()
        db.add(TripMembership(trip_id=trip.id, user_id=user.id, role="organizer", status="joined"))
        plan = Plan(trip_id=trip.id)
        db.add(plan)
        db.flush()
        item = PlanItem(
            plan_id=plan.id,
            day_index=1,
            day_date=date(2026, 10, 1),
            start_hour=10.0,
            duration_min=60,
            title="Initial stop",
            place="Chicago",
        )
        db.add(item)
        db.flush()
        return trip.id, item.id


@pytest.fixture
def realtime_trip(test_engine):
    install_realtime_notification_ddl(test_engine)
    return _seed_committed_trip(test_engine)


def test_committed_activity_change_invalidates_across_postgres_connections(
    test_engine, realtime_trip
):
    trip_id, item_id = realtime_trip

    async def verify() -> None:
        hub = RealtimeHub()
        listener = PostgresTripListener.from_sqlalchemy_url(test_engine.url.render_as_string(hide_password=False), hub)
        await listener.start()
        await asyncio.wait_for(listener.connected.wait(), timeout=3)
        subscription = await hub.subscribe(trip_id)
        try:
            with _factory(test_engine).begin() as db:
                db.get(PlanItem, item_id).title = "Committed change"
            event = await asyncio.wait_for(subscription.get(), timeout=3)
        finally:
            await hub.unsubscribe(trip_id, subscription)
            await listener.stop()

        assert event.trip_id == trip_id
        assert event.scopes == ("trip",)

    asyncio.run(verify())


def test_rolled_back_activity_change_does_not_invalidate(test_engine, realtime_trip):
    trip_id, item_id = realtime_trip

    async def verify() -> None:
        hub = RealtimeHub()
        listener = PostgresTripListener.from_sqlalchemy_url(test_engine.url.render_as_string(hide_password=False), hub)
        await listener.start()
        await asyncio.wait_for(listener.connected.wait(), timeout=3)
        subscription = await hub.subscribe(trip_id)
        try:
            db = _factory(test_engine)()
            try:
                db.get(PlanItem, item_id).title = "Rolled back change"
                db.flush()
                db.rollback()
            finally:
                db.close()
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(subscription.get(), timeout=0.25)
        finally:
            await hub.unsubscribe(trip_id, subscription)
            await listener.stop()

    asyncio.run(verify())


def test_events_endpoint_requires_header_bearer_not_a_query_token():
    with TestClient(api.app) as client:
        response = client.get(
            "/api/trips/0123456789abcdef0123456789abcdef/events?token=not-accepted",
            headers={"X-Trip-Id": "0123456789abcdef0123456789abcdef"},
        )
    assert response.status_code == 401


def test_events_endpoint_rejects_a_member_from_another_trip(test_engine):
    trip_id, _, editor_token, _ = _seed_cross_process_trip(test_engine)
    with _factory(test_engine).begin() as db:
        outsider = User(
            name="Other trip owner",
            email=f"other-{datetime.now(timezone.utc).timestamp():.6f}@example.com",
        )
        db.add(outsider)
        db.flush()
        other_trip = Trip(name="Other trip", destination="Boston", created_by_user_id=outsider.id)
        db.add(other_trip)
        db.flush()
    with TestClient(api.app) as client:
        response = client.get(
            f"/api/trips/{other_trip.id}/events",
            headers={"Authorization": f"Bearer {editor_token}", "X-Trip-Id": other_trip.id},
        )
    assert response.status_code == 403
    assert trip_id != other_trip.id


def test_hub_coalesces_bursts_into_one_bounded_dirty_signal():
    async def verify() -> None:
        hub = RealtimeHub()
        subscription = await hub.subscribe("trip-a")
        await hub.publish_all()
        await hub.publish_all()
        assert (await subscription.get()).trip_id == "trip-a"
        assert subscription.empty()
        await hub.unsubscribe("trip-a", subscription)

    asyncio.run(verify())


def test_direct_edit_idempotency_replay_does_not_reinvalidate(test_engine, realtime_trip):
    trip_id, item_id = realtime_trip
    with _factory(test_engine)() as db:
        plan_id = db.scalar(select(Plan.id).where(Plan.trip_id == trip_id))
        membership_id = db.scalar(
            select(TripMembership.id).where(TripMembership.trip_id == trip_id)
        )

    command = direct_edits.DirectEditCommand(
        plan_id=plan_id,
        actor_membership_id=membership_id,
        expected_plan_revision=0,
        idempotency_key=f"realtime-replay-{trip_id}",
        operations=(
            direct_edits.DirectEditOperation(
                action="update", item_id=item_id, patch={"title": "Applied once"}
            ),
        ),
    )

    async def verify() -> None:
        hub = RealtimeHub()
        listener = PostgresTripListener.from_sqlalchemy_url(test_engine.url.render_as_string(hide_password=False), hub)
        await listener.start()
        await asyncio.wait_for(listener.connected.wait(), timeout=3)
        subscription = await hub.subscribe(trip_id)
        try:
            with _factory(test_engine).begin() as db:
                first = direct_edits.execute_direct_edits(db, command)
            assert (await asyncio.wait_for(subscription.get(), timeout=3)).trip_id == trip_id
            with _factory(test_engine).begin() as db:
                replay = direct_edits.execute_direct_edits(db, command)
            assert replay.plan_revision == first.plan_revision
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(subscription.get(), timeout=0.25)
        finally:
            await hub.unsubscribe(trip_id, subscription)
            await listener.stop()

    asyncio.run(verify())


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _wait_for_backend(base_url: str, process: subprocess.Popen) -> None:
    for _ in range(60):
        if process.poll() is not None:
            raise AssertionError(f"backend exited during startup with code {process.returncode}")
        try:
            if httpx.get(f"{base_url}/openapi.json", timeout=0.25).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise AssertionError(f"backend did not start at {base_url}")


def _read_sse_event(lines) -> tuple[str, dict]:
    event_name = "message"
    data: dict | None = None
    for line in lines:
        if not line:
            if data is not None:
                return event_name, data
            continue
        if line.startswith("event: "):
            event_name = line.removeprefix("event: ")
        elif line.startswith("data: "):
            import json

            data = json.loads(line.removeprefix("data: "))
    raise AssertionError("SSE stream ended before an event arrived")


def _seed_cross_process_trip(engine) -> tuple[str, str, str, str]:
    stamp = f"{datetime.now(timezone.utc).timestamp():.6f}"
    with _factory(engine).begin() as db:
        editor = User(name="Editor", email=f"editor-{stamp}@example.com")
        observer = User(name="Observer", email=f"observer-{stamp}@example.com")
        db.add_all([editor, observer])
        db.flush()
        trip = Trip(name="Two process trip", destination="Chicago", created_by_user_id=editor.id)
        db.add(trip)
        db.flush()
        db.add_all(
            [
                TripMembership(trip_id=trip.id, user_id=editor.id, role="organizer", status="joined"),
                TripMembership(trip_id=trip.id, user_id=observer.id, status="joined"),
            ]
        )
        plan = Plan(trip_id=trip.id)
        db.add(plan)
        db.flush()
        return (
            trip.id,
            plan.id,
            auth_service._start_session(db, editor).token,
            auth_service._start_session(db, observer).token,
        )


def test_two_backend_processes_deliver_sse_then_current_plan_rest_is_authoritative(test_engine):
    """A commits an edit; B's independent LISTEN connection wakes B's SSE client."""
    install_realtime_notification_ddl(test_engine)
    trip_id, plan_id, editor_token, observer_token = _seed_cross_process_trip(test_engine)
    ports = (_free_port(), _free_port())
    backend_root = Path(__file__).resolve().parents[1]
    environment = os.environ.copy()
    environment.update(
        {
            "DATABASE_URL": test_engine.url.render_as_string(hide_password=False),
            "DISABLE_SCHEDULER": "1",
            "MOCK_AI": "1",
        }
    )
    processes = [
        subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.api.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=backend_root,
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for port in ports
    ]
    editor_base, observer_base = (f"http://127.0.0.1:{port}" for port in ports)
    observer_headers = {
        "Authorization": f"Bearer {observer_token}",
        "X-Trip-Id": trip_id,
    }
    try:
        for process, base_url in zip(processes, (editor_base, observer_base), strict=True):
            _wait_for_backend(base_url, process)
        timeout = httpx.Timeout(connect=3, read=6, write=3, pool=3)
        with httpx.Client(timeout=timeout) as client:
            with client.stream(
                "GET", f"{observer_base}/api/trips/{trip_id}/events", headers=observer_headers
            ) as stream:
                assert stream.status_code == 200
                stream_events = stream.iter_lines()
                ready_name, ready = _read_sse_event(stream_events)
                assert ready_name == "ready"
                assert ready["trip_id"] == trip_id
                assert ready["scopes"] == ["trip"]
                write = client.post(
                    f"{editor_base}/api/plans/{plan_id}/items",
                    headers={
                        "Authorization": f"Bearer {editor_token}",
                        "X-Trip-Id": trip_id,
                        "Idempotency-Key": f"realtime-{trip_id}",
                        "X-Expected-Plan-Revision": "0",
                    },
                    json={
                        "title": "Cross process stop",
                        "day_date": "2026-10-01",
                        "start_hour": 11,
                        "duration_min": 60,
                    },
                )
                assert write.status_code == 200, write.text
                assert _read_sse_event(stream_events) == (
                    "invalidate", {"trip_id": trip_id, "scopes": ["trip"]}
                )
                current = client.get(
                    f"{observer_base}/api/trips/{trip_id}/plans/current", headers=observer_headers
                )
        assert current.status_code == 200
        assert current.json()["days"][0]["items"][0]["title"] == "Cross process stop"
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
