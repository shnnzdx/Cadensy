"""Date-aware Opening Hours Parser & Evaluator (PA-02B B03).

Backed by ``opening-hours-py==2.1.6`` (Rust ``opening-hours-rs`` Python
bindings; MIT OR Apache-2.0; zero transitive dependencies; prebuilt cp310-abi3
wheels for Windows amd64 and Linux manylinux x86_64/aarch64 on Python 3.13).

Safety invariants:
- Supports weekly schedules, multiple intervals per day (split shifts / midday
  closure), closed days, overnight opening (e.g. ``Fr-Sa 20:00-02:00``), and
  explicit date exceptions (e.g. ``2026 Oct 12 off``).
- Unparseable or unsupported syntax honestly returns ``OpeningHoursStatus.UNKNOWN``
  rather than silently assuming the venue is open.
- Public holiday / school holiday rules (``PH`` / ``SH``) without a verified
  regional holiday calendar return ``OpeningHoursStatus.UNKNOWN`` so Cadensy
  never pretends holiday hours were verified.
- Reservation requirements are tracked separately from open/closed status.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import opening_hours as oh

from .contracts import OpeningHoursEvaluation, OpeningHoursStatus

_HOLIDAY_TOKEN_RE = re.compile(r"\b(?:PH|SH)\b")


def evaluate_opening_hours(
    *,
    schedule_expr: str | None,
    day_date: date,
    start_hour: float,
    end_hour: float,
    timezone_name: str | None = None,
    source_evidence_id: str | None = None,
    explicit_date_override: str | None = None,
    reservation_required: bool | None = None,
    opens_hour_fallback: float | None = None,
    closes_hour_fallback: float | None = None,
    country_holiday_calendar_verified: bool = False,
) -> OpeningHoursEvaluation:
    """Evaluate whether an activity window [start_hour, end_hour] on ``day_date`` is open.

    Explicit date exceptions (``explicit_date_override``) take precedence over
    the weekly ``schedule_expr``.
    """
    # 1. Explicit date override (e.g. from verified official web notice for that exact date)
    if explicit_date_override is not None and explicit_date_override.strip():
        ov = explicit_date_override.strip()
        if ov.casefold() in {"off", "closed"} or ov.casefold().endswith(" off"):
            return OpeningHoursEvaluation(
                status=OpeningHoursStatus.CLOSED,
                day_date=day_date,
                start_hour=start_hour,
                end_hour=end_hour,
                timezone_name=timezone_name,
                raw_schedule=ov,
                source_evidence_id=source_evidence_id,
                reason=f"Explicit date exception marks venue closed on {day_date.isoformat()}.",
                reservation_required=reservation_required,
            )
        # If override specifies custom hours (e.g. "10:00-15:00"), evaluate as an OSM expr
        effective_expr = ov if any(ch.isalpha() for ch in ov) else f"Mo-Su {ov}"
        return _evaluate_osm_expression(
            expr=effective_expr,
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            source_evidence_id=source_evidence_id,
            reservation_required=reservation_required,
            country_holiday_calendar_verified=country_holiday_calendar_verified,
        )

    # 2. Structured OSM opening_hours expression
    if schedule_expr and schedule_expr.strip():
        return _evaluate_osm_expression(
            expr=schedule_expr.strip(),
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            source_evidence_id=source_evidence_id,
            reservation_required=reservation_required,
            country_holiday_calendar_verified=country_holiday_calendar_verified,
        )

    # 3. Fallback to simple numeric opens_hour/closes_hour when no OSM string exists
    if opens_hour_fallback is not None and closes_hour_fallback is not None:
        if closes_hour_fallback < opens_hour_fallback:
            # Overnight numeric interval
            is_open = start_hour >= opens_hour_fallback or end_hour <= closes_hour_fallback
        else:
            is_open = (
                start_hour >= opens_hour_fallback - 1e-6
                and end_hour <= closes_hour_fallback + 1e-6
            )
        return OpeningHoursEvaluation(
            status=OpeningHoursStatus.OPEN if is_open else OpeningHoursStatus.CLOSED,
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            matched_intervals=(f"{opens_hour_fallback:.2f}-{closes_hour_fallback:.2f}",),
            raw_schedule=f"{opens_hour_fallback:.2f}-{closes_hour_fallback:.2f}",
            source_evidence_id=source_evidence_id,
            reason=(
                "Within known daily opening hours."
                if is_open
                else f"Outside known daily opening hours ({opens_hour_fallback:.2f}-{closes_hour_fallback:.2f})."
            ),
            reservation_required=reservation_required,
        )

    return OpeningHoursEvaluation(
        status=OpeningHoursStatus.UNKNOWN,
        day_date=day_date,
        start_hour=start_hour,
        end_hour=end_hour,
        timezone_name=timezone_name,
        source_evidence_id=source_evidence_id,
        reason="No verified opening hours available.",
        reservation_required=reservation_required,
    )


def _evaluate_osm_expression(
    *,
    expr: str,
    day_date: date,
    start_hour: float,
    end_hour: float,
    timezone_name: str | None,
    source_evidence_id: str | None,
    reservation_required: bool | None,
    country_holiday_calendar_verified: bool,
) -> OpeningHoursEvaluation:
    # Reject unverified public/school holiday rules rather than silently assuming open
    if _HOLIDAY_TOKEN_RE.search(expr) and not country_holiday_calendar_verified:
        return OpeningHoursEvaluation(
            status=OpeningHoursStatus.UNKNOWN,
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            raw_schedule=expr,
            source_evidence_id=source_evidence_id,
            reason=(
                "Schedule contains public/school holiday rules (PH/SH) that cannot be "
                "verified without a regional holiday calendar."
            ),
            reservation_required=reservation_required,
        )

    try:
        parser = oh.OpeningHours(expr)
    except Exception as exc:
        return OpeningHoursEvaluation(
            status=OpeningHoursStatus.UNKNOWN,
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            raw_schedule=expr,
            source_evidence_id=source_evidence_id,
            reason=f"Unsupported or unparseable opening_hours syntax: {exc}",
            reservation_required=reservation_required,
        )

    start_dt = _date_hour_to_datetime(day_date, start_hour)
    end_dt = _date_hour_to_datetime(day_date, end_hour)
    if end_dt <= start_dt:
        end_dt = start_dt + timedelta(minutes=1)

    intervals = list(parser.intervals(start_dt, end_dt))
    if not intervals:
        return OpeningHoursEvaluation(
            status=OpeningHoursStatus.UNKNOWN,
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            raw_schedule=expr,
            source_evidence_id=source_evidence_id,
            reason="Opening hours parser produced no intervals for the requested window.",
            reservation_required=reservation_required,
        )

    day_start = datetime(day_date.year, day_date.month, day_date.day, 0, 0)
    day_end = day_start + timedelta(days=1)
    open_day_intervals = tuple(
        f"{iv_start.strftime('%H:%M')}-{iv_end.strftime('%H:%M')}"
        for iv_start, iv_end, iv_state, _ in parser.intervals(day_start, day_end)
        if iv_state == oh.State.OPEN
    )

    states = {iv_state for _, _, iv_state, _ in intervals}
    if oh.State.CLOSED in states:
        return OpeningHoursEvaluation(
            status=OpeningHoursStatus.CLOSED,
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            matched_intervals=open_day_intervals,
            raw_schedule=expr,
            source_evidence_id=source_evidence_id,
            reason=(
                f"Activity window {start_dt.strftime('%H:%M')}-{end_dt.strftime('%H:%M')} "
                f"on {day_date.isoformat()} falls partly or fully during closed hours."
            ),
            reservation_required=reservation_required,
        )

    if oh.State.UNKNOWN in states:
        return OpeningHoursEvaluation(
            status=OpeningHoursStatus.UNKNOWN,
            day_date=day_date,
            start_hour=start_hour,
            end_hour=end_hour,
            timezone_name=timezone_name,
            matched_intervals=open_day_intervals,
            raw_schedule=expr,
            source_evidence_id=source_evidence_id,
            reason=f"Opening status on {day_date.isoformat()} is marked unknown by schedule.",
            reservation_required=reservation_required,
        )

    return OpeningHoursEvaluation(
        status=OpeningHoursStatus.OPEN,
        day_date=day_date,
        start_hour=start_hour,
        end_hour=end_hour,
        timezone_name=timezone_name,
        matched_intervals=open_day_intervals,
        raw_schedule=expr,
        source_evidence_id=source_evidence_id,
        reason=f"Verified open during {start_dt.strftime('%H:%M')}-{end_dt.strftime('%H:%M')} on {day_date.isoformat()}.",
        reservation_required=reservation_required,
    )


def _date_hour_to_datetime(day_date: date, hour: float) -> datetime:
    base = datetime(day_date.year, day_date.month, day_date.day, 0, 0)
    return base + timedelta(minutes=int(round(hour * 60)))
