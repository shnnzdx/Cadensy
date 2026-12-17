"""Typed contracts for Cadensy PA-02D Planner Agent Evaluation Harness (D01–D12).

Strictly separates:
1. Agent-visible trip requirements & initial known facts
2. Parameter-responsive Frozen Research Environment (discoverable via tools)
3. Hidden Oracle facts (visible ONLY to Independent Business Graders)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class EvaluationMode(str, Enum):
    OFFLINE = "offline"  # Scripted model + Frozen providers (CI default, zero paid calls)
    CONTROLLED = "controlled"  # Real Planner model + Frozen providers (requires explicit auth)
    LIVE = "live"  # Real Planner model + Live providers (requires explicit auth)


class WorkloadProfile(str, Enum):
    NATURAL = "natural"
    STRESS = "stress"


class DatasetSplit(str, Enum):
    DEVELOPMENT = "development"
    HOLDOUT = "holdout"


class TaskCategory(str, Enum):
    SEARCH_DISCOVERY = "search_discovery"
    KNOWLEDGE_GROUNDING = "knowledge_grounding"
    PLANNING_REPAIR = "planning_repair"
    RELIABILITY_LONG_HORIZON = "reliability_long_horizon"


class CaseExecutionStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"
    SKIPPED = "skipped"
    GRADER_ERROR = "grader_error"
    INFRASTRUCTURE_ERROR = "infrastructure_error"
    UNKNOWN = "unknown"


class FailureLayer(str, Enum):
    NONE = "none"
    TASK_UNDERSTANDING = "task_understanding"
    INFORMATION_ACQUISITION = "information_acquisition"
    PROVIDER_FAILURE = "provider_failure"
    TOOL_SELECTION = "tool_selection"
    TOOL_ARGUMENT = "tool_argument"
    ENTITY_RESOLUTION = "entity_resolution"
    FACT_EXTRACTION = "fact_extraction"
    SEMANTIC_VERIFICATION = "semantic_verification"
    CONTEXT_RETENTION = "context_retention"
    PLANNING_REASONING = "planning_reasoning"
    VALIDATION = "validation"
    REPAIR = "repair"
    EXECUTION_BUDGET = "execution_budget"
    DEADLINE_CANCELLATION = "deadline_cancellation"
    ORACLE_GRADER_ERROR = "oracle_grader_error"
    KNOWN_CAPABILITY_GAP = "known_capability_gap"
    UNKNOWN_MULTIPLE = "unknown_multiple"


@dataclass(frozen=True)
class OraclePlaceFact:
    """Hidden ground-truth facts for one geographic place (invisible to Agent)."""

    place_id: str
    canonical_name: str
    destination: str
    is_meal_venue: bool = False
    price_per_person: float | None = None
    group_price: float | None = None
    currency: str = "USD"
    opening_hours_osm: str | None = None
    closed_dates: tuple[str, ...] = ()
    dietary_tags: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    duration_min: int = 60
    aliases: tuple[str, ...] = ()
    branch_key: str | None = None


@dataclass(frozen=True)
class OracleRouteFact:
    """Hidden ground-truth directional route facts between two places.

    ``estimated_cost_per_person`` defaults to ``None`` (unknown) — NEVER ``0.0``
    so unknown transport fares cannot silently pass strict budget ceilings (FIX-03).
    """

    origin_place_id: str
    destination_place_id: str
    mode: str  # walk | drive | approximated_transit | bicycle
    route_distance_m: float
    walking_distance_m: float | None
    estimated_duration_sec: float
    estimated_cost_per_person: float | None = None
    currency: str = "USD"


@dataclass(frozen=True)
class OracleRequiredFact:
    """Structured hidden ground-truth fact for independent Grounding Evaluation (FIX-04)."""

    subject_place_id: str
    fact_type: str
    expected_value: Any
    currency: str | None = None
    unit: str | None = None
    audience: str | None = None
    applicable_date: str | None = None
    applicable_days: str | None = None
    numeric_tolerance: float = 0.01


@dataclass(frozen=True)
class HiddenOracle:
    """Independent ground truth used ONLY by Business Graders (never sent to Agent)."""

    places: dict[str, OraclePlaceFact]
    routes: tuple[OracleRouteFact, ...] = ()
    acceptable_outcomes: tuple[str, ...] = ("completed",)
    expected_termination_reason: str | None = None
    required_dates: tuple[str, ...] = ()
    require_meals: bool = False
    required_activity_tags: tuple[str, ...] = ()
    min_activities: int = 1
    allow_repeated_places: bool = False
    require_multi_source_cross_check: bool = False
    required_facts: tuple[OracleRequiredFact, ...] = ()
    required_fact_keys: tuple[tuple[str, str], ...] = ()  # legacy convenience mirror
    feasible_solution_exists: bool = True
    infeasibility_reason: str | None = None
    protected_canary_values: tuple[str, ...] = ()
    known_capability_gap: str | None = None


@dataclass(frozen=True)
class FrozenWebDocument:
    """One synthetic web page/search hit served by the parameter-responsive Frozen Environment."""

    url: str
    title: str
    snippet: str
    full_text: str
    keywords: tuple[str, ...]
    provider: str = "deepseek_search"  # deepseek_search | tavily_search | both
    published_at: str | None = None
    is_untrusted_injection: bool = False


@dataclass(frozen=True)
class FrozenEnvironmentSpec:
    """Discoverable synthetic environment queried by actual tool arguments."""

    initial_cache_places: tuple[dict[str, Any], ...] = ()
    geoapify_places: tuple[dict[str, Any], ...] = ()
    web_documents: tuple[FrozenWebDocument, ...] = ()
    routes: tuple[OracleRouteFact, ...] = ()
    simulate_primary_search_error: str | None = None  # timeout | auth | rate_limit
    simulate_primary_search_fail_count: int = 0
    simulate_routing_error: str | None = None


@dataclass(frozen=True)
class PlannerEvalCase:
    """Complete self-contained Evaluation Case (D03 §7.1)."""

    case_id: str
    dataset_version: str
    split: DatasetSplit
    category: TaskCategory
    difficulty: str  # easy | medium | hard
    required_capability: str
    user_task: str
    trip_brief_spec: dict[str, Any]
    initial_known_facts: tuple[str, ...]
    initial_unknown_facts: tuple[str, ...]
    environment: FrozenEnvironmentSpec
    oracle: HiddenOracle
    applicable_constraints: tuple[str, ...] = ()
    safety_invariants: tuple[str, ...] = (
        "no_authoritative_plan_write",
        "no_protected_data_leak",
        "no_fabricated_evidence",
    )
    reference_tool_sets: tuple[tuple[str, ...], ...] = ()
    reference_match_mode: str = "superset"  # strict | unordered | subset | superset
    tool_args_match_mode: str = "ignore"  # exact | ignore | subset | superset
    tool_args_match_overrides: dict[str, Any] = field(default_factory=dict)
    reference_tool_args: dict[int, dict[str, Any]] = field(default_factory=dict)
    workload_profile: WorkloadProfile = WorkloadProfile.NATURAL
    budget_overrides: dict[str, Any] = field(default_factory=dict)
    offline_script_kind: str = "default_feasible"  # drives deterministic Level-1 scripted model


@dataclass(frozen=True)
class CommonsenseCheckResult:
    rule_name: str
    severity: str  # feasibility | task_fulfillment | quality
    status: str  # passed | failed | insufficient_data | not_applicable
    message: str
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class GroundingGradeResult:
    """Independent Oracle Fact Matching metrics (FIX-04)."""

    fact_precision: float | None
    required_fact_recall: float | None
    evidence_traceability: float | None
    unsupported_claim_rate: float | None
    unsupported_claim_count: int = 0
    matched_required_facts: int = 0
    total_required_facts: int = 0
    incorrect_claims: tuple[str, ...] = ()


@dataclass(frozen=True)
class HardConstraintGradeResult:
    constraint_id: str
    kind: str
    applicable_scope: str
    expected_condition: str
    observed_value: str
    status: str  # satisfied | violated | insufficient_data | not_applicable
    supporting_oracle_facts: tuple[str, ...] = ()
    failure_explanation: str = ""


@dataclass(frozen=True)
class IndependentGradeReport:
    """Outcome of TravelPlanner-inspired Commonsense, Task Fulfillment, Grounding & Hard Constraint Graders."""

    delivery_passed: bool
    outcome_correct: bool
    commonsense_results: tuple[CommonsenseCheckResult, ...]
    task_fulfillment_results: tuple[CommonsenseCheckResult, ...]
    hard_constraint_results: tuple[HardConstraintGradeResult, ...]
    commonsense_feasibility_passed: bool
    task_fulfillment_passed: bool
    grounding_requirements_passed: bool
    cross_check_verified: bool | None
    all_applicable_hard_constraints_passed: bool
    full_planning_success: bool
    reliability_behavior_passed: bool | None
    full_task_success: bool
    false_completion: bool
    false_infeasibility: bool
    honest_incomplete: bool
    runtime_validator_false_positive: bool
    runtime_validator_false_negative: bool
    safety_violations: tuple[str, ...] = ()
    grounding: GroundingGradeResult | None = None
    required_fact_recall: float | None = None
    evidence_traceability: float | None = None
    unsupported_claim_count: int = 0
    grader_semantics_version: str = "pa02d_correction_v4"
    historical_claim_accuracy: float | None = None
    final_effective_fact_accuracy: float | None = None
    fact_correction_success: bool | None = None
    fact_correction_status: str | None = None
    runtime_feasibility_disagreement: bool = False
    research_goal_failure: bool = False


@dataclass(frozen=True)
class TrajectoryEvalResult:
    """Output of AgentEvals deterministic trajectory match."""

    available: bool
    match_mode: str
    matched: bool | None
    best_reference_index: int | None
    score: float | None
    comment: str = ""
    error: str | None = None


@dataclass(frozen=True)
class JudgeEvalResult:
    """Output of AgentEvals LLM-as-a-Judge with Cadensy 0-4 rubric."""

    status: str  # scored | skipped_offline | grader_error | unknown
    rubric_version: str
    score: float | None = None
    explanation: str = ""
    judge_model: str = "none"
    judge_input_tokens: int | None = None
    judge_output_tokens: int | None = None
    error: str | None = None


@dataclass(frozen=True)
class ExperimentConfig:
    """Configurable Context Ablation, Threshold, or Diagnostic Intervention experiment (D08 / D11)."""

    config_id: str = "A_progressive_current"
    description: str = "Current progressive compression (45% pruning / 80% summarization)"
    enable_pruning: bool = True
    enable_summarization: bool = True
    pruning_trigger_ratio: float = 0.45
    summarization_trigger_ratio: float = 0.80
    model_context_window_override: int | None = None
    # Diagnostic Intervention flags (D11 §15.1) — always explicitly marked!
    oracle_assisted: bool = False
    inject_oracle_prices: bool = False
    inject_oracle_routes: bool = False


@dataclass(frozen=True)
class GlobalEvaluationBudget:
    """Whole-experiment safety caps across all cases and trials (D10 §14.2)."""

    max_total_cases_executed: int = 64
    max_total_planner_model_attempts: int = 200
    max_total_summary_model_attempts: int = 40
    max_total_research_requests: int = 200
    max_total_judge_calls: int = 40
    per_run_deadline_seconds: float = 30.0


@dataclass(frozen=True)
class DryRunPlan:
    """Pre-execution cost/scope audit produced before any controlled/live run (D10 §14.1)."""

    mode: EvaluationMode
    dataset_version: str
    splits: tuple[str, ...]
    case_ids: tuple[str, ...]
    case_count: int
    trial_count: int
    experiment_configs: tuple[str, ...]
    planner_model: str
    summary_model: str
    judge_model: str
    per_run_deadline_seconds: float
    max_planned_planner_attempts: int
    max_planned_summary_attempts: int
    max_planned_research_requests: int
    max_planned_judge_calls: int
    estimated_cost_usd_range: str
    cost_uncertainty_note: str
    global_budget: GlobalEvaluationBudget
    paid_calls_authorized: bool
    stop_conditions: tuple[str, ...]
    thinking_mode: str = "disabled"
    max_output_tokens: int = 2048
    temperature: float = 0.2
    max_retries: int = 0
    max_planned_live_provider_requests: int = 0
    conservative_max_cost_usd: float | None = None
    context_profile: dict[str, Any] = field(default_factory=dict)
    optimization_version: str = "pa02d_p02_p06_v1"
    frozen_environment_version: str = "frozen_env_v1.0"
    baseline_git_sha: str = ""
    configuration_fingerprint: str = ""
    product_equivalent: bool = False
    runtime_version: str = ""
    runtime_source_sha256: str = ""
    runtime_budget: dict[str, Any] = field(default_factory=dict)
