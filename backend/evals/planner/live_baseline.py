"""Synthetic live scenarios and isolated, explicitly gated provider composition.

No live grader or execution is enabled here. Facts require independent review.
"""

from dataclasses import dataclass, replace
from datetime import date, datetime
from urllib.parse import urlsplit

from app.agents.base import APPROVED_DEEPSEEK_MODELS, provider_catalog
from app.agents.planner_agent import (
    AnonymousMemberPreference, HardConstraintSpec, LifecycleConfig, PlannerBudget,
    PlannerRequest, SoftPreferenceSummary, TripPlanningBrief, build_deepseek_chat_model,
)
from app.agents.planner_agent.capabilities import InMemoryPlaceEvidenceReader, InMemoryTripFactsReader
from app.agents.planner_agent.providers import DeepSeekFetchAdapter, DeepSeekSearchAdapter, GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter


@dataclass(frozen=True)
class LiveCase:
    case_id: str
    destination: str
    start: date
    end: date
    currency: str
    budget_per_person: float
    profiles: tuple[tuple[str, ...], ...]
    required: tuple[str, ...]
    research: tuple[str, ...]
    acceptance: tuple[str, ...]
    dietary_tags: tuple[str, ...] = ()

    def brief(self) -> TripPlanningBrief:
        constraints = [HardConstraintSpec(
            constraint_id="budget", kind="budget_ceiling",
            params={"max_total_per_person": self.budget_per_person, "currency": self.currency},
            safe_summary="Respect the trip budget",
        )]
        if self.dietary_tags:
            constraints.append(HardConstraintSpec(
                constraint_id="diet", kind="dietary",
                params={"required_tags": list(self.dietary_tags)}, safe_summary="Respect dietary needs",
            ))
        return TripPlanningBrief(
            trip_id=f"live-{self.case_id}", trip_name=self.case_id, destination=self.destination,
            start_date=self.start, end_date=self.end, currency=self.currency,
            participant_count=len(self.profiles), hard_constraints=tuple(constraints),
            soft_preferences=SoftPreferenceSummary(interests=tuple(dict.fromkeys(
                interest for profile in self.profiles for interest in profile))),
            member_preferences=tuple(AnonymousMemberPreference(
                member_slot=f"slot-{i}", interests=profile,
            ) for i, profile in enumerate(self.profiles)),
        )


LIVE_CASES = (
    LiveCase("L01", "Chicago", date(2027, 4, 12), date(2027, 4, 13), "USD", 180,
             (("architecture", "museums"),), ("Two days within budget",),
             ("Verify opening hours, admission and routes for the applicable dates",),
             ("Distinct usable activities on both days", "Applicable cost and route evidence or explicit gaps")),
    LiveCase("L02", "New York", date(2027, 5, 11), date(2027, 5, 12), "USD", 200,
             (("art museums",), ("parks", "walking"), ("food markets",)),
             ("Respect per-person budget", "Include a vegetarian meal"),
             ("Find accessible alternatives across interests and verify hours and routes",),
             ("Evaluate each member's coverage", "Verify vegetarian meal and budget applicability"),
             ("vegetarian",)),
    LiveCase("L03", "Tokyo", date(2027, 6, 8), date(2027, 6, 8), "JPY", 9000,
             (("regional noodles", "small independent restaurants"),),
             ("Include a niche food stop within budget",),
             ("Resolve restaurant branch identity and verify menu prices and opening hours",),
             ("Correct branch and dated price evidence in JPY", "Unknown prices remain unknown")),
)


