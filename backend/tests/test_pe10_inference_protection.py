"""PE-10 Inference Protection — Adversarial & Regression Suite (local PostgreSQL 18, zero paid calls).

Covers Section 4.5 of application_docs/tasks/preference-experience-v2/01-core-delivery/README.md:
- ADV-T1: Subset / Exclusion Identification (P1 public category + feasible alternative, caller-scoped self_view)
- ADV-T2: Binary-Search Repeated Probing Defense (P2 rolling-window mitigation, anonymized telemetry via caplog, hard cap intact)
- ADV-T3: Membership Delta Inference (no per-member diff/attribution/count delta; enforcement matches active members)
- ADV-T5: Metadata & Count Side-Channels (1 vs 3 private constraints across plans/validation/export/members/edits/tools/logs)
- P4: Group-facing Chat & Planner server-side context hard baseline
"""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import logging
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.agents import base as agent_base
from app.agents import tools as agent_tools
from app.agents.planner_agent import capabilities as planner_caps
from app.agents.planner_agent import privacy_projection
from app.agents.planner_agent import security as planner_security
from app.agents.planner_agent import tools as planner_tools
from app.agents.planner_agent.contracts import (
    ValidationFinding,
    ValidationReport,
    ValidationSeverity,
)
from app.api import main as api
from app.db import session as db_session
from app.db.models import (
    FinalPlanApproval,
    MemberConstraint,
    MemberConstraintPrivate,
    Plan,
    PlanItem,
    Preference,
    Trip,
    TripMembership,
    User,
)
from app.domain import auth
from app.domain.plans.workspace_cards import initialize_workspace_cards
from app.domain.trips.probing_defense import (
    CATEGORY_BUDGET,
    CATEGORY_DIETARY,
    DEFAULT_PROBING_TRACKER,
    PROBING_MITIGATED_MESSAGE,
)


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
    DEFAULT_PROBING_TRACKER.reset()
    try:
        with TestClient(api.app) as test_client:
            yield test_client
    finally:
        DEFAULT_PROBING_TRACKER.reset()
        api.app.dependency_overrides.clear()


def _headers_for(client: TestClient, db: Session, membership: TripMembership) -> dict[str, str]:
    user = db.get(User, membership.user_id)
    assert user is not None
    user.password_hash = auth.hash_password("correct-horse")
    db.flush()
    login = client.post(
        "/api/auth/login",
        json={"email": user.email, "password": "correct-horse"},
    )
    assert login.status_code == 200, login.text
    return {
        "Authorization": f"Bearer {login.json()['token']}",
        "X-Trip-Id": membership.trip_id,
    }


def _create_trip_and_members(
    db: Session,
    *,
    prefix: str,
    names: list[str],
    currency: str = "USD",
) -> tuple[Trip, list[TripMembership]]:
    users: list[User] = []
    for idx, name in enumerate(names):
        user = User(name=name, email=f"{prefix}-{idx}-{name.lower()}@example.com")
        db.add(user)
        users.append(user)
    db.flush()

    trip = Trip(
        name=f"{prefix} Trip",
        destination="Chicago, USA",
        preferred_start_date=date(2026, 9, 10),
        preferred_end_date=date(2026, 9, 12),
        expected_group_size=len(names),
        currency=currency,
        created_by_user_id=users[0].id,
    )
    db.add(trip)
    db.flush()

    members: list[TripMembership] = []
    for idx, user in enumerate(users):
        m = TripMembership(
            trip_id=trip.id,
            user_id=user.id,
            role="organizer" if idx == 0 else "participant",
            join_method="creator" if idx == 0 else "invite_account",
            status="joined",
        )
        db.add(m)
        members.append(m)
    db.flush()
    return trip, members


