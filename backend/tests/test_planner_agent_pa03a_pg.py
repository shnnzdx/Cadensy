"""Disposable PostgreSQL reader contract for PA-03A."""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import sessionmaker

from app.agents.planner_agent import SqlAlchemyTripFactsReader
from app.db.models import (
    MemberConstraint, MemberConstraintPrivate, Plan, PlanItem, Preference,
    TimeCard, Trip, TripMembership, User,
)


def test_pg_authorized_brief_separates_requirement_strength_and_reads_protected_lane(test_engine, request) -> None:
    # Keep the reader's separate Sessions on one outer test transaction. The
    # fixture database is shared by a test module, so committed rows would
    # contaminate later product tests that assume an empty PlanItem table.
    connection = test_engine.connect()
    transaction = connection.begin()
    def cleanup() -> None:
        if transaction.is_active:
            transaction.rollback()
        connection.close()
    request.addfinalizer(cleanup)
    sessions = sessionmaker(bind=connection, future=True)
    with sessions.begin() as db:
        user = User(name="Private Name", email="pa03a-reader-private@example.invalid")
        db.add(user)
        db.flush()
        trip = Trip(
            name="Kyoto", destination="Kyoto", created_by_user_id=user.id,
            preferred_start_date=date(2026, 10, 10), preferred_end_date=date(2026, 10, 11),
        )
        db.add(trip)
        db.flush()
        first = TripMembership(trip_id=trip.id, user_id=user.id, role="organizer", status="preferences_submitted")
        second = TripMembership(trip_id=trip.id, guest_display_name="Private Guest", status="preferences_submitted")
        db.add_all([first, second])
        db.flush()
        db.add_all([
            Preference(trip_membership_id=first.id, travel_style="Relaxed", top_interests=["Culture"], ideal_budget=80.0, maximum_budget=120.0, available_start_date=date(2026, 10, 10), available_end_date=date(2026, 10, 11)),
            Preference(trip_membership_id=second.id, travel_style="Full schedule", top_interests=["Nature"], ideal_budget=100.0, maximum_budget=150.0, available_start_date=date(2026, 10, 11), available_end_date=date(2026, 10, 11)),
        ])
        required = MemberConstraint(trip_membership_id=first.id, kind="dietary", importance="required", params={"required_tags": ["vegetarian"]})
        flexible = MemberConstraint(trip_membership_id=second.id, kind="walk_limit", importance="flexible", params={"max_km_per_day": 2.0})
        db.add_all([required, flexible])
        db.flush()
        db.add(MemberConstraintPrivate(constraint_id=flexible.id, original_text="PRIVATE_NOTE_DO_NOT_LEAK", visibility="only_me"))
        plan = Plan(trip_id=trip.id, workspace_cards_initialized=True, revision=4)
        db.add(plan)
        db.flush()
        fixed = PlanItem(
            plan_id=plan.id, day_index=1, day_date=date(2026, 10, 10),
            position_key="a", start_hour=9.0, duration_min=60,
            title="Booked Museum", place="Kyoto", settledness="booked",
        )
        removed = PlanItem(
            plan_id=plan.id, day_index=1, day_date=date(2026, 10, 10),
            position_key="z", start_hour=12.0, title="Removed", place="Kyoto", settledness="removed",
        )
        db.add_all([fixed, removed])
        db.add(TimeCard(plan_id=plan.id, day_index=1, day_date=date(2026, 10, 10), position_key="b", time_value=10.5))
        db.flush()
        trip_id, actor_id = trip.id, first.id

    brief = SqlAlchemyTripFactsReader(sessions).read_trip_brief(trip_id=trip_id, actor_membership_id=actor_id)
    assert {hc.kind for hc in brief.hard_constraints} == {"dietary", "budget_ceiling", "date_range"}
    assert next(hc.params["max_total_per_person"] for hc in brief.hard_constraints if hc.kind == "budget_ceiling") == 120.0
    assert next(hc.params for hc in brief.hard_constraints if hc.kind == "date_range") == {"start": "2026-10-11", "end": "2026-10-11"}
    assert brief.soft_preferences.ideal_budget_per_person == 90.0
    assert {fc.kind for fc in brief.flexible_constraints} == {"walk_limit"}
    assert brief.authoritative_plan.item_count == 1
    assert brief.protected_commitments[0].title == "Booked Museum"
    assert brief.protected_commitments[0].start_hour == 10.5
    assert {mp.travel_style for mp in brief.member_preferences} == {"Relaxed", "Full schedule"}
    assert "Private" not in repr(brief)
    assert "PRIVATE_NOTE_DO_NOT_LEAK" not in repr(brief)
