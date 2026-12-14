"""CW-01 independent-card initialization and deterministic itinerary projection."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import Plan, PlanItem, TimeCard
from .card_ordering import evenly_spaced_keys


@dataclass(frozen=True)
class ProjectedActivity:
    activity_card_id: str
    day_date: date
    activity_position_key: str
    time_card_id: str | None
    time_position_key: str | None
    time_value: float | None


@dataclass(frozen=True)
class ProjectionIssue:
    code: str
    day_date: date
    card_id: str | None = None


@dataclass(frozen=True)
class WorkspaceProjection:
    activities: tuple[ProjectedActivity, ...]
    unpaired_time_card_ids: tuple[str, ...]
    issues: tuple[ProjectionIssue, ...]

    @property
    def is_complete(self) -> bool:
        return not self.issues


def initialize_workspace_cards(
    db: Session,
    *,
    plan: Plan,
    activities: Sequence[PlanItem] | None = None,
) -> tuple[TimeCard, ...]:
    """Initialize independent lanes from a candidate/legacy activity sequence.

    This is a one-way initialization boundary, not a synchronizer: it refuses
    to run when the Plan already owns TimeCards.  Both lanes receive their own
    position keys and no relationship is stored between individual rows.
    """

    existing = db.scalar(select(TimeCard.id).where(TimeCard.plan_id == plan.id).limit(1))
    if existing is not None:
        raise ValueError("Workspace cards are already initialized for this Plan")
    source = list(activities) if activities is not None else list(
        db.scalars(select(PlanItem).where(PlanItem.plan_id == plan.id)).all()
    )
    by_day: dict[tuple[int, date], list[PlanItem]] = defaultdict(list)
    for activity in source:
        if activity.plan_id != plan.id:
            raise ValueError("Activity card belongs to a different Plan")
        by_day[(activity.day_index, activity.day_date)].append(activity)

    time_cards: list[TimeCard] = []
    for (day_index, day_date), day_activities in sorted(by_day.items(), key=lambda entry: entry[0]):
        # This is only the legacy-to-workspace conversion order.  Projection
        # thereafter reads the two position-key lanes, never start_hour.
        ordered = sorted(day_activities, key=lambda item: (item.start_hour, item.id))
        for activity, key in zip(ordered, evenly_spaced_keys(len(ordered)), strict=True):
            activity.position_key = key
            time_card = TimeCard(
                plan_id=plan.id,
                day_index=day_index,
                day_date=day_date,
                time_value=activity.start_hour,
                position_key=key,
            )
            db.add(time_card)
            time_cards.append(time_card)
    db.flush()
    return tuple(time_cards)


def project_workspace(
    time_cards: Iterable[TimeCard], activities: Iterable[PlanItem]
) -> WorkspaceProjection:
    """Pair same-day independent lanes by rank without mutating either lane."""

    times_by_day: dict[date, list[TimeCard]] = defaultdict(list)
    activities_by_day: dict[date, list[PlanItem]] = defaultdict(list)
    for card in time_cards:
        times_by_day[card.day_date].append(card)
    for card in activities:
        activities_by_day[card.day_date].append(card)

    projected: list[ProjectedActivity] = []
    unpaired_times: list[str] = []
    issues: list[ProjectionIssue] = []
    for day_date in sorted(set(times_by_day) | set(activities_by_day)):
        times = sorted(times_by_day[day_date], key=lambda card: (card.position_key, card.id))
        day_activities = sorted(
            activities_by_day[day_date], key=lambda card: (card.position_key, card.id)
        )
        seen_times: set[float] = set()
        for time_card in times:
            if time_card.time_value in seen_times:
                issues.append(ProjectionIssue("duplicate_time_value", day_date, time_card.id))
            seen_times.add(time_card.time_value)
        for index, activity in enumerate(day_activities):
            time_card = times[index] if index < len(times) else None
            if time_card is None:
                issues.append(ProjectionIssue("activity_without_time", day_date, activity.id))
            projected.append(
                ProjectedActivity(
                    activity_card_id=activity.id,
                    day_date=day_date,
                    activity_position_key=activity.position_key,
                    time_card_id=time_card.id if time_card else None,
                    time_position_key=time_card.position_key if time_card else None,
                    time_value=time_card.time_value if time_card else None,
                )
            )
        for time_card in times[len(day_activities):]:
            unpaired_times.append(time_card.id)
            issues.append(ProjectionIssue("time_without_activity", day_date, time_card.id))
    return WorkspaceProjection(
        activities=tuple(projected),
        unpaired_time_card_ids=tuple(unpaired_times),
        issues=tuple(issues),
    )