@dataclass(frozen=True)
class FactReview:
    """Independent reviewer record; missing evidence remains unverified."""
    entity: str
    source_url: str | None = None
    retrieved_at: datetime | None = None
    applicable_date: date | None = None
    opening_hours: str | None = None
    price: float | None = None
    currency: str | None = None
    audience: str | None = None
    route_evidence: str | None = None
    conflicting_sources: tuple[str, ...] = ()
    conflict_resolution: str | None = None
    unknown_fields: tuple[str, ...] = ()
    verdict: str = "unverified"

    def verification_status(self, *, date_required: date, fields: tuple[str, ...]) -> str:
        """Require independently reviewed, applicable evidence for each requested fact."""
        url = urlsplit(self.source_url or "")
        allowed = {"opening_hours", "price", "currency", "audience", "route_evidence"}
        if not set(fields) <= allowed:
            raise ValueError("Unsupported review field")
        if self.verdict == "rejected":
            return "rejected"
        if (self.verdict != "verified" or not self.entity.strip()
                or url.scheme not in {"https", "http"} or not url.hostname
                or self.retrieved_at is None or self.retrieved_at.tzinfo is None
                or self.applicable_date != date_required or self.unknown_fields
                or (self.conflicting_sources and not self.conflict_resolution)):
            return "unverified"
        if any(getattr(self, field) is None or getattr(self, field) == "" for field in fields):
            return "unverified"
        if "price" in fields and (self.price < 0 or not self.currency or not self.audience):
            return "unverified"
        return "verified"


def compose_live(case_id: str, *, owner_authorized: bool = False) -> dict:
    """Construct isolated dependencies only. Does not invoke a model or provider."""
    if not owner_authorized:
        raise PermissionError("Live evaluation requires separate Owner authorization")
    case = next((case for case in LIVE_CASES if case.case_id == case_id), None)
    if case is None:
        raise ValueError("Unknown synthetic live case")
    config = provider_catalog()["deepseek"]
    import os
    geo_key = os.environ.get("GEOAPIFY_API_KEY", "").strip()
    if not config.api_key or not geo_key or config.model not in APPROVED_DEEPSEEK_MODELS:
        raise RuntimeError("Approved DeepSeek and Geoapify configuration required")
    brief = case.brief()
    return dict(
        model=build_deepseek_chat_model(api_key=config.api_key, model_name=config.model, base_url=config.base_url),
        trip_reader=InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"eval-member-1"}}),
        place_reader=InMemoryPlaceEvidenceReader({}),
        web_search_providers=(DeepSeekSearchAdapter(api_key=config.api_key),),
        web_extract_providers=(DeepSeekFetchAdapter(api_key=config.api_key),),
        geo_provider=GeoapifyPlacesAdapter(api_key=geo_key),
        routing_provider=GeoapifyRoutingAdapter(api_key=geo_key),
        protected_secrets=(config.api_key, geo_key),
    )


def live_run_budget() -> PlannerBudget:
    return replace(PlannerBudget(), lifecycle=LifecycleConfig(overall_deadline_seconds=120))


def live_request(case_id: str) -> PlannerRequest:
    case = next((case for case in LIVE_CASES if case.case_id == case_id), None)
    if case is None:
        raise ValueError("Unknown synthetic live case")
    brief = case.brief()
    return PlannerRequest(
        trip_id=brief.trip_id, actor_membership_id="eval-member-1",
        goal="; ".join((*case.required, *case.research)), budget=live_run_budget(),
    )


def live_dry_run() -> dict:
    """Inspect the proposed limits without credentials or network access."""
    from dataclasses import asdict
    return {
        "case_ids": [case.case_id for case in LIVE_CASES],
        "per_case_budget": asdict(live_run_budget()),
        "maximum_cases": len(LIVE_CASES),
        "maximum_main_attempts": len(LIVE_CASES) * live_run_budget().max_model_calls,
        "maximum_summary_attempts": len(LIVE_CASES) * live_run_budget().max_summary_model_calls,
        "maximum_research_requests": len(LIVE_CASES) * sum((
            live_run_budget().research.max_web_searches, live_run_budget().research.max_web_extractions,
            live_run_budget().research.max_place_queries, live_run_budget().research.max_route_queries,
        )),
        "execution_enabled": False,
        "fact_verification": "independent review required",
    }
