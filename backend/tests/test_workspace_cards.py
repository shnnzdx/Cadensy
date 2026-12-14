from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import delete, select, text

from app.db.models import Plan, PlanItem, TimeCard, Trip, User
from app.domain.plans.card_ordering import PositionKeyError, evenly_spaced_keys, key_between
from app.domain.plans.workspace_cards import (
    ProjectionIssue,
    initialize_workspace_cards,
    project_workspace,
)


def _plan(db) -> Plan:
    user = User(name="Card owner", email="cards@example.test")
    db.add(user)
    db.flush()
    trip = Trip(name="Independent cards", destination="Chicago", created_by_user_id=user.id)
    db.add(trip)
    db.flush()
    plan = Plan(trip_id=trip.id)
    db.add(plan)
    db.flush()
    return plan


def _activity(plan: Plan, *, title: str, hour: float, day: date = date(2026, 12, 20)) -> PlanItem:
    return PlanItem(
        plan_id=plan.id,
        day_index=1,
        day_date=day,
        start_hour=hour,
        duration_min=60,
        title=title,
        place=title,
    )


def test_initializer_keeps_activity_identity_and_creates_unbound_time_cards(db):
    plan = _plan(db)
    first = _activity(plan, title="Museum", hour=10.0)
    second = _activity(plan, title="Lunch", hour=13.0)
    db.add_all((first, second))
    db.flush()

    time_cards = initialize_workspace_cards(db, plan=plan)

    assert [card.time_value for card in time_cards] == [10.0, 13.0]
    assert [item.id for item in (first, second)] == [first.id, second.id]
    assert len({item.position_key for item in (first, second)}) == 2
    assert all(not hasattr(card, "plan_item_id") for card in time_cards)

    first_activity_key = first.position_key
    first_time = time_cards[0]
    first_time.position_key = key_between(time_cards[1].position_key, None)
    first_time.time_value = 16.0
    db.flush()
    assert first.position_key == first_activity_key

    second.position_key = key_between(None, first.position_key)
    db.flush()
    assert first_time.time_value == 16.0


def test_fractional_keys_cover_ends_repeated_gap_and_invalid_anchor_order():
    first, second = evenly_spaced_keys(2)
    before = key_between(None, first)
    after = key_between(second, None)
    repeated = [key_between(first, second)]
    for _ in range(12):
        repeated.append(key_between(repeated[-1], second))

    assert before < first < repeated[-1] < second < after
    assert repeated == sorted(repeated)
    with pytest.raises(PositionKeyError):
        key_between(second, first)


def test_projection_pairs_by_lane_rank_and_reports_unmatched_and_duplicate_times(db):
    plan = _plan(db)
    morning = _activity(plan, title="First activity", hour=8.0)
    afternoon = _activity(plan, title="Second activity", hour=14.0)
    db.add_all((morning, afternoon))
    db.flush()
    cards = list(initialize_workspace_cards(db, plan=plan))

    # Visual order is independent of chronological values.
    cards[0].time_value = 18.0
    cards[1].time_value = 9.0
    extra = TimeCard(
        plan_id=plan.id,
        day_index=1,
        day_date=morning.day_date,
        time_value=9.0,
        position_key=key_between(cards[1].position_key, None),
    )
    db.add(extra)
    db.flush()

    projection = project_workspace([*cards, extra], [morning, afternoon])
    assert [entry.time_value for entry in projection.activities] == [18.0, 9.0]
    assert projection.unpaired_time_card_ids == (extra.id,)
    assert {issue.code for issue in projection.issues} == {"time_without_activity", "duplicate_time_value"}
    assert not projection.is_complete


def test_projection_reports_activity_without_time_and_keeps_cross_day_cards(db):
    plan = _plan(db)
    first_day = _activity(plan, title="Day one", hour=10.0)
    next_day = _activity(plan, title="Day two", hour=10.0, day=date(2026, 12, 21))
    db.add_all((first_day, next_day))
    db.flush()
    cards = list(initialize_workspace_cards(db, plan=plan, activities=[first_day]))
    next_day.position_key = evenly_spaced_keys(1)[0]
    db.flush()

    projection = project_workspace(cards, [first_day, next_day])
    assert [entry.activity_card_id for entry in projection.activities] == [first_day.id, next_day.id]
    assert any(issue.code == "activity_without_time" and issue.card_id == next_day.id for issue in projection.issues)


