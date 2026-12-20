"""Offline worker regressions; only scripted model and providers are substituted."""
from threading import Event

import pytest
from langchain_core.messages import AIMessage

from app.db.models import PlanningGenerationRun as Run
from app.domain.plans import generation_runs as runs, planner_integration as integration
from app.jobs.planning_generation import execute_claim
from tests.test_pa04c_generation_lifecycle import claim, enqueue
from tests.test_planner_pa04b_integration import product
from tests.test_planner_agent_pa01 import ScriptedChatModel


def test_blocked_worker_keeps_execution_metrics(product, monkeypatch):
    factory, client, headers, trip, composition = product

    def no_draft(f):
        args = composition(f)
        args['model'] = ScriptedChatModel(responses=[AIMessage(content='Unable to propose a schedule.')])
        return args

    monkeypatch.setattr(integration, 'compose_next', no_draft)
    descriptor = enqueue(product)
    execute_claim(factory, claim(factory), 'worker-one', Event())
    with factory() as db:
        row = db.get(Run, descriptor['run_id'])
        assert row.state == 'blocked', (row.state, row.reason)
        assert 'execution_ms' in row.metrics, row.metrics
        assert row.metrics['provider_calls'] == 0
        assert row.metrics['stage_attribution']['candidate_handoffs'] == 0
    public = client.get(f"/api/trips/{trip['id']}/generation-runs/current", headers=headers).json()
    assert public['safe_reason_code'] == 'PLANNING_BLOCKED'
    assert 'metrics' not in public and 'stage_attribution' not in public


def test_success_worker_keeps_measurements_without_public_diagnostics(product):
    factory, client, headers, trip, _ = product
    run = enqueue(product)
    execute_claim(factory, claim(factory), 'worker-one', Event())
    with factory() as db:
        row = db.get(Run, run['run_id'])
        assert row.state == 'succeeded', row.reason
        assert row.metrics['measurement_state'] == 'finished'
        assert row.metrics['validation_calls'] >= 2
        assert row.metrics['stage_attribution']['workspace_eligible']
        assert row.metrics['stage_attribution']['publication_validated']
    public = client.get(f"/api/trips/{trip['id']}/generation-runs/current", headers=headers).json()
    assert 'metrics' not in public


@pytest.mark.parametrize('state', ['failed', 'blocked', 'cancelled', 'timed_out', 'interrupted'])
def test_terminal_and_stale_worker_metrics_fence(product, state):
    from datetime import timedelta
    factory, _, _, trip, _ = product
    run = enqueue(product)
    job = claim(factory)
    checkpoint = {'measurement_state': 'checkpoint', 'provider_calls': 1}
    with factory.begin() as db:
        runs.heartbeat(db, trip['id'], job[0], 'worker-one', job[3], metrics=checkpoint)
        row = db.get(Run, job[0])
        if state == 'cancelled':
            row.cancel_requested = True
        elif state == 'timed_out':
            row.execution_deadline = runs.now(db) - timedelta(seconds=1)
        elif state == 'interrupted':
            row.lease_until = runs.now(db) - timedelta(seconds=1)
    with factory.begin() as db:
        runs.terminate(db, trip['id'], job[0], 'worker-one', job[3], state, 'TEST',
                       metrics={'measurement_state': 'finished', 'provider_calls': 2})
        row = db.get(Run, run['run_id'])
        assert row.state == state
        assert row.metrics['provider_calls'] == 2
        assert 'queue_wait_ms' in row.metrics
    with factory.begin() as db:
        runs.terminate(db, trip['id'], job[0], 'worker-one', job[3], 'failed', 'TEST',
                       metrics={'provider_calls': 999})
        assert db.get(Run, job[0]).metrics['provider_calls'] == 2


