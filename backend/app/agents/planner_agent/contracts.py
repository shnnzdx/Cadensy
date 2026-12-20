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
from datetime import date, datetime
from enum import Enum
from math import isfinite
from typing import Any, Literal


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
    GEOAPIFY_GEOCODING = "geoapify_geocoding"
    GEOAPIFY_PLACE_DETAILS = "geoapify_place_details"
    GEOAPIFY_ROUTING = "geoapify_routing"
    UNKNOWN = "unknown"


class EvidenceStatus(str, Enum):
    """Fact-level epistemic status (supported != guaranteed constraint pass)."""

    SUPPORTED = "supported"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"
    CONFLICTING = "conflicting"


class VerificationLevel(str, Enum):
    """Independent verification ladder (PA-02B B02).

    A citation existing in raw text (``SOURCE_CITED``) does NOT imply semantic
    correctness or eligibility for strict hard-constraint evaluation.
    """

    UNVERIFIED = "unverified"
    SOURCE_CITED = "source_cited"
    SEMANTICALLY_VERIFIED = "semantically_verified"
    CONSTRAINT_ELIGIBLE = "constraint_eligible"


class CostKind(str, Enum):
    """Explicit cost representation (PA-02B B07)."""

    EXACT = "exact"
    RANGE = "range"
    ESTIMATED = "estimated"
    UNKNOWN = "unknown"


class CostScope(str, Enum):
    """Which travel cost category an amount belongs to (excludes lodging/flights)."""

    ACTIVITY = "activity"
    MEAL = "meal"
    GROUND_TRANSPORT = "ground_transport"


class PricingUnit(str, Enum):
    """Pricing unit for strict cost normalization."""

    PER_PERSON = "per_person"
    PER_GROUP = "per_group"
    PER_VISIT = "per_visit"
    PER_HOUR = "per_hour"
    UNKNOWN = "unknown"


class TransportMode(str, Enum):
    """Supported ground transportation modes (PA-02B B04)."""

    WALK = "walk"
    DRIVE = "drive"
    APPROXIMATED_TRANSIT = "approximated_transit"
    BICYCLE = "bicycle"


class OpeningHoursStatus(str, Enum):
    """Date-aware opening-hours evaluation status (PA-02B B03)."""

    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"


class ExecutionTerminationReason(str, Enum):
    """Execution lifecycle termination reason (PA-02C C07 — distinct from business outcome)."""

    NORMAL_COMPLETION = "normal_completion"
    DEADLINE_EXCEEDED = "deadline_exceeded"
    CALLER_CANCELLED = "caller_cancelled"
    BUDGET_EXHAUSTED = "budget_exhausted"
    INVALID_TOOL_CALL_UNRECOVERED = "invalid_tool_call_unrecovered"
    CONTEXT_BUDGET_EXHAUSTED = "context_budget_exhausted"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    INTERNAL_ERROR = "internal_error"


class CancellationState(str, Enum):
    """Explicit lifecycle state of cancellation handling (PA-02C C06)."""

    NONE = "none"
    REQUESTED = "requested"
    IN_PROGRESS = "in_progress"
    TERMINATED = "terminated"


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


class InterestMatchClassification(str, Enum):
    """Honest, machine-readable classification for interest-to-place matching (PE-11).

    Invariants:
    - ``VERIFIED_SPECIFIC`` certifies a ``destination_experience`` or ``custom``
      interest only when explicit verified place evidence matches its specific
      semantics.
    - ``VERIFIED_GENERAL`` certifies a ``general`` interest (or legacy string)
      via verified tags or explicit synonym families.
    - ``BROAD_RECALL_ONLY`` indicates a place only matched a broad
      ``parent_category`` (e.g. an ordinary museum tagged ``culture`` for
      ``Tea Culture``). It may aid search/recall, NEVER certify coverage.
    - ``UNVERIFIED`` means verified place evidence does not support the interest.
    """

    VERIFIED_SPECIFIC = "verified_specific"
    VERIFIED_GENERAL = "verified_general"
    BROAD_RECALL_ONLY = "broad_recall_only"
    UNVERIFIED = "unverified"


