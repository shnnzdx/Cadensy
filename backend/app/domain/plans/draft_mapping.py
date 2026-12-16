"""Read-only product acceptance preview for a Planner result. No persistence."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from math import isfinite
from typing import Mapping

from ...agents.planner_agent.contracts import (
    ConstraintEvaluationStatus, CostKind, PlaceEvidence, PlannerOutcomeStatus, PlannerRunResult,
)
from ...agents.planner_agent.completion import authorization_binding, brief_fingerprint, place_fingerprint


@dataclass(frozen=True)
class PublicationContext:
    """Facts supplied by the authorized product boundary after a current read."""
    trip_id: str
    plan_revision: int
    organizer_authorized: bool
    organizer_preferences_ready: bool
    existing_active_items: bool
    currency: str
    actor_id: str
    current_brief: object


@dataclass(frozen=True)
class ProductActivity:
    day_index: int
    day_date: date
    start_hour: float
    duration_min: int | None
    place_id: str  # Sidecar identity until the product schema can persist it.
    title: str
    place: str | None
    lat: float | None
    lng: float | None
    tags: tuple[str, ...]
    dietary_tags: tuple[str, ...]
    is_meal: bool
    price_per_person: float | None
    cost_kind: str
    cost_lower: float | None
    cost_upper: float | None
    currency: str | None
    provenance_ref: str
    source: str


@dataclass(frozen=True)
class ProductPreview:
    status: str
    eligible_for_publication_review: bool
    activities: tuple[ProductActivity, ...]
    issues: tuple[str, ...]
    disclosures: tuple[str, ...]
    # Retained for the future publication boundary, which must decide persistence.
    planned_legs: tuple
    generation_metadata: tuple[tuple[str, str], ...]


_DISCLOSURES = {
    "required_checks": "Required planning tasks or facts need verification.",
    "required_fact": "Additional evidence is required for a requested fact.",
    "required_activity": "A required activity could not be verified in the itinerary.",
    "budget": "A required budget could not be verified.",
    "constraints": "A required constraint needs review.",
    "stale": "Planning inputs changed. Generate again.",
    "authorization": "Current organizer authorization and preferences are required.",
    "existing": "Existing Plan activities require separate review.",
    "cost_unknown": "Some costs remain unknown.",
    "cost_range": "Some costs are ranges and need a representation before publication.",
    "currency": "A cost currency needs verified conversion before publication.",
    "legs": "Travel legs require a product representation before publication.",
    "place": "A place could not be mapped from verified evidence.",
    "execution": "Generation did not finish.",
    "preferences": "Some participant preferences have not been submitted.",
}


def product_disclosures(result: PlannerRunResult) -> tuple[str, ...]:
    """Only fixed messages cross the shared product boundary."""
    codes = []
    if "PREFERENCES_INCOMPLETE" in result.input_disclosure_codes:
        codes.append("preferences")
    if "REQUIRED_BUDGET_UNVERIFIED" in result.input_disclosure_codes:
        codes.append("budget")
    for check in result.completion_checks:
        if check.status is not ConstraintEvaluationStatus.SATISFIED:
            codes.append({"REQUIRED_FACT": "required_fact", "REQUIRED_ACTIVITY": "required_activity"}
                         .get(check.code, "required_checks"))
    for finding in result.validation.findings:
        if finding.code in {"HARD_CONSTRAINT_UNVERIFIED_BUDGET", "CURRENCY_CONVERSION_MISSING"}:
            codes.append("budget")
        elif finding.code.startswith("STALE_"):
            codes.append("stale")
        elif finding.code.startswith("HARD_CONSTRAINT_") or finding.code == "UNSUPPORTED_REQUIRED_CONSTRAINT":
            codes.append("constraints")
        elif finding.code == "REQUIRED_CONSTRAINT_REVIEW":
            codes.append("constraints")
    if result.metrics and result.metrics.termination_reason.value != "normal_completion":
        codes.append("execution")
    return tuple(_DISCLOSURES[c] for c in dict.fromkeys(codes))


def map_draft_for_review(result: PlannerRunResult, places: Mapping[str, PlaceEvidence],
                         context: PublicationContext) -> ProductPreview:
    """Map only a currently authorized, independently accepted candidate.

    Eligibility is for review. A later writer must reauthorize and fence the
    revision in its own transaction before creating any product records.
    """
    issues, disclosures, activities, legs = [], [], [], []
    if not context.organizer_authorized or not context.organizer_preferences_ready:
        issues.append("authorization")
    if (result.source_trip_id != context.trip_id or result.source_plan_revision != context.plan_revision
            or not context.current_brief
            or result.source_itinerary_revision != context.current_brief.authoritative_plan.itinerary_revision
            or result.source_place_fingerprint != place_fingerprint(places)
            or result.source_authorization_binding != authorization_binding(context.trip_id, context.actor_id, context.current_brief)
            or result.source_input_fingerprint != brief_fingerprint(context.current_brief)):
        issues.append("stale")
    if context.existing_active_items:
        issues.append("existing")
    if (result.status is not PlannerOutcomeStatus.COMPLETED or not result.validation.is_valid
            or any(c.status is not ConstraintEvaluationStatus.SATISFIED for c in result.completion_checks)
            or not result.draft_itinerary):
        issues.append("required_checks")
    if result.metrics and result.metrics.termination_reason.value != "normal_completion":
        issues.append("execution")
    if issues:
        return ProductPreview(result.status.value, False, (), tuple(dict.fromkeys(issues)),
                              product_disclosures(result), (), ())
    draft = result.draft_itinerary
    if draft.currency != context.currency:
        issues.append("stale")
    for day in draft.days:
        legs.extend((day.day_date, leg) for leg in day.planned_legs)
        for a in day.activities:
            p = places.get(a.place_id)
            if not p or not p.provenance.verified or p.name != a.place_name or p.destination != draft.destination:
                issues.append("place")
                continue
            if a.cost_currency and a.cost_currency != draft.currency:
                issues.append("currency")
                disclosures.append("currency")
            exact = (a.cost_currency == draft.currency and a.cost_kind is CostKind.EXACT and a.cost_upper_reliable
                     and a.cost_lower_bound is not None and a.cost_lower_bound == a.cost_upper_bound
                     and isfinite(a.cost_lower_bound) and a.cost_lower_bound >= 0)
            price = a.cost_lower_bound if exact else None
            if not exact:
                disclosures.append("cost_unknown")
                if a.cost_kind is CostKind.RANGE:
                    issues.append("cost_range")
                    disclosures.append("cost_range")
            activities.append(ProductActivity(day.day_index, day.day_date, a.start_hour, a.duration_min,
                p.place_id, p.name, p.address, p.latitude, p.longitude, p.tags, p.dietary_tags, a.is_meal,
                price, a.cost_kind.value, a.cost_lower_bound, a.cost_upper_bound, a.cost_currency,
                p.provenance.source_ref, "verified"))
    if legs:
        issues.append("legs")
    # Protected rows remain owned by the existing Plan. They are never emitted
    # as new activities or replaced by this mapping.
    return ProductPreview(result.status.value, not issues, tuple(activities), tuple(dict.fromkeys(issues)),
        tuple(dict.fromkeys((*product_disclosures(result), *(_DISCLOSURES[c] for c in disclosures)))), tuple(legs),
        (("generator", "next_generation_planner"), ("validation", "independent")))
