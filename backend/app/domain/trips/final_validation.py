"""Deterministic validation of the persisted, current independent-card Plan."""

from __future__ import annotations

import math
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session
from ...schedule_time import activity_ends_after_day

from ...db.models import (MemberConstraint, MemberConstraintPrivate, MutationIdempotency, Plan,
                          PlanItem, PlanningGenerationRun, TimeCard, Trip, Preference, TripMembership)
from ..destination_knowledge.fx import resolve_effective_budget_for_trip
from ..membership_policy import current_participant_membership_clause
from ..preferences.service import required_place_names_for_trip
from ...agents.planner_agent.preference_projection import (required_place_binding_key,
                                                            required_place_item_identity)
from ..plans.published_evidence import (published_cost_bounds, current_route, current_opening_status,
                                        hours_identity, publication_contract, _data, walking_facts_by_day)
from ...agents.planner_agent.contracts import OpeningHoursStatus
from ..constraints.engine import SAFE_TEXT, violates
from ..constraints.walking import evaluate_walking_limit, WalkingStatus
from .probing_defense import (
    CATEGORY_AVAILABILITY,
    CATEGORY_BUDGET,
    DEFAULT_PROBING_TRACKER,
    PROBING_MITIGATED_MESSAGE,
    feasible_alternative_for_category,
    public_category_for_code,
)
from ..constraints.types import (
    ConstraintKind,
    Importance,
    ItemView,
    ProposedChange,
    Settledness,
)
from ..plans import schedule_conflicts
from ..plans.classification import load_trip_constraints
from ..plans.workspace_cards import WorkspaceProjection, project_workspace


ISSUE_TEXT = {
    "plan_not_active": "The current plan is not active.",
    "no_active_activities": "The current plan has no active activities.",
    "workspace_not_published": "The independent workspace projection is not published yet.",
    "planning_facts_outdated": "Trip requirements changed. Refresh the plan before final validation.",
    "invalid_trip_date_bounds": "The trip date range is invalid.",
    "invalid_date_bounds": "An itinerary card falls outside the trip date range.",
    "invalid_time_bounds": "A time card contains a time outside the supported day range.",
    "invalid_duration": "An activity has an invalid duration.",
    "activity_end_outside_day": "An activity ends after the supported day boundary.",
    "duplicate_time_value": "Two time cards have the same start time.",
    "schedule_order_mismatch": "Time cards are not in increasing order in the activity lane.",
    "schedule_overlap": "These activities overlap.",
    "activity_without_time": "An activity does not have a paired time card.",
    "time_without_activity": "A time card does not have a paired activity.",
    "missing_duration_evidence": "An activity duration is unknown, so this schedule cannot be fully checked.",
    "walking_distance_unknown": "Required walking-distance evidence is not available for this trip.",
    "required_budget_exceeded": "The current itinerary falls outside the group budget range.",
    "required_budget_currency_unverified": "A required budget in another currency cannot be verified with current exchange rates.",
    "required_place_unverified": "A required requested place is missing or cannot be verified. Review the requested places.",
    "route_evidence_unavailable": "Current travel time between activities cannot be verified.",
    "place_closed": "An activity falls outside its verified opening hours.",
    "opening_hours_unverified": "Required opening hours cannot be verified for this activity.",
    "trip_total_unknown": "The total cost cannot be verified from the current activity price evidence.",
    "avoid_tag_evidence_missing": "Activity tags are missing, so a required avoid rule cannot be checked.",
    "dietary_evidence_missing": "Meal dietary evidence is missing for a required dietary rule.",
    "optional_duration_unknown": "An activity has no duration estimate.",
    "optional_price_unknown": "An activity has no price estimate.",
    "optional_place_missing": "An activity has no location listed.",
    "estimated_total_unknown": "A complete itinerary total is not available.",
}