def test_recovery_retains_checkpoint_not_late_worker_metrics(product):
    from datetime import timedelta
    factory, _, _, trip, _ = product
    run = enqueue(product)
    job = claim(factory)
    with factory.begin() as db:
        runs.heartbeat(db, trip['id'], job[0], 'worker-one', job[3],
                       metrics={'measurement_state': 'checkpoint', 'provider_calls': 1})
        db.get(Run, job[0]).lease_until = runs.now(db) - timedelta(seconds=1)
    with factory.begin() as db:
        runs.recover(db)
    with factory.begin() as db:
        runs.terminate(db, trip['id'], job[0], 'worker-one', job[3], 'failed', 'TEST',
                       metrics={'measurement_state': 'finished', 'provider_calls': 99})
        row = db.get(Run, run['run_id'])
        assert row.state == 'interrupted'
        assert row.metrics['measurement_state'] == 'checkpoint'
        assert row.metrics['provider_calls'] == 1


def test_publication_exception_retains_runtime_metrics(product, monkeypatch):
    factory, _, _, _, _ = product
    def fail(*args, **kwargs):
        raise RuntimeError('private-exception-canary')
    monkeypatch.setattr(integration, 'publish', fail)
    run = enqueue(product)
    execute_claim(factory, claim(factory), 'worker-one', Event())
    with factory() as db:
        row = db.get(Run, run['run_id'])
        assert row.state == 'failed'
        assert row.metrics['main_attempts'] > 0
        assert row.metrics['stage_attribution']['failure_reason'] == 'PUBLICATION_FAILED'
        assert 'private-exception-canary' not in repr(row.metrics)


@pytest.mark.parametrize('fault, expected', [
    ('binding', 'CANDIDATE_REJECTED'), ('stale', 'STALE_CANDIDATE'),
])
def test_worker_distinguishes_candidate_revalidation_and_staleness(product, monkeypatch, fault, expected):
    from dataclasses import replace
    from app.agents.planner_agent import handoff
    factory, _, _, _, _ = product
    original = handoff.capture_candidate

    def corrupt(*args, **kwargs):
        candidate = original(*args, **kwargs)
        if fault == 'binding':
            return replace(candidate, handoff_fingerprint='synthetic-corrupt-binding')
        return replace(candidate, result=replace(candidate.result, source_input_fingerprint='synthetic-stale'))

    monkeypatch.setattr(handoff, 'capture_candidate', corrupt)
    run = enqueue(product)
    execute_claim(factory, claim(factory), 'worker-one', Event())
    with factory() as db:
        row = db.get(Run, run['run_id'])
        assert row.state == 'failed'
        stage = row.metrics['stage_attribution']
        assert stage['candidate_handoffs'] == 1
        assert stage['failure_reason'] == expected
        if fault == 'binding':
            assert stage['eligibility_blockers'] == ['CANDIDATE_REJECTED']
        assert 'synthetic-corrupt-binding' not in repr(row.metrics)
        assert 'synthetic-stale' not in repr(row.metrics)


def test_cancelled_worker_retains_actual_execution_metrics(product, monkeypatch):
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    factory, client, headers, trip, _ = product
    started, release = Event(), Event()
    original = integration.run_planner_agent_async

    async def pause_after_runtime(*args, **kwargs):
        result = await original(*args, **kwargs)
        started.set()
        assert await asyncio.to_thread(release.wait, 10)
        return result

    monkeypatch.setattr(integration, 'run_planner_agent_async', pause_after_runtime)
    run = enqueue(product)
    job = claim(factory)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(execute_claim, factory, job, 'worker-one', Event())
        try:
            assert started.wait(15)
            response = client.post(
                f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}/cancel", headers=headers)
            assert response.status_code == 200
        finally:
            release.set()
        task.result(timeout=15)
    with factory() as db:
        row = db.get(Run, run['run_id'])
        assert row.state == 'cancelled'
        assert row.metrics['main_attempts'] > 0
        assert row.metrics['validation_calls'] > 0
        assert row.metrics['stage_attribution']['candidate_handoffs'] == 1