@dataclass(frozen=True)
class InterestMatchResult:
    """Result of matching one member interest selection against a PlaceEvidence."""

    classification: InterestMatchClassification
    score: int
    selection_kind: str  # destination_experience | general | custom
    selection_label: str
    semantic_key: str | None = None
    experience_id: str | None = None
    matched_terms: tuple[str, ...] = ()
    broad_recall_categories: tuple[str, ...] = ()

    @property
    def certified(self) -> bool:
        return self.classification in (
            InterestMatchClassification.VERIFIED_SPECIFIC,
            InterestMatchClassification.VERIFIED_GENERAL,
        )


@dataclass(frozen=True)
class CandidateSearchHint:
    """Structured search/retrieval hint separating specific intent from recall hints.

    ``recall_categories`` come from broad ``parent_categories`` and are strictly
    secondary recall aids; they NEVER certify coverage of a specific experience.
    """

    selection_kind: str  # destination_experience | general | custom
    label: str
    semantic_key: str | None = None
    experience_id: str | None = None
    destination_key: str | None = None
    specific_queries: tuple[str, ...] = ()
    recall_categories: tuple[str, ...] = ()
    certifies_coverage_from_recall_categories: bool = False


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
    visibility: str = "planning_only"


@dataclass(frozen=True)
class FlexibleConstraintSpec:
    """An anonymized structured preference, never an independent hard gate."""

    constraint_id: str
    kind: str
    params: dict[str, Any]
    safe_summary: str
    affected_member_count: int = 1
    visibility: str = "planning_only"


@dataclass(frozen=True)
class ProtectedCommitment:
    """Minimum read-only facts needed to avoid displacing an existing commitment."""

    item_id: str
    day_date: date
    start_hour: float | None
    duration_min: int | None
    title: str
    place: str
    protection: str  # booked | consensus | settled
    price_per_person: float | None = None
    price_source: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    time_card_id: str | None = None
    tags: tuple[str, ...] = ()
    dietary_tags: tuple[str, ...] = ()
    is_meal: bool = False
    currency: str | None = None


@dataclass(frozen=True)
class SoftPreferenceSummary:
    """Aggregated non-binding preferences across authorized trip participants."""

    interests: tuple[str, ...] = ()
    travel_styles: tuple[str, ...] = ()
    ideal_budget_per_person: float | None = None
    notes: tuple[str, ...] = ()
    interest_selections: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class SpecificPlaceRequest:
    """Detached user intent. Provider identity is resolved independently."""
    name: str
    intent: Literal["must_visit", "prefer_to_visit"]
    model_disclosure: bool = False
    provider_lookup: bool = False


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
    submitted: bool = True
    budget_currency: str | None = None
    budget_visibility: str = "planning_only"
    flexible_constraints: tuple[FlexibleConstraintSpec, ...] = ()
    required_constraints: tuple[HardConstraintSpec, ...] = ()
    interest_selections: tuple[dict[str, Any], ...] = ()
    place_requests: tuple[SpecificPlaceRequest, ...] = ()


def pace_planning_considerations(
    profiles: tuple[AnonymousMemberPreference, ...],
) -> tuple[str, ...]:
    """Explain pace as soft schedule intensity while preserving member differences."""
    if any(profile.submitted and profile.travel_style for profile in profiles):
        return ("Coordinate activity intensity, travel and rest across the trip.",)
    return ()


@dataclass(frozen=True)
class AuthoritativePlanSummary:
    """Read-only summary of the existing application-owned Plan, if any."""

    plan_id: str | None = None
    status: str = "empty"
    revision: int = 0
    item_count: int = 0
    locked_or_booked_count: int = 0
    itinerary_revision: int = 0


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
    flexible_constraints: tuple[FlexibleConstraintSpec, ...] = ()
    protected_commitments: tuple[ProtectedCommitment, ...] = ()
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
    city: str | None = None
    country: str | None = None
    country_code: str | None = None
    state: str | None = None
    state_code: str | None = None
    street: str | None = None
    result_type: str | None = None
    confidence: float | None = None
    aliases: tuple[str, ...] = ()
    duration_type: Literal["self_paced", "fixed", "unknown"] = "unknown"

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
class ActivityIntent:
    place_id: str
    purpose: str
    priority: int = 1
    preferred_start_hour: float | None = None
    preferred_end_hour: float | None = None
    estimated_duration_min: int | None = None
    uncertainty: str = "high"
    duration_source: str = "model_estimate"