def public_validation(validation):
    """Share schedule evidence while withholding private constraint details."""
    private = {"budget_ceiling", "time_window", "date_range", "walk_limit", "dietary", "avoid_tag",
               "required_budget_exceeded", "required_budget_currency_unverified", "trip_total_unknown",
               "walking_distance_unknown", "avoid_tag_evidence_missing", "dietary_evidence_missing",
               "required_place_unverified"}
    issues = []
    for issue in validation["issues"]:
        if issue["code"] in private or issue.get("category"):
            # Existing group categories support safe alternatives and probing
            # mitigation. Never attach card IDs or member-specific details.
            safe = {k: issue[k] for k in ("code", "severity", "category", "suggested_alternative")
                    if k in issue}
            safe.update(affected_card_ids=[], message="A required group planning check needs attention.")
            if issue["code"] == "required_place_unverified":
                safe["message"] = ISSUE_TEXT["required_place_unverified"]
            if validation.get("probing_mitigated"):
                safe["code"] = "group_requirement"
                safe["message"] = PROBING_MITIGATED_MESSAGE
        else:
            safe = {k: issue[k] for k in ("code", "severity", "affected_card_ids", "message", "day_date")
                    if k in issue}
        if safe not in issues:
            issues.append(safe)
    missing_codes = {"workspace_not_published", "planning_facts_outdated", "missing_duration_evidence",
                     "required_place_unverified"}
    return {**{k: validation[k] for k in ("plan_id", "itinerary_revision", "validation_status", "validated_at", "probing_mitigated")
               if k in validation},
            "issues": issues, "blocking_issues": [i for i in issues if i["severity"] == "blocking"],
            "warnings": [i for i in issues if i["severity"] == "warning"],
            "missing_required_evidence": [i for i in issues if i["code"] in missing_codes]}


