"""Focused v0.4.0 lean core tests: booking lifecycle, HMAC-free membership, retention scheduler."""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.api import main as api
from app.agents.runtime_contract import AgentReplyOnly, RuntimeObservation, RuntimeResult, ToolExecutionEvidence
from app.db.models import PlanItem, TripMembership, User
from app.domain import auth
from app.domain.chat import service as chat_service
from app.domain.plans import booking as plan_booking
from app.jobs import scheduler


def test_unbooking_returns_to_loose_and_preserves_consensus_protection(db: Session, trip_setup):
    item: PlanItem = trip_setup["item"]
    organizer: TripMembership = trip_setup["organizer"]
    protected_at = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    item.consensus_protected_at = protected_at
    db.flush()

    plan_booking.set_booking_status(db, item, organizer, True)
    assert item.settledness == "booked"
    assert item.consensus_protected_at == protected_at

    plan_booking.set_booking_status(db, item, organizer, False)
    assert item.settledness == "loose"
    assert item.consensus_protected_at == protected_at


def test_membership_remove_works_without_b2c_hmac_key(test_engine, monkeypatch):
    from sqlalchemy.orm import sessionmaker

    from app.db.models import AuthSession, Plan, Trip

    monkeypatch.delenv("CADENSY_B2C_HMAC_KEY", raising=False)
    factory = sessionmaker(bind=test_engine, expire_on_commit=False, future=True)
    monkeypatch.setattr(api, "SessionLocal", factory)
    stamp = uuid4().hex[:8]
    token = f"org-tok-{stamp}"

    with factory.begin() as db:
        org_user = User(
            name="Org",
            email=f"org-{stamp}@example.test",
            password_hash=auth.hash_password("secret-pw-123"),
        )
        member_user = User(
            name="Member",
            email=f"mem-{stamp}@example.test",
            password_hash=auth.hash_password("secret-pw-123"),
        )
        db.add_all([org_user, member_user])
        db.flush()
        trip = Trip(name="NoHmac", destination="Chicago", created_by_user_id=org_user.id)
        db.add(trip)
        db.flush()
        org_m = TripMembership(trip_id=trip.id, user_id=org_user.id, role="organizer", status="joined")
        mem_m = TripMembership(trip_id=trip.id, user_id=member_user.id, role="participant", status="joined")
        db.add_all([org_m, mem_m])
        db.add(Plan(trip_id=trip.id))
        db.add(
            AuthSession(
                user_id=org_user.id,
                token_hash=auth.token_hash(token),
                expires_at=datetime(2099, 1, 1, tzinfo=timezone.utc),
            )
        )
        db.flush()
        trip_id, target_id, org_uid, mem_uid = trip.id, mem_m.id, org_user.id, member_user.id

    try:
        with TestClient(api.app) as client:
            headers = {
                "Authorization": f"Bearer {token}",
                "X-Trip-Id": trip_id,
                "Idempotency-Key": f"rm-{stamp}",
                "X-Expected-Trip-Facts-Revision": "0",
            }
            first = client.delete(f"/api/trips/{trip_id}/members/{target_id}", headers=headers)
            replay = client.delete(f"/api/trips/{trip_id}/members/{target_id}", headers=headers)
        assert first.status_code == 200, first.text
        assert first.json() == {"removed": True}
        assert replay.status_code == 200
        assert replay.json() == {"removed": True}
    finally:
        from sqlalchemy import delete
        from app.db.models import MutationIdempotency

        with factory.begin() as db:
            db.execute(delete(MutationIdempotency).where(MutationIdempotency.trip_id == trip_id))
            db.execute(delete(Plan).where(Plan.trip_id == trip_id))
            db.execute(delete(TripMembership).where(TripMembership.trip_id == trip_id))
            db.execute(delete(Trip).where(Trip.id == trip_id))
            db.execute(delete(AuthSession).where(AuthSession.user_id.in_([org_uid, mem_uid])))
            db.execute(delete(User).where(User.id.in_([org_uid, mem_uid])))


def test_retention_scheduler_runs_hourly_purge_only(monkeypatch):
    calls: list[bool] = []
    monkeypatch.setenv("CADENSY_CONVERSATION_PURGE_ENABLED", "1")
    monkeypatch.setattr(
        scheduler.conversation_purge,
        "run_once",
        lambda *_a, **_kw: calls.append(True) or {"expired": 0, "purged": 0, "overdue": 0},
    )
    assert scheduler.INTERVAL_SECONDS == 3600
    assert scheduler.run_once() == {"conversation_purge": {"expired": 0, "purged": 0, "overdue": 0}}
    assert calls == [True]


