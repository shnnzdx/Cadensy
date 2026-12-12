"""Travel-scoped, run-isolated tools for the LangChain/LangGraph Planner Agent.

Security & isolation invariants:
- ``trip_id``, ``actor_membership_id``, ``PlanningWorkspace``, and domain
  readers are bound in Python closures per run. Model-visible schemas never
  accept ``trip_id``, ``actor_membership_id``, SQL, filesystem paths, or shell
  commands.
- No tool mutates the Authoritative Plan or any database table.
- ``PlanningWorkspace`` is strictly per-run: Draft Itinerary and gathered place
  evidence cannot leak across runs or trips.
- Unknown or nonexistent places always return explicit ``not_found`` /
  ``unknown_fields`` markers; nothing is fabricated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field

from .capabilities import PlaceEvidenceReader, TripFactsReader
from .contracts import (
    DraftActivity,
    DraftDay,
    DraftItinerary,
    PlaceEvidence,
    PlannerOutcomeStatus,
    TripPlanningBrief,
    ValidationReport,
)
from .validator import validate_draft_itinerary


@dataclass
class ProposedOutcome:
    """Agent-proposed terminal outcome (still subject to independent validation)."""

    status: PlannerOutcomeStatus
    summary: str
    clarifying_questions: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    tradeoffs: tuple[str, ...] = ()


@dataclass
class PlanningWorkspace:
    """Ephemeral, run-isolated working state for one Planner Agent execution.

    Distinct from:
    - Task Plan (``todos`` managed in LangGraph state via TodoListMiddleware)
    - Authoritative Plan (application-owned DB state, never mutated here)
    """

    run_id: str
    trip_id: str
    actor_membership_id: str
    brief: TripPlanningBrief | None = None
    evidence_by_place_id: dict[str, PlaceEvidence] = field(default_factory=dict)
    draft_itinerary: DraftItinerary | None = None
    last_validation: ValidationReport | None = None
    proposed_outcome: ProposedOutcome | None = None
    tool_call_names: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Tool input schemas (Pydantic v2 models for clean LangChain tool binding)
# ---------------------------------------------------------------------------


class SearchPlacesArgs(BaseModel):
    query: str | None = Field(
        default=None,
        description="Optional keyword filter (name, tag, cuisine, neighborhood).",
    )
    category: str | None = Field(
        default=None,
        description="Optional category filter (e.g., museum, park, restaurant, landmark).",
    )
    meal_only: bool | None = Field(
        default=None,
        description="True for meal venues only, False for non-meal attractions only, None for both.",
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Optional required tags or dietary tags (e.g., ['vegetarian']).",
    )
    limit: int = Field(
        default=12,
        ge=1,
        le=30,
        description="Maximum number of grounded place candidates to return.",
    )


class InspectPlaceArgs(BaseModel):
    place_id: str = Field(
        description="Exact place_id returned by search_destination_places."
    )


class DraftActivityInput(BaseModel):
    place_id: str = Field(description="Exact verified place_id from place search.")
    place_name: str | None = Field(
        default=None,
        description="Optional canonical place name; defaults to the verified name when known.",
    )
    start_hour: float = Field(
        description="Start time in 24-hour decimal format (e.g. 9.5 for 09:30, 14.0 for 14:00)."
    )
    duration_min: int | None = Field(
        default=None,
        description="Duration in minutes; leave null if unknown.",
    )
    rationale: str = Field(
        default="",
        description="Brief reason why this stop fits the group's needs.",
    )


class DraftDayInput(BaseModel):
    day_index: int = Field(ge=1, description="1-based day index.")
    day_date: str = Field(description="ISO date string (YYYY-MM-DD).")
    theme: str = Field(default="", description="Short descriptive theme for the day.")
    activities: list[DraftActivityInput] = Field(
        default_factory=list,
        description="Ordered activities scheduled for this day.",
    )


class UpdateDraftArgs(BaseModel):
    days: list[DraftDayInput] = Field(
        description="Full candidate day-by-day schedule replacing the current draft."
    )
    assumptions: list[str] = Field(
        default_factory=list,
        description="Explicit assumptions made where facts were missing or ambiguous.",
    )
    tradeoffs: list[str] = Field(
        default_factory=list,
        description="Explicit group preference trade-offs.",
    )


class SubmitOutcomeArgs(BaseModel):
    status: Literal["completed", "needs_clarification", "infeasible", "incomplete"] = Field(
        description=(
            "Proposed terminal status. 'completed' requires a valid draft itinerary; "
            "independent validation will still verify before completion is accepted."
        )
    )
    summary: str = Field(description="Concise traveler-facing summary of the result.")
    clarifying_questions: list[str] = Field(
        default_factory=list,
        description="Concrete questions needed if status is needs_clarification.",
    )
    blockers: list[str] = Field(
        default_factory=list,
        description="Concrete blocking reasons if status is infeasible or incomplete.",
    )
    assumptions: list[str] = Field(default_factory=list)
    tradeoffs: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Tool factory
# ---------------------------------------------------------------------------


def build_planner_tools(
    *,
    workspace: PlanningWorkspace,
    trip_reader: TripFactsReader,
    place_reader: PlaceEvidenceReader,
) -> list[BaseTool]:
    """Create the exact set of travel-scoped tools for a single Planner run."""

    def _ensure_brief() -> TripPlanningBrief:
        if workspace.brief is None:
            workspace.brief = trip_reader.read_trip_brief(
                trip_id=workspace.trip_id,
                actor_membership_id=workspace.actor_membership_id,
            )
        return workspace.brief

    @tool("get_trip_planning_brief")
    def get_trip_planning_brief() -> dict[str, Any]:
        """Read authorized, privacy-safe trip facts, dates, anonymized hard constraints, and soft group preferences."""
        workspace.tool_call_names.append("get_trip_planning_brief")
        brief = _ensure_brief()
        return _serialize_brief(brief)

    @tool("search_destination_places", args_schema=SearchPlacesArgs)
    def search_destination_places(
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: list[str] | None = None,
        limit: int = 12,
    ) -> dict[str, Any]:
        """Search verified place candidates for the trip's destination. Returns grounded place_ids, known facts, and explicit unknown_fields."""
        workspace.tool_call_names.append("search_destination_places")
        brief = _ensure_brief()
        places = place_reader.search_places(
            destination=brief.destination,
            query=query,
            category=category,
            meal_only=meal_only,
            tags=tags or (),
            limit=limit,
        )
        for place in places:
            workspace.evidence_by_place_id[place.place_id] = place
        return {
            "destination": brief.destination,
            "count": len(places),
            "places": [_serialize_place(p) for p in places],
        }

    @tool("inspect_place_details", args_schema=InspectPlaceArgs)
    def inspect_place_details(place_id: str) -> dict[str, Any]:
        """Inspect verified details for a specific place_id. Returns status='not_found' if the place does not exist in verified evidence."""
        workspace.tool_call_names.append("inspect_place_details")
        brief = _ensure_brief()
        place = workspace.evidence_by_place_id.get(place_id)
        if place is None:
            place = place_reader.get_place(
                destination=brief.destination, place_id=place_id
            )
            if place is not None:
                workspace.evidence_by_place_id[place.place_id] = place
        if place is None:
            return {
                "status": "not_found",
                "verified": False,
                "place_id": place_id,
                "message": (
                    "Place not found in verified destination evidence. "
                    "Do not invent facts or schedule unverified places."
                ),
            }
        return {
            "status": "found",
            "verified": place.provenance.verified,
            "place": _serialize_place(place),
        }

    @tool("update_draft_itinerary", args_schema=UpdateDraftArgs)
    def update_draft_itinerary(
        days: list[dict[str, Any]] | list[DraftDayInput],
        assumptions: list[str] | None = None,
        tradeoffs: list[str] | None = None,
    ) -> dict[str, Any]:
        """Create or replace the run-scoped candidate Draft Itinerary (never mutates the Authoritative Plan)."""
        workspace.tool_call_names.append("update_draft_itinerary")
        brief = _ensure_brief()

        parsed_days: list[DraftDay] = []
        unverified_ids: list[str] = []
        known_cost = 0.0
        has_unknown_prices = False

        for raw_day in days:
            day_obj = (
                raw_day
                if isinstance(raw_day, DraftDayInput)
                else DraftDayInput.model_validate(raw_day)
            )
            try:
                parsed_date = date.fromisoformat(day_obj.day_date)
            except ValueError:
                return {
                    "status": "rejected",
                    "error": f"Invalid ISO date '{day_obj.day_date}' for day {day_obj.day_index}.",
                }

            draft_activities: list[DraftActivity] = []
            for act in day_obj.activities:
                evidence = workspace.evidence_by_place_id.get(act.place_id)
                if evidence is None:
                    unverified_ids.append(act.place_id)
                    has_unknown_prices = True
                    draft_activities.append(
                        DraftActivity(
                            place_id=act.place_id,
                            place_name=act.place_name or act.place_id,
                            start_hour=float(act.start_hour),
                            duration_min=act.duration_min,
                            is_meal=False,
                            rationale=act.rationale,
                            price_per_person=None,
                            source="unverified",
                            unknown_fields=("unverified_place",),
                        )
                    )
                else:
                    if evidence.price_per_person is None:
                        has_unknown_prices = True
                    else:
                        known_cost += float(evidence.price_per_person)
                    draft_activities.append(
                        DraftActivity(
                            place_id=evidence.place_id,
                            place_name=act.place_name or evidence.name,
                            start_hour=float(act.start_hour),
                            duration_min=(
                                act.duration_min
                                if act.duration_min is not None
                                else evidence.duration_min
                            ),
                            is_meal=evidence.is_meal_venue,
                            rationale=act.rationale,
                            price_per_person=evidence.price_per_person,
                            source=evidence.provenance.source.value,
                            unknown_fields=evidence.unknown_fields,
                        )
                    )

            parsed_days.append(
                DraftDay(
                    day_index=day_obj.day_index,
                    day_date=parsed_date,
                    theme=day_obj.theme,
                    activities=tuple(draft_activities),
                )
            )

        workspace.draft_itinerary = DraftItinerary(
            destination=brief.destination,
            currency=brief.currency,
            days=tuple(parsed_days),
            estimated_known_cost_per_person=round(known_cost, 2)
            if not has_unknown_prices
            else None,
            has_unknown_prices=has_unknown_prices,
            assumptions=tuple(assumptions or ()),
            tradeoffs=tuple(tradeoffs or ()),
        )
        # Clear stale validation result until re-validated
        workspace.last_validation = None

        return {
            "status": "draft_updated",
            "day_count": len(parsed_days),
            "activity_count": sum(len(d.activities) for d in parsed_days),
            "known_cost_per_person": round(known_cost, 2),
            "has_unknown_prices": has_unknown_prices,
            "unverified_place_ids": unverified_ids,
            "validation_status": "pending",
        }

    @tool("validate_draft_itinerary")
    def validate_draft_itinerary_tool() -> dict[str, Any]:
        """Run the independent deterministic validator on the current Draft Itinerary and return errors and warnings."""
        workspace.tool_call_names.append("validate_draft_itinerary")
        brief = _ensure_brief()
        report = validate_draft_itinerary(
            brief=brief,
            draft=workspace.draft_itinerary,
            verified_places=workspace.evidence_by_place_id,
        )
        workspace.last_validation = report
        return _serialize_validation(report)

    @tool("submit_planner_outcome", args_schema=SubmitOutcomeArgs)
    def submit_planner_outcome(
        status: Literal["completed", "needs_clarification", "infeasible", "incomplete"],
        summary: str,
        clarifying_questions: list[str] | None = None,
        blockers: list[str] | None = None,
        assumptions: list[str] | None = None,
        tradeoffs: list[str] | None = None,
    ) -> dict[str, Any]:
        """Record the agent's proposed final outcome. Final 'completed' status is still gated by independent harness validation."""
        workspace.tool_call_names.append("submit_planner_outcome")
        outcome_status = PlannerOutcomeStatus(status)
        workspace.proposed_outcome = ProposedOutcome(
            status=outcome_status,
            summary=summary.strip(),
            clarifying_questions=tuple(clarifying_questions or ()),
            blockers=tuple(blockers or ()),
            assumptions=tuple(assumptions or ()),
            tradeoffs=tuple(tradeoffs or ()),
        )
        return {
            "recorded": True,
            "proposed_status": outcome_status.value,
            "note": (
                "Final independent validation will run after your final response."
                if outcome_status is PlannerOutcomeStatus.COMPLETED
                else "Non-completed outcome recorded."
            ),
        }

    return [
        get_trip_planning_brief,
        search_destination_places,
        inspect_place_details,
        update_draft_itinerary,
        validate_draft_itinerary_tool,
        submit_planner_outcome,
    ]