def validate_current_plan(
    db: Session,
    trip: Trip,
    plan: Plan,
    *,
    actor_membership_id: str | None = None,
) -> dict[str, object]:
    """Validate current persisted cards and known facts; never inspect UI overlays."""
    publication, publication_valid = publication_contract(plan.planning_publication)
    # Invalid metadata remains on the strict publication path.
    if not publication_valid:
        publication = {"required_budget": True, "opening_hours_required": True}

    activities = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.day_date, PlanItem.position_key, PlanItem.id)
        ).all()
    )
    time_cards = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan.id)
            .order_by(TimeCard.day_date, TimeCard.position_key, TimeCard.id)
        ).all()
    )
    projection = project_workspace(time_cards, activities, plan_id=plan.id)
    issues: list[dict[str, object]] = []
    seen: set[tuple[str, str | None, tuple[str, ...]]] = set()

    def add_issue(
        code: str,
        severity: str,
        *,
        day_date: str | None = None,
        card_ids: tuple[str, ...] | list[str] = (),
        message: str | None = None,
    ) -> None:
        normalized_ids = tuple(sorted(set(card_ids)))
        identity = (code, day_date, normalized_ids)
        if identity in seen:
            return
        seen.add(identity)
        issue: dict[str, object] = {
            "code": code,
            "severity": severity,
            "affected_card_ids": list(normalized_ids),
            "message": message or ISSUE_TEXT[code],
        }
        category = public_category_for_code(code)
        if category is not None:
            issue["category"] = category
            issue["suggested_alternative"] = feasible_alternative_for_category(category)
        if day_date is not None:
            issue["day_date"] = day_date
        issues.append(issue)

    def day_text(value) -> str:
        return value.isoformat() if value is not None else ""

    if plan.status != "active":
        add_issue("plan_not_active", "blocking")
    if not activities:
        add_issue("no_active_activities", "blocking")
    if not plan.workspace_cards_initialized:
        add_issue("workspace_not_published", "blocking")
    if plan.needs_refresh:
        add_issue("planning_facts_outdated", "blocking")
    if not publication_valid:
        add_issue("planning_facts_outdated", "blocking")
    if not publication:
        # A lost publication document must not turn a Next Planner workspace
        # into a legacy plan with weaker checks. Both records are written in
        # the original publication transaction.
        generated_run = db.scalar(select(PlanningGenerationRun.id).where(
            PlanningGenerationRun.published_plan_id == plan.id).limit(1))
        publications = db.scalars(select(MutationIdempotency).where(
            MutationIdempotency.resource_id == plan.id,
            MutationIdempotency.operation_code == "plan.initial.generate")).all()
        if generated_run or any((row.outcome_json or {}).get("generated_by") == "next_generation_planner"
                                for row in publications):
            add_issue("planning_facts_outdated", "blocking")

    # A name, generic category or similar title is not verified entity evidence.
    # Require the server-owned original match to still bind an active scheduled
    # card to the current requested place. Missing/new requests fail closed.
    required_names = required_place_names_for_trip(db, trip.id)
    if required_names:
        bindings = publication.get("required_place_bindings") or {}
        if not isinstance(bindings, dict):
            bindings = {}
        active_items = {item.id: item for item in activities}
        scheduled_ids = {row.activity_card_id for row in projection.activities
                         if row.time_card_id is not None and row.time_value is not None}
        for name in required_names:
            binding = bindings.get(required_place_binding_key(name))
            item = (active_items.get(binding.get("item_id"))
                    if isinstance(binding, dict) and isinstance(binding.get("item_id"), str) else None)
            if (item is None or item.id not in scheduled_ids or item.source != "verified"
                    or not isinstance(binding.get("place_id"), str) or not binding["place_id"]
                    or _data(item).get("place_id") != binding["place_id"]
                    or binding.get("identity") != required_place_item_identity(item)):
                # No names, identities, counts, affected cards or member slots.
                add_issue("required_place_unverified", "blocking")
                break

    start_date = trip.preferred_start_date
    end_date = trip.preferred_end_date
    if start_date is not None and end_date is not None and end_date < start_date:
        add_issue("invalid_trip_date_bounds", "blocking")
    for card in [*activities, *time_cards]:
        if (
            start_date is not None
            and card.day_date < start_date
        ) or (end_date is not None and card.day_date > end_date):
            add_issue(
                "invalid_date_bounds",
                "blocking",
                day_date=day_text(card.day_date),
                card_ids=[card.id],
            )
    for card in time_cards:
        value = card.time_value
        if not math.isfinite(float(value)) or value < 0 or value >= 24:
            add_issue(
                "invalid_time_bounds",
                "blocking",
                day_date=day_text(card.day_date),
                card_ids=[card.id],
            )
    for item in activities:
        if item.duration_min is not None and item.duration_min < 0:
            add_issue(
                "invalid_duration",
                "blocking",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )

    for issue in schedule_conflicts.advisory_issues(time_cards, activities, projection):
        code = str(issue["code"])
        if code == "schedule_overlap_uncertain":
            add_issue(
                "missing_duration_evidence",
                "blocking",
                day_date=str(issue["day_date"]),
                card_ids=list(issue["affected_card_ids"]),
            )
        else:
            add_issue(
                code,
                "blocking",
                day_date=str(issue["day_date"]),
                card_ids=list(issue["affected_card_ids"]),
            )

    for projection_issue in projection.issues:
        if projection_issue.code == "duplicate_time_value":
            continue  # advisory_issues includes every duplicate card ID.
        add_issue(
            projection_issue.code,
            "blocking",
            day_date=day_text(projection_issue.day_date),
            card_ids=[projection_issue.card_id] if projection_issue.card_id else [],
        )

    activities_by_id = {item.id: item for item in activities}
    time_by_id = {card.id: card for card in time_cards}
    constraints = [
        constraint
        for constraint in load_trip_constraints(db, trip.id)
        if constraint.importance is Importance.REQUIRED
    ]
    required_budget = any(
        row.kind is ConstraintKind.BUDGET_CEILING for row in constraints
    )
    total = plan.estimated_total_per_person
    walk_by_day = walking_facts_by_day(activities, projection)
    if publication:
        members = list(db.scalars(select(TripMembership.id).where(
            TripMembership.trip_id == trip.id, current_participant_membership_clause())))
        if len(members) != publication.get("participant_count"):
            add_issue("planning_facts_outdated", "blocking")
        lower, upper, _ = published_cost_bounds(activities, projection, plan.currency)
        total = upper
        prefs = list(db.scalars(select(Preference).join(TripMembership,
            TripMembership.id == Preference.trip_membership_id).where(
            TripMembership.trip_id == trip.id, current_participant_membership_clause(),
            Preference.submitted_at.is_not(None), Preference.maximum_budget.is_not(None))))
        required_budget = required_budget or bool(prefs)
        ceilings: list[tuple[float | None, str, bool]] = []
        for p in prefs:
            eff = resolve_effective_budget_for_trip(db, p, plan.currency)
            if eff.conversion_status == "unresolved" or eff.maximum_budget is None:
                add_issue("required_budget_currency_unverified", "blocking")
            else:
                ceilings.append((float(eff.maximum_budget), plan.currency, True))
        for c in constraints:
            if c.kind is ConstraintKind.BUDGET_CEILING:
                ceilings.append((c.params.get("max_total_per_person"), plan.currency, True))
        unknown_budget = bool(publication.get("required_budget") and not ceilings)
        for ceiling, currency, _verified in ceilings:
            if currency != plan.currency or ceiling is None:
                unknown_budget = True
            elif lower is not None and lower > ceiling:
                add_issue("required_budget_exceeded", "blocking")
            elif upper is None or upper > ceiling:
                unknown_budget = True
        # The generic constraint engine accepts a scalar. A range crossing a
        # ceiling cannot be evaluated as an exact amount by that engine.
        if unknown_budget:
            add_issue("trip_total_unknown", "blocking", card_ids=[i.id for i in activities])
        times = {r.activity_card_id: r.time_value for r in projection.activities}
        for day in {i.day_date for i in activities}:
            ordered = [i for i in activities if i.day_date == day]
            for a, b in zip(ordered, ordered[1:]):
                route = current_route(a, b, times.get(a.id), times.get(b.id))
                if (not route or a.duration_min is None or times.get(a.id) is None
                        or times.get(b.id) is None or
                        times[a.id] + (a.duration_min + route.get("buffer_min", 0)) / 60
                        + route["duration_sec"] / 3600 > times[b.id] + 1e-6):
                    add_issue("route_evidence_unavailable", "blocking", day_date=day_text(day),
                              card_ids=[a.id, b.id])
    if not publication:
        submitted_max_prefs = list(db.scalars(select(Preference).join(TripMembership,
            TripMembership.id == Preference.trip_membership_id).where(
            TripMembership.trip_id == trip.id, current_participant_membership_clause(),
            Preference.submitted_at.is_not(None), Preference.maximum_budget.is_not(None))))
        if submitted_max_prefs:
            required_budget = True
            for p in submitted_max_prefs:
                eff = resolve_effective_budget_for_trip(db, p, plan.currency)
                if eff.conversion_status == "unresolved" or eff.maximum_budget is None:
                    add_issue("required_budget_currency_unverified", "blocking")
                elif total is not None and total > float(eff.maximum_budget):
                    add_issue("required_budget_exceeded", "blocking")
    if required_budget and total is None and not publication:
        add_issue(
            "trip_total_unknown",
            "blocking",
            card_ids=[item.id for item in activities],
        )
    elif not required_budget and total is None:
        add_issue("estimated_total_unknown", "warning")

    if publication:
        required_ids = set(publication.get("required_hours_item_ids", ()))
        if required_ids - set(activities_by_id):
            add_issue("opening_hours_unverified", "blocking")

    for day, facts in walk_by_day.items():
        for constraint in constraints:
            if constraint.kind is not ConstraintKind.WALK_LIMIT:
                continue
            status = evaluate_walking_limit(constraint.params, facts)
            if status is WalkingStatus.SATISFIED:
                continue
            code = "walk_limit" if status is WalkingStatus.VIOLATED else "walking_distance_unknown"
            add_issue(code, "blocking", day_date=day_text(day),
                card_ids=[row.activity_card_id for row in projection.activities if row.day_date == day],
                message=SAFE_TEXT[constraint.kind] if status is WalkingStatus.VIOLATED else None)

    for entry in projection.activities:
        item = activities_by_id.get(entry.activity_card_id)
        if item is None:
            continue
        time_card = time_by_id.get(entry.time_card_id or "")
        start_hour = float(time_card.time_value) if time_card is not None else None
        if publication:
            opening = current_opening_status(item, start_hour)
            obligated = (publication.get("opening_hours_required") or
                         item.id in publication.get("required_hours_item_ids", ()))
            if obligated and (opening is None or (publication.get("version", 1) >= 2 and
                    _data(item).get("hours_binding") != hours_identity(item))):
                opening = OpeningHoursStatus.UNKNOWN
            if opening is OpeningHoursStatus.CLOSED:
                add_issue("place_closed", "blocking", day_date=day_text(item.day_date), card_ids=[item.id])
            elif opening is OpeningHoursStatus.UNKNOWN:
                add_issue("opening_hours_unverified", "blocking", day_date=day_text(item.day_date), card_ids=[item.id])
        if (
            start_hour is not None
            and item.duration_min is not None
            and activity_ends_after_day(start_hour, item.duration_min)
        ):
            add_issue(
                "activity_end_outside_day",
                "blocking",
                day_date=day_text(item.day_date),
                card_ids=[item.id, time_card.id],
            )
        item_view = ItemView(
            id=item.id,
            day_date=item.day_date,
            start_hour=start_hour,
            duration_min=item.duration_min,
            price_per_person=item.price_per_person,
            tags=frozenset(item.tags or ()),
            dietary_tags=frozenset(item.dietary_tags or ()),
            is_meal=item.is_meal,
            settledness=Settledness(item.settledness),
        )
        change = ProposedChange(
            before=item_view,
            after=item_view,
            day_walk_km_after=None,
            trip_total_after=None if publication else total,
            requested_by_membership_id="",
        )
        for constraint in constraints:
            if constraint.kind is ConstraintKind.WALK_LIMIT:
                continue  # Already evaluated once against current daily transfer facts.
            if constraint.kind is ConstraintKind.TIME_WINDOW:
                latest = constraint.params.get("latest_hour")
                if latest is not None and start_hour is not None and item.duration_min is None:
                    add_issue(
                        "missing_duration_evidence",
                        "blocking",
                        day_date=day_text(item.day_date),
                        card_ids=[item.id, time_card.id] if time_card else [item.id],
                    )
                    continue
            if constraint.kind is ConstraintKind.AVOID_TAG and not item.tags:
                add_issue(
                    "avoid_tag_evidence_missing",
                    "blocking",
                    day_date=day_text(item.day_date),
                    card_ids=[item.id],
                )
                continue
            if constraint.kind is ConstraintKind.DIETARY and item.is_meal and not item.dietary_tags:
                add_issue(
                    "dietary_evidence_missing",
                    "blocking",
                    day_date=day_text(item.day_date),
                    card_ids=[item.id],
                )
                continue
            if violates(constraint, change):
                affected = [item.id]
                if time_card is not None:
                    affected.append(time_card.id)
                add_issue(
                    constraint.kind.value,
                    "blocking",
                    day_date=day_text(item.day_date),
                    card_ids=affected,
                    message=SAFE_TEXT[constraint.kind],
                )

        if item.duration_min is None and not any(
            row.code == "missing_duration_evidence"
            and item.id in row.affected_card_ids
            for row in projection.issues
        ):
            add_issue(
                "optional_duration_unknown",
                "warning",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )
        if item.price_per_person is None:
            add_issue(
                "optional_price_unknown",
                "warning",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )
        if not item.place:
            add_issue(
                "optional_place_missing",
                "warning",
                day_date=day_text(item.day_date),
                card_ids=[item.id],
            )

    issues.sort(
        key=lambda issue: (
            str(issue.get("day_date", "")),
            str(issue["severity"]),
            str(issue["code"]),
            tuple(issue["affected_card_ids"]),
        )
    )
    # Validation reads observe existing protection. Only attempted changes
    # record probes, including both allowed and blocked constraint edits.
    mitigated_categories = (DEFAULT_PROBING_TRACKER.active_categories(
        trip_id=trip.id, actor_membership_id=actor_membership_id
    ) if actor_membership_id is not None else frozenset())
    probing_mitigated = bool(mitigated_categories)
    if probing_mitigated:
        for row in issues:
            if row["severity"] == "blocking" and row.get("category") in mitigated_categories:
                row["message"] = PROBING_MITIGATED_MESSAGE
                row["probing_mitigated"] = True
        if not any(row["severity"] == "blocking" and row.get("category") in mitigated_categories for row in issues):
            # A passing read would disclose the result of an actively probed
            # category. Hold the public read until the existing window expires.
            issues.append({"code": "group_requirement", "severity": "blocking",
                "affected_card_ids": [], "message": PROBING_MITIGATED_MESSAGE,
                "probing_mitigated": True})
    blocking = [row for row in issues if row["severity"] == "blocking"]
    warnings = [row for row in issues if row["severity"] == "warning"]
    missing = [
        row
        for row in blocking
        if row["code"] in {
            "workspace_not_published",
            "planning_facts_outdated",
            "missing_duration_evidence",
            "walking_distance_unknown",
            "required_place_unverified",
            "trip_total_unknown",
            "avoid_tag_evidence_missing",
            "dietary_evidence_missing",
        }
    ]
    result: dict[str, object] = {
        "plan_id": plan.id,
        "itinerary_revision": plan.itinerary_revision,
        "validation_status": "blocked" if blocking else "passed",
        "issues": issues,
        "blocking_issues": blocking,
        "warnings": warnings,
        "missing_required_evidence": missing,
        "validated_at": datetime.now(timezone.utc).isoformat(),
    }
    if probing_mitigated:
        result["probing_mitigated"] = True
    return result


