"""Architecture North Star Section 1: Group activation and collaboration acceptance suite.

Covers:
(a) Organizer generating alone scores 0 (even with preferences, usable plan, retries, passive views).
(b) Two distinct human contributors with a guest edit on a usable plan scores 1,
    staying 1 after duplicate retries & guest re-entry, with separate return-visit tracking
    across America/Chicago calendar weeks and honest guest identity continuity status.
(c) Test/demo trips are excluded (default seed/demo rules + explicit filters).
(d) Dual-session protected activity & conflicting edit enforcement without bypassing workspace rules.
(e) Privacy contract: private preferences, prompts, and invite links cannot enter activation_event
    or the weekly collaboration metric output.
(f) Read-only generation milestone check: both generation paths (generator.py & initial_publication.py)
    record first_plan_created via the same idempotent dedup_key contract.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import inspect
import json
import re
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api import main as api
from app.db import session as db_session
from app.db.models import (
    ActivationEvent,
    FinalPlanApproval,
    GuestSession,
    ItemApproval,
    Plan,
    PlanChange,
    PlanItem,
    Preference,
    Trip,
    TripMembership,
    User,
)
from app.db.purge_demo_data import KNOWN_DEMO_TRIP_NAMES
from app.domain import auth
from app.domain.analytics import activation
from app.domain.analytics.activation import ActivationEventRejected
from app.domain.analytics.weekly_collaboration import (
    IDENTITY_STATUS_ACCOUNT_ONLY,
    IDENTITY_STATUS_NONE,
    IDENTITY_STATUS_UNKNOWN_GUEST,
    chicago_week_start,
    evaluate_weekly_collaboration,
)
from app.domain.plans import generator, initial_publication
from app.domain.plans.workspace_cards import initialize_workspace_cards


@pytest.fixture
def client(db: Session, monkeypatch):
    factory = sessionmaker(
        bind=db.connection(),
        future=True,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    monkeypatch.setattr(api, "SessionLocal", factory)

    def override_session():
        req_db = factory()
        try:
            yield req_db
            if req_db.in_transaction():
                req_db.commit()
        finally:
            req_db.close()

    api.app.dependency_overrides[db_session.get_session] = override_session
    try:
        with TestClient(api.app) as test_client:
            yield test_client
    finally:
        api.app.dependency_overrides.clear()


def _pilot_user(db: Session, name: str, domain: str = "pilot.org") -> User:
    user = User(name=name, email=f"{name.lower()}-{uuid4().hex[:8]}@{domain}")
    db.add(user)
    db.flush()
    return user


def _headers_for(client: TestClient, db: Session, membership: TripMembership) -> dict[str, str]:
    user = db.get(User, membership.user_id)
    assert user is not None
    user.password_hash = auth.hash_password("correct-horse")
    db.commit()
    login = client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "correct-horse"},
    )
    assert login.status_code == 200, login.text
    return {
        "Authorization": f"Bearer {login.json()['token']}",
        "X-Trip-Id": membership.trip_id,
    }


def _create_usable_trip(
    db: Session,
    *,
    creator: User,
    name: str = "Kyoto Autumn Trip",
    created_at: datetime,
    with_guest: bool = False,
    with_participant: User | None = None,
) -> tuple[Trip, TripMembership, TripMembership | None, Plan, PlanItem]:
    trip = Trip(
        name=name,
        destination="Kyoto, Japan",
        preferred_start_date=date(2026, 10, 10),
        preferred_end_date=date(2026, 10, 13),
        expected_group_size=2,
        currency="USD",
        created_by_user_id=creator.id,
        created_at=created_at,
    )
    db.add(trip)
    db.flush()

    organizer = TripMembership(
        trip_id=trip.id,
        user_id=creator.id,
        role="organizer",
        join_method="creator",
        status="preferences_submitted",
        created_at=created_at,
    )
    db.add(organizer)
    db.flush()

    second: TripMembership | None = None
    if with_guest:
        second = TripMembership(
            trip_id=trip.id,
            user_id=None,
            guest_display_name="Guest Traveler",
            role="participant",
            join_method="invite_guest",
            status="joined",
            created_at=created_at,
        )
        db.add(second)
        db.flush()
    elif with_participant is not None:
        second = TripMembership(
            trip_id=trip.id,
            user_id=with_participant.id,
            role="participant",
            join_method="invite_account",
            status="joined",
            created_at=created_at,
        )
        db.add(second)
        db.flush()

    plan = Plan(
        trip_id=trip.id,
        status="active",
        currency="USD",
        estimated_total_per_person=90.0,
        revision=1,
        itinerary_revision=1,
        created_at=created_at,
    )
    db.add(plan)
    db.flush()

    item = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=date(2026, 10, 10),
        start_hour=10.0,
        duration_min=90,
        title="Fushimi Inari Walk",
        place="Fushimi Inari",
        price_per_person=0.0,
        settledness="loose",
        is_meal=False,
        tags=["culture"],
        source="verified",
    )
    db.add(item)
    db.flush()
    initialize_workspace_cards(db, plan=plan, activities=[item])
    db.flush()
    db.refresh(plan)
    db.refresh(item)
    return trip, organizer, second, plan, item


# ---------------------------------------------------------------------------
# (a) Organizer generating alone scores 0
# ---------------------------------------------------------------------------


def test_organizer_generating_alone_scores_zero(db: Session):
    """Solo organizer with preferences, usable plan, system writes, retries & passive views scores 0."""
    # Wednesday 2026-09-09 15:00 UTC -> Wednesday 2026-09-09 10:00 America/Chicago (week of 2026-09-07)
    t0 = datetime(2026, 9, 9, 15, 0, tzinfo=timezone.utc)
    alice = _pilot_user(db, "Alice")
    trip, organizer, _none, plan, item = _create_usable_trip(
        db, creator=alice, name="Solo Plan Trip", created_at=t0
    )

    # Organizer submits preferences + edits + approves + system generation writes + passive invite opens
    db.add(
        Preference(
            trip_membership_id=organizer.id,
            ideal_budget=150.0,
            maximum_budget=250.0,
            currency="USD",
            budget_visibility="planning_only",
            hard_constraints_confirmation="none",
            submitted_at=t0,
        )
    )
    db.add(
        PlanChange(
            plan_id=plan.id,
            plan_item_id=item.id,
            origin="ai_generate",
            patch={"title": "Fushimi Inari Walk"},
            actor_membership_id=None,
            applied_at=t0,
        )
    )
    db.add(
        PlanChange(
            plan_id=plan.id,
            plan_item_id=item.id,
            origin="notice",
            patch={"title": "Updated Walk"},
            actor_membership_id=organizer.id,
            applied_at=t0 + timedelta(minutes=10),
        )
    )
    db.add(
        FinalPlanApproval(
            trip_id=trip.id,
            membership_id=organizer.id,
            bound_plan_id=plan.id,
            bound_itinerary_revision=plan.itinerary_revision,
            approved_at=t0 + timedelta(minutes=20),
        )
    )
    db.add(
        ActivationEvent(
            event_name="invite_opened",
            trip_id=trip.id,
            actor_kind="system",
            occurred_at=t0 + timedelta(minutes=5),
            dedup_key=f"invite_opened:{uuid4().hex}",
            event_metadata={"auth_state": "anonymous"},
        )
    )
    db.flush()

    report = evaluate_weekly_collaboration(
        db, start_week=date(2026, 9, 7), end_week=date(2026, 9, 7)
    )
    assert report["total_qualifying_trip_weeks"] == 0
    assert report["identity_continuity_status"] == IDENTITY_STATUS_NONE
    assert report["weeks"][0]["qualifying_trip_count"] == 0


# ---------------------------------------------------------------------------
# (b) Two contributors + guest edit scores 1 (idempotent under retries/re-entry + return visits)
# ---------------------------------------------------------------------------


def test_two_contributors_with_guest_edit_scores_one_and_tracks_return_visits(db: Session):
    """Two human contributors with a guest edit scores 1, stays 1 on retries/re-entry, tracks return visits."""
    # Week 1: Monday 2026-09-07 .. Sunday 2026-09-13 (America/Chicago)
    # 2026-09-14 03:30 UTC is Sunday 2026-09-13 22:30 America/Chicago (still Week 1!)
    w1_org_time = datetime(2026, 9, 10, 16, 0, tzinfo=timezone.utc)
    w1_guest_time = datetime(2026, 9, 14, 3, 30, tzinfo=timezone.utc)
    assert chicago_week_start(w1_org_time) == date(2026, 9, 7)
    assert chicago_week_start(w1_guest_time) == date(2026, 9, 7)

    # Week 2: Monday 2026-09-14 (America/Chicago)
    w2_return_time = datetime(2026, 9, 16, 15, 0, tzinfo=timezone.utc)
    assert chicago_week_start(w2_return_time) == date(2026, 9, 14)

    alice = _pilot_user(db, "Alice")
    trip, organizer, guest, plan, item = _create_usable_trip(
        db, creator=alice, name="Two Person Pilot", created_at=w1_org_time, with_guest=True
    )
    assert guest is not None

    # Organizer submits preferences in Week 1
    db.add(
        Preference(
            trip_membership_id=organizer.id,
            currency="USD",
            budget_visibility="planning_only",
            hard_constraints_confirmation="none",
            submitted_at=w1_org_time,
        )
    )
    # Guest edits the shared plan in Week 1, plus duplicate retry and guest re-entry session
    db.add(
        GuestSession(
            membership_id=guest.id,
            trip_id=trip.id,
            token_hash=uuid4().hex + uuid4().hex,
            expires_at=w1_guest_time + timedelta(days=7),
        )
    )
    for offset_min in (0, 1, 2):  # retries / repeated edits in the same week
        db.add(
            PlanChange(
                plan_id=plan.id,
                plan_item_id=item.id,
                origin="notice",
                patch={"start_hour": 11.0 + offset_min * 0.5},
                actor_membership_id=guest.id,
                applied_at=w1_guest_time + timedelta(minutes=offset_min),
            )
        )

    # Week 2 return visit: organizer + guest return and approve/edit again
    db.add(
        PlanChange(
            plan_id=plan.id,
            plan_item_id=item.id,
            origin="notice",
            patch={"title": "Updated Week 2 Walk"},
            actor_membership_id=organizer.id,
            applied_at=w2_return_time,
        )
    )
    db.add(
        ItemApproval(
            plan_item_id=item.id,
            trip_membership_id=guest.id,
            item_content_version=item.content_version,
            created_at=w2_return_time + timedelta(minutes=5),
        )
    )
    db.flush()

    report = evaluate_weekly_collaboration(
        db, start_week=date(2026, 9, 7), end_week=date(2026, 9, 14)
    )
    assert report["timezone"] == "America/Chicago"
    assert report["week_convention"] == "monday_sunday_america_chicago"
    assert report["identity_continuity_status"] == IDENTITY_STATUS_UNKNOWN_GUEST

    w1, w2 = report["weeks"]
    assert w1["week_start_chicago"] == "2026-09-07"
    assert w1["qualifying_trip_count"] == 1  # counted once despite retries
    assert w1["return_visit_count"] == 0
    assert w1["identity_continuity_status"] == IDENTITY_STATUS_UNKNOWN_GUEST
    trip_w1 = w1["qualifying_trips"][0]
    assert trip_w1["trip_id"] == trip.id
    assert trip_w1["distinct_human_contributors"] == 2
    assert trip_w1["account_contributors"] == 1
    assert trip_w1["guest_contributors"] == 1
    assert trip_w1["is_return_visit"] is False

    # Week 2 tracks return visit separately without double-counting weekly score
    assert w2["week_start_chicago"] == "2026-09-14"
    assert w2["qualifying_trip_count"] == 1
    assert w2["return_visit_count"] == 1
    assert w2["return_visit_trip_ids"] == [trip.id]
    assert w2["qualifying_trips"][0]["is_return_visit"] is True


# ---------------------------------------------------------------------------
# (c) Test/demo trips are excluded
# ---------------------------------------------------------------------------


def test_demo_and_test_trips_are_excluded(db: Session):
    """Known seed/demo accounts, demo trip names, and explicit test exclusions score 0."""
    t0 = datetime(2026, 9, 10, 16, 0, tzinfo=timezone.utc)

    # 1. Seeded demo domain (@cadensy.local)
    seed_org = _pilot_user(db, "SeedOrg", domain="cadensy.local")
    seed_part = _pilot_user(db, "SeedPart", domain="cadensy.local")
    t_seed, m_so, m_sp, p_seed, i_seed = _create_usable_trip(
        db, creator=seed_org, name="Local Seed Trip", created_at=t0, with_participant=seed_part
    )

    # 2. Known demo trip name
    demo_org = _pilot_user(db, "DemoOrg", domain="pilot.org")
    demo_part = _pilot_user(db, "DemoPart", domain="pilot.org")
    demo_name = next(iter(KNOWN_DEMO_TRIP_NAMES))
    t_demo, m_do, m_dp, p_demo, i_demo = _create_usable_trip(
        db, creator=demo_org, name=demo_name, created_at=t0, with_participant=demo_part
    )

    # 3. Explicitly excluded trip ID
    custom_org = _pilot_user(db, "CustomOrg", domain="pilot.org")
    custom_part = _pilot_user(db, "CustomPart", domain="pilot.org")
    t_custom, m_co, m_cp, p_custom, i_custom = _create_usable_trip(
        db, creator=custom_org, name="QA Internal Run", created_at=t0, with_participant=custom_part
    )

    for org, part, plan, item in (
        (m_so, m_sp, p_seed, i_seed),
        (m_do, m_dp, p_demo, i_demo),
        (m_co, m_cp, p_custom, i_custom),
    ):
        db.add(
            Preference(
                trip_membership_id=org.id,
                currency="USD",
                hard_constraints_confirmation="none",
                submitted_at=t0,
            )
        )
        db.add(
            PlanChange(
                plan_id=plan.id,
                plan_item_id=item.id,
                origin="notice",
                patch={"title": "Edited"},
                actor_membership_id=part.id,
                applied_at=t0 + timedelta(minutes=5),
            )
        )
    db.flush()

    report = evaluate_weekly_collaboration(
        db,
        start_week=date(2026, 9, 7),
        end_week=date(2026, 9, 7),
        excluded_trip_ids={t_custom.id},
    )
    assert report["total_qualifying_trip_weeks"] == 0
    assert report["excluded_test_trip_count"] >= 3


# ---------------------------------------------------------------------------
# (d) Dual-session protected activity & conflicting edit enforcement
# ---------------------------------------------------------------------------


def test_dual_session_protected_activity_and_conflicting_edit(client: TestClient, db: Session):
    """Verify protected activity permissions and stale-revision conflict across two sessions."""
    t0 = datetime(2026, 9, 10, 16, 0, tzinfo=timezone.utc)
    alice = _pilot_user(db, "Alice")
    bob = _pilot_user(db, "Bob")
    trip, org_m, part_m, plan, item = _create_usable_trip(
        db, creator=alice, name="Dual Session Trip", created_at=t0, with_participant=bob
    )
    assert part_m is not None
    db.commit()

    alice_h = _headers_for(client, db, org_m)
    bob_h = _headers_for(client, db, part_m)

    # 1. Stale-revision conflict across two sessions:
    # Alice edits item at rev=1 -> succeeds (rev becomes 2)
    initial_rev = plan.revision
    edit_a = client.post(
        f"/api/plans/{plan.id}/direct-edits",
        headers={
            **alice_h,
            "Idempotency-Key": f"alice-edit-{uuid4().hex[:8]}",
            "X-Expected-Plan-Revision": str(initial_rev),
        },
        json={
            "operations": [
                {"action": "update", "item_id": item.id, "patch": {"title": "Morning Fushimi Walk"}}
            ]
        },
    )
    assert edit_a.status_code == 200, edit_a.text

    # Bob concurrently submits an edit using stale rev=1 -> rejected with 409 stale_plan_revision
    edit_b_stale = client.post(
        f"/api/plans/{plan.id}/direct-edits",
        headers={
            **bob_h,
            "Idempotency-Key": f"bob-stale-{uuid4().hex[:8]}",
            "X-Expected-Plan-Revision": str(initial_rev),
        },
        json={
            "operations": [
                {"action": "update", "item_id": item.id, "patch": {"title": "Conflicting Title"}}
            ]
        },
    )
    assert edit_b_stale.status_code == 409, edit_b_stale.text
    assert edit_b_stale.json()["detail"]["code"] == "stale_plan_revision"

    # 2. Protected activity enforcement: both members approve the item -> consensus protected
    db.refresh(item)
    for headers in (alice_h, bob_h):
        ap = client.put(
            f"/api/plan-items/{item.id}/approval",
            headers=headers,
            json={"approved": True, "item_content_version": item.content_version},
        )
        assert ap.status_code == 200, ap.text

    db.refresh(plan)
    # Non-organizer Bob cannot directly mutate a protected activity -> 409 protected_item
    edit_b_protected = client.post(
        f"/api/plans/{plan.id}/direct-edits",
        headers={
            **bob_h,
            "Idempotency-Key": f"bob-protected-{uuid4().hex[:8]}",
            "X-Expected-Plan-Revision": str(plan.revision),
        },
        json={
            "operations": [
                {"action": "update", "item_id": item.id, "patch": {"title": "Unauthorized Change"}}
            ]
        },
    )
    assert edit_b_protected.status_code == 409, edit_b_protected.text
    assert edit_b_protected.json()["detail"]["code"] == "protected_item"

    # Both human accounts contributed (Alice edited/approved, Bob approved) -> scores 1 with account_verified_only
    report = evaluate_weekly_collaboration(db)
    qual_ids = {
        t["trip_id"]: t
        for week in report["weeks"]
        for t in week["qualifying_trips"]
    }
    assert trip.id in qual_ids
    assert qual_ids[trip.id]["identity_continuity_status"] == IDENTITY_STATUS_ACCOUNT_ONLY


# ---------------------------------------------------------------------------
# (e) Privacy contract: no private preferences, prompts, or invite links in analytics
# ---------------------------------------------------------------------------


def test_privacy_contract_blocks_prompts_invite_links_and_private_values(db: Session):
    """activation_event rejects prompt/invite_link/private keys; weekly metric leaks zero PII/secrets."""
    t0 = datetime(2026, 9, 10, 16, 0, tzinfo=timezone.utc)
    alice = _pilot_user(db, "AliceSecretName")
    bob = _pilot_user(db, "BobSecretName")
    trip, org_m, part_m, plan, item = _create_usable_trip(
        db, creator=alice, name="Privacy Metric Trip", created_at=t0, with_participant=bob
    )
    assert part_m is not None

    # activation_event rejects forbidden keys explicitly (prompt, invite_link, original_text, budget)
    for bad_key, bad_val in (
        ("prompt", "secret user chat prompt"),
        ("invite_link", "https://app.cadensy.top/invite/secret-token"),
        ("original_text", "private medical dietary note"),
        ("maximum_budget", "80"),
        ("email", alice.email),
    ):
        with pytest.raises(ActivationEventRejected):
            activation.record_activation_event(
                db,
                event_name="trip_created",
                trip_id=trip.id,
                actor_kind="account",
                dedup_key=f"trip_created:{trip.id}:bad:{bad_key}",
                metadata={bad_key: bad_val},
            )

    # Weekly metric output contains zero emails, names, private budgets, prompts, or invite links
    db.add(
        Preference(
            trip_membership_id=org_m.id,
            ideal_budget=77.0,
            maximum_budget=88.0,
            currency="USD",
            budget_visibility="planning_only",
            hard_constraints_confirmation="none",
            submitted_at=t0,
        )
    )
    db.add(
        PlanChange(
            plan_id=plan.id,
            plan_item_id=item.id,
            origin="notice",
            patch={"title": "Quiet Garden"},
            actor_membership_id=part_m.id,
            applied_at=t0 + timedelta(minutes=5),
        )
    )
    db.flush()

    report = evaluate_weekly_collaboration(db, start_week=date(2026, 9, 7), end_week=date(2026, 9, 7))
    blob = json.dumps(report, ensure_ascii=False).lower()
    for secret in (
        alice.email.lower(),
        bob.email.lower(),
        "alicesecretname",
        "bobsecretname",
        "prompt",
        "invite_link",
        "original_text",
    ):
        assert secret not in blob
    for num in ("77", "88"):
        assert not re.search(rf"(?<![\w.-]){num}(?:\.0+)?(?![\w.-])", blob)


# ---------------------------------------------------------------------------
# (f) Read-only generation milestone check across both generation paths
# ---------------------------------------------------------------------------


def test_both_generation_paths_share_idempotent_first_plan_created_contract(db: Session):
    """Read-only verification that generator.py and initial_publication.py both emit first_plan_created once."""
    # Static source verification (without mutating Planner code)
    gen_src = inspect.getsource(generator)
    pub_src = inspect.getsource(initial_publication)
    assert "record_first_plan_change(" in gen_src
    assert "record_first_plan_change(" in pub_src

    # Executable dedup contract verification: calling record_first_plan_change across both origins
    # ('rule_generate' and 'ai_generate') for the same trip persists exactly one activation_event row.
    t0 = datetime(2026, 9, 10, 16, 0, tzinfo=timezone.utc)
    alice = _pilot_user(db, "Alice")
    trip, _org, _none, plan, _item = _create_usable_trip(
        db, creator=alice, name="Milestone Dedup Trip", created_at=t0
    )

    activation.record_first_plan_change(db, plan_id=plan.id, origin="rule_generate")
    activation.record_first_plan_change(db, plan_id=plan.id, origin="ai_generate")
    db.flush()

    rows = list(
        db.scalars(
            select(ActivationEvent).where(
                ActivationEvent.trip_id == trip.id,
                ActivationEvent.event_name == "first_plan_created",
            )
        ).all()
    )
    assert len(rows) == 1
    assert rows[0].dedup_key == f"first_plan_created:{trip.id}"
    assert rows[0].event_metadata == {"origin": "rule_generate"}
