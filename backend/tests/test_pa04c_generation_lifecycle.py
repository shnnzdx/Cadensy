"""PostgreSQL lifecycle and real scripted Runtime-to-Product evidence."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event

import pytest
from sqlalchemy import select, func, text

from app.db.models import PlanningGenerationRun as Run, PlanningGenerationKey as Key, PlanItem, Plan
from app.domain.plans import generation_runs as runs
from app.domain.plans.initial_publication import PublicationError
from app.jobs.planning_generation import execute_claim
from tests.test_planner_pa04b_integration import product


def enqueue(product, key='generation-test-001'):
    _, client, headers, trip, _ = product
    response = client.post(f"/api/trips/{trip['id']}/plans/generate",
                           headers={**headers, 'Idempotency-Key': key})
    assert response.status_code == 202, response.text
    return response.json()


def claim(factory, owner='worker-one'):
    with factory.begin() as db:
        return runs.claim(db, owner)


def test_real_runtime_publication_and_replay(product):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    second = enqueue(product, 'generation-test-002')
    assert first['run_id'] == second['run_id']
    job = claim(factory)
    assert job[0] == first['run_id']
    execute_claim(factory, job, 'worker-one', Event())
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/current", headers=headers).json()
    assert status['state'] == 'succeeded', status
    assert status['published_plan_id'] == trip['plan_id']
    assert 'owner' not in status and 'fingerprint' not in status
    assert client.post(f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'generation-test-002'}).json()['run_id'] == first['run_id']
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) == 1
        assert db.scalar(select(func.count()).select_from(Key).where(Key.run_id == first['run_id'])) == 2
    cancelled = client.post(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}/cancel", headers=headers)
    assert cancelled.json()['state'] == 'succeeded'


def test_concurrent_admission_and_claim(product):
    factory, _, _, trip, _ = product
    barrier = Barrier(4)
    def start(i):
        barrier.wait(timeout=10)
        with factory.begin() as db:
            return runs.start(db, trip['id'], trip['membership_id'], f'parallel-key-{i}')['run_id']
    with ThreadPoolExecutor(max_workers=4) as pool:
        ids = list(pool.map(start, range(4)))
    assert len(set(ids)) == 1
    barrier = Barrier(2)
    def take(owner):
        barrier.wait(timeout=10)
        return claim(factory, owner)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = list(pool.map(take, ('worker-one', 'worker-two')))
    assert sum(j is not None for j in jobs) == 1


def test_cancel_before_claim_and_explicit_retry(product):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    base = f"/api/trips/{trip['id']}/generation-runs"
    assert client.post(f"{base}/{first['run_id']}/cancel", headers=headers).json()['state'] == 'cancelled'
    assert claim(factory) is None
    replay = client.post(f"/api/trips/{trip['id']}/plans/generate",
                         headers={**headers, 'Idempotency-Key': 'generation-test-001'})
    assert replay.json()['state'] == 'cancelled'
    retry = client.post(f"{base}/{first['run_id']}/retry", headers={**headers, 'Idempotency-Key': 'retry-test-001'})
    assert retry.status_code == 202 and retry.json()['run_id'] != first['run_id']


@pytest.mark.parametrize('failure', ['cancel', 'lease', 'deadline', 'fence'])
def test_fence_rejects_late_worker(product, failure):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    job = claim(factory)
    with factory.begin() as db:
        row = db.get(Run, first['run_id'])
        if failure == 'lease':
            row.lease_until = runs.now(db) - timedelta(seconds=1)
        elif failure == 'deadline':
            row.execution_deadline = runs.now(db) - timedelta(seconds=1)
        elif failure == 'fence':
            row.fence += 1
    if failure == 'cancel':
        client.post(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}/cancel", headers=headers)
    with pytest.raises(PublicationError):
        with factory.begin() as db:
            runs.guard(db, trip['id'], job[0], 'worker-one', job[3])
    if failure == 'lease':
        assert claim(factory, 'worker-two') is None
        with factory() as db:
            assert db.get(Run, job[0]).state == 'interrupted'


def test_cancel_during_real_runtime_prevents_publication(product, monkeypatch):
    factory, client, headers, trip, _ = product
    from app.domain.plans import planner_integration as integration
    started, release = Event(), Event()
    original = integration.run_planner_agent_async
    async def pause(*args, **kwargs):
        import asyncio
        result = await original(*args, **kwargs)
        started.set()
        assert await asyncio.to_thread(release.wait, 15)
        return result
    monkeypatch.setattr(integration, 'run_planner_agent_async', pause)
    first = enqueue(product)
    job = claim(factory)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(execute_claim, factory, job, 'worker-one', Event())
        try:
            assert started.wait(20)
            client.post(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}/cancel", headers=headers)
        finally:
            release.set()
        task.result(timeout=20)
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}", headers=headers).json()
    assert status['state'] == 'cancelled'
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) == 0


def test_stale_input_rejected_before_execution(product):
    factory, client, headers, trip, _ = product
    from app.db.models import Preference
    first = enqueue(product)
    with factory.begin() as db:
        db.scalar(select(Preference).where(Preference.trip_membership_id == trip['membership_id'])).maximum_budget = 1
    execute_claim(factory, claim(factory), 'worker-one', Event())
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}", headers=headers).json()
    assert status['state'] == 'failed' and status['safe_reason_code'] == 'STALE_INPUT'
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) == 0


def test_legacy_cannot_bypass_queued_run(product):
    factory, _, _, trip, _ = product
    from app.domain.plans.initial_publication import generate_legacy
    enqueue(product)
    with pytest.raises(PublicationError, match='GENERATION_ACTIVE'):
        with factory.begin() as db:
            generate_legacy(db, trip['id'], trip['membership_id'], None, lambda x: x)


def test_queue_expiration_and_terminal_immutability(product):
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    with factory.begin() as db:
        db.get(Run, first['run_id']).queue_deadline = runs.now(db) - timedelta(seconds=1)
    assert claim(factory) is None
    with factory.begin() as db:
        runs.terminate(db, trip['id'], first['run_id'], 'old-worker', 1, 'failed', 'ERROR')
        assert db.get(Run, first['run_id']).state == 'timed_out'


def _process_claim(url, barrier, output, owner):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(url)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        barrier.wait(timeout=30)
        with factory.begin() as db:
            result = runs.claim(db, owner)
        output.put(result[0] if result else None)
    finally:
        engine.dispose()


def test_two_processes_claim_one_run(product):
    import multiprocessing
    factory, _, _, _, _ = product
    first = enqueue(product)
    ctx = multiprocessing.get_context('spawn')
    barrier, output = ctx.Barrier(2), ctx.Queue()
    url = factory.kw['bind'].url.render_as_string(hide_password=False)
    workers = [ctx.Process(target=_process_claim, args=(url, barrier, output, owner))
               for owner in ('process-one', 'process-two')]
    for worker in workers:
        worker.start()
    try:
        results = [output.get(timeout=40), output.get(timeout=40)]
    finally:
        for worker in workers:
            worker.join(timeout=10)
    assert all(worker.exitcode == 0 for worker in workers)
    assert sorted(x for x in results if x) == [first['run_id']]


def test_publication_wins_cancel_and_rolls_back_on_failure(product, monkeypatch):
    from app.domain.plans import initial_publication as publication
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    job = claim(factory)
    entered, release, cancel_started = Event(), Event(), Event()
    original = publication.validate_candidate
    def pause(*args, **kwargs):
        entered.set()
        assert release.wait(20)
        return original(*args, **kwargs)
    monkeypatch.setattr(publication, 'validate_candidate', pause)
    def cancel_request():
        cancel_started.set()
        return client.post(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}/cancel", headers=headers)
    with ThreadPoolExecutor(max_workers=2) as pool:
        execution = pool.submit(execute_claim, factory, job, 'worker-one', Event())
        try:
            assert entered.wait(20)
            cancellation = pool.submit(cancel_request)
            assert cancel_started.wait(10)
        finally:
            release.set()
        execution.result(timeout=20)
        assert cancellation.result(timeout=20).json()['state'] == 'succeeded'
    with factory() as db:
        assert db.get(Run, first['run_id']).published_plan_id == trip['plan_id']


def test_publication_failure_rolls_back_run_and_workspace(product, monkeypatch):
    from app.domain.plans import initial_publication as publication
    factory, client, headers, trip, _ = product
    first = enqueue(product)
    def fail(*args, **kwargs):
        raise RuntimeError('injected failure')
    monkeypatch.setattr(publication, 'initialize_workspace_cards', fail)
    execute_claim(factory, claim(factory), 'worker-one', Event())
    with factory() as db:
        row = db.get(Run, first['run_id'])
        assert row.state == 'failed' and row.published_plan_id is None
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) == 0


def test_retry_budget_and_key_operation_binding(product):
    factory, client, headers, trip, _ = product
    current = enqueue(product)
    base = f"/api/trips/{trip['id']}/generation-runs"
    for i in range(2):
        client.post(f"{base}/{current['run_id']}/cancel", headers=headers)
        key = f'retry-budget-{i}'
        response = client.post(f"{base}/{current['run_id']}/retry",
                               headers={**headers, 'Idempotency-Key': key})
        assert response.status_code == 202, response.text
        conflict = client.post(f"/api/trips/{trip['id']}/plans/generate",
                               headers={**headers, 'Idempotency-Key': key})
        assert conflict.status_code == 409
        current = response.json()
    terminal = client.post(f"{base}/{current['run_id']}/cancel", headers=headers).json()
    assert not terminal['retry_available']
    assert client.post(f"{base}/{current['run_id']}/retry",
                       headers={**headers, 'Idempotency-Key': 'retry-budget-final'}).status_code == 409

def test_cancel_during_model_call_is_cooperative_and_bounded(product, monkeypatch):
    import asyncio
    import time
    from tests.test_planner_agent_pa01 import ScriptedChatModel
    factory, client, headers, trip, _ = product
    entered = Event()
    async def wait_for_cancellation(self, *args, **kwargs):
        entered.set()
        await asyncio.Event().wait()
    monkeypatch.setattr(ScriptedChatModel, '_agenerate', wait_for_cancellation)
    first = enqueue(product)
    job = claim(factory)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(execute_claim, factory, job, 'worker-one', Event())
        assert entered.wait(20)
        started = time.monotonic()
        response = client.post(f"/api/trips/{trip['id']}/generation-runs/{first['run_id']}/cancel", headers=headers)
        assert response.status_code == 200
        task.result(timeout=8)
        assert time.monotonic() - started < 8
    with factory() as db:
        row = db.get(Run, first['run_id'])
        assert row.state == 'cancelled' and row.published_plan_id is None
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) == 0