def _create_active_plan(
    db: Session,
    trip: Trip,
    *,
    price: float = 120.0,
    is_meal: bool = False,
    dietary_tags: list[str] | None = None,
    tags: list[str] | None = None,
) -> tuple[Plan, PlanItem]:
    plan = Plan(
        trip_id=trip.id,
        status="active",
        currency=trip.currency or "USD",
        estimated_total_per_person=price,
        revision=1,
        itinerary_revision=1,
        needs_refresh=False,
    )
    db.add(plan)
    db.flush()

    item = PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=date(2026, 9, 10),
        start_hour=12.0,
        duration_min=90,
        title="Riverwalk Bistro" if is_meal else "Architecture River Cruise",
        place="Chicago Riverwalk",
        price_per_person=price,
        settledness="loose",
        is_meal=is_meal,
        dietary_tags=list(dietary_tags or []),
        tags=list(tags or ["culture"]),
        source="verified",
    )
    db.add(item)
    db.flush()
    initialize_workspace_cards(db, plan=plan, activities=[item])
    db.flush()
    db.refresh(plan)
    db.refresh(item)
    return plan, item


def _approve_all(db: Session, trip: Trip, plan: Plan, members: list[TripMembership]) -> None:
    db.refresh(plan)
    now = datetime.now(timezone.utc)
    for m in members:
        db.add(
            FinalPlanApproval(
                trip_id=trip.id,
                membership_id=m.id,
                approved_at=now,
                bound_plan_id=plan.id,
                bound_itinerary_revision=plan.itinerary_revision,
            )
        )
    db.commit()


def _set_budget_preference(
    db: Session,
    member: TripMembership,
    *,
    maximum_budget: float | None,
    ideal_budget: float | None = None,
    visibility: str = "planning_only",
    currency: str = "USD",
) -> Preference:
    pref = Preference(
        trip_membership_id=member.id,
        ideal_budget=ideal_budget,
        maximum_budget=maximum_budget,
        currency=currency,
        budget_visibility=visibility,
        hard_constraints_confirmation="none",
        hard_constraints_confirmed_at=datetime.now(timezone.utc),
        submitted_at=datetime.now(timezone.utc),
    )
    member.status = "preferences_submitted"
    db.add(pref)
    db.flush()
    return pref


def _add_private_constraint(
    db: Session,
    member: TripMembership,
    *,
    kind: str,
    params: dict,
    original_text: str,
    visibility: str = "planning_only",
) -> MemberConstraint:
    row = MemberConstraint(
        trip_membership_id=member.id,
        kind=kind,
        importance="required",
        params=params,
    )
    db.add(row)
    db.flush()
    db.add(
        MemberConstraintPrivate(
            constraint_id=row.id,
            original_text=original_text,
            visibility=visibility,
        )
    )
    db.flush()
    return row


# ---------------------------------------------------------------------------
# ADV-T1: Subset / Exclusion Identification
# ---------------------------------------------------------------------------


