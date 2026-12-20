"""PostgreSQL publication races and persisted evidence regression cases."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from threading import Barrier, Event
from types import SimpleNamespace

import pytest
from sqlalchemy import select, func

from app.api import main as api
from app.db.models import PlanItem, TimeCard, TripMembership, MutationIdempotency
from app.domain.plans import initial_publication as publication, planner_integration as integration
from app.domain.plans import generator
from app.domain.plans.published_evidence import (activity_evidence, current_opening_status,
    current_route, published_cost_bounds, route_record, cost_identity)
from app.agents.planner_agent.contracts import OpeningHoursStatus, PlannedLeg, RouteEvidence, TransportMode
from app.agents.planner_agent.effective_facts import resolve_effective_activity_facts
from app.agents.planner_agent.validator import effective_route_buffer
from tests.test_planner_pa04b_integration import product, post_blocking_generation
from tests.test_plan_generation import _default_planner_places
from tests.test_planner_pa03d_repair import setup_case
from app.domain.trips.final_validation import validate_current_plan
from app.db.models import Plan, Trip, Preference
from langchain_core.messages import AIMessage
from app.agents.planner_agent.capabilities import SqlAlchemyTripFactsReader, InMemoryPlaceEvidenceReader
from tests.test_planner_agent_pa01 import ScriptedChatModel


@pytest.mark.parametrize('runtimes', [('legacy', 'legacy'), ('legacy', 'next'), ('next', 'next')])
def test_competing_initial_generations(product, monkeypatch, runtimes):
    factory, _, _, trip, _ = product
    monkeypatch.setattr(generator.place_service, 'places_for_planner', lambda *_: _default_planner_places())
    gate = Barrier(2)

    def run(runtime, key):
        gate.wait(timeout=20)
        try:
            if runtime == 'legacy':
                with factory.begin() as db:
                    return publication.generate_legacy(db, trip['id'], trip['membership_id'], key,
                                                       api._generator_result_out)
            return integration.generate_next(factory, trip['id'], trip['membership_id'], key)
        except publication.PublicationError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(run, runtime, f'closeout-key-{i}') for i, runtime in enumerate(runtimes)]
        outcomes = [f.result(timeout=90) for f in futures]
    assert sum(isinstance(x, dict) and x['status'] == 'active' for x in outcomes) == 1
    # The detached runtime can also observe the winning publication during
    # execution and stop before reaching the commit fence.
    losers = [x for x in outcomes if x != next(y for y in outcomes if isinstance(y, dict) and y['status'] == 'active')]
    assert len(losers) == 1
    assert losers[0] in ('WORKSPACE_EXISTS', 'STALE_CANDIDATE') or (
        isinstance(losers[0], dict) and losers[0]['status'] == 'blocked')
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) > 0
        assert db.scalar(select(func.count()).select_from(MutationIdempotency).where(
            MutationIdempotency.trip_id == trip['id'])) == 1


def test_legacy_rechecks_authorization_after_waiting_for_trip_lock(product):
    factory, _, _, trip, _ = product
    started = Event()
    def run():
        started.set()
        try:
            with factory.begin() as db:
                publication.generate_legacy(db, trip['id'], trip['membership_id'], None, api._generator_result_out)
        except publication.PublicationError as exc:
            return exc.code
    with ThreadPoolExecutor(max_workers=1) as pool:
        with factory.begin() as db:
            publication._lock_facts(db, trip['id'], trip['membership_id'])
            future = pool.submit(run)
            assert started.wait(10)
            db.get(TripMembership, trip['membership_id']).role = 'participant'
        assert future.result(timeout=20) == 'ORGANIZER_REQUIRED'


def test_legacy_success_replay_and_other_key_rejected(product, monkeypatch):
    factory, _, _, trip, _ = product
    monkeypatch.setattr(generator.place_service, 'places_for_planner', lambda *_: _default_planner_places())
    def run(key):
        with factory.begin() as db:
            return publication.generate_legacy(db, trip['id'], trip['membership_id'], key, api._generator_result_out)
    first = run('closeout-replay-1')
    assert first['status'] == 'active'
    assert run('closeout-replay-1') == first
    with pytest.raises(publication.PublicationError, match='WORKSPACE_EXISTS'):
        run('closeout-replay-2')


def test_hours_and_bounds_revalidate_current_schedule():
    _, problem, _, _, _, _, _ = setup_case('valid')
    place = problem.places['a']
    day = date(2027, 3, 1)
    facts = resolve_effective_activity_facts(place=place, day_date=day, trip_currency='USD')
    facts = replace(facts, opening_hours_schedule='Mo-Su 10:00-11:00', opening_hours_verified=True)
    row = PlanItem(id='a', day_date=day, start_hour=10, duration_min=60, title=place.name,
                  place=place.address, lat=place.latitude, lng=place.longitude)
    activity_evidence(row, None, place, facts)
    assert current_opening_status(row, 10) is OpeningHoursStatus.OPEN
    old = dict(row.planning_evidence)
    row.planning_evidence = {k: v for k, v in old.items() if k != 'opening_hours'}
    assert current_opening_status(row, 10) is OpeningHoursStatus.UNKNOWN
    row.planning_evidence = old
    assert current_opening_status(row, 10.5) is OpeningHoursStatus.CLOSED
    row.day_date = day + timedelta(days=1)
    assert current_opening_status(row, 10) is OpeningHoursStatus.UNKNOWN
    row.day_date = day
    row.duration_min = 90
    assert current_opening_status(row, 10) is OpeningHoursStatus.CLOSED


def test_range_bounds_and_effective_route_buffer():
    _, problem, _, _, _, _, _ = setup_case('valid')
    place = problem.places['a']
    day = date(2027, 3, 1)
    facts = resolve_effective_activity_facts(place=place, day_date=day, trip_currency='USD')
    row = PlanItem(id='a', day_date=day, start_hour=10, duration_min=60, title=place.name,
                   place=place.address, lat=place.latitude, lng=place.longitude)
    activity_evidence(row, None, place, facts)
    evidence = dict(row.planning_evidence)
    evidence['cost'] = {**evidence['cost'], 'kind': 'range', 'lower': 10, 'upper': 30,
                        'lower_reliable': True, 'upper_reliable': True}
    row.planning_evidence = evidence
    projection = SimpleNamespace(activities=[SimpleNamespace(activity_card_id='a', time_value=10)])
    assert published_cost_bounds([row], projection, 'USD') == (10, 30, None)
    assert published_cost_bounds([row], projection, 'EUR') == (None, None, None)
    data = dict(row.planning_evidence)
    data['cost'] = {**data['cost'], 'currency': None, 'lower': 0, 'upper': 0}
    row.planning_evidence = data
    assert published_cost_bounds([row], projection, 'USD') == (None, None, None)
    leg = PlannedLeg('a', 'a', TransportMode.WALK)
    route = RouteEvidence('r', 'a', 'a', row.lat, row.lng, row.lat, row.lng, 'a-a', TransportMode.WALK,
                          100, 300, 'fixture', '2027-03-01T11:00:00')
    assert effective_route_buffer(leg, {'walk': 15}) == 15
    other = PlanItem(id='b', day_date=day, start_hour=12, duration_min=60, title=place.name,
                     place=place.address, lat=place.latitude, lng=place.longitude)
    activity_evidence(other, None, place, facts)
    other.incoming_route = route_record(row, other, 10, 12, leg, route, 1, {'walk': 15})
    assert other.incoming_route['buffer_min'] == 15
    assert current_route(row, other, 10, 12)
    assert current_route(row, other, 10, 12.5) is None


def test_runtime_multi_activity_route_and_workspace_edit(product, monkeypatch):
    factory, client, headers, trip, _ = product
    _, problem, draft, _, _, _, _ = setup_case('valid')
    a = problem.places['a']
    b = replace(a, place_id='b', name='Second venue', latitude=a.latitude + .001)
    day = draft.days[0]
    start = day.activities[0].start_hour
    class FrozenRoute:
        provider_name = 'frozen-route'
        async def aget_route(self, **kw):
            return RouteEvidence('route-frozen', kw['origin_place_id'], kw['destination_place_id'],
                kw['origin_lat'], kw['origin_lon'], kw['destination_lat'], kw['destination_lon'],
                'a-b', kw['mode'], 300, 300, self.provider_name, '2027-01-01T00:00:00',
                walking_distance_m=300)
    calls = [
        ('search_places', {}),
        ('get_route', {'origin_place_id': 'a', 'destination_place_id': 'b', 'mode': 'walk'}),
        ('update_draft_itinerary', {'days': [{'day_index': 1, 'day_date': day.day_date.isoformat(),
            'activities': [{'place_id': 'a', 'start_hour': start, 'duration_min': 60},
                           {'place_id': 'b', 'start_hour': start + 2, 'duration_min': 60}],
            'planned_legs': [{'origin_place_id': 'a', 'destination_place_id': 'b', 'mode': 'walk',
                              'route_evidence_id': 'route-frozen', 'buffer_min': 15}]}]}),
        ('validate_draft_itinerary', {}), ('submit_planner_outcome', {'status': 'completed', 'summary': 'Ready'})]
    def compose(_):
        model = ScriptedChatModel(responses=[AIMessage(content='', tool_calls=[{'id': str(i), 'name': n,
            'args': args}]) for i, (n, args) in enumerate(calls)] + [AIMessage(content='Done')])
        return dict(model=model, trip_reader=SqlAlchemyTripFactsReader(factory),
            place_reader=InMemoryPlaceEvidenceReader({'Test City': (a, b)}), routing_provider=FrozenRoute())
    monkeypatch.setattr(integration, 'compose_next', compose)
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
                           headers={**headers, 'Idempotency-Key': 'multi-route-001'})
    assert response.status_code == 200 and response.json()['status'] == 'active', response.text
    workspace = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers)
    assert workspace.status_code == 200
    with factory() as db:
        items = list(db.scalars(select(PlanItem).where(PlanItem.plan_id == trip['plan_id']).order_by(PlanItem.position_key)))
        times = list(db.scalars(select(TimeCard).where(TimeCard.plan_id == trip['plan_id']).order_by(TimeCard.position_key)))
        assert len(items) == len(times) == 2
        assert items[1].incoming_route['origin_id'] == items[0].id
        assert items[1].incoming_route['destination_id'] == items[1].id
        assert items[1].incoming_route['buffer_min'] == 15
        lower, upper, _ = published_cost_bounds(items, SimpleNamespace(activities=[
            SimpleNamespace(activity_card_id=i.id, time_value=t.time_value) for i, t in zip(items, times)]), 'USD')
        assert lower == upper == 20
        time_id, version = times[0].id, times[0].card_version
    # Ground transport participates in the same interval decision as activity costs.
    with factory.begin() as db:
        row = db.scalar(select(PlanItem).where(PlanItem.id == items[1].id))
        route = dict(row.incoming_route)
        route['cost'] = {'kind': 'range', 'lower': 70, 'upper': 90, 'currency': 'USD',
                         'lower_reliable': True, 'upper_reliable': True}
        row.incoming_route = route
    with factory() as db:
        report = validate_current_plan(db, db.get(Trip, trip['id']), db.get(Plan, trip['plan_id']))
        assert 'trip_total_unknown' in {x['code'] for x in report['blocking_issues']}
    edit = client.post(f"/api/plans/{trip['plan_id']}/card-operations",
        headers={**headers, 'Idempotency-Key': 'multi-edit-001'}, json={'operations': [{
            'action': 'update_time_card', 'card_id': time_id, 'expected_version': version,
            'patch': {'time_value': start + .25}}]})
    assert edit.status_code == 200, edit.text
    with factory() as db:
        report = validate_current_plan(db, db.get(Trip, trip['id']), db.get(Plan, trip['plan_id']))
        assert 'route_evidence_unavailable' in {x['code'] for x in report['blocking_issues']}


def test_single_activity_closed_after_workspace_edit_blocks_approval(product, monkeypatch):
    factory, client, headers, trip, composition = product
    _, problem, draft, _, _, _, _ = setup_case('valid')
    start = draft.days[0].activities[0].start_hour
    def narrow(factory):
        args = composition(factory)
        reader = args['place_reader']
        reader._by_dest['test city'] = tuple(replace(p, opening_hours_text=None, opens_hour=start,
            closes_hour=start + 1) for p in reader._by_dest['test city'])
        return args
    monkeypatch.setattr(integration, 'compose_next', narrow)
    result = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
                         headers={**headers, 'Idempotency-Key': 'narrow-hours-001'})
    assert result.json()['status'] == 'active', result.text
    with factory() as db:
        time = db.scalar(select(TimeCard).where(TimeCard.plan_id == trip['plan_id']))
        time_id, version = time.id, time.card_version
        assert validate_current_plan(db, db.get(Trip, trip['id']), db.get(Plan, trip['plan_id']))['validation_status'] == 'passed'
    edit = client.post(f"/api/plans/{trip['plan_id']}/card-operations",
        headers={**headers, 'Idempotency-Key': 'closed-hours-edit-001'}, json={'operations': [{
            'action': 'update_time_card', 'card_id': time_id, 'expected_version': version,
            'patch': {'time_value': start + .5}}]})
    assert edit.status_code == 200, edit.text
    with factory() as db:
        plan = db.get(Plan, trip['plan_id'])
        report = validate_current_plan(db, db.get(Trip, trip['id']), plan)
        assert 'place_closed' in {x['code'] for x in report['blocking_issues']}
        revision = plan.itinerary_revision
    approval = client.post(f"/api/trips/{trip['id']}/final-plan/approve", headers=headers,
        json={'plan_id': trip['plan_id'], 'itinerary_revision': revision})
    assert approval.status_code == 409
    assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=headers).status_code == 409


@pytest.mark.parametrize('lower,upper,currency,expected', [
    (10, 30, 'USD', None), (90, 120, 'USD', 'trip_total_unknown'),
    (110, 130, 'USD', 'required_budget_exceeded'), (10, 30, 'EUR', 'trip_total_unknown'),
    (None, None, 'USD', 'trip_total_unknown'),
])
def test_persisted_range_budget_decisions(product, lower, upper, currency, expected):
    factory, client, headers, trip, _ = product
    result = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
                         headers={**headers, 'Idempotency-Key': 'range-budget-001'})
    assert result.json()['status'] == 'active', result.text
    with factory.begin() as db:
        item = db.scalar(select(PlanItem).where(PlanItem.plan_id == trip['plan_id']))
        data = dict(item.planning_evidence)
        item.price_per_person = None
        db.flush()
        data['cost_binding'] = cost_identity(item, item.start_hour)
        data['cost'] = {**data['cost'], 'kind': 'range' if lower is not None else 'unknown',
                        'lower': lower, 'upper': upper, 'currency': currency,
                        'lower_reliable': lower is not None, 'upper_reliable': upper is not None}
        item.planning_evidence = data
    with factory() as db:
        report = validate_current_plan(db, db.get(Trip, trip['id']), db.get(Plan, trip['plan_id']))
        codes = {x['code'] for x in report['blocking_issues']}
        assert ('required_budget_exceeded' in codes) == (expected == 'required_budget_exceeded')
        assert ('trip_total_unknown' in codes) == (expected == 'trip_total_unknown')


@pytest.mark.parametrize('visibility', ['everyone', 'planning_only'])
def test_unknown_budget_disclosure_uses_authorized_internal_diagnostics(product, monkeypatch, visibility):
    factory, client, headers, trip, composition = product
    with factory.begin() as db:
        pref = db.scalar(select(Preference).where(Preference.trip_membership_id == trip['membership_id']))
        pref.budget_visibility = visibility
    def unknown(factory):
        args = composition(factory)
        reader = args['place_reader']
        reader._by_dest['test city'] = tuple(replace(p, price_per_person=None) for p in reader._by_dest['test city'])
        return args
    monkeypatch.setattr(integration, 'compose_next', unknown)
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
                           headers={**headers, 'Idempotency-Key': 'disclosure-test-001'})
    assert response.json()['status'] == 'active'
    assert response.json()['blocked_reason'] is None
    codes = response.json()['disclosure_codes']
    assert ('REQUIRED_BUDGET_UNVERIFIED' in codes) == (visibility == 'everyone')
    assert '100' not in response.text


def test_unsubmitted_preferences_are_disclosed_on_success(product):
    from app.db.models import TripMembership
    factory, client, headers, trip, _ = product
    with factory.begin() as db:
        db.add(TripMembership(trip_id=trip['id'], guest_display_name='Guest', role='participant', status='joined'))
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
                           headers={**headers, 'Idempotency-Key': 'missing-preferences-001'})
    assert response.json()['status'] == 'active', response.text
    assert 'PREFERENCES_INCOMPLETE' in response.json()['disclosure_codes']