@dataclass(frozen=True)
class IntentionalFreeTimeSlot:
    """Deliberate unbooked time (meal, rest, flexible exploration, buffer) distinct from unfilled requirements."""

    kind: str  # meal_open | rest | flexible_exploration | buffer
    window_label: str = ""
    duration_min: int | None = None
    note: str = ""


@dataclass(frozen=True)
class PlanningDayIntent:
    day_date: date
    theme: str = ""
    unfilled_slots: tuple[str, ...] = ()
    candidate_place_ids: tuple[str, ...] = ()
    activity_intents: tuple[ActivityIntent, ...] = ()
    intentional_free_time: tuple[IntentionalFreeTimeSlot, ...] = ()


@dataclass(frozen=True)
class PlanningSkeleton:
    """Revisable trip structure; no claim of validated itinerary or authority."""

    objectives: tuple[str, ...]
    days: tuple[PlanningDayIntent, ...]
    required_experiences: tuple[str, ...] = ()
    outstanding_blockers: tuple[str, ...] = ()
    pace_considerations: tuple[str, ...] = ()
    fixed_commitments: tuple[ProtectedCommitment, ...] = ()
    revision: int = 1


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
    cost_kind: CostKind = CostKind.UNKNOWN
    cost_lower_bound: float | None = None
    cost_upper_bound: float | None = None
    cost_upper_reliable: bool = False
    cost_currency: str | None = None
    duration_source: str | None = None
    duration_uncertainty: str | None = None