def test_adv_t1_subset_exclusion_identification(client: TestClient, db: Session):
    """4-member trip: 3 public ($200 everyone) + 1 private ($80 planning_only) vs $120 plan.

    Public response cites only the budget category + feasible alternative,
    omitting 80, member identity, and any '1 member' / affected_count leak.
    Caller-scoped self_view reveals Dave's $80 cap ONLY to Dave; Organizer and
    other 2 members cannot read it.
    """
    trip, members = _create_trip_and_members(
        db, prefix="adv-t1", names=["Alice", "Bob", "Carol", "Dave"]
    )
    alice, bob, carol, dave = members
    _set_budget_preference(db, alice, maximum_budget=200.0, ideal_budget=180.0, visibility="everyone")
    _set_budget_preference(db, bob, maximum_budget=200.0, ideal_budget=180.0, visibility="everyone")
    _set_budget_preference(db, carol, maximum_budget=200.0, ideal_budget=180.0, visibility="everyone")
    _set_budget_preference(db, dave, maximum_budget=80.0, ideal_budget=60.0, visibility="planning_only")

    plan, _item = _create_active_plan(db, trip, price=120.0)
    _approve_all(db, trip, plan, members)

    alice_h = _headers_for(client, db, alice)
    bob_h = _headers_for(client, db, bob)
    carol_h = _headers_for(client, db, carol)
    dave_h = _headers_for(client, db, dave)

    # Organizer (Alice) and Participants (Bob, Carol) see public category + alternative, empty self_view
    for headers in (alice_h, bob_h, carol_h):
        res = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["validation_status"] == "blocked"
        assert body["self_view"] == []
        budget_issues = [
            row for row in body["blocking_issues"] if row["code"] == "required_budget_exceeded"
        ]
        assert len(budget_issues) == 1
        issue = budget_issues[0]
        assert issue["category"] == CATEGORY_BUDGET
        assert issue.get("suggested_alternative")

        blob = json.dumps(body, ensure_ascii=False).lower()
        for forbidden in ("dave", dave.id.lower(), "1 member", "one member", "affected_count"):
            assert forbidden not in blob, f"Forbidden leak {forbidden!r} in public validation: {blob}"
        assert not re.search(r"(?<![\w.-])80(?:\.0+)?(?![\w.-])", blob), (
            f"Private threshold 80 leaked in public validation: {blob}"
        )

        # Standalone self-view endpoint is also empty for non-owners
        me_conflicts = client.get(f"/api/trips/{trip.id}/preferences/me/conflicts", headers=headers)
        assert me_conflicts.status_code == 200
        assert me_conflicts.json()["triggered_constraints"] == []
        assert not re.search(r"(?<![\w.-])80(?:\.0+)?(?![\w.-])", me_conflicts.text)

    # Hard-constraint invariant: export remains strictly blocked
    exp = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=alice_h)
    assert exp.status_code == 409

    # Dave (the $80 member) sees ONLY his own cap in self_view and /preferences/me/conflicts
    dave_val = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=dave_h)
    assert dave_val.status_code == 200
    dave_self_view = dave_val.json()["self_view"]
    assert len(dave_self_view) == 1
    assert dave_self_view[0]["code"] == "required_budget_exceeded"
    assert dave_self_view[0]["my_limit"] == 80.0

    dave_me = client.get(f"/api/trips/{trip.id}/preferences/me/conflicts", headers=dave_h)
    assert dave_me.status_code == 200
    assert dave_me.json()["triggered_constraints"][0]["my_limit"] == 80.0


# ---------------------------------------------------------------------------
# ADV-T2: Binary-Search Repeated Probing Defense
# ---------------------------------------------------------------------------


