"""Framework-neutral domain, state, validation, and outcome contracts for Planner Agent.

This module intentionally has zero LangChain/LangGraph imports. Business data
models, privacy boundaries, provenance, validation findings, and terminal
outcomes live here so they remain stable across agent frameworks and models.

State separation invariant:
- TaskPlan / TaskPlanItem: agent's ephemeral work list (managed during a run).
- DraftItinerary / DraftDay / DraftActivity: candidate itinerary the agent may
  propose and revise inside a single run workspace.
- AuthoritativePlanSummary: read-only snapshot of the application-owned Plan.
  The Planner Agent never mutates authoritative trip state.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Any


class PlannerOutcomeStatus(str, Enum):
    """Explicit terminal outcome for a Planner Agent run."""

    COMPLETED = "completed"
    NEEDS_CLARIFICATION = "needs_clarification"
    INFEASIBLE = "infeasible"
    INCOMPLETE = "incomplete"


class FactSourceKind(str, Enum):
    """Where a travel fact came from."""

    CADENSY_PLACE_CACHE = "cadensy_place_cache"
    CADENSY_TRIP_STORE = "cadensy_trip_store"
    DETERMINISTIC_FIXTURE = "deterministic_fixture"
    EXTERNAL_PROVIDER = "external_provider"
    DEEPSEEK_SEARCH = "deepseek_search"
    DEEPSEEK_FETCH = "deepseek_fetch"
    TAVILY_SEARCH = "tavily_search"
    TAVILY_EXTRACT = "tavily_extract"
    GEOAPIFY_PLACES = "geoapify_places"
    GEOAPIFY_PLACE_DETAILS = "geoapify_place_details"
    UNKNOWN = "unknown"


class EvidenceStatus(str, Enum):
    """Fact-level epistemic status (supported != guaranteed constraint pass)."""

    SUPPORTED = "supported"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"
    CONFLICTING = "conflicting"


class SearchMode(str, Enum):
    """Adaptive Hybrid Search modes selectable by the Planner Agent."""

    STANDARD = "standard"
    SUPPLEMENTARY = "supplementary"
    CROSS_CHECK = "cross_check"


class EntityResolutionStatus(str, Enum):
    """Resolution state between web-discovered candidates and geographic places."""

    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    WEB_ONLY_UNLOCATED = "web_only_unlocated"


class ValidationSeverity(str, Enum):
    """Whether a validation finding blocks completion or reports uncertainty."""

    ERROR = "error"
    WARNING = "warning"


class ConstraintEvaluationStatus(str, Enum):
    """Tri-state evaluation for each applicable hard constraint."""

    SATISFIED = "satisfied"
    VIOLATED = "violated"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass(frozen=True)
class FactProvenance:
    """Origin and retrieval metadata for a grounded domain fact."""

    source: FactSourceKind
    source_ref: str
    retrieved_at_iso: str | None = None
    verified: bool = True


@dataclass(frozen=True)
class HardConstraintSpec:
    """Anonymized, enforceable hard constraint for planning.

    Privacy invariant: never carries member names, membership_ids, emails, or
    raw private constraint text. Only structured enforcement parameters and an
    anonymized description are exposed to planning and validation.
    """

    constraint_id: str
    kind: str  # time_window | budget_ceiling | date_range | walk_limit | dietary | avoid_tag
    params: dict[str, Any]
    safe_summary: str
    affected_member_count: int = 1


@dataclass(frozen=True)
class SoftPreferenceSummary:
    """Aggregated non-binding preferences across authorized trip participants."""

    interests: tuple[str, ...] = ()
    travel_styles: tuple[str, ...] = ()
    ideal_budget_per_person: float | None = None
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class AnonymousMemberPreference:
    """Anonymized per-member soft preference profile for future Group Intelligence.

    Privacy invariant: uses an opaque per-brief slot label (e.g. ``member_1``),
    never carries membership_id, user_id, name, email, raw private constraint
    text, or per-member private maximum budget ceilings.
    """

    member_slot: str
    interests: tuple[str, ...] = ()
    travel_style: str | None = None
    ideal_budget_per_person: float | None = None


@dataclass(frozen=True)
class AuthoritativePlanSummary:
    """Read-only summary of the existing application-owned Plan, if any."""

    plan_id: str | None = None
    status: str = "empty"
    revision: int = 0
    item_count: int = 0
    locked_or_booked_count: int = 0


@dataclass(frozen=True)
class TripPlanningBrief:
    """Authorized, privacy-safe detached facts for one single-destination trip."""

    trip_id: str
    trip_name: str
    destination: str
    start_date: date | None
    end_date: date | None
    currency: str
    participant_count: int
    hard_constraints: tuple[HardConstraintSpec, ...] = ()
    soft_preferences: SoftPreferenceSummary = field(default_factory=SoftPreferenceSummary)
    member_preferences: tuple[AnonymousMemberPreference, ...] = ()
    authoritative_plan: AuthoritativePlanSummary = field(
        default_factory=AuthoritativePlanSummary
    )
    unknown_facts: tuple[str, ...] = ()
    provenance: FactProvenance = field(
        default_factory=lambda: FactProvenance(
            source=FactSourceKind.CADENSY_TRIP_STORE,
            source_ref="trip_brief",
        )
    )

    @property
    def planned_dates(self) -> tuple[date, ...]:
        if self.start_date is None or self.end_date is None:
            return ()
        if self.end_date < self.start_date:
            return ()
        span = (self.end_date - self.start_date).days + 1
        return tuple(
            date.fromordinal(self.start_date.toordinal() + offset)
            for offset in range(span)
        )


@dataclass(frozen=True)
class PlaceEvidence:
    """Grounded place record with explicit unknown-field tracking.

    Missing attributes remain ``None`` and are named in ``unknown_fields`` so
    neither the model nor the validator treats missing facts as zero/open.
    """

    place_id: str
    name: str
    destination: str
    category: str | None
    address: str | None
    latitude: float | None
    longitude: float | None
    price_per_person: float | None
    duration_min: int | None
    opens_hour: float | None
    closes_hour: float | None
    opening_hours_text: str | None
    is_meal_venue: bool
    tags: tuple[str, ...] = ()
    dietary_tags: tuple[str, ...] = ()
    local_name: str | None = None
    provenance: FactProvenance = field(
        default_factory=lambda: FactProvenance(
            source=FactSourceKind.CADENSY_PLACE_CACHE,
            source_ref="place_cache",
        )
    )

    @property
    def unknown_fields(self) -> tuple[str, ...]:
        missing: list[str] = []
        if self.price_per_person is None:
            missing.append("price_per_person")
        if self.duration_min is None:
            missing.append("duration_min")
        if self.opens_hour is None or self.closes_hour is None:
            missing.append("opening_hours")
        if self.latitude is None or self.longitude is None:
            missing.append("coordinates")
        if self.is_meal_venue and not self.dietary_tags:
            missing.append("dietary_tags")
        return tuple(missing)


@dataclass(frozen=True)
class TaskPlanItem:
    """One item in the agent's ephemeral Task Plan (distinct from itinerary)."""

    content: str
    status: str  # pending | in_progress | completed


