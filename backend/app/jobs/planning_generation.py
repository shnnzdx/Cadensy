"""Bounded in-process dispatcher for durable planning runs."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import logging
import threading
import time

from ..domain.plans import generation_runs as runs, planner_integration
from ..domain.plans.initial_publication import PublicationError
from ..db.models import PlanningGenerationRun as Run

log = logging.getLogger(__name__)
LOCAL_LIMIT = 2


def _phase(tool):
    if tool in ('search_web', 'search_places', 'get_place_details', 'read_web_page', 'get_route',
                'record_research_fact', 'read_research_evidence'):
        return 'researching'
    if tool in ('optimize_itinerary',):
        return 'optimizing'
    if tool in ('repair_itinerary',):
        return 'refining'
    if tool in ('validate_draft_itinerary', 'validate_draft_itinerary_tool'):
        return 'checking'
    # Only runs.begin_publication owns the authoritative 'finalizing' phase.
    if tool in ('update_draft_itinerary', 'update_planning_skeleton'):
        return 'planning'
    return None


def execute_claim(session_factory, claim, owner, shutdown):
    run_id, trip_id, actor_id, fence, _ = claim
    cancel = threading.Event()
    done = threading.Event()
    wake = threading.Event()
    phase_lock = threading.Lock()
    latest_phase = [None]
    context = {}

    def available_metrics():
        # A final worker snapshot takes precedence over a live checkpoint.
        if 'metrics' in context:
            return context['metrics']
        snapshot = context.get('metric_snapshot')
        return snapshot() if snapshot else None

    def progress(tool):
        phase = _phase(tool)
        if phase:
            with phase_lock:
                first = latest_phase[0] is None
                latest_phase[0] = phase
            if first:
                wake.set()

    def pulse():
        while not done.is_set():
            if shutdown.is_set():
                cancel.set()
                return
            try:
                with session_factory.begin() as db:
                    with phase_lock:
                        current = latest_phase[0]
                    runs.heartbeat(db, trip_id, run_id, owner, fence, current, metrics=available_metrics())
            except Exception:
                cancel.set()
                return
            wake.wait(1)
            wake.clear()

    watcher = None
    try:
        if shutdown.is_set():
            raise PublicationError('SHUTDOWN')
        with session_factory.begin() as db:
            runs.guard(db, trip_id, run_id, owner, fence)
        if shutdown.is_set():
            raise PublicationError('SHUTDOWN')
        watcher = threading.Thread(target=pulse, name='planning-lease', daemon=True)
        watcher.start()
        with session_factory() as db:
            row = db.get(Run, run_id)
            if not row:
                return
            context = dict(id=run_id, owner=owner, fence=fence, fingerprint=row.fingerprint,
                           facts_revision=row.facts_revision, plan_id=row.plan_id, progress=progress, shutdown=shutdown)
        result = planner_integration.generate_next(session_factory, trip_id, actor_id, run_id,
                                                  cancel_event=cancel, run_context=context)
        if result.get('status') != 'active':
            with session_factory.begin() as db:
                reason = result.get('blocked_code', 'PLANNING_BLOCKED')
                state = 'timed_out' if reason == 'EXECUTION_TIMEOUT' else 'blocked'
                runs.terminate(db, trip_id, run_id, owner, fence, state, reason,
                               result.get('disclosure_codes', ()), metrics=available_metrics())
    except BaseException as exc:
        reason = exc.code if isinstance(exc, PublicationError) else 'EXECUTION_FAILED'
        if reason not in ('STALE_INPUT', 'STALE_CANDIDATE', 'ORGANIZER_REQUIRED', 'WORKSPACE_EXISTS', 'SHUTDOWN', 'RUN_FENCE_REJECTED'):
            reason = 'EXECUTION_FAILED'
        try:
            with session_factory.begin() as db:
                runs.terminate(db, trip_id, run_id, owner, fence,
                    'interrupted' if shutdown.is_set() else 'failed', 'SHUTDOWN' if shutdown.is_set() else reason,
                    metrics=available_metrics())
        except Exception:
            log.warning('planning termination could not be persisted; lease recovery applies')
        if isinstance(exc, (KeyboardInterrupt, SystemExit)):
            raise
    finally:
        done.set()
        wake.set()
        if watcher:
            watcher.join(timeout=2)


class GenerationRunner:
    def __init__(self, session_factory):
        from ..db.models import new_id
        self.factory = session_factory
        self.owner = new_id()
        self.shutdown = threading.Event()
        self.pool = ThreadPoolExecutor(max_workers=LOCAL_LIMIT, thread_name_prefix='planning-run')
        self.tasks = set()
        self.wake = asyncio.Event()
        self.loop = None

    def _claim(self):
        with self.factory.begin() as db:
            if self.shutdown.is_set():
                return None
            job = runs.claim(db, self.owner)
            if job and self.shutdown.is_set():
                runs.terminate(db, job[1], job[0], self.owner, job[3], 'interrupted', 'SHUTDOWN')
                return None
            return job

    def notify(self):
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.wake.set)

    async def serve(self):
        loop = asyncio.get_running_loop()
        self.loop = loop
        idle = 0
        last_prune = time.monotonic()
        last_recovery = 0
        while not self.shutdown.is_set():
            self.tasks = {task for task in self.tasks if not task.done()}
            try:
                if time.monotonic() - last_recovery >= 1:
                    def recover():
                        with self.factory.begin() as db:
                            runs.recover(db)
                    await asyncio.to_thread(recover)
                    last_recovery = time.monotonic()
                if time.monotonic() - last_prune >= 60:
                    def prune():
                        with self.factory.begin() as db:
                            runs.prune(db)
                    await asyncio.to_thread(prune)
                    last_prune = time.monotonic()
                if len(self.tasks) < LOCAL_LIMIT:
                    claim = await asyncio.to_thread(self._claim)
                    if claim:
                        if self.shutdown.is_set():
                            def release():
                                with self.factory.begin() as db:
                                    runs.terminate(db, claim[1], claim[0], self.owner, claim[3], 'interrupted', 'SHUTDOWN')
                            await asyncio.to_thread(release)
                            break
                        self.tasks.add(loop.run_in_executor(self.pool, execute_claim, self.factory,
                                                            claim, self.owner, self.shutdown))
                        idle = 0
                        continue
                idle = min(idle + 1, 4)
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=min(2.0, 0.2 * (2 ** idle)))
                except asyncio.TimeoutError:
                    pass
                self.wake.clear()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.warning('planning dispatcher unavailable')
                await asyncio.sleep(2)

    async def stop(self):
        self.shutdown.set()
        self.wake.set()
        if self.tasks:
            await asyncio.wait(self.tasks, timeout=5)
        self.pool.shutdown(wait=False, cancel_futures=True)
