"""Characterize passive reads without changing the privacy defense contract."""
from tests.test_pe10_inference_protection import (
    client, _create_trip_and_members, _create_active_plan, _add_private_constraint,
    _headers_for, _approve_all,
)
from app.domain.trips.probing_defense import DEFAULT_PROBING_TRACKER


def test_passive_validation_and_completed_status_can_trigger_probing(client, db):
    trip, members = _create_trip_and_members(db, prefix="passive-read", names=["Alice", "Bob"])
    alice, bob = members
    plan, _ = _create_active_plan(db, trip, price=120)
    _add_private_constraint(db, bob, kind="budget_ceiling", params={"max_total_per_person": 110}, original_text="Private budget")
    headers = _headers_for(client, db, alice)
    base = f"/api/trips/{trip.id}/final-plan"
    for _ in range(4):
        assert client.get(base, headers=headers).status_code == 200
    assert not DEFAULT_PROBING_TRACKER.recent_telemetry(trip_id=trip.id)
    responses = [client.get(base + "/validate", headers=headers) for _ in range(4)]
    assert all(r.status_code == 200 for r in responses)
    assert responses[-1].json().get("probing_mitigated") is True
    assert len(DEFAULT_PROBING_TRACKER.recent_telemetry(trip_id=trip.id)) >= 1
    DEFAULT_PROBING_TRACKER.reset()
    _approve_all(db, trip, plan, members)
    responses = [client.get(base, headers=headers) for _ in range(4)]
    assert all(r.status_code == 200 for r in responses)
    assert responses[-1].json()["validation"].get("probing_mitigated") is True