@dataclass(frozen=True)
class DraftActivity:
    """One proposed activity inside a candidate Draft Itinerary."""

    place_id: str
    place_name: str
    start_hour: float
    duration_min: int | None
    is_meal: bool = False
    rationale: str = ""
    price_per_person: float | None = None
    source: str | None = None
    unknown_fields: tuple[str, ...] = ()


@dataclass(frozen=True)
class DraftDay:
    """One day of a candidate Draft Itinerary."""

    day_index: int
    day_date: date
    theme: str
    activities: tuple[DraftActivity, ...]


@dataclass(frozen=True)
class DraftItinerary:
    """Mutable-via-replacement candidate itinerary owned by one Planner run.

    This is NEVER authoritative trip state; applying it requires a separate,
    authorized product boundary in a later slice.
    """

    destination: str
    currency: str
    days: tuple[DraftDay, ...]
    estimated_known_cost_per_person: float | None
    has_unknown_prices: bool
    assumptions: tuple[str, ...] = ()
    tradeoffs: tuple[str, ...] = ()


@dataclass(frozen=True)
class ValidationFinding:
    """One independent deterministic validation finding (always anonymized)."""

    code: str
    severity: ValidationSeverity
    message: str
    day_index: int | None = None
    place_id: str | None = None


@dataclass(frozen=True)
class ConstraintEvaluation:
    """Explicit evaluation status for one applicable hard constraint."""

    constraint_id: str
    kind: str
    status: ConstraintEvaluationStatus
    reason: str


@dataclass(frozen=True)
class ValidationReport:
    """Result of independent deterministic validation outside model discretion."""

    is_valid: bool
    findings: tuple[ValidationFinding, ...] = ()
    constraint_evaluations: tuple[ConstraintEvaluation, ...] = ()
    checked_activity_count: int = 0
    known_cost_per_person: float = 0.0
    unknown_price_count: int = 0
    estimated_walk_km_by_day: dict[int, float | None] = field(default_factory=dict)

    @property
    def errors(self) -> tuple[ValidationFinding, ...]:
        return tuple(
            f for f in self.findings if f.severity is ValidationSeverity.ERROR
        )

    @property
    def warnings(self) -> tuple[ValidationFinding, ...]:
        return tuple(
            f for f in self.findings if f.severity is ValidationSeverity.WARNING
        )

    @property
    def violated_constraints(self) -> tuple[ConstraintEvaluation, ...]:
        return tuple(
            c
            for c in self.constraint_evaluations
            if c.status is ConstraintEvaluationStatus.VIOLATED
        )

    @property
    def unverified_constraints(self) -> tuple[ConstraintEvaluation, ...]:
        return tuple(
            c
            for c in self.constraint_evaluations
            if c.status is ConstraintEvaluationStatus.INSUFFICIENT_DATA
        )

    @property
    def satisfied_constraints(self) -> tuple[ConstraintEvaluation, ...]:
        return tuple(
            c
            for c in self.constraint_evaluations
            if c.status is ConstraintEvaluationStatus.SATISFIED
        )


