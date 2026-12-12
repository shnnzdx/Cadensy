"""Detached, read-only domain capabilities for Planner Agent.

Design invariants:
- No SQLAlchemy Session or database transaction is ever held across model
  inference or external network calls. Every DB read opens a short-lived
  Session, extracts detached domain value objects, and closes immediately.
- Authorization is checked at the capability boundary: only active,
  non-quarantined participants of ``trip_id`` may read that trip's facts.
- Privacy boundary: ``MemberConstraintPrivate`` is NEVER queried here; member
  names, user IDs, emails, and membership IDs are never included in returned
  planning briefs.
- Deterministic fixture readers implement the exact same protocols so tests
  exercise the real Planner Agent runtime without live DB or paid APIs.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date, datetime, timezone
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import (
    MemberConstraint,
    Plan,
    PlanItem,
    Preference,
    Trip,
    TripMembership,
)
from ...domain.constraints.engine import SAFE_TEXT
from ...domain.constraints.types import ConstraintKind
from ...domain.membership_policy import (
    current_participant_membership_clause,
    is_current_participant,
)
from ...domain.places import service as place_service
from .contracts import (
    AnonymousMemberPreference,
    AuthoritativePlanSummary,
    FactProvenance,
    FactSourceKind,
    HardConstraintSpec,
    PlaceEvidence,
    SoftPreferenceSummary,
    TripPlanningBrief,
)

SessionFactory = Callable[[], Session]


class PlannerAuthorizationError(PermissionError):
    """Raised when the actor is not an authorized participant of the trip."""


class PlannerTripNotFoundError(LookupError):
    """Raised when the requested trip does not exist."""


class TripFactsReader(Protocol):
    """Reads authorized, privacy-safe detached planning facts for a trip."""

    def read_trip_brief(
        self, *, trip_id: str, actor_membership_id: str
    ) -> TripPlanningBrief: ...


class PlaceEvidenceReader(Protocol):
    """Reads grounded place candidates and individual place details."""

    def search_places(
        self,
        *,
        destination: str,
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: Sequence[str] = (),
        limit: int = 12,
    ) -> tuple[PlaceEvidence, ...]: ...

    def get_place(
        self, *, destination: str, place_id: str
    ) -> PlaceEvidence | None: ...


class SqlAlchemyTripFactsReader:
    """Real Cadensy domain reader backed by short-lived owned SQLAlchemy Sessions."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    def read_trip_brief(
        self, *, trip_id: str, actor_membership_id: str
    ) -> TripPlanningBrief:
        session = self._session_factory()
        try:
            with session.begin():
                trip = session.get(Trip, trip_id)
                if trip is None:
                    raise PlannerTripNotFoundError(f"Trip not found: {trip_id}")

                actor = session.get(TripMembership, actor_membership_id)
                if (
                    actor is None
                    or actor.trip_id != trip_id
                    or not is_current_participant(actor)
                ):
                    raise PlannerAuthorizationError(
                        "Actor is not an active participant of this trip."
                    )

                active_members = list(
                    session.scalars(
                        select(TripMembership).where(
                            TripMembership.trip_id == trip_id,
                            current_participant_membership_clause(),
                        )
                    )
                )
                active_member_ids = [m.id for m in active_members]
                participant_count = len(active_member_ids)

                prefs = (
                    list(
                        session.scalars(
                            select(Preference).where(
                                Preference.trip_membership_id.in_(active_member_ids)
                            )
                        )
                    )
                    if active_member_ids
                    else []
                )

                raw_constraints = (
                    list(
                        session.scalars(
                            select(MemberConstraint).where(
                                MemberConstraint.trip_membership_id.in_(active_member_ids),
                                MemberConstraint.importance == "required",
                            )
                        )
                    )
                    if active_member_ids
                    else []
                )

                plan = session.scalar(
                    select(Plan).where(Plan.trip_id == trip_id).limit(1)
                )
                plan_summary = AuthoritativePlanSummary()
                if plan is not None:
                    plan_items = list(
                        session.scalars(
                            select(PlanItem).where(PlanItem.plan_id == plan.id)
                        )
                    )
                    locked_count = sum(
                        1
                        for item in plan_items
                        if item.settledness in {"settled", "booked"}
                    )
                    plan_summary = AuthoritativePlanSummary(
                        plan_id=plan.id,
                        status=plan.status,
                        revision=int(plan.revision or 0),
                        item_count=len(plan_items),
                        locked_or_booked_count=locked_count,
                    )

                hard_constraints = _aggregate_hard_constraints(
                    raw_constraints=raw_constraints,
                    prefs=prefs,
                )
                soft_prefs = _aggregate_soft_preferences(prefs)
                member_prefs = _anonymize_member_preferences(prefs)

                unknown_facts: list[str] = []
                if trip.preferred_start_date is None or trip.preferred_end_date is None:
                    unknown_facts.append("trip_dates")
                if not prefs:
                    unknown_facts.append("member_preferences")

                now_iso = datetime.now(timezone.utc).isoformat()
                return TripPlanningBrief(
                    trip_id=trip.id,
                    trip_name=trip.name,
                    destination=place_service.normalize_destination(trip.destination),
                    start_date=trip.preferred_start_date,
                    end_date=trip.preferred_end_date,
                    currency=trip.currency or "USD",
                    participant_count=participant_count,
                    hard_constraints=hard_constraints,
                    soft_preferences=soft_prefs,
                    member_preferences=member_prefs,
                    authoritative_plan=plan_summary,
                    unknown_facts=tuple(unknown_facts),
                    provenance=FactProvenance(
                        source=FactSourceKind.CADENSY_TRIP_STORE,
                        source_ref=f"trip:{trip.id}:rev:{plan_summary.revision}",
                        retrieved_at_iso=now_iso,
                        verified=True,
                    ),
                )
        finally:
            session.close()