@dataclass(frozen=True)
class DraftDay:
    """One day of a candidate Draft Itinerary."""

    day_index: int
    day_date: date
    theme: str
    activities: tuple[DraftActivity, ...]
    planned_legs: tuple[PlannedLeg, ...] = ()
    intentional_free_time: tuple[IntentionalFreeTimeSlot, ...] = ()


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
    cost_lower_bound: float | None = None
    cost_upper_bound: float | None = None
    cost_scope_note: str = (
        "Covers activities, meals, and ground transport only; excludes lodging and flights."
    )
    effective_fact_evidence_ids: tuple[str, ...] = ()
    optimization_source_fingerprint: str | None = None
    optimization_required_validation: bool = False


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
    has_known_safety_conflict: bool = False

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
    """Fact-level traceable evidence record (PA-02A + PA-02B B02).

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
    verification_level: VerificationLevel = VerificationLevel.SOURCE_CITED
    verification_notes: tuple[str, ...] = ()
    audience: str | None = None  # adult | child | student | senior | general
    applicable_days: str | None = None  # weekday | weekend | daily | specific date
    subject_entity_name: str | None = None
    is_free: bool | None = None


@dataclass(frozen=True)
class CostEstimate:
    """Interval-capable cost representation (PA-02B B07)."""

    kind: CostKind
    scope: CostScope
    currency: str | None
    unit: PricingUnit
    min_amount: float | None = None
    max_amount: float | None = None
    reliable_lower_bound: bool = False
    reliable_upper_bound: bool = False
    evidence_id: str | None = None
    fx_rate_to_trip_currency: float | None = None
    fx_rate_timestamp: str | None = None
    note: str = ""


@dataclass(frozen=True)
class RouteEvidence:
    """Independent directional transportation route evidence (PA-02B B04-B05).

    ``walking_distance_m`` stays ``None`` (unknown) whenever the provider does
    not supply reliable pedestrian walking distance (e.g. driving or
    approximated_transit without walking leg breakdown).
    """

    route_evidence_id: str
    origin_place_id: str
    destination_place_id: str
    origin_lat: float
    origin_lon: float
    destination_lat: float
    destination_lon: float
    direction_key: str
    mode: TransportMode
    route_distance_m: float
    estimated_duration_sec: float
    provider: str
    retrieval_timestamp: str
    walking_distance_m: float | None = None
    departure_time_iso: str | None = None
    status: EvidenceStatus = EvidenceStatus.SUPPORTED
    limitations: tuple[str, ...] = ()
    walking_distance_complete: bool | None = None


def route_evidence_applies(route: RouteEvidence, *, day_date: date, departure_hour: float) -> bool:
    """Fail closed on departure-specific route evidence outside its local time.

    Without a destination timezone contract, offset-bearing route departure
    times cannot be mapped safely to the itinerary's local wall time. Untimed
    route evidence remains usable. A 15-minute tolerance on naive local times
    matches the new-activity placement grid; fixed times retain their minutes.
    """
    if route.status is not EvidenceStatus.SUPPORTED:
        return False
    if (not isfinite(route.estimated_duration_sec) or route.estimated_duration_sec < 0
            or not isfinite(route.route_distance_m) or route.route_distance_m < 0):
        return False
    if route.departure_time_iso is None:
        return True
    try:
        departure = datetime.fromisoformat(route.departure_time_iso.replace("Z", "+00:00"))
    except ValueError:
        return False
    if departure.tzinfo is not None:
        return False
    wall_hour = departure.hour + departure.minute / 60 + departure.second / 3600
    return departure.date() == day_date and abs(wall_hour - departure_hour) <= 0.25 + 1e-6


@dataclass(frozen=True)
class PlannedLeg:
    """Selected transportation between consecutive activities in a DraftDay."""

    origin_place_id: str
    destination_place_id: str
    mode: TransportMode
    route_evidence_id: str | None = None
    buffer_min: int | None = None
    estimated_cost: CostEstimate | None = None


@dataclass(frozen=True)
class OpeningHoursEvaluation:
    """Result of evaluating a schedule against a local date and activity window."""

    status: OpeningHoursStatus
    day_date: date
    start_hour: float
    end_hour: float
    timezone_name: str | None = None
    matched_intervals: tuple[str, ...] = ()
    raw_schedule: str | None = None
    source_evidence_id: str | None = None
    reason: str = ""
    reservation_required: bool | None = None


@dataclass(frozen=True)
class EffectiveActivityFacts:
    """Context-resolved effective view for one scheduled activity (PA-02B B01).

    Computed deterministically from PlaceEvidence + EvidenceStore + Activity
    context without mutating raw evidence records.
    """

    place_id: str
    day_date: date
    cost: CostEstimate
    opening_hours_schedule: str | None = None
    opening_hours_source_id: str | None = None
    opening_hours_verified: bool = False
    opens_hour: float | None = None
    closes_hour: float | None = None
    dietary_tags: tuple[str, ...] = ()
    dietary_verified: bool = False
    reservation_required: bool | None = None
    price_verification_level: VerificationLevel = VerificationLevel.UNVERIFIED
    active_evidence_ids: tuple[str, ...] = ()
    unresolved_conflict_types: tuple[str, ...] = ()
    missing_fields: tuple[str, ...] = ()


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
    """Recorded disagreement between evidence records (tracks active vs resolved)."""

    conflict_id: str
    subject_place_id: str
    fact_type: str
    applicable_date: str | None
    evidence_ids: tuple[str, ...]
    summary: str
    resolved: bool = False
    resolved_by_evidence_id: str | None = None
    resolution_reason: str = ""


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
    max_route_queries: int = 8
    http_timeout_seconds: float = 12.0
    max_retries: int = 1
    max_tool_output_chars: int = 4000
    max_page_excerpt_chars: int = 3000


@dataclass(frozen=True)
class ContextBudgetConfig:
    """Token-aware context profile and progressive compaction thresholds (PA-02C C03-C05).

    ``pruning_trigger_ratio`` (default 0.45) and ``summarization_trigger_ratio``
    (default 0.80) are applied to ``effective_message_budget`` (after reserving
    output tokens, tool schemas, domain state anchor, and safety margin), NOT
    the raw advertised context window.
    """

    model_context_window: int = 32000
    output_token_reserve: int = 2048
    tool_schema_overhead_tokens: int = 2400
    domain_state_reserve_tokens: int = 1200
    safety_margin_tokens: int = 1000
    pruning_trigger_ratio: float = 0.45
    summarization_trigger_ratio: float = 0.80
    keep_recent_tool_uses: int = 3
    max_anchored_state_chars: int = 3200
    # P04: Bounded Active Evidence Working Set parameters (experimental, logged in manifest)
    active_evidence_max_refs: int = 4
    active_evidence_protection_turns: int = 2
    active_evidence_max_tokens: int = 1200

    @property
    def effective_message_budget(self) -> int:
        reserved = (
            self.output_token_reserve
            + self.tool_schema_overhead_tokens
            + self.domain_state_reserve_tokens
            + self.safety_margin_tokens
        )
        return max(256, self.model_context_window - reserved)

    @property
    def pruning_trigger_tokens(self) -> int:
        return max(64, int(self.effective_message_budget * self.pruning_trigger_ratio))

    @property
    def summarization_trigger_tokens(self) -> int:
        return max(
            self.pruning_trigger_tokens + 1,
            int(self.effective_message_budget * self.summarization_trigger_ratio),
        )


@dataclass(frozen=True)
class LifecycleConfig:
    """Whole-agent async deadline and cleanup reserve configuration (PA-02C C06)."""

    overall_deadline_seconds: float | None = None
    finalization_reserve_seconds: float = 0.5


@dataclass(frozen=True)
class ConcurrencyConfig:
    """Bounded per-run concurrency limits (PA-02C C10)."""

    max_external_io_concurrency: int = 4
    max_sync_db_workers: int = 2


@dataclass(frozen=True)
class PlannerBudget:
    """Explicit execution resource limits actively enforced by the Planner Harness."""

    max_model_calls: int = 12
    max_summary_model_calls: int = 3
    max_tool_calls: int = 24
    recursion_limit: int = 120
    research: ResearchBudget = field(default_factory=ResearchBudget)
    context: ContextBudgetConfig = field(default_factory=ContextBudgetConfig)
    lifecycle: LifecycleConfig = field(default_factory=LifecycleConfig)
    concurrency: ConcurrencyConfig = field(default_factory=ConcurrencyConfig)


@dataclass(frozen=True)
class GoalRequirement:
    """Caller-owned requirement. The model cannot remove or satisfy it by declaration."""

    kind: str
    subject: str
    fact_type: str | None = None
    min_independent_sources: int = 1
    audience: str | None = None
    # Product place requests require a verified unique geographic identity,
    # not merely a string in the model-produced draft.
    verified_identity_required: bool = False

    def __post_init__(self):
        kinds = {"activity", "fact", "discovery", "research", "unsupported"}
        valid = (isinstance(self.kind, str) and self.kind in kinds
                 and isinstance(self.subject, str) and len(self.subject) <= 200
                 and not any(ord(c) < 32 for c in self.subject)
                 and type(self.min_independent_sources) is int and 1 <= self.min_independent_sources <= 5
                 and self.fact_type in (None, "price", "opening_hours")
                 and self.audience in (None, "adult", "child", "student", "senior", "general")
                 and type(self.verified_identity_required) is bool
                 and (not self.verified_identity_required or self.kind == "activity")
                 and (self.kind == "fact" and self.fact_type is not None
                      or self.kind != "fact" and self.fact_type is None and self.audience is None)
                 and (self.kind == "unsupported" or bool(self.subject.strip())))
        if not valid or self.kind == "unsupported":
            for name, value in (("kind", "unsupported"), ("subject", ""), ("fact_type", None),
                                ("audience", None), ("min_independent_sources", 1), ("verified_identity_required", False)):
                object.__setattr__(self, name, value)


@dataclass(frozen=True)
class PlannerRequest:
    """Authorized request to run the Planner Agent for one trip."""

    trip_id: str
    actor_membership_id: str
    goal: str
    budget: PlannerBudget = field(default_factory=PlannerBudget)
    requirements: tuple[GoalRequirement, ...] = ()
    # Explicitly authorized for model display. These remain a subset of the
    # existing completion checks and never create additional checks.
    public_requirements: tuple[GoalRequirement, ...] = ()
    # Explicitly authorized public/shared planning preference topics for model
    # display in controlled semantic selection. Never auto-populated from
    # private member profiles; sanitized against non-interest protected values.
    public_planning_interests: tuple[str, ...] = ()
    # Optional named entities, authorized separately for exact external resolution.
    public_preferred_places: tuple[str, ...] = ()
    product_preferences: bool = False


@dataclass(frozen=True)
class ExecutionMetrics:
    """Truthful execution counters captured at actual call boundaries (PA-02C C09)."""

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
    termination_reason: ExecutionTerminationReason = (
        ExecutionTerminationReason.NORMAL_COMPLETION
    )
    termination_detail: str | None = None
    graph_recursion_limit: int | None = None
    cancellation_state: CancellationState = CancellationState.NONE
    main_model_calls: int = 0
    summary_model_calls: int = 0
    main_model_attempts: int = 0
    summary_model_attempts: int = 0
    failed_model_attempts: int = 0
    blocked_model_attempts: int = 0
    synthetic_middleware_messages: int = 0
    successful_model_calls: int = 0
    input_tokens_reported: int | None = None
    output_tokens_reported: int | None = None
    token_usage_complete: bool = False
    input_tokens_estimated: int = 0
    output_tokens_estimated: int = 0
    token_counting_method: str = "tiktoken_cl100k_base_estimate"
    context_editing_count: int = 0
    summarization_count: int = 0
    cleared_tool_messages_count: int = 0
    max_input_context_tokens: int = 0
    last_state_anchor_chars: int = 0
    context_budget_exhausted: bool = False
    active_working_set_peak_size: int = 0
    active_working_set_peak_tokens: int = 0
    repeated_evidence_recoveries: int = 0
    web_search_requests: int = 0
    web_extract_requests: int = 0
    place_queries: int = 0
    route_queries: int = 0
    retries: int = 0
    failovers: int = 0
    cache_hits: int = 0
    security_blocks: int = 0
    deadline_seconds: float | None = None
    cleanup_completed: bool = True
    unfinished_sync_operations: int = 0
    finalization_exceeded_reserve: bool = False
    first_skeleton_turn: int | None = None
    first_draft_turn: int | None = None
    planning_progress_events: tuple[str, ...] = ()
    repeated_empty_search_count: int = 0
    candidate_selection_count: int = 0
    candidate_discard_count: int = 0
    draft_update_count: int = 0
    validation_attempt_count: int = 0
    member_interest_coverage_count: int = 0
    relevant_research_gap_count: int = 0
    irrelevant_research_gap_count: int = 0
    stalled_model_turns: int = 0
    model_latency_ms: int = 0
    reliability_diagnostics: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class RunSnapshot:
    """Versioned, serializable Application-level Recovery Snapshot (PA-02C C08).

    Intentionally excludes API keys, auth tokens, DB sessions, HTTP clients,
    raw private member constraint text, and unlicensed full webpage bodies.
    """

    schema_version: str
    run_id: str
    trip_id: str
    actor_membership_id: str
    trip_revision: int
    goal: str
    destination: str
    currency: str
    start_date_iso: str | None
    end_date_iso: str | None
    hard_constraints: tuple[dict[str, Any], ...]
    places: tuple[dict[str, Any], ...]
    facts: tuple[dict[str, Any], ...]
    routes: tuple[dict[str, Any], ...]
    draft: dict[str, Any] | None
    task_plan: tuple[dict[str, Any], ...]
    conflicts: tuple[dict[str, Any], ...]
    consumed_usage: dict[str, int]
    created_at_iso: str
    raw_sources: tuple[dict[str, Any], ...] = ()
    snapshot_trust_origin: str = "application_run_snapshot"
    planning_state: dict[str, Any] | None = None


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
    completion_checks: tuple["CompletionCheck", ...] = ()
    source_trip_id: str | None = None
    source_plan_revision: int | None = None
    source_input_fingerprint: str | None = None
    source_authorization_binding: str | None = None
    input_disclosure_codes: tuple[str, ...] = ()
    source_place_fingerprint: str | None = None
    source_itinerary_revision: int | None = None
    requirements_fingerprint: str | None = None
    effective_evidence_fingerprint: str | None = None
    validated_candidate_fingerprint: str | None = None
    semantic_plan: dict[str, Any] | None = None


@dataclass(frozen=True)
class CompletionCheck:
    """Safe, code-only result of an independent requirement check."""

    code: str
    status: ConstraintEvaluationStatus
