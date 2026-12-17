"""AS-02 real PostgreSQL state & lifecycle consistency tests.

Covers:
- BUG-03: Current Plan selection inconsistency in workspace_presence and scan_conflicts
- BUG-05: Invite idempotency replay lifecycle when invite is closed/expired and key is missing
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api import main as api
from app.db.models import (
    ActivationEvent,
    AuthSession,
    InviteLink,
    Plan,
    PlanItem,
    TimeCard,
    Trip,
    TripMembership,
    User,
)
from app.domain import auth
from app.domain.plans.current_plan import current_plan_for_trip
from app.domain.preferences import service as pref_service
from app.domain.trips import invite_lifecycle
from app.domain.trips.invite_hmac import (
    InviteHmacUnavailable,
    reset_invite_hmac_keyring_cache,
)
from app.domain.workspace_presence import (
    WorkspacePresenceError,
    list_active_presence,
    start_or_renew_presence,
)


_KEYRING_K1 = json.dumps(
    {
        "v": 1,
        "active_key_id": 1,
        "keys": {"1": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},
    }
)
_KEYRING_K2_ONLY = json.dumps(
    {
        "v": 1,
        "active_key_id": 2,
        "keys": {"2": "BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"},
    }
)


@pytest.fixture
def api_session(test_engine):
    """Per-test rolled-back PostgreSQL session for zero-pollution HTTP + domain tests."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, expire_on_commit=False, future=True)
    try:
        yield session
    finally:
        session.close()
        if transaction.is_active:
            transaction.rollback()
        connection.close()