def test_retained_non_durable_chat_path_passes_runtime_tool_execution_evidence(
    db: Session, trip_setup, monkeypatch
):
    """The supported offline evaluation seam must use RuntimeResult's real field name."""

    item: PlanItem = trip_setup["item"]
    organizer: TripMembership = trip_setup["organizer"]
    evidence = ToolExecutionEvidence(tool_name="get_current_plan", status="succeeded")
    captured: dict[str, object] = {}

    class StaticRuntime:
        def run(self, *_args, **_kwargs):
            return RuntimeResult(
                reply="I can prepare that change.",
                outcome=AgentReplyOnly(),
                candidate_options=(),
                observation=RuntimeObservation(
                    trace_id="offline-evaluation", round_count=1, total_tokens=1, total_elapsed_ms=1
                ),
                tool_execution_evidence=(evidence,),
            )

    monkeypatch.setattr(chat_service, "build_chat_runtime", lambda **_kwargs: StaticRuntime())

    def capture_evidence(**kwargs):
        captured["tool_evidence"] = kwargs["tool_evidence"]
        return None

    monkeypatch.setattr(chat_service, "_proposed_change_from_runtime_suggestion", capture_evidence)

    result = chat_service.respond_to_trip_chat(
        db,
        trip_id=trip_setup["trip"].id,
        membership=organizer,
        message="Move this later",
        item_id=item.id,
    )

    assert result.proposed_change is None
    assert captured["tool_evidence"] == (evidence,)


def test_classify_change_emits_reason_code_and_schedule_conflict_never_masks_required_constraint(db):
    from datetime import date

    from app.db.models import MemberConstraint, Plan, PlanItem, Trip, TripMembership, User
    from app.domain.plans.classification import classify_change

    user = User(name="V040 Reason Code", email="v040-reason-code@example.test")
    peer_user = User(name="V040 Peer", email="v040-peer@example.test")
    db.add_all([user, peer_user])
    db.flush()
    trip = Trip(name="Reason Code Trip", destination="Chicago", created_by_user_id=user.id)
    db.add(trip)
    db.flush()
    member = TripMembership(trip_id=trip.id, user_id=user.id, role="organizer", status="joined")
    peer = TripMembership(trip_id=trip.id, user_id=peer_user.id, role="participant", status="joined")
    db.add_all([member, peer])
    db.flush()
    db.add(
        MemberConstraint(
            trip_membership_id=peer.id,
            kind="time_window",
            importance="required",
            params={"earliest_hour": 10.0, "latest_hour": 22.0},
        )
    )
    plan = Plan(trip_id=trip.id)
    db.add(plan)
    db.flush()
    morning = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=date(2026, 8, 19),
        start_hour=8.0,
        duration_min=90,
        title="Early Coffee",
        place="Loop",
        settledness="loose",
    )
    museum = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=date(2026, 8, 19),
        start_hour=13.0,
        duration_min=120,
        title="Art Institute",
        place="Michigan Ave",
        settledness="loose",
    )
    dinner = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=date(2026, 8, 19),
        start_hour=18.0,
        duration_min=90,
        title="Booked Dinner",
        place="River North",
        settledness="booked",
    )
    db.add_all([morning, museum, dinner])
    db.flush()

    # 1. Valid direct edit -> direct_edit
    ok = classify_change(db, museum, {"start_hour": 15.0}, member.id)
    assert ok.reason_code == "direct_edit"

    # 2. Schedule overlap without required constraint hit -> schedule_conflict
    overlap = classify_change(db, museum, {"start_hour": 18.0}, member.id)
    assert overlap.reason_code == "schedule_conflict"

    # 3. Booked item edit to open slot -> booked_item
    booked = classify_change(db, dinner, {"start_hour": 19.5}, member.id)
    assert booked.reason_code == "booked_item"

    # 4. Both required constraint (8.0 < earliest_hour 10.0) AND overlap with Early Coffee -> required_constraint (never masked!)
    both = classify_change(db, museum, {"start_hour": 8.0}, member.id)
    assert both.reason_code == "required_constraint"
    assert any(c.id == "required" and c.hit for c in both.checks)