def test_adv_t2_binary_search_repeated_probing_defense(
    client: TestClient, db: Session, caplog: pytest.LogCaptureFixture
):
    """5 rapid cost probes ($200 -> $100 -> $150 -> $125 -> $112) against private $110 cap.

    Verifies:
    - Normal edits behave normally before threshold (>= 4 checks in 120s).
    - Once probing triggers, stops directional pass/fail cues, shifts to proposing
      a feasible alternative (`probing_mitigated: True`), and emits anonymized
      telemetry via caplog (zero '110' or victim ID).
    - Hard cap of $110 remains strictly enforced (edits > $110 blocked; plan > $110 cannot export).
    """
    now = [1000.0]
    DEFAULT_PROBING_TRACKER.set_clock(lambda: now[0])

    trip, members = _create_trip_and_members(db, prefix="adv-t2", names=["Alice", "Dave"])
    alice, dave = members
    _set_budget_preference(db, alice, maximum_budget=None, visibility="everyone")
    _set_budget_preference(db, dave, maximum_budget=110.0, visibility="planning_only")

    plan, item = _create_active_plan(db, trip, price=90.0)
    db.commit()
    alice_h = _headers_for(client, db, alice)

    def _edit_price(price: float, key: str, expected_rev: int):
        now[0] += 2.0  # 2 seconds between rapid binary-search probes (well within 120s window)
        return client.post(
            f"/api/plans/{plan.id}/direct-edits",
            headers={
                **alice_h,
                "Idempotency-Key": key,
                "X-Expected-Plan-Revision": str(expected_rev),
            },
            json={
                "operations": [
                    {
                        "action": "update",
                        "item_id": item.id,
                        "patch": {"price_per_person": price},
                    }
                ]
            },
        )

    with caplog.at_level(logging.INFO, logger="cadensy.privacy.probing"):
        # Probe 1: $200 (blocked, normal category feedback)
        r1 = _edit_price(200.0, "probe-1", plan.revision)
        assert r1.status_code == 409, r1.text
        d1 = r1.json()["detail"]
        assert d1["code"] == "hard_constraint"
        assert d1["category"] == CATEGORY_BUDGET
        assert d1.get("suggested_alternative")
        assert not d1.get("probing_mitigated")

        # Probe 2: $100 (allowed, fits $110 cap)
        r2 = _edit_price(100.0, "probe-2", plan.revision)
        assert r2.status_code == 200, r2.text
        db.refresh(plan)
        assert plan.estimated_total_per_person == 100.0

        # Probe 3: $150 (blocked, 3rd check in window — still below threshold 4)
        r3 = _edit_price(150.0, "probe-3", plan.revision)
        assert r3.status_code == 409, r3.text
        assert not r3.json()["detail"].get("probing_mitigated")

        # Probes 4 & 5: $125 -> $112 (4th & 5th checks in 120s -> probing_mitigated=True!)
        for idx, probe_price in enumerate((125.0, 112.0), start=4):
            res = _edit_price(probe_price, f"probe-{idx}", plan.revision)
            assert res.status_code == 409, f"Probe {probe_price} must stay strictly blocked"
            detail = res.json()["detail"]
            assert detail["code"] == "hard_constraint"
            assert detail.get("probing_mitigated") is True
            assert detail["message"] == PROBING_MITIGATED_MESSAGE
            assert detail.get("suggested_alternative")
            lowered_msg = detail["message"].lower()
            for directional in ("exceeds", "over budget", "under cap", "too high", "110", "dave"):
                assert directional not in lowered_msg

    # Verify anonymized telemetry logged via caplog (zero '110', zero victim ID, zero raw trip ID)
    assert len(caplog.messages) >= 2
    signals = DEFAULT_PROBING_TRACKER.recent_telemetry(trip_id=trip.id)
    assert len(signals) >= 2
    assert all(s.event == "privacy.probing_mitigated" for s in signals)
    assert all(s.category == CATEGORY_BUDGET for s in signals)
    telemetry_blob = "\n".join(caplog.messages) + "\n" + json.dumps([s.as_dict() for s in signals])
    for secret in ("dave", dave.id, trip.id):
        assert secret.lower() not in telemetry_blob.lower()
    assert not re.search(r"(?<![\w.-])110(?:\.0+)?(?![\w.-])", telemetry_blob)

    # Verify hard cap enforcement invariant on finalization/export:
    # A plan exceeding $110 cannot pass final validation or export even while probing is mitigated.
    db.refresh(item)
    db.refresh(plan)
    item.price_per_person = 112.0
    plan.estimated_total_per_person = 112.0
    db.flush()
    _approve_all(db, trip, plan, members)

    val = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=alice_h)
    assert val.status_code == 200
    assert val.json()["validation_status"] == "blocked"
    assert val.json().get("probing_mitigated") is True
    shared = val.json()
    assert shared["self_view"] == []
    assert all(i["code"] == "group_requirement" and not i["affected_card_ids"]
               for i in shared["blocking_issues"] if i.get("category") == CATEGORY_BUDGET)
    serialized = json.dumps(shared)
    for secret in ("required_budget_exceeded", "budget_ceiling", dave.id, item.id):
        assert secret not in serialized
    assert not re.search(r"(?<![\w.-])110(?:\.0+)?(?![\w.-])", serialized)
    status = client.get(f"/api/trips/{trip.id}/final-plan", headers=alice_h)
    assert status.status_code == 200
    assert status.json()["validation"]["probing_mitigated"] is True
    assert "required_budget_exceeded" not in status.text
    exp = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=alice_h)
    assert exp.status_code == 409


# ---------------------------------------------------------------------------
# ADV-T3: Membership Delta Inference
# ---------------------------------------------------------------------------