def test_projection_uses_active_cards_and_rejects_mixed_plan_scopes(db):
    plan = _plan(db)
    active = _activity(plan, title="Active", hour=10.0)
    removed = _activity(plan, title="Removed", hour=11.0)
    removed.settledness = "removed"
    db.add_all((active, removed))
    db.flush()
    cards = list(initialize_workspace_cards(db, plan=plan))
    removed_time = TimeCard(
        plan_id=plan.id,
        day_index=1,
        day_date=active.day_date,
        time_value=11.0,
        position_key=key_between(cards[0].position_key, None),
    )
    other_plan = Plan(trip_id=plan.trip_id)
    db.add_all((removed_time, other_plan))
    db.flush()
    other_time = TimeCard(
        plan_id=other_plan.id,
        day_index=1,
        day_date=active.day_date,
        time_value=9.0,
        position_key=evenly_spaced_keys(1)[0],
    )
    db.add(other_time)
    db.flush()

    original_active_key, original_time_key = active.position_key, removed_time.position_key
    projection = project_workspace([*cards, removed_time], [active, removed], plan_id=plan.id)
    assert [entry.activity_card_id for entry in projection.activities] == [active.id]
    assert projection.unpaired_time_card_ids == (removed_time.id,)
    assert projection.issues == (ProjectionIssue("time_without_activity", active.day_date, removed_time.id),)
    assert (active.position_key, removed_time.position_key) == (original_active_key, original_time_key)
    assert project_workspace([], [], plan_id=plan.id).is_complete
    with pytest.raises(ValueError, match="cannot mix Plans"):
        project_workspace([cards[0], other_time], [active])


def test_postgresql_c_collation_matches_python_ascii_order(db):
    plan = _plan(db)
    activities = [_activity(plan, title="A", hour=10.0), _activity(plan, title="B", hour=11.0)]
    db.add_all(activities)
    db.flush()
    initialize_workspace_cards(db, plan=plan)
    persisted = db.scalars(
        select(TimeCard).where(TimeCard.plan_id == plan.id).order_by(TimeCard.position_key)
    ).all()
    assert [card.position_key for card in persisted] == sorted(card.position_key for card in persisted)


def test_repeated_publication_preserves_existing_order_and_empty_lane_marker(db):
    empty = _plan(db)
    assert initialize_workspace_cards(db, plan=empty) == ()
    assert empty.workspace_cards_initialized is True
    later = _activity(empty, title="Later", hour=11.0)
    db.add(later)
    db.flush()
    created = initialize_workspace_cards(db, plan=empty, activities=[later])
    assert len(created) == 1

    plan = Plan(trip_id=empty.trip_id)
    db.add(plan)
    db.flush()
    first = _activity(plan, title="First", hour=9.0)
    db.add(first)
    db.flush()
    initialize_workspace_cards(db, plan=plan)
    original_key = first.position_key
    second = _activity(plan, title="Second", hour=10.0)
    db.add(second)
    db.flush()
    initialize_workspace_cards(db, plan=plan, activities=[second])
    assert first.position_key == original_key
    assert len(db.scalars(select(TimeCard).where(TimeCard.plan_id == plan.id)).all()) == 2


def test_deleting_a_plan_cascades_independent_time_cards(db):
    plan = _plan(db)
    item = _activity(plan, title="Cascade", hour=10.0)
    db.add(item)
    db.flush()
    initialize_workspace_cards(db, plan=plan)
    db.execute(delete(PlanItem).where(PlanItem.plan_id == plan.id))
    db.execute(delete(Plan).where(Plan.id == plan.id))
    db.flush()
    assert db.scalar(select(TimeCard.id).where(TimeCard.plan_id == plan.id).limit(1)) is None


def test_time_card_trigger_bumps_material_changes_but_not_noop_updates(db):
    plan = _plan(db)
    item = _activity(plan, title="Revision", hour=10.0)
    db.add(item)
    db.flush()
    card = initialize_workspace_cards(db, plan=plan)[0]
    db.refresh(plan)
    before = plan.itinerary_revision
    db.execute(text("UPDATE time_card SET time_value = time_value WHERE id = :id"), {"id": card.id})
    db.flush()
    db.refresh(plan)
    assert plan.itinerary_revision == before
    db.execute(text("UPDATE time_card SET time_value = 11 WHERE id = :id"), {"id": card.id})
    db.flush()
    db.refresh(plan)
    assert plan.itinerary_revision == before + 1
    db.delete(card)
    db.flush()
    db.refresh(plan)
    assert plan.itinerary_revision == before + 2
