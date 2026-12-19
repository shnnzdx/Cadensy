"""Targeted PostgreSQL admission, recovery and disclosure contracts."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Event

import pytest
from sqlalchemy import select, func

from app.db.models import PlanningGenerationRun as Run, PlanItem
from app.domain.plans import generation_runs as runs, planner_integration as integration
from app.jobs.planning_generation import GenerationRunner, execute_claim
from tests.test_pa04c_generation_lifecycle import enqueue, claim
from tests.test_planner_pa04b_integration import product


@pytest.mark.parametrize("fault", ["lease", "cancel", "shutdown", "facts"])
def test_admission_rechecks_before_model(product, monkeypatch, fault):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    job = claim(factory)
    shutdown = Event()
    original = integration.compose_next
    calls = []
    def change(factory_arg):
        composition = original(factory_arg)
        with factory.begin() as db:
            row = db.get(Run, job[0])
            if fault == "lease":
                row.lease_until = runs.now(db) - timedelta(seconds=1)
            elif fault == "cancel":
                row.cancel_requested = True
            elif fault == "facts":
                from app.db.models import Preference
                db.scalar(select(Preference).where(Preference.trip_membership_id == trip["membership_id"])).maximum_budget = 1
        if fault == "shutdown":
            shutdown.set()
        return composition
    monkeypatch.setattr(integration, "compose_next", change)
    async def forbidden(*args, **kwargs):
        calls.append(True)
        raise AssertionError("External runtime must not start")
    monkeypatch.setattr(integration, "run_planner_agent_async", forbidden)
    execute_claim(factory, job, "worker-one", shutdown)
    assert not calls
    with factory() as db:
        row = db.get(Run, first["run_id"])
        assert row.state in ("interrupted", "cancelled", "failed")
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip["plan_id"])) == 0


def test_status_recovers_without_runner_and_deadline_precedes_lease(product):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    job = claim(factory)
    with factory.begin() as db:
        row = db.get(Run, job[0])
        row.execution_deadline = runs.now(db) - timedelta(seconds=1)
        row.lease_until = runs.now(db) + timedelta(seconds=30)
    response = client.get(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}", headers=headers)
    assert response.json()["state"] == "timed_out"
    execute_claim(factory, job, "worker-one", Event())
    with factory() as db:
        assert db.get(Run, job[0]).state == "timed_out"


def test_queued_status_recovers_without_next_runner(product):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    with factory.begin() as db:
        db.get(Run, first["run_id"]).queue_deadline = runs.now(db) - timedelta(seconds=1)
    response = client.get(f"/api/trips/{trip['id']}/generation-runs/current", headers=headers)
    assert response.json()["state"] == "timed_out"
    assert response.json()["safe_reason_code"] == "QUEUE_EXPIRED"


def test_shutdown_racing_claim_does_not_execute(product, monkeypatch):
    factory, _, _, _, _ = product
    first = enqueue(product)
    runner = GenerationRunner(factory)
    entered, release = Event(), Event()
    original = runs.claim
    def paused(db, owner):
        result = original(db, owner)
        entered.set()
        assert release.wait(10)
        return result
    monkeypatch.setattr(runs, "claim", paused)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(runner._claim)
        assert entered.wait(10)
        runner.shutdown.set()
        release.set()
        assert future.result(timeout=10) is None
    runner.pool.shutdown()
    with factory() as db:
        assert db.get(Run, first["run_id"]).state == "interrupted"


def test_private_disclosure_replay_requires_current_authority(product):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    job = claim(factory)
    with factory.begin() as db:
        runs.terminate(db, trip["id"], job[0], "worker-one", job[3], "blocked", "PLANNING_BLOCKED",
                       ["REQUIRED_BUDGET_UNVERIFIED"])
    url = f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}"
    before = client.get(url, headers=headers).json()
    assert before["disclosures"] == ["REQUIRED_BUDGET_UNVERIFIED"]
    from app.db.models import Preference
    with factory.begin() as db:
        db.scalar(select(Preference).where(Preference.trip_membership_id == trip["membership_id"])).maximum_budget = 1
    after = client.get(url, headers=headers).json()
    assert after["disclosures"] == []
    assert after["safe_reason_code"] == "PLANNING_BLOCKED"
    assert "fingerprint" not in after and "actor_id" not in after


def test_actual_dispatcher_idle_two_trips_and_recovery(product, monkeypatch):
    import json
    import os
    from pathlib import Path
    import subprocess
    import time
    from threading import Lock
    from app.api import main as api
    from app.db.models import Trip

    factory, client, headers, trip, _ = product
    with factory() as db:
        source = db.get(Trip, trip["id"])
        date = source.preferred_start_date.isoformat()
    def new_trip():
        auth = {"Authorization": headers["Authorization"]}
        response = client.post("/api/trips", headers=auth, json={
            "name": "Dispatcher test", "destination": "Test City",
            "preferred_start_date": date, "preferred_end_date": date})
        assert response.status_code == 200, response.text
        item = response.json()
        auth["X-Trip-Id"] = item["id"]
        response = client.put(f"/api/trips/{item['id']}/preferences/me", headers=auth,
            json={"maximum_budget": 100, "currency": "USD", "top_interests": ["culture"], "hard_constraints_confirmation": "none"})
        assert response.status_code == 200, response.text
        return item, auth
    second, second_headers = new_trip()
    third, third_headers = new_trip()
    runner = GenerationRunner(factory)
    idle, entered, release = Event(), Event(), Event()
    lock = Lock()
    counts = [0]
    original_claim = runner._claim
    def observe_claim():
        result = original_claim()
        if result is None:
            idle.set()
        return result
    monkeypatch.setattr(runner, "_claim", observe_claim)
    original = integration.run_planner_agent_async
    async def held(*args, **kwargs):
        result = await original(*args, **kwargs)
        with lock:
            counts[0] += 1
            if counts[0] == 2:
                entered.set()
        assert await asyncio.to_thread(release.wait, 20)
        return result
    monkeypatch.setattr(integration, "run_planner_agent_async", held)
    monkeypatch.setattr(api.app.state, "generation_runner", runner, raising=False)

    def start(item, auth):
        t = time.perf_counter()
        r = client.post(f"/api/trips/{item['id']}/plans/generate", headers={
            **auth, "Idempotency-Key": "dispatcher-test-key"})
        assert r.status_code == 202, r.text
        return r.json(), round((time.perf_counter() - t) * 1000, 2)
    def get(item, auth, run):
        return client.get(f"/api/trips/{item['id']}/generation-runs/{run['run_id']}", headers=auth).json()
    async def until(predicate, timeout=15):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            value = await asyncio.to_thread(predicate)
            if value:
                return value
            await asyncio.sleep(.05)
        raise AssertionError("dispatcher condition timed out")
    async def scenario():
        task = asyncio.create_task(runner.serve())
        try:
            assert await asyncio.to_thread(idle.wait, 10)
            start_time = time.perf_counter()
            first, ack1 = await asyncio.to_thread(start, trip, headers)
            other, ack2 = await asyncio.to_thread(start, second, second_headers)
            assert await asyncio.to_thread(entered.wait, 15)
            def progress():
                with factory() as db:
                    row = db.get(Run, first["run_id"])
                    return (row.metrics or {}).get("first_progress_ms")
            first_progress = await until(progress)
            read_started = time.perf_counter()
            workspace = await asyncio.to_thread(client.get, f"/api/plans/{trip['plan_id']}/workspace", headers=headers)
            workspace_ms = round((time.perf_counter() - read_started) * 1000, 2)
            assert workspace.status_code == 200
            queued, _ = await asyncio.to_thread(start, third, third_headers)
            def competing_claim():
                with factory.begin() as db:
                    return runs.claim(db, "competing-runner")
            assert await asyncio.to_thread(competing_claim) is None
            def expire():
                with factory.begin() as db:
                    db.get(Run, queued["run_id"]).queue_deadline = runs.now(db) - timedelta(seconds=1)
            await asyncio.to_thread(expire)
            # Read the database directly so status-on-read cannot perform recovery.
            def recovered():
                with factory() as db:
                    return db.get(Run, queued["run_id"]).state == "timed_out"
            await until(recovered)
            release.set()
            await until(lambda: get(trip, headers, first)["state"] == "succeeded")
            await until(lambda: get(second, second_headers, other)["state"] == "succeeded")
            elapsed = round((time.perf_counter() - start_time) * 1000, 2)
            with factory() as db:
                metrics = dict(db.get(Run, first["run_id"]).metrics)
                second_metrics = dict(db.get(Run, other["run_id"]).metrics)
            assert metrics["queue_wait_ms"] >= 0 and metrics["publication_precommit_ms"] >= 0
            report = {"ack_ms": [ack1, ack2], "first_progress_ms": first_progress,
                "two_trip_elapsed_ms": elapsed, "workspace_read_ms": workspace_ms,
                "first_run_metrics": metrics, "second_run_metrics": second_metrics,
                "conditions": "Actual serve, local PostgreSQL, scripted runtime, held execution until queue recovery; one controlled run",
                "code_sha": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()}
            if os.getenv("CADENSY_DISPATCHER_REPORT"):
                Path(os.environ["CADENSY_DISPATCHER_REPORT"]).write_text(json.dumps(report, indent=2), encoding="utf-8")
        finally:
            release.set()
            await runner.stop()
            await task
    asyncio.run(scenario())


@pytest.mark.parametrize("change", ["visibility", "role", "removed"])
def test_disclosure_rechecks_current_membership_and_visibility(product, change):
    from app.db.models import Preference, TripMembership
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    job = claim(factory)
    with factory.begin() as db:
        runs.terminate(db, trip["id"], job[0], "worker-one", job[3], "blocked", "PLANNING_BLOCKED",
                       ["REQUIRED_BUDGET_EXCEEDED"])
    url = f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}"
    assert client.get(url, headers=headers).json()["disclosures"] == ["REQUIRED_BUDGET_EXCEEDED"]
    with factory.begin() as db:
        if change == "visibility":
            pref = db.scalar(select(Preference).where(Preference.trip_membership_id == trip["membership_id"]))
            pref.budget_visibility = "planning_only" if pref.budget_visibility != "planning_only" else "everyone"
        else:
            member = db.get(TripMembership, trip["membership_id"])
            if change == "role":
                member.role = "participant"
            else:
                member.status = "removed"
    response = client.get(url, headers=headers)
    if change == "removed":
        assert response.status_code in (403, 404)
    else:
        assert response.status_code == 200
        assert response.json()["disclosures"] == []
        assert response.json()["safe_reason_code"] == "PLANNING_BLOCKED"


def test_success_rederives_visible_submission_disclosure_after_publication(product):
    from app.db.models import TripMembership, Preference
    factory, client, headers, trip, _ = product
    with factory.begin() as db:
        guest = TripMembership(trip_id=trip["id"], guest_display_name="Guest",
                               role="participant", status="joined")
        db.add(guest)
        db.flush()
        guest_id = guest.id
    first = enqueue(product)
    execute_claim(factory, claim(factory), "worker-one", Event())
    url = f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}"
    result = client.get(url, headers=headers).json()
    assert result["state"] == "succeeded", result
    assert result["disclosures"] == ["PREFERENCES_INCOMPLETE"], result
    with factory.begin() as db:
        row = db.get(Run, first["run_id"])
        # A historical private diagnostic must not be replayed after facts change.
        row.disclosures = ["PREFERENCES_INCOMPLETE", "REQUIRED_BUDGET_UNVERIFIED"]
        pref = db.scalar(select(Preference).where(Preference.trip_membership_id == trip["membership_id"]))
        pref.budget_visibility = "planning_only" if pref.budget_visibility != "planning_only" else "everyone"
    changed = client.get(url, headers=headers).json()
    assert changed["disclosures"] == ["PREFERENCES_INCOMPLETE"]
    with factory.begin() as db:
        db.get(TripMembership, guest_id).status = "removed"
    assert client.get(url, headers=headers).json()["disclosures"] == []