def _serialize_brief(brief: TripPlanningBrief) -> dict[str, Any]:
    return {
        "trip_name": brief.trip_name,
        "destination": brief.destination,
        "start_date": brief.start_date.isoformat() if brief.start_date else None,
        "end_date": brief.end_date.isoformat() if brief.end_date else None,
        "planned_dates": [d.isoformat() for d in brief.planned_dates],
        "currency": brief.currency,
        "participant_count": brief.participant_count,
        "hard_constraints": [
            {
                "constraint_id": hc.constraint_id,
                "kind": hc.kind,
                "params": hc.params,
                "safe_summary": hc.safe_summary,
                "affected_member_count": hc.affected_member_count,
            }
            for hc in brief.hard_constraints
        ],
        "soft_preferences": {
            "interests": list(brief.soft_preferences.interests),
            "travel_styles": list(brief.soft_preferences.travel_styles),
            "ideal_budget_per_person": brief.soft_preferences.ideal_budget_per_person,
            "notes": list(brief.soft_preferences.notes),
        },
        "member_preferences": [
            {
                "member_slot": mp.member_slot,
                "interests": list(mp.interests),
                "travel_style": mp.travel_style,
                "ideal_budget_per_person": mp.ideal_budget_per_person,
            }
            for mp in brief.member_preferences
        ],
        "authoritative_plan": {
            "status": brief.authoritative_plan.status,
            "revision": brief.authoritative_plan.revision,
            "item_count": brief.authoritative_plan.item_count,
            "locked_or_booked_count": brief.authoritative_plan.locked_or_booked_count,
        },
        "unknown_facts": list(brief.unknown_facts),
        "provenance": {
            "source": brief.provenance.source.value,
            "source_ref": brief.provenance.source_ref,
            "verified": brief.provenance.verified,
        },
    }


