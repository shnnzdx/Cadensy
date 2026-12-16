"""Seed and inspect the explicitly disposable PR-06B.4 browser-E2E database.

The runner owns database creation and deletion. This helper may create only
initial synthetic fixture data and otherwise performs read-only assertions.
"""

from __future__ import annotations

import json
import sys
from datetime import date, datetime, timezone
from pathlib import Path

from sqlalchemy import func, select

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.models import (
    Conversation,
    ConversationMessage,
    ConversationMessageOption,
    ConversationSubmission,
    GuestSession,
    InviteLink,
    Place,
    Plan,
    PlanItem,
    PlanItemChangeRequest,
    TimeCard,
    Trip,
    TripMembership,
    UpdateNotice,
    User,
)
from app.db.seed import seed
from app.db.session import SessionLocal
from app.domain.auth import hash_password


ORGANIZER_EMAIL = "organizer@cadensy.local"
ORGANIZER_PASSWORD = "12345678"
MEMBER_EMAIL = "elena@example.com"
MEMBER_PASSWORD = "E2E-member-123"
OWNER_EMAIL = "owner-a@e2e.cadensy.local"
OWNER_PASSWORD = "E2E-owner-A-123"


def _one(db, model, identifier: str):
    row = db.get(model, identifier)
    if row is None:
        raise AssertionError(f"missing {model.__name__} {identifier}")
    return row


