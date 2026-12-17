"""Opt-in controlled benchmark. Uses only scripted models and local PostgreSQL."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import statistics
import time
from threading import Event, Lock

import pytest
from sqlalchemy import select, event
from app.db.models import Trip, PlanningGenerationRun as Run
from app.domain.plans import generation_runs as runs, planner_integration as integration
from app.jobs.planning_generation import execute_claim
from tests.test_planner_pa04b_integration import product

pytestmark = pytest.mark.skipif(os.getenv('CADENSY_RUN_LIFECYCLE_BENCHMARK') != '1',
                                reason='Explicit local controlled benchmark only')


def process_peak_working_set_bytes():
    import sys
    if sys.platform != 'win32':
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return value if sys.platform == 'darwin' else value * 1024
    import ctypes
    from ctypes import wintypes
    class Counters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in ('PeakWorkingSetSize', 'WorkingSetSize',
            'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage', 'QuotaPeakNonPagedPoolUsage',
            'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    kernel = ctypes.windll.kernel32
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi = ctypes.windll.psapi
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    if not psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return counters.PeakWorkingSetSize


def test_controlled_generation_benchmark(product, monkeypatch, tmp_path):
    factory, client, headers, trip, _ = product
    engine = factory.kw['bind']
    lock = Lock()
    totals = {'connection_ms': 0.0, 'transaction_ms': 0.0}
    def checkout(connection, record, proxy):
        record.info['benchmark_checkout'] = time.perf_counter()
    def checkin(connection, record):
        started = record.info.pop('benchmark_checkout', None)
        if started is not None:
            with lock:
                totals['connection_ms'] += (time.perf_counter() - started) * 1000
    def begin(connection):
        connection.info['benchmark_begin'] = time.perf_counter()
    def finish_transaction(connection):
        started = connection.info.pop('benchmark_begin', None)
        if started is not None:
            with lock:
                totals['transaction_ms'] += (time.perf_counter() - started) * 1000
    for name, handler in (('checkout', checkout), ('checkin', checkin)):
        event.listen(engine, name, handler)
    for name, handler in (('begin', begin), ('commit', finish_transaction), ('rollback', finish_transaction)):
        event.listen(engine, name, handler)
    original = integration.run_planner_agent_async
    usage = []
    hold = [None]
    async def delayed(*args, **kwargs):
        # Identical synthetic execution delay in both modes. No live provider.
        if hold[0]:
            entered, release = hold[0]
            entered.set()
            assert await asyncio.to_thread(release.wait, 15)
        await asyncio.sleep(.15)
        result = await original(*args, **kwargs)
        if result.metrics:
            with lock:
                usage.append({'main_attempts': result.metrics.main_model_attempts,
                    'summary_attempts': result.metrics.summary_model_attempts,
                    'provider_requests': result.metrics.web_search_requests + result.metrics.web_extract_requests
                        + result.metrics.place_queries + result.metrics.route_queries,
                    'model_ms': result.metrics.model_latency_ms})
        return result
    monkeypatch.setattr(integration, 'run_planner_agent_async', delayed)
    with factory() as db:
        source = db.get(Trip, trip['id'])
        start, end = source.preferred_start_date, source.preferred_end_date

    # Reconstruct the PA-04B blocking HTTP boundary around the unchanged
    # synchronous integration, using the same authorization and database.
    from fastapi import FastAPI, Header
    from fastapi.testclient import TestClient
    from app.api import main as api
    baseline_app = FastAPI()
    @baseline_app.post('/api/trips/{trip_id}/plans/generate')
    def blocking(trip_id: str, authorization: str | None = Header(default=None),
                 x_trip_id: str | None = Header(default=None),
                 idempotency_key: str | None = Header(default=None)):
        with factory() as db:
            actor = api.current_membership(db=db, authorization=authorization, x_trip_id=x_trip_id)
            api._require_scoped_trip(db, actor, trip_id)
            actor_id = actor.id
        return integration.generate_next(factory, trip_id, actor_id, idempotency_key)
    baseline_client = TestClient(baseline_app)

    def new_trip():
        response = client.post('/api/trips', headers=headers, json={'name': 'Benchmark',
            'destination': 'Test City', 'preferred_start_date': start.isoformat(),
            'preferred_end_date': end.isoformat()})
        assert response.status_code == 200, response.text
        item = response.json()
        h = {**headers, 'X-Trip-Id': item['id']}
        response = client.put(f"/api/trips/{item['id']}/preferences/me", headers=h,
            json={'maximum_budget': 100, 'currency': 'USD', 'top_interests': ['culture']})
        assert response.status_code == 200, response.text
        return item, h

    def measure(mode):
        item, h = new_trip()
        url = f"/api/trips/{item['id']}/plans/generate"
        h = {**h, 'Idempotency-Key': 'benchmark-key-001'}
        before = dict(totals)
        cpu = time.process_time()
        t0 = time.perf_counter()
        def observations():
            return {**usage[-1], 'cpu_ms': (time.process_time() - cpu) * 1000,
                **{k: round(totals[k] - before[k], 2) for k in totals}}
        if mode == 'blocking':
            response = baseline_client.post(url, headers=h)
            assert response.status_code == 200 and response.json()['status'] == 'active', response.text
            elapsed = (time.perf_counter() - t0) * 1000
            return {'ack_ms': elapsed, 'end_to_end_ms': elapsed, **observations()}
        response = client.post(url, headers=h)
        ack = (time.perf_counter() - t0) * 1000
        assert response.status_code == 202, response.text
        status_start = time.perf_counter()
        status_response = client.get(f"/api/trips/{item['id']}/generation-runs/current", headers=h)
        status_ms = (time.perf_counter() - status_start) * 1000
        assert status_response.json()['run_id'] == response.json()['run_id']
        with factory.begin() as db:
            job = runs.claim(db, 'benchmark-worker')
        assert job and job[0] == response.json()['run_id']
        execute_claim(factory, job, 'benchmark-worker', Event())
        elapsed = (time.perf_counter() - t0) * 1000
        with factory() as db:
            row = db.get(Run, job[0])
            assert row.state == 'succeeded', row.reason
            return {'ack_ms': ack, 'status_fetch_ms': status_ms, 'end_to_end_ms': elapsed, **observations(), **(row.metrics or {})}

    samples = {}
    for mode in ('blocking', 'async'):
        measure(mode)  # warm-up
        samples[mode] = [measure(mode) for _ in range(5)]
    # Two independent Trips share the same bounded database claim contract.
    items = [new_trip() for _ in range(2)]
    t0 = time.perf_counter()
    for index, (item, h) in enumerate(items):
        response = client.post(f"/api/trips/{item['id']}/plans/generate",
            headers={**h, 'Idempotency-Key': f'concurrent-key-{index}'})
        assert response.status_code == 202
    with factory.begin() as db:
        jobs = [runs.claim(db, 'benchmark-worker') for _ in items]
    assert all(jobs)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda job: execute_claim(factory, job, 'benchmark-worker', Event()), jobs))
    concurrent_ms = (time.perf_counter() - t0) * 1000
    for job in jobs:
        with factory() as db:
            assert db.get(Run, job[0]).state == 'succeeded'

    # Repeated clicks reconnect to one run. A held execution must leave
    # ordinary Workspace reads available on a separate connection.
    item, h = new_trip()
    url = f"/api/trips/{item['id']}/plans/generate"
    ids, duplicate_ms = [], []
    for i in range(5):
        started = time.perf_counter()
        response = client.post(url, headers={**h, 'Idempotency-Key': f'duplicate-key-{i}'})
        duplicate_ms.append(round((time.perf_counter() - started) * 1000, 2))
        assert response.status_code == 202
        ids.append(response.json()['run_id'])
    assert len(set(ids)) == 1
    with factory.begin() as db:
        job = runs.claim(db, 'benchmark-worker')
    entered, release = Event(), Event()
    hold[0] = (entered, release)
    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(execute_claim, factory, job, 'benchmark-worker', Event())
        try:
            assert entered.wait(15)
            started = time.perf_counter()
            workspace = client.get(f"/api/plans/{item['plan_id']}/workspace", headers=h)
            workspace_ms = (time.perf_counter() - started) * 1000
            assert workspace.status_code == 200, workspace.text
        finally:
            release.set()
        task.result(timeout=20)
    hold[0] = None
    with factory() as db:
        assert db.get(Run, job[0]).state == 'succeeded'

    def summarize(rows):
        result = {}
        for key in sorted(set().union(*(r.keys() for r in rows))):
            values = sorted(r[key] for r in rows if isinstance(r.get(key), (int, float)))
            if values:
                result[key] = {'n': len(values), 'p50': round(statistics.median(values), 2),
                    'p95_nearest_rank': round(values[min(len(values)-1, int(.95 * len(values)))], 2)}
        return result
    report = {'conditions': 'Local PostgreSQL, scripted model, frozen place evidence, 150ms synthetic execution delay; one warm-up per mode',
        'samples': samples, 'summary': {k: summarize(v) for k, v in samples.items()},
        'two_trip_concurrent_ms': round(concurrent_ms, 2),
        'same_trip_duplicate_ack_ms': duplicate_ms,
        'workspace_read_during_held_execution_ms': round(workspace_ms, 2),
        'process_peak_working_set_bytes': process_peak_working_set_bytes(),
        'limitations': 'Small sample; P95 is descriptive only. Blocking uses a test-only reconstruction of the PA-04B HTTP boundary. No live providers or production claims.'}
    output = Path(os.environ.get('CADENSY_BENCHMARK_OUTPUT', str(tmp_path / 'benchmark.json')))
    output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    for name, handler in (('checkout', checkout), ('checkin', checkin), ('begin', begin), ('commit', finish_transaction), ('rollback', finish_transaction)):
        event.remove(engine, name, handler)
