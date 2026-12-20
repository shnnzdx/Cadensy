"""Travel-scoped, run-isolated tools for the LangChain/LangGraph Planner Agent (PA-02A).

Capability-oriented Tool Inventory (10 domain tools + ``write_todos``):
1. ``get_trip_planning_brief`` — authorized, privacy-safe detached trip facts.
2. ``search_places`` — unified Geographic-first place discovery (Cadensy Place
   Cache / fixtures + optional Geoapify Places v2). Replaces PA-01
   ``search_destination_places`` to avoid parallel duplicate place search tools.
3. ``get_place_details`` — verified place detail lookup (Cache / Geoapify Place
   Details v2) AND optional Entity Resolution linking a web-discovered name to
   verified geographic places. Replaces PA-01 ``inspect_place_details``.
4. ``search_web`` — Adaptive Hybrid Search (``standard`` / ``supplementary`` /
   ``cross_check``) routed across DeepSeek Search and Tavily Search.
5. ``read_web_page`` — Level-2 on-demand web extraction routed across DeepSeek
   Fetch and Tavily Extract with public-URL / SSRF boundary enforcement.
6. ``record_research_fact`` — submit a structured fact grounded in a server-
   minted ``source_evidence_id`` + verbatim excerpt (programmatically verified;
   conflicts preserved rather than overwritten).
7. ``read_research_evidence`` — selective retrieval from the run-scoped
   Research Workspace (by place, fact type, evidence ID, source, or unresolved).
8. ``update_draft_itinerary`` — update run-scoped candidate Draft Itinerary.
9. ``validate_draft_itinerary`` — run independent deterministic validation.
10. ``submit_planner_outcome`` — record proposed terminal outcome (final
    ``completed`` and ``infeasible`` remain gated by the Harness).

Security & isolation invariants:
- ``trip_id``, ``actor_membership_id``, ``PlanningWorkspace``, and routers are
  bound in Python closures per run.
- No shell, filesystem, raw SQL, arbitrary HTTP, or authoritative-plan writes.
- External search/page payloads are size-capped and framed as untrusted data.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
import copy
import asyncio
import threading
from typing import Any, Callable, Literal, TypeVar

T = TypeVar("T")

from langchain_core.tools import BaseTool, StructuredTool, tool
from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic.json_schema import SkipJsonSchema

from .capabilities import PlaceEvidenceReader, TripFactsReader
from .duration_resolution import fixed_duration, resolve_duration
from .execution_measurements import measured_execution
from .contracts import (
    CostKind,
    DraftActivity,
    DraftDay,
    DraftItinerary,
    EntityResolutionStatus,
    PlanningDayIntent,
    PlanningSkeleton,
    pace_planning_considerations,
    PlaceEntityMatch,
    PlaceEvidence,
    PlannedLeg,
    PlannerOutcomeStatus,
    ResearchBudget,
    RouteEvidence,
    SearchMode,
    TransportMode,
    TripPlanningBrief,
    ValidationReport,
    VerificationLevel,
)
from .cost_model import aggregate_cost_intervals
from .effective_facts import reproject_draft_with_effective_facts, resolve_effective_activity_facts
from .entity_resolution import resolve_web_candidate_to_places
from .evidence import EvidenceStore
from .semantic_refs import SemanticPlaceRefs
from .router import AdaptiveResearchRouter
from .security import (
    ProtectedDataRegistry,
    cap_tool_output,
    frame_untrusted_payload,
    truncate_text,
)
from .validator import validate_draft_itinerary
from .optimization import OptimizationProblem, OptimizationStatus, optimize_itinerary


@dataclass
class ProposedOutcome:
    """Agent-proposed terminal outcome (still subject to independent gating)."""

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
    semantic_planning_enabled: bool = False
    goal: str = ""
    completion_requirements: tuple | None = None
    successful_web_queries: set[str] = field(default_factory=set)
    evidence_by_place_id: dict[str, PlaceEvidence] = field(default_factory=dict)
    route_evidence_by_id: dict[str, RouteEvidence] = field(default_factory=dict)
    evidence_store: EvidenceStore = field(default_factory=EvidenceStore)
    protected_registry: ProtectedDataRegistry = field(
        default_factory=ProtectedDataRegistry
    )
    entity_matches: dict[str, PlaceEntityMatch] = field(default_factory=dict)
    required_public_entities: dict[str, str] = field(default_factory=dict)
    discovery_shortlist_ids: frozenset[str] | None = None
    semantic_place_refs: SemanticPlaceRefs | None = None
    last_discovery_result: Any = None
    draft_itinerary: DraftItinerary | None = None
    planning_skeleton: PlanningSkeleton | None = None
    candidate_decisions: dict[str, str] = field(default_factory=dict)
    planning_events: list[str] = field(default_factory=list)
    first_skeleton_turn: int | None = None
    first_draft_turn: int | None = None
    last_progress_turn: int | None = None
    repeated_empty_search_count: int = 0
    _empty_search_keys: set[str] = field(default_factory=set)
    group_search_categories: set[str] = field(default_factory=set)
    last_validation: ValidationReport | None = None
    optimization_fingerprint: str | None = None
    # Internal only. Rebuilt by validation and bound to the input fingerprint.
    group_analysis: dict[str, Any] | None = None
    repair_history: list[dict[str, Any]] = field(default_factory=list)
    repair_active: bool = False
    proposed_outcome: ProposedOutcome | None = None
    completion_binding: tuple | None = None
    provisional_ready_binding: tuple | None = None
    tool_call_names: list[str] = field(default_factory=list)
    evidence_recovery_counts: dict[str, int] = field(default_factory=dict)
    repeated_evidence_recoveries: int = 0
    recently_recovered_evidence_ids: list[str] = field(default_factory=list)
    snapshot_stale: bool = False
    snapshot_stale_reason: str | None = None
    invalid_tool_recovery_attempts: int = 0
    invalid_tool_call_unrecovered: bool = False
    invalid_tool_diagnostics: list[dict[str, Any]] = field(default_factory=list)
    _commit_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def commit_if_active(
        self, lifecycle: Any | None, fn: Callable[[], T]
    ) -> tuple[bool, T | None]:
        """Unified atomic state-commit boundary (FIX-01).

        Checks the lifecycle active fence and mutates workspace state atomically
        under a short in-memory lock (never held across network or model I/O).
        """
        with self._commit_lock:
            if lifecycle is not None:
                return lifecycle.commit_if_active(fn)
            return True, fn()


def completion_state_binding(workspace: PlanningWorkspace) -> tuple:
    """Called under the workspace lock. Final authorization is checked again on exit."""
    from .optimization import OptimizationProblem
    problem = OptimizationProblem(
        workspace.brief, workspace.evidence_by_place_id, workspace.route_evidence_by_id,
        workspace.planning_skeleton, workspace.candidate_decisions, workspace.evidence_store,
    )
    return (workspace.draft_itinerary, problem.fingerprint, workspace.completion_requirements)


# ---------------------------------------------------------------------------
# Tool input schemas (Pydantic v2 models)
# ---------------------------------------------------------------------------


class SearchPlacesArgs(BaseModel):
    query: str | None = Field(
        default=None,
        description="Optional keyword filter (name, tag, cuisine, neighborhood).",
    )
    category: str | None = Field(
        default=None,
        description=(
            "Optional category filter. Supports natural categories (museum, zoo, landmark, "
            "temple, park, restaurant, tour) or Geoapify dotted taxonomy (e.g. tourism.sights, "
            "catering.restaurant). Omit to inspect all cached destination places."
        ),
    )
    meal_only: bool | None = Field(
        default=None,
        description="True for meal venues only, False for non-meal attractions only, None for both.",
    )
    tags: list[str] = Field(
        default_factory=list,
        description="Optional required tags or dietary tags (e.g., ['vegetarian']).",
    )
    latitude: float | None = Field(
        default=None,
        description="Optional center latitude for radius/nearby geographic search.",
    )
    longitude: float | None = Field(
        default=None,
        description="Optional center longitude for radius/nearby geographic search.",
    )
    radius_m: int | None = Field(
        default=None,
        ge=100,
        le=25000,
        description="Optional search radius in meters when latitude/longitude are provided.",
    )
    limit: int = Field(
        default=12,
        ge=1,
        le=30,
        description="Maximum number of grounded place candidates to return.",
    )


class GetPlaceDetailsArgs(BaseModel):
    place_id: str | None = Field(
        default=None,
        description="Exact place_id returned by search_places (e.g., 'geoapify:...').",
    )
    candidate_name: str | None = Field(
        default=None,
        description="Optional web-discovered place name to resolve against verified geographic places.",
    )
    address_hint: str | None = Field(
        default=None,
        description="Optional address or district hint to disambiguate entity resolution.",
    )
    latitude_hint: float | None = Field(default=None, description="Optional known latitude for identity verification.")
    longitude_hint: float | None = Field(default=None, description="Optional known longitude for identity verification.")
    source_url: str | None = Field(
        default=None,
        description="Optional original source URL where candidate_name was discovered.",
    )


class SearchWebArgs(BaseModel):
    query: str = Field(
        description="Public travel search query (1-128 chars; never include private member info)."
    )
    mode: Literal["standard", "supplementary", "cross_check"] = Field(
        default="standard",
        description=(
            "'standard' uses the default provider; 'supplementary' prefers a different "
            "provider than previously tried; 'cross_check' queries both providers within "
            "budget and deduplicates by canonical original URL."
        ),
    )
    max_results: int = Field(default=5, ge=1, le=15)
    include_domains: list[str] = Field(default_factory=list)
    exclude_domains: list[str] = Field(default_factory=list)
    time_range: Literal["day", "week", "month", "year"] | None = Field(default=None)
    force_refresh: bool = Field(default=False)


class ReadWebPageArgs(BaseModel):
    url: str = Field(
        description="Public http/https URL from search results to fetch/extract on demand."
    )
    query: str | None = Field(
        default=None,
        description="Optional focus topic (e.g., 'ticket price opening hours') for extraction.",
    )
    force_refresh: bool = Field(default=False)


class RecordResearchFactArgs(BaseModel):
    subject_place_id: str = Field(
        description="Target place_id or web-candidate identifier this fact describes."
    )
    fact_type: str = Field(
        description="Fact field (e.g., price, opening_hours, dietary, reservation, accessibility)."
    )
    value: Any = Field(description="Structured extracted value.")
    source_evidence_id: str | None = Field(
        default=None,
        description=(
            "Exact server-minted evidence_id returned by search_web or read_web_page. "
            "Do NOT call record_research_fact to re-record facts already present in place effective_facts."
        ),
    )
    supporting_excerpt: str = Field(
        description="Verbatim excerpt from the cited source supporting this value."
    )
    is_estimate: bool = Field(
        default=False,
        description="Set True if this is an explicit planning assumption rather than sourced evidence.",
    )
    applicable_date: str | None = Field(
        default=None,
        description="Optional ISO date (YYYY-MM-DD) when this fact applies.",
    )
    applicable_days: str | None = Field(
        default=None,
        description="Optional day scope ('weekday', 'weekend', 'daily').",
    )
    audience: str | None = Field(
        default=None,
        description="Optional ticket audience ('adult', 'child', 'student', 'senior', 'general').",
    )
    currency: str | None = Field(default=None)
    unit: str | None = Field(
        default=None,
        description="Optional pricing unit ('per_person', 'per_group', 'per_visit', 'per_hour').",
    )
    is_free: bool | None = Field(default=None)
    subject_entity_name: str | None = Field(default=None)


class GetRouteArgs(BaseModel):
    origin_place_id: str = Field(description="Verified place_id of the origin activity.")
    destination_place_id: str = Field(description="Verified place_id of the destination activity.")
    mode: Literal["walk", "drive", "approximated_transit", "bicycle"] = Field(
        default="walk",
        description="Ground transport mode. Note: 'approximated_transit' is not live schedule-verified.",
    )
    departure_time_iso: str | None = Field(
        default=None,
        description="Optional ISO departure timestamp if relevant.",
    )
    force_refresh: bool = Field(default=False)


class ReadResearchEvidenceArgs(BaseModel):
    subject_place_id: str | None = Field(default=None)
    fact_type: str | None = Field(default=None)
    evidence_id: str | None = Field(default=None)
    source_provider: str | None = Field(default=None)
    applicable_date: str | None = Field(
        default=None,
        description="Optional ISO date filter (YYYY-MM-DD).",
    )
    unresolved_only: bool = Field(
        default=False,
        description="When True, return only unknown/conflicting facts, conflicts, and open gaps.",
    )
    limit: int = Field(
        default=10,
        ge=1,
        le=30,
        description="Maximum number of facts to return in this page.",
    )
    cursor: int = Field(
        default=0,
        ge=0,
        description="Pagination cursor (0-based offset) from previous next_cursor.",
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


class PlannedLegInput(BaseModel):
    origin_place_id: str = Field(description="Verified origin place_id.")
    destination_place_id: str = Field(description="Verified destination place_id.")
    mode: Literal["walk", "drive", "approximated_transit", "bicycle"] = Field(
        default="walk",
        description="Planned transport mode between consecutive activities.",
    )
    route_evidence_id: str | None = Field(
        default=None,
        description="Server-minted route_evidence_id returned by get_route.",
    )
    buffer_min: int | None = Field(
        default=None,
        ge=0,
        le=120,
        description="Optional transition buffer in minutes.",
    )


class DraftDayInput(BaseModel):
    day_index: int = Field(ge=1, description="1-based day index.")
    day_date: str = Field(description="ISO date string (YYYY-MM-DD).")
    theme: str = Field(default="", description="Short descriptive theme for the day.")
    activities: list[DraftActivityInput] = Field(
        default_factory=list,
        description="Ordered activities scheduled for this day.",
    )
    planned_legs: list[PlannedLegInput] = Field(
        default_factory=list,
        description="Optional planned transportation legs between consecutive activities.",
    )


class CompactDraftStop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: int = Field(ge=1, description="One-based trip day.")
    place_id: str = Field(description="Exact discovered place ID.")
    start_hour: float = Field(ge=0, lt=24, description="Decimal hour, e.g. 9.5 for 09:30.")
    duration_min: int | None = Field(default=None, gt=0)
    route_evidence_id: str | None = Field(default=None, description="Verified route from the previous stop on this day.")
    mode: Literal["walk", "drive", "approximated_transit", "bicycle"] | None = None
    buffer_min: int | None = Field(default=None, ge=0, le=120)


class UpdateDraftArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stops: list[CompactDraftStop] | None = Field(default=None, min_length=1,
        description='Ordered stops, e.g. [{"day":1,"place_id":"<discovered ID>","start_hour":9.5}]. '
                    'Dates come from the trip. Add incoming route_evidence_id and mode for transitions.')
    # Accepted for existing scripted callers, omitted from the model-facing schema.
    days: SkipJsonSchema[list[DraftDayInput] | None] = None
    assumptions: list[str] = Field(
        default_factory=list,
        description="Explicit assumptions made where facts were missing or ambiguous.",
    )
    tradeoffs: list[str] = Field(
        default_factory=list,
        description="Explicit group preference trade-offs.",
    )

    @model_validator(mode="after")
    def require_one_schedule(self):
        if (self.stops is None) == (self.days is None):
            raise ValueError("Provide exactly one schedule.")
        return self


class OptimizeItineraryArgs(BaseModel):
    use_solver: bool | None = Field(default=None, description="Override adaptive CP-SAT selection when needed.")
    max_solver_seconds: float = Field(default=2.0, ge=0.05, le=5.0)


class PlanningDayInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day_date: str = Field(description="ISO date within the trip, e.g. 2026-09-22.")
    theme: str = ""
    unfilled_slots: list[str] = Field(default_factory=list)
    candidate_place_ids: list[str] = Field(default_factory=list, description="Only IDs returned by place discovery.")


class CandidateDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    place_id: str = Field(description="Exact discovered place ID. Omit this decision until discovery succeeds.")
    status: Literal["relevant", "shortlisted", "selected", "discarded"]


class UpdatePlanningSkeletonArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    objectives: list[str] = Field(min_length=1, description="Planning objectives. For an initial skeleton, send only objectives.")
    days: list[PlanningDayInput] = Field(default_factory=list, description="Optional dated intentions. Do not send day_index, place_id or status here.")
    required_experiences: list[str] = Field(default_factory=list)
    outstanding_blockers: list[str] = Field(default_factory=list)
    candidate_decisions: list[CandidateDecisionInput] = Field(default_factory=list, description="Optional decisions for discovered IDs only.")
    reconcile_model_notes: bool = Field(default=False, description="After a draft exists, request review of stale model notes against current validation and required goals. Revalidate afterward.")


class ActivityIntentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    place_id: str
    purpose: str = Field(min_length=1, max_length=160, description="Experience purpose for this proposal.")
    priority: int = Field(default=1, ge=0, le=3, strict=True, description="Relative planning priority.")
    preferred_start_hour: float | None = Field(default=None, ge=0, le=24, description="Optional soft intent window start, local hour.")
    preferred_end_hour: float | None = Field(default=None, ge=0, le=24, description="Optional soft intent window end, local hour.")
    estimated_duration_min: int | None = Field(default=None, ge=15, le=480, strict=True,
        description="Editable self-paced visit estimate in minutes. No published length required. "
                    "Omit for verified durations, unknown fixed lengths or insufficient basis.")
    uncertainty: Literal["low", "medium", "high"] = Field(default="high", description="Uncertainty of the duration estimate.")

    @model_validator(mode="after")
    def check_window(self):
        if (self.preferred_start_hour is None) != (self.preferred_end_hour is None):
            raise ValueError("Provide both preferred window bounds.")
        if self.preferred_start_hour is not None and self.preferred_start_hour >= self.preferred_end_hour:
            raise ValueError("Preferred window must have positive length.")
        return self


class IntentionalFreeTimeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    kind: Literal["meal_open", "rest", "flexible_exploration", "buffer", "free_day"] = Field(
        description="Typed category of deliberate unbooked time: intra-day interval (meal_open, rest, flexible_exploration, buffer) or an explicitly requested full open day (free_day)."
    )
    window_label: str = Field(
        default="",
        max_length=60,
        description="Optional coarse time label such as 'midday', 'afternoon', or 'evening'.",
    )
    duration_min: int | None = Field(
        default=None,
        ge=15,
        le=480,
        strict=True,
        description="Optional approximate open window duration in minutes.",
    )
    note: str = Field(
        default="",
        max_length=160,
        description="Optional brief traveler-safe note (never a fabricated venue or reservation).",
    )


class SemanticDayInput(PlanningDayInput):
    activity_intents: list[ActivityIntentInput] = Field(default_factory=list, max_length=30,
        description="Proposed purposes, priorities, soft windows and uncertain durations for discovered IDs.")


class SemanticSkeletonArgs(UpdatePlanningSkeletonArgs):
    days: list[SemanticDayInput] = Field(default_factory=list)


class DiscoverySemanticDayInput(SemanticDayInput):
    intentional_free_time: list[IntentionalFreeTimeInput] = Field(
        default_factory=list,
        max_length=6,
        description=(
            "Deliberate open time (unbooked meals, rest, flexible exploration, travel buffer). "
            "Use this instead of unfilled_slots for intentional free time; reserve unfilled_slots "
            "only for genuine unresolved requirements."
        ),
    )


class DiscoverySemanticSkeletonArgs(SemanticSkeletonArgs):
    days: list[DiscoverySemanticDayInput] = Field(default_factory=list)


class CompactActivity(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    id: str = Field(description="Run-local P reference from the authorized candidate context.")
    purpose: str = Field(min_length=1, max_length=160)
    priority: int = Field(default=2, ge=0, le=3, strict=True)
    duration: int | None = Field(default=None, ge=15, le=480, strict=True,
        description="Editable minutes for a self-paced visit without a trusted length. Use interests, pace, purpose and time. "
                    "Include uncertainty. Omit for unknown fixed lengths or insufficient evidence.")
    uncertainty: Literal["low", "medium", "high"] = "high"
    window: tuple[float, float] | None = Field(default=None, description="Optional local hour bounds.")

    @model_validator(mode="after")
    def check_window(self):
        if self.window is not None and not (0 <= self.window[0] < self.window[1] <= 24):
            raise ValueError("Invalid preferred window")
        return self


class CompactDay(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: int = Field(ge=1, le=30, description="One-based index into the trip dates.")
    theme: str = Field(default="", max_length=100)
    activities: list[CompactActivity] = Field(default_factory=list, max_length=30)
    free: list[IntentionalFreeTimeInput] = Field(default_factory=list, max_length=6)
    unfilled: list[str] = Field(default_factory=list, description="Genuine unresolved needs only.")


class CompactDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    status: Literal["shortlisted", "discarded"]


class CompactSemanticArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    days: list[CompactDay] = Field(default_factory=list, max_length=30)
    decisions: list[CompactDecision] = Field(default_factory=list, max_length=30,
        description="Optional explicit backup or rejection decisions. Omission is not rejection.")
    reconcile_model_notes: bool = False


def expand_compact_semantics(args: CompactSemanticArgs, workspace: PlanningWorkspace, brief):
    """Resolve the entire request before any planning state is changed."""
    refs = workspace.semantic_place_refs
    if refs is None:
        raise ValueError("PLACE_REFERENCES_UNAVAILABLE")
    if args.reconcile_model_notes and (args.days or args.decisions):
        raise ValueError("RECONCILE_MUST_BE_SEPARATE")
    days = []
    for day in args.days:
        if day.day > len(brief.planned_dates):
            raise ValueError("INVALID_PLANNING_DAY")
        intents = []
        for activity in day.activities:
            pid = refs.resolve(activity.id, workspace)
            intents.append(ActivityIntentInput(
                place_id=pid, purpose=activity.purpose, priority=activity.priority,
                estimated_duration_min=activity.duration, uncertainty=activity.uncertainty,
                preferred_start_hour=activity.window[0] if activity.window else None,
                preferred_end_hour=activity.window[1] if activity.window else None))
        days.append(DiscoverySemanticDayInput(
            day_date=brief.planned_dates[day.day - 1].isoformat(), theme=day.theme,
            candidate_place_ids=[i.place_id for i in intents], activity_intents=intents,
            intentional_free_time=day.free, unfilled_slots=day.unfilled))
    decisions = [CandidateDecisionInput(place_id=refs.resolve(d.id, workspace), status=d.status)
                 for d in args.decisions]
    if any(d.status == "discarded" and any(d.place_id in day.candidate_place_ids for day in days)
           for d in decisions):
        raise ValueError("DISCARDED_ACTIVITY")
    return days, decisions


class SubmitOutcomeArgs(BaseModel):
    status: Literal["completed", "needs_clarification", "infeasible", "incomplete"] = Field(
        description=(
            "Proposed terminal status. 'completed' requires a valid draft itinerary; "
            "'infeasible' requires deterministic closed-domain proof."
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


def resolve_and_commit_candidate(
    *,
    workspace, router, lifecycle, exact_lookup_enabled,
    brief: TripPlanningBrief,
    candidate_name: str,
    fetched: tuple[PlaceEvidence, ...],
    address_hint: str | None,
    source_url: str | None,
    latitude_hint: float | None,
    longitude_hint: float | None,
    lookup_errors: list[dict[str, str]],
    lookup_status: str | None,
) -> dict[str, Any]:
    def _write() -> PlaceEntityMatch:
        if exact_lookup_enabled:
            match = resolve_web_candidate_to_places(
                candidate_name=candidate_name, destination=brief.destination,
                known_places=(*workspace.evidence_by_place_id.values(), *fetched),
                source_url=source_url, require_entity_evidence=True,
                address_hint=address_hint, latitude=latitude_hint, longitude=longitude_hint,
            )
            if match.navigable and router.exact_identity_blocked(match.matched_place_id):
                match = replace(match, status=EntityResolutionStatus.AMBIGUOUS,
                    matched_place_id=None, navigable=False, coordinates_verified=False,
                    reason="Conflicting identity evidence was recorded during this run.")
            if not match.navigable:
                router.reject_exact_identity(match.candidate_place_ids)
                if match.candidate_place_ids:
                    workspace.last_validation = None
                    workspace.group_analysis = None
                    workspace.optimization_fingerprint = None
                    if workspace.completion_binding is not None:
                        workspace.completion_binding = None
                        workspace.proposed_outcome = None
                workspace.entity_matches[candidate_name.strip().casefold()] = match
                return match
        for p in fetched:
            if exact_lookup_enabled and p.place_id != match.matched_place_id:
                continue
            workspace.evidence_by_place_id[p.place_id] = p
            workspace.evidence_store.register_place_source(p)
        if fetched:
            workspace.last_validation = None
            workspace.group_analysis = None
            workspace.optimization_fingerprint = None
        known = list(workspace.evidence_by_place_id.values())
        match = resolve_web_candidate_to_places(
            candidate_name=candidate_name.strip(),
            destination=brief.destination,
            known_places=known,
            address_hint=address_hint,
            latitude=latitude_hint, longitude=longitude_hint,
            source_url=source_url,
            require_entity_evidence=exact_lookup_enabled,
        )
        workspace.entity_matches[candidate_name.strip().casefold()] = match
        return match

    committed, match = workspace.commit_if_active(lifecycle, _write)
    if not committed or match is None:
        return {
            "status": "rejected",
            "error": "Run is closed or cancelled; entity resolution not committed.",
        }
    return {
        "status": match.status.value,
        "candidate_name": match.candidate_name,
        "matched_place_id": match.matched_place_id,
        "candidate_place_ids": list(match.candidate_place_ids),
        "navigable": match.navigable,
        "coordinates_verified": match.coordinates_verified,
        "source_url": match.source_url,
        "reason": match.reason,
        "lookup_status": lookup_status,
        "lookup_errors": lookup_errors,
    }


def build_planner_tools(
    *,
    workspace: PlanningWorkspace,
    trip_reader: TripFactsReader,
    place_reader: PlaceEvidenceReader,
    research_router: AdaptiveResearchRouter | None = None,
    research_budget: ResearchBudget | None = None,
    lifecycle: Any = None,
    observer: Any = None,
    candidate_discovery_enabled: bool = False,
) -> list[BaseTool]:
    """Create the exact set of travel-scoped tools for a single Planner run."""
    budget = research_budget or ResearchBudget()
    router = research_router or AdaptiveResearchRouter(
        budget=budget,
        evidence_store=workspace.evidence_store,
        protected_registry=workspace.protected_registry,
        place_reader=place_reader,
        lifecycle=lifecycle,
    )
    exact_lookup_enabled = getattr(router, "exact_lookup_enabled", False)
    # EvidenceStore writes performed inside the Router share the same lock as
    # optimizer snapshots and all other workspace state transitions.
    router._state_lock = workspace._commit_lock

    def _can_commit() -> bool:
        return True if lifecycle is None else bool(lifecycle.can_commit_state())

    def _ensure_brief() -> TripPlanningBrief:
        if workspace.brief is None:
            workspace.brief = trip_reader.read_trip_brief(
                trip_id=workspace.trip_id,
                actor_membership_id=workspace.actor_membership_id,
            )
        workspace.protected_registry.register_group(workspace.brief)
        return workspace.brief

    def safe_text(value: str) -> str:
        return workspace.protected_registry.redact(value)

    def _mark_completion_ready(report: ValidationReport) -> bool:
        # Called only inside the active workspace commit fence after fresh validation.
        from .completion import evaluate_requirements, requirements_from_goal
        from .contracts import ConstraintEvaluationStatus
        requirements = workspace.completion_requirements
        if requirements is None:
            requirements = requirements_from_goal(workspace.goal)
        if (not report.is_valid or workspace.draft_itinerary is None
                or workspace.proposed_outcome is not None
                or any(c.status is not ConstraintEvaluationStatus.SATISFIED
                       for c in evaluate_requirements(requirements, workspace))):
            return False
        workspace.proposed_outcome = ProposedOutcome(
            status=PlannerOutcomeStatus.COMPLETED, summary="Candidate itinerary ready for review.")
        workspace.completion_binding = completion_state_binding(workspace)
        return True

    def _serialize_workspace_place(place: PlaceEvidence, brief: TripPlanningBrief) -> dict[str, Any]:
        result = _serialize_place(place)
        readiness = _workspace_place_readiness(workspace, place, brief)
        readiness.pop("blocking_conflicts", None)  # Internal Progress classification.
        result.update(readiness)
        return result

    @tool("get_trip_planning_brief")
    def get_trip_planning_brief() -> dict[str, Any]:
        """Read authorized, privacy-safe trip facts, dates, anonymized hard constraints, and soft group preferences."""
        workspace.tool_call_names.append("get_trip_planning_brief")
        brief = _ensure_brief()
        return _serialize_brief(brief, protected_registry=workspace.protected_registry)

    @tool(
        "update_planning_skeleton",
        description=(
            "Record semantic days using one-based day numbers and run-local P references. "
            "Each activity has id and purpose. For self-paced visits without a trusted length, provide editable "
            "duration minutes and uncertainty using interests, pace, purpose and available time. "
            "No published length is needed. Preserve known lengths; omit unknown fixed or unsupported durations. "
            "Use decisions only for explicit backups or rejections. Use free for intentional open time "
            "and unfilled for genuine gaps. Set reconcile_model_notes alone to review stale notes."
            if candidate_discovery_enabled and getattr(router, "draft_progression", None) is not None
            else None
        ),
        args_schema=(
            CompactSemanticArgs
            if candidate_discovery_enabled and getattr(router, "draft_progression", None) is not None
            else (
                SemanticSkeletonArgs
                if getattr(router, "draft_progression", None) is not None
                else UpdatePlanningSkeletonArgs
            )
        ),
    )
    def update_planning_skeleton(
        objectives: list[str] | None = None,
        days: list[PlanningDayInput] | None = None,
        required_experiences: list[str] | None = None,
        outstanding_blockers: list[str] | None = None,
        candidate_decisions: list[CandidateDecisionInput] | None = None,
        reconcile_model_notes: bool = False,
        decisions: list[CompactDecision] | None = None,
    ) -> dict[str, Any]:
        """Record revisable intent. Start with {"objectives":["Plan the trip"]}.
        Add dates with day_date and discovered candidate_place_ids only after search.
        Candidate decisions use {"place_id":"<discovered ID>","status":"selected"}.
        Request reconcile_model_notes only after reviewing a draft and its required goals.
        """
        workspace.tool_call_names.append("update_planning_skeleton")
        brief = _ensure_brief()
        if candidate_discovery_enabled and getattr(router, "draft_progression", None) is not None:
            try:
                if objectives is not None or required_experiences or outstanding_blockers or candidate_decisions:
                    raise ValueError("LEGACY_FIELDS_NOT_ALLOWED")
                compact = CompactSemanticArgs.model_validate({
                    "days": days or [], "decisions": decisions or [],
                    "reconcile_model_notes": reconcile_model_notes,
                })
                days, candidate_decisions = expand_compact_semantics(compact, workspace, brief)
            except ValueError:
                return {"status": "rejected", "code": "INVALID_COMPACT_SEMANTICS",
                        "next_action": "Use only authorized P references and compact days."}
            objectives = ["Plan the requested trip"]
        objectives = objectives or []
        if reconcile_model_notes:
            from .completion import evaluate_requirements
            from .contracts import ConstraintEvaluationStatus
            from .validator import validate_draft_itinerary
            try:
                latest = lifecycle.run_sync_db_blocking(lambda: trip_reader.read_trip_brief(
                    trip_id=workspace.trip_id, actor_membership_id=workspace.actor_membership_id
                )) if lifecycle else trip_reader.read_trip_brief(
                    trip_id=workspace.trip_id, actor_membership_id=workspace.actor_membership_id)
            except Exception:
                latest = None
            def reconcile():
                s = workspace.planning_skeleton
                if not s or not workspace.draft_itinerary:
                    return {"status": "rejected", "code": "DRAFT_REQUIRED", "next_action": "build_draft"}
                outstanding = [c.code for c in evaluate_requirements(workspace.completion_requirements or (), workspace)
                               if c.status is not ConstraintEvaluationStatus.SATISFIED]
                if outstanding:
                    return {"status": "rejected", "code": "REQUIRED_TASKS_OUTSTANDING",
                            "outstanding_required_tasks": outstanding[:6], "next_action": "resolve_required_tasks"}
                problem = _optimization_problem_unlocked()
                cleared = replace(s, revision=s.revision + 1, outstanding_blockers=(),
                    days=tuple(replace(d, unfilled_slots=()) for d in s.days))
                cleared_problem = replace(problem, skeleton=cleared)
                report = validate_draft_itinerary(
                    brief=copy.deepcopy(brief), draft=copy.deepcopy(workspace.draft_itinerary),
                    verified_places=copy.deepcopy(workspace.evidence_by_place_id),
                    evidence_store=copy.deepcopy(workspace.evidence_store),
                    route_evidence_by_id=copy.deepcopy(workspace.route_evidence_by_id),
                    planning_skeleton=cleared, candidate_decisions=dict(workspace.candidate_decisions),
                    current_optimization_fingerprint=cleared_problem.fingerprint, current_brief=latest,
                    require_current_brief=True)
                if not report.is_valid:
                    return {"status": "rejected", "code": "DRAFT_NOT_VERIFIED",
                            "error_codes": [f.code for f in report.errors][:6],
                            "next_action": "resolve_validation_errors"}
                workspace.planning_skeleton = cleared
                workspace.last_validation = report
                workspace.group_analysis = None
                workspace.optimization_fingerprint = None
                workspace.planning_events.append("model_notes_reconciled")
                ready = _mark_completion_ready(report)
                return {"status": "skeleton_updated", "revision": s.revision + 1,
                        "next_action": "finalize" if ready else "revalidate_draft_or_reoptimize",
                        "note": "Only model notes were cleared after required goals and draft checks passed."}
            committed, result = workspace.commit_if_active(lifecycle, reconcile)
            return result if committed else {"status": "rejected", "error": "Run is closed or cancelled."}
        if len(objectives) > 10 or len(days or ()) > 30 or len(required_experiences or ()) > 15 or len(outstanding_blockers or ()) > 15 or len(candidate_decisions or ()) > 30:
            return {"status": "rejected", "error": "Planning update exceeds size limits."}
        allowed_dates = set(brief.planned_dates)
        if days and not allowed_dates:
            return {"status": "rejected", "error": "Trip dates are unknown; record objectives without dated slots."}
        # When candidate_discovery is active, enforce strict shortlist allowlist across
        # candidate_place_ids, activity_intents, and candidate_decisions.
        req_subjects = {
            r.subject.strip().casefold()
            for r in (workspace.completion_requirements or ())
            if getattr(r, "kind", None) == "activity"
        }
        required_anchor_ids = {
            m.matched_place_id
            for key, m in workspace.entity_matches.items()
            if m.navigable and m.matched_place_id and key.strip().casefold() in req_subjects
        }
        existing_draft_ids = (
            {a.place_id for d in workspace.draft_itinerary.days for a in d.activities}
            if workspace.draft_itinerary is not None else set()
        )
        strict_allowed_ids = (
            (required_anchor_ids | set(workspace.discovery_shortlist_ids) | existing_draft_ids)
            if workspace.discovery_shortlist_ids is not None else None
        )
        parsed_days: list[PlanningDayIntent] = []
        rejected_duration_estimates: list[dict[str, str]] = []
        for raw in days or ():
            day = raw if isinstance(raw, PlanningDayInput) else PlanningDayInput.model_validate(raw)
            try:
                day_date = date.fromisoformat(day.day_date)
            except ValueError:
                return {"status": "rejected", "error": "Invalid planning date."}
            if allowed_dates and day_date not in allowed_dates:
                return {"status": "rejected", "error": "Planning date is outside the trip."}
            if any(pid not in workspace.evidence_by_place_id for pid in day.candidate_place_ids):
                return {"status": "rejected", "code": "UNDISCOVERED_PLACE",
                        "error": "Day intent references an undiscovered place.", "next_action": "search_places"}
            if strict_allowed_ids is not None and any(
                pid not in strict_allowed_ids or workspace.candidate_decisions.get(pid) == "discarded"
                for pid in day.candidate_place_ids
            ):
                return {"status": "rejected", "code": "UNAPPROVED_CANDIDATE_ID",
                        "error": "Day intent references a place outside the approved shortlist or discarded."}
            intents = getattr(day, "activity_intents", ())
            if (len({i.place_id for i in intents}) != len(intents)
                    or any(i.place_id not in day.candidate_place_ids
                           or not workspace.evidence_store.is_place_eligible(i.place_id)
                           or workspace.candidate_decisions.get(i.place_id) == "discarded"
                           for i in intents)):
                return {"status": "rejected", "code": "INELIGIBLE_INTENT"}
            if any(i.estimated_duration_min is not None
                   and workspace.evidence_by_place_id[i.place_id].duration_min is not None
                   and i.estimated_duration_min != workspace.evidence_by_place_id[i.place_id].duration_min
                   for i in intents):
                return {"status": "rejected", "code": "CONFLICTING_DURATION_ESTIMATE"}
            from .contracts import ActivityIntent, IntentionalFreeTimeSlot
            day_intents: list[ActivityIntent] = []
            for i in intents:
                place = workspace.evidence_by_place_id[i.place_id]
                est = i.estimated_duration_min
                if est is not None and place.duration_min is None and fixed_duration(place):
                    est = None
                    rejected_duration_estimates.append({
                        "place_id": i.place_id,
                        "code": "FIXED_DURATION_ESTIMATE_NOT_ALLOWED",
                    })
                day_intents.append(ActivityIntent(
                    i.place_id, safe_text(i.purpose), i.priority,
                    i.preferred_start_hour, i.preferred_end_hour, est,
                    i.uncertainty,
                ))
            free_slots = tuple(
                IntentionalFreeTimeSlot(
                    kind=slot.kind,
                    window_label=safe_text(slot.window_label.strip()),
                    duration_min=slot.duration_min,
                    note=safe_text(slot.note.strip()),
                )
                for slot in getattr(day, "intentional_free_time", ())
            )
            parsed_days.append(PlanningDayIntent(
                day_date=day_date, theme=safe_text(day.theme.strip()),
                unfilled_slots=tuple(safe_text(s.strip()) for s in day.unfilled_slots if s.strip()),
                candidate_place_ids=tuple(day.candidate_place_ids),
                activity_intents=tuple(day_intents),
                intentional_free_time=free_slots,
            ))
        if len({d.day_date for d in parsed_days}) != len(parsed_days):
            return {"status": "rejected", "error": "Planning dates must be unique."}
        decisions = [x if isinstance(x, CandidateDecisionInput) else CandidateDecisionInput.model_validate(x) for x in candidate_decisions or ()]
        if any(x.place_id not in workspace.evidence_by_place_id for x in decisions):
            return {"status": "rejected", "code": "UNDISCOVERED_PLACE",
                    "error": "Candidate decision references an undiscovered place.",
                    "next_action": "search_places_or_omit_candidate_decisions"}
        if len({x.place_id for x in decisions}) != len(decisions):
            return {"status": "rejected", "code": "DUPLICATE_CANDIDATE_DECISION",
                    "error": "Conflicting duplicate candidate decisions for the same place_id."}
        if strict_allowed_ids is not None:
            for decision in decisions:
                if (workspace.candidate_decisions.get(decision.place_id) == "discarded"
                        and decision.status != "discarded"):
                    return {"status": "rejected", "code": "DISCARDED_CANDIDATE_REACTIVATION",
                            "error": "A previously discarded candidate cannot be reactivated."}
                if decision.place_id in required_anchor_ids and decision.status == "discarded":
                    return {"status": "rejected", "code": "CANNOT_DISCARD_REQUIRED_ANCHOR",
                            "error": "A required trip anchor cannot be discarded."}
        if strict_allowed_ids is not None and any(x.place_id not in strict_allowed_ids for x in decisions):
            return {"status": "rejected", "code": "UNAPPROVED_CANDIDATE_ID",
                    "error": "Candidate decision references a place outside the approved shortlist."}
        new_decisions = dict(workspace.candidate_decisions)
        for decision in decisions:
            # Optional shortlist candidates cannot acquire mandatory 'selected' semantics from model decisions.
            if (strict_allowed_ids is not None
                    and decision.status == "selected"
                    and decision.place_id not in required_anchor_ids):
                if new_decisions.get(decision.place_id) != "discarded":
                    new_decisions[decision.place_id] = "shortlisted"
            else:
                new_decisions[decision.place_id] = decision.status
        if any(new_decisions.get(pid) == "discarded" for day in parsed_days for pid in day.candidate_place_ids):
            return {"status": "rejected", "error": "A discarded candidate cannot remain in a day intent."}
        # Pace is copied from authorized anonymous profiles, never inferred from the model.
        pace = pace_planning_considerations(brief.member_preferences)
        next_revision = 1 if workspace.planning_skeleton is None else workspace.planning_skeleton.revision + 1
        # In controlled candidate-discovery mode, user requirements live in completion_requirements;
        # do not allow model-supplied required_experiences to inject mandatory optimizer obligations.
        effective_required_exp = (
            () if strict_allowed_ids is not None
            else tuple(safe_text(s.strip()) for s in required_experiences or () if s.strip())
        )
        skeleton = PlanningSkeleton(
            objectives=tuple(safe_text(s.strip()) for s in objectives if s.strip()),
            days=tuple(parsed_days),
            required_experiences=effective_required_exp,
            outstanding_blockers=tuple(safe_text(s.strip()) for s in outstanding_blockers or () if s.strip()),
            pace_considerations=pace,
            fixed_commitments=brief.protected_commitments,
            revision=next_revision,
        )
        if not skeleton.objectives:
            return {"status": "rejected", "error": "At least one non-empty objective is required."}
        def _commit() -> None:
            workspace.planning_skeleton = skeleton
            workspace.last_validation = None
            workspace.group_analysis = None
            workspace.optimization_fingerprint = None
            workspace.provisional_ready_binding = None
            if workspace.first_skeleton_turn is None:
                workspace.first_skeleton_turn = lifecycle.model_usage.main_model_attempts if lifecycle else 0
            workspace.last_progress_turn = lifecycle.model_usage.main_model_attempts if lifecycle else 0
            workspace.candidate_decisions = new_decisions
            workspace.planning_events.append("skeleton_created" if next_revision == 1 else "skeleton_revised")
            workspace.planning_events.extend(f"candidate_{x.status}" for x in decisions)
        committed, _ = workspace.commit_if_active(lifecycle, _commit)
        if not committed:
            return {"status": "rejected", "error": "Run is closed or cancelled."}
        response = {
            "status": "skeleton_updated", "revision": next_revision,
            "planned_dates": [d.day_date.isoformat() for d in parsed_days],
            "unfilled_slots": sum(len(d.unfilled_slots) for d in parsed_days),
            "protected_commitments": len(skeleton.fixed_commitments),
            "pace_considerations": list(pace),
            "candidate_decisions": new_decisions,
            "note": "Planning structure only; draft and independent validation are separate.",
        }
        if rejected_duration_estimates:
            response["rejected_duration_estimates"] = rejected_duration_estimates
            response["duration_missing"] = [r["place_id"] for r in rejected_duration_estimates]
        return response

    def _commit_places_and_format(
        *,
        brief: TripPlanningBrief,
        places: tuple[PlaceEvidence, ...],
        errors: list[dict[str, str]],
        status: str,
        search_key: str,
    ) -> dict[str, Any]:
        places = tuple(p for p in places if workspace.evidence_store.is_place_eligible(p.place_id))
        def _write() -> None:
            for place in places:
                if not workspace.evidence_store.is_place_eligible(place.place_id):
                    continue
                workspace.evidence_by_place_id[place.place_id] = place
                workspace.evidence_store.register_place_source(place)
            if places:
                workspace.last_validation = None
                workspace.group_analysis = None
                workspace.optimization_fingerprint = None
            if not places:
                if search_key in workspace._empty_search_keys:
                    workspace.repeated_empty_search_count += 1
                workspace._empty_search_keys.add(search_key)

        committed, _ = workspace.commit_if_active(lifecycle, _write)
        if not committed:
            return {
                "status": "rejected",
                "error": "Run is closed or cancelled; place search results not committed.",
            }
        diag = dict(getattr(router, "last_place_search_diagnostics", {}) or {})
        payload: dict[str, Any] = {
            "status": status,
            "destination": brief.destination,
            "count": len(places),
            "places": [
                _serialize_workspace_place(p, brief)
                for p in places
            ],
            "errors": errors,
        }
        if diag:
            payload["search_diagnostics"] = diag
        if not places and workspace.repeated_empty_search_count:
            payload["planning_advice"] = "Repeated empty search. Reconsider the unfilled planning need, try a meaningful alternative candidate or broader valid query, and preserve any unmet requirement."
        return cap_tool_output(payload, budget.max_tool_output_chars)

    def _search_places_sync(
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: list[str] | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 12,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("search_places")
        if category:
            with workspace._commit_lock:
                workspace.group_search_categories.add(category.strip().casefold())
        brief = _ensure_brief()
        places, errors, status = router.search_places(
            destination=brief.destination,
            query=query,
            category=category,
            meal_only=meal_only,
            tags=tags or (),
            latitude=latitude,
            longitude=longitude,
            radius_m=radius_m,
            limit=limit,
        )
        return _commit_places_and_format(
            brief=brief, places=places, errors=errors, status=status,
            search_key=str((query, category, meal_only, tuple(tags or ()), latitude, longitude, radius_m)).casefold(),
        )

    async def _search_places_async(
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: list[str] | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 12,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("search_places")
        if category:
            with workspace._commit_lock:
                workspace.group_search_categories.add(category.strip().casefold())
        brief = _ensure_brief()
        places, errors, status = await router.asearch_places(
            destination=brief.destination,
            query=query,
            category=category,
            meal_only=meal_only,
            tags=tags or (),
            latitude=latitude,
            longitude=longitude,
            radius_m=radius_m,
            limit=limit,
        )
        return _commit_places_and_format(
            brief=brief, places=places, errors=errors, status=status,
            search_key=str((query, category, meal_only, tuple(tags or ()), latitude, longitude, radius_m)).casefold(),
        )

    search_places = StructuredTool.from_function(
        func=_search_places_sync,
        coroutine=_search_places_async,
        name="search_places",
        description="Search verified geographic place candidates (Cadensy Place Cache / Geoapify Places). Returns grounded place_ids, known facts, and explicit unknown_fields.",
        args_schema=SearchPlacesArgs,
    )

    def _format_place_details(
        *,
        place_id: str,
        place: PlaceEvidence | None,
        errors: list[dict[str, str]],
        from_external: bool,
    ) -> dict[str, Any]:
        if not workspace.evidence_store.is_place_eligible(place_id):
            return {"status": "invalidated", "verified": False, "place_id": place_id,
                    "message": "Identity evidence conflicts. Resolve the identity before using this place."}
        if place is not None and from_external:
            def _write() -> None:
                workspace.evidence_by_place_id[place.place_id] = place
                workspace.evidence_store.register_place_source(place)
                workspace.last_validation = None
                workspace.group_analysis = None
                workspace.optimization_fingerprint = None

            committed, _ = workspace.commit_if_active(lifecycle, _write)
            if not committed:
                return {
                    "status": "rejected",
                    "error": "Run is closed or cancelled; place details not committed.",
                }
        if place is None:
            return {
                "status": "not_found",
                "verified": False,
                "place_id": place_id,
                "errors": errors,
                "message": (
                    "Place not found in verified destination evidence. "
                    "Do not invent facts or schedule unverified places."
                ),
            }
        return cap_tool_output(
            {
                "status": "found",
                "verified": place.provenance.verified,
                "place": _serialize_workspace_place(place, _ensure_brief()),
                "errors": errors,
            },
            budget.max_tool_output_chars,
        )

    def _resolve_and_commit_candidate(**kwargs):
        return resolve_and_commit_candidate(workspace=workspace, router=router,
            lifecycle=lifecycle, exact_lookup_enabled=exact_lookup_enabled, **kwargs)

    def _candidate_has_location(brief, candidate_name, address_hint, source_url, latitude_hint, longitude_hint):
        match = resolve_web_candidate_to_places(
            candidate_name=candidate_name.strip(), destination=brief.destination,
            known_places=tuple(workspace.evidence_by_place_id.values()),
            address_hint=address_hint, source_url=source_url,
            latitude=latitude_hint, longitude=longitude_hint,
            require_entity_evidence=exact_lookup_enabled,
        )
        return match.navigable

    def _get_place_details_sync(
        place_id: str | None = None,
        candidate_name: str | None = None,
        address_hint: str | None = None,
        source_url: str | None = None,
        latitude_hint: float | None = None,
        longitude_hint: float | None = None,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("get_place_details")
        brief = _ensure_brief()

        if place_id:
            if not workspace.evidence_store.is_place_eligible(place_id):
                return {"status": "invalidated", "verified": False, "place_id": place_id,
                        "message": "Identity evidence conflicts. Resolve the identity before using this place."}
            place = workspace.evidence_by_place_id.get(place_id)
            errors: list[dict[str, str]] = []
            from_external = False
            if place is None:
                place, errors = router.get_place_details(
                    destination=brief.destination, place_id=place_id
                )
                from_external = True
            return _format_place_details(
                place_id=place_id, place=place, errors=errors, from_external=from_external
            )

        if candidate_name and candidate_name.strip():
            fetched: tuple[PlaceEvidence, ...] = ()
            lookup_errors, lookup_status = [], None
            if exact_lookup_enabled or not _candidate_has_location(
                brief, candidate_name, address_hint, source_url, latitude_hint, longitude_hint
            ):
                fetched, lookup_errors, lookup_status = router.search_places(
                    destination=brief.destination,
                    query=candidate_name.strip(),
                    exact_name=True,
                    limit=10,
                    known_places=tuple(workspace.evidence_by_place_id.values()),
                )
            return _resolve_and_commit_candidate(
                brief=brief,
                candidate_name=candidate_name,
                fetched=fetched,
                address_hint=address_hint,
                source_url=source_url,
                latitude_hint=latitude_hint, longitude_hint=longitude_hint,
                lookup_errors=lookup_errors,
                lookup_status=lookup_status,
            )

        return {
            "status": "invalid_request",
            "message": "Provide either place_id or candidate_name.",
        }

    async def _get_place_details_async(
        place_id: str | None = None,
        candidate_name: str | None = None,
        address_hint: str | None = None,
        source_url: str | None = None,
        latitude_hint: float | None = None,
        longitude_hint: float | None = None,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("get_place_details")
        brief = _ensure_brief()

        if place_id:
            if not workspace.evidence_store.is_place_eligible(place_id):
                return {"status": "invalidated", "verified": False, "place_id": place_id,
                        "message": "Identity evidence conflicts. Resolve the identity before using this place."}
            place = workspace.evidence_by_place_id.get(place_id)
            errors: list[dict[str, str]] = []
            from_external = False
            if place is None:
                place, errors = await router.aget_place_details(
                    destination=brief.destination, place_id=place_id
                )
                from_external = True
            return _format_place_details(
                place_id=place_id, place=place, errors=errors, from_external=from_external
            )

        if candidate_name and candidate_name.strip():
            fetched: tuple[PlaceEvidence, ...] = ()
            lookup_errors, lookup_status = [], None
            if exact_lookup_enabled or not _candidate_has_location(
                brief, candidate_name, address_hint, source_url, latitude_hint, longitude_hint
            ):
                fetched, lookup_errors, lookup_status = await router.asearch_places(
                    destination=brief.destination,
                    query=candidate_name.strip(),
                    exact_name=True,
                    limit=10,
                    known_places=tuple(workspace.evidence_by_place_id.values()),
                )
            return _resolve_and_commit_candidate(
                brief=brief,
                candidate_name=candidate_name,
                fetched=fetched,
                address_hint=address_hint,
                source_url=source_url,
                latitude_hint=latitude_hint, longitude_hint=longitude_hint,
                lookup_errors=lookup_errors,
                lookup_status=lookup_status,
            )

        return {
            "status": "invalid_request",
            "message": "Provide either place_id or candidate_name.",
        }

    get_place_details = StructuredTool.from_function(
        func=_get_place_details_sync,
        coroutine=_get_place_details_async,
        name="get_place_details",
        description="Inspect verified details for a place_id OR resolve a web-discovered candidate_name against verified geographic places.",
        args_schema=GetPlaceDetailsArgs,
    )

    def _search_web_format(outcome: Any, max_results: int) -> dict[str, Any]:
        max_snippet = max(120, budget.max_tool_output_chars // max(1, max_results))
        serialized_hits = []
        for hit in outcome.hits:
            snippet_bounded, _ = truncate_text(hit.snippet, max_snippet)
            serialized_hits.append(
                {
                    "evidence_id": hit.evidence_id,
                    "title": hit.title,
                    "url": hit.url,
                    "canonical_url": hit.canonical_url,
                    "snippet": snippet_bounded,
                    "source_provider": hit.source_provider,
                    "retrieval_timestamp": hit.retrieval_timestamp,
                    "published_at": hit.published_at,
                    "also_returned_by": list(hit.also_returned_by),
                }
            )
        framed = frame_untrusted_payload(
            source_provider=",".join(outcome.providers_used) or "router",
            payload={
                "status": outcome.status,
                "mode": outcome.mode.value,
                "providers_used": list(outcome.providers_used),
                "deduplicated_from_cache": outcome.deduplicated_from_cache,
                "shared_original_urls": list(outcome.shared_original_urls),
                "result_count": len(serialized_hits),
                "results": serialized_hits,
                "errors": list(outcome.errors),
                "message": outcome.message,
            },
        )
        return cap_tool_output(framed, budget.max_tool_output_chars)

    def _record_successful_search(query, outcome):
        if outcome.status == "ok" and outcome.hits:
            import hashlib
            key = hashlib.sha256(" ".join(query.casefold().split()).encode()).hexdigest()
            workspace.commit_if_active(lifecycle, lambda: workspace.successful_web_queries.add(key))

    def _search_web_sync(
        query: str,
        mode: Literal["standard", "supplementary", "cross_check"] = "standard",
        max_results: int = 5,
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
        time_range: Literal["day", "week", "month", "year"] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("search_web")
        outcome = router.search_web(
            query=query,
            mode=SearchMode(mode),
            max_results=max_results,
            include_domains=include_domains or (),
            exclude_domains=exclude_domains or (),
            time_range=time_range,
            force_refresh=force_refresh,
        )
        _record_successful_search(query, outcome)
        return _search_web_format(outcome, max_results)

    async def _search_web_async(
        query: str,
        mode: Literal["standard", "supplementary", "cross_check"] = "standard",
        max_results: int = 5,
        include_domains: list[str] | None = None,
        exclude_domains: list[str] | None = None,
        time_range: Literal["day", "week", "month", "year"] | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("search_web")
        outcome = await router.asearch_web(
            query=query,
            mode=SearchMode(mode),
            max_results=max_results,
            include_domains=include_domains or (),
            exclude_domains=exclude_domains or (),
            time_range=time_range,
            force_refresh=force_refresh,
        )
        _record_successful_search(query, outcome)
        return _search_web_format(outcome, max_results)

    search_web = StructuredTool.from_function(
        func=_search_web_sync,
        coroutine=_search_web_async,
        name="search_web",
        description="Search the public web for travel facts, niche experiences, ticket prices, or policies using Adaptive Hybrid Search.",
        args_schema=SearchWebArgs,
    )

    def _read_web_page_format(outcome: Any, url: str) -> dict[str, Any]:
        if outcome.page is None:
            return cap_tool_output(
                frame_untrusted_payload(
                    source_provider=outcome.provider_used or "router",
                    original_url=url,
                    payload={
                        "status": outcome.status,
                        "errors": list(outcome.errors),
                        "message": outcome.message,
                    },
                ),
                budget.max_tool_output_chars,
            )
        return cap_tool_output(
            frame_untrusted_payload(
                source_provider=outcome.page.source_provider,
                original_url=outcome.page.url,
                payload={
                    "status": outcome.status,
                    "evidence_id": outcome.page.evidence_id,
                    "title": outcome.page.title,
                    "canonical_url": outcome.page.canonical_url,
                    "content_excerpt": outcome.page.content_excerpt,
                    "truncated": outcome.page.truncated,
                    "retrieval_timestamp": outcome.page.retrieval_timestamp,
                    "deduplicated_from_cache": outcome.deduplicated_from_cache,
                    "errors": list(outcome.errors),
                    "message": outcome.message,
                },
            ),
            budget.max_tool_output_chars,
        )

    def _read_web_page_sync(
        url: str,
        query: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("read_web_page")
        outcome = router.read_web_page(url=url, query=query, force_refresh=force_refresh)
        return _read_web_page_format(outcome, url)

    async def _read_web_page_async(
        url: str,
        query: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("read_web_page")
        outcome = await router.aread_web_page(url=url, query=query, force_refresh=force_refresh)
        return _read_web_page_format(outcome, url)

    read_web_page = StructuredTool.from_function(
        func=_read_web_page_sync,
        coroutine=_read_web_page_async,
        name="read_web_page",
        description="Fetch and extract bounded main text from a public http/https webpage on demand for verifying prices, hours, or policies.",
        args_schema=ReadWebPageArgs,
    )

    @tool("record_research_fact", args_schema=RecordResearchFactArgs)
    def record_research_fact(
        subject_place_id: str,
        fact_type: str,
        value: Any,
        source_evidence_id: str | None = None,
        supporting_excerpt: str = "",
        is_estimate: bool = False,
        applicable_date: str | None = None,
        applicable_days: str | None = None,
        audience: str | None = None,
        currency: str | None = None,
        unit: str | None = None,
        is_free: bool | None = None,
        subject_entity_name: str | None = None,
    ) -> dict[str, Any]:
        """Record a new public fact from research with its source ID and supporting excerpt. Reuse existing effective facts. Leave unsupported values unknown."""
        workspace.tool_call_names.append("record_research_fact")
        brief = _ensure_brief()

        if fact_type.strip().casefold() == "price":
            from .evidence import normalize_price_value
            try:
                value, metadata = normalize_price_value(
                    value, currency=currency, unit=unit, audience=audience,
                    applicable_date=applicable_date, applicable_days=applicable_days,
                    is_free=is_free,
                )
            except ValueError as exc:
                return {"status": "rejected", "error_code": str(exc).split(":", 1)[0],
                        "message": str(exc), "action": "Regenerate using the declared price schema."}
            currency, unit, audience = metadata["currency"], metadata["unit"], metadata["audience"]
            applicable_date, applicable_days, is_free = (
                metadata["applicable_date"], metadata["applicable_days"], metadata["is_free"]
            )

        if not workspace.evidence_store.is_place_eligible(subject_place_id):
            return {"status": "rejected", "invalidated_place_ids": [subject_place_id],
                    "error": "Resolve the conflicting identity before recording facts."}

        # P03: Detect duplicate registration of an ALREADY verified & applicable fact
        # (from structured Place Cache / Geoapify or existing EvidenceStore) without
        # ever letting differing or unsourced values bypass verification/conflict rules.
        existing_match = _find_existing_applicable_fact(
            workspace=workspace,
            brief=brief,
            subject_place_id=subject_place_id,
            fact_type=fact_type,
            submitted_value=value,
            submitted_currency=currency,
            applicable_date=applicable_date,
        )
        if existing_match is not None and not is_estimate:
            # If the caller is trying to cite a NEW web/page evidence_id (e.g., corroborating
            # a web-researched price), let EvidenceStore record the web-sourced fact normally.
            has_web_source = bool(
                source_evidence_id
                and source_evidence_id in getattr(workspace.evidence_store, "_raw_sources", {})
            )
            if not has_web_source:
                return {
                    "status": "already_available",
                    "already_available": True,
                    "subject_place_id": subject_place_id,
                    "fact_type": fact_type,
                    "value": existing_match["value"],
                    "verification_level": existing_match["verification_level"],
                    "existing_source_reference": existing_match["source_reference"],
                    "verification_note": (
                        "This fact is already verified and available in effective_facts "
                        f"({existing_match['source_reference']}). No duplicate record_research_fact "
                        "call is required; proceed using the existing structured fact."
                    ),
                }

        def _write_fact() -> tuple[Any, str]:
            verified_place = workspace.evidence_by_place_id.get(subject_place_id)
            if verified_place is not None and verified_place.provenance.verified:
                verified_names = tuple(
                    n for n in (verified_place.name, verified_place.local_name) if n
                )
                entity_ok = True
            else:
                verified_names = ()
                entity_ok = False

            fact_obj, note_str = workspace.evidence_store.record_candidate_fact(
                subject_place_id=subject_place_id,
                fact_type=fact_type,
                value=value,
                source_evidence_id=source_evidence_id,
                supporting_excerpt=supporting_excerpt,
                is_estimate=is_estimate,
                applicable_date=applicable_date,
                applicable_days=applicable_days,
                audience=audience,
                currency=currency,
                unit=unit,
                is_free=is_free,
                subject_entity_name=subject_entity_name,
                verified_entity_names=verified_names,
                entity_identity_verified=entity_ok,
            )
            workspace.last_validation = None
            workspace.group_analysis = None
            workspace.optimization_fingerprint = None
            return fact_obj, note_str

        committed, res = workspace.commit_if_active(lifecycle, _write_fact)
        if not committed or res is None:
            return {
                "status": "rejected",
                "error": "Run is closed or cancelled; research fact not committed.",
            }
        fact, note = res
        return {
            "evidence_id": fact.evidence_id,
            "subject_place_id": fact.subject_place_id,
            "fact_type": fact.fact_type,
            "value": fact.value,
            "status": fact.status.value,
            "verification_level": fact.verification_level.value,
            "verification_notes": list(fact.verification_notes),
            "source_provider": fact.source_provider,
            "original_source_url": fact.original_source_url,
            "retrieval_timestamp": fact.retrieval_timestamp,
            "verification_note": note,
        }

    def _get_route_format(outcome: Any) -> dict[str, Any]:
        if outcome.route is None:
            return {
                "status": outcome.status,
                "errors": list(outcome.errors),
                "message": outcome.message,
            }
        r = outcome.route
        committed, _ = workspace.commit_if_active(
            lifecycle,
            lambda: (workspace.route_evidence_by_id.__setitem__(r.route_evidence_id, r),
                     setattr(workspace, "last_validation", None),
                     setattr(workspace, "optimization_fingerprint", None)),
        )
        if not committed:
            return {
                "status": "rejected",
                "error": "Run is closed or cancelled; route evidence not committed.",
            }
        return {
            "status": outcome.status,
            "route_evidence_id": r.route_evidence_id,
            "direction_key": r.direction_key,
            "mode": r.mode.value,
            "route_distance_m": r.route_distance_m,
            "walking_distance_m": r.walking_distance_m,
            "walking_distance_complete": r.walking_distance_complete,
            "estimated_duration_sec": r.estimated_duration_sec,
            "estimated_duration_min": round(r.estimated_duration_sec / 60.0, 1),
            "provider": r.provider,
            "retrieval_timestamp": r.retrieval_timestamp,
            "deduplicated_from_cache": outcome.deduplicated_from_cache,
            "limitations": list(r.limitations),
            "message": outcome.message,
        }

    def _route_endpoint(place_id: str) -> PlaceEvidence | Any | None:
        if not workspace.evidence_store.is_place_eligible(place_id):
            return None
        place = workspace.evidence_by_place_id.get(place_id)
        if place is not None and place.provenance.verified:
            return place
        # Authorized Plan facts are read-only. Only coordinates marked verified
        # by the existing product source contract can seed a provider route.
        return next((c for c in _ensure_brief().protected_commitments
                     if c.item_id == place_id and c.price_source == "verified"
                     and c.latitude is not None and c.longitude is not None), None)

    def _get_route_sync(
        origin_place_id: str,
        destination_place_id: str,
        mode: Literal["walk", "drive", "approximated_transit", "bicycle"] = "walk",
        departure_time_iso: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("get_route")
        origin = _route_endpoint(origin_place_id)
        dest = _route_endpoint(destination_place_id)
        if origin is None or dest is None:
            return {
                "status": "invalid_request",
                "message": "Both origin_place_id and destination_place_id must be verified places in this workspace.",
            }
        if (
            origin.latitude is None
            or origin.longitude is None
            or dest.latitude is None
            or dest.longitude is None
        ):
            return {
                "status": "invalid_request",
                "message": "Origin or destination is missing verified coordinates.",
            }
        outcome = router.get_route(
            origin_place_id=origin_place_id,
            destination_place_id=destination_place_id,
            origin_lat=origin.latitude,
            origin_lon=origin.longitude,
            destination_lat=dest.latitude,
            destination_lon=dest.longitude,
            mode=TransportMode(mode),
            departure_time_iso=departure_time_iso,
            force_refresh=force_refresh,
        )
        return _get_route_format(outcome)

    async def _get_route_async(
        origin_place_id: str,
        destination_place_id: str,
        mode: Literal["walk", "drive", "approximated_transit", "bicycle"] = "walk",
        departure_time_iso: str | None = None,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        workspace.tool_call_names.append("get_route")
        origin = _route_endpoint(origin_place_id)
        dest = _route_endpoint(destination_place_id)
        if origin is None or dest is None:
            return {
                "status": "invalid_request",
                "message": "Both origin_place_id and destination_place_id must be verified places in this workspace.",
            }
        if (
            origin.latitude is None
            or origin.longitude is None
            or dest.latitude is None
            or dest.longitude is None
        ):
            return {
                "status": "invalid_request",
                "message": "Origin or destination is missing verified coordinates.",
            }
        outcome = await router.aget_route(
            origin_place_id=origin_place_id,
            destination_place_id=destination_place_id,
            origin_lat=origin.latitude,
            origin_lon=origin.longitude,
            destination_lat=dest.latitude,
            destination_lon=dest.longitude,
            mode=TransportMode(mode),
            departure_time_iso=departure_time_iso,
            force_refresh=force_refresh,
        )
        return _get_route_format(outcome)

    get_route = StructuredTool.from_function(
        func=_get_route_sync,
        coroutine=_get_route_async,
        name="get_route",
        description="Query directional route distance and estimated travel time between two verified places on demand.",
        args_schema=GetRouteArgs,
    )

    @tool("read_research_evidence", args_schema=ReadResearchEvidenceArgs)
    def read_research_evidence(
        subject_place_id: str | None = None,
        fact_type: str | None = None,
        evidence_id: str | None = None,
        source_provider: str | None = None,
        applicable_date: str | None = None,
        unresolved_only: bool = False,
        limit: int = 10,
        cursor: int = 0,
    ) -> dict[str, Any]:
        """Selectively retrieve stored facts, places, routes, conflicts, and evidence artifacts from this run's Research Workspace with pagination (zero extra provider cost)."""
        workspace.tool_call_names.append("read_research_evidence")
        recovery_key = evidence_id or (f"place:{subject_place_id}" if subject_place_id else None)
        prior_reads = 0
        if recovery_key:
            prior_reads = workspace.evidence_recovery_counts.get(recovery_key, 0)
            workspace.evidence_recovery_counts[recovery_key] = prior_reads + 1
            if prior_reads >= 1:
                workspace.repeated_evidence_recoveries += 1
        result = workspace.evidence_store.query(
            subject_place_id=subject_place_id,
            fact_type=fact_type,
            evidence_id=evidence_id,
            source_provider=source_provider,
            applicable_date=applicable_date,
            unresolved_only=unresolved_only,
            limit=limit,
            cursor=cursor,
        )
        # P04: Register genuinely recovered Workspace evidence IDs for bounded active protection
        if evidence_id:
            store = workspace.evidence_store
            valid_ev = (
                evidence_id in getattr(store, "_raw_sources", {})
                or evidence_id in store.facts_by_id
                or evidence_id in workspace.route_evidence_by_id
            )
            if valid_ev and evidence_id not in workspace.recently_recovered_evidence_ids:
                workspace.recently_recovered_evidence_ids.append(evidence_id)
        # P04: Compact repeated identical recovery to prevent thrashing while never refusing recovery
        if prior_reads >= 1 and evidence_id:
            if isinstance(result.get("web_hits"), list):
                for hit in result["web_hits"]:
                    if isinstance(hit, dict) and isinstance(hit.get("snippet"), str):
                        hit["snippet"], _ = truncate_text(hit["snippet"], 320)
            if isinstance(result.get("extracted_pages"), list):
                for page in result["extracted_pages"]:
                    if isinstance(page, dict) and isinstance(page.get("content_excerpt"), str):
                        page["content_excerpt"], _ = truncate_text(page["content_excerpt"], 320)
            result["already_recovered_in_run"] = True
            result["recovery_note"] = (
                f"Evidence '{evidence_id}' was already recovered in this run and is protected "
                "in the active working set. Use its facts to proceed to search_places, "
                "record_research_fact, or update_draft_itinerary rather than re-reading."
            )
        # FIX-04: Zero-cost recovery of stored Workspace places and routes by ID
        if subject_place_id and subject_place_id in workspace.evidence_by_place_id:
            stored_place = _serialize_workspace_place(
                workspace.evidence_by_place_id[subject_place_id], _ensure_brief()
            )
            if budget.max_tool_output_chars < 2000:
                stored_place = {
                    key: stored_place[key]
                    for key in (
                        "place_id", "name", "effective_facts", "research_gaps",
                        "optional_gaps", "irrelevant_gaps", "gap_priority",
                        "research_required", "fact_readiness", "date_assignment_status",
                        "effective_facts_date", "conflicting_facts",
                    ) if key in stored_place
                }
            result["stored_place"] = stored_place
        if evidence_id and evidence_id in workspace.route_evidence_by_id:
            r = workspace.route_evidence_by_id[evidence_id]
            result["stored_route"] = {
                "route_evidence_id": r.route_evidence_id,
                "direction_key": r.direction_key,
                "mode": r.mode.value,
                "route_distance_m": r.route_distance_m,
                "walking_distance_m": r.walking_distance_m,
                "walking_distance_complete": r.walking_distance_complete,
                "estimated_duration_sec": r.estimated_duration_sec,
                "provider": r.provider,
                "limitations": list(r.limitations),
            }
        elif subject_place_id:
            matching_routes = [
                {
                    "route_evidence_id": r.route_evidence_id,
                    "direction_key": r.direction_key,
                    "mode": r.mode.value,
                    "route_distance_m": r.route_distance_m,
                    "estimated_duration_sec": r.estimated_duration_sec,
                }
                for r in workspace.route_evidence_by_id.values()
                if r.origin_place_id == subject_place_id or r.destination_place_id == subject_place_id
            ]
            if matching_routes:
                result["stored_routes"] = matching_routes[:5]

        capped = cap_tool_output(result, budget.max_tool_output_chars)
        # FIX-04: Reconcile pagination cursor/has_more/next_cursor with actual
        # returned fact count so secondary payload capping NEVER skips items!
        if isinstance(capped.get("facts"), list) and "total_fact_count" in capped:
            returned_count = len(capped["facts"])
            total_facts = int(capped["total_fact_count"])
            capped["returned_fact_count"] = returned_count
            capped["has_more"] = (cursor + returned_count) < total_facts
            capped["next_cursor"] = (
                cursor + returned_count if capped["has_more"] else None
            )
        return capped

    @tool("update_draft_itinerary", args_schema=UpdateDraftArgs)
    def update_draft_itinerary(
        stops: list[CompactDraftStop] | None = None,
        days: list[dict[str, Any]] | list[DraftDayInput] | None = None,
        assumptions: list[str] | None = None,
        tradeoffs: list[str] | None = None,
    ) -> dict[str, Any]:
        """Build or update the candidate draft using verified place IDs and ordered stops. Include incoming route IDs when available. Leave missing facts unknown and validate afterward."""
        workspace.tool_call_names.append("update_draft_itinerary")
        if workspace.repair_active:
            return {"status": "rejected", "error": "Use repair_itinerary to change a draft during repair."}
        brief = _ensure_brief()

        if stops is not None:
            if days is not None:
                return {"status": "rejected", "error": "Provide stops or days, not both."}
            grouped: dict[int, DraftDayInput] = {}
            previous: CompactDraftStop | None = None
            for raw in stops:
                stop = raw if isinstance(raw, CompactDraftStop) else CompactDraftStop.model_validate(raw)
                if stop.day > len(brief.planned_dates) or (previous and stop.day < previous.day):
                    return {"status": "rejected", "error": "Stops must follow valid trip days in order."}
                same_day = previous is not None and previous.day == stop.day
                if not same_day and any(v is not None for v in (stop.route_evidence_id, stop.mode, stop.buffer_min)):
                    return {"status": "rejected", "error": "The first stop of a day cannot have an incoming route."}
                day = grouped.setdefault(stop.day, DraftDayInput(
                    day_index=stop.day, day_date=brief.planned_dates[stop.day - 1].isoformat()))
                day.activities.append(DraftActivityInput(place_id=stop.place_id,
                    start_hour=stop.start_hour, duration_min=stop.duration_min))
                if same_day and any(v is not None for v in (stop.route_evidence_id, stop.mode, stop.buffer_min)):
                    day.planned_legs.append(PlannedLegInput(origin_place_id=previous.place_id,
                        destination_place_id=stop.place_id, mode=stop.mode or "walk",
                        route_evidence_id=stop.route_evidence_id, buffer_min=stop.buffer_min))
                previous = stop
            days = list(grouped.values())

        parsed_days: list[DraftDay] = []
        unverified_ids: list[str] = []
        collected_costs = []
        effective_ev_ids: list[str] = []

        for raw_day in days or ():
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
                if (getattr(router, "draft_progression", None) is not None
                        and not workspace.evidence_store.is_place_eligible(act.place_id)):
                    return {"status": "rejected", "code": "INELIGIBLE_DRAFT_PLACE"}
                if workspace.candidate_decisions.get(act.place_id) == "discarded":
                    return {"status": "rejected", "error": "Draft includes a discarded candidate."}
                evidence = workspace.evidence_by_place_id.get(act.place_id)
                if evidence is None:
                    unverified_ids.append(act.place_id)
                    draft_activities.append(
                        DraftActivity(
                            place_id=act.place_id,
                            place_name=act.place_name or act.place_id,
                            start_hour=float(act.start_hour),
                            duration_min=act.duration_min,
                            is_meal=False,
                            rationale=safe_text(act.rationale),
                            price_per_person=None,
                            source="unverified",
                            unknown_fields=("unverified_place",),
                        )
                    )
                else:
                    duration_source = duration_uncertainty = None
                    if fixed_duration(evidence):
                        resolution = resolve_duration(evidence)
                        if resolution is None:
                            return {"status": "rejected", "code": "FIXED_DURATION_ESTIMATE_NOT_ALLOWED"}
                        if act.duration_min not in (None, resolution.minutes):
                            return {"status": "rejected", "code": "CONFLICTING_DURATION_ESTIMATE"}
                    if getattr(router, "draft_progression", None) is not None:
                        intent = next((i for d in (workspace.planning_skeleton.days
                                       if workspace.planning_skeleton else ())
                                       if d.day_date == parsed_date for i in d.activity_intents
                                       if i.place_id == act.place_id), None)
                        if evidence.duration_min is not None:
                            if act.duration_min not in (None, evidence.duration_min):
                                return {"status": "rejected", "code": "CONFLICTING_DURATION_ESTIMATE"}
                        elif fixed_duration(evidence):
                            return {"status": "rejected", "code": "FIXED_DURATION_ESTIMATE_NOT_ALLOWED"}
                        else:
                            resolution = resolve_duration(evidence, intent,
                                allow_category=workspace.discovery_shortlist_ids is not None)
                            if resolution is None:
                                return {"status": "rejected", "code": "DURATION_SUPPORT_REQUIRED"}
                            if act.duration_min not in (None, resolution.minutes):
                                return {"status": "rejected", "code": "CONFLICTING_DURATION_ESTIMATE"}
                            act = act.model_copy(update={"duration_min": resolution.minutes})
                            duration_source, duration_uncertainty = resolution.source, resolution.uncertainty
                    # B01: Use Effective Fact Resolver so Draft cost matches Validator!
                    eff = resolve_effective_activity_facts(
                        place=evidence,
                        day_date=parsed_date,
                        trip_currency=brief.currency,
                        participant_count=max(1, brief.participant_count),
                        evidence_store=workspace.evidence_store,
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
                            duration_source=duration_source,
                            duration_uncertainty=duration_uncertainty,
                            is_meal=evidence.is_meal_venue,
                            rationale=safe_text(act.rationale),
                            price_per_person=resolved_price,
                            source=evidence.provenance.source.value,
                            unknown_fields=eff.missing_fields,
                        )
                    )

            planned_legs = tuple(
                PlannedLeg(
                    origin_place_id=leg.origin_place_id,
                    destination_place_id=leg.destination_place_id,
                    mode=TransportMode(leg.mode),
                    route_evidence_id=leg.route_evidence_id,
                    buffer_min=leg.buffer_min,
                )
                for leg in day_obj.planned_legs
            )

            parsed_days.append(
                DraftDay(
                    day_index=day_obj.day_index,
                    day_date=parsed_date,
                    theme=safe_text(day_obj.theme),
                    activities=tuple(draft_activities),
                    planned_legs=planned_legs,
                )
            )

        raw_draft = DraftItinerary(
            destination=brief.destination,
            currency=brief.currency,
            days=tuple(parsed_days),
            estimated_known_cost_per_person=None,
            has_unknown_prices=True,
            assumptions=tuple(safe_text(s) for s in assumptions or ()),
            tradeoffs=tuple(safe_text(s) for s in tradeoffs or ()),
            optimization_source_fingerprint=(workspace.draft_itinerary.optimization_source_fingerprint
                                              if workspace.draft_itinerary else None),
            optimization_required_validation=bool(workspace.draft_itinerary and
                                                   workspace.draft_itinerary.optimization_required_validation),
        )
        def invalidated_draft_ids():
            return sorted({a.place_id for d in raw_draft.days for a in d.activities
                           if not workspace.evidence_store.is_place_eligible(a.place_id)}
                          | {pid for d in raw_draft.days for leg in d.planned_legs
                             for pid in (leg.origin_place_id, leg.destination_place_id)
                             if not workspace.evidence_store.is_place_eligible(pid)})

        invalidated_ids = invalidated_draft_ids()
        if invalidated_ids:
            return {"status": "rejected", "invalidated_place_ids": invalidated_ids,
                    "error": "Resolve conflicting identities or replace these stops and routes before updating."}
        # FIX-01 + FIX-03: Atomic state-commit fence for draft update
        created = False
        def _commit_draft() -> DraftItinerary | None:
            nonlocal created
            if workspace.repair_active or invalidated_draft_ids():
                return None
            proj = reproject_draft_with_effective_facts(
                draft=raw_draft,
                brief=brief,
                verified_places=workspace.evidence_by_place_id,
                evidence_store=workspace.evidence_store,
            )
            created = workspace.draft_itinerary is None
            workspace.draft_itinerary = proj
            if workspace.first_draft_turn is None:
                workspace.first_draft_turn = lifecycle.model_usage.main_model_attempts if lifecycle else 0
            workspace.last_progress_turn = lifecycle.model_usage.main_model_attempts if lifecycle else 0
            workspace.last_validation = None
            workspace.group_analysis = None
            workspace.optimization_fingerprint = None
            workspace.planning_events.append("draft_updated")
            # Draft membership is the provisional selection. Explicit Skeleton
            # decisions stay separate, so replacing a Draft releases its old places.
            return proj

        committed, projected = workspace.commit_if_active(lifecycle, _commit_draft)
        if not committed or projected is None:
            return {
                "status": "rejected",
                "invalidated_place_ids": invalidated_draft_ids(),
                "error": "Run closed or planning identity changed; draft update ignored.",
            }

        return {
            "status": "draft_updated",
            "draft_created": created,
            "day_count": len(projected.days),
            "activity_count": sum(len(d.activities) for d in projected.days),
            "cost_lower_bound": projected.cost_lower_bound,
            "cost_upper_bound": projected.cost_upper_bound,
            "has_unknown_prices": projected.has_unknown_prices,
            "unverified_place_ids": unverified_ids,
            "price_disclosures": [
                {
                    "place_id": activity.place_id,
                    "kind": activity.cost_kind.value,
                    "lower_bound": activity.cost_lower_bound,
                    "upper_bound": activity.cost_upper_bound,
                    "upper_bound_reliable": activity.cost_upper_reliable,
                }
                for day in projected.days for activity in day.activities
            ][:30],
            "validation_status": "pending",
        }

    def _optimization_problem_unlocked() -> OptimizationProblem:
        return OptimizationProblem(
            brief=_ensure_brief(), places=copy.deepcopy(workspace.evidence_by_place_id),
            routes=copy.deepcopy(workspace.route_evidence_by_id),
            skeleton=copy.deepcopy(workspace.planning_skeleton),
            decisions=dict(workspace.candidate_decisions),
            evidence_store=copy.deepcopy(workspace.evidence_store),
        )

    def _optimization_problem() -> OptimizationProblem:
        with workspace._commit_lock:
            return _optimization_problem_unlocked()

    def _record_optimization(result: Any, problem: OptimizationProblem) -> dict[str, Any]:
        from .group_alternatives import _brief_state
        active, _ = workspace.commit_if_active(lifecycle, lambda: None)
        if not active:
            return {"status": "rejected", "error": "Run is closed or cancelled."}
        try:
            current = (lifecycle.run_sync_db_blocking(
                lambda: trip_reader.read_trip_brief(trip_id=workspace.trip_id,
                                                    actor_membership_id=workspace.actor_membership_id)
            ) if lifecycle else trip_reader.read_trip_brief(
                trip_id=workspace.trip_id, actor_membership_id=workspace.actor_membership_id))
        except Exception:
            with workspace._commit_lock:
                workspace.group_analysis = None
                workspace.last_validation = None
            return {"status": "stale", "error": "Current authorization could not be verified."}
        stale = False
        created = False
        def _commit_optimized() -> None:
            nonlocal stale, created
            if (workspace.repair_active or current is None or _brief_state(current) != _brief_state(problem.brief)
                    or problem.fingerprint != _optimization_problem_unlocked().fingerprint):
                workspace.group_analysis = None
                workspace.last_validation = None
                stale = True
                return
            if result.draft is not None:
                created = workspace.draft_itinerary is None
                workspace.draft_itinerary = result.draft
                workspace.last_validation = None
                workspace.group_analysis = None
                workspace.optimization_fingerprint = result.source_fingerprint
                workspace.planning_events.append("draft_optimized")
                if workspace.first_draft_turn is None:
                    workspace.first_draft_turn = lifecycle.model_usage.main_model_attempts if lifecycle else 0
                workspace.last_progress_turn = lifecycle.model_usage.main_model_attempts if lifecycle else 0
        committed, _ = workspace.commit_if_active(lifecycle, _commit_optimized)
        if not committed:
            return {"status": "rejected", "error": "Run is closed or cancelled."}
        if stale:
            return {"status": "stale", "error": "Planning inputs changed during optimization; retry with current state."}
        return {
            "status": result.status.value,
            "method": result.method,
            "draft_updated": result.draft is not None,
            "draft_created": created,
            "provisional_reasons": list(result.provisional_reasons)[:20],
            "blockers": list(result.blockers),
            "route_verification_needed": [list(pair) for pair in result.route_verification_needed],
            "candidate_count": result.candidate_count,
            "route_edges_considered": result.route_edges_considered,
            "elapsed_ms": result.elapsed_ms,
            "time_granularity_min": result.time_granularity_min,
            "note": "Candidate only. INFEASIBLE applies to the current candidate pool, not the destination. Research missing facts and routes, then run independent validation.",
        }

    def _optimize_sync(use_solver: bool | None = None, max_solver_seconds: float = 2.0) -> dict[str, Any]:
        workspace.tool_call_names.append("optimize_itinerary")
        problem = _optimization_problem()
        remaining = lifecycle.clock.remaining_seconds() if lifecycle else None
        seconds = min(max_solver_seconds, max(0.0, remaining - 0.2)) if remaining is not None else max_solver_seconds
        cancel = lifecycle
        result = optimize_itinerary(problem, use_solver=use_solver, deadline_seconds=seconds, cancel_event=cancel)
        return _record_optimization(result, problem)

    async def _optimize_async(use_solver: bool | None = None, max_solver_seconds: float = 2.0) -> dict[str, Any]:
        workspace.tool_call_names.append("optimize_itinerary")
        problem = _optimization_problem()
        remaining = lifecycle.clock.remaining_seconds() if lifecycle else None
        seconds = min(max_solver_seconds, max(0.0, remaining - 0.2)) if remaining is not None else max_solver_seconds
        cancel = threading.Event()
        task = asyncio.create_task(asyncio.to_thread(
            optimize_itinerary, problem, use_solver=use_solver,
            deadline_seconds=seconds, cancel_event=cancel,
        ))
        try:
            result = await asyncio.shield(task)
        except asyncio.CancelledError:
            cancel.set()
            try:
                await asyncio.shield(task)
            except Exception:
                pass
            raise
        return _record_optimization(result, problem)

    optimize_itinerary_tool = StructuredTool.from_function(
        func=_optimize_sync, coroutine=_optimize_async,
        name="optimize_itinerary",
        description="Build and install a provisional cross-day candidate from current Skeleton, places, facts, protected anchors and sparse routes. Independent validation remains required.",
        args_schema=OptimizeItineraryArgs,
    )

    @tool("repair_itinerary")
    @measured_execution("repair")
    def repair_itinerary(scope: int | None = None, use_solver: bool | None = None,
                         allow_partial: bool = True, improve: bool = False) -> dict[str, Any]:
        """Propose and independently review a bounded repair. Scope 1 is activity, 2 day,
        3 cross-day and 4 global. Omit scope to use the diagnosed minimum."""
        import time
        from dataclasses import replace
        from . import repair
        from .group_alternatives import _brief_state
        from .group_intelligence import analyze_draft

        workspace.tool_call_names.append("repair_itinerary")
        if scope is not None and scope not in (1, 2, 3, 4):
            return {"status": "rejected", "action": "review_scope"}
        remaining = lifecycle.clock.remaining_seconds() if lifecycle else None
        if remaining is not None and remaining < 0.75:
            return {"status": "incomplete", "action": "finalize"}
        deadline = time.monotonic() + min(2.0, max(0.0, remaining - 0.5) if remaining is not None else 2.0)
        def refresh():
            read = lambda: trip_reader.read_trip_brief(
                trip_id=workspace.trip_id, actor_membership_id=workspace.actor_membership_id)
            return lifecycle.run_sync_db_blocking(read) if lifecycle else read()
        try:
            current = refresh()
        except Exception:
            current = None
        with workspace._commit_lock:
            problem = _optimization_problem_unlocked()
            original = copy.deepcopy(workspace.draft_itinerary)
        if current is None or _brief_state(current) != _brief_state(problem.brief):
            with workspace._commit_lock:
                workspace.last_validation = None
                workspace.group_analysis = None
            return {"status": "stale", "action": "reauthorize"}
        if original is None:
            return {"status": "planning", "action": "plan"}
        if repair.duplicate_places(original):
            return {"status": "unsupported", "action": "review_repeated_places"}
        # Re-evaluate the old schedule against the same current facts as the proposal.
        # This copy is diagnostic only and is never installed as a validated draft.
        baseline = (replace(original, optimization_source_fingerprint=problem.fingerprint)
                    if original.optimization_source_fingerprint is not None else original)
        report = repair.report_for(problem, baseline, current)
        diagnoses = repair.diagnose(report, problem=problem, draft=baseline)
        bounded = repair.bounds_for(baseline, diagnoses, scope)
        if report.is_valid and improve and scope in (None, 4):
            from .optimization import RepairBounds
            from . import group_intelligence as group
            ids = [r[0] for r in repair.rows(baseline)]
            coverage = group.coverage(problem.brief, problem.places, ids, tuple(problem.places))
            analysis = group.analyze_draft(problem, baseline, report)
            flexible = any(x["aligned"] < x["evaluated"] for x in analysis["flexible_alignment"])
            budget = analysis["budget_deviation"]
            if (coverage.available_unserved or analysis["pace_cost"] or flexible
                    or (budget["status"] == "known" and budget["lower"] > 0)):
                bounded = (4, RepairBounds((), tuple(range(1, len(baseline.days)+1)), repair.rows(baseline)))
        if bounded is None:
            return {"status": "preserved" if report.is_valid else "incomplete",
                    "guidance": repair.projection(diagnoses)}
        chosen_scope, bounds = bounded
        state_key = repair.digest((problem.fingerprint, repair.rows(original)))
        attempt_key = repair.digest((state_key, chosen_scope))
        def reserve():
            if (workspace.draft_itinerary != original or
                    _optimization_problem_unlocked().fingerprint != problem.fingerprint):
                return "stale"
            history = workspace.repair_history
            if len(history) >= 4 or any(h.get("attempt") == attempt_key for h in history):
                return "limit"
            minimum = 4 if report.is_valid else repair.bounds_for(baseline, diagnoses)[0]
            if chosen_scope > minimum and not any(
                h.get("state") == state_key and h.get("scope", 4) < chosen_scope
                and h.get("status") in ("rejected", "no_candidate") for h in history
            ):
                return "scope"
            workspace.repair_active = True
            history.append({"attempt": attempt_key, "state": state_key, "origin": state_key, "scope": chosen_scope,
                            "status": "running"})
            return "reserved"
        active, reserved = workspace.commit_if_active(lifecycle, reserve)
        if not active or reserved != "reserved":
            return {"status": reserved or "cancelled", "action": "review_or_finalize"}
        try:
            result = optimize_itinerary(replace(problem, repair_bounds=bounds), use_solver=use_solver,
                                        deadline_seconds=max(0.0, deadline - time.monotonic()),
                                        cancel_event=lifecycle)
            candidate = (replace(result.draft, optimization_source_fingerprint=problem.fingerprint)
                         if result.draft else None)
            if candidate is None:
                def no_candidate():
                    if (workspace.draft_itinerary != original or
                            _optimization_problem_unlocked().fingerprint != problem.fingerprint):
                        return "stale"
                    workspace.last_validation = None
                    workspace.group_analysis = None
                    for h in workspace.repair_history:
                        if h.get("attempt") == attempt_key:
                            h["status"] = "no_candidate"
                    return "no_candidate"
                active, outcome = workspace.commit_if_active(lifecycle, no_candidate)
                return {"status": outcome if active else "cancelled", "scope": chosen_scope,
                        "action": "research_or_review_scope"}
            status, old, new, diff, regression = repair.assess(
                problem, baseline, candidate, bounds, current, allow_partial=allow_partial,
                allow_improvement=improve)
            comparison = repair.group_comparison(problem, baseline, candidate)
            candidate_analysis = None
            original_validation = None
            if status in ("accepted", "partial"):
                candidate_analysis = analyze_draft(problem, candidate, new)
                candidate_analysis["repair_comparison"] = comparison
            else:
                original_validation = repair.report_for(problem, original, current)
            candidate_key = repair.digest((problem.fingerprint, repair.rows(candidate)))
            try:
                latest = refresh()
            except Exception:
                latest = None
            def commit():
                if (time.monotonic() >= deadline or latest is None
                        or _brief_state(latest) != _brief_state(problem.brief)
                        or workspace.draft_itinerary != original
                        or _optimization_problem_unlocked().fingerprint != problem.fingerprint):
                    if workspace.draft_itinerary == original:
                        workspace.last_validation = None
                        workspace.group_analysis = None
                    return "stale"
                h = next(h for h in workspace.repair_history if h.get("attempt") == attempt_key)
                if any(candidate_key in (x.get("candidate"), x.get("origin")) for x in workspace.repair_history):
                    h["status"] = "rejected"
                    return "rejected"
                h.update(status=status, candidate=candidate_key)
                if status in ("accepted", "partial"):
                    workspace.draft_itinerary = candidate
                    workspace.last_validation = new
                    workspace.group_analysis = candidate_analysis
                    workspace.optimization_fingerprint = problem.fingerprint
                    workspace.planning_events.append("repair_" + status)
                else:
                    workspace.last_validation = original_validation
                    workspace.group_analysis = None
                return status
            active, outcome = workspace.commit_if_active(lifecycle, commit)
            return {"status": outcome if active else "cancelled", "scope": chosen_scope,
                    "changed_days": len(diff.changed_days), "preserved": len(diff.preserved),
                    "remaining_validation": "valid" if outcome == "accepted" else "required"}
        except Exception:
            # Candidate generation and analysis are isolated from workspace writes.
            return {"status": "failed", "action": "review_or_finalize"}
        finally:
            # Lifecycle cancellation can close the commit fence. Release only
            # the attempt metadata under the workspace lock in every case.
            with workspace._commit_lock:
                for h in workspace.repair_history:
                    if h.get("attempt") == attempt_key and h.get("status") == "running":
                        h["status"] = "interrupted"

    @tool("get_key_alternatives")
    def get_key_alternatives() -> dict[str, Any]:
        """Review up to two useful replacements against the whole current Draft."""
        from .group_alternatives import key_alternatives
        import time

        problem = _optimization_problem()
        with workspace._commit_lock:
            primary = copy.deepcopy(workspace.draft_itinerary)
        current = (lifecycle.run_sync_db_blocking(
            lambda: trip_reader.read_trip_brief(trip_id=workspace.trip_id,
                                                actor_membership_id=workspace.actor_membership_id)
        ) if lifecycle else trip_reader.read_trip_brief(
            trip_id=workspace.trip_id, actor_membership_id=workspace.actor_membership_id))
        remaining = lifecycle.clock.remaining_seconds() if lifecycle else 1.0
        alternatives = key_alternatives(problem, primary, current_brief=current,
                                         deadline_at=time.monotonic() + min(1.0, max(0, remaining - 0.2)))
        with workspace._commit_lock:
            if (problem.fingerprint != _optimization_problem_unlocked().fingerprint
                    or primary != workspace.draft_itinerary):
                return {"status": "stale", "alternatives": []}
        def impacts(alternative):
            notes = []
            if alternative.cost_change is not None and alternative.cost_change < 0:
                notes.append("Lower verified activity cost.")
            if alternative.travel_minutes_change is not None and alternative.travel_minutes_change < 0:
                notes.append("Less verified travel time.")
            return notes or ["Changes the experience mix. Review the full schedule."]
        return {"status": "review_only", "alternatives": [
            {"replaced_place_id": a.replaced_place_id, "replacement_place_id": a.replacement_place_id,
             "day": a.day.isoformat(), "validation": "validated" if a.validated else "provisional",
             "start_hour": next(x.start_hour for d in a.draft.days for x in d.activities
                                if x.place_id == a.replacement_place_id),
             "duration_min": next(x.duration_min for d in a.draft.days for x in d.activities
                                  if x.place_id == a.replacement_place_id),
             "cost_change": a.cost_change, "travel_minutes_change": a.travel_minutes_change,
             "impact": impacts(a),
             "assumptions": "Cost and travel changes are unknown when supporting evidence is incomplete."}
            for a in alternatives]}

    @tool("validate_draft_itinerary")
    def validate_draft_itinerary_tool(finish_if_valid: bool = False) -> dict[str, Any]:
        """Run the independent deterministic validator on the current Draft Itinerary and return errors and warnings."""
        workspace.tool_call_names.append("validate_draft_itinerary")
        brief = _ensure_brief()
        enforce_fresh = True
        try:
            latest_brief = lifecycle.run_sync_db_blocking(
                lambda: trip_reader.read_trip_brief(
                    trip_id=workspace.trip_id, actor_membership_id=workspace.actor_membership_id,
                )
            ) if lifecycle is not None and enforce_fresh else (
                trip_reader.read_trip_brief(
                    trip_id=workspace.trip_id, actor_membership_id=workspace.actor_membership_id,
                ) if enforce_fresh else None
            )
        except Exception:
            latest_brief = None

        with workspace._commit_lock:
            validation_brief = copy.deepcopy(brief)
            validation_draft = copy.deepcopy(workspace.draft_itinerary)
            validation_places = copy.deepcopy(workspace.evidence_by_place_id)
            validation_routes = copy.deepcopy(workspace.route_evidence_by_id)
            validation_facts = copy.deepcopy(workspace.evidence_store)
            validation_skeleton = copy.deepcopy(workspace.planning_skeleton)
            validation_decisions = dict(workspace.candidate_decisions)
            validation_problem = OptimizationProblem(
                brief=validation_brief, places=validation_places, routes=validation_routes,
                skeleton=validation_skeleton, decisions=validation_decisions,
                evidence_store=validation_facts,
            )
        stale_during_validation = False

        def _validate_and_store() -> ValidationReport:
            nonlocal stale_during_validation
            if _optimization_problem_unlocked().fingerprint != validation_problem.fingerprint or \
                    workspace.draft_itinerary != validation_draft:
                stale_during_validation = True
                return None
            rep = validate_draft_itinerary(
                brief=validation_brief,
                draft=validation_draft,
                verified_places=validation_places,
                evidence_store=validation_facts,
                route_evidence_by_id=validation_routes,
                planning_skeleton=validation_skeleton,
                candidate_decisions=validation_decisions,
                current_optimization_fingerprint=validation_problem.fingerprint,
                current_brief=latest_brief,
                require_current_brief=enforce_fresh,
            )
            workspace.last_validation = rep
            if validation_draft is not None and not any(
                f.code in {"STALE_AUTHORIZED_TRIP_FACTS", "STALE_OPTIMIZATION_RESULT"} for f in rep.errors
            ):
                from .group_intelligence import analyze_draft
                workspace.group_analysis = analyze_draft(validation_problem, validation_draft, rep)
            else:
                workspace.group_analysis = None
            workspace.planning_events.append("validation_attempted")
            if finish_if_valid:
                _mark_completion_ready(rep)
            return rep

        committed, report = workspace.commit_if_active(lifecycle, _validate_and_store)
        if not committed or report is None:
            return {
                "status": "rejected",
                "error": "Planning state changed during validation; retry against current state." if stale_during_validation
                         else "Run is closed or cancelled; validation not committed.",
            }
        from .completion import evaluate_requirements
        from .contracts import ConstraintEvaluationStatus
        response = _serialize_validation(report)
        response["outstanding_required_tasks"] = [c.code for c in evaluate_requirements(
            workspace.completion_requirements or (), workspace)
            if c.status is not ConstraintEvaluationStatus.SATISFIED][:6]
        if any(f.code == "UNFILLED_PLANNING_NEEDS" for f in report.errors):
            response["planning_state_review"] = {
                "model_note_count": (len(workspace.planning_skeleton.outstanding_blockers)
                    + sum(len(d.unfilled_slots) for d in workspace.planning_skeleton.days)),
                "next_action": ("resolve_required_tasks" if response["outstanding_required_tasks"]
                                else "update_planning_skeleton_with_reconcile_model_notes"),
                "instruction": "Review model notes against the draft. Reconciliation checks required goals and all draft constraints, then requires revalidation.",
            }
        return cap_tool_output(response, budget.max_tool_output_chars)

    @tool("submit_planner_outcome", args_schema=SubmitOutcomeArgs)
    def submit_planner_outcome(
        status: Literal["completed", "needs_clarification", "infeasible", "incomplete"],
        summary: str,
        clarifying_questions: list[str] | None = None,
        blockers: list[str] | None = None,
        assumptions: list[str] | None = None,
        tradeoffs: list[str] | None = None,
    ) -> dict[str, Any]:
        """Record the agent's proposed final outcome. Final 'completed' and 'infeasible' are gated by independent harness verification."""
        workspace.tool_call_names.append("submit_planner_outcome")
        outcome_status = PlannerOutcomeStatus(status)
        # A terminal attempt is not publication. Offer the existing bounded
        # semantic recovery only when there is an actionable readiness gap.
        progression = getattr(router, "draft_progression", None)
        readiness_hook = getattr(progression, "premature_outcome_status", None)
        readiness = (readiness_hook()
                     if callable(readiness_hook)
                     and outcome_status in {PlannerOutcomeStatus.COMPLETED, PlannerOutcomeStatus.INCOMPLETE}
                     else None)
        if readiness is not None and readiness["next_action"] != "report_unresolved":
            return {"recorded": False, "reason_code": "DRAFT_NOT_READY", "draft_status": readiness}
        proposed = ProposedOutcome(
            status=outcome_status,
            summary=safe_text(summary.strip()),
            clarifying_questions=tuple(safe_text(s) for s in clarifying_questions or ()),
            blockers=tuple(safe_text(s) for s in blockers or ()),
            assumptions=tuple(safe_text(s) for s in assumptions or ()),
            tradeoffs=tuple(safe_text(s) for s in tradeoffs or ()),
        )
        def record_proposal():
            workspace.completion_binding = None
            workspace.proposed_outcome = proposed
        committed, _ = workspace.commit_if_active(lifecycle, record_proposal)
        if not committed:
            return {
                "recorded": False,
                "error": "Run is closed or cancelled; outcome submission ignored.",
            }
        return {
            "recorded": True,
            "proposed_status": outcome_status.value,
            **({"draft_status": readiness} if readiness is not None else {}),
            "note": (
                "Final independent validation will run after your final response."
                if outcome_status is PlannerOutcomeStatus.COMPLETED
                else "Non-completed outcome recorded."
            ),
        }

    raw_tools: list[BaseTool] = [
        get_trip_planning_brief,
        update_planning_skeleton,
        search_places,
        get_place_details,
        get_route,
        search_web,
        read_web_page,
        record_research_fact,
        read_research_evidence,
        update_draft_itinerary,
        optimize_itinerary_tool,
        repair_itinerary,
        get_key_alternatives,
        validate_draft_itinerary_tool,
        submit_planner_outcome,
    ]
    reliability = getattr(router, "reliability", None)
    if reliability is not None:
        def wrap_research(t):
            if t.name not in {"search_places", "get_place_details", "search_web", "read_web_page"}:
                return t
            def begin(args):
                key, rejection = reliability.begin(t.name, args)
                if rejection:
                    workspace.tool_call_names.append(t.name)
                return key, rejection
            def sync(**kwargs):
                key, rejection = begin(kwargs)
                if rejection:
                    return rejection
                before = reliability.remaining()
                cache_before = router.usage.cache_hits
                result = None
                try:
                    result = t.func(**kwargs)
                    return reliability.annotate(result)
                finally:
                    reliability.finish(t.name, key, before, result, cache_before)
            async def async_call(**kwargs):
                key, rejection = begin(kwargs)
                if rejection:
                    return rejection
                before = reliability.remaining()
                cache_before = router.usage.cache_hits
                result = None
                try:
                    result = await t.coroutine(**kwargs)
                    return reliability.annotate(result)
                finally:
                    reliability.finish(t.name, key, before, result, cache_before)
            descriptions = {
                "search_places": "Discover optional places by public category or query. Resolve explicit named entities with get_place_details. Reuse verified places.",
                "get_place_details": "Resolve an explicitly public named entity or inspect an already verified place_id. Do not repeat blocked lookups.",
                "search_web": "Search public facts with authorized public queries. Use a different supported query after rejection.",
                "read_web_page": "Read a public search result for missing evidence. Avoid repeating blocked requests.",
            }
            return StructuredTool.from_function(func=sync, coroutine=async_call, name=t.name,
                description=descriptions[t.name], args_schema=t.args_schema)
        raw_tools = [wrap_research(t) for t in raw_tools]
    progression = getattr(router, "draft_progression", None)
    if progression is not None:
        def wrap_progression(t):
            def before(kwargs):
                if t.name in {"search_places", "search_web", "read_web_page", "get_place_details",
                              "submit_planner_outcome"}:
                    progression.check()
                if (getattr(progression, "evidence_research", False)
                        and len(workspace.tool_call_names) >= progression.budget.max_tool_calls):
                    progression.event("tool_budget_blocked", request_kind=t.name)
                    return {"status": "budget_exceeded", "reason_code": "TOOL_BUDGET_EXHAUSTED"}
                if getattr(progression, "evidence_research", False):
                    blocked = progression.model_request(t.name, kwargs)
                    if blocked:
                        workspace.tool_call_names.append(t.name)
                        return blocked
            def feedback(result, prev_event_count):
                note = getattr(progression, "feedback", None)
                if note and isinstance(result, dict):
                    result = dict(result, planning_feedback=note)
                    progression.feedback = None
                    progression._semantic_feedback_delivered = True
                if (isinstance(result, dict)
                      and t.name == "update_planning_skeleton"
                      and result.get("status") == "skeleton_updated"
                      and workspace.discovery_shortlist_ids is not None):
                    new_events = getattr(progression, "events", ())[prev_event_count:]
                    result = dict(result, draft_status=progression.draft_status(new_events))
                return result
            def observe_intents(result):
                if (t.name != "update_planning_skeleton" or not isinstance(result, dict)
                        or result.get("status") != "skeleton_updated" or not workspace.semantic_planning_enabled):
                    return
                skeleton = workspace.planning_skeleton
                intents = [i for d in skeleton.days for i in d.activity_intents] if skeleton else []
                progression.event("semantic_intent_updated", intents=len(intents),
                    estimates=sum(i.estimated_duration_min is not None for i in intents),
                    uncertain=sum(i.uncertainty in {"low", "medium", "high"} for i in intents))
                if getattr(progression, "_readiness_response_pending", False):
                    progression.event("readiness_repair_response",
                        estimates=sum(i.estimated_duration_min is not None for i in intents))
                    progression._readiness_response_pending = False
                if getattr(progression, "_semantic_feedback_delivered", False):
                    progression.event("semantic_repair_response")
                    progression._semantic_feedback_delivered = False
            def after(result):
                if (t.name == "update_planning_skeleton" and isinstance(result, dict)
                        and result.get("status") == "skeleton_updated"
                        and hasattr(progression, "process_accepted_skeleton")):
                    progression.process_accepted_skeleton()
                elif t.name != "submit_planner_outcome":
                    progression.check()
            def sync(**kwargs):
                blocked = before(kwargs)
                if blocked:
                    return blocked
                prev_event_count = len(getattr(progression, "events", ()))
                result = t.invoke(kwargs)
                observe_intents(result)
                after(result)
                return feedback(result, prev_event_count)
            async def async_call(**kwargs):
                blocked = await asyncio.to_thread(before, kwargs)
                if blocked:
                    return blocked
                prev_event_count = len(getattr(progression, "events", ()))
                result = await t.ainvoke(kwargs)
                observe_intents(result)
                await asyncio.to_thread(after, result)
                return feedback(result, prev_event_count)
            return StructuredTool.from_function(func=sync, coroutine=async_call, name=t.name,
                description=t.description, args_schema=t.args_schema)
        raw_tools = [wrap_progression(t) for t in raw_tools]
    if observer is None:
        return raw_tools

    def _wrap_observed(t: BaseTool) -> BaseTool:
        orig_func = getattr(t, "func", None)
        orig_coro = getattr(t, "coroutine", None)
        t_name = t.name

        def _emit_domain_event(res: Any) -> None:
            if not isinstance(res, dict):
                return
            if t_name == "validate_draft_itinerary":
                observer.record("validation_completed", {"is_valid": res.get("is_valid"), "error_count": len(res.get("errors") or [])})
                observer.record_validation_snapshot(res)
            elif t_name == "update_planning_skeleton" and res.get("status") == "skeleton_updated" and res.get("next_action") in {
                "finalize", "revalidate_draft_or_reoptimize"
            }:
                observer.record("model_notes_reconciled", {"completion_ready": res.get("next_action") == "finalize"})
                observer.record("validation_completed", {"is_valid": True, "error_count": 0})
            elif t_name == "update_draft_itinerary":
                observer.record("draft_updated", {"status": res.get("status"), "activity_count": res.get("activity_count"),
                                                  "created": res.get("draft_created")})
            elif t_name == "optimize_itinerary" and res.get("draft_updated"):
                observer.record("draft_updated", {"status": "draft_updated", "activity_count": None,
                                                  "created": res.get("draft_created")})
            elif t_name == "record_research_fact":
                observer.record("fact_recorded", {"evidence_id": res.get("evidence_id"), "status": res.get("status"), "verification_level": res.get("verification_level")})
            elif t_name == "get_route":
                observer.record("route_recorded", {"status": res.get("status"), "route_evidence_id": res.get("route_evidence_id"), "mode": res.get("mode")})

        def _sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            import time
            started = time.perf_counter()
            observer.record("tool_call_requested", {"tool_name": t_name, "args": kwargs})
            try:
                res = orig_func(*args, **kwargs)
            except BaseException as exc:
                observer.record("tool_call_error", {"tool_name": t_name, "error_type": type(exc).__name__,
                    "latency_ms": int((time.perf_counter() - started) * 1000)})
                raise
            observer.record("tool_call_finished", {"tool_name": t_name, "result": res,
                "latency_ms": int((time.perf_counter() - started) * 1000)})
            _emit_domain_event(res)
            return res

        async def _async_wrapper(*args: Any, **kwargs: Any) -> Any:
            import time
            started = time.perf_counter()
            observer.record("tool_call_requested", {"tool_name": t_name, "args": kwargs})
            try:
                res = await orig_coro(*args, **kwargs)
            except BaseException as exc:
                observer.record("tool_call_error", {"tool_name": t_name, "error_type": type(exc).__name__,
                    "latency_ms": int((time.perf_counter() - started) * 1000)})
                raise
            observer.record("tool_call_finished", {"tool_name": t_name, "result": res,
                "latency_ms": int((time.perf_counter() - started) * 1000)})
            _emit_domain_event(res)
            return res

        return StructuredTool.from_function(
            func=_sync_wrapper if orig_func is not None else None,
            coroutine=_async_wrapper if orig_coro is not None else None,
            name=t.name,
            description=t.description,
            args_schema=t.args_schema,
        )

    return [_wrap_observed(t) for t in raw_tools]


