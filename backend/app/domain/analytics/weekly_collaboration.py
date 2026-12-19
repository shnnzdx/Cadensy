"""Read-only North Star Section 1 weekly collaboration metric evaluator.

Measures the Architecture North Star core question:
"Can a group agree on a usable trip together and return to it when plans change?"

Rules (strictly read-only; never mutates database state):
- Calendar weeks use ``America/Chicago`` Monday 00:00:00 (inclusive) through next
  Monday 00:00:00 (exclusive) (``monday_sunday_america_chicago``).
- A trip qualifies for a Chicago week (counted once per week) iff:
  1. It is not excluded as a seed, demo, or test trip.
  2. A usable plan exists by week end (``Plan.status == 'active'`` with at least
     one non-removed ``PlanItem``, created/published on or before week end).
  3. At least 2 distinct human memberships contributed during that week via:
     - preference submission (``preferences_submitted`` / ``preferences_updated``
       activation event or ``Preference.submitted_at``),
     - committed human edit (``PlanChange`` with non-null ``actor_membership_id``
       and non-system origin), or
     - explicit approval (``ItemApproval`` or ``FinalPlanApproval``).
  4. At least 1 non-organizer membership (``role != 'organizer'``) committed a
     human edit or explicit approval on the shared plan during that week.
- System writes, retries, passive views (``invite_opened``, ``trip_created``,
  ``member_joined``, share copies), and test/demo trips are excluded.
- Return visits (trips active in a later Chicago week after an earlier qualifying
  week) are tracked separately without double-counting the weekly score.
- Guest-to-account identity continuity is reported honestly: when guest
  contributions exist, ``identity_continuity_status`` is explicitly marked
  ``"unknown_guest_to_account_unlinked"`` (never fabricated as merged).
- Output contains zero PII, private preferences, prompts, or invite links.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Collection
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import (
    ActivationEvent,
    FinalPlanApproval,
    ItemApproval,
    Plan,
    PlanChange,
    PlanItem,
    Preference,
    Trip,
    TripMembership,
    User,
)
from ...db.purge_demo_data import (
    DEMO_ONLY_EMAILS,
    FIXED_ACCOUNT_EMAILS,
    KNOWN_DEMO_TRIP_NAMES,
)

CHICAGO_TZ = ZoneInfo("America/Chicago")
WEEK_CONVENTION = "monday_sunday_america_chicago"

# System-generated PlanChange origins that never count as human edits.
SYSTEM_PLAN_CHANGE_ORIGINS = frozenset(
    {
        "ai_generate",
        "rule_generate",
        "preference_update",
    }
)

DEFAULT_EXCLUDED_EMAIL_DOMAINS = frozenset(
    {
        "cadensy.local",
        "test.local",
        "example.test",
        "invalid",
    }
)

IDENTITY_STATUS_UNKNOWN_GUEST = "unknown_guest_to_account_unlinked"
IDENTITY_STATUS_ACCOUNT_ONLY = "account_verified_only"
IDENTITY_STATUS_NONE = "no_qualifying_trips"


def chicago_week_start(moment: datetime) -> date:
    """Return the Monday calendar date (America/Chicago) for a timezone-aware timestamp."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone(CHICAGO_TZ)
    return local.date() - timedelta(days=local.weekday())


def chicago_week_bounds(week_monday: date) -> tuple[datetime, datetime]:
    """Return timezone-aware [start, end) bounds in America/Chicago for a Monday week."""
    start = datetime.combine(week_monday, time.min, tzinfo=CHICAGO_TZ)
    end = datetime.combine(week_monday + timedelta(days=7), time.min, tzinfo=CHICAGO_TZ)
    return start, end


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _email_domain(email: str | None) -> str:
    if not email or "@" not in email:
        return ""
    return email.rsplit("@", 1)[-1].strip().lower()


def _is_test_or_demo_trip(
    trip: Trip,
    *,
    member_emails: Collection[str],
    creator_email: str | None,
    excluded_trip_ids: frozenset[str],
    excluded_email_domains: frozenset[str],
    excluded_trip_names: frozenset[str],
) -> bool:
    if trip.id in excluded_trip_ids:
        return True
    if (trip.name or "").strip() in excluded_trip_names:
        return True
    all_emails = [
        e.strip().lower()
        for e in (*member_emails, creator_email)
        if isinstance(e, str) and e.strip()
    ]
    for email in all_emails:
        if email in FIXED_ACCOUNT_EMAILS or email in DEMO_ONLY_EMAILS:
            return True
        if _email_domain(email) in excluded_email_domains:
            return True
    return False


