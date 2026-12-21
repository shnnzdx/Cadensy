"""Server-owned composition for the canonical initial generation endpoint."""
import asyncio
from dataclasses import replace
import logging
import os
import time

from ...agents import base
from ...agents.planner_agent.capabilities import SqlAlchemyTripFactsReader, CadensyPlaceCacheReader
from ...agents.planner_agent.contracts import (PlannerRequest, PlannerBudget, LifecycleConfig,
    PlannerOutcomeStatus, ConstraintEvaluationStatus)
from ...agents.planner_agent.workspace_eligibility import workspace_eligibility
from ...agents.planner_agent.preference_projection import project_product_preferences
from ...agents.planner_agent.outbound_authorization import PlannerInputChangedError
from ...agents.planner_agent.runtime import build_deepseek_chat_model, run_planner_agent_async
from ...agents.planner_agent.providers import DeepSeekSearchAdapter, DeepSeekFetchAdapter, GeoapifyPlacesAdapter
from ...agents.planner_agent.routing import GeoapifyRoutingAdapter
from .execution_attribution import RunTimings
from .initial_publication import PublicationError, read_snapshot, publish, preferences_incomplete

log = logging.getLogger(__name__)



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
    unresolved = {c.code for c in checks if c.status is not ConstraintEvaluationStatus.SATISFIED}
    for code in ("REQUIRED_PLACE_UNRESOLVED", "REQUIRED_PLACE_NOT_SCHEDULED"):
        if code in unresolved:
            codes.append(code)
    if unresolved:
        codes.append('REQUIRED_GOAL_INCOMPLETE')
    return tuple(codes)


async def _execute(request, composition, candidates, timings, cancel_event, diagnostics, authorized_brief):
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
    def diagnose(report, checks, brief):
        timings.record_report(report, checks)
        diagnostics.extend(product_diagnostics(report, checks, brief))
    try:
        return await run_planner_agent_async(request, **composition, observer=timings,
            internal_authorized_brief=authorized_brief,
            cancel_event=signal, internal_candidate_sink=candidates.append, internal_provisional_sink=candidates.append,
            internal_diagnostics_sink=diagnose)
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
    timings = RunTimings(run_context.get('progress') if run_context else None)
    if run_context is not None:
        run_context['metric_snapshot'] = timings.snapshot
    try:
        with timings.measurements.activate():
            return _generate_next(session_factory, trip_id, actor_id, key, cancel_event, run_context, timings)
    except PublicationError as exc:
        # PublicationError codes are fixed server-side contract values; never
        # store exception strings, request input or arbitrary tool results.
        timings.record_failure(exc.code)
        raise
    except BaseException:
        timings.record_failure('EXECUTION_FAILED')
        raise
    finally:
        timings.finish()
        if run_context is not None:
            run_context['metrics'] = timings.snapshot()


def _generate_next(session_factory, trip_id, actor_id, key, cancel_event, run_context, timings):
    start = time.monotonic()
    with session_factory() as db:
        with db.begin():
            snapshot = read_snapshot(db, trip_id, actor_id, key)
            if run_context and (isinstance(snapshot, dict) or snapshot.fingerprint != run_context['fingerprint']
                    or snapshot.facts_revision != run_context['facts_revision'] or snapshot.plan_id != run_context['plan_id']):
                raise PublicationError('STALE_INPUT')
    read_done = time.monotonic()
    timings.input_confirmed()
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
    request = project_product_preferences(request, snapshot.brief)
    timings.mark('runtime_execution', runtime_started=True)
    try:
        result = asyncio.run(_execute(request, composition, candidates, timings, cancel_event, diagnostics, snapshot.brief))
    except PlannerInputChangedError:
        raise PublicationError('STALE_INPUT') from None
    except Exception:
        raise PublicationError('PLANNER_EXECUTION_FAILED', 503) from None
    if run_context:
        # A change during an already-dispatched call must also fence blocked
        # outcomes, not just successful publication.
        with session_factory.begin() as db:
            fresh = read_snapshot(db, trip_id, actor_id, key)
            if (isinstance(fresh, dict) or fresh.fingerprint != run_context['fingerprint']
                    or fresh.facts_revision != run_context['facts_revision'] or fresh.plan_id != run_context['plan_id']):
                raise PublicationError('STALE_INPUT')
    if 'OPTIONAL_PLACE_UNRESOLVED' in result.input_disclosure_codes:
        diagnostics.append('OPTIONAL_PLACE_UNRESOLVED')
    executed = time.monotonic()
    timings.record_result(result, len(candidates))
    if cancel_event is not None and cancel_event.is_set():
        raise PublicationError('CANCELLED')
    eligible = len(candidates) == 1
    if eligible and result.status is not PlannerOutcomeStatus.COMPLETED:
        eligibility = workspace_eligibility(candidates[0], snapshot.brief)
        timings.eligibility(eligibility)
        eligible = eligibility.eligible
    if not eligible:
        if len(candidates) != 1:
            timings.no_handoff()
        code = 'PLANNING_BLOCKED'
        if result.metrics and result.metrics.termination_reason.value != 'normal_completion':
            termination = result.metrics.termination_reason.value
            code = 'EXECUTION_TIMEOUT' if 'deadline' in termination or 'timeout' in termination else 'EXECUTION_INTERRUPTED'
        reason = ('A required budget could not be verified from available cost evidence.'
                  if 'REQUIRED_BUDGET_UNVERIFIED' in diagnostics else
                  'A required budget could not be met.' if 'REQUIRED_BUDGET_EXCEEDED' in diagnostics else
                  'A must-visit place could not be identified. Ask participants to confirm the name and lookup permissions.'
                    if 'REQUIRED_PLACE_UNRESOLVED' in diagnostics else
                  'A must-visit place could not be included. Review the requested places and trip constraints.'
                    if 'REQUIRED_PLACE_NOT_SCHEDULED' in diagnostics else
                  'A required planning task could not be verified.' if 'REQUIRED_GOAL_INCOMPLETE' in diagnostics else
                  'Planning could not finish. Review the trip requirements and try again.')
        return {'plan_id': None, 'status': 'blocked', 'days': [], 'blocked_code': code,
            'blocked_reason': reason,
            'generated_by': 'next_generation_planner', 'used_ai': True, 'planner_note': None,
            'disclosure_codes': diagnostics}
    timings.mark('authoritative_persistence', publication_started=True)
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
                    payload = publish(db, snapshot, candidates[0], key, cancel_event, diagnostics,
                                      run_guard=fence, eligibility_observer=timings.eligibility)
                    timings.mark('authoritative_persistence', publication_validated=True)
                    timings.finish()
                    metrics = {**timings.snapshot(),
                        'publication_precommit_ms': round((time.monotonic() - executed) * 1000, 2)}
                    runs.complete(db, trip_id, run_context['id'], run_context['owner'], run_context['fence'], payload, metrics)
                else:
                    payload = publish(db, snapshot, candidates[0], key, cancel_event, diagnostics,
                                      eligibility_observer=timings.eligibility)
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