def seed_fixture(output: Path) -> None:
    result = seed()
    with SessionLocal.begin() as db:
        member = db.scalar(select(User).where(User.email == MEMBER_EMAIL))
        organizer = db.scalar(select(User).where(User.email == ORGANIZER_EMAIL))
        if member is None or organizer is None:
            raise RuntimeError("demo seed did not create the E2E Accounts")
        member.password_hash = hash_password(MEMBER_PASSWORD)
        trip = _one(db, Trip, result["trip_id"])
        plan = db.scalar(select(Plan).where(Plan.trip_id == trip.id))
        if plan is None:
            raise RuntimeError("demo seed did not create the E2E Plan")
        item = db.scalar(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id)
            .order_by(PlanItem.day_index, PlanItem.start_hour, PlanItem.id)
        )
        member_membership = db.scalar(
            select(TripMembership).where(
                TripMembership.trip_id == trip.id, TripMembership.user_id == member.id
            )
        )
        organizer_membership = db.scalar(
            select(TripMembership).where(
                TripMembership.trip_id == trip.id, TripMembership.user_id == organizer.id
            )
        )
        if item is None or member_membership is None or organizer_membership is None:
            raise RuntimeError("demo seed lacks the member or plan item required by E2E")

        owner = User(
            name="E2E Account Owner A",
            email=OWNER_EMAIL,
            password_hash=hash_password(OWNER_PASSWORD),
        )
        db.add(owner)
        db.flush()
        owner_membership = TripMembership(
            trip_id=trip.id,
            user_id=owner.id,
            role="participant",
            join_method="invite_account",
            status="joined",
        )
        db.add(owner_membership)

        # A purpose-built CW-07 scenario with two real accounts, no required
        # member constraints, two complete card pairs, and an initial overlap.
        finalization_trip = Trip(
            name="CW-07 Finalization Browser Acceptance",
            destination="Chicago",
            preferred_start_date=date(2027, 5, 10),
            preferred_end_date=date(2027, 5, 10),
            expected_group_size=2,
            status="planning",
            created_by_user_id=owner.id,
        )
        db.add(finalization_trip)
        db.flush()
        finalization_owner_membership = TripMembership(
            trip_id=finalization_trip.id,
            user_id=owner.id,
            role="organizer",
            join_method="creator",
            status="joined",
        )
        finalization_member_membership = TripMembership(
            trip_id=finalization_trip.id,
            user_id=member.id,
            role="participant",
            join_method="invite_account",
            status="joined",
        )
        finalization_plan = Plan(
            trip_id=finalization_trip.id,
            status="active",
            estimated_total_per_person=0,
            workspace_cards_initialized=True,
        )
        db.add_all([
            finalization_owner_membership,
            finalization_member_membership,
            finalization_plan,
        ])
        db.flush()
        finalization_day = date(2027, 5, 10)
        finalization_times = [
            TimeCard(
                plan_id=finalization_plan.id,
                day_index=0,
                day_date=finalization_day,
                position_key="a0",
                time_value=10.0,
            ),
            TimeCard(
                plan_id=finalization_plan.id,
                day_index=0,
                day_date=finalization_day,
                position_key="a1",
                time_value=11.0,
            ),
        ]
        finalization_activities = [
            PlanItem(
                plan_id=finalization_plan.id,
                day_index=0,
                day_date=finalization_day,
                position_key="a0",
                start_hour=10.0,
                duration_min=90,
                title="CW07 First Museum",
                place="Chicago",
                source="e2e_fixture",
                settledness="loose",
            ),
            PlanItem(
                plan_id=finalization_plan.id,
                day_index=0,
                day_date=finalization_day,
                position_key="a1",
                start_hour=11.0,
                duration_min=60,
                title="CW07 Second Museum",
                place="Chicago",
                source="e2e_fixture",
                settledness="loose",
            ),
        ]
        db.add_all([*finalization_times, *finalization_activities])
        db.flush()

        # J05 proves that an Account session is global while Trip authority is
        # local. This is initial fixture data, not a lifecycle bypass.
        unrelated_trip = Trip(
            name="E2E unrelated authorized trip",
            destination="Madison",
            created_by_user_id=organizer.id,
        )
        db.add(unrelated_trip)
        db.flush()
        unrelated_membership = TripMembership(
            trip_id=unrelated_trip.id,
            user_id=member.id,
            role="participant",
            join_method="invite_account",
            status="joined",
        )
        db.add(unrelated_membership)

        # Deterministic Chicago replacement-place fixtures so browser replace-place
        # flows are reproducible without manual DB insertion and safe to rerun.
        e2e_places = (
            {
                "provider": "e2e_fixture",
                "provider_place_id": "e2e_chicago_shedd_aquarium",
                "name": "Shedd Aquarium",
                "english_name": "Shedd Aquarium",
                "city": "Chicago",
                "country": "United States",
                "latitude": 41.8676,
                "longitude": -87.6140,
                "category": "aquarium,museum,tourism",
                "address": "1200 S DuSable Lake Shore Dr, Chicago, IL",
            },
            {
                "provider": "e2e_fixture",
                "provider_place_id": "e2e_chicago_field_museum",
                "name": "Field Museum",
                "english_name": "Field Museum",
                "city": "Chicago",
                "country": "United States",
                "latitude": 41.8663,
                "longitude": -87.6170,
                "category": "museum,culture,tourism",
                "address": "1400 S Lake Shore Dr, Chicago, IL",
            },
        )
        seeded_place_ids: list[str] = []
        for spec in e2e_places:
            existing_place = db.scalar(
                select(Place).where(
                    Place.provider == spec["provider"],
                    Place.provider_place_id == spec["provider_place_id"],
                )
            )
            if existing_place is None:
                existing_place = Place(**spec)
                db.add(existing_place)
                db.flush()
            seeded_place_ids.append(existing_place.id)
        db.flush()
        # Multi-trip Collection fixtures for organizer (real cover, Cartographic Placeholder,
        # long trip name, and varied statuses) so My Trips tests 3/2/1-column layouts.
        collection_trips = [
            Trip(
                name="Kyoto Autumn Food & Temple Circuit",
                destination="Kyoto, Japan",
                preferred_start_date=date(2026, 10, 12),
                preferred_end_date=date(2026, 10, 18),
                expected_group_size=4,
                status="upcoming",
                created_by_user_id=organizer.id,
                cover_image_url="https://images.unsplash.com/photo-1493976040374-85c8e12f0c0e?auto=format&fit=crop&w=1000&q=80",
                cover_attribution_name="Su San Lee",
                cover_attribution_url="https://unsplash.com/@susanlee",
                cover_source_url="https://unsplash.com/photos/gEedl88k2gI",
            ),
            Trip(
                name="Reykjavik Winter Aurora Expedition",
                destination="Reykjavik, Iceland",
                preferred_start_date=date(2026, 11, 20),
                preferred_end_date=date(2026, 11, 25),
                expected_group_size=5,
                status="planning",
                created_by_user_id=organizer.id,
                cover_image_fetched_at=datetime.now(timezone.utc),
            ),
            Trip(
                name="Grand Pacific Coast Highway & Big Sur Photography Weekend Reunion",
                destination="Big Sur, California",
                preferred_start_date=date(2026, 6, 4),
                preferred_end_date=date(2026, 6, 8),
                expected_group_size=6,
                status="completed",
                created_by_user_id=organizer.id,
                cover_image_fetched_at=datetime.now(timezone.utc),
            ),
        ]
        collection_trip_ids: list[str] = []
        for extra_trip in collection_trips:
            db.add(extra_trip)
            db.flush()
            db.add(
                TripMembership(
                    trip_id=extra_trip.id,
                    user_id=organizer.id,
                    role="organizer",
                    join_method="creator",
                    status="joined",
                )
            )
            collection_trip_ids.append(extra_trip.id)

        # Real Updates notices (group plan notice with item link + private reminder)
        # and one open member ChangeRequest for Updates QA.
        db.add(
            UpdateNotice(
                trip_id=trip.id,
                plan_item_id=item.id,
                kind="plan",
                title="Itinerary stop updated",
                body=f"{item.title} timing was adjusted for the group.",
                recipient_membership_id=None,
            )
        )
        db.add(
            UpdateNotice(
                trip_id=trip.id,
                plan_item_id=None,
                kind="reminder",
                title="Preference reminder",
                body="A member reminder is ready for review.",
                recipient_membership_id=organizer_membership.id,
            )
        )
        change_request = PlanItemChangeRequest(
            plan_item_id=item.id,
            requested_by_membership_id=member_membership.id,
            body="Could we shift this stop 30 minutes later so everyone arrives together?",
            status="open",
        )
        db.add(change_request)
        db.flush()

        payload = {
            "trip_id": trip.id,
            "trip_facts_revision": trip.planning_facts_revision,
            "plan_id": plan.id,
            "plan_item_id": item.id,
            "plan_item_start_hour": item.start_hour,
            "plan_revision": plan.revision,
            "organizer": {"email": ORGANIZER_EMAIL, "password": ORGANIZER_PASSWORD, "user_id": organizer.id},
            "member": {"email": MEMBER_EMAIL, "password": MEMBER_PASSWORD, "membership_id": member_membership.id, "user_id": member.id},
            "owner_a": {"email": OWNER_EMAIL, "password": OWNER_PASSWORD, "membership_id": owner_membership.id, "user_id": owner.id},
            "finalization": {
                "trip_id": finalization_trip.id,
                "plan_id": finalization_plan.id,
                "day_date": finalization_day.isoformat(),
                "time_card_ids": [row.id for row in finalization_times],
                "activity_card_ids": [row.id for row in finalization_activities],
                "owner_membership_id": finalization_owner_membership.id,
                "member_membership_id": finalization_member_membership.id,
            },
            "unrelated_trip_id": unrelated_trip.id,
            "unrelated_membership_id": unrelated_membership.id,
            "collection_trip_ids": collection_trip_ids,
            "change_request_id": change_request.id,
            "seeded_replacement_place_ids": seeded_place_ids,
        }
    output.write_text(json.dumps(payload), encoding="utf-8")
    print(json.dumps({
        "seeded": True,
        "trip_id": trip.id,
        "plan_id": plan.id,
        "plan_item_id": item.id,
        "finalization_trip_id": finalization_trip.id,
        "finalization_plan_id": finalization_plan.id,
    }))