def export_projection(db: Session, plan: Plan) -> tuple[WorkspaceProjection, list[PlanItem], list[TimeCard]]:
    """Capture the exact persisted card projection used by validation/export."""

    activities = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.day_date, PlanItem.position_key, PlanItem.id)
        ).all()
    )
    time_cards = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan.id)
            .order_by(TimeCard.day_date, TimeCard.position_key, TimeCard.id)
        ).all()
    )
    return project_workspace(time_cards, activities, plan_id=plan.id), activities, time_cards


def validate_my_constraints(
    db: Session, trip: Trip, plan: Plan | None, membership: TripMembership
) -> dict[str, object]:
    """Authorized private self-view: return ONLY the calling member's own triggered constraints.

    Strictly scoped to membership.id (Organizer has zero extra access to others' constraints).
    """
    if plan is None:
        return {"plan_id": None, "triggered_constraints": []}

    activities = list(
        db.scalars(
            select(PlanItem)
            .where(PlanItem.plan_id == plan.id, PlanItem.settledness != "removed")
            .order_by(PlanItem.day_date, PlanItem.position_key, PlanItem.id)
        ).all()
    )
    time_cards = list(
        db.scalars(
            select(TimeCard)
            .where(TimeCard.plan_id == plan.id)
            .order_by(TimeCard.day_date, TimeCard.position_key, TimeCard.id)
        ).all()
    )
    projection = project_workspace(time_cards, activities, plan_id=plan.id)
    activities_by_id = {item.id: item for item in activities}
    time_by_id = {card.id: card for card in time_cards}

    triggered: list[dict[str, object]] = []
    trip_currency = (plan.currency or trip.currency or "USD").strip().upper()
    total = plan.estimated_total_per_person
    if plan.planning_publication:
        lower, upper, _ = published_cost_bounds(activities, projection, trip_currency)
        effective_total = lower if lower is not None else upper
    else:
        effective_total = total

    my_pref = db.scalar(
        select(Preference).where(Preference.trip_membership_id == membership.id)
    )
    if my_pref is not None and my_pref.submitted_at is not None:
        if my_pref.maximum_budget is not None and my_pref.maximum_budget >= 0:
            eff = resolve_effective_budget_for_trip(db, my_pref, trip_currency)
            if eff.conversion_status == "unresolved" or eff.maximum_budget is None:
                triggered.append(
                    {
                        "source": "preference_budget",
                        "category": CATEGORY_BUDGET,
                        "code": "required_budget_currency_unverified",
                        "my_limit": float(my_pref.maximum_budget),
                        "currency": (my_pref.currency or trip_currency).strip().upper(),
                        "message": (
                            f"Your maximum budget ({my_pref.maximum_budget:g} "
                            f"{(my_pref.currency or trip_currency).strip().upper()}) "
                            f"cannot currently be verified in {trip_currency}."
                        ),
                    }
                )
            elif effective_total is not None and effective_total > float(eff.maximum_budget):
                triggered.append(
                    {
                        "source": "preference_budget",
                        "category": CATEGORY_BUDGET,
                        "code": "required_budget_exceeded",
                        "my_limit": float(my_pref.maximum_budget),
                        "effective_limit_in_trip_currency": float(eff.maximum_budget),
                        "currency": (my_pref.currency or trip_currency).strip().upper(),
                        "trip_currency": trip_currency,
                        "plan_total": float(effective_total),
                        "message": (
                            f"The current plan exceeds your personal maximum budget of "
                            f"{float(eff.maximum_budget):g} {trip_currency}."
                        ),
                    }
                )
        if my_pref.available_start_date is not None or my_pref.available_end_date is not None:
            for item in activities:
                out_of_window = (
                    my_pref.available_start_date is not None
                    and item.day_date < my_pref.available_start_date
                ) or (
                    my_pref.available_end_date is not None
                    and item.day_date > my_pref.available_end_date
                )
                if out_of_window:
                    triggered.append(
                        {
                            "source": "preference_availability",
                            "category": CATEGORY_AVAILABILITY,
                            "code": "date_range",
                            "item_id": item.id,
                            "day_date": item.day_date.isoformat(),
                            "my_available_start": (
                                my_pref.available_start_date.isoformat()
                                if my_pref.available_start_date
                                else None
                            ),
                            "my_available_end": (
                                my_pref.available_end_date.isoformat()
                                if my_pref.available_end_date
                                else None
                            ),
                            "message": (
                                f"Activity on {item.day_date.isoformat()} falls outside your "
                                "personal availability window."
                            ),
                        }
                    )

    my_constraints = list(
        db.scalars(
            select(MemberConstraint)
            .where(
                MemberConstraint.trip_membership_id == membership.id,
                MemberConstraint.importance == Importance.REQUIRED.value,
            )
            .order_by(MemberConstraint.created_at, MemberConstraint.id)
        ).all()
    )
    from ..plans.classification import _constraint_params
    from ..constraints.types import Constraint

    for row in my_constraints:
        private = db.get(MemberConstraintPrivate, row.id)
        domain_constraint = Constraint(
            id=row.id,
            membership_id=row.trip_membership_id,
            kind=ConstraintKind(row.kind),
            importance=Importance.REQUIRED,
            params=_constraint_params(row),
        )
        category = public_category_for_code(row.kind)
        if domain_constraint.kind is ConstraintKind.WALK_LIMIT:
            # Reuse current bound route evidence just as group final validation does.
            for day, facts in walking_facts_by_day(activities, projection).items():
                status = evaluate_walking_limit(domain_constraint.params, facts)
                if status is WalkingStatus.SATISFIED:
                    continue
                triggered.append({
                    "source": "member_constraint", "constraint_id": row.id,
                    "category": category,
                    "code": row.kind if status is WalkingStatus.VIOLATED else "walking_distance_unknown",
                    "day_date": day.isoformat(),
                    "params": dict(row.params or {}),
                    "original_text": private.original_text if private else "",
                    "message": ("The planned transfers exceed your walking limit."
                                if status is WalkingStatus.VIOLATED else
                                "Your walking limit cannot be verified from the current transfer evidence."),
                })
            continue
        if domain_constraint.kind is ConstraintKind.BUDGET_CEILING:
            sample = activities[0] if activities else None
            if sample is not None:
                view = ItemView(
                    id=sample.id,
                    day_date=sample.day_date,
                    start_hour=sample.start_hour,
                    duration_min=sample.duration_min,
                    price_per_person=sample.price_per_person,
                    tags=frozenset(sample.tags or ()),
                    dietary_tags=frozenset(sample.dietary_tags or ()),
                    is_meal=sample.is_meal,
                    settledness=Settledness(sample.settledness),
                )
                change = ProposedChange(
                    before=view,
                    after=view,
                    day_walk_km_after=None,
                    trip_total_after=effective_total,
                    requested_by_membership_id=membership.id,
                )
                if violates(domain_constraint, change):
                    triggered.append(
                        {
                            "source": "member_constraint",
                            "constraint_id": row.id,
                            "category": category,
                            "code": row.kind,
                            "params": dict(row.params or {}),
                            "original_text": private.original_text if private else "",
                            "message": "The current plan exceeds your personal budget constraint.",
                        }
                    )
            continue

        for entry in projection.activities:
            item = activities_by_id.get(entry.activity_card_id)
            if item is None:
                continue
            time_card = time_by_id.get(entry.time_card_id or "")
            start_hour = (
                float(time_card.time_value)
                if time_card is not None
                else item.start_hour
            )
            view = ItemView(
                id=item.id,
                day_date=item.day_date,
                start_hour=start_hour,
                duration_min=item.duration_min,
                price_per_person=item.price_per_person,
                tags=frozenset(item.tags or ()),
                dietary_tags=frozenset(item.dietary_tags or ()),
                is_meal=item.is_meal,
                settledness=Settledness(item.settledness),
            )
            change = ProposedChange(
                before=view,
                after=view,
                day_walk_km_after=None,
                trip_total_after=effective_total,
                requested_by_membership_id=membership.id,
            )
            if violates(domain_constraint, change):
                triggered.append(
                    {
                        "source": "member_constraint",
                        "constraint_id": row.id,
                        "category": category,
                        "code": row.kind,
                        "item_id": item.id,
                        "day_date": item.day_date.isoformat(),
                        "params": dict(row.params or {}),
                        "original_text": private.original_text if private else "",
                        "message": f"Activity conflicts with your personal {row.kind.replace('_', ' ')} requirement.",
                    }
                )

    return {
        "plan_id": plan.id,
        "itinerary_revision": plan.itinerary_revision,
        "triggered_constraints": triggered,
    }
