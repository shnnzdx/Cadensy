"""Server-owned composition for the canonical initial generation endpoint."""
import asyncio
from dataclasses import replace
import logging
import inspect
import threading
import os
import time

from ...agents import base
from ...agents.planner_agent.capabilities import SqlAlchemyTripFactsReader, CadensyPlaceCacheReader
from ...agents.planner_agent.contracts import (PlannerRequest, PlannerBudget, LifecycleConfig,
    PlannerOutcomeStatus, ConstraintEvaluationStatus)
from ...agents.planner_agent.workspace_eligibility import workspace_eligibility
from ...agents.planner_agent.runtime import build_deepseek_chat_model, run_planner_agent_async
from ...agents.planner_agent.providers import DeepSeekSearchAdapter, DeepSeekFetchAdapter, GeoapifyPlacesAdapter
from ...agents.planner_agent.routing import GeoapifyRoutingAdapter
from .initial_publication import PublicationError, read_snapshot, publish, preferences_incomplete

log = logging.getLogger(__name__)



class RunTimings:
    """Collect durations and fixed categories only. Never retain tool arguments or results."""
    def __init__(self, progress=None):
        self.progress = progress
        self._lock = threading.Lock()
        self.provider_ms = 0.0
        self.provider_wall_ms = 0.0
        self.provider_calls = 0
        self._provider_active = 0
        self._provider_start = 0.0
        self.validation_ms = 0.0
        self.optimization_repair_ms = 0.0

    def bind_run(self, **kwargs):
        pass

    def capture_final_grounding(self, workspace):
        pass

    def record_validation_snapshot(self, report):
        pass

    def record(self, event, payload=None, **kwargs):
        payload = payload or {}
        if self.progress and event in ('tool_call_requested', 'planner_progress'):
            self.progress(payload.get('tool_name'))
        if event in ('tool_call_finished', 'tool_call_error') and payload.get('tool_name') == 'validate_draft_itinerary':
            with self._lock:
                self.validation_ms += payload.get('latency_ms', 0)
        if event in ('tool_call_finished', 'tool_call_error') and payload.get('tool_name') in (
                'optimize_itinerary', 'repair_itinerary'):
            with self._lock:
                self.optimization_repair_ms += payload.get('latency_ms', 0)

    def timed_provider(self, provider):
        if provider is None:
            return None
        timings = self
        class TimedProvider:
            def __getattr__(self, name):
                method = getattr(provider, name)
                if not inspect.iscoroutinefunction(method):
                    return method
                async def measured(*args, **kwargs):
                    start = time.perf_counter()
                    with timings._lock:
                        timings.provider_calls += 1
                        if timings._provider_active == 0:
                            timings._provider_start = start
                        timings._provider_active += 1
                    try:
                        return await method(*args, **kwargs)
                    finally:
                        with timings._lock:
                            end = time.perf_counter()
                            timings.provider_ms += (end - start) * 1000
                            timings._provider_active -= 1
                            if timings._provider_active == 0:
                                timings.provider_wall_ms += (end - timings._provider_start) * 1000
                return measured
        return TimedProvider()


def product_diagnostics(report, checks, brief):
    """Project internal diagnostics for the organizer without private values."""
    codes = []
    if brief and preferences_incomplete(brief):
        codes.append('PREFERENCES_INCOMPLETE')
    budgets = [c for c in brief.hard_constraints if c.kind == 'budget_ceiling'] if brief else []
    visible = bool(budgets) and all(c.visibility in ('everyone', 'organizer') or
        (c.constraint_id == 'hc-budget-ceiling' and brief.member_preferences and all(
            p.budget_visibility in ('everyone', 'organizer') for p in brief.member_preferences if p.submitted))
        for c in budgets)
    if visible:
        states = {e.status for e in report.constraint_evaluations if e.kind == 'budget_ceiling'}
        if ConstraintEvaluationStatus.VIOLATED in states:
            codes.append('REQUIRED_BUDGET_EXCEEDED')
        elif ConstraintEvaluationStatus.INSUFFICIENT_DATA in states:
            codes.append('REQUIRED_BUDGET_UNVERIFIED')
    if any(c.status is not ConstraintEvaluationStatus.SATISFIED for c in checks):
        codes.append('REQUIRED_GOAL_INCOMPLETE')
    return tuple(codes)