@pytest.fixture
def client(api_session: Session, monkeypatch):
    factory = sessionmaker(
        bind=api_session.connection(),
        future=True,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    monkeypatch.setattr(api, "SessionLocal", factory)
    api.app.dependency_overrides[api.get_session] = lambda: api_session
    with TestClient(api.app) as test_client:
        yield test_client
    api.app.dependency_overrides.clear()


def _make_trip_and_members(db: Session, suffix: str = "1") -> dict:
    org_user = User(
        name=f"AS02 Org {suffix}",
        email=f"as02-org-{suffix}@example.test",
        password_hash=auth.hash_password("correct-horse"),
    )
    mem_user = User(
        name=f"AS02 Member {suffix}",
        email=f"as02-mem-{suffix}@example.test",
        password_hash=auth.hash_password("correct-horse"),
    )
    db.add_all((org_user, mem_user))
    db.flush()

    trip = Trip(
        name=f"AS02 Trip {suffix}",
        destination="Chicago",
        created_by_user_id=org_user.id,
    )
    db.add(trip)
    db.flush()

    org_m = TripMembership(
        trip_id=trip.id, user_id=org_user.id, role="organizer", status="joined"
    )
    mem_m = TripMembership(
        trip_id=trip.id, user_id=mem_user.id, role="participant", status="joined"
    )
    db.add_all((org_m, mem_m))
    db.flush()

    org_token = f"as02-org-tok-{suffix}"
    mem_token = f"as02-mem-tok-{suffix}"
    db.add_all(
        (
            AuthSession(
                user_id=org_user.id,
                token_hash=auth.token_hash(org_token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            ),
            AuthSession(
                user_id=mem_user.id,
                token_hash=auth.token_hash(mem_token),
                expires_at=datetime.now(timezone.utc) + timedelta(days=1),
            ),
        )
    )
    db.flush()
    return {
        "trip": trip,
        "org": org_m,
        "member": mem_m,
        "org_token": org_token,
        "mem_token": mem_token,
    }


def _add_plan_with_cards(
    db: Session,
    *,
    trip_id: str,
    plan_id: str | None = None,
    created_at: datetime,
    item_title: str,
    start_hour: float,
    settledness: str = "loose",
) -> tuple[Plan, PlanItem, TimeCard]:
    kwargs = {"trip_id": trip_id, "created_at": created_at}
    if plan_id is not None:
        kwargs["id"] = plan_id
    plan = Plan(**kwargs)
    db.add(plan)
    db.flush()

    item = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=date(2027, 6, 1),
        start_hour=start_hour,
        duration_min=90,
        title=item_title,
        place="Chicago",
        settledness=settledness,
    )
    time_card = TimeCard(
        plan_id=plan.id,
        day_index=1,
        day_date=date(2027, 6, 1),
        time_value=start_hour,
        position_key="a0",
    )
    db.add_all((item, time_card))
    db.flush()
    return plan, item, time_card


# ---------------------------------------------------------------------------
# BUG-03 — Current Plan Selection Inconsistency
# ---------------------------------------------------------------------------


def test_bug03_single_plan_and_no_plan_behavior(db: Session):
    fx = _make_trip_and_members(db, "single")
    trip, org = fx["trip"], fx["org"]
    now = datetime(2027, 6, 1, 12, 0, tzinfo=timezone.utc)

    # No plan: presence rejected, conflict scan empty.
    with pytest.raises(WorkspacePresenceError):
        list_active_presence(db, trip_id=trip.id, plan_id="missing-plan", now=now)
    c_row, conflicts = pref_service.add_constraint(
        db, org, kind="time_window", params={"latest_hour": 12.0}
    )
    assert conflicts == []

    # Single plan: presence and conflict scan work normally.
    plan, item, time_card = _add_plan_with_cards(
        db,
        trip_id=trip.id,
        created_at=now,
        item_title="Single Plan Afternoon",
        start_hour=15.0,
    )
    row = start_or_renew_presence(
        db,
        trip_id=trip.id,
        membership=org,
        plan_id=plan.id,
        session_id="tab-1",
        card_type="activity",
        card_id=item.id,
        activity_kind="editing",
        now=now,
    )
    assert row.plan_id == plan.id
    active = list_active_presence(db, trip_id=trip.id, plan_id=plan.id, now=now)
    assert len(active) == 1
    assert active[0]["card_id"] == item.id

    # Time card presence also works on single plan.
    start_or_renew_presence(
        db,
        trip_id=trip.id,
        membership=org,
        plan_id=plan.id,
        session_id="tab-2",
        card_type="time",
        card_id=time_card.id,
        activity_kind="moving",
        now=now,
    )
    assert len(list_active_presence(db, trip_id=trip.id, plan_id=plan.id, now=now)) == 2

    hits = pref_service.scan_conflicts(db, org, only=c_row)
    assert [h["item_id"] for h in hits] == [item.id]


def test_bug03_workspace_presence_uses_canonical_earliest_plan_and_rejects_later_plan(
    db: Session,
):
    fx = _make_trip_and_members(db, "presence-multi")
    trip, org = fx["trip"], fx["org"]
    t_early = datetime(2027, 6, 1, 10, 0, tzinfo=timezone.utc)
    t_late = datetime(2027, 6, 1, 12, 0, tzinfo=timezone.utc)

    # Insert later Plan first, canonical earliest Plan second.
    later_plan, later_item, later_time = _add_plan_with_cards(
        db,
        trip_id=trip.id,
        created_at=t_late,
        item_title="Later Non-Current Activity",
        start_hour=15.0,
    )
    canonical_plan, canonical_item, canonical_time = _add_plan_with_cards(
        db,
        trip_id=trip.id,
        created_at=t_early,
        item_title="Canonical Earliest Activity",
        start_hour=10.0,
    )
    assert current_plan_for_trip(db, trip.id).id == canonical_plan.id

    # Presence MUST accept the canonical current plan (start, renew, list).
    row = start_or_renew_presence(
        db,
        trip_id=trip.id,
        membership=org,
        plan_id=canonical_plan.id,
        session_id="sess-canon",
        card_type="activity",
        card_id=canonical_item.id,
        activity_kind="editing",
        now=t_late,
    )
    assert row.plan_id == canonical_plan.id
    active = list_active_presence(db, trip_id=trip.id, plan_id=canonical_plan.id, now=t_late)
    assert [a["card_id"] for a in active] == [canonical_item.id]

    # Presence MUST reject the later non-current plan.
    with pytest.raises(WorkspacePresenceError):
        start_or_renew_presence(
            db,
            trip_id=trip.id,
            membership=org,
            plan_id=later_plan.id,
            session_id="sess-later",
            card_type="activity",
            card_id=later_item.id,
            activity_kind="editing",
            now=t_late,
        )
    with pytest.raises(WorkspacePresenceError):
        list_active_presence(db, trip_id=trip.id, plan_id=later_plan.id, now=t_late)

    # Non-current plan's Activity and TimeCard MUST be rejected on canonical plan.
    with pytest.raises(WorkspacePresenceError):
        start_or_renew_presence(
            db,
            trip_id=trip.id,
            membership=org,
            plan_id=canonical_plan.id,
            session_id="sess-cross-card-act",
            card_type="activity",
            card_id=later_item.id,
            activity_kind="editing",
            now=t_late,
        )
    with pytest.raises(WorkspacePresenceError):
        start_or_renew_presence(
            db,
            trip_id=trip.id,
            membership=org,
            plan_id=canonical_plan.id,
            session_id="sess-cross-card-time",
            card_type="time",
            card_id=later_time.id,
            activity_kind="moving",
            now=t_late,
        )

    # Removed card and cross-trip protection remain intact.
    removed_item = PlanItem(
        plan_id=canonical_plan.id,
        day_index=1,
        day_date=date(2027, 6, 1),
        start_hour=11.0,
        title="Removed Card",
        place="Chicago",
        settledness="removed",
    )
    db.add(removed_item)
    db.flush()
    with pytest.raises(WorkspacePresenceError):
        start_or_renew_presence(
            db,
            trip_id=trip.id,
            membership=org,
            plan_id=canonical_plan.id,
            session_id="sess-removed",
            card_type="activity",
            card_id=removed_item.id,
            activity_kind="editing",
            now=t_late,
        )

    other_fx = _make_trip_and_members(db, "presence-other")
    with pytest.raises(WorkspacePresenceError):
        start_or_renew_presence(
            db,
            trip_id=trip.id,
            membership=other_fx["org"],
            plan_id=canonical_plan.id,
            session_id="sess-foreign",
            card_type="activity",
            card_id=canonical_item.id,
            activity_kind="editing",
            now=t_late,
        )


def test_bug03_scan_conflicts_selects_canonical_plan_despite_heap_order_and_excludes_removed(
    db: Session,
):
    """Insert later Plan first so unordered SELECT returns the wrong Plan in Postgres."""
    fx = _make_trip_and_members(db, "scan-multi")
    trip, org = fx["trip"], fx["org"]
    t_early = datetime(2027, 6, 1, 9, 0, tzinfo=timezone.utc)
    t_late = datetime(2027, 6, 1, 11, 0, tzinfo=timezone.utc)

    # Later Plan inserted FIRST (earlier heap tuple): has a late item at 16:00.
    _later_plan, later_item, _ = _add_plan_with_cards(
        db,
        trip_id=trip.id,
        created_at=t_late,
        item_title="Later Plan Conflicting Item",
        start_hour=16.0,
    )
    # Canonical earliest Plan inserted SECOND: has an early item at 9:00 and a removed 18:00 item.
    canonical_plan, canonical_item, _ = _add_plan_with_cards(
        db,
        trip_id=trip.id,
        created_at=t_early,
        item_title="Canonical Plan Morning Item",
        start_hour=9.0,
    )
    removed_conflict = PlanItem(
        plan_id=canonical_plan.id,
        day_index=1,
        day_date=date(2027, 6, 1),
        start_hour=18.0,
        duration_min=90,
        title="Canonical Removed Late Item",
        place="Chicago",
        settledness="removed",
    )
    db.add(removed_conflict)
    db.flush()

    assert current_plan_for_trip(db, trip.id).id == canonical_plan.id
    facts_rev_before = trip.planning_facts_revision

    # Constraint latest_hour=12.0 would conflict with later_item (16:00) and removed_conflict (18:00),
    # but NOT with canonical_item (9:00).
    c_row, conflicts = pref_service.add_constraint(
        db, org, kind="time_window", params={"latest_hour": 12.0}
    )
    assert conflicts == [], f"Scanned non-canonical or removed item: {conflicts}"

    # Now add a canonical late item at 15:00 and verify scan_conflicts hits ONLY canonical plan.
    canonical_late = PlanItem(
        plan_id=canonical_plan.id,
        day_index=1,
        day_date=date(2027, 6, 1),
        start_hour=15.0,
        duration_min=90,
        title="Canonical Plan Afternoon Item",
        place="Chicago",
        settledness="loose",
    )
    db.add(canonical_late)
    db.flush()

    hits = pref_service.scan_conflicts(db, org, only=c_row)
    assert [h["item_id"] for h in hits] == [canonical_late.id]
    assert all(h["item_id"] != later_item.id for h in hits)
    assert trip.planning_facts_revision == facts_rev_before
    assert db.get(PlanItem, canonical_late.id).start_hour == 15.0


def test_bug03_same_created_at_follows_plan_id_tie_breaker(db: Session):
    fx = _make_trip_and_members(db, "tiebreak")
    trip, org = fx["trip"], fx["org"]
    same_ts = datetime(2027, 6, 1, 10, 0, tzinfo=timezone.utc)

    # Insert larger ID first, smaller ID second with identical created_at.
    plan_z, item_z, _ = _add_plan_with_cards(
        db,
        trip_id=trip.id,
        plan_id="zzzzzzzzzzzzzzzzzzzzzzzzzzzz0002",
        created_at=same_ts,
        item_title="Plan Z Afternoon",
        start_hour=16.0,
    )
    plan_a, item_a, _ = _add_plan_with_cards(
        db,
        trip_id=trip.id,
        plan_id="aaaaaaaaaaaaaaaaaaaaaaaaaaaa0001",
        created_at=same_ts,
        item_title="Plan A Morning",
        start_hour=9.0,
    )
    assert current_plan_for_trip(db, trip.id).id == plan_a.id

    # Workspace presence selects plan_a and rejects plan_z.
    row = start_or_renew_presence(
        db,
        trip_id=trip.id,
        membership=org,
        plan_id=plan_a.id,
        session_id="sess-tie",
        card_type="activity",
        card_id=item_a.id,
        activity_kind="editing",
        now=same_ts,
    )
    assert row.plan_id == plan_a.id
    with pytest.raises(WorkspacePresenceError):
        start_or_renew_presence(
            db,
            trip_id=trip.id,
            membership=org,
            plan_id=plan_z.id,
            session_id="sess-tie-z",
            card_type="activity",
            card_id=item_z.id,
            activity_kind="editing",
            now=same_ts,
        )

    # scan_conflicts selects plan_a (9:00, no conflict with latest_hour=12.0), not plan_z (16:00).
    _, conflicts = pref_service.add_constraint(
        db, org, kind="time_window", params={"latest_hour": 12.0}
    )
    assert conflicts == []


# ---------------------------------------------------------------------------
# BUG-05 — Invite Idempotency Replay Lifecycle
# ---------------------------------------------------------------------------


def _set_keyring(monkeypatch, raw_json: str | None) -> None:
    if raw_json is None:
        monkeypatch.delenv("CADENSY_INVITE_HMAC_KEY", raising=False)
    else:
        monkeypatch.setenv("CADENSY_INVITE_HMAC_KEY", raw_json)
    reset_invite_hmac_keyring_cache()


def test_bug05_active_invite_replay_with_available_and_missing_key(
    api_session: Session, client: TestClient, monkeypatch
):
    _set_keyring(monkeypatch, _KEYRING_K1)
    try:
        fx = _make_trip_and_members(api_session, "inv-active")
        trip = fx["trip"]
        headers = {
            "Authorization": f"Bearer {fx['org_token']}",
            "X-Trip-Id": trip.id,
        }

        # Ensure initial invite, then explicit replace with Idempotency-Key.
        r_ensure = client.post(f"/api/trips/{trip.id}/invite", headers=headers)
        assert r_ensure.status_code == 200
        assert r_ensure.headers.get("cache-control") == "no-store"

        key_headers = {**headers, "Idempotency-Key": "as02-replace-active-1"}
        r1 = client.post(f"/api/trips/{trip.id}/invite/replace", headers=key_headers)
        assert r1.status_code == 200
        assert r1.headers.get("cache-control") == "no-store"
        body1 = r1.json()
        assert body1["status"] == "active_hmac"
        assert body1["idempotent_replay"] is False
        assert body1["token"]

        invite_count_before = api_session.scalar(
            select(func.count()).select_from(InviteLink).where(InviteLink.trip_id == trip.id)
        )
        analytics_before = api_session.scalar(
            select(func.count())
            .select_from(ActivationEvent)
            .where(
                ActivationEvent.trip_id == trip.id,
                ActivationEvent.event_name == "invite_created",
            )
        )

        # Replay with key available returns same invite and token without minting.
        r2 = client.post(f"/api/trips/{trip.id}/invite/replace", headers=key_headers)
        assert r2.status_code == 200
        assert r2.headers.get("cache-control") == "no-store"
        body2 = r2.json()
        assert body2["status"] == "active_hmac"
        assert body2["idempotent_replay"] is True
        assert body2["invite_id"] == body1["invite_id"]
        assert body2["token"] == body1["token"]
        assert (
            api_session.scalar(
                select(func.count()).select_from(InviteLink).where(InviteLink.trip_id == trip.id)
            )
            == invite_count_before
        )
        assert (
            api_session.scalar(
                select(func.count())
                .select_from(ActivationEvent)
                .where(
                    ActivationEvent.trip_id == trip.id,
                    ActivationEvent.event_name == "invite_created",
                )
            )
            == analytics_before
        )

        # Active invite + missing key MUST still fail closed with 503 InviteHmacUnavailable.
        _set_keyring(monkeypatch, _KEYRING_K2_ONLY)
        r3 = client.post(f"/api/trips/{trip.id}/invite/replace", headers=key_headers)
        assert r3.status_code == 503
        assert r3.json()["detail"] == "invite_hmac_unavailable"
    finally:
        _set_keyring(monkeypatch, _KEYRING_K1)


def test_bug05_early_expired_replay_with_missing_key_returns_lifecycle_without_token(
    api_session: Session, client: TestClient, monkeypatch
):
    """Unrevoked live row + final_plan_approved_at set + missing key -> early_expired (no 503)."""
    _set_keyring(monkeypatch, _KEYRING_K1)
    try:
        fx = _make_trip_and_members(api_session, "inv-early")
        trip = fx["trip"]
        headers = {
            "Authorization": f"Bearer {fx['org_token']}",
            "X-Trip-Id": trip.id,
        }
        assert client.post(f"/api/trips/{trip.id}/invite", headers=headers).status_code == 200

        key_headers = {**headers, "Idempotency-Key": "as02-replace-early-1"}
        r1 = client.post(f"/api/trips/{trip.id}/invite/replace", headers=key_headers)
        assert r1.status_code == 200
        invite_id = r1.json()["invite_id"]
        prior_row = api_session.get(InviteLink, invite_id)
        assert prior_row.revoked_at is None
        orig_expires = prior_row.expires_at

        # Close invite via final_plan_approved_at while leaving live row unrevoked.
        trip.final_plan_approved_at = datetime.now(timezone.utc)
        api_session.flush()

        invite_count_before = api_session.scalar(
            select(func.count()).select_from(InviteLink).where(InviteLink.trip_id == trip.id)
        )
        analytics_before = api_session.scalar(
            select(func.count())
            .select_from(ActivationEvent)
            .where(
                ActivationEvent.trip_id == trip.id,
                ActivationEvent.event_name == "invite_created",
            )
        )

        # Remove key 1 from keyring: replay must NOT attempt token derivation or return 503.
        _set_keyring(monkeypatch, _KEYRING_K2_ONLY)
        r_replay = client.post(f"/api/trips/{trip.id}/invite/replace", headers=key_headers)
        assert r_replay.status_code == 200, r_replay.text
        assert r_replay.headers.get("cache-control") == "no-store"
        body = r_replay.json()
        assert body["status"] == "early_expired"
        assert body["idempotent_replay"] is True
        assert body["can_replace"] is False
        assert body["can_create"] is False
        assert body["invite_id"] is None
        assert "token" not in body

        # No new invite row, expiry unchanged, no extra invite_created analytics.
        assert (
            api_session.scalar(
                select(func.count()).select_from(InviteLink).where(InviteLink.trip_id == trip.id)
            )
            == invite_count_before
        )
        assert api_session.get(InviteLink, invite_id).expires_at == orig_expires
        assert (
            api_session.scalar(
                select(func.count())
                .select_from(ActivationEvent)
                .where(
                    ActivationEvent.trip_id == trip.id,
                    ActivationEvent.event_name == "invite_created",
                )
            )
            == analytics_before
        )
    finally:
        _set_keyring(monkeypatch, _KEYRING_K1)


def test_bug05_window_expired_replay_with_missing_key_returns_lifecycle_without_token(
    api_session: Session, client: TestClient, monkeypatch
):
    """Unrevoked live row + controlled clock past 180d window + missing key -> window_expired."""
    _set_keyring(monkeypatch, _KEYRING_K1)
    t0 = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(invite_lifecycle, "_now", lambda: t0)
    try:
        fx = _make_trip_and_members(api_session, "inv-window")
        trip = fx["trip"]
        headers = {
            "Authorization": f"Bearer {fx['org_token']}",
            "X-Trip-Id": trip.id,
        }
        assert client.post(f"/api/trips/{trip.id}/invite", headers=headers).status_code == 200

        key_headers = {**headers, "Idempotency-Key": "as02-replace-window-1"}
        r1 = client.post(f"/api/trips/{trip.id}/invite/replace", headers=key_headers)
        assert r1.status_code == 200
        invite_id = r1.json()["invite_id"]
        orig_expires = api_session.get(InviteLink, invite_id).expires_at

        invite_count_before = api_session.scalar(
            select(func.count()).select_from(InviteLink).where(InviteLink.trip_id == trip.id)
        )
        analytics_before = api_session.scalar(
            select(func.count())
            .select_from(ActivationEvent)
            .where(
                ActivationEvent.trip_id == trip.id,
                ActivationEvent.event_name == "invite_created",
            )
        )

        # Advance controlled clock past 180-day window and remove key 1.
        monkeypatch.setattr(
            invite_lifecycle, "_now", lambda: t0 + timedelta(days=181)
        )
        _set_keyring(monkeypatch, _KEYRING_K2_ONLY)

        r_replay = client.post(f"/api/trips/{trip.id}/invite/replace", headers=key_headers)
        assert r_replay.status_code == 200, r_replay.text
        assert r_replay.headers.get("cache-control") == "no-store"
        body = r_replay.json()
        assert body["status"] == "window_expired"
        assert body["idempotent_replay"] is True
        assert body["can_replace"] is False
        assert body["can_create"] is False
        assert body["invite_id"] is None
        assert "token" not in body

        assert (
            api_session.scalar(
                select(func.count()).select_from(InviteLink).where(InviteLink.trip_id == trip.id)
            )
            == invite_count_before
        )
        assert api_session.get(InviteLink, invite_id).expires_at == orig_expires
        assert (
            api_session.scalar(
                select(func.count())
                .select_from(ActivationEvent)
                .where(
                    ActivationEvent.trip_id == trip.id,
                    ActivationEvent.event_name == "invite_created",
                )
            )
            == analytics_before
        )
    finally:
        _set_keyring(monkeypatch, _KEYRING_K1)


def test_bug05_superseded_key_replay_and_auth_isolation_preserved(
    api_session: Session, client: TestClient, monkeypatch
):
    _set_keyring(monkeypatch, _KEYRING_K1)
    try:
        fx = _make_trip_and_members(api_session, "inv-superseded")
        other_fx = _make_trip_and_members(api_session, "inv-foreign")
        trip = fx["trip"]
        headers = {
            "Authorization": f"Bearer {fx['org_token']}",
            "X-Trip-Id": trip.id,
        }
        assert client.post(f"/api/trips/{trip.id}/invite", headers=headers).status_code == 200

        # Replace #1 with key-A, then Replace #2 with key-B.
        r_a = client.post(
            f"/api/trips/{trip.id}/invite/replace",
            headers={**headers, "Idempotency-Key": "as02-key-a"},
        )
        r_b = client.post(
            f"/api/trips/{trip.id}/invite/replace",
            headers={**headers, "Idempotency-Key": "as02-key-b"},
        )
        assert r_a.status_code == 200 and r_b.status_code == 200
        assert r_b.json()["invite_id"] != r_a.json()["invite_id"]

        # Replaying superseded key-A returns current live snapshot (B) with idempotent_replay=True.
        r_replay_a = client.post(
            f"/api/trips/{trip.id}/invite/replace",
            headers={**headers, "Idempotency-Key": "as02-key-a"},
        )
        assert r_replay_a.status_code == 200
        assert r_replay_a.headers.get("cache-control") == "no-store"
        assert r_replay_a.json()["idempotent_replay"] is True
        assert r_replay_a.json()["invite_id"] == r_b.json()["invite_id"]
        assert r_replay_a.json()["token"] == r_b.json()["token"]

        # Non-organizer participant is rejected (403).
        r_non_org = client.post(
            f"/api/trips/{trip.id}/invite/replace",
            headers={
                "Authorization": f"Bearer {fx['mem_token']}",
                "X-Trip-Id": trip.id,
                "Idempotency-Key": "as02-key-a",
            },
        )
        assert r_non_org.status_code == 403

        # Cross-trip organizer is rejected (403).
        r_foreign = client.post(
            f"/api/trips/{trip.id}/invite/replace",
            headers={
                "Authorization": f"Bearer {other_fx['org_token']}",
                "X-Trip-Id": other_fx["trip"].id,
                "Idempotency-Key": "as02-key-a",
            },
        )
        assert r_foreign.status_code == 403
    finally:
        _set_keyring(monkeypatch, _KEYRING_K1)