class CadensyPlaceCacheReader:
    """Detached reader over Cadensy's Place cache via ``read_planner_cache``.

    Does not issue live paid/external HTTP requests during PA-01 and never holds
    a DB transaction across model calls.
    """

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    def _load_all(self, destination: str) -> tuple[PlaceEvidence, ...]:
        snapshot = place_service.read_planner_cache(self._session_factory, destination)
        now_iso = datetime.now(timezone.utc).isoformat()
        results: list[PlaceEvidence] = []
        for idx, place in enumerate(snapshot.candidates):
            place_id = place.candidate_id or f"cache-{idx}"
            tags = tuple(place.tags)
            is_meal = _looks_like_meal(tags, place.category)
            results.append(
                PlaceEvidence(
                    place_id=place_id,
                    name=place.name,
                    local_name=place.local_name,
                    destination=snapshot.destination,
                    category=place.category,
                    address=place.address,
                    latitude=place.latitude,
                    longitude=place.longitude,
                    price_per_person=place.price,
                    duration_min=place.duration_min,
                    opens_hour=place.opens,
                    closes_hour=place.closes,
                    opening_hours_text=place.opening_hours,
                    is_meal_venue=is_meal,
                    tags=tags,
                    dietary_tags=tuple(place.diet),
                    provenance=FactProvenance(
                        source=FactSourceKind.CADENSY_PLACE_CACHE,
                        source_ref=f"{place.source}:{place_id}",
                        retrieved_at_iso=now_iso,
                        verified=True,
                    ),
                )
            )
        return tuple(results)

    def search_places(
        self,
        *,
        destination: str,
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: Sequence[str] = (),
        limit: int = 12,
    ) -> tuple[PlaceEvidence, ...]:
        all_places = self._load_all(destination)
        return _filter_places(
            all_places,
            query=query,
            category=category,
            meal_only=meal_only,
            tags=tags,
            limit=limit,
        )

    def get_place(
        self, *, destination: str, place_id: str
    ) -> PlaceEvidence | None:
        for place in self._load_all(destination):
            if place.place_id == place_id:
                return place
        return None


