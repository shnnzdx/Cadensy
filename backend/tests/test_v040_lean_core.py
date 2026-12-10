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