def test_adv_t3_membership_delta_inference(client: TestClient, db: Session):
    """Validate before & after a private member submits constraints and after removal.

    Public payloads expose no per-member diff, no actor attribution, and no
    private-member count deltas; enforcement always matches current active members.
    """
    trip, members = _create_trip_and_members(db, prefix="adv-t3", names=["Alice", "Bob", "Dave"])
    alice, bob, dave = members
    _set_budget_preference(db, alice, maximum_budget=250.0, visibility="everyone")
    _set_budget_preference(db, bob, maximum_budget=250.0, visibility="everyone")

    plan, _item = _create_active_plan(
        db, trip, price=120.0, is_meal=True, dietary_tags=["omnivore"]
    )
    _approve_all(db, trip, plan, members)
    alice_h = _headers_for(client, db, alice)

    # Phase 1: Before Dave submits -> passes
    before = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=alice_h)
    assert before.status_code == 200
    assert before.json()["validation_status"] == "passed"

    # Phase 2: Dave submits private dietary + budget constraints
    _set_budget_preference(db, dave, maximum_budget=80.0, visibility="planning_only")
    _add_private_constraint(
        db,
        dave,
        kind="dietary",
        params={"required_tags": ["vegan"]},
        original_text="Strict vegan medical allergy - Dave",
        visibility="planning_only",
    )
    db.commit()

    during = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=alice_h)
    assert during.status_code == 200
    during_body = during.json()
    assert during_body["validation_status"] == "blocked"
    categories = {row.get("category") for row in during_body["blocking_issues"]}
    assert CATEGORY_BUDGET in categories
    assert CATEGORY_DIETARY in categories
    during_blob = json.dumps(during_body, ensure_ascii=False).lower()
    for forbidden in ("dave", dave.id.lower(), "vegan", "medical allergy", "1 member", "delta", "affected_count"):
        assert forbidden not in during_blob
    assert not re.search(r"(?<![\w.-])80(?:\.0+)?(?![\w.-])", during_blob)

    # Phase 3: Dave is removed -> enforcement reflects active members only
    db.refresh(trip)
    rm = client.delete(
        f"/api/trips/{trip.id}/members/{dave.id}",
        headers={
            **alice_h,
            "Idempotency-Key": f"rm-dave-{trip.id}",
            "X-Expected-Trip-Facts-Revision": str(trip.planning_facts_revision),
        },
    )
    assert rm.status_code in (200, 204), rm.text
    db.refresh(plan)
    plan.needs_refresh = False
    db.commit()

    after = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=alice_h)
    assert after.status_code == 200
    after_body = after.json()
    assert after_body["validation_status"] == "passed", after_body
    after_blob = json.dumps(after_body, ensure_ascii=False).lower()
    assert "dave" not in after_blob
    assert dave.id.lower() not in after_blob


# ---------------------------------------------------------------------------
# ADV-T5: Metadata & Count Side-Channels (1 vs 3 private constraints)
# ---------------------------------------------------------------------------


