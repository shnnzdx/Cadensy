"""AS-01 real PostgreSQL authorization and transaction-integrity tests.

Covers:
- BUG-01: Membership resurrection race (save_mine vs remove/quarantine)
- BUG-02: Constraint authorization race (add/update/delete vs remove/quarantine)
- BUG-04: Concurrent first preference submission (SELECT-then-INSERT race)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from threading import Barrier, BrokenBarrierError, Event, Thread

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.api import main as api
from app.db.models import (
    ActivationEvent,
    AuthSession,
    GuestSession,
    MemberConstraint,
    MemberConstraintPrivate,
    MutationIdempotency,
    Plan,
    PlanItem,
    Preference,
    Trip,
    TripMembership,
    User,
)
from app.domain import auth
from app.domain.preferences import service as pref_service
from app.domain.transactions import (
    CredentialProof,
    MembershipNotAuthorized,
    PreliminaryActorScope,
    membership_quarantine,
)
from app.domain.transactions.membership_remove import (
    ProtectedMembershipRemove,
    execute_protected_membership_remove,
)


_seeded_records: list[tuple[tuple[str, ...], tuple[str, ...]]] = []


@pytest.fixture(autouse=True)
def _cleanup_seeded_as01_rows(test_engine):
    yield
    if not _seeded_records:
        return
    factory = _factory(test_engine)
    with factory.begin() as db:
        while _seeded_records:
            trip_ids, user_ids = _seeded_records.pop()
            membership_ids = db.scalars(
                select(TripMembership.id).where(TripMembership.trip_id.in_(trip_ids))
            ).all()
            plan_ids = db.scalars(
                select(Plan.id).where(Plan.trip_id.in_(trip_ids))
            ).all()
            if membership_ids:
                constraint_ids = db.scalars(
                    select(MemberConstraint.id).where(
                        MemberConstraint.trip_membership_id.in_(membership_ids)
                    )
                ).all()
                if constraint_ids:
                    db.execute(
                        delete(MemberConstraintPrivate).where(
                            MemberConstraintPrivate.constraint_id.in_(constraint_ids)
                        )
                    )
                    db.execute(
                        delete(MemberConstraint).where(
                            MemberConstraint.id.in_(constraint_ids)
                        )
                    )
                db.execute(
                    delete(Preference).where(
                        Preference.trip_membership_id.in_(membership_ids)
                    )
                )
                db.execute(
                    delete(GuestSession).where(
                        GuestSession.membership_id.in_(membership_ids)
                    )
                )
            db.execute(
                delete(ActivationEvent).where(ActivationEvent.trip_id.in_(trip_ids))
            )
            db.execute(
                delete(MutationIdempotency).where(
                    MutationIdempotency.trip_id.in_(trip_ids)
                )
            )
            if plan_ids:
                db.execute(delete(PlanItem).where(PlanItem.plan_id.in_(plan_ids)))
                db.execute(delete(Plan).where(Plan.id.in_(plan_ids)))
            if membership_ids:
                db.execute(
                    delete(TripMembership).where(TripMembership.id.in_(membership_ids))
                )
            db.execute(delete(Trip).where(Trip.id.in_(trip_ids)))
            db.execute(delete(AuthSession).where(AuthSession.user_id.in_(user_ids)))
            db.execute(delete(User).where(User.id.in_(user_ids)))


def _factory(engine):
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _seed_two_trips(engine):
    """Create isolated committed fixtures on real PostgreSQL for multi-session tests."""
    factory = _factory(engine)
    stamp = datetime.now(timezone.utc).timestamp()
    org_token = f"as01-org-{stamp}"
    member_token = f"as01-mem-{stamp}"
    other_token = f"as01-other-{stamp}"
    guest_token = f"gst-as01-{stamp}"

    with factory.begin() as db:
        org_user = User(
            name="AS01 Organizer",
            email=f"as01-org-{stamp}@example.test",
            password_hash=auth.hash_password("correct-horse"),
        )
        member_user = User(
            name="AS01 Member",
            email=f"as01-mem-{stamp}@example.test",
            password_hash=auth.hash_password("correct-horse"),
        )
        other_user = User(
            name="AS01 Other",
            email=f"as01-other-{stamp}@example.test",
            password_hash=auth.hash_password("correct-horse"),
        )
        db.add_all((org_user, member_user, other_user))
        db.flush()

        trip = Trip(
            name="AS01 Primary Trip",
            destination="Chicago",
            created_by_user_id=org_user.id,
        )
        other_trip = Trip(
            name="AS01 Foreign Trip",
            destination="Tokyo",
            created_by_user_id=other_user.id,
        )
        db.add_all((trip, other_trip))
        db.flush()

        org_m = TripMembership(
            trip_id=trip.id,
            user_id=org_user.id,
            role="organizer",
            status="joined",
        )
        member_m = TripMembership(
            trip_id=trip.id,
            user_id=member_user.id,
            role="participant",
            status="joined",
        )
        other_m = TripMembership(
            trip_id=trip.id,
            user_id=other_user.id,
            role="participant",
            status="joined",
        )
        guest_m = TripMembership(
            trip_id=trip.id,
            guest_display_name="AS01 Guest",
            role="participant",
            status="joined",
        )
        foreign_m = TripMembership(
            trip_id=other_trip.id,
            user_id=other_user.id,
            role="organizer",
            status="joined",
        )
        plan = Plan(trip_id=trip.id)
        db.add_all((org_m, member_m, other_m, guest_m, foreign_m, plan))
        db.flush()

        item = PlanItem(
            plan_id=plan.id,
            day_index=1,
            day_date=datetime(2027, 5, 1).date(),
            start_hour=10.0,
            title="Art Institute",
            place="Chicago",
        )
        db.add(item)
        db.add_all(
            (
                AuthSession(
                    user_id=org_user.id,
                    token_hash=auth.token_hash(org_token),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                ),
                AuthSession(
                    user_id=member_user.id,
                    token_hash=auth.token_hash(member_token),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                ),
                AuthSession(
                    user_id=other_user.id,
                    token_hash=auth.token_hash(other_token),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                ),
                GuestSession(
                    membership_id=guest_m.id,
                    trip_id=trip.id,
                    token_hash=auth.token_hash(guest_token),
                    expires_at=datetime.now(timezone.utc) + timedelta(days=1),
                ),
            )
        )
        db.flush()
        _seeded_records.append(
            ((trip.id, other_trip.id), (org_user.id, member_user.id, other_user.id))
        )
        return {
            "factory": factory,
            "trip_id": trip.id,
            "other_trip_id": other_trip.id,
            "plan_id": plan.id,
            "org_user_id": org_user.id,
            "org_m_id": org_m.id,
            "member_user_id": member_user.id,
            "member_m_id": member_m.id,
            "other_m_id": other_m.id,
            "guest_m_id": guest_m.id,
            "foreign_m_id": foreign_m.id,
            "org_token": org_token,
            "member_token": member_token,
            "other_token": other_token,
            "guest_token": guest_token,
        }


def _remove_member(fx: dict, target_membership_id: str, key: str) -> None:
    with fx["factory"]() as db:
        rev = db.scalar(select(Trip.planning_facts_revision).where(Trip.id == fx["trip_id"]))
    execute_protected_membership_remove(
        session_factory=fx["factory"],
        scope=PreliminaryActorScope(
            trip_id=fx["trip_id"],
            membership_id=fx["org_m_id"],
            credential_kind="account",
            expected_user_id=fx["org_user_id"],
        ),
        credential=CredentialProof.from_bearer_token(fx["org_token"]),
        command=ProtectedMembershipRemove(
            membership_id=target_membership_id,
            idempotency_key=key,
            expected_trip_facts_revision=rev,
        ),
    )


def _quarantine_member(fx: dict, target_membership_id: str, key: str) -> None:
    with fx["factory"]() as db:
        rev = db.scalar(select(Trip.planning_facts_revision).where(Trip.id == fx["trip_id"]))
    membership_quarantine.execute_protected_membership_quarantine(
        session_factory=fx["factory"],
        scope=PreliminaryActorScope(
            trip_id=fx["trip_id"],
            membership_id=fx["org_m_id"],
            credential_kind="account",
            expected_user_id=fx["org_user_id"],
        ),
        credential=CredentialProof.from_bearer_token(fx["org_token"]),
        command=membership_quarantine.ProtectedMembershipQuarantine(
            membership_id=target_membership_id,
            reason="organizer_emergency",
            idempotency_key=key,
            expected_trip_facts_revision=rev,
        ),
    )


# ---------------------------------------------------------------------------
# Test Group A — Authorization & Membership Resurrection Race (BUG-01)
# ---------------------------------------------------------------------------


def test_group_a_active_account_and_guest_can_save_preferences(test_engine):
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    with factory.begin() as db:
        account_m = db.get(TripMembership, fx["member_m_id"])
        result = pref_service.save_mine(
            db, account_m, pref_service.PreferenceData(ideal_budget=300, maximum_budget=500, hard_constraints_confirmation="none")
        )
        assert result["submitted"] is True
        assert result["preference"]["ideal_budget"] == 300

    with factory.begin() as db:
        guest_m = db.get(TripMembership, fx["guest_m_id"])
        result = pref_service.save_mine(
            db, guest_m, pref_service.PreferenceData(ideal_budget=150, maximum_budget=250, hard_constraints_confirmation="none")
        )
        assert result["submitted"] is True
        assert result["preference"]["ideal_budget"] == 150


def test_bug01_removed_member_delayed_save_does_not_resurrect_membership(test_engine):
    """Two independent PostgreSQL sessions: removal commits after member read."""
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    # Session A loads active membership (as current_membership does pre-lock).
    with factory() as session_a:
        stale_member = session_a.get(TripMembership, fx["member_m_id"])
        assert stale_member is not None
        assert stale_member.status == "joined"

        # Session B commits organizer removal while Session A holds stale ORM row.
        _remove_member(fx, fx["member_m_id"], "as01-remove-before-save-1")

        # Session A attempts to save preferences using stale membership object.
        with pytest.raises(MembershipNotAuthorized):
            pref_service.save_mine(
                session_a,
                stale_member,
                pref_service.PreferenceData(ideal_budget=400, maximum_budget=600, hard_constraints_confirmation="none"),
            )
        session_a.rollback()

    # Authoritative DB state must remain removed with zero partial writes.
    with factory() as verify_db:
        member = verify_db.get(TripMembership, fx["member_m_id"])
        assert member.status == "removed"
        assert (
            verify_db.scalar(
                select(Preference).where(Preference.trip_membership_id == fx["member_m_id"])
            )
            is None
        )
        assert (
            verify_db.scalar(
                select(ActivationEvent).where(
                    ActivationEvent.membership_id == fx["member_m_id"],
                    ActivationEvent.event_name == "preferences_submitted",
                )
            )
            is None
        )


def test_bug01_quarantined_member_delayed_save_is_rejected(test_engine):
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    with factory() as session_a:
        stale_member = session_a.get(TripMembership, fx["member_m_id"])
        assert stale_member.quarantined_at is None

        _quarantine_member(fx, fx["member_m_id"], "as01-quarantine-before-save-1")

        with pytest.raises(MembershipNotAuthorized):
            pref_service.save_mine(
                session_a,
                stale_member,
                pref_service.PreferenceData(ideal_budget=400, maximum_budget=600, hard_constraints_confirmation="none"),
            )
        session_a.rollback()

    with factory() as verify_db:
        member = verify_db.get(TripMembership, fx["member_m_id"])
        assert member.quarantined_at is not None
        assert member.status == "joined"
        assert (
            verify_db.scalar(
                select(Preference).where(Preference.trip_membership_id == fx["member_m_id"])
            )
            is None
        )
        assert (
            verify_db.scalar(
                select(ActivationEvent).where(
                    ActivationEvent.membership_id == fx["member_m_id"],
                    ActivationEvent.event_name == "preferences_submitted",
                )
            )
            is None
        )


def test_bug01_both_commit_orders_prevent_resurrection(test_engine):
    """Order 1: removal commits while save waits on Trip lock.
    Order 2: save commits first, then removal commits -> final status is removed.
    """
    # Order 1: save waits behind a Trip FOR UPDATE transaction that commits removal.
    fx1 = _seed_two_trips(test_engine)
    factory1 = fx1["factory"]
    trip_locked = Event()
    save_started = Event()
    save_outcome: list[object] = []

    def organizer_remove_tx():
        with factory1.begin() as db:
            db.scalar(select(Trip).where(Trip.id == fx1["trip_id"]).with_for_update())
            trip_locked.set()
            save_started.wait(timeout=5)
            # Mark removed under the Trip lock (same state transition as remove_membership).
            target = db.scalar(
                select(TripMembership)
                .where(TripMembership.id == fx1["member_m_id"])
                .with_for_update()
            )
            target.status = "removed"
            db.flush()

    def member_save_tx():
        with factory1() as db:
            stale = db.get(TripMembership, fx1["member_m_id"])
            trip_locked.wait(timeout=5)
            save_started.set()
            try:
                pref_service.save_mine(
                    db, stale, pref_service.PreferenceData(ideal_budget=100, maximum_budget=200, hard_constraints_confirmation="none")
                )
                db.commit()
                save_outcome.append("committed")
            except Exception as exc:
                db.rollback()
                save_outcome.append(exc)

    t1 = Thread(target=organizer_remove_tx)
    t2 = Thread(target=member_save_tx)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert len(save_outcome) == 1
    assert isinstance(save_outcome[0], MembershipNotAuthorized), save_outcome
    with factory1() as db:
        assert db.get(TripMembership, fx1["member_m_id"]).status == "removed"
        assert (
            db.scalar(
                select(Preference).where(Preference.trip_membership_id == fx1["member_m_id"])
            )
            is None
        )

    # Order 2: save commits first, then organizer removes -> final state is removed.
    fx2 = _seed_two_trips(test_engine)
    factory2 = fx2["factory"]
    with factory2.begin() as db:
        m = db.get(TripMembership, fx2["member_m_id"])
        pref_service.save_mine(
            db, m, pref_service.PreferenceData(ideal_budget=100, maximum_budget=200, hard_constraints_confirmation="none")
        )
    _remove_member(fx2, fx2["member_m_id"], "as01-remove-after-save-1")
    with factory2() as db:
        assert db.get(TripMembership, fx2["member_m_id"]).status == "removed"


# ---------------------------------------------------------------------------
# Test Group B — Constraint Mutation Authorization Race (BUG-02)
# ---------------------------------------------------------------------------


def test_bug02_removed_member_delayed_constraint_mutations_are_rejected(test_engine):
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    # Seed one existing constraint while member is still active.
    with factory.begin() as db:
        active_m = db.get(TripMembership, fx["member_m_id"])
        existing, _ = pref_service.add_constraint(
            db,
            active_m,
            kind="time_window",
            params={"earliest_hour": 9.0},
            original_text="Private morning note",
        )
        existing_id = existing.id
        plan = db.get(Plan, fx["plan_id"])
        plan.needs_refresh = False

    # Three independent sessions load active membership BEFORE removal commits.
    with factory() as s_add, factory() as s_upd, factory() as s_del:
        stale_add = s_add.get(TripMembership, fx["member_m_id"])
        stale_upd = s_upd.get(TripMembership, fx["member_m_id"])
        stale_del = s_del.get(TripMembership, fx["member_m_id"])
        assert stale_add.status == "joined"

        _remove_member(fx, fx["member_m_id"], "as01-remove-before-constraint-1")

        with pytest.raises(MembershipNotAuthorized):
            pref_service.add_constraint(
                s_add,
                stale_add,
                kind="dietary",
                params={"required_tags": ["vegan"]},
                original_text="Should not persist",
            )
        s_add.rollback()

        with pytest.raises(MembershipNotAuthorized):
            pref_service.update_constraint(
                s_upd, stale_upd, existing_id, params={"earliest_hour": 11.0}
            )
        s_upd.rollback()

        with pytest.raises(MembershipNotAuthorized):
            pref_service.delete_constraint(s_del, stale_del, existing_id)
        s_del.rollback()

    # Verify zero partial persistence: only original constraint exists, unchanged, needs_refresh False.
    with factory() as verify_db:
        rows = verify_db.scalars(
            select(MemberConstraint).where(
                MemberConstraint.trip_membership_id == fx["member_m_id"]
            )
        ).all()
        assert len(rows) == 1
        assert rows[0].id == existing_id
        assert rows[0].params == {"earliest_hour": 9.0}
        priv = verify_db.get(MemberConstraintPrivate, existing_id)
        assert priv is not None and priv.original_text == "Private morning note"
        assert verify_db.get(Plan, fx["plan_id"]).needs_refresh is False


def test_bug02_quarantined_member_delayed_constraint_mutations_are_rejected(test_engine):
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    with factory.begin() as db:
        active_m = db.get(TripMembership, fx["member_m_id"])
        existing, _ = pref_service.add_constraint(
            db,
            active_m,
            kind="walk_limit",
            params={"max_km_per_day": 5.0},
            original_text="Knee recovery",
        )
        existing_id = existing.id
        db.get(Plan, fx["plan_id"]).needs_refresh = False

    with factory() as s_add, factory() as s_upd, factory() as s_del:
        stale_add = s_add.get(TripMembership, fx["member_m_id"])
        stale_upd = s_upd.get(TripMembership, fx["member_m_id"])
        stale_del = s_del.get(TripMembership, fx["member_m_id"])
        assert stale_add.quarantined_at is None

        _quarantine_member(fx, fx["member_m_id"], "as01-quarantine-before-constraint-1")

        with pytest.raises(MembershipNotAuthorized):
            pref_service.add_constraint(
                s_add, stale_add, kind="avoid_tag", params={"tags": ["crowds"]}
            )
        s_add.rollback()

        with pytest.raises(MembershipNotAuthorized):
            pref_service.update_constraint(
                s_upd, stale_upd, existing_id, params={"max_km_per_day": 2.0}
            )
        s_upd.rollback()

        with pytest.raises(MembershipNotAuthorized):
            pref_service.delete_constraint(s_del, stale_del, existing_id)
        s_del.rollback()

    with factory() as verify_db:
        rows = verify_db.scalars(
            select(MemberConstraint).where(
                MemberConstraint.trip_membership_id == fx["member_m_id"]
            )
        ).all()
        assert len(rows) == 1
        assert rows[0].params == {"max_km_per_day": 5.0}
        assert verify_db.get(Plan, fx["plan_id"]).needs_refresh is False


def test_bug02_cross_trip_and_other_member_constraint_access_rejected(test_engine):
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    with factory.begin() as db:
        member = db.get(TripMembership, fx["member_m_id"])
        secret = "Private medical reason"
        row, _ = pref_service.add_constraint(
            db,
            member,
            kind="dietary",
            params={"required_tags": ["gluten_free"]},
            original_text=secret,
        )
        cid = row.id

    # Same-trip other member and cross-trip foreign member both get NotYours without leakage.
    for attacker_id in (fx["other_m_id"], fx["foreign_m_id"]):
        with factory() as db:
            attacker = db.get(TripMembership, attacker_id)
            with pytest.raises(pref_service.NotYours) as upd_exc:
                pref_service.update_constraint(
                    db, attacker, cid, params={"required_tags": ["vegan"]}
                )
            assert secret not in str(upd_exc.value)
            with pytest.raises(pref_service.NotYours) as del_exc:
                pref_service.delete_constraint(db, attacker, cid)
            assert secret not in str(del_exc.value)
            db.rollback()


def test_bug01_bug02_http_endpoints_map_membership_not_authorized_to_403(test_engine):
    """Verify HTTP boundary returns 403 when authorization fails mid-request."""
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    with factory.begin() as db:
        m = db.get(TripMembership, fx["member_m_id"])
        c, _ = pref_service.add_constraint(
            db, m, kind="time_window", params={"earliest_hour": 9.0}
        )
        cid = c.id

    def override_session():
        with factory() as s:
            yield s

    def stale_member_dep():
        # Return an active-looking membership instance after DB row is already removed.
        return TripMembership(
            id=fx["member_m_id"],
            trip_id=fx["trip_id"],
            user_id=fx["member_user_id"],
            role="participant",
            status="joined",
            quarantined_at=None,
        )

    _remove_member(fx, fx["member_m_id"], "as01-http-403-check")

    api.app.dependency_overrides[api.get_session] = override_session
    api.app.dependency_overrides[api.current_membership] = stale_member_dep
    try:
        client = TestClient(api.app)
        r_pref = client.put(
            f"/api/trips/{fx['trip_id']}/preferences/me",
            json={"ideal_budget": 100, "maximum_budget": 200},
        )
        assert r_pref.status_code == 403, r_pref.text

        r_add = client.post(
            f"/api/trips/{fx['trip_id']}/constraints",
            json={"kind": "dietary", "params": {"required_tags": ["vegan"]}},
        )
        assert r_add.status_code == 403, r_add.text

        r_patch = client.patch(
            f"/api/constraints/{cid}",
            json={"params": {"earliest_hour": 10.0}},
        )
        assert r_patch.status_code == 403, r_patch.text

        r_del = client.delete(f"/api/constraints/{cid}")
        assert r_del.status_code == 403, r_del.text
    finally:
        api.app.dependency_overrides.clear()


# ---------------------------------------------------------------------------
# Test Group C — Concurrent First Preference Submission (BUG-04)
# ---------------------------------------------------------------------------


def test_bug04_concurrent_first_preference_submission_is_race_safe(test_engine):
    """Two independent PostgreSQL sessions submit first preferences concurrently.

    A cursor hook synchronizes both sessions right after SELECT preference
    (with a short timeout so serialized post-fix runs do not block). Before the
    fix, both sessions observe no Preference and collide on uq_trip_membership_id.
    After the fix, the membership row lock serializes them cleanly.
    """
    fx = _seed_two_trips(test_engine)
    factory = fx["factory"]

    start_barrier = Barrier(2)
    select_pref_barrier = Barrier(2)
    results: list[dict] = []
    errors: list[Exception] = []

    def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        sql = " ".join(statement.lower().split())
        if sql.startswith("select preference.id") and "trip_membership_id" in sql:
            try:
                select_pref_barrier.wait(timeout=0.35)
            except BrokenBarrierError:
                pass

    event.listen(test_engine, "after_cursor_execute", _after_cursor_execute)
    try:

        def worker(ideal: float, maximum: float):
            with factory() as db:
                member = db.get(TripMembership, fx["member_m_id"])
                start_barrier.wait(timeout=5)
                try:
                    res = pref_service.save_mine(
                        db,
                        member,
                        pref_service.PreferenceData(
                            ideal_budget=ideal,
                            maximum_budget=maximum,
                            top_interests=("food", "art"),
                            hard_constraints_confirmation="none",
                        ),
                    )
                    db.commit()
                    results.append(res)
                except Exception as exc:
                    db.rollback()
                    errors.append(exc)

        t1 = Thread(target=worker, args=(200.0, 400.0))
        t2 = Thread(target=worker, args=(250.0, 500.0))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)
    finally:
        event.remove(test_engine, "after_cursor_execute", _after_cursor_execute)

    assert not errors, f"Concurrent first submission failed: {errors!r}"
    assert len(results) == 2

    with factory() as verify_db:
        prefs = verify_db.scalars(
            select(Preference).where(Preference.trip_membership_id == fx["member_m_id"])
        ).all()
        assert len(prefs) == 1
        pref_row = prefs[0]
        assert pref_row.first_submitted_at is not None
        assert pref_row.submitted_at is not None
        assert pref_row.first_submitted_at <= pref_row.submitted_at
        first_ts = pref_row.first_submitted_at

        submitted_events = verify_db.scalars(
            select(ActivationEvent).where(
                ActivationEvent.membership_id == fx["member_m_id"],
                ActivationEvent.event_name == "preferences_submitted",
            )
        ).all()
        assert len(submitted_events) == 1

        # Subsequent normal update preserves first_submitted_at and does not duplicate submitted event.
        member = verify_db.get(TripMembership, fx["member_m_id"])
        pref_service.save_mine(
            verify_db,
            member,
            pref_service.PreferenceData(ideal_budget=300.0, maximum_budget=600.0, hard_constraints_confirmation="none"),
        )
        verify_db.commit()

        refreshed = verify_db.scalar(
            select(Preference).where(Preference.trip_membership_id == fx["member_m_id"])
        )
        assert refreshed.first_submitted_at == first_ts
        assert refreshed.ideal_budget == 300.0
        submitted_events_after = verify_db.scalars(
            select(ActivationEvent).where(
                ActivationEvent.membership_id == fx["member_m_id"],
                ActivationEvent.event_name == "preferences_submitted",
            )
        ).all()
        assert len(submitted_events_after) == 1