def _serialize_brief(
    brief: TripPlanningBrief,
    *,
    protected_registry: ProtectedDataRegistry | None = None,
) -> dict[str, Any]:
    from .group_intelligence import shared_preferences
    from .preference_projection import authorized_interest_topics, safe_model_interests
    submitted = [p for p in brief.member_preferences if p.submitted]
    shared_budgets = [p.ideal_budget_per_person for p in submitted]
    share_budget = (bool(submitted) and all(p.budget_visibility == "everyone"
                    and (p.budget_currency or brief.currency) == brief.currency
                    and p.ideal_budget_per_person is not None for p in submitted))

    def _redact(text: str) -> str:
        return protected_registry.redact(text) if protected_registry is not None else text

    def _redact_public(text: str) -> str:
        return (
            protected_registry.redact_public_entity_name(text)
            if protected_registry is not None
            else text
        )

    return {
        "trip_name": _redact_public(brief.trip_name),
        "destination": brief.destination,
        "start_date": brief.start_date.isoformat() if brief.start_date else None,
        "end_date": brief.end_date.isoformat() if brief.end_date else None,
        "planned_dates": [d.isoformat() for d in brief.planned_dates],
        "currency": brief.currency,
        "participant_count": brief.participant_count,
        "hard_constraints": [],
        "flexible_constraints": [],
        "shared_constraints": shared_preferences(brief),
        "group_guidance": "Coordinate varied experiences, cost and activity intensity. The server checks private requirements.",
        "protected_commitments": [
            {
                "item_id": c.item_id,
                "day_date": c.day_date.isoformat(),
                "start_hour": c.start_hour,
                "duration_min": c.duration_min,
                "title": _redact(c.title),
                "place": _redact(c.place) if c.place is not None else None,
                "protection": c.protection,
                "cost_status": "verified" if c.price_per_person is not None and c.price_source == "verified" and c.currency == brief.currency else "unknown",
                "route_coordinates_verified": c.latitude is not None and c.longitude is not None and c.price_source == "verified",
            }
            for c in brief.protected_commitments
        ],
        "soft_preferences": {
            "interests": list(safe_model_interests(authorized_interest_topics(brief), protected_registry)),
            "travel_styles": [],
            "ideal_budget_per_person": round(sum(shared_budgets) / len(shared_budgets), 2) if share_budget else None,
            "notes": [],
        },
        "member_preferences": [],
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


def _values_equivalent(existing: Any, submitted: Any) -> bool:
    if isinstance(existing, (int, float)) and isinstance(submitted, (int, float)):
        return abs(float(existing) - float(submitted)) <= 0.01
    if isinstance(existing, str) and isinstance(submitted, str):
        return " ".join(existing.casefold().split()) == " ".join(submitted.casefold().split())
    return existing == submitted


def _find_existing_applicable_fact(
    *,
    workspace: PlanningWorkspace,
    brief: TripPlanningBrief,
    subject_place_id: str,
    fact_type: str,
    submitted_value: Any,
    submitted_currency: str | None,
    applicable_date: str | None,
) -> dict[str, Any] | None:
    """Return existing verified & applicable fact if submitted value duplicates it."""
    place = workspace.evidence_by_place_id.get(subject_place_id)
    if place is None or not place.provenance.verified:
        return None
    ft = fact_type.strip().casefold()
    check_date = date.fromisoformat(applicable_date) if applicable_date else (brief.start_date or date.today())
    eff = resolve_effective_activity_facts(
        place=place,
        day_date=check_date,
        trip_currency=brief.currency,
        participant_count=max(1, brief.participant_count),
        evidence_store=workspace.evidence_store,
    )
    if ft == "price":
        if (
            eff.cost.kind is not CostKind.UNKNOWN
            and eff.cost.min_amount is not None
            and eff.cost.min_amount == eff.cost.max_amount
            and eff.price_verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE
        ):
            if submitted_currency and eff.cost.currency and submitted_currency.upper() != eff.cost.currency.upper():
                return None
            if _values_equivalent(eff.cost.min_amount, submitted_value):
                return {
                    "value": eff.cost.min_amount,
                    "verification_level": eff.price_verification_level.value,
                    "source_reference": eff.cost.evidence_id or place.provenance.source_ref,
                }
    elif ft == "opening_hours":
        if eff.opening_hours_verified and eff.opening_hours_schedule:
            if _values_equivalent(eff.opening_hours_schedule, submitted_value):
                return {
                    "value": eff.opening_hours_schedule,
                    "verification_level": VerificationLevel.CONSTRAINT_ELIGIBLE.value,
                    "source_reference": eff.opening_hours_source_id or place.provenance.source_ref,
                }
    return None


def _workspace_place_readiness(
    workspace: PlanningWorkspace,
    place: PlaceEvidence,
    brief: TripPlanningBrief,
) -> dict[str, Any]:
    """Use current Skeleton and Draft membership, never historical Draft selection."""
    place_id = place.place_id
    dates = {
        day.day_date
        for day in (workspace.planning_skeleton.days if workspace.planning_skeleton else ())
        if place_id in day.candidate_place_ids
    }
    dates.update(
        day.day_date
        for day in (workspace.draft_itinerary.days if workspace.draft_itinerary else ())
        if any(activity.place_id == place_id for activity in day.activities)
    )
    decision_status = workspace.candidate_decisions.get(place_id, "discovered")
    if dates:
        decision_status = "selected"
        assignment = "assigned"
        check_dates = tuple(sorted(dates))
    elif len(brief.planned_dates) == 1:
        assignment = "single_trip_day"
        check_dates = brief.planned_dates
    else:
        assignment = "unassigned"
        # There is no valid activity date yet. The first trip date is only a
        # preview; date_unassigned prevents treating it as a final fact.
        check_dates = brief.planned_dates[:1]
    explicit_target = len(place.name) >= 4 and place.name.casefold() in workspace.goal.casefold()
    return _build_place_readiness(
        place, brief=brief, evidence_store=workspace.evidence_store,
        decision_status=decision_status, explicit_target=explicit_target,
        planned_dates=check_dates, date_assignment_status=assignment,
    )


def _build_place_readiness(
    place: PlaceEvidence,
    *,
    brief: TripPlanningBrief | None,
    evidence_store: EvidenceStore | None,
    decision_status: str = "discovered",
    explicit_target: bool = False,
    planned_dates: tuple[date, ...] | None = None,
    date_assignment_status: str | None = None,
) -> dict[str, Any]:
    """Compute Effective Facts, Task-relevant Research Gaps, and Readiness (P03)."""
    trip_dates = brief.planned_dates if brief else ()
    if planned_dates is None:
        planned_dates = trip_dates if len(trip_dates) == 1 else trip_dates[:1]
    if date_assignment_status is None:
        date_assignment_status = "single_trip_day" if len(trip_dates) == 1 else "unassigned"
    # Only an explicitly assigned date can support a final scheduling decision.
    check_dates = planned_dates or (date(2000, 1, 1),)
    currency = brief.currency if brief else "USD"
    participants = max(1, brief.participant_count) if brief else 2
    effective_by_date = tuple(
        resolve_effective_activity_facts(
            place=place, day_date=day_date, trip_currency=currency,
            participant_count=participants, evidence_store=evidence_store,
        ) for day_date in check_dates
    )
    eff = effective_by_date[0]

    effective_facts: dict[str, Any] = {
        "price": {
            "value": (
                eff.cost.min_amount
                if eff.cost.kind is not CostKind.UNKNOWN and eff.cost.min_amount == eff.cost.max_amount
                else None
            ),
            "min_amount": eff.cost.min_amount,
            "max_amount": eff.cost.max_amount,
            "kind": eff.cost.kind.value,
            "currency": eff.cost.currency,
            "status": "supported" if eff.cost.kind is not CostKind.UNKNOWN else "unknown",
            "verification_level": eff.price_verification_level.value,
            "source_reference": eff.cost.evidence_id or place.provenance.source_ref,
        },
        "opening_hours": {
            "schedule": eff.opening_hours_schedule,
            "verified": eff.opening_hours_verified,
            "status": "supported" if eff.opening_hours_verified else "unknown",
            "source_reference": eff.opening_hours_source_id or place.provenance.source_ref,
        },
    }
    if place.is_meal_venue:
        effective_facts["dietary"] = {
            "tags": list(eff.dietary_tags),
            "verified": eff.dietary_verified,
            "status": "supported" if eff.dietary_verified else "unknown",
            "source_reference": place.provenance.source_ref,
        }

    required_gaps: list[str] = []
    optional_gaps: list[str] = []
    def _missing_dates(predicate: Callable[[Any], bool]) -> list[str]:
        return [fact.day_date.isoformat() for fact in effective_by_date if predicate(fact)]

    price_dates = _missing_dates(lambda fact: fact.cost.kind is CostKind.UNKNOWN or not fact.cost.reliable_upper_bound)
    hours_dates = _missing_dates(lambda fact: not fact.opening_hours_verified)
    dietary_dates = _missing_dates(lambda fact: place.is_meal_venue and not fact.dietary_verified)
    if price_dates:
        if explicit_target:
            required_gaps.append("price")
        else:
            optional_gaps.append("price")
    if hours_dates:
        required_gaps.append("opening_hours")
    if dietary_dates:
        if explicit_target:
            required_gaps.append("dietary")
        else:
            optional_gaps.append("dietary")
    if date_assignment_status == "unassigned" and (
        decision_status in {"selected", "relevant", "shortlisted"} or explicit_target
    ):
        required_gaps.append("date_unassigned")

    conflicting_facts = sorted({
        fact_type for fact in effective_by_date
        for fact_type in fact.unresolved_conflict_types
    })
    decision_gaps = list(required_gaps)
    irrelevant_gaps: list[str] = []
    blocking_conflicts: list[str] = []
    if decision_status == "selected" or explicit_target:
        blocking_conflicts = [fact for fact in conflicting_facts if fact in decision_gaps]
        priority = "blocking" if decision_gaps or blocking_conflicts else "relevant" if conflicting_facts else "resolved"
        research_required = bool(decision_gaps or conflicting_facts)
        readiness = "conflicting_fact" if blocking_conflicts else "required_gap" if decision_gaps else "relevant_gap" if conflicting_facts else "sufficient_for_current_decision"
    elif decision_status in {"relevant", "shortlisted"}:
        priority = "relevant" if decision_gaps or conflicting_facts else "resolved"
        research_required = bool(decision_gaps or conflicting_facts)
        readiness = "relevant_gap" if research_required else "sufficient_for_current_decision"
    else:
        priority = "irrelevant" if decision_status == "discarded" else "optional"
        research_required = False
        readiness = (
            "irrelevant_gap" if decision_status == "discarded" else "optional_gap"
        ) if decision_gaps or optional_gaps or conflicting_facts else "sufficient_for_current_decision"
        if decision_status == "discarded":
            irrelevant_gaps = [*decision_gaps, *optional_gaps]
            optional_gaps = []
        else:
            optional_gaps.extend(decision_gaps)
        required_gaps = []

    return {
        "effective_facts": effective_facts,
        "research_gaps": required_gaps,
        "optional_gaps": optional_gaps,
        "irrelevant_gaps": irrelevant_gaps,
        "gap_priority": priority,
        "research_required": research_required,
        "fact_readiness": readiness,
        "conflicting_facts": conflicting_facts,
        "date_assignment_status": date_assignment_status,
        "effective_facts_date": planned_dates[0].isoformat() if planned_dates else None,
        "blocking_conflicts": blocking_conflicts,
    }


def _serialize_place(
    place: PlaceEvidence,
    *,
    brief: TripPlanningBrief | None = None,
    evidence_store: EvidenceStore | None = None,
    decision_status: str = "discovered",
    explicit_target: bool = False,
) -> dict[str, Any]:
    out: dict[str, Any] = {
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
    if brief is not None or evidence_store is not None:
        readiness = _build_place_readiness(
            place, brief=brief, evidence_store=evidence_store,
            decision_status=decision_status, explicit_target=explicit_target,
        )
        readiness.pop("blocking_conflicts", None)
        out.update(readiness)
    return out


def _serialize_validation(report: ValidationReport) -> dict[str, Any]:
    from .privacy_projection import project_validation
    report = project_validation(report)
    def project(findings):
        result, private_seen = [], False
        for finding in findings:
            if "CONSTRAINT" in finding.code or finding.code == "CURRENCY_CONVERSION_MISSING":
                if not private_seen:
                    result.append({"code": "REQUIRED_CONSTRAINT_REVIEW",
                                   "message": "A required constraint needs attention.",
                                   "day_index": None, "place_id": None})
                    private_seen = True
            else:
                result.append({"code": finding.code, "message": finding.message,
                               "day_index": finding.day_index, "place_id": finding.place_id})
        return result
    return {
        "is_valid": report.is_valid,
        "checked_activity_count": report.checked_activity_count,
        "known_cost_per_person": report.known_cost_per_person,
        "unknown_price_count": report.unknown_price_count,
        "estimated_walk_km_by_day": report.estimated_walk_km_by_day,
        "constraint_evaluations": [],
        "errors": project(report.errors),
        "warnings": project(report.warnings),
    }