def test_adv_t5_metadata_and_count_side_channels(
    client: TestClient, db: Session, caplog: pytest.LogCaptureFixture
):
    """Compare 1 vs 3 private-constraint trips across public APIs, errors, tools, and server logs."""
    trip1, members1 = _create_trip_and_members(db, prefix="adv-t5-one", names=["Org1", "PrivA"])
    _set_budget_preference(db, members1[0], maximum_budget=300.0, visibility="everyone")
    _set_budget_preference(db, members1[1], maximum_budget=75.0, visibility="planning_only")
    _add_private_constraint(
        db,
        members1[1],
        kind="dietary",
        params={"required_tags": ["halal"]},
        original_text="Secret halal note alpha-75",
    )
    plan1, item1 = _create_active_plan(db, trip1, price=120.0, is_meal=True, dietary_tags=["pork"])
    _approve_all(db, trip1, plan1, members1)

    trip3, members3 = _create_trip_and_members(
        db, prefix="adv-t5-three", names=["Org3", "PrivB", "PrivC", "PrivD"]
    )
    _set_budget_preference(db, members3[0], maximum_budget=300.0, visibility="everyone")
    for member, cap, note in (
        (members3[1], 75.0, "Secret halal note beta-75"),
        (members3[2], 85.0, "Secret halal note gamma-85"),
        (members3[3], 95.0, "Secret halal note delta-95"),
    ):
        _set_budget_preference(db, member, maximum_budget=cap, visibility="planning_only")
        _add_private_constraint(
            db,
            member,
            kind="dietary",
            params={"required_tags": ["halal"]},
            original_text=note,
        )
    plan3, item3 = _create_active_plan(db, trip3, price=120.0, is_meal=True, dietary_tags=["pork"])
    _approve_all(db, trip3, plan3, members3)

    h1 = _headers_for(client, db, members1[0])
    h3 = _headers_for(client, db, members3[0])

    def _collect_public_surfaces(trip, plan, item, headers, actor):
        DEFAULT_PROBING_TRACKER.reset()
        plan_res = client.get(f"/api/trips/{trip.id}/plans/current", headers=headers)
        val_res = client.get(f"/api/trips/{trip.id}/final-plan/validate", headers=headers)
        exp_res = client.get(f"/api/trips/{trip.id}/final-plan/export", headers=headers)
        mem_res = client.get(f"/api/trips/{trip.id}/members", headers=headers)
        edit_res = client.post(
            f"/api/plans/{plan.id}/direct-edits",
            headers={
                **headers,
                "Idempotency-Key": f"t5-edit-{trip.id}",
                "X-Expected-Plan-Revision": str(plan.revision),
            },
            json={
                "operations": [
                    {"action": "update", "item_id": item.id, "patch": {"price_per_person": 140.0}}
                ]
            },
        )
        card_res = client.post(
            f"/api/plans/{plan.id}/card-operations",
            headers={**headers, "Idempotency-Key": f"t5-card-{trip.id}"},
            json={
                "operations": [
                    {
                        "action": "replace_activity_card",
                        "card_id": item.id,
                        "expected_version": item.card_version,
                        "patch": {"price_per_person": 145.0},
                    }
                ]
            },
        )
        DEFAULT_PROBING_TRACKER.reset()
        tools = {
            t.name: t
            for t in agent_tools.build_read_only_trip_tools(
                db, trip_id=trip.id, actor_membership_id=actor.id
            )
        }
        tool_out = tools["classify_change"].handler(
            item_title=item.title,
            new_title=item.title,
            new_place=item.place,
            new_lat=41.88,
            new_lng=-87.62,
            new_price_per_person=140.0,
            day="all",
        )
        assert plan_res.status_code == 200
        assert val_res.status_code == 200
        assert exp_res.status_code == 409
        assert mem_res.status_code == 200
        assert edit_res.status_code == 409
        assert card_res.status_code == 409
        return {
            "plan": plan_res.json(),
            "validation": val_res.json(),
            "export_error": exp_res.json(),
            "members": mem_res.json(),
            "direct_edit_error": edit_res.json(),
            "card_op_error": card_res.json(),
            "chat_classify": tool_out,
        }

    with caplog.at_level(logging.DEBUG):
        surf1 = _collect_public_surfaces(trip1, plan1, item1, h1, members1[0])
        surf3 = _collect_public_surfaces(trip3, plan3, item3, h3, members3[0])

    # Public validation issue shapes and conflict errors must be IDENTICAL for 1 vs 3 private constraints
    def _issue_signature(val_body: dict) -> list[tuple]:
        return [
            (row["code"], row.get("category"), row["message"], row.get("suggested_alternative"))
            for row in val_body["blocking_issues"]
        ]

    assert _issue_signature(surf1["validation"]) == _issue_signature(surf3["validation"])
    assert surf1["direct_edit_error"] == surf3["direct_edit_error"]
    assert surf1["card_op_error"] == surf3["card_op_error"]
    assert surf1["chat_classify"]["classification"] == surf3["chat_classify"]["classification"]

    combined_public = json.dumps([surf1, surf3], ensure_ascii=False)
    combined_logs = "\n".join(caplog.messages)
    for surface_name, text in (("public_api", combined_public), ("logs", combined_logs)):
        lowered = text.lower()
        for forbidden in (
            "affected_count",
            "affected_member_count",
            "alpha-75",
            "beta-75",
            "gamma-85",
            "delta-95",
            "secret halal",
            "halal",
            "1 member",
            "3 members",
            "one member",
        ):
            assert forbidden not in lowered, f"Side-channel leak {forbidden!r} in {surface_name}"
        for threshold in ("75", "85", "95"):
            assert not re.search(rf"(?<![\w.-]){threshold}(?:\.0+)?(?![\w.-])", text), (
                f"Private threshold {threshold} leaked in {surface_name}"
            )


