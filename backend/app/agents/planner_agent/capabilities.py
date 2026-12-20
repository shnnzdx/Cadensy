"""Detached, read-only domain capabilities for Planner Agent.

Design invariants:
- No SQLAlchemy Session or database transaction is ever held across model
  inference or external network calls. Every DB read opens a short-lived
  Session, extracts detached domain value objects, and closes immediately.
- Authorization is checked at the capability boundary: only active,
  non-quarantined participants of ``trip_id`` may read that trip's facts.
- Privacy boundary: only constraint visibility metadata is read from
  MemberConstraintPrivate. Private text and member identities are excluded
  from the detached brief.
- Deterministic fixture readers implement the exact same protocols so tests
  exercise the real Planner Agent runtime without live DB or paid APIs.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
import hashlib
from datetime import date, datetime, timezone
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models import (
    MemberConstraint,
    MemberConstraintPrivate,
    Plan,
    PlanItem,
    TimeCard,
    Preference,
    Trip,
    TripMembership,
)
from ...domain.constraints.engine import SAFE_TEXT
from ...domain.constraints.types import ConstraintKind
from ...domain.plans.workspace_cards import project_workspace
from ...domain.plans.current_plan import current_plan_for_trip
from ...domain.membership_policy import (
    current_participant_membership_clause,
    is_current_participant,
)
from ...domain.destination_knowledge.fx import resolve_effective_budget_for_trip
from ...domain.preferences.service import normalize_visibility, stored_place_requests
from ...domain.places import service as place_service
from .contracts import (
    AnonymousMemberPreference,
    AuthoritativePlanSummary,
    FactProvenance,
    FactSourceKind,
    FlexibleConstraintSpec,
    HardConstraintSpec,
    PlaceEvidence,
    ProtectedCommitment,
    SoftPreferenceSummary,
    SpecificPlaceRequest,
    TripPlanningBrief,
)
from .place_query import filter_places_normalized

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
        with self._session_factory() as session:
            with session.begin():
                return self.read_in_session(session, trip_id=trip_id, actor_membership_id=actor_membership_id)

    def read_in_session(self, session, *, trip_id, actor_membership_id):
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
                ).order_by(TripMembership.id)
            )
        )
        active_member_ids = [m.id for m in active_members]
        participant_count = len(active_member_ids)

        prefs = (
            list(
                session.scalars(
                    select(Preference).where(
                        Preference.trip_membership_id.in_(active_member_ids)
                    ).order_by(Preference.trip_membership_id)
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
                    ).order_by(MemberConstraint.kind, MemberConstraint.id)
                )
            )
            if active_member_ids
            else []
        )

        plan = current_plan_for_trip(session, trip_id)
        plan_summary = AuthoritativePlanSummary()
        protected_commitments: tuple[ProtectedCommitment, ...] = ()
        if plan is not None:
            plan_items = list(
                session.scalars(
                    select(PlanItem).where(PlanItem.plan_id == plan.id)
                )
            )
            locked_count = sum(
                1
                for item in plan_items
                if item.settledness in {"settled", "booked"} or item.consensus_protected_at is not None
            )
            time_cards = list(session.scalars(select(TimeCard).where(TimeCard.plan_id == plan.id)))
            projection = project_workspace(time_cards, plan_items, plan_id=plan.id)
            times = {row.activity_card_id: row.time_value for row in projection.activities}
            time_ids = {row.activity_card_id: row.time_card_id for row in projection.activities}
            protected_commitments = tuple(
                ProtectedCommitment(
                    item_id=item.id,
                    day_date=item.day_date,
                    start_hour=times.get(item.id) if plan.workspace_cards_initialized else item.start_hour,
                    duration_min=item.duration_min,
                    title=item.title,
                    place=item.place,
                    protection=("booked" if item.settledness == "booked" else "consensus" if item.consensus_protected_at is not None else "settled"),
                    price_per_person=item.price_per_person,
                    price_source=item.source,
                    latitude=item.lat,
                    longitude=item.lng,
                    time_card_id=time_ids.get(item.id) if plan.workspace_cards_initialized else None,
                    tags=tuple(item.tags or ()),
                    dietary_tags=tuple(item.dietary_tags or ()),
                    is_meal=bool(item.is_meal),
                    currency=plan.currency,
                )
                for item in sorted(plan_items, key=lambda i: (i.day_date, i.position_key, i.id))
                if item.settledness != "removed" and (item.settledness in {"settled", "booked"} or item.consensus_protected_at is not None)
            )
            plan_summary = AuthoritativePlanSummary(
                plan_id=plan.id,
                status=plan.status,
                revision=int(plan.revision or 0),
                itinerary_revision=int(plan.itinerary_revision or 0),
                item_count=sum(1 for item in plan_items if item.settledness != "removed"),
                locked_or_booked_count=locked_count,
            )

        submitted_ids = {m.id for m in active_members if m.status == "preferences_submitted"}
        # Historical submissions can lack a timestamp. The membership status
        # remains authoritative for reading those preferences.
        submitted_prefs = [p for p in prefs if p.trip_membership_id in submitted_ids]
        trip_currency = (trip.currency or "USD").strip().upper()
        effective_budgets = {
            p.trip_membership_id: resolve_effective_budget_for_trip(
                session, p, trip_currency
            )
            for p in submitted_prefs
        }
        hard_constraints = _aggregate_hard_constraints(
            raw_constraints=[row for row in raw_constraints if row.importance == "required"],
            prefs=submitted_prefs,
            trip_currency=trip_currency,
            effective_budgets=effective_budgets,
        )
        unresolved_max_reasons = [
            effective_budgets[p.trip_membership_id].unresolved_reason or "fx_unavailable"
            for p in submitted_prefs
            if p.maximum_budget is not None
            and p.maximum_budget >= 0
            and effective_budgets[p.trip_membership_id].conversion_status == "unresolved"
        ]
        if unresolved_max_reasons:
            hard_constraints += (HardConstraintSpec(
                "hc-budget-currency", "budget_ceiling",
                {"currency_unverified": True, "reason": unresolved_max_reasons[0]},
                "Required budget currency needs conversion.",
            ),)
        flexible_constraints = _aggregate_flexible_constraints(
            [row for row in raw_constraints if row.importance == "flexible"]
        )
        soft_prefs = _aggregate_soft_preferences(
            submitted_prefs, effective_budgets=effective_budgets
        )
        # Read visibility metadata only. Private wording never enters this reader.
        # Legacy 'organizer' rows are conservatively normalized to 'planning_only'.
        visibility = {
            cid: normalize_visibility(vis)
            for cid, vis in session.execute(
                select(MemberConstraintPrivate.constraint_id, MemberConstraintPrivate.visibility)
                .where(MemberConstraintPrivate.constraint_id.in_([r.id for r in raw_constraints]))
            ).all()
        }
        member_prefs = _member_profiles(
            active_members,
            submitted_prefs,
            raw_constraints,
            visibility,
            effective_budgets=effective_budgets,
            trip_currency=trip_currency,
        )

        unknown_facts: list[str] = []
        if trip.preferred_start_date is None or trip.preferred_end_date is None:
            unknown_facts.append("trip_dates")
        if not prefs:
            unknown_facts.append("member_preferences")
        elif len(prefs) < participant_count:
            unknown_facts.append("member_preferences_incomplete")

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
            flexible_constraints=flexible_constraints,
            protected_commitments=protected_commitments,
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
            destination=destination,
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
            destination=destination,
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
    destination: str = "",
    query: str | None,
    category: str | None,
    meal_only: bool | None,
    tags: Sequence[str],
    limit: int,
) -> tuple[PlaceEvidence, ...]:
    matched, _ = filter_places_normalized(
        pool,
        destination=destination,
        query=query,
        category=category,
        meal_only=meal_only,
        tags=tags,
        limit=limit,
    )
    return matched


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
    trip_currency: str | None = None,
    effective_budgets: dict[str, Any] | None = None,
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

    max_budgets: list[float] = []
    for p in prefs:
        if p.maximum_budget is None or p.maximum_budget < 0:
            continue
        if effective_budgets is not None and p.trip_membership_id in effective_budgets:
            eff = effective_budgets[p.trip_membership_id]
            if (
                eff.conversion_status in ("same_currency", "resolved")
                and eff.maximum_budget is not None
                and eff.maximum_budget >= 0
            ):
                max_budgets.append(float(eff.maximum_budget))
        elif trip_currency is None or (p.currency or trip_currency).strip().upper() == trip_currency:
            max_budgets.append(float(p.maximum_budget))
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


def _aggregate_flexible_constraints(
    rows: Sequence[MemberConstraint],
) -> tuple[FlexibleConstraintSpec, ...]:
    specs: list[FlexibleConstraintSpec] = []
    safe_labels = {
        ConstraintKind.TIME_WINDOW: "Preferred time window.",
        ConstraintKind.BUDGET_CEILING: "Preferred spending ceiling.",
        ConstraintKind.DATE_RANGE: "Preferred date range.",
        ConstraintKind.WALK_LIMIT: "Preferred walking limit.",
        ConstraintKind.DIETARY: "Preferred dietary option.",
        ConstraintKind.AVOID_TAG: "Preferred tag to avoid.",
    }
    for index, row in enumerate(rows, start=1):
        try:
            safe_text = safe_labels[ConstraintKind(row.kind)]
        except ValueError:
            safe_text = "A member has a flexible planning preference."
        specs.append(FlexibleConstraintSpec(
            constraint_id=f"fc-{index}",
            kind=row.kind,
            params=dict(row.params or {}),
            safe_summary=safe_text,
        ))
    return tuple(specs)


def _normalize_interest_selections(raw_selections: Any) -> tuple[dict[str, Any], ...]:
    """Normalize persisted structured interest_selections into immutable tuples of dicts."""
    if not isinstance(raw_selections, (list, tuple)):
        return ()
    normalized: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str]] = set()
    for item in raw_selections:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip().casefold()
        if kind not in {"destination_experience", "general", "custom"}:
            continue
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        experience_id = str(item.get("experience_id")).strip() if item.get("experience_id") else None
        semantic_key = str(item.get("semantic_key")).strip() if item.get("semantic_key") else None
        destination_key = str(item.get("destination_key")).strip() if item.get("destination_key") else None
        parents = tuple(
            str(cat).strip().casefold()
            for cat in (item.get("parent_categories") or ())
            if str(cat).strip()
        )
        dedupe_key = (kind, (semantic_key or experience_id or label).casefold())
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        normalized.append(
            {
                "kind": kind,
                "experience_id": experience_id,
                "semantic_key": semantic_key,
                "label": label,
                "parent_categories": parents,
                "destination_key": destination_key,
                "model_disclosure": item.get("model_disclosure") is True,
            }
        )
    return tuple(normalized)


def _aggregate_soft_preferences(
    prefs: Sequence[Preference],
    *,
    effective_budgets: dict[str, Any] | None = None,
) -> SoftPreferenceSummary:
    interests: list[str] = []
    seen_interests: set[str] = set()
    selections: list[dict[str, Any]] = []
    seen_selection_keys: set[tuple[str, str]] = set()
    styles: list[str] = []
    seen_styles: set[str] = set()
    ideals: list[float] = []

    for pref in prefs:
        pref_selections = _normalize_interest_selections(
            getattr(pref, "interest_selections", None)
        )
        for sel in pref_selections:
            sel_key = (
                sel["kind"],
                (sel.get("semantic_key") or sel.get("experience_id") or sel["label"]).casefold(),
            )
            if sel_key not in seen_selection_keys:
                seen_selection_keys.add(sel_key)
                selections.append(sel)
            lbl = sel["label"]
            if lbl and lbl.casefold() not in seen_interests:
                seen_interests.add(lbl.casefold())
                interests.append(lbl)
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
        if effective_budgets is not None and pref.trip_membership_id in effective_budgets:
            eff = effective_budgets[pref.trip_membership_id]
            if (
                eff.conversion_status in ("same_currency", "resolved")
                and eff.ideal_budget is not None
                and eff.ideal_budget >= 0
            ):
                ideals.append(float(eff.ideal_budget))
        elif pref.ideal_budget is not None and pref.ideal_budget >= 0:
            ideals.append(float(pref.ideal_budget))

    ideal_avg = round(sum(ideals) / len(ideals), 2) if ideals else None
    return SoftPreferenceSummary(
        interests=tuple(interests),
        travel_styles=tuple(styles),
        ideal_budget_per_person=ideal_avg,
        interest_selections=tuple(selections),
    )


def _anonymize_member_preferences(
    prefs: Sequence[Preference],
) -> tuple[AnonymousMemberPreference, ...]:
    """Preserve per-member soft preference diversity without exposing identity."""
    profiles: list[AnonymousMemberPreference] = []
    for idx, pref in enumerate(prefs, start=1):
        structured_selections = _normalize_interest_selections(
            getattr(pref, "interest_selections", None)
        )
        interests = tuple(
            str(item).strip()
            for item in (pref.top_interests or ())
            if str(item).strip()
        )
        if not interests and structured_selections:
            interests = tuple(sel["label"] for sel in structured_selections)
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
                interest_selections=structured_selections,
                place_requests=tuple(SpecificPlaceRequest(**r) for r in stored_place_requests(pref.interest_selections)),
            )
        )
    return tuple(profiles)


def _member_profiles(
    members,
    prefs,
    constraints,
    visibility,
    *,
    effective_budgets: dict[str, Any] | None = None,
    trip_currency: str | None = None,
) -> tuple[AnonymousMemberPreference, ...]:
    """Join by membership before removing identity. Missing submissions retain a slot."""
    by_member = {p.trip_membership_id: p for p in prefs}
    result = []
    for member in members:
        pref = by_member.get(member.id)
        # Legacy submitted rows may lack a timestamp. Membership status is
        # the product's authoritative submission state.
        submitted = bool(pref and member.status == "preferences_submitted")
        rows = [r for r in constraints if r.trip_membership_id == member.id]
        flexible = tuple(
            replace(_aggregate_flexible_constraints([r])[0], visibility=visibility.get(r.id, "planning_only"))
            for r in rows if r.importance == "flexible"
        )
        required = tuple(
            replace(_aggregate_hard_constraints(raw_constraints=[r], prefs=())[0],
                    visibility=visibility.get(r.id, "planning_only"))
            for r in rows if r.importance == "required"
        )
        eff = effective_budgets.get(member.id) if (submitted and effective_budgets is not None) else None
        if submitted and eff is not None:
            if eff.conversion_status in ("same_currency", "resolved"):
                ideal_amount = float(eff.ideal_budget) if (eff.ideal_budget is not None and eff.ideal_budget >= 0) else None
                ideal_currency = eff.trip_currency
            else:
                ideal_amount = None
                ideal_currency = eff.raw_currency
        elif submitted and pref is not None:
            ideal_amount = float(pref.ideal_budget) if (pref.ideal_budget is not None and pref.ideal_budget >= 0) else None
            ideal_currency = (pref.currency.strip().upper() if pref.currency else trip_currency)
        else:
            ideal_amount = None
            ideal_currency = None

        raw_selections = getattr(pref, "interest_selections", None) if pref is not None else None
        structured_selections = _normalize_interest_selections(raw_selections) if submitted else ()
        legacy_interests = (
            tuple(str(x).strip() for x in (pref.top_interests or ()) if str(x).strip())
            if submitted
            else ()
        )
        if submitted and not legacy_interests and structured_selections:
            legacy_interests = tuple(sel["label"] for sel in structured_selections)

        result.append(AnonymousMemberPreference(
            member_slot="member_" + hashlib.sha256(member.id.encode()).hexdigest()[:20],
            interests=legacy_interests,
            interest_selections=structured_selections,
            place_requests=tuple(SpecificPlaceRequest(**r) for r in stored_place_requests(raw_selections)) if submitted else (),
            travel_style=(pref.travel_style.strip() or None) if (submitted and pref.travel_style) else None,
            ideal_budget_per_person=ideal_amount,
            submitted=submitted,
            budget_currency=ideal_currency,
            budget_visibility=normalize_visibility(pref.budget_visibility if pref else None),
            flexible_constraints=flexible,
            required_constraints=required,
        ))
    return tuple(result)