class InMemoryTripFactsReader:
    """Deterministic fixture reader enforcing trip + actor scope isolation."""

    def __init__(
        self,
        briefs_by_trip: dict[str, TripPlanningBrief],
        allowed_members_by_trip: dict[str, set[str]],
    ) -> None:
        self._briefs = dict(briefs_by_trip)
        self._allowed = {
            trip_id: set(members)
            for trip_id, members in allowed_members_by_trip.items()
        }

    def read_trip_brief(
        self, *, trip_id: str, actor_membership_id: str
    ) -> TripPlanningBrief:
        if trip_id not in self._briefs:
            raise PlannerTripNotFoundError(f"Trip not found: {trip_id}")
        if actor_membership_id not in self._allowed.get(trip_id, set()):
            raise PlannerAuthorizationError(
                "Actor is not an active participant of this trip."
            )
        return self._briefs[trip_id]


class InMemoryPlaceEvidenceReader:
    """Deterministic fixture place reader for tests and offline evaluation."""

    def __init__(self, places_by_destination: dict[str, Sequence[PlaceEvidence]]) -> None:
        self._by_dest = {
            place_service.normalize_destination(dest).casefold(): tuple(places)
            for dest, places in places_by_destination.items()
        }

    def search_places(
        self,
        *,
        destination: str,
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: Sequence[str] = (),
        limit: int = 12,
    ) -> tuple[PlaceEvidence, ...]:
        key = place_service.normalize_destination(destination).casefold()
        pool = self._by_dest.get(key, ())
        return _filter_places(
            pool,
            query=query,
            category=category,
            meal_only=meal_only,
            tags=tags,
            limit=limit,
        )

    def get_place(
        self, *, destination: str, place_id: str
    ) -> PlaceEvidence | None:
        key = place_service.normalize_destination(destination).casefold()
        for place in self._by_dest.get(key, ()):
            if place.place_id == place_id:
                return place
        return None


def _filter_places(
    pool: Sequence[PlaceEvidence],
    *,
    query: str | None,
    category: str | None,
    meal_only: bool | None,
    tags: Sequence[str],
    limit: int,
) -> tuple[PlaceEvidence, ...]:
    q = (query or "").strip().casefold()
    cat = (category or "").strip().casefold()
    wanted_tags = {t.strip().casefold() for t in tags if t and t.strip()}
    bounded_limit = max(1, min(limit, 30))

    matched: list[PlaceEvidence] = []
    for place in pool:
        if meal_only is True and not place.is_meal_venue:
            continue
        if meal_only is False and place.is_meal_venue:
            continue
        if cat:
            place_cat = (place.category or "").casefold()
            tag_set = {t.casefold() for t in place.tags}
            if cat not in place_cat and cat not in tag_set:
                continue
        if wanted_tags:
            place_tags = {t.casefold() for t in (*place.tags, *place.dietary_tags)}
            if not wanted_tags.issubset(place_tags):
                continue
        if q:
            haystack = " ".join(
                part
                for part in (
                    place.name,
                    place.local_name or "",
                    place.category or "",
                    place.address or "",
                    " ".join(place.tags),
                    " ".join(place.dietary_tags),
                )
                if part
            ).casefold()
            if q not in haystack:
                continue
        matched.append(place)
        if len(matched) >= bounded_limit:
            break
    return tuple(matched)


def _looks_like_meal(tags: tuple[str, ...], category: str | None) -> bool:
    normalized = {t.casefold() for t in tags}
    if category:
        normalized.add(category.casefold())
    return bool(
        normalized
        & {"restaurant", "cafe", "catering", "dining", "brunch", "bistro", "bakery"}
    )


