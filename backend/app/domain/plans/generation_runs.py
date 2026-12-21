"""Durable initial-planning lifecycle. All authority is held in PostgreSQL."""
from datetime import timedelta
import os
import re
from sqlalchemy import select, func, text, delete
from ...db.models import (PlanningGenerationRun as Run, PlanningGenerationKey as Key,
                           Trip, TripMembership, new_id)
from ..membership_policy import is_current_participant
from .initial_publication import PublicationError, read_snapshot, preferences_incomplete

ACTIVE = ('queued', 'running', 'publishing')
TERMINAL = ('succeeded', 'blocked', 'cancelled', 'failed', 'interrupted', 'timed_out')
PHASES = ('preparing', 'researching', 'planning', 'optimizing', 'checking', 'refining', 'finalizing')
LEASE_SECONDS = 15
QUEUE_SECONDS = 60
EXECUTION_SECONDS = 125
RETENTION_DAYS = 30
GLOBAL_LIMIT = 2
QUEUE_LIMIT = 32
MAX_ATTEMPTS = 3
SAFE_DISCLOSURES = ('PREFERENCES_INCOMPLETE', 'REQUIRED_BUDGET_EXCEEDED', 'REQUIRED_BUDGET_UNVERIFIED', 'REQUIRED_GOAL_INCOMPLETE',
                    'REQUIRED_PLACE_UNRESOLVED', 'REQUIRED_PLACE_NOT_SCHEDULED', 'OPTIONAL_PLACE_UNRESOLVED')


def now(db):
    return db.scalar(select(func.clock_timestamp()))


def _lock_trip_actor(db, trip_id, actor_id, organizer=False):
    trip = db.scalar(select(Trip).where(Trip.id == trip_id).with_for_update())
    actor = db.scalar(select(TripMembership).where(TripMembership.id == actor_id,
        TripMembership.trip_id == trip_id).with_for_update())
    if not trip or not actor or not is_current_participant(actor) or (organizer and actor.role != 'organizer'):
        raise PublicationError('ORGANIZER_REQUIRED' if organizer else 'RUN_NOT_FOUND', 403 if organizer else 404)
    return actor


def _run(db, trip_id, run_id=None, lock=False):
    q = select(Run).where(Run.trip_id == trip_id)
    if run_id:
        q = q.where(Run.id == run_id)
    q = q.order_by(Run.created_at.desc(), Run.id.desc()).limit(1).execution_options(populate_existing=True)
    row = db.scalar(q.with_for_update() if lock else q)
    if not row:
        raise PublicationError('RUN_NOT_FOUND', 404)
    return row


def descriptor(row, organizer=False, disclosures=()):
    return dict(contract_version=1, run_id=row.id, state=row.state, phase=row.phase,
        state_version=row.version, created_at=row.created_at.isoformat(), updated_at=row.updated_at.isoformat(),
        cancellation_available=organizer and row.state in ACTIVE and not row.cancel_requested,
        cancellation_requested=row.cancel_requested,
        attempt_limit_reached=organizer and row.attempt_number >= MAX_ATTEMPTS,
        retry_available=organizer and row.attempt_number < MAX_ATTEMPTS and row.state in ('blocked', 'cancelled', 'failed', 'interrupted', 'timed_out'),
        safe_reason_code=(disclosures[0] if disclosures and row.state == 'blocked' else row.reason),
        published_plan_id=row.published_plan_id,
        disclosures=list(disclosures) if organizer else [])


def project(db, row, actor):
    # Historical diagnostics are visible only to their still-authorized organizer
    # when the current planning facts match the original input.
    codes = ()
    if actor.role == 'organizer' and actor.id == row.actor_id and row.disclosures:
        from ...agents.planner_agent.capabilities import SqlAlchemyTripFactsReader
        from ...agents.planner_agent.completion import brief_fingerprint
        trip = db.get(Trip, row.trip_id)
        if trip:
            try:
                brief = SqlAlchemyTripFactsReader(None).read_in_session(
                    db, trip_id=row.trip_id, actor_membership_id=actor.id)
                if trip.planning_facts_revision == row.facts_revision and brief_fingerprint(brief) == row.fingerprint:
                    codes = [c for c in row.disclosures if c in SAFE_DISCLOSURES]
                elif row.state == 'succeeded':
                    # Publication changes the plan fingerprint. Re-derive current
                    # submission status; an optional lookup disclosure is a
                    # code-only result of this generation and remains visible
                    # only while the originating planning facts are unchanged.
                    codes = ['PREFERENCES_INCOMPLETE'] if ('PREFERENCES_INCOMPLETE' in row.disclosures
                                                         and preferences_incomplete(brief)) else []
                    if (trip.planning_facts_revision == row.facts_revision
                            and 'OPTIONAL_PLACE_UNRESOLVED' in row.disclosures):
                        codes.append('OPTIONAL_PLACE_UNRESOLVED')
            except Exception:
                pass
    return descriptor(row, actor.role == 'organizer', codes)