async def _execute(request, composition, candidates, timings, cancel_event, diagnostics):
    composition = dict(composition)
    for key in ('geo_provider', 'routing_provider'):
        if key in composition:
            composition[key] = timings.timed_provider(composition[key])
    for key in ('web_search_providers', 'web_extract_providers'):
        if key in composition:
            composition[key] = tuple(timings.timed_provider(p) for p in composition[key])
    signal = asyncio.Event() if cancel_event is not None else None
    async def watch():
        while not cancel_event.is_set():
            await asyncio.sleep(0.05)
        signal.set()
    watcher = asyncio.create_task(watch()) if signal else None
    if signal and cancel_event.is_set():
        signal.set()
    try:
        return await run_planner_agent_async(request, **composition, observer=timings,
            cancel_event=signal, internal_candidate_sink=candidates.append, internal_provisional_sink=candidates.append,
            internal_diagnostics_sink=lambda report, checks, brief:
                diagnostics.extend(product_diagnostics(report, checks, brief)))
    finally:
        if watcher:
            watcher.cancel()
            try:
                await watcher
            except asyncio.CancelledError:
                pass

def selected_runtime():
    value = os.getenv('CADENSY_PLANNER_RUNTIME', 'legacy').strip().lower()
    if value not in ('legacy', 'next'):
        raise PublicationError('RUNTIME_CONFIGURATION_ERROR', 503)
    return value


def compose_next(session_factory):
    config = base.provider_catalog().get('deepseek')
    if base.is_mocked() or not base.deepseek_runtime_configuration_ready() or not config:
        raise PublicationError('RUNTIME_CONFIGURATION_ERROR', 503)
    geo = base._clean_env('GEOAPIFY_API_KEY')
    return dict(model=build_deepseek_chat_model(api_key=config.api_key, model_name=config.model,
            base_url=config.base_url), trip_reader=SqlAlchemyTripFactsReader(session_factory),
        place_reader=CadensyPlaceCacheReader(session_factory),
        web_search_providers=(DeepSeekSearchAdapter(api_key=config.api_key),),
        web_extract_providers=(DeepSeekFetchAdapter(api_key=config.api_key),),
        geo_provider=GeoapifyPlacesAdapter(api_key=geo) if geo else None,
        routing_provider=GeoapifyRoutingAdapter(api_key=geo) if geo else None,
        protected_secrets=tuple(x for x in (config.api_key, geo) if x), **product_planner_options())


def product_planner_options():
    """The explicitly selected Next runtime uses the supported planning capabilities."""
    return dict(exact_lookup_enabled=True, planning_reliability_enabled=True,
        controlled_draft_enabled=True, evidence_planning_enabled=True,
        semantic_repair_enabled=True, candidate_discovery_enabled=True,
        enable_summarization=False)


