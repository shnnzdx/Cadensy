"""Authorized read contracts with synthetic private constraints."""
import json
from datetime import date
from types import SimpleNamespace

from app.db.models import MemberConstraint, MemberConstraintPrivate, Plan, TripMembership
from tests.test_option_c_final_plan_postgres import api_session, client, _item
from tests.test_invites import _trip, _user, _member_headers


def test_evidence_projection_rechecks_current_bindings():
    from app.db.models import PlanItem
    from app.domain.plans.published_evidence import activity_evidence, activity_projection
    from app.agents.planner_agent.effective_facts import resolve_effective_activity_facts
    from tests.test_planner_pa03d_repair import setup_case
    _, problem, _, _, _, _, _ = setup_case("valid")
    place = problem.places["a"]
    item = PlanItem(id="card", day_date=date(2027, 3, 1), start_hour=9, duration_min=60,
        title=place.name, place=place.address, lat=place.latitude, lng=place.longitude)
    facts = resolve_effective_activity_facts(place=place, day_date=item.day_date, trip_currency="USD")
    activity_evidence(item, SimpleNamespace(duration_source="model_estimate"), place, facts)
    current = activity_projection(item, 9.0, "USD")
    assert current["duration"]["source"] == "model_estimate"
    assert current["price"]["state"] == "verified_exact"
    assert activity_projection(item, 10.0, "USD")["duration"]["source"] == "unknown"
    assert activity_projection(item, 10.0, "USD")["price"]["state"] == "unverified"
    assert activity_projection(item, 9.0, "EUR")["price"]["state"] == "unverified"
    item.settledness = "booked"
    assert activity_projection(item, 9.0, "USD") == current
    item.title = "Replacement"
    changed = activity_projection(item, 9.0, "USD")
    assert changed["duration"]["source"] == "unknown"
    assert changed["opening_hours"]["state"] == "unverified"
    assert changed["price"]["state"] == "unverified"
    item.planning_evidence = ["malformed"]
    assert activity_projection(item, 9.0, "USD")["price"]["state"] == "unverified"


def test_validation_privacy_and_membership(client, api_session):
    trip, organizer, owner = _trip(api_session)
    user = _user(api_session, "Other")
    other = TripMembership(trip_id=trip.id, user_id=user.id, role="participant", status="joined")
    api_session.add(other)
    api_session.flush()
    plan = Plan(trip_id=trip.id, currency="USD", status="active", estimated_total_per_person=100)
    api_session.add(plan)
    api_session.flush()
    _item(api_session, plan)
    constraint = MemberConstraint(trip_membership_id=owner.id, kind="budget_ceiling",
        importance="required", params={"max_total_per_person": 87.63})
    api_session.add(constraint)
    api_session.flush()
    api_session.add(MemberConstraintPrivate(constraint_id=constraint.id,
        original_text="PRIVATE_CANARY", visibility="only_me"))
    api_session.flush()
    headers = [_member_headers(client, member, trip) for member in (organizer, owner, other)]
    url = f"/api/trips/{trip.id}/final-plan/validate"
    for index in (0, 1, 2):
        response = client.get(url, headers=headers[index])
        assert response.status_code == 200
        body = response.json()
        assert body["validation_status"] == "blocked" and not body["approval_complete"]
        if index != 1:
            serialized = json.dumps(body)
            assert all(value not in serialized for value in ("87.63", "PRIVATE_CANARY", owner.id))
            assert all(not issue["affected_card_ids"] for issue in body["blocking_issues"]
                       if issue["code"] in ("required_budget_exceeded", "trip_total_unknown"))
    other.status = "removed"
    api_session.flush()
    assert client.get(url, headers=headers[2]).status_code in (401, 403, 404)
    another_trip, outsider, _ = _trip(api_session)
    outsider_headers = _member_headers(client, outsider, another_trip)
    outsider_headers["X-Trip-Id"] = trip.id
    assert client.get(url, headers=outsider_headers).status_code in (401, 403, 404)


def test_trip_setup_survives_reload(client, api_session):
    trip, organizer, participant = _trip(api_session)
    headers = _member_headers(client, organizer, trip)
    response = client.post("/api/trips", headers=headers, json={"name": "Lisbon",
        "destination": "Lisbon", "expected_group_size": 4, "currency": "EUR"})
    assert response.status_code == 200, response.text
    created = response.json()
    assert (created["expected_group_size"], created["currency"]) == (4, "EUR")
    user = api_session.get(TripMembership, created["membership_id"])
    scoped = _member_headers(client, user, user.trip)
    detail = client.get(f"/api/trips/{created['id']}", headers=scoped).json()
    listed = client.get("/api/trips", headers=scoped).json()
    entry = next(row for row in listed if row["id"] == created["id"])
    for row in (detail, entry):
        assert (row["expected_group_size"], row["currency"], row["member_count"]) == (4, "EUR", 1)