def assert_submission(conversation_id: str, key: str, expected: int) -> None:
    with SessionLocal() as db:
        conversation = _one(db, Conversation, conversation_id)
        submissions = list(db.scalars(select(ConversationSubmission).where(
            ConversationSubmission.conversation_id == conversation.id,
            ConversationSubmission.idempotency_key == key,
        )).all())
        user_count = db.scalar(select(func.count()).select_from(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation.id,
            ConversationMessage.id.in_([row.user_message_id for row in submissions] or ["__none__"]),
            ConversationMessage.role == "user",
        ))
        if len(submissions) != expected or user_count != expected:
            raise AssertionError(f"idempotency key {key} has submissions={len(submissions)} user_messages={user_count}, expected={expected}")
        print(json.dumps({"conversation_id": conversation.id, "idempotency_key": key, "submissions": len(submissions), "user_messages": user_count}))


def assert_scope(conversation_id: str, membership_id: str, expected_text: str) -> None:
    with SessionLocal() as db:
        conversation = _one(db, Conversation, conversation_id)
        messages = list(db.scalars(select(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation.id
        ).order_by(ConversationMessage.sequence)).all())
        content = [row.content for row in messages]
        if conversation.owner_membership_id != membership_id or expected_text not in content:
            raise AssertionError("conversation scope does not retain its expected owner/content")
        print(json.dumps({
            "conversation_id": conversation.id,
            "owner_membership_id": conversation.owner_membership_id,
            "message_count": len(messages),
            "expected_text_present": True,
        }))


def assert_lifecycle(trip_id: str, owner_a_id: str, owner_b_id: str, user_id: str, conversation_id: str) -> None:
    with SessionLocal() as db:
        old = _one(db, TripMembership, owner_a_id)
        new = _one(db, TripMembership, owner_b_id)
        conversation = _one(db, Conversation, conversation_id)
        active = db.scalar(select(func.count()).select_from(TripMembership).where(
            TripMembership.trip_id == trip_id,
            TripMembership.user_id == user_id,
            TripMembership.status != "removed",
        ))
        if old.status != "removed" or new.id == old.id or new.status == "removed" or conversation.owner_membership_id != old.id or active != 1:
            raise AssertionError("membership incarnation or historical conversation ownership is invalid")
        print(json.dumps({"old_membership": old.id, "old_status": old.status, "new_membership": new.id, "active_account_memberships": active, "conversation_owner": conversation.owner_membership_id}))