def generate_next(session_factory, trip_id, actor_id, key, cancel_event=None, run_context=None):
    start = time.monotonic()
    with session_factory() as db:
        with db.begin():
            snapshot = read_snapshot(db, trip_id, actor_id, key)
            if run_context and (isinstance(snapshot, dict) or snapshot.fingerprint != run_context['fingerprint']
                    or snapshot.facts_revision != run_context['facts_revision'] or snapshot.plan_id != run_context['plan_id']):
                raise PublicationError('STALE_INPUT')
    read_done = time.monotonic()
    if isinstance(snapshot, dict):
        return snapshot
    if cancel_event is not None and cancel_event.is_set():
        raise PublicationError('CANCELLED')
    try:
        composition = compose_next(session_factory)
    except PublicationError:
        raise
    except Exception:
        raise PublicationError('RUNTIME_CONFIGURATION_ERROR', 503) from None
    # Recheck immediately before entering the external runtime. The transaction
    # ends before any model or provider call is made.
    if run_context:
        from . import generation_runs as runs
        if run_context.get('shutdown') and run_context['shutdown'].is_set():
            raise PublicationError('SHUTDOWN')
        with session_factory.begin() as db:
            fresh = read_snapshot(db, trip_id, actor_id, key)
            if (isinstance(fresh, dict) or fresh.fingerprint != run_context['fingerprint']
                    or fresh.facts_revision != run_context['facts_revision'] or fresh.plan_id != run_context['plan_id']):
                raise PublicationError('STALE_INPUT')
            runs.guard(db, trip_id, run_context['id'], run_context['owner'], run_context['fence'])
        if (cancel_event and cancel_event.is_set()) or (run_context.get('shutdown') and run_context['shutdown'].is_set()):
            raise PublicationError('CANCELLED')
    candidates, diagnostics = [], []
    request = PlannerRequest(trip_id=trip_id, actor_membership_id=actor_id,
        goal='Plan the confirmed trip dates using the authorized trip preferences.',
        budget=replace(PlannerBudget(), lifecycle=LifecycleConfig(overall_deadline_seconds=120)))
    timings = RunTimings(run_context.get('progress') if run_context else None)
    try:
        result = asyncio.run(_execute(request, composition, candidates, timings, cancel_event, diagnostics))
    except Exception:
        raise PublicationError('PLANNER_EXECUTION_FAILED', 503) from None
    executed = time.monotonic()
    if run_context:
        m = result.metrics
        run_context['metrics'] = {
            'execution_ms': round((executed - read_done) * 1000, 2),
            'provider_call_ms': round(timings.provider_ms, 2),
            'provider_wall_ms': round(timings.provider_wall_ms, 2),
            'provider_calls': timings.provider_calls,
            'optimization_repair_call_ms': round(timings.optimization_repair_ms, 2),
            'validation_call_ms': round(timings.validation_ms, 2),
            'model_ms': m.model_latency_ms if m else 0,
            'main_attempts': m.main_model_attempts if m else 0,
            'summary_attempts': m.summary_model_attempts if m else 0,
            'cache_hits': m.cache_hits if m else 0,
            'input_tokens_reported': m.input_tokens_reported if m else None,
            'output_tokens_reported': m.output_tokens_reported if m else None,
        }
    log.info('initial_planning model_ms=%d provider_ms=%.1f optimization_repair_ms=%.1f',
        result.metrics.model_latency_ms if result.metrics else 0, timings.provider_ms,
        timings.optimization_repair_ms)
    if cancel_event is not None and cancel_event.is_set():
        raise PublicationError('CANCELLED')
    if (len(candidates) != 1 or
            (result.status is not PlannerOutcomeStatus.COMPLETED and
             not workspace_eligibility(candidates[0], snapshot.brief).eligible)):
        code = 'PLANNING_BLOCKED'
        if result.metrics and result.metrics.termination_reason.value != 'normal_completion':
            termination = result.metrics.termination_reason.value
            code = 'EXECUTION_TIMEOUT' if 'deadline' in termination or 'timeout' in termination else 'EXECUTION_INTERRUPTED'
        reason = ('A required budget could not be verified from available cost evidence.'
                  if 'REQUIRED_BUDGET_UNVERIFIED' in diagnostics else
                  'A required budget could not be met.' if 'REQUIRED_BUDGET_EXCEEDED' in diagnostics else
                  'A required planning task could not be verified.' if 'REQUIRED_GOAL_INCOMPLETE' in diagnostics else
                  'Planning could not finish. Review the trip requirements and try again.')
        return {'plan_id': None, 'status': 'blocked', 'days': [], 'blocked_code': code,
            'blocked_reason': reason,
            'generated_by': 'next_generation_planner', 'used_ai': True, 'planner_note': None,
            'disclosure_codes': diagnostics}
    try:
        if run_context:
            from . import generation_runs as runs
            with session_factory.begin() as db:
                runs.begin_publication(db, trip_id, run_context['id'], run_context['owner'], run_context['fence'])
        with session_factory() as db:
            with db.begin():
                if run_context:
                    from . import generation_runs as runs
                    def fence(session):
                        runs.guard(session, trip_id, run_context['id'], run_context['owner'], run_context['fence'])
                    payload = publish(db, snapshot, candidates[0], key, cancel_event, diagnostics, run_guard=fence)
                    metrics = {**run_context.get('metrics', {}),
                        'publication_precommit_ms': round((time.monotonic() - executed) * 1000, 2)}
                    runs.complete(db, trip_id, run_context['id'], run_context['owner'], run_context['fence'], payload, metrics)
                else:
                    payload = publish(db, snapshot, candidates[0], key, cancel_event, diagnostics)
                if cancel_event is not None and cancel_event.is_set():
                    raise PublicationError('CANCELLED')
    except PublicationError:
        raise
    except Exception:
        raise PublicationError('PUBLICATION_FAILED', 503) from None
    finally:
        done = time.monotonic()
        # No trip facts, provider payloads, identities or private constraints in logs.
        log.info('initial_planning read_ms=%.1f execute_ms=%.1f publish_ms=%.1f total_ms=%.1f',
            (read_done-start)*1000, (executed-read_done)*1000, (done-executed)*1000, (done-start)*1000)
    return payload