def _serialize_place(place: PlaceEvidence) -> dict[str, Any]:
    return {
        "place_id": place.place_id,
        "name": place.name,
        "local_name": place.local_name,
        "category": place.category,
        "address": place.address,
        "latitude": place.latitude,
        "longitude": place.longitude,
        "price_per_person": place.price_per_person,
        "duration_min": place.duration_min,
        "opens_hour": place.opens_hour,
        "closes_hour": place.closes_hour,
        "opening_hours_text": place.opening_hours_text,
        "is_meal_venue": place.is_meal_venue,
        "tags": list(place.tags),
        "dietary_tags": list(place.dietary_tags),
        "unknown_fields": list(place.unknown_fields),
        "provenance": {
            "source": place.provenance.source.value,
            "source_ref": place.provenance.source_ref,
            "verified": place.provenance.verified,
        },
    }


def _serialize_validation(report: ValidationReport) -> dict[str, Any]:
    return {
        "is_valid": report.is_valid,
        "checked_activity_count": report.checked_activity_count,
        "known_cost_per_person": report.known_cost_per_person,
        "unknown_price_count": report.unknown_price_count,
        "estimated_walk_km_by_day": report.estimated_walk_km_by_day,
        "constraint_evaluations": [
            {
                "constraint_id": c.constraint_id,
                "kind": c.kind,
                "status": c.status.value,
                "reason": c.reason,
            }
            for c in report.constraint_evaluations
        ],
        "errors": [
            {
                "code": f.code,
                "message": f.message,
                "day_index": f.day_index,
                "place_id": f.place_id,
            }
            for f in report.errors
        ],
        "warnings": [
            {
                "code": f.code,
                "message": f.message,
                "day_index": f.day_index,
                "place_id": f.place_id,
            }
            for f in report.warnings
        ],
    }
