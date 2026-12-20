"""Passive validation observes privacy protection without adding probes."""
import json
import re

from tests.test_pe10_inference_protection import (
    client, _create_trip_and_members, _create_active_plan, _add_private_constraint,
    _headers_for, _approve_all,
)
from app.domain.trips.probing_defense import CATEGORY_BUDGET, DEFAULT_PROBING_TRACKER


def test_passive_reads_do_not_accumulate_probes(client, db):
    trip, members = _create_trip_and_members(db, prefix="passive-read", names=["Alice", "Bob"])
    alice, bob = members
    plan, _ = _create_active_plan(db, trip, price=120)
    _add_private_constraint(db, bob, kind="budget_ceiling", params={"max_total_per_person": 110}, original_text="Private budget")
    headers = _headers_for(client, db, alice)
    base = f"/api/trips/{trip.id}/final-plan"
    for _ in range(6):
        assert client.get(base, headers=headers).status_code == 200
        response = client.get(base + "/validate", headers=headers)
        assert response.status_code == 200
        body = response.json()
        assert body["validation_status"] == "blocked" and not body.get("probing_mitigated")
        assert all(secret not in json.dumps(body) for secret in ("Private budget", bob.id))
        assert not re.search(r"(?<![\w.-])110(?:\.0+)?(?![\w.-])", json.dumps(body))
    _approve_all(db, trip, plan, members)
    for _ in range(6):
        body = client.get(base, headers=headers).json()["validation"]
        assert body["validation_status"] == "blocked" and not body.get("probing_mitigated")
    assert not DEFAULT_PROBING_TRACKER.recent_telemetry(trip_id=trip.id)
    assert not DEFAULT_PROBING_TRACKER.active_categories(trip_id=trip.id, actor_membership_id=alice.id)
    # The next real attempt is still the first recorded attempt.
    result = DEFAULT_PROBING_TRACKER.record_check(trip_id=trip.id, actor_membership_id=alice.id,
        category=CATEGORY_BUDGET, blocked=True)
    assert result.window_probe_count == 1


def test_reads_preserve_active_mitigation_until_window_expires(client, db):
    now = [1000.0]
    DEFAULT_PROBING_TRACKER.set_clock(lambda: now[0])
    trip, members = _create_trip_and_members(db, prefix="active-read", names=["Alice", "Bob"])
    alice, bob = members
    plan, item = _create_active_plan(db, trip, price=120)
    _add_private_constraint(db, bob, kind="budget_ceiling", params={"max_total_per_person": 110}, original_text="Private budget")
    db.commit()
    headers = _headers_for(client, db, alice)
    for _ in range(4):
        response = client.post(f"/api/plans/{plan.id}/direct-edits", headers={
            **headers, "Idempotency-Key": f"active-probe-{_}",
            "X-Expected-Plan-Revision": str(plan.revision),
        }, json={"operations": [{"action": "update", "item_id": item.id, "patch": {"price_per_person": 130 + _}}]})
        assert response.status_code == 409, response.text
    assert response.json()["detail"].get("probing_mitigated") is True
    _approve_all(db, trip, plan, members)
    base = f"/api/trips/{trip.id}/final-plan"
    telemetry = DEFAULT_PROBING_TRACKER.recent_telemetry(trip_id=trip.id)
    for _ in range(5):
        for body in (client.get(base + "/validate", headers=headers).json(),
                     client.get(base, headers=headers).json()["validation"]):
            assert body["probing_mitigated"] and body["validation_status"] == "blocked"
            assert "required_budget_exceeded" not in json.dumps(body)
            assert "Private budget" not in json.dumps(body) and bob.id not in json.dumps(body)
            assert all(not row["affected_card_ids"] for row in body["blocking_issues"] if row.get("category"))
    assert DEFAULT_PROBING_TRACKER.recent_telemetry(trip_id=trip.id) == telemetry
    assert client.get(base + "/export", headers=headers).status_code == 409
    # A now-feasible itinerary must not reveal a pass during an active probe window.
    item.price_per_person = 90
    plan.estimated_total_per_person = 90
    db.flush()
    body = client.get(base + "/validate", headers=headers).json()
    assert body["probing_mitigated"] and body["validation_status"] == "blocked"
    now[0] += 121
    body = client.get(base + "/validate", headers=headers).json()
    assert not body.get("probing_mitigated") and body["validation_status"] == "passed"
