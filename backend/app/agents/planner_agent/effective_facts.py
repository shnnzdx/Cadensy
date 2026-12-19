"""Effective Fact Resolver (PA-02B B01).

Pure, deterministic, framework-neutral resolution layer:
    PlaceEvidence + EvidenceStore + Activity Context -> EffectiveActivityFacts

Design invariants:
- NEVER mutates ``PlaceEvidence`` or deletes historical ``EvidenceStore`` rows.
- Agent, Draft projection, and Independent Validator all call this resolver so
  displayed costs and strict constraint checks never silently diverge.
- Respects verification level: ``SOURCE_CITED`` (semantically unverified) or
  ``ESTIMATED`` facts may inform estimates, but NEVER unlock strict budget or
  hard-constraint ``SATISFIED``.
- Respects applicability context: weekday vs weekend, exact date, audience,
  currency, and pricing unit.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from datetime import date
from math import isfinite
from typing import Any

from .contracts import (
    CostEstimate,
    CostKind,
    CostScope,
    DraftActivity,
    DraftDay,
    DraftItinerary,
    EffectiveActivityFacts,
    EvidenceStatus,
    FactEvidence,
    PlaceEvidence,
    PricingUnit,
    TransportMode,
    TripPlanningBrief,
    VerificationLevel,
)
from .cost_model import aggregate_cost_intervals
from .evidence import EvidenceStore


def reproject_draft_with_effective_facts(
    *,
    draft: DraftItinerary,
    brief: TripPlanningBrief,
    verified_places: Mapping[str, PlaceEvidence],
    evidence_store: EvidenceStore | None = None,
) -> DraftItinerary:
    """Deterministically re-project a DraftItinerary using current Effective Facts (FIX-03).

    Guarantees that returned Draft cost intervals, per-activity prices, and
    active evidence IDs always match the final Independent Validator view even
    if new research evidence was recorded after the last ``update_draft_itinerary``
    call.
    """
    collected_costs: list[CostEstimate] = []
    effective_ev_ids: list[str] = []
    unverified_present = False
    projected_days: list[DraftDay] = []

    for day in draft.days:
        projected_acts: list[DraftActivity] = []
        sorted_acts = sorted(day.activities, key=lambda a: a.start_hour)
        for act in sorted_acts:
            evidence = verified_places.get(act.place_id)
            if evidence_store and not evidence_store.is_place_eligible(act.place_id):
                unverified_present = True
                projected_acts.append(replace(
                    act, price_per_person=None, source="unverified",
                    unknown_fields=("invalidated_identity", "price", "opening_hours"),
                    cost_kind=CostKind.UNKNOWN, cost_lower_bound=None, cost_upper_bound=None,
                    cost_upper_reliable=False, cost_currency=brief.currency,
                ))
                continue
            if evidence is None:
                unverified_present = True
                projected_acts.append(act)
                continue
            eff = resolve_effective_activity_facts(
                place=evidence,
                day_date=day.day_date,
                trip_currency=brief.currency,
                participant_count=max(1, brief.participant_count),
                evidence_store=evidence_store,
            )
            collected_costs.append(eff.cost)
            effective_ev_ids.extend(eff.active_evidence_ids)
            resolved_price = (
                eff.cost.min_amount
                if eff.cost.kind is CostKind.EXACT
                and eff.cost.min_amount == eff.cost.max_amount
                and eff.cost.reliable_lower_bound and eff.cost.reliable_upper_bound
                else None
            )
            projected_acts.append(
                DraftActivity(
                    place_id=act.place_id,
                    place_name=act.place_name,
                    start_hour=act.start_hour,
                    duration_min=act.duration_min,
                    is_meal=evidence.is_meal_venue,
                    rationale=act.rationale,
                    price_per_person=resolved_price,
                    source=evidence.provenance.source.value,
                    unknown_fields=eff.missing_fields,
                    cost_kind=eff.cost.kind,
                    cost_lower_bound=eff.cost.min_amount,
                    cost_upper_bound=eff.cost.max_amount,
                    cost_upper_reliable=eff.cost.reliable_upper_bound,
                    cost_currency=eff.cost.currency,
                    duration_source=act.duration_source,
                    duration_uncertainty=act.duration_uncertainty,
                )
            )

        # FIX-02: Include applicable ground transport costs between consecutive activities
        leg_by_pair = {
            (leg.origin_place_id, leg.destination_place_id): leg
            for leg in day.planned_legs
        }
        combined = sorted(
            [(act.place_id, act.start_hour) for act in sorted_acts]
            + [(c.item_id, c.start_hour) for c in brief.protected_commitments
               if c.day_date == day.day_date and c.start_hour is not None],
            key=lambda row: (row[1], row[0]),
        )
        for idx in range(len(combined) - 1):
            pair = (combined[idx][0], combined[idx + 1][0])
            leg = leg_by_pair.get(pair)
            if evidence_store and any(not evidence_store.is_place_eligible(pid) for pid in pair):
                leg = None
            collected_costs.append(
                ground_transport_cost_for_leg(leg, trip_currency=brief.currency)
            )

        projected_days.append(
            DraftDay(
                day_index=day.day_index,
                day_date=day.day_date,
                theme=day.theme,
                activities=tuple(projected_acts),
                planned_legs=day.planned_legs,
                intentional_free_time=day.intentional_free_time,
            )
        )

    for commitment in brief.protected_commitments:
        if (commitment.price_per_person is not None and isfinite(commitment.price_per_person)
                and commitment.price_per_person >= 0 and commitment.price_source == "verified"
                and commitment.currency == brief.currency):
            collected_costs.append(CostEstimate(
                kind=CostKind.EXACT, scope=CostScope.ACTIVITY, currency=brief.currency,
                unit=PricingUnit.PER_PERSON, min_amount=commitment.price_per_person,
                max_amount=commitment.price_per_person,
                reliable_lower_bound=True, reliable_upper_bound=True,
            ))
        else:
            collected_costs.append(CostEstimate(
                kind=CostKind.UNKNOWN, scope=CostScope.ACTIVITY, currency=brief.currency,
                unit=PricingUnit.PER_PERSON,
            ))

    cost_agg = aggregate_cost_intervals(collected_costs, trip_currency=brief.currency)
    has_unknown_prices = (
        unverified_present
        or cost_agg.unknown_count > 0
        or not cost_agg.all_upper_reliable
    )
    return DraftItinerary(
        destination=draft.destination,
        currency=brief.currency,
        days=tuple(projected_days),
        estimated_known_cost_per_person=cost_agg.upper_bound
        if not has_unknown_prices and cost_agg.upper_bound == cost_agg.lower_bound
        else None,
        has_unknown_prices=has_unknown_prices,
        assumptions=draft.assumptions,
        tradeoffs=draft.tradeoffs,
        cost_lower_bound=cost_agg.lower_bound,
        cost_upper_bound=cost_agg.upper_bound,
        cost_scope_note=draft.cost_scope_note,
        effective_fact_evidence_ids=tuple(dict.fromkeys(effective_ev_ids)),
        optimization_source_fingerprint=draft.optimization_source_fingerprint,
        optimization_required_validation=draft.optimization_required_validation,
    )


def ground_transport_cost_for_leg(
    leg: Any | None, *, trip_currency: str
) -> CostEstimate:
    """Explicitly represent ground transport cost (FIX-02: never silently omit unknown legs)."""
    if leg is None:
        return CostEstimate(
            kind=CostKind.UNKNOWN,
            scope=CostScope.GROUND_TRANSPORT,
            currency=trip_currency,
            unit=PricingUnit.UNKNOWN,
            note="Ground transport mode and cost between consecutive activities are unplanned/unknown.",
        )
    if leg.estimated_cost is not None:
        return leg.estimated_cost
    if leg.mode in {TransportMode.WALK, TransportMode.BICYCLE}:
        return CostEstimate(
            kind=CostKind.EXACT,
            scope=CostScope.GROUND_TRANSPORT,
            currency=trip_currency,
            unit=PricingUnit.PER_PERSON,
            min_amount=0.0,
            max_amount=0.0,
            reliable_lower_bound=True,
            reliable_upper_bound=True,
            note=f"Zero fare for {leg.mode.value} leg.",
        )
    return CostEstimate(
        kind=CostKind.UNKNOWN,
        scope=CostScope.GROUND_TRANSPORT,
        currency=trip_currency,
        unit=PricingUnit.UNKNOWN,
        note=f"Ground transport cost for {leg.mode.value} leg is unknown.",
    )


def resolve_effective_activity_facts(
    *,
    place: PlaceEvidence,
    day_date: date,
    trip_currency: str,
    participant_count: int = 1,
    audience: str = "adult",
    evidence_store: EvidenceStore | None = None,
) -> EffectiveActivityFacts:
    """Resolve the current effective facts for one scheduled activity on ``day_date``."""
    scope = CostScope.MEAL if place.is_meal_venue else CostScope.ACTIVITY
    if evidence_store is not None and not evidence_store.is_place_eligible(place.place_id):
        return EffectiveActivityFacts(
            place_id=place.place_id, day_date=day_date,
            cost=CostEstimate(CostKind.UNKNOWN, scope, trip_currency, PricingUnit.PER_PERSON),
            missing_fields=("invalidated_identity", "price", "opening_hours"),
        )
    active_ids: list[str] = []
    unresolved_conflicts: list[str] = []
    missing_fields: list[str] = []

    # 1. Resolve effective cost (Web Research verified price upgrades unknown PlaceEvidence!)
    cost, price_level, price_ev_id, price_conflict = _resolve_cost(
        place=place,
        scope=scope,
        day_date=day_date,
        trip_currency=trip_currency,
        participant_count=participant_count,
        audience=audience,
        evidence_store=evidence_store,
    )
    if price_ev_id:
        active_ids.append(price_ev_id)
    if price_conflict:
        unresolved_conflicts.append("price")
    if cost.kind is CostKind.UNKNOWN:
        missing_fields.append("price")

    # 2. Resolve effective opening hours (explicit date exception > weekly research > PlaceEvidence)
    oh_schedule, oh_ev_id, oh_verified, oh_conflict = _resolve_opening_hours(
        place=place,
        day_date=day_date,
        evidence_store=evidence_store,
    )
    if oh_ev_id:
        active_ids.append(oh_ev_id)
    if oh_conflict:
        unresolved_conflicts.append("opening_hours")
    if oh_schedule is None and (place.opens_hour is None or place.closes_hour is None):
        missing_fields.append("opening_hours")

    # 3. Resolve effective dietary tags
    diet_tags, diet_verified, diet_ev_id, diet_conflict = _resolve_dietary(
        place=place,
        day_date=day_date,
        evidence_store=evidence_store,
    )
    if diet_ev_id:
        active_ids.append(diet_ev_id)
    if diet_conflict:
        unresolved_conflicts.append("dietary")
    if place.is_meal_venue and not diet_tags:
        missing_fields.append("dietary_tags")

    # 4. Resolve reservation requirement (kept distinct from opening hours)
    reservation_req = _resolve_reservation(
        place_id=place.place_id,
        day_date=day_date,
        evidence_store=evidence_store,
    )

    return EffectiveActivityFacts(
        place_id=place.place_id,
        day_date=day_date,
        cost=cost,
        opening_hours_schedule=oh_schedule,
        opening_hours_source_id=oh_ev_id,
        opening_hours_verified=oh_verified,
        opens_hour=place.opens_hour,
        closes_hour=place.closes_hour,
        dietary_tags=diet_tags,
        dietary_verified=diet_verified,
        reservation_required=reservation_req,
        price_verification_level=price_level,
        active_evidence_ids=tuple(active_ids),
        unresolved_conflict_types=tuple(unresolved_conflicts),
        missing_fields=tuple(missing_fields),
    )


def _applicable_facts(
    *,
    evidence_store: EvidenceStore | None,
    place_id: str,
    fact_type: str,
    day_date: date,
    audience: str | None = None,
) -> list[FactEvidence]:
    if evidence_store is None or not evidence_store.is_place_eligible(place_id):
        return []
    day_iso = day_date.isoformat()
    day_bucket = "weekend" if day_date.weekday() >= 5 else "weekday"
    matched: list[FactEvidence] = []
    for f in evidence_store.facts_by_id.values():
        if f.subject_place_id != place_id or f.fact_type != fact_type:
            continue
        if f.applicable_date and f.applicable_date != day_iso:
            continue
        if f.applicable_days:
            ad = f.applicable_days.strip().casefold()
            if ad not in {"weekday", "weekend", "daily"}:
                continue
            if ad in {"weekday", "weekend"} and ad != day_bucket:
                continue
        if audience and f.audience:
            fa = f.audience.strip().casefold()
            if fa != "general" and fa != audience.strip().casefold():
                continue
        matched.append(f)
    return matched


def current_fact_support(*, evidence_store, place_id, fact_type, day_date, audience=None):
    """Return current agreeing evidence using the store's authority and applicability rules.

    Historical supported rows remain in the store for audit. They cannot support
    the current value after a higher-ranked or newer conflicting fact supersedes them.
    """
    from .evidence import _normalize_value, _source_authority_rank

    facts = _applicable_facts(evidence_store=evidence_store, place_id=place_id,
                              fact_type=fact_type, day_date=day_date, audience=audience)
    facts = [f for f in facts if f.status in {EvidenceStatus.SUPPORTED, EvidenceStatus.CONFLICTING}]
    if not facts:
        return ()
    def rank(f):
        raw = evidence_store._raw_sources.get(f.source_evidence_id or "")
        return (_source_authority_rank(fact_type=f.fact_type, url=f.original_source_url,
                authority=raw.authority if raw else None, verification_level=f.verification_level),
                f.source_published_at or "")
    best = max(rank(f) for f in facts)
    winners = [f for f in facts if rank(f) == best]
    if any(f.status is EvidenceStatus.CONFLICTING for f in winners):
        return ()
    def identity(f):
        metadata = ((f.currency or "").strip().upper(), (f.unit or "").strip().casefold(),
                    (f.audience or "").strip().casefold()) if fact_type == "price" else ()
        return repr(_normalize_value(f.value)), metadata
    if len({identity(f) for f in winners}) != 1:
        return ()
    value = identity(winners[0])
    return tuple(f for f in facts if f.status is EvidenceStatus.SUPPORTED
                 and identity(f) == value
                 and (rank(f) == best or rank(f)[0] == best[0]))


def _resolve_cost(
    *,
    place: PlaceEvidence,
    scope: CostScope,
    day_date: date,
    trip_currency: str,
    participant_count: int,
    audience: str,
    evidence_store: EvidenceStore | None,
) -> tuple[CostEstimate, VerificationLevel, str | None, bool]:
    facts = _applicable_facts(
        evidence_store=evidence_store,
        place_id=place.place_id,
        fact_type="price",
        day_date=day_date,
        audience=audience,
    )
    current = current_fact_support(evidence_store=evidence_store, place_id=place.place_id,
                                   fact_type="price", day_date=day_date, audience=audience)
    active_conflicts = [f for f in facts if f.status in {EvidenceStatus.SUPPORTED, EvidenceStatus.CONFLICTING}] if not current else []
    if active_conflicts:
        return (
            CostEstimate(
                kind=CostKind.UNKNOWN,
                scope=scope,
                currency=trip_currency,
                unit=PricingUnit.UNKNOWN,
                reliable_lower_bound=False,
                reliable_upper_bound=False,
                evidence_id=active_conflicts[-1].evidence_id,
                note="Unresolved conflicting price evidence for this activity.",
            ),
            VerificationLevel.SOURCE_CITED,
            active_conflicts[-1].evidence_id,
            True,
        )

    # Prefer CONSTRAINT_ELIGIBLE supported research facts (most specific date/day first, then latest)
    eligible = [
        f
        for f in current
        if f.status is EvidenceStatus.SUPPORTED
        and f.verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE
    ]
    if eligible:
        chosen = _pick_best_fact(eligible)
        return (
            _fact_to_cost_estimate(chosen, scope=scope, participant_count=participant_count),
            chosen.verification_level,
            chosen.evidence_id,
            False,
        )

    # Fallback to verified PlaceEvidence.price_per_person if present
    if place.price_per_person is not None and place.provenance.verified:
        amt = float(place.price_per_person)
        return (
            CostEstimate(
                kind=CostKind.EXACT,
                scope=scope,
                currency=trip_currency,
                unit=PricingUnit.PER_PERSON,
                min_amount=amt,
                max_amount=amt,
                reliable_lower_bound=True,
                reliable_upper_bound=True,
                evidence_id=f"ev-place-{place.place_id}",
                note="Verified PlaceEvidence per-person price.",
            ),
            VerificationLevel.CONSTRAINT_ELIGIBLE,
            f"ev-place-{place.place_id}",
            False,
        )

    # Next: semantically unverified or estimated research facts (usable for display/estimates ONLY, never strict bounds!)
    non_eligible = [
        f
        for f in current
        if f.status in {EvidenceStatus.SUPPORTED, EvidenceStatus.ESTIMATED}
    ]
    if non_eligible:
        chosen = _pick_best_fact(non_eligible)
        est = _fact_to_cost_estimate(
            chosen, scope=scope, participant_count=participant_count, force_unreliable=True
        )
        return est, chosen.verification_level, chosen.evidence_id, False

    return (
        CostEstimate(
            kind=CostKind.UNKNOWN,
            scope=scope,
            currency=trip_currency,
            unit=PricingUnit.UNKNOWN,
            reliable_lower_bound=False,
            reliable_upper_bound=False,
            note="Price is unknown.",
        ),
        VerificationLevel.UNVERIFIED,
        None,
        False,
    )


def _fact_to_cost_estimate(
    fact: FactEvidence,
    *,
    scope: CostScope,
    participant_count: int,
    force_unreliable: bool = False,
) -> CostEstimate:
    unit = _parse_pricing_unit(fact.unit)
    is_reliable = (
        not force_unreliable
        and fact.status is EvidenceStatus.SUPPORTED
        and fact.verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE
        and unit in {PricingUnit.PER_PERSON, PricingUnit.PER_GROUP, PricingUnit.PER_VISIT}
    )

    val = fact.value
    if isinstance(val, dict) and ("min" in val or "max" in val):
        lo = float(val["min"]) if val.get("min") is not None else None
        hi = float(val["max"]) if val.get("max") is not None else None
        lo_pp = _normalize_to_per_person(lo, unit, participant_count)
        hi_pp = _normalize_to_per_person(hi, unit, participant_count)
        return CostEstimate(
            kind=CostKind.ESTIMATED if fact.status is EvidenceStatus.ESTIMATED else CostKind.RANGE,
            scope=scope,
            currency=fact.currency,
            unit=unit,
            min_amount=lo_pp,
            max_amount=hi_pp,
            reliable_lower_bound=is_reliable and lo_pp is not None,
            reliable_upper_bound=is_reliable and hi_pp is not None,
            evidence_id=fact.evidence_id,
            note="Range price from research evidence.",
        )

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        amt_pp = _normalize_to_per_person(float(val), unit, participant_count)
        return CostEstimate(
            kind=CostKind.ESTIMATED if fact.status is EvidenceStatus.ESTIMATED else CostKind.EXACT,
            scope=scope,
            currency=fact.currency,
            unit=unit,
            min_amount=amt_pp,
            max_amount=amt_pp,
            reliable_lower_bound=is_reliable and amt_pp is not None,
            reliable_upper_bound=is_reliable and amt_pp is not None,
            evidence_id=fact.evidence_id,
            note="Exact price from research evidence."
            if is_reliable
            else "Unverified or estimated price (not eligible for strict budget pass).",
        )

    return CostEstimate(
        kind=CostKind.UNKNOWN,
        scope=scope,
        currency=fact.currency,
        unit=unit,
        reliable_lower_bound=False,
        reliable_upper_bound=False,
        evidence_id=fact.evidence_id,
        note="Non-numeric price value.",
    )


def _normalize_to_per_person(
    amount: float | None, unit: PricingUnit, participant_count: int
) -> float | None:
    if amount is None:
        return None
    if unit is PricingUnit.PER_PERSON:
        return round(amount, 2)
    if unit in {PricingUnit.PER_GROUP, PricingUnit.PER_VISIT} and participant_count > 0:
        return round(amount / participant_count, 2)
    return None


def _parse_pricing_unit(raw: str | None) -> PricingUnit:
    if not raw:
        return PricingUnit.PER_PERSON
    cleaned = raw.strip().casefold()
    for member in PricingUnit:
        if member.value == cleaned:
            return member
    return PricingUnit.UNKNOWN


def _resolve_opening_hours(
    *,
    place: PlaceEvidence,
    day_date: date,
    evidence_store: EvidenceStore | None,
) -> tuple[str | None, str | None, bool, bool]:
    facts = _applicable_facts(
        evidence_store=evidence_store,
        place_id=place.place_id,
        fact_type="opening_hours",
        day_date=day_date,
    )
    current = current_fact_support(evidence_store=evidence_store, place_id=place.place_id,
                                   fact_type="opening_hours", day_date=day_date)
    conflicts = [f for f in facts if f.status in {EvidenceStatus.SUPPORTED, EvidenceStatus.CONFLICTING}] if not current else []
    if conflicts:
        return None, conflicts[-1].evidence_id, False, True

    eligible = [
        f
        for f in current
        if f.status is EvidenceStatus.SUPPORTED
        and f.verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE
    ]
    if eligible:
        chosen = _pick_best_fact(eligible)
        return str(chosen.value), chosen.evidence_id, True, False

    if place.opening_hours_text:
        return place.opening_hours_text, f"ev-place-{place.place_id}", True, False
    if place.opens_hour is not None and place.closes_hour is not None:
        return None, f"ev-place-{place.place_id}", True, False
    return None, None, False, False


def _resolve_dietary(
    *,
    place: PlaceEvidence,
    day_date: date,
    evidence_store: EvidenceStore | None,
) -> tuple[tuple[str, ...], bool, str | None, bool]:
    facts = _applicable_facts(
        evidence_store=evidence_store,
        place_id=place.place_id,
        fact_type="dietary",
        day_date=day_date,
    )
    conflicts = [f for f in facts if f.status is EvidenceStatus.CONFLICTING]
    if conflicts:
        return (), False, conflicts[-1].evidence_id, True

    eligible = [
        f
        for f in facts
        if f.status is EvidenceStatus.SUPPORTED
        and f.verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE
    ]
    if eligible:
        chosen = _pick_best_fact(eligible)
        vals = chosen.value if isinstance(chosen.value, (list, tuple)) else [chosen.value]
        merged = tuple(sorted({*place.dietary_tags, *(str(v).strip().casefold() for v in vals if str(v).strip())}))
        return merged, True, chosen.evidence_id, False

    if place.dietary_tags:
        return place.dietary_tags, True, f"ev-place-{place.place_id}", False
    return (), False, None, False


def _resolve_reservation(
    *,
    place_id: str,
    day_date: date,
    evidence_store: EvidenceStore | None,
) -> bool | None:
    facts = _applicable_facts(
        evidence_store=evidence_store,
        place_id=place_id,
        fact_type="reservation",
        day_date=day_date,
    )
    for f in reversed(facts):
        if f.status is EvidenceStatus.SUPPORTED:
            if isinstance(f.value, bool):
                return f.value
            if isinstance(f.value, str):
                vl = f.value.strip().casefold()
                if vl in {"required", "true", "yes"}:
                    return True
                if vl in {"not_required", "false", "no"}:
                    return False
    return None


def _pick_best_fact(facts: list[FactEvidence]) -> FactEvidence:
    """Prefer exact applicable_date > applicable_days > newer published_at > latest retrieval."""
    return max(
        facts,
        key=lambda f: (
            1 if f.applicable_date else 0,
            1 if f.applicable_days else 0,
            f.source_published_at or "",
            f.retrieval_timestamp,
        ),
    )