def _touch(row, timestamp, **changes):
    for key, value in changes.items():
        setattr(row, key, value)
    row.version += 1
    row.updated_at = timestamp


def _finish(row, timestamp, state, reason=None):
    _touch(row, timestamp, state=state, reason=reason, finished_at=timestamp, owner=None, lease_until=None)


def start(db, trip_id, actor_id, key, retry_of=None):
    if not key or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', key):
        raise PublicationError('IDEMPOTENCY_KEY_REQUIRED', 428)
    actor = _lock_trip_actor(db, trip_id, actor_id, True)
    operation = 'retry:' + retry_of if retry_of else 'start'
    alias = db.scalar(select(Key).where(Key.trip_id == trip_id, Key.actor_id == actor_id, Key.key == key))
    if alias:
        row = _run(db, trip_id, alias.run_id)
        if alias.operation != operation:
            raise PublicationError('IDEMPOTENCY_CONFLICT')
        return project(db, row, actor)
    if retry_of:
        previous = _run(db, trip_id, retry_of)
        if previous.attempt_number >= MAX_ATTEMPTS:
            raise PublicationError('RETRY_LIMIT_REACHED')
        if previous.state not in ('blocked', 'cancelled', 'failed', 'interrupted', 'timed_out'):
            raise PublicationError('RETRY_NOT_AVAILABLE')
    active = db.scalar(select(Run).where(Run.trip_id == trip_id, Run.state.in_(ACTIVE)).with_for_update())
    if active:
        timestamp = now(db)
        if not _expire(active, timestamp):
            db.add(Key(trip_id=trip_id, actor_id=actor_id, key=key, operation=operation, run_id=active.id))
            return project(db, active, actor)
    latest = db.scalar(select(Run).where(Run.trip_id == trip_id).order_by(Run.created_at.desc(), Run.id.desc()).limit(1))
    if latest and latest.state in TERMINAL and not retry_of and latest.state != 'succeeded':
        raise PublicationError('RETRY_REQUIRED')
    if retry_of and latest and latest.id != retry_of:
        raise PublicationError('RETRY_NOT_AVAILABLE')
    snapshot = read_snapshot(db, trip_id, actor_id, key)
    if isinstance(snapshot, dict):
        raise PublicationError('IDEMPOTENCY_CONFLICT')
    # Serialize admissions across processes, including the capacity check.
    db.execute(text('SELECT pg_advisory_xact_lock(73104001)'))
    if db.scalar(select(func.count()).select_from(Run).where(Run.state == 'queued')) >= QUEUE_LIMIT:
        raise PublicationError('QUEUE_FULL', 503)
    timestamp = now(db)
    row = Run(id=new_id(), trip_id=trip_id, actor_id=actor_id, retry_of_id=retry_of, attempt_number=previous.attempt_number + 1 if retry_of else 1, runtime='next',
        fingerprint=snapshot.fingerprint, plan_id=snapshot.plan_id, facts_revision=snapshot.facts_revision,
        state='queued', phase='preparing', version=1, fence=0, cancel_requested=False,
        queue_deadline=timestamp + timedelta(seconds=QUEUE_SECONDS), created_at=timestamp, updated_at=timestamp)
    db.add(row)
    db.flush()
    db.add(Key(trip_id=trip_id, actor_id=actor_id, key=key, operation=operation, run_id=row.id))
    return project(db, row, actor)


def status(db, trip_id, actor_id, run_id=None):
    actor = _lock_trip_actor(db, trip_id, actor_id)
    row = _run(db, trip_id, run_id, True)
    _expire(row, now(db))
    return project(db, row, actor)


def cancel(db, trip_id, actor_id, run_id):
    actor = _lock_trip_actor(db, trip_id, actor_id, True)
    row = _run(db, trip_id, run_id, True)
    timestamp = now(db)
    if row.state == 'queued':
        _finish(row, timestamp, 'cancelled', 'CANCELLED')
        row.cancel_requested = True
    elif row.state in ('running', 'publishing') and not row.cancel_requested:
        _touch(row, timestamp, cancel_requested=True)
    return project(db, row, actor)


def _expire(row, timestamp):
    if row.state == 'queued' and row.queue_deadline <= timestamp:
        _finish(row, timestamp, 'timed_out', 'QUEUE_EXPIRED')
    elif row.state in ('running', 'publishing') and (
            (row.execution_deadline and row.execution_deadline <= timestamp) or
            (row.lease_until and row.lease_until <= timestamp)):
        if row.cancel_requested:
            _finish(row, timestamp, 'cancelled', 'CANCELLED')
        elif row.execution_deadline and row.execution_deadline <= timestamp:
            _finish(row, timestamp, 'timed_out', 'EXECUTION_TIMEOUT')
        else:
            _finish(row, timestamp, 'interrupted', 'LEASE_EXPIRED')
    else:
        return False
    return True