def assert_option(conversation_id: str, target_item_id: str) -> None:
    with SessionLocal() as db:
        rows = list(db.execute(select(ConversationMessage, ConversationMessageOption).join(
            ConversationMessageOption,
            ConversationMessageOption.assistant_message_id == ConversationMessage.id,
        ).where(ConversationMessage.conversation_id == conversation_id)).all())
        if len(rows) != 1:
            raise AssertionError(f"expected exactly one persisted option, found {len(rows)}")
        message, option = rows[0]
        if (
            message.role != "assistant" or option.target_plan_item_id != target_item_id
            or option.safe_patch != {"start_hour": 15.0}
            or option.plan_revision is None or option.planning_facts_revision is None
        ):
            raise AssertionError("persisted historical option has the wrong parent, target, patch, or revisions")
        print(json.dumps({"assistant_message_id": message.id, "option_id": option.id, "target_item_id": option.target_plan_item_id, "safe_patch": option.safe_patch, "plan_revision": option.plan_revision, "planning_facts_revision": option.planning_facts_revision}))


def assert_quarantine(trip_id: str, membership_id: str, conversation_id: str, invite_id: str) -> None:
    with SessionLocal() as db:
        membership = _one(db, TripMembership, membership_id)
        conversation = _one(db, Conversation, conversation_id)
        invite = _one(db, InviteLink, invite_id)
        assistants = db.scalar(select(func.count()).select_from(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation.id,
            ConversationMessage.role == "assistant",
        ))
        options = db.scalar(select(func.count()).select_from(ConversationMessageOption).join(
            ConversationMessage, ConversationMessageOption.assistant_message_id == ConversationMessage.id,
        ).where(ConversationMessage.conversation_id == conversation.id))
        guests = db.scalar(select(func.count()).select_from(GuestSession).where(
            GuestSession.membership_id == membership.id,
            GuestSession.revoked_at.is_(None),
        ))
        if membership.quarantined_at is None or membership.quarantine_reason != "security_incident" or invite.revoked_at is None or assistants != 0 or options != 0 or guests != 0:
            raise AssertionError("quarantine did not preserve the required access-revocation and late-completion boundary")
        print(json.dumps({"membership_id": membership.id, "quarantined": True, "invite_revoked": True, "active_bound_guest_sessions": guests, "assistant_messages": assistants, "options": options, "conversation_owner": conversation.owner_membership_id, "trip_id": trip_id}))


def count_conversations(trip_id: str, membership_id: str) -> None:
    with SessionLocal() as db:
        count = db.scalar(select(func.count()).select_from(Conversation).where(
            Conversation.trip_id == trip_id, Conversation.owner_membership_id == membership_id,
        ))
        print(json.dumps({"trip_id": trip_id, "membership_id": membership_id, "conversation_count": count}))


def assert_plan_revision(plan_id: str, previous_revision: int) -> None:
    with SessionLocal() as db:
        plan = _one(db, Plan, plan_id)
        if plan.revision <= previous_revision:
            raise AssertionError(f"Plan revision did not advance beyond {previous_revision}")
        print(json.dumps({"plan_id": plan.id, "previous_revision": previous_revision, "current_revision": plan.revision}))


def assert_plan_state(
    plan_id: str,
    item_id: str,
    expected_revision: int,
    expected_start_hour: float,
) -> None:
    with SessionLocal() as db:
        plan = _one(db, Plan, plan_id)
        item = _one(db, PlanItem, item_id)
        if plan.revision != expected_revision or item.start_hour != expected_start_hour:
            raise AssertionError("historical option selection unexpectedly mutated the Plan")
        print(json.dumps({
            "plan_id": plan.id,
            "plan_revision": plan.revision,
            "plan_item_id": item.id,
            "plan_unchanged": True,
        }))


def main() -> None:
    command = sys.argv[1]
    if command == "seed":
        seed_fixture(Path(sys.argv[2]))
    elif command == "assert-submission":
        assert_submission(sys.argv[2], sys.argv[3], int(sys.argv[4]))
    elif command == "assert-scope":
        assert_scope(sys.argv[2], sys.argv[3], sys.argv[4])
    elif command == "assert-lifecycle":
        assert_lifecycle(*sys.argv[2:7])
    elif command == "assert-option":
        assert_option(sys.argv[2], sys.argv[3])
    elif command == "assert-quarantine":
        assert_quarantine(*sys.argv[2:6])
    elif command == "count-conversations":
        count_conversations(sys.argv[2], sys.argv[3])
    elif command == "assert-plan-revision":
        assert_plan_revision(sys.argv[2], int(sys.argv[3]))
    elif command == "assert-plan-state":
        assert_plan_state(sys.argv[2], sys.argv[3], int(sys.argv[4]), float(sys.argv[5]))
    else:
        raise SystemExit("unknown PR-06B.4 E2E fixture assertion")


if __name__ == "__main__":
    main()
