"""Product integration with a real Planner runtime, scripted model and disposable PostgreSQL."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from sqlalchemy import select, func
from sqlalchemy.orm import sessionmaker

from app.api import main as api
from app.domain import auth
from app.domain.plans import planner_integration as integration, initial_publication as publication
from app.agents.planner_agent.capabilities import SqlAlchemyTripFactsReader, InMemoryPlaceEvidenceReader
from app.agents.planner_agent.contracts import PlannerRequest, PlannerOutcomeStatus
from app.agents.planner_agent.runtime import run_planner_agent_async
from app.db.models import Plan, PlanItem, TimeCard, PlanChange, MutationIdempotency, Trip, Preference, TripMembership
from tests._db_test_harness import snapshot_root_ids, purge_roots_created_since
from tests.test_planner_pa03d_repair import setup_case
from tests.test_planner_agent_pa01 import ScriptedChatModel


@pytest.fixture
def product(test_engine, monkeypatch):
    factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    with factory.begin() as db:
        before = snapshot_root_ids(db)
    monkeypatch.setattr(api, 'SessionLocal', factory)
    monkeypatch.setattr(integration, 'SessionLocal', factory, raising=False)
    monkeypatch.setenv('CADENSY_PLANNER_RUNTIME', 'next')
    monkeypatch.setenv('CADENSY_DISABLE_GENERATION_RUNNER', '1')
    def session_dependency():
        with factory() as db:
            yield db
    api.app.dependency_overrides[api.get_session] = session_dependency
    with factory.begin() as db:
        import uuid
        login = auth.register(db, name='Planner tester', email=f'{uuid.uuid4().hex}@example.test', password='test-password-123')
        token = login.token
    _, p, draft, _, _, _, _ = setup_case('valid')
    day, activity = draft.days[0], draft.days[0].activities[0]
    def composition(_factory):
        calls = [('search_places', {}), ('update_draft_itinerary', {'days': [{
            'day_index': 1, 'day_date': day.day_date.isoformat(), 'theme': '',
            'activities': [{'place_id': activity.place_id, 'start_hour': activity.start_hour,
                            'duration_min': activity.duration_min}]}]}),
            ('validate_draft_itinerary', {}), ('submit_planner_outcome', {'status': 'completed', 'summary': 'Ready'})]
        model = ScriptedChatModel(responses=[AIMessage(content='', tool_calls=[
            {'id': str(i), 'name': n, 'args': args}]) for i, (n, args) in enumerate(calls)] + [AIMessage(content='Done')])
        return dict(model=model, trip_reader=SqlAlchemyTripFactsReader(factory),
            place_reader=InMemoryPlaceEvidenceReader({'Test City': tuple(p.places.values())}))
    monkeypatch.setattr(integration, 'compose_next', composition)
    headers = {'Authorization': f'Bearer {token}'}
    try:
      with TestClient(api.app) as client:
        response = client.post('/api/trips', headers=headers, json={'name': 'Test', 'destination': 'Test City',
            'preferred_start_date': day.day_date.isoformat(), 'preferred_end_date': day.day_date.isoformat()})
        assert response.status_code == 200, response.text
        trip = response.json()
        headers['X-Trip-Id'] = trip['id']
        response = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=headers,
            json={'maximum_budget': 100, 'currency': 'USD', 'top_interests': ['culture'], 'hard_constraints_confirmation': 'none'})
        assert response.status_code == 200, response.text
        client._planner_factory = factory
        yield factory, client, headers, trip, composition
    finally:
        api.app.dependency_overrides.clear()
        with factory.begin() as db:
            purge_roots_created_since(db, before)


def post_blocking_generation(client, url, *, headers):
    """Exercise the retained synchronous Planner/publication boundary directly.

    The asynchronous public API is covered by the PA-04C lifecycle tests.
    """
    import httpx
    trip_id = url.split('/')[3]
    factory = client._planner_factory
    try:
        with factory() as db:
            actor_id = db.scalar(select(TripMembership.id).where(
                TripMembership.trip_id == trip_id, TripMembership.role == 'organizer'))
        payload = integration.generate_next(factory, trip_id, actor_id, headers.get('Idempotency-Key'))
        return httpx.Response(200, json=payload)
    except publication.PublicationError as exc:
        return httpx.Response(exc.status, json={'detail': {'code': exc.code}})


def test_blocking_runtime_publication_and_replay(product):
    factory, client, headers, trip, _ = product
    url = f"/api/trips/{trip['id']}/plans/generate"
    headers = {**headers, 'Idempotency-Key': 'generate-test-001'}
    first = post_blocking_generation(client, url, headers=headers)
    assert first.status_code == 200, first.text
    assert first.json()['status'] == 'active', first.text
    assert post_blocking_generation(client, url, headers=headers).json() == first.json()
    assert post_blocking_generation(client, url, headers={**headers, 'Idempotency-Key': 'generate-test-002'}).status_code == 409
    workspace = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers)
    assert workspace.status_code == 200, workspace.text
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) == 1
        assert db.scalar(select(func.count()).select_from(TimeCard).where(TimeCard.plan_id == trip['plan_id'])) == 1
        assert db.scalar(select(Plan,).where(Plan.id == trip['plan_id'])).planning_publication
        assert db.scalar(select(func.count()).select_from(MutationIdempotency).where(
            MutationIdempotency.trip_id == trip['id'])) == 1


def candidate_for(product):
    factory, _, _, trip, composition = product
    with factory.begin() as db:
        snapshot = publication.read_snapshot(db, trip['id'], trip['membership_id'], 'generate-test-001')
    captured = []
    result = asyncio.run(run_planner_agent_async(PlannerRequest(trip['id'], trip['membership_id'],
        'Plan the confirmed trip dates using the authorized trip preferences.'),
        **composition(factory), internal_candidate_sink=captured.append))
    assert result.status is PlannerOutcomeStatus.COMPLETED, result
    assert len(captured) == 1
    return snapshot, captured[0]


def test_enhanced_product_composition_installs_draft(product, monkeypatch):
    factory, client, headers, trip, composition = product
    def enhanced(f):
        args = composition(f)
        _, problem, _, _, _, _, _ = setup_case('valid')
        class LocalPlaces:
            provider_name = 'local'
            def search_places(self, **kwargs):
                return tuple(problem.places.values())
        args['geo_provider'] = LocalPlaces()
        args.update(integration.product_planner_options())
        args['model'] = ScriptedChatModel(responses=[
            AIMessage(content='', tool_calls=[{'id': 's', 'name': 'update_planning_skeleton',
                'args': {'days': [{'day': 1, 'activities': [
                    {'id': 'P01', 'purpose': 'Visit the museum'}]}]}}]),
            AIMessage(content='', tool_calls=[{'id': 'o', 'name': 'submit_planner_outcome',
                'args': {'status': 'incomplete', 'summary': 'Review the plan'}}]),
            AIMessage(content='Done')])
        return args
    monkeypatch.setattr(integration, 'compose_next', enhanced)
    from tests.test_pa04c_generation_lifecycle import enqueue, claim
    from app.jobs.planning_generation import execute_claim
    run = enqueue(product, 'enhanced-test-001')
    execute_claim(factory, claim(factory), 'worker-one', Event())
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
    assert status['state'] == 'succeeded', status
    workspace = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers).json()
    assert workspace['planning']['admission'] in ('completed', 'provisional')
    assert workspace['projection'][0]['evidence']['duration']['source'] == 'place_fact'
    validation = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=headers).json()
    assert validation['validation_status'] == 'passed' and not validation['approval_complete'], validation
    approved = client.post(f"/api/trips/{trip['id']}/final-plan/approve", headers=headers,
        json={'plan_id': validation['plan_id'], 'itinerary_revision': validation['itinerary_revision']})
    assert approved.status_code == 200, approved.text
    assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=headers).status_code == 200
    card = workspace['projection'][0]
    edit = client.post(f"/api/plans/{trip['plan_id']}/card-operations",
        headers={**headers, 'Idempotency-Key': 'edit-enhanced-duration'},
        json={'operations': [{'action': 'replace_activity_card', 'card_id': card['activity_card_id'],
            'expected_version': card['activity_card_version'], 'patch': {'duration_min': 90}}]})
    assert edit.status_code == 200, edit.text
    refreshed = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers).json()
    assert refreshed['projection'][0]['evidence']['duration']['source'] == 'unknown'
    current = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=headers).json()
    assert current['itinerary_revision'] > validation['itinerary_revision']
    assert not current['approval_complete']
    assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=headers).status_code == 409


def test_two_participants_generate_validate_approve_and_export(product, monkeypatch):
    from app.domain import auth
    from app.db.models import MemberConstraint, MemberConstraintPrivate, TimeCard
    from app.jobs.planning_generation import execute_claim
    from tests.test_pa04c_generation_lifecycle import enqueue, claim
    factory, client, headers, trip, composition = product
    with factory.begin() as db:
        login = auth.register(db, name="Second traveler", email="pa05h2-second@example.test",
                              password="test-password-123")
        token = login.token
    invite = client.post(f"/api/trips/{trip['id']}/invite", headers=headers)
    assert invite.status_code == 200, invite.text
    joined = client.post(f"/api/invites/{invite.json()['token']}/account-join",
                         headers={"Authorization": f"Bearer {token}"}, json={})
    assert joined.status_code == 200, joined.text
    member_id = joined.json()["membership_id"]
    member_headers = {"Authorization": f"Bearer {token}", "X-Trip-Id": trip["id"]}
    for h in (headers, member_headers):
        response = client.put(f"/api/trips/{trip['id']}/preferences/me", headers=h,
            json={"maximum_budget": 100, "currency": "USD", "top_interests": ["culture"],
                  "hard_constraints_confirmation": "none"})
        assert response.status_code == 200, response.text

    def enhanced(f):
        args = composition(f)
        _, problem, _, _, _, _, _ = setup_case("valid")
        class LocalPlaces:
            provider_name = "local"
            def search_places(self, **kwargs):
                return tuple(problem.places.values())
        args.update(integration.product_planner_options(), geo_provider=LocalPlaces())
        args["model"] = ScriptedChatModel(responses=[
            AIMessage(content="", tool_calls=[{"id": "s", "name": "update_planning_skeleton",
                "args": {"days": [{"day": 1, "activities": [{"id": "P01", "purpose": "Visit the museum"}]}]}}]),
            AIMessage(content="", tool_calls=[{"id": "o", "name": "submit_planner_outcome",
                "args": {"status": "incomplete", "summary": "Review the plan"}}]),
            AIMessage(content="Done")])
        return args
    monkeypatch.setattr(integration, "compose_next", enhanced)
    run = enqueue(product, "two-participant-run")
    execute_claim(factory, claim(factory), "worker-one", Event())
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
    assert status["state"] == "succeeded", status
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip["plan_id"])) == 1
        assert db.scalar(select(func.count()).select_from(TimeCard).where(TimeCard.plan_id == trip["plan_id"])) == 1
    revisions = []
    for h in (headers, member_headers):
        workspace = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=h)
        assert workspace.status_code == 200 and workspace.json()["planning"]
        validation = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=h).json()
        assert validation["validation_status"] == "passed" and validation["self_view"] == [], validation
        revisions.append(validation["itinerary_revision"])
    assert revisions[0] == revisions[1]
    for h in (headers, member_headers):
        approved = client.post(f"/api/trips/{trip['id']}/final-plan/approve", headers=h,
            json={"plan_id": trip["plan_id"], "itinerary_revision": revisions[0]})
        assert approved.status_code == 200, approved.text
    assert approved.json()["approval_complete"]
    for h in (headers, member_headers):
        assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=h).status_code == 200
    with factory.begin() as db:
        constraint = MemberConstraint(trip_membership_id=member_id, kind="budget_ceiling",
            importance="required", params={"max_total_per_person": 1.23})
        db.add(constraint)
        db.flush()
        db.add(MemberConstraintPrivate(constraint_id=constraint.id, original_text="PRIVATE_TEST_CANARY",
                                       visibility="planning_only"))
    shared = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=headers)
    own = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=member_headers)
    assert shared.json()["validation_status"] == "blocked"
    assert all(s not in shared.text for s in ("1.23", "PRIVATE_TEST_CANARY", member_id))
    assert own.json()["self_view"]
    assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=headers).status_code == 409


def test_malformed_stored_evidence_blocks_approval_and_export(product):
    factory, client, headers, trip, _ = product
    generated = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, "Idempotency-Key": "malformed-evidence-run"})
    assert generated.json()["status"] == "active", generated.text
    validation_url = f"/api/trips/{trip['id']}/final-plan/validate"
    initial = client.get(validation_url, headers=headers).json()
    assert initial["validation_status"] == "passed"
    approval = {"plan_id": trip["plan_id"], "itinerary_revision": initial["itinerary_revision"]}
    assert client.post(f"/api/trips/{trip['id']}/final-plan/approve", headers=headers, json=approval).status_code == 200
    with factory() as db:
        item = db.scalar(select(PlanItem).where(PlanItem.plan_id == trip["plan_id"]))
        item_id, original = item.id, item.planning_evidence
    for bad in (["invalid"], {**original, "cost": ["invalid"]},
                {**original, "opening_hours": ["invalid"]}):
        with factory.begin() as db:
            item = db.get(PlanItem, item_id)
            item.planning_evidence = bad
            plan = db.get(Plan, trip["plan_id"])
            plan.planning_publication = {**plan.planning_publication, "opening_hours_required": True}
        workspace = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers)
        assert workspace.status_code == 200
        if bad != {**original, "opening_hours": ["invalid"]}:
            assert workspace.json()["projection"][0]["evidence"]["price"]["state"] == "unverified"
        validation = client.get(validation_url, headers=headers)
        assert validation.status_code == 200 and validation.json()["validation_status"] == "blocked"
        assert client.post(f"/api/trips/{trip['id']}/final-plan/approve", headers=headers, json=approval).status_code == 409
        assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=headers).status_code == 409
    with factory.begin() as db:
        db.get(Plan, trip["plan_id"]).planning_publication = ["invalid"]
    validation = client.get(validation_url, headers=headers)
    assert validation.status_code == 200 and validation.json()["validation_status"] == "blocked"
    assert client.get(f"/api/trips/{trip['id']}/final-plan/export", headers=headers).status_code == 409


@pytest.mark.parametrize("city", ["Chicago", "Lisbon", "Paris"])
def test_enhanced_two_visit_city_scenarios(product, monkeypatch, city):
    """Synthetic provider scenarios through the generation worker."""
    from app.agents.planner_agent.contracts import RouteEvidence, TransportMode
    from app.jobs.planning_generation import execute_claim
    from tests.test_pa04c_generation_lifecycle import enqueue, claim
    factory, client, headers, trip, composition = product
    with factory.begin() as db:
        db.get(Trip, trip['id']).destination = city
    _, problem, _, _, _, _, _ = setup_case('overlap')
    places = tuple(replace(p, destination=city, tags=('culture',), category='museum',
        duration_min=None, duration_type='self_paced',
        opens_hour=None if city == 'Paris' else 0, closes_hour=None if city == 'Paris' else 24,
        opening_hours_text=None, price_per_person=None if city == 'Chicago' else p.price_per_person)
        for p in problem.places.values())
    class LocalPlaces:
        provider_name = 'local'
        def search_places(self, **kwargs):
            return places
    class LocalRoutes:
        provider_name = 'local'
        def get_route(self, **k):
            a, b = k['origin_place_id'], k['destination_place_id']
            return RouteEvidence(f'local:{a}:{b}', a, b, k['origin_lat'], k['origin_lon'],
                k['destination_lat'], k['destination_lon'], f'{a}->{b}:walk', TransportMode.WALK,
                500, 600, 'local', '2027-03-01T09:00:00', walking_distance_m=500)
    def enhanced(f):
        args = composition(f)
        args.update(integration.product_planner_options(), geo_provider=LocalPlaces(),
                    routing_provider=LocalRoutes())
        activities = [{'id': ref, 'purpose': 'Visit a cultural attraction', 'duration': 60,
                       'uncertainty': 'medium', 'window': window}
                      for ref, window in [('P01', [9, 11]), ('P02', [15, 18])]]
        args['model'] = ScriptedChatModel(responses=[
            AIMessage(content='', tool_calls=[{'id': 's', 'name': 'update_planning_skeleton',
                'args': {'days': [{'day': 1, 'activities': activities}]}}]),
            AIMessage(content='', tool_calls=[{'id': 'o', 'name': 'submit_planner_outcome',
                'args': {'status': 'incomplete', 'summary': 'Review the plan'}}]),
            AIMessage(content='Done')])
        return args
    monkeypatch.setattr(integration, 'compose_next', enhanced)
    run = enqueue(product, f'city-test-{city}')
    execute_claim(factory, claim(factory), 'worker-one', Event())
    status = client.get(f"/api/trips/{trip['id']}/generation-runs/{run['run_id']}", headers=headers).json()
    assert status['state'] == 'succeeded', status
    workspace = client.get(f"/api/plans/{trip['plan_id']}/workspace", headers=headers).json()
    assert len(workspace['projection']) == 2
    assert workspace['projection'][1]['evidence']['incoming_route']['state'] == 'verified'
    assert workspace['projection'][1]['evidence']['incoming_route']['mode'] == 'walk'
    assert all(p['evidence']['duration']['source'] == 'model_estimate' for p in workspace['projection'])
    validation = client.get(f"/api/trips/{trip['id']}/final-plan/validate", headers=headers).json()
    if city in ('Chicago', 'Paris'):
        assert validation['validation_status'] == 'blocked'
    if city == 'Chicago':
        assert all(p['evidence']['price']['state'] == 'unverified' for p in workspace['projection'])
        assert any(i.get('category') == 'group_budget_range' for i in validation['blocking_issues'])
    if city == 'Paris':
        assert all(p['evidence']['opening_hours']['state'] == 'unverified' for p in workspace['projection'])
        assert any(i['code'] == 'opening_hours_unverified' for i in validation['blocking_issues'])
    if city == 'Lisbon':
        assert validation['validation_status'] == 'passed', validation


@pytest.mark.parametrize("completed", [False, True])
@pytest.mark.parametrize("conflict", ["fixed_duration", "day_boundary"])
def test_invalid_schedule_never_initializes_workspace(product, completed, conflict):
    from app.agents.planner_agent.completion import candidate_fingerprint, place_fingerprint
    from app.agents.planner_agent.handoff import _binding
    from app.agents.planner_agent.optimization import OptimizationProblem
    from app.agents.planner_agent.validator import validate_draft_itinerary

    factory, _, _, _, _ = product
    snapshot, candidate = candidate_for(product)
    result = candidate.result
    day = result.draft_itinerary.days[0]
    activity = day.activities[0]
    places = dict(candidate.places)
    if conflict == "fixed_duration":
        places[activity.place_id] = replace(places[activity.place_id], duration_type="fixed", duration_min=120)
        activity = replace(activity, duration_min=30, duration_source=None, duration_uncertainty=None)
        code = "CONFLICTING_FIXED_DURATION"
    else:
        activity = replace(activity, start_hour=23.5, duration_min=120,
                           duration_source=None, duration_uncertainty=None)
        code = "ACTIVITY_END_OUTSIDE_DAY"
    draft = replace(result.draft_itinerary, days=(replace(day, activities=(activity,), planned_legs=()),))
    problem = OptimizationProblem(candidate.brief, places, candidate.routes, candidate.skeleton,
                                  candidate.decisions, candidate.evidence)
    report = validate_draft_itinerary(brief=candidate.brief, draft=draft, verified_places=places,
        evidence_store=candidate.evidence, route_evidence_by_id=candidate.routes,
        planning_skeleton=candidate.skeleton, candidate_decisions=candidate.decisions,
        current_optimization_fingerprint=problem.fingerprint, current_brief=snapshot.brief,
        require_current_brief=True)
    assert code in {finding.code for finding in report.errors}
    result = replace(result, status=PlannerOutcomeStatus.COMPLETED if completed else PlannerOutcomeStatus.INCOMPLETE,
                     draft_itinerary=draft, validation=report, source_place_fingerprint=place_fingerprint(places))
    result = replace(result, validated_candidate_fingerprint=candidate_fingerprint(result))
    candidate = replace(candidate, result=result, places=places)
    candidate = replace(candidate, handoff_fingerprint=_binding(candidate))
    with factory.begin() as db:
        with pytest.raises(publication.PublicationError, match="CANDIDATE_REJECTED"):
            publication.publish(db, snapshot, candidate, "invalid-schedule-test")
        plan = db.get(Plan, snapshot.plan_id)
        assert not plan.workspace_cards_initialized and not plan.planning_publication
        for model in (PlanItem, TimeCard, PlanChange):
            assert db.scalar(select(func.count()).select_from(model).where(model.plan_id == plan.id)) == 0


@pytest.mark.parametrize('same_key', [True, False])
def test_concurrent_publication(product, same_key):
    factory, _, _, _, _ = product
    snapshot, candidate = candidate_for(product)
    barrier = Barrier(2)
    def worker(key):
        barrier.wait(timeout=10)
        try:
            with factory.begin() as db:
                return publication.publish(db, snapshot, candidate, key)['plan_id']
        except publication.PublicationError as exc:
            return exc.code
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(worker, 'generate-test-001')
        b = pool.submit(worker, 'generate-test-001' if same_key else 'generate-test-002')
        results = [a.result(timeout=20), b.result(timeout=20)]
    if same_key:
        assert results == [snapshot.plan_id, snapshot.plan_id]
    else:
        assert results.count(snapshot.plan_id) == 1 and 'WORKSPACE_EXISTS' in results
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == snapshot.plan_id)) == 1


@pytest.mark.parametrize('change', ['budget', 'role', 'dates', 'revision', 'removed', 'time', 'join', 'leave'])
def test_fences_changed_inputs(product, change):
    factory, _, _, trip, _ = product
    other_id = None
    if change == 'leave':
        with factory.begin() as db:
            other = TripMembership(trip_id=trip['id'], guest_display_name='Guest',
                                   role='participant', status='joined')
            db.add(other)
            db.flush()
            other_id = other.id
    snapshot, candidate = candidate_for(product)
    with factory.begin() as db:
        if change == 'join':
            db.add(TripMembership(trip_id=trip['id'], guest_display_name='Guest',
                                  role='participant', status='joined'))
        elif change == 'leave':
            db.get(TripMembership, other_id).status = 'removed'
        elif change == 'budget':
            db.scalar(select(Preference).where(Preference.trip_membership_id == snapshot.actor_id)).maximum_budget = 5
        elif change == 'role':
            db.get(TripMembership, snapshot.actor_id).role = 'participant'
        elif change == 'dates':
            from datetime import timedelta
            db.get(Trip, snapshot.trip_id).preferred_end_date += timedelta(days=1)
        elif change == 'revision':
            db.get(Plan, snapshot.plan_id).revision += 1
        elif change == 'removed':
            db.add(PlanItem(plan_id=snapshot.plan_id, day_index=1, day_date=snapshot.brief.start_date,
                start_hour=9, title='History', place='Here', settledness='removed'))
        else:
            db.add(TimeCard(plan_id=snapshot.plan_id, day_index=1, day_date=snapshot.brief.start_date,
                time_value=9, position_key='U'))
    with pytest.raises(publication.PublicationError):
        with factory.begin() as db:
            publication.publish(db, snapshot, candidate, 'generate-test-001')


def test_mutation_cancellation_and_rollback(product, monkeypatch):
    factory, _, _, _, _ = product
    snapshot, candidate = candidate_for(product)
    altered = replace(candidate, places={**candidate.places,
        'a': replace(candidate.places['a'], price_per_person=999)})
    with pytest.raises(publication.PublicationError, match='CANDIDATE_REJECTED'):
        with factory.begin() as db:
            publication.publish(db, snapshot, altered, 'generate-test-001')
    cancel = Event()
    cancel.set()
    with pytest.raises(publication.PublicationError, match='CANCELLED'):
        with factory.begin() as db:
            publication.publish(db, snapshot, candidate, 'generate-test-001', cancel)
    def fail(*args, **kwargs):
        raise RuntimeError('injected workspace failure')
    monkeypatch.setattr(publication, 'initialize_workspace_cards', fail)
    with pytest.raises(RuntimeError):
        with factory.begin() as db:
            publication.publish(db, snapshot, candidate, 'generate-test-001')
    with factory() as db:
        for model, column in ((PlanItem, PlanItem.plan_id), (TimeCard, TimeCard.plan_id), (PlanChange, PlanChange.plan_id)):
            assert db.scalar(select(func.count()).select_from(model).where(column == snapshot.plan_id)) == 0
        assert db.scalar(select(func.count()).select_from(MutationIdempotency).where(
            MutationIdempotency.trip_id == snapshot.trip_id)) == 0


def test_runtime_selection_fails_closed(product, monkeypatch):
    _, client, headers, trip, _ = product
    monkeypatch.setenv('CADENSY_PLANNER_RUNTIME', 'invalid')
    response = client.post(f"/api/trips/{trip['id']}/plans/generate", headers=headers)
    assert response.status_code == 503
    monkeypatch.delenv('CADENSY_PLANNER_RUNTIME')
    assert integration.selected_runtime() == 'legacy'



def test_no_product_lock_during_runtime_and_stale_rejected(product, monkeypatch):
    factory, client, headers, trip, _ = product
    finished, resume = Event(), Event()
    original = integration.run_planner_agent_async
    async def paused(*args, **kwargs):
        result = await original(*args, **kwargs)
        finished.set()
        assert await asyncio.to_thread(resume.wait, 15)
        return result
    monkeypatch.setattr(integration, 'run_planner_agent_async', paused)
    url = f"/api/trips/{trip['id']}/plans/generate"
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(post_blocking_generation, client, url, headers={**headers, 'Idempotency-Key': 'pause-test-001'})
        try:
            assert finished.wait(20)
            with factory.begin() as db:
                # NOWAIT proves the product row is unlocked during execution.
                db.scalar(select(Trip).where(Trip.id == trip['id']).with_for_update(nowait=True))
                db.scalar(select(Preference).where(Preference.trip_membership_id == trip['membership_id'])).maximum_budget = 1
        finally:
            resume.set()
        response = future.result(timeout=20)
    assert response.status_code == 409, response.text
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == trip['plan_id'])) == 0


def test_unknown_required_budget_enters_workspace_but_blocks_approval(product, monkeypatch):
    factory, client, headers, trip, composition = product
    def unknown(f):
        args = composition(f)
        reader = args['place_reader']
        reader._by_dest['test city'] = tuple(replace(p, price_per_person=None) for p in reader._by_dest['test city'])
        return args
    monkeypatch.setattr(integration, 'compose_next', unknown)
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'unknown-test-001'})
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'active'
    from app.domain.trips.final_validation import validate_current_plan
    with factory() as db:
        plan = db.get(Plan, response.json()['plan_id'])
        assert plan.planning_publication['planner_outcome'] == 'incomplete'
        assert plan.planning_publication['admission'] == 'provisional'
        assert db.scalar(select(func.count()).select_from(PlanItem).where(PlanItem.plan_id == plan.id)) > 0
        report = validate_current_plan(db, db.get(Trip, trip['id']), plan)
        assert 'trip_total_unknown' in {i['code'] for i in report['blocking_issues']}


def test_composition_failure_never_calls_legacy(product, monkeypatch):
    _, client, headers, trip, _ = product
    def fail(_):
        raise RuntimeError('private provider details')
    def forbidden(*args):
        pytest.fail('legacy fallback must not run')
    monkeypatch.setattr(integration, 'compose_next', fail)
    monkeypatch.setattr(api.plan_generator, 'generate_plan', forbidden)
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'failure-test-001'})
    assert response.status_code == 503
    assert 'private provider details' not in response.text


def test_cost_and_route_evidence_are_bound_to_activity_instances():
    from datetime import date
    from types import SimpleNamespace as NS
    from app.agents.planner_agent.contracts import (CostEstimate, CostKind, CostScope, PricingUnit,
        RouteEvidence, TransportMode, PlannedLeg)
    from app.domain.plans.published_evidence import activity_evidence, current_route, published_costs, route_record
    from app.agents.planner_agent.effective_facts import resolve_effective_activity_facts
    _, problem, _, _, _, _, _ = setup_case('valid')
    place = problem.places['a']
    day = date(2027, 3, 1)
    def item(id, hour):
        return PlanItem(id=id, day_date=day, start_hour=hour, duration_min=60, title=place.name,
            place=place.address, lat=place.latitude, lng=place.longitude, price_per_person=None)
    a, b = item('first', 9), item('second', 11)
    facts = resolve_effective_activity_facts(place=place, day_date=day, trip_currency='USD')
    for row in (a, b):
        activity_evidence(row, None, place, facts)
    route = RouteEvidence('route-1', 'a', 'a', 40, -80, 40, -80, 'a-a', TransportMode.WALK,
        100, 300, 'fixture', '2027-03-01T10:00:00', walking_distance_m=100)
    leg = PlannedLeg('a', 'a', TransportMode.WALK, 'route-1')
    b.incoming_route = route_record(a, b, 9, 11, leg, route, 1)
    projection = NS(activities=(NS(activity_card_id='first', time_value=9),
                                NS(activity_card_id='second', time_value=11)))
    assert current_route(a, b, 9, 11)
    assert published_costs([a, b], projection, 'USD') == (20, 20)
    assert published_costs([a, b], projection, 'EUR') == (None, None)
    assert current_route(a, b, 9, 12) is None
    shifted = NS(activities=(NS(activity_card_id='first', time_value=9),
                            NS(activity_card_id='second', time_value=12)))
    assert published_costs([a, b], shifted, 'USD') == (None, None)
    b.day_date = date(2027, 3, 2)
    assert current_route(a, b, 9, 11) is None
    b.day_date = day
    for kind in (CostKind.RANGE, CostKind.ESTIMATED, CostKind.UNKNOWN):
        cost = CostEstimate(kind, CostScope.ACTIVITY, 'USD', PricingUnit.PER_GROUP,
            4, 12, True, kind is CostKind.RANGE, 'price-1')
        activity_evidence(b, None, place, replace(facts, cost=cost))
        b.incoming_route = route_record(a, b, 9, 11, leg, route, 1)
        assert published_costs([a, b], projection, 'USD') == ((22, None) if kind is CostKind.RANGE else (None, None))


def test_manual_price_edit_invalidates_persisted_evidence(product):
    factory, client, headers, trip, _ = product
    result = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'edit-test-001'})
    assert result.json()['status'] == 'active', result.text
    with factory.begin() as db:
        item = db.scalar(select(PlanItem).where(PlanItem.plan_id == trip['plan_id']))
        assert item.planning_evidence
        item.price_per_person = 0
    with factory() as db:
        item = db.scalar(select(PlanItem).where(PlanItem.plan_id == trip['plan_id']))
        assert item.planning_evidence == {'opening_hours': {'required': True}}


def test_private_budget_and_final_validation_after_edit(product):
    import json
    from app.db.models import MemberConstraint, MemberConstraintPrivate
    from app.domain.trips.final_validation import validate_current_plan
    factory, client, headers, trip, _ = product
    with factory.begin() as db:
        c = MemberConstraint(trip_membership_id=trip['membership_id'], kind='budget_ceiling',
            importance='required', params={'max_total_per_person': 87.63})
        db.add(c)
        db.flush()
        db.add(MemberConstraintPrivate(constraint_id=c.id, original_text='PRIVATE_REASON', visibility='only_me'))
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'privacy-test-001'})
    assert response.json()['status'] == 'active', response.text
    assert '87.63' not in response.text and 'PRIVATE_REASON' not in response.text
    with factory.begin() as db:
        plan = db.get(Plan, trip['plan_id'])
        trip_row = db.get(Trip, trip['id'])
        assert validate_current_plan(db, trip_row, plan)['validation_status'] == 'passed'
        row = db.scalar(select(PlanItem).where(PlanItem.plan_id == plan.id))
        row.price_per_person = 0
        db.flush()
        report = validate_current_plan(db, trip_row, plan)
        assert 'trip_total_unknown' in {i['code'] for i in report['blocking_issues']}
        assert '87.63' not in json.dumps(report) and 'PRIVATE_REASON' not in json.dumps(report)

def test_required_hours_obligation_survives_evidence_removal(product):
    from app.domain.trips.final_validation import validate_current_plan
    factory, client, headers, trip, _ = product
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'hours-test-001'})
    assert response.json()['status'] == 'active', response.text
    with factory.begin() as db:
        plan = db.get(Plan, response.json()['plan_id'])
        item = db.scalar(select(PlanItem).where(PlanItem.plan_id == plan.id))
        plan.planning_publication = {**plan.planning_publication, 'opening_hours_required': True,
                                    'required_hours_item_ids': [item.id]}
        item.planning_evidence = None
        db.flush()
        report = validate_current_plan(db, db.get(Trip, trip['id']), plan)
        assert 'opening_hours_unverified' in {i['code'] for i in report['blocking_issues']}
        plan_id, revision = plan.id, plan.itinerary_revision
    approval = client.post(f"/api/trips/{trip['id']}/final-plan/approve", headers=headers,
                           json={'plan_id': plan_id, 'itinerary_revision': revision})
    assert approval.status_code == 409, approval.text
def test_model_limit_materializes_only_validated_candidate(product, monkeypatch):
    factory, client, headers, trip, composition = product
    def limited(f):
        args = composition(f)
        _, _, draft, _, _, _, _ = setup_case('valid')
        day, activity = draft.days[0], draft.days[0].activities[0]
        calls = [('search_places', {}), ('update_draft_itinerary', {'days': [{
            'day_index': 1, 'day_date': day.day_date.isoformat(), 'theme': '',
            'activities': [{'place_id': activity.place_id, 'start_hour': activity.start_hour,
                            'duration_min': activity.duration_min}]}]})]
        calls += [('get_trip_planning_brief', {})] * 20
        args['model'] = ScriptedChatModel(responses=[AIMessage(content='', tool_calls=[
            {'id': str(i), 'name': name, 'args': values}]) for i, (name, values) in enumerate(calls)])
        return args
    monkeypatch.setattr(integration, 'compose_next', limited)
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'limited-test-001'})
    assert response.json()['status'] == 'active', response.text
    with factory() as db:
        plan = db.get(Plan, response.json()['plan_id'])
        assert plan.planning_publication['planner_outcome'] == 'incomplete'
        assert 'model_call_limit' in plan.planning_publication['review_categories']
def test_missing_publication_metadata_cannot_bypass_validation(product):
    from app.domain.trips.final_validation import validate_current_plan
    factory, client, headers, trip, _ = product
    response = post_blocking_generation(client, f"/api/trips/{trip['id']}/plans/generate",
        headers={**headers, 'Idempotency-Key': 'metadata-test-001'})
    assert response.json()['status'] == 'active', response.text
    with factory.begin() as db:
        plan = db.get(Plan, response.json()['plan_id'])
        plan.planning_publication = None
        for item in db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id)):
            item.planning_evidence = None
        db.flush()
        report = validate_current_plan(db, db.get(Trip, trip['id']), plan)
        assert 'planning_facts_outdated' in {i['code'] for i in report['blocking_issues']}