def _aggregate_hard_constraints(
    *,
    raw_constraints: Sequence[MemberConstraint],
    prefs: Sequence[Preference],
) -> tuple[HardConstraintSpec, ...]:
    """Anonymize and normalize required constraints without leaking identity."""
    specs: list[HardConstraintSpec] = []

    for idx, row in enumerate(raw_constraints, start=1):
        try:
            kind_enum = ConstraintKind(row.kind)
            safe_text = SAFE_TEXT[kind_enum]
        except ValueError:
            safe_text = "A member has a required planning constraint."
        params = dict(row.params or {})
        specs.append(
            HardConstraintSpec(
                constraint_id=f"hc-{idx}",
                kind=row.kind,
                params=params,
                safe_summary=safe_text,
                affected_member_count=1,
            )
        )

    max_budgets = [
        float(p.maximum_budget)
        for p in prefs
        if p.maximum_budget is not None and p.maximum_budget >= 0
    ]
    if max_budgets:
        tightest = min(max_budgets)
        specs.append(
            HardConstraintSpec(
                constraint_id="hc-budget-ceiling",
                kind=ConstraintKind.BUDGET_CEILING.value,
                params={"max_total_per_person": tightest},
                safe_summary=SAFE_TEXT[ConstraintKind.BUDGET_CEILING],
                affected_member_count=len(max_budgets),
            )
        )

    avail_starts = [p.available_start_date for p in prefs if p.available_start_date]
    avail_ends = [p.available_end_date for p in prefs if p.available_end_date]
    if avail_starts or avail_ends:
        shared_start: date | None = max(avail_starts) if avail_starts else None
        shared_end: date | None = min(avail_ends) if avail_ends else None
        params_dr: dict[str, str] = {}
        if shared_start is not None:
            params_dr["start"] = shared_start.isoformat()
        if shared_end is not None:
            params_dr["end"] = shared_end.isoformat()
        specs.append(
            HardConstraintSpec(
                constraint_id="hc-date-range",
                kind=ConstraintKind.DATE_RANGE.value,
                params=params_dr,
                safe_summary=SAFE_TEXT[ConstraintKind.DATE_RANGE],
                affected_member_count=max(len(avail_starts), len(avail_ends)),
            )
        )

    return tuple(specs)


def _aggregate_soft_preferences(prefs: Sequence[Preference]) -> SoftPreferenceSummary:
    interests: list[str] = []
    seen_interests: set[str] = set()
    styles: list[str] = []
    seen_styles: set[str] = set()
    ideals: list[float] = []

    for pref in prefs:
        for interest in pref.top_interests or ():
            cleaned = str(interest).strip()
            if cleaned and cleaned.casefold() not in seen_interests:
                seen_interests.add(cleaned.casefold())
                interests.append(cleaned)
        if pref.travel_style:
            cleaned_style = pref.travel_style.strip()
            if cleaned_style and cleaned_style.casefold() not in seen_styles:
                seen_styles.add(cleaned_style.casefold())
                styles.append(cleaned_style)
        if pref.ideal_budget is not None and pref.ideal_budget >= 0:
            ideals.append(float(pref.ideal_budget))

    ideal_avg = round(sum(ideals) / len(ideals), 2) if ideals else None
    return SoftPreferenceSummary(
        interests=tuple(interests),
        travel_styles=tuple(styles),
        ideal_budget_per_person=ideal_avg,
    )


def _anonymize_member_preferences(
    prefs: Sequence[Preference],
) -> tuple[AnonymousMemberPreference, ...]:
    """Preserve per-member soft preference diversity without exposing identity."""
    profiles: list[AnonymousMemberPreference] = []
    for idx, pref in enumerate(prefs, start=1):
        interests = tuple(
            str(item).strip()
            for item in (pref.top_interests or ())
            if str(item).strip()
        )
        style = pref.travel_style.strip() if pref.travel_style else None
        ideal = (
            float(pref.ideal_budget)
            if pref.ideal_budget is not None and pref.ideal_budget >= 0
            else None
        )
        profiles.append(
            AnonymousMemberPreference(
                member_slot=f"member_{idx}",
                interests=interests,
                travel_style=style,
                ideal_budget_per_person=ideal,
            )
        )
    return tuple(profiles)
