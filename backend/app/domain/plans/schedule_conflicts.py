"""Advisory schedule issues derived from the current independent card lanes."""

from __future__ import annotations

from collections import defaultdict
from typing import Iterable

from ...db.models import PlanItem, TimeCard
from .workspace_cards import WorkspaceProjection


def advisory_issues(
    time_cards: Iterable[TimeCard],
    activities: Iterable[PlanItem],
    projection: WorkspaceProjection,
) -> list[dict[str, object]]:
    """Return deterministic warnings without treating unknown duration as zero."""

    time_cards = tuple(time_cards)
    activities_by_id = {item.id: item for item in activities if item.settledness != "removed"}
    issues: list[dict[str, object]] = []

    duplicate_values: dict[tuple[object, float], list[str]] = defaultdict(list)
    for card in time_cards:
        duplicate_values[(card.day_date, float(card.time_value))].append(card.id)
    for (day_date, _), card_ids in sorted(duplicate_values.items(), key=lambda row: (row[0][0], row[0][1])):
        if len(card_ids) > 1:
            issues.append(_issue("duplicate_time_value", day_date, card_ids))

    by_day: dict[object, list[tuple[float, int | None, str]]] = defaultdict(list)
    for entry in projection.activities:
        item = activities_by_id.get(entry.activity_card_id)
        if item is None or entry.time_value is None:
            continue
        by_day[entry.day_date].append((float(entry.time_value), item.duration_min, item.id))

    for day_date, rows in sorted(by_day.items()):
        previous_time: float | None = None
        for time_value, _, activity_id in rows:
            if previous_time is not None and time_value < previous_time:
                issues.append(_issue("schedule_order_mismatch", day_date, [activity_id]))
            previous_time = time_value
        for index, (start, duration, activity_id) in enumerate(rows):
            for other_start, other_duration, other_id in rows[index + 1 :]:
                if duration is None or other_duration is None or duration <= 0 or other_duration <= 0:
                    issues.append(
                        _issue(
                            "schedule_overlap_uncertain",
                            day_date,
                            [activity_id, other_id],
                        )
                    )
                    continue
                end = start + duration / 60
                if start < other_start + other_duration / 60 and other_start < end:
                    issues.append(_issue("schedule_overlap", day_date, [activity_id, other_id]))

    for projected_issue in projection.issues:
        if projected_issue.code == "duplicate_time_value":
            continue
        if projected_issue.code in {"activity_without_time", "time_without_activity"}:
            issues.append(_issue(projected_issue.code, projected_issue.day_date, [projected_issue.card_id] if projected_issue.card_id else []))

    return sorted(issues, key=lambda issue: (str(issue["day_date"]), str(issue["code"]), tuple(issue["affected_card_ids"])))


def _issue(code: str, day_date: object, card_ids: list[str]) -> dict[str, object]:
    return {
        "code": code,
        "severity": "warning",
        "day_date": day_date.isoformat() if hasattr(day_date, "isoformat") else str(day_date),
        "affected_card_ids": sorted(card_ids),
    }