@dataclass(frozen=True)
class FactEvidence:
    """Fact-level traceable evidence record (PA-02A).

    Distinguishes search provider from original source URL and extracted fact.
    Evidence IDs and retrieval timestamps are minted only by trusted tool code.
    """

    evidence_id: str
    subject_place_id: str
    fact_type: str  # price | opening_hours | dietary | reservation | accessibility | general
    value: Any
    source_provider: str
    original_source_url: str
    retrieval_timestamp: str
    supporting_excerpt: str
    status: EvidenceStatus
    source_published_at: str | None = None
    applicable_date: str | None = None
    currency: str | None = None
    unit: str | None = None
    source_evidence_id: str | None = None


@dataclass(frozen=True)
class WebSearchHit:
    """One normalized, untrusted web search result with server-minted evidence_id."""

    evidence_id: str
    title: str
    url: str
    canonical_url: str
    snippet: str
    source_provider: str
    retrieval_timestamp: str
    summary: str = ""
    published_at: str | None = None
    authority: int | None = None
    also_returned_by: tuple[str, ...] = ()


@dataclass(frozen=True)
class ExtractedPage:
    """One normalized, size-bounded extracted web page with server-minted evidence_id."""

    evidence_id: str
    url: str
    canonical_url: str
    title: str
    content_excerpt: str
    source_provider: str
    retrieval_timestamp: str
    truncated: bool = False


@dataclass(frozen=True)
class SourceConflict:
    """Recorded unresolved disagreement between independent evidence records."""

    conflict_id: str
    subject_place_id: str
    fact_type: str
    applicable_date: str | None
    evidence_ids: tuple[str, ...]
    summary: str


@dataclass(frozen=True)
class PlaceEntityMatch:
    """Result of resolving a web-discovered candidate against geographic places."""

    candidate_name: str
    status: EntityResolutionStatus
    matched_place_id: str | None = None
    candidate_place_ids: tuple[str, ...] = ()
    navigable: bool = False
    coordinates_verified: bool = False
    source_url: str | None = None
    reason: str = ""


@dataclass(frozen=True)
class ResearchBudget:
    """Layered, configurable research & HTTP budget enforced by Provider Router.

    ``http_timeout_seconds`` bounds individual provider HTTP calls only; it is
    NOT a whole-agent wall-clock cancellation timeout (deferred to PA-02C).
    """

    max_web_searches: int = 6
    max_web_extractions: int = 4
    max_place_queries: int = 6
    http_timeout_seconds: float = 12.0
    max_retries: int = 1
    max_tool_output_chars: int = 4000
    max_page_excerpt_chars: int = 3000


@dataclass(frozen=True)
class PlannerBudget:
    """Explicit execution resource limits actively enforced by the Planner Harness.

    Wall-clock timeout / async cancellation is intentionally NOT declared here
    until PA-02C async execution integration implements it.
    """

    max_model_calls: int = 12
    max_tool_calls: int = 24
    recursion_limit: int = 80
    research: ResearchBudget = field(default_factory=ResearchBudget)


@dataclass(frozen=True)
class PlannerRequest:
    """Authorized request to run the Planner Agent for one trip."""

    trip_id: str
    actor_membership_id: str
    goal: str
    budget: PlannerBudget = field(default_factory=PlannerBudget)


@dataclass(frozen=True)
class ExecutionMetrics:
    """Truthful execution counters captured by the Harness."""

    run_id: str
    model_calls: int
    tool_calls: int
    tool_names_called: tuple[str, ...]
    exposed_tool_names: tuple[str, ...]
    budget_exhausted: bool
    elapsed_ms: int
    enforced_limits: tuple[str, ...] = (
        "max_model_calls",
        "max_tool_calls",
        "recursion_limit",
    )
    wall_clock_timeout_enforced: bool = False


@dataclass(frozen=True)
class PlannerRunResult:
    """Typed final output of a Planner Agent run."""

    status: PlannerOutcomeStatus
    summary: str
    draft_itinerary: DraftItinerary | None
    validation: ValidationReport
    task_plan: tuple[TaskPlanItem, ...]
    clarifying_questions: tuple[str, ...] = ()
    blockers: tuple[str, ...] = ()
    assumptions: tuple[str, ...] = ()
    tradeoffs: tuple[str, ...] = ()
    metrics: ExecutionMetrics | None = None
