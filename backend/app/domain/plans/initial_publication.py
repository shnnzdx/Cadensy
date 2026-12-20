"""Initial planning: short authorized read, detached execution, atomic publication."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import logging
import time
import re

from sqlalchemy import select

from ...agents.planner_agent.capabilities import SqlAlchemyTripFactsReader
from ...agents.planner_agent.completion import authorization_binding, brief_fingerprint
from ...agents.planner_agent.handoff import validate_candidate
from ...agents.planner_agent.workspace_eligibility import workspace_eligibility
from ...agents.planner_agent.effective_facts import resolve_effective_activity_facts
from ...db.models import (Trip, TripMembership, Preference, MemberConstraint, MemberConstraintPrivate,
    Plan, PlanItem, TimeCard, PlanChange, FinalPlanApproval, MutationIdempotency, new_id)
from ..membership_policy import is_current_participant
from ..analytics.activation import record_first_plan_change
from .current_plan import current_plan_for_trip
from .workspace_cards import initialize_workspace_cards, project_workspace
from .published_evidence import activity_evidence, route_record, published_costs
from . import generator


log = logging.getLogger(__name__)


class PublicationError(Exception):
    def __init__(self, code, status=409):
        self.code, self.status = code, status
        super().__init__(code)


@dataclass(frozen=True)
class PlanningSnapshot:
    trip_id: str
    actor_id: str
    brief: object
    facts_revision: int
    plan_id: str | None
    fingerprint: str


def preferences_incomplete(brief):
    # Submission completeness is a current group status visible to the organizer.
    return (any(f in ('member_preferences', 'member_preferences_incomplete') for f in brief.unknown_facts)
            or any(not p.submitted for p in brief.member_preferences))


def initial_workspace_exists(db, trip, plans):
    # Shared history check for admission and the advisory workspace projection.
    if trip.final_plan_approved_at or db.scalar(select(FinalPlanApproval.id).where(
            FinalPlanApproval.trip_id == trip.id).limit(1)):
        return True
    for plan in plans:
        if (plan.workspace_cards_initialized or plan.needs_refresh or plan.planning_publication
                or plan.status not in ('active', 'blocked')):
            return True
        for model in (PlanItem, TimeCard, PlanChange):
            if db.scalar(select(model.id).where(model.plan_id == plan.id).limit(1)):
                return True
    return False


def initial_planning_available(db, trip):
    plans = db.scalars(select(Plan).where(Plan.trip_id == trip.id)).all()
    return trip.status in ('planning', 'upcoming') and not initial_workspace_exists(db, trip, plans)


def _lock_facts(db, trip_id, actor_id):
    trip = db.scalar(select(Trip).where(Trip.id == trip_id).with_for_update()
                     .execution_options(populate_existing=True))
    if not trip:
        raise PublicationError('TRIP_NOT_FOUND', 404)
    # Lock existing rows as well as the parent. Foreign-key inserts take key-share
    # locks on their parents. Match the Trip -> Membership -> Plan lock order.
    members = list(db.scalars(select(TripMembership).where(TripMembership.trip_id == trip_id)
        .order_by(TripMembership.id).with_for_update().execution_options(populate_existing=True)))
    actor = next((m for m in members if m.id == actor_id), None)
    if not actor or not is_current_participant(actor) or actor.role != 'organizer':
        raise PublicationError('ORGANIZER_REQUIRED', 403)
    ids = [m.id for m in members]
    prefs = list(db.scalars(select(Preference).where(Preference.trip_membership_id.in_(ids))
        .order_by(Preference.trip_membership_id).with_for_update().execution_options(populate_existing=True)))
    if actor.status != 'preferences_submitted' or not any(
            p.trip_membership_id == actor_id and p.submitted_at is not None for p in prefs):
        raise PublicationError('PREFERENCES_REQUIRED', 422)
    constraints = list(db.scalars(select(MemberConstraint).where(MemberConstraint.trip_membership_id.in_(ids))
        .order_by(MemberConstraint.id).with_for_update().execution_options(populate_existing=True)))
    if constraints:
        list(db.scalars(select(MemberConstraintPrivate).where(MemberConstraintPrivate.constraint_id.in_(
            [c.id for c in constraints])).order_by(MemberConstraintPrivate.constraint_id).with_for_update()
            .execution_options(populate_existing=True)))
    plans = list(db.scalars(select(Plan).where(Plan.trip_id == trip_id).order_by(Plan.id)
        .with_for_update().execution_options(populate_existing=True)))
    if initial_workspace_exists(db, trip, plans):
        raise PublicationError('WORKSPACE_EXISTS')
    if trip.status not in ('planning', 'upcoming'):
        raise PublicationError('TRIP_NOT_ELIGIBLE')
    return trip, current_plan_for_trip(db, trip_id)


def _replay(db, trip_id, actor_id, key):
    row = db.scalar(select(MutationIdempotency).where(MutationIdempotency.trip_id == trip_id,
        MutationIdempotency.actor_membership_id == actor_id, MutationIdempotency.idempotency_key == key))
    if row is None:
        return None
    fingerprint = _request_fingerprint(trip_id)
    if row.operation_code != 'plan.initial.generate' or row.request_hmac != fingerprint:
        raise PublicationError('IDEMPOTENCY_CONFLICT')
    return dict(row.outcome_json)


def _request_fingerprint(trip_id):
    return sha256(('plan.initial.generate:v1:' + trip_id).encode()).hexdigest()


def read_snapshot(db, trip_id, actor_id, key):
    if not key or not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', key):
        raise PublicationError('IDEMPOTENCY_KEY_REQUIRED', 428)
    # Authorization is checked even on replay. Workspace eligibility is checked
    # after replay so a lost response can be recovered.
    trip = db.scalar(select(Trip).where(Trip.id == trip_id).with_for_update()
                     .execution_options(populate_existing=True))
    if not trip:
        raise PublicationError('TRIP_NOT_FOUND', 404)
    actor = db.scalar(select(TripMembership).where(TripMembership.id == actor_id)
                      .with_for_update().execution_options(populate_existing=True))
    if not actor or actor.trip_id != trip_id or actor.role != 'organizer' or not is_current_participant(actor):
        raise PublicationError('ORGANIZER_REQUIRED', 403)
    replay = _replay(db, trip_id, actor_id, key)
    if replay is not None:
        return replay
    trip, plan = _lock_facts(db, trip_id, actor_id)
    brief = SqlAlchemyTripFactsReader(None).read_in_session(db, trip_id=trip_id, actor_membership_id=actor_id)
    if not brief.planned_dates:
        raise PublicationError('TRIP_DATES_REQUIRED', 422)
    return PlanningSnapshot(trip_id, actor_id, brief, trip.planning_facts_revision,
                            plan.id if plan else None, brief_fingerprint(brief))


def publish(db, snapshot, candidate, key, cancel_event=None, disclosures=(), run_guard=None,
            eligibility_observer=None):
    if cancel_event is not None and cancel_event.is_set():
        raise PublicationError('CANCELLED')
    # Replay before eligibility checks. All publication writers serialize on Trip.
    trip = db.scalar(select(Trip).where(Trip.id == snapshot.trip_id).with_for_update()
                     .execution_options(populate_existing=True))
    if not trip:
        raise PublicationError('TRIP_NOT_FOUND', 404)
    actor = db.scalar(select(TripMembership).where(TripMembership.id == snapshot.actor_id)
                      .with_for_update().execution_options(populate_existing=True))
    if not actor or actor.trip_id != trip.id or actor.role != 'organizer' or not is_current_participant(actor):
        raise PublicationError('ORGANIZER_REQUIRED', 403)
    replay = _replay(db, trip.id, actor.id, key)
    if replay is not None:
        return replay
    trip, plan = _lock_facts(db, trip.id, actor.id)
    if run_guard is not None:
        run_guard(db)
    current = SqlAlchemyTripFactsReader(None).read_in_session(db, trip_id=trip.id, actor_membership_id=actor.id)
    r = candidate.result
    if (trip.planning_facts_revision != snapshot.facts_revision or (plan.id if plan else None) != snapshot.plan_id
            or brief_fingerprint(current) != snapshot.fingerprint or r.source_trip_id != trip.id
            or r.source_input_fingerprint != snapshot.fingerprint
            or r.source_authorization_binding != authorization_binding(trip.id, actor.id, snapshot.brief)
            or r.source_plan_revision != current.authoritative_plan.revision
            or r.source_itinerary_revision != current.authoritative_plan.itinerary_revision):
        raise PublicationError('STALE_CANDIDATE')
    acceptance_start = time.perf_counter()
    eligibility = workspace_eligibility(candidate, current, strict_validator=validate_candidate)
    if eligibility_observer is not None:
        eligibility_observer(eligibility)
    if not eligibility.eligible:
        raise PublicationError('CANDIDATE_REJECTED', 422)
    log.info('initial_planning acceptance_ms=%.1f', (time.perf_counter() - acceptance_start) * 1000)
    if cancel_event is not None and cancel_event.is_set():
        raise PublicationError('CANCELLED')
    if plan is None:
        plan = Plan(id=new_id(), trip_id=trip.id, status='active', currency=current.currency)
        db.add(plan)
        db.flush()
    plan.currency = current.currency
    plan.status, plan.blocked_reason, plan.needs_refresh = 'active', None, False
    plan.planning_publication = {'version': 2, 'candidate_fingerprint': r.validated_candidate_fingerprint,
        'participant_count': current.participant_count, 'planner_outcome': r.status.value,
        'admission': 'completed' if r.status.value == 'completed' else 'provisional',
        'review_categories': list(eligibility.review_codes),
        'required_budget': any(c.kind == 'budget_ceiling' for c in current.hard_constraints),
        'opening_hours_required': bool(r.draft_itinerary.optimization_required_validation or
                                       r.draft_itinerary.optimization_source_fingerprint),
        'required_hours_item_ids': []}
    items = []
    for day in r.draft_itinerary.days:
        day_items = []
        for activity in day.activities:
            place = candidate.places[activity.place_id]
            facts = resolve_effective_activity_facts(place=place, day_date=day.day_date,
                trip_currency=current.currency, participant_count=current.participant_count,
                evidence_store=candidate.evidence)
            cost = facts.cost
            exact = (cost.kind.value == 'exact' and cost.reliable_upper_bound and cost.reliable_lower_bound
                     and cost.currency == current.currency and cost.min_amount == cost.max_amount)
            row = PlanItem(id=new_id(), plan_id=plan.id, day_index=day.day_index, day_date=day.day_date,
                start_hour=activity.start_hour, duration_min=activity.duration_min, title=place.name,
                local_title=place.local_name, place=place.address or place.name,
                price_per_person=cost.max_amount if exact else None, tags=list(place.tags),
                dietary_tags=list(place.dietary_tags), is_meal=activity.is_meal, lat=place.latitude,
                lng=place.longitude, source='verified' if place.provenance.verified else 'not_verified',
                settledness='loose')
            activity_evidence(row, activity, place, facts,
                hours_required=plan.planning_publication['opening_hours_required'])
            if row.planning_evidence.get('opening_hours', {}).get('required'):
                plan.planning_publication['required_hours_item_ids'].append(row.id)
            db.add(row)
            day_items.append(row)
            items.append(row)
        if len(day.planned_legs) != max(0, len(day_items) - 1):
            raise PublicationError('ROUTE_EVIDENCE_REQUIRED', 422)
        for a, b, leg in zip(day_items, day_items[1:], day.planned_legs):
            if (leg.origin_place_id != a.planning_evidence['place_id'] or
                    leg.destination_place_id != b.planning_evidence['place_id']):
                raise PublicationError('ROUTE_EVIDENCE_REQUIRED', 422)
            b.incoming_route = route_record(a, b, a.start_hour, b.start_hour, leg,
                candidate.routes.get(leg.route_evidence_id), int(plan.itinerary_revision or 0))
            if not b.incoming_route or (a.start_hour + (a.duration_min or 0) / 60 +
                    (b.incoming_route['duration_sec'] / 60 + b.incoming_route['buffer_min']) / 60 > b.start_hour + 1e-6):
                raise PublicationError('ROUTE_EVIDENCE_REQUIRED', 422)
    # Keep a server-only link from the submitted required intent to its
    # independently resolved provider identity and the actual published card.
    from ...agents.planner_agent.preference_projection import (
        place_requirements, required_place_binding_key, required_place_item_identity)
    from ...agents.planner_agent.completion import requirement_place_ids
    from types import SimpleNamespace
    identity_binding = {}
    identity_state = SimpleNamespace(evidence_store=candidate.evidence,
        evidence_by_place_id=candidate.places, entity_matches=candidate.matches)
    for requirement in place_requirements(current):
        resolved_ids = requirement_place_ids(identity_state, requirement.subject,
                                              verified_identity_required=True)
        matches = [row for row in items if row.planning_evidence.get("place_id") in resolved_ids]
        if len(resolved_ids) != 1 or len(matches) != 1:
            raise PublicationError('CANDIDATE_REJECTED', 422)
        row = matches[0]
        identity_binding[required_place_binding_key(requirement.subject)] = {
            'place_id': row.planning_evidence['place_id'], 'item_id': row.id,
            'identity': required_place_item_identity(row)}
    if identity_binding:
        plan.planning_publication['required_place_bindings'] = identity_binding
    plan.planning_publication = dict(plan.planning_publication)
    db.flush()
    for row in items:
        db.add(PlanChange(plan_id=plan.id, plan_item_id=row.id, origin='ai_generate',
            patch=generator._item_patch(row), reason='Generated by Planner agent.'))
        record_first_plan_change(db, plan_id=plan.id, origin='ai_generate')
    initialize_workspace_cards(db, plan=plan, activities=items)
    db.flush()
    times = list(db.scalars(select(TimeCard).where(TimeCard.plan_id == plan.id)))
    projection = project_workspace(times, items, plan_id=plan.id)
    _, plan.estimated_total_per_person = published_costs(items, projection, current.currency)
    plan.revision = int(plan.revision or 0) + 1
    db.flush()
    db.refresh(plan)
    for row in items:
        if row.incoming_route:
            row.incoming_route = {**row.incoming_route, 'revision': int(plan.itinerary_revision or 0)}
    payload = {'plan_id': plan.id, 'status': 'active', 'days': generator._days_out(current.planned_dates, items),
        'blocked_reason': None, 'blocked_code': None, 'generated_by': 'next_generation_planner',
        'used_ai': True, 'planner_note': None,
        'disclosure_codes': list(dict.fromkeys((*r.input_disclosure_codes, *disclosures)))}
    record_publication(db, trip.id, actor.id, key, plan, payload)
    db.flush()
    if cancel_event is not None and cancel_event.is_set():
        raise PublicationError('CANCELLED')
    return payload


def record_publication(db, trip_id, actor_id, key, plan, payload):
    now = datetime.now(timezone.utc)
    db.add(MutationIdempotency(trip_id=trip_id, actor_membership_id=actor_id, idempotency_key=key,
        operation_code='plan.initial.generate', resource_kind='plan', resource_id=plan.id,
        fingerprint_version=1, request_hmac=_request_fingerprint(trip_id), hmac_key_version='generate-v1-sha256',
        outcome_contract_version=1, response_status=200, outcome_json=payload, aggregate_scope='plan',
        resulting_plan_revision=plan.revision, completed_at=now, expires_at=now+timedelta(days=1)))


def generate_legacy(db, trip_id, actor_id, key, render):
    """Legacy runs inside the shared publication transaction until its writes finish.

    The next runtime releases these locks during execution and rechecks at commit.
    Legacy has no detached candidate, so releasing them here would reopen the race.
    The caller owns commit or rollback.
    """
    if key is not None and not re.fullmatch(r'[A-Za-z0-9_-]{8,128}', key):
        raise PublicationError('IDEMPOTENCY_KEY_REQUIRED', 428)
    trip = db.scalar(select(Trip).where(Trip.id == trip_id).with_for_update()
                     .execution_options(populate_existing=True))
    if not trip:
        raise PublicationError('TRIP_NOT_FOUND', 404)
    actor = db.scalar(select(TripMembership).where(TripMembership.id == actor_id)
                      .with_for_update().execution_options(populate_existing=True))
    if not actor or actor.trip_id != trip_id or actor.role != 'organizer' or not is_current_participant(actor):
        raise PublicationError('ORGANIZER_REQUIRED', 403)
    replay = _replay(db, trip_id, actor_id, key) if key else None
    if replay is not None:
        return replay
    _lock_facts(db, trip_id, actor_id)
    from .generation_runs import prevent_legacy
    prevent_legacy(db, trip_id)
    result = generator.generate_plan(db, trip_id, actor)
    payload = render(result)
    if key and result.status == 'active':
        record_publication(db, trip_id, actor_id, key, result.plan, payload)
    db.flush()
    return payload