@dataclass(frozen=True)
class _MemberInfo:
    membership_id: str
    trip_id: str
    role: str
    actor_kind: str  # "account" | "guest"


def evaluate_weekly_collaboration(
    db: Session,
    *,
    start_week: date | None = None,
    end_week: date | None = None,
    excluded_trip_ids: Collection[str] = (),
    excluded_email_domains: Collection[str] = (),
    excluded_trip_names: Collection[str] = (),
) -> dict[str, object]:
    """Compute read-only weekly North Star collaborative trip counts in America/Chicago.

    Parameters
    ----------
    start_week, end_week:
        Optional inclusive Monday dates (America/Chicago) to bound reported weeks.
        If omitted, all weeks with observed human contributions are reported in order.
    excluded_trip_ids, excluded_email_domains, excluded_trip_names:
        Optional additional test/demo exclusion filters merged with the defaults.
    """
    eff_excluded_trips = frozenset(str(t) for t in excluded_trip_ids)
    eff_excluded_domains = DEFAULT_EXCLUDED_EMAIL_DOMAINS | frozenset(
        str(d).strip().lower() for d in excluded_email_domains if str(d).strip()
    )
    eff_excluded_names = frozenset(KNOWN_DEMO_TRIP_NAMES) | frozenset(
        str(n).strip() for n in excluded_trip_names if str(n).strip()
    )

    trips = list(db.scalars(select(Trip)).all())
    users_by_id = {u.id: u for u in db.scalars(select(User)).all()}
    memberships = list(db.scalars(select(TripMembership)).all())

    members_by_id: dict[str, _MemberInfo] = {}
    emails_by_trip: dict[str, list[str]] = defaultdict(list)
    for m in memberships:
        actor_kind = "guest" if m.user_id is None else "account"
        members_by_id[m.id] = _MemberInfo(
            membership_id=m.id,
            trip_id=m.trip_id,
            role=m.role,
            actor_kind=actor_kind,
        )
        if m.user_id and m.user_id in users_by_id:
            emails_by_trip[m.trip_id].append(users_by_id[m.user_id].email)

    eligible_trip_ids: set[str] = set()
    excluded_test_trip_count = 0
    for trip in trips:
        creator_email = (
            users_by_id[trip.created_by_user_id].email
            if trip.created_by_user_id in users_by_id
            else None
        )
        if _is_test_or_demo_trip(
            trip,
            member_emails=emails_by_trip.get(trip.id, ()),
            creator_email=creator_email,
            excluded_trip_ids=eff_excluded_trips,
            excluded_email_domains=eff_excluded_domains,
            excluded_trip_names=eff_excluded_names,
        ):
            excluded_test_trip_count += 1
        else:
            eligible_trip_ids.add(trip.id)

    # Determine earliest timestamp when each eligible trip has a usable plan
    # (active plan with >= 1 non-removed PlanItem).
    plans = list(
        db.scalars(
            select(Plan).where(Plan.trip_id.in_(eligible_trip_ids))
        ).all()
        if eligible_trip_ids
        else []
    )
    plans_by_id = {p.id: p for p in plans}
    active_plan_ids = {p.id for p in plans if p.status == "active"}
    active_items_by_plan: dict[str, int] = defaultdict(int)
    if active_plan_ids:
        for plan_id in db.scalars(
            select(PlanItem.plan_id).where(
                PlanItem.plan_id.in_(active_plan_ids),
                PlanItem.settledness != "removed",
            )
        ).all():
            active_items_by_plan[plan_id] += 1

    # Earliest first_plan_created activation event per trip (if present)
    first_plan_event_at: dict[str, datetime] = {}
    if eligible_trip_ids:
        for ev in db.scalars(
            select(ActivationEvent).where(
                ActivationEvent.trip_id.in_(eligible_trip_ids),
                ActivationEvent.event_name == "first_plan_created",
            )
        ).all():
            ts = _as_utc(ev.occurred_at)
            if ts is not None:
                prev = first_plan_event_at.get(ev.trip_id)
                if prev is None or ts < prev:
                    first_plan_event_at[ev.trip_id] = ts

    usable_plan_ready_at: dict[str, datetime] = {}
    for plan in plans:
        if plan.status != "active" or active_items_by_plan.get(plan.id, 0) <= 0:
            continue
        candidate_ts = first_plan_event_at.get(plan.trip_id) or _as_utc(plan.created_at)
        if candidate_ts is None:
            continue
        prev = usable_plan_ready_at.get(plan.trip_id)
        if prev is None or candidate_ts < prev:
            usable_plan_ready_at[plan.trip_id] = candidate_ts

    # Collect per-(week_monday, trip_id) human contributions:
    # - all_contributors: distinct human membership_ids (prefs + edits + approvals)
    # - shared_plan_actions: distinct human membership_ids with committed edit or explicit approval
    all_contributors: dict[tuple[date, str], set[str]] = defaultdict(set)
    shared_plan_actions: dict[tuple[date, str], set[str]] = defaultdict(set)

    def _record_contribution(
        trip_id: str,
        membership_id: str | None,
        when: datetime | None,
        *,
        is_shared_plan_action: bool,
    ) -> None:
        if trip_id not in eligible_trip_ids or not membership_id or when is None:
            return
        member = members_by_id.get(membership_id)
        if member is None or member.trip_id != trip_id:
            return
        week_monday = chicago_week_start(when)
        key = (week_monday, trip_id)
        all_contributors[key].add(membership_id)
        if is_shared_plan_action:
            shared_plan_actions[key].add(membership_id)

    if eligible_trip_ids:
        # 1a. Preference submissions via activation_event (human actors only)
        for ev in db.scalars(
            select(ActivationEvent).where(
                ActivationEvent.trip_id.in_(eligible_trip_ids),
                ActivationEvent.event_name.in_(("preferences_submitted", "preferences_updated")),
                ActivationEvent.actor_kind.in_(("account", "guest")),
                ActivationEvent.membership_id.is_not(None),
            )
        ).all():
            _record_contribution(
                ev.trip_id, ev.membership_id, ev.occurred_at, is_shared_plan_action=False
            )

        # 1b. Preference rows with submitted_at (covers direct DB writes without event rows)
        for pref in db.scalars(
            select(Preference)
            .join(TripMembership, TripMembership.id == Preference.trip_membership_id)
            .where(
                TripMembership.trip_id.in_(eligible_trip_ids),
                Preference.submitted_at.is_not(None),
            )
        ).all():
            member = members_by_id.get(pref.trip_membership_id)
            if member is not None:
                _record_contribution(
                    member.trip_id,
                    member.membership_id,
                    pref.submitted_at,
                    is_shared_plan_action=False,
                )

        # 2. Committed human edits via plan_change (exclude system origins & null actors)
        if plans_by_id:
            for change in db.scalars(
                select(PlanChange).where(
                    PlanChange.plan_id.in_(plans_by_id.keys()),
                    PlanChange.actor_membership_id.is_not(None),
                )
            ).all():
                if (change.origin or "").strip().lower() in SYSTEM_PLAN_CHANGE_ORIGINS:
                    continue
                plan = plans_by_id.get(change.plan_id)
                if plan is not None:
                    _record_contribution(
                        plan.trip_id,
                        change.actor_membership_id,
                        change.applied_at,
                        is_shared_plan_action=True,
                    )

        # 3a. Explicit item approvals
        if plans_by_id:
            for approval, plan_id in db.execute(
                select(ItemApproval, PlanItem.plan_id)
                .join(PlanItem, PlanItem.id == ItemApproval.plan_item_id)
                .where(PlanItem.plan_id.in_(plans_by_id.keys()))
            ).all():
                plan = plans_by_id.get(plan_id)
                if plan is not None:
                    _record_contribution(
                        plan.trip_id,
                        approval.trip_membership_id,
                        approval.created_at,
                        is_shared_plan_action=True,
                    )

        # 3b. Explicit final-plan approvals
        for final_approval in db.scalars(
            select(FinalPlanApproval).where(
                FinalPlanApproval.trip_id.in_(eligible_trip_ids)
            )
        ).all():
            _record_contribution(
                final_approval.trip_id,
                final_approval.membership_id,
                final_approval.approved_at,
                is_shared_plan_action=True,
            )

    # Determine ordered set of Chicago weeks to evaluate
    observed_weeks = sorted({week for week, _trip_id in all_contributors})
    if start_week is not None:
        observed_weeks = [w for w in observed_weeks if w >= start_week]
    if end_week is not None:
        observed_weeks = [w for w in observed_weeks if w <= end_week]
    if start_week is not None and end_week is not None and start_week <= end_week:
        cursor = start_week
        week_set = set(observed_weeks)
        while cursor <= end_week:
            week_set.add(cursor)
            cursor += timedelta(days=7)
        observed_weeks = sorted(week_set)

    # Track first qualifying week per trip to identify return visits in later weeks
    first_qualifying_week_by_trip: dict[str, date] = {}
    weeks_out: list[dict[str, object]] = []
    any_guest_across_report = False
    total_qualifying_trip_weeks = 0
    total_return_visit_weeks = 0

    for week_monday in observed_weeks:
        week_start_dt, week_end_dt = chicago_week_bounds(week_monday)
        week_end_utc = week_end_dt.astimezone(timezone.utc)
        week_trips = sorted(
            {trip_id for (w, trip_id) in all_contributors if w == week_monday}
        )

        qualifying_trips: list[dict[str, object]] = []
        return_visit_trip_ids: list[str] = []
        week_has_guest = False

        for trip_id in week_trips:
            contributors = all_contributors[(week_monday, trip_id)]
            plan_actions = shared_plan_actions.get((week_monday, trip_id), set())

            # Track return visit if trip already qualified in an earlier Chicago week
            prior_qual = first_qualifying_week_by_trip.get(trip_id)
            is_return_visit = prior_qual is not None and prior_qual < week_monday
            if is_return_visit and contributors:
                return_visit_trip_ids.append(trip_id)

            ready_at = usable_plan_ready_at.get(trip_id)
            has_usable_plan = ready_at is not None and ready_at < week_end_utc
            non_organizer_actions = [
                mid
                for mid in plan_actions
                if members_by_id[mid].role != "organizer"
            ]
            qualifies = (
                has_usable_plan
                and len(contributors) >= 2
                and len(non_organizer_actions) >= 1
            )
            if not qualifies:
                continue

            if trip_id not in first_qualifying_week_by_trip:
                first_qualifying_week_by_trip[trip_id] = week_monday

            account_count = sum(
                1 for mid in contributors if members_by_id[mid].actor_kind == "account"
            )
            guest_count = sum(
                1 for mid in contributors if members_by_id[mid].actor_kind == "guest"
            )
            organizer_count = sum(
                1 for mid in contributors if members_by_id[mid].role == "organizer"
            )
            non_organizer_count = len(contributors) - organizer_count

            if guest_count > 0:
                week_has_guest = True
                any_guest_across_report = True

            qualifying_trips.append(
                {
                    "trip_id": trip_id,
                    "distinct_human_contributors": len(contributors),
                    "account_contributors": account_count,
                    "guest_contributors": guest_count,
                    "organizer_contributors": organizer_count,
                    "non_organizer_contributors": non_organizer_count,
                    "non_organizer_plan_actions": len(non_organizer_actions),
                    "is_return_visit": is_return_visit,
                    "identity_continuity_status": (
                        IDENTITY_STATUS_UNKNOWN_GUEST
                        if guest_count > 0
                        else IDENTITY_STATUS_ACCOUNT_ONLY
                    ),
                }
            )

        total_qualifying_trip_weeks += len(qualifying_trips)
        total_return_visit_weeks += len(return_visit_trip_ids)
        weeks_out.append(
            {
                "week_start_chicago": week_monday.isoformat(),
                "week_end_chicago_exclusive": (week_monday + timedelta(days=7)).isoformat(),
                "week_start_utc": week_start_dt.astimezone(timezone.utc).isoformat(),
                "week_end_utc_exclusive": week_end_utc.isoformat(),
                "qualifying_trip_count": len(qualifying_trips),
                "return_visit_count": len(return_visit_trip_ids),
                "return_visit_trip_ids": return_visit_trip_ids,
                "identity_continuity_status": (
                    IDENTITY_STATUS_NONE
                    if not qualifying_trips
                    else (
                        IDENTITY_STATUS_UNKNOWN_GUEST
                        if week_has_guest
                        else IDENTITY_STATUS_ACCOUNT_ONLY
                    )
                ),
                "qualifying_trips": qualifying_trips,
            }
        )

    return {
        "timezone": "America/Chicago",
        "week_convention": WEEK_CONVENTION,
        "total_qualifying_trip_weeks": total_qualifying_trip_weeks,
        "total_return_visit_weeks": total_return_visit_weeks,
        "excluded_test_trip_count": excluded_test_trip_count,
        "identity_continuity_status": (
            IDENTITY_STATUS_NONE
            if total_qualifying_trip_weeks == 0
            else (
                IDENTITY_STATUS_UNKNOWN_GUEST
                if any_guest_across_report
                else IDENTITY_STATUS_ACCOUNT_ONLY
            )
        ),
        "weeks": weeks_out,
    }