def recover(db, timestamp=None):
    timestamp = timestamp or now(db)
    expired = list(db.scalars(select(Run).where(
        ((Run.state == 'queued') & (Run.queue_deadline <= timestamp)) |
        (Run.state.in_(('running', 'publishing')) & (
            (Run.lease_until <= timestamp) | (Run.execution_deadline <= timestamp))))
        .order_by(Run.id).with_for_update(skip_locked=True)))
    for row in expired:
        _expire(row, timestamp)
    return len(expired)


def claim(db, owner):
    # The advisory lock serializes global capacity and expiry across instances.
    db.execute(text('SELECT pg_advisory_xact_lock(73104001)'))
    timestamp = now(db)
    recover(db, timestamp)
    count = db.scalar(select(func.count()).select_from(Run).where(
        Run.state.in_(('running', 'publishing')), Run.lease_until > timestamp))
    if count >= GLOBAL_LIMIT:
        return None
    row = db.scalar(select(Run).where(Run.state == 'queued', Run.queue_deadline > timestamp)
        .order_by(Run.created_at, Run.id).limit(1).with_for_update(skip_locked=True))
    if not row:
        return None
    row.metrics = {'queue_wait_ms': max(0, int((timestamp - row.created_at).total_seconds() * 1000))}
    _touch(row, timestamp, state='running', owner=owner, fence=row.fence + 1,
        lease_until=timestamp + timedelta(seconds=LEASE_SECONDS),
        execution_deadline=timestamp + timedelta(seconds=EXECUTION_SECONDS))
    return row.id, row.trip_id, row.actor_id, row.fence, row.execution_deadline


def guard(db, trip_id, run_id, owner, fence):
    row = _run(db, trip_id, run_id, True)
    timestamp = now(db)
    if (row.state not in ('running', 'publishing') or row.owner != owner or row.fence != fence
            or not row.lease_until or row.lease_until <= timestamp
            or not row.execution_deadline or row.execution_deadline <= timestamp or row.cancel_requested):
        raise PublicationError('RUN_FENCE_REJECTED')
    return row, timestamp


def heartbeat(db, trip_id, run_id, owner, fence, phase=None, metrics=None):
    row, timestamp = guard(db, trip_id, run_id, owner, fence)
    row.lease_until = min(timestamp + timedelta(seconds=LEASE_SECONDS), row.execution_deadline)
    if metrics:
        row.metrics = {**(row.metrics or {}), **metrics}
    if row.state == 'running' and phase in PHASES and row.phase != phase:
        if phase != 'preparing' and 'first_progress_ms' not in (row.metrics or {}):
            row.metrics = {**(row.metrics or {}), 'first_progress_ms': max(0, int((timestamp - row.created_at).total_seconds() * 1000))}
        _touch(row, timestamp, phase=phase)
    return True


def begin_publication(db, trip_id, run_id, owner, fence):
    row, timestamp = guard(db, trip_id, run_id, owner, fence)
    _touch(row, timestamp, state='publishing', phase='finalizing')


def complete(db, trip_id, run_id, owner, fence, payload, metrics=None):
    row, timestamp = guard(db, trip_id, run_id, owner, fence)
    row.metrics = {**(row.metrics or {}), **(metrics or {})}
    row.published_plan_id = payload['plan_id']
    row.disclosures = [c for c in payload.get('disclosure_codes', []) if c in SAFE_DISCLOSURES]
    _finish(row, timestamp, 'succeeded')


def terminate(db, trip_id, run_id, owner, fence, state, reason, disclosures=(), metrics=None):
    row = _run(db, trip_id, run_id, True)
    timestamp = now(db)
    if row.state not in ('running', 'publishing') or row.owner != owner or row.fence != fence:
        return
    # Only the matching active worker can write a checkpoint or terminal
    # measurements. A recovery/cancelled terminal row remains immutable.
    if metrics:
        row.metrics = {**(row.metrics or {}), **metrics}
    if row.cancel_requested:
        _finish(row, timestamp, 'cancelled', 'CANCELLED')
    elif row.execution_deadline and row.execution_deadline <= timestamp:
        _finish(row, timestamp, 'timed_out', 'EXECUTION_TIMEOUT')
    elif row.lease_until and row.lease_until <= timestamp:
        _finish(row, timestamp, 'interrupted', 'LEASE_EXPIRED')
    else:
        row.disclosures = [c for c in disclosures if c in SAFE_DISCLOSURES]
        _finish(row, timestamp, state, reason)


def prevent_legacy(db, trip_id):
    # Caller already holds the Trip lock, shared with start and publication.
    row = db.scalar(select(Run).where(Run.trip_id == trip_id, Run.state.in_(ACTIVE)).with_for_update())
    if row and not _expire(row, now(db)):
        raise PublicationError('GENERATION_ACTIVE')


def prune(db):
    # Keep request aliases for the entire retention window. Delete only terminal runs.
    cutoff = now(db) - timedelta(days=RETENTION_DAYS)
    ids = list(db.scalars(select(Run.id).where(Run.state.in_(TERMINAL), Run.finished_at < cutoff)
                          .order_by(Run.finished_at).limit(100).with_for_update(skip_locked=True)))
    return db.execute(delete(Run).where(Run.id.in_(ids))).rowcount if ids else 0