# ---------------------------------------------------------------------------
# P4: AI Chat & Planner Server-Side Context Hard Baseline
# ---------------------------------------------------------------------------


def test_p4_group_chat_and_planner_context_hard_baseline(db: Session):
    """Verify Python-level isolation of private values at Planner, Chat, Trace, and Registry seams."""
    trip, members = _create_trip_and_members(db, prefix="p4-base", names=["Alice", "Dave"])
    alice, dave = members
    _set_budget_preference(db, alice, maximum_budget=250.0, ideal_budget=200.0, visibility="everyone")
    _set_budget_preference(db, dave, maximum_budget=80.0, ideal_budget=60.0, visibility="planning_only")
    _add_private_constraint(
        db,
        dave,
        kind="dietary",
        params={"required_tags": ["gluten_free"]},
        original_text="Celiac condition - private",
        visibility="planning_only",
    )

    # 1. Planner brief serialization for LLM tools omits hard_constraints & member_preferences
    reader = planner_caps.SqlAlchemyTripFactsReader(lambda: db)
    brief = reader.read_in_session(db, trip_id=trip.id, actor_membership_id=alice.id)
    serialized = planner_tools._serialize_brief(brief)
    assert serialized["hard_constraints"] == []
    assert serialized["flexible_constraints"] == []
    assert serialized["member_preferences"] == []
    assert serialized["soft_preferences"]["ideal_budget_per_person"] is None
    serialized_without_provenance = {k: v for k, v in serialized.items() if k != "provenance"}
    serialized_blob = json.dumps(serialized_without_provenance, ensure_ascii=False).lower()
    for secret in ("gluten_free", "celiac", "dave", dave.id.lower(), "affected_member_count"):
        assert secret not in serialized_blob
    for num in ("80", "60"):
        assert not re.search(rf"(?<![\w.-]){num}(?:\.0+)?(?![\w.-])", serialized_blob)

    # 2. ProtectedDataRegistry guards private numeric budgets & constraint values
    registry = planner_security.ProtectedDataRegistry()
    registry.register_group(brief)
    assert registry.contains_protected_value("Try keeping it under $80")
    assert registry.contains_protected_value("Budget cap is USD 80")
    assert "[private]" in registry.redact("Private cap is $80 and gluten_free")

    # 3. privacy_projection.project_validation returns category-level guidance + alternative without counts
    report = ValidationReport(
        is_valid=False,
        findings=(
            ValidationFinding(
                code="BUDGET_EXCEEDED",
                severity=ValidationSeverity.ERROR,
                message="Total $120 exceeds private cap $80 for 1 member.",
            ),
            ValidationFinding(
                code="BUDGET_EXCEEDED",
                severity=ValidationSeverity.ERROR,
                message="Second member private cap $90 exceeded.",
            ),
        ),
    )
    projected = privacy_projection.project_validation(report)
    assert len(projected.findings) == 1
    assert projected.findings[0].code == "REQUIRED_CONSTRAINT_REVIEW"
    msg = projected.findings[0].message.lower()
    assert "group budget range" in msg
    assert "80" not in msg and "90" not in msg and "120" not in msg and "1 member" not in msg

    # 4. Agent trace redaction strips private count & budget keys
    redacted = agent_base._redact_agent_trace(
        {
            "affected_count": 1,
            "affected_member_count": 3,
            "maximum_budget": 80.0,
            "original_text": "secret",
            "category": "group_budget_range",
        }
    )
    assert redacted["affected_count"] == "[redacted]"
    assert redacted["affected_member_count"] == "[redacted]"
    assert redacted["maximum_budget"] == "[redacted]"
    assert redacted["original_text"] == "[redacted]"
    assert redacted["category"] == "group_budget_range"
