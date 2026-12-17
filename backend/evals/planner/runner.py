"""PA-02D Safe Evaluation Runner, Mode Binding, Global Budget & Report Writer (D01–D12 / FIX-01..FIX-06).

Key integrity guarantees:
- Explicit Mode Binding (FIX-01):
  - ``OFFLINE``: Scripted Model + Frozen Providers (rejects non-scripted external model factories).
  - ``CONTROLLED``: Real configured Planner Model (DeepSeek or injected test model) + Frozen Providers;
    fails closed if no real model configuration is present (never falls back to scripted model).
  - ``LIVE``: Explicitly raises ``NotImplementedError`` until Batch D-E live verification is built.
- True Global Evaluation Budget Enforcement (FIX-02):
  - Tracks remaining main, summary, research, and judge budgets continuously.
  - Clamps EVERY per-run ``PlannerBudget`` (main calls, summary calls, research sub-caps, and
    overall deadline) to remaining global budget so the final run CANNOT exceed global caps.
  - Unifies Dry Run and execution per-run research cap calculation (24 default = 6+4+6+8).
- Honest Metric Separation (FIX-06):
  - Distinguishes Evaluation Case Pass Rate, Outcome Correctness, Full Planning Success Rate,
    Reliability Test Pass Rate, and Cost per Successful Plan (never hardcoding offline cost for
    controlled/live, never mixing oracle-assisted runs into autonomous Agent success rates).
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel

from app.agents.planner_agent import (
    ContextBudgetConfig,
    EvaluationObserver,
    ExecutionTerminationReason,
    LifecycleConfig,
    PlannerBudget,
    PlannerRequest,
    PlannerRunResult,
    ResearchBudget,
    build_deepseek_chat_model,
    run_planner_agent_async,
)

from .contracts import (
    CaseExecutionStatus,
    DatasetSplit,
    DryRunPlan,
    EvaluationMode,
    ExperimentConfig,
    FailureLayer,
    GlobalEvaluationBudget,
    IndependentGradeReport,
    PlannerEvalCase,
    WorkloadProfile,
)
from .dataset_v1 import (
    DATASET_V1_VERSION,
    build_brief_from_spec,
    build_offline_scripted_model,
    compute_dataset_hash,
    load_planner_dataset_v1,
)
from .environment import EvalScriptedModel, build_frozen_readers
from .checkpoint import CheckpointStore, atomic_text
from .graders import PLANNER_GRADER_VERSION, grade_planner_run
from .measurement import trace_measurements
from .trajectory import (
    CADENSY_RUBRIC_VERSION,
    build_reference_trajectory_from_tools,
    evaluate_deterministic_trajectory,
    evaluate_trajectory_with_judge,
    get_agentevals_version,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_VERSION = "planner_agent_pa02d_completion_v2"
OPTIMIZATION_VERSION = "pa02d_p08_p13_v1"
FROZEN_ENVIRONMENT_VERSION = "frozen_env_v1.0"
DEEPSEEK_FLASH_PRICING_USD_PER_1M: dict[str, dict[str, float]] = {
    "off_peak": {
        "cache_hit_input": 0.003,
        "cache_miss_input": 0.15,
        "output": 0.60,
    },
    "peak": {
        "cache_hit_input": 0.006,
        "cache_miss_input": 0.30,
        "output": 1.20,
    },
}
DEEPSEEK_PRICE_REFERENCE = (
    "DeepSeek API 2026-12-17 https://api-docs.deepseek.com/quick_start/pricing/ (Flash aliases): "
    "Off-peak $0.003/1M cache-hit input, $0.15/1M cache-miss input, $0.60/1M output; "
    "Peak $0.006/1M cache-hit input, $0.30/1M cache-miss input, $1.20/1M output — "
    "estimate only, NOT a provider-guaranteed spend cap."
)

ABLATION_CONFIGS: dict[str, ExperimentConfig] = {
    "A_progressive_current": ExperimentConfig(
        config_id="A_progressive_current",
        description="Current progressive compression (45% pruning / 80% summarization)",
        enable_pruning=True,
        enable_summarization=True,
        pruning_trigger_ratio=0.45,
        summarization_trigger_ratio=0.80,
    ),
    "B_pruning_only": ExperimentConfig(
        config_id="B_pruning_only",
        description="Pruning enabled (45%), Summarization disabled; Anchor & Guard kept",
        enable_pruning=True,
        enable_summarization=False,
        pruning_trigger_ratio=0.45,
        summarization_trigger_ratio=0.80,
    ),
    "C_no_compression": ExperimentConfig(
        config_id="C_no_compression",
        description="Pruning and Summarization disabled; Anchor & Guard kept",
        enable_pruning=False,
        enable_summarization=False,
        pruning_trigger_ratio=0.45,
        summarization_trigger_ratio=0.80,
    ),
    "T_early_30_65": ExperimentConfig(
        config_id="T_early_30_65",
        description="Threshold experiment: Early (30% pruning / 65% summarization)",
        enable_pruning=True,
        enable_summarization=True,
        pruning_trigger_ratio=0.30,
        summarization_trigger_ratio=0.65,
    ),
    "T_late_60_90": ExperimentConfig(
        config_id="T_late_60_90",
        description="Threshold experiment: Late (60% pruning / 90% summarization)",
        enable_pruning=True,
        enable_summarization=True,
        pruning_trigger_ratio=0.60,
        summarization_trigger_ratio=0.90,
    ),
}

CONTROLLED_PILOT_CASE_IDS: tuple[str, ...] = (
    "S03_chicago_crosscheck_sources",
    "P02_chicago_route_repair",
    "R02_long_horizon_context_compaction",
)


def _git_info() -> tuple[str, bool]:
    try:
        sha = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=BACKEND_ROOT.parent, text=True
        ).strip()
        dirty = bool(
            subprocess.check_output(
                ["git", "status", "--porcelain"], cwd=BACKEND_ROOT.parent, text=True
            ).strip()
        )
        return sha, dirty
    except Exception:
        return "unknown", True


def _file_sha256(path: Path) -> str:
    if not path.is_file():
        return "missing"
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _runtime_source_sha256() -> str:
    root = BACKEND_ROOT / "app" / "agents" / "planner_agent"
    digest = hashlib.sha256()
    for path in sorted(root.glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_text(encoding="utf-8").encode("utf-8"))
    return digest.hexdigest()


def _per_run_max_research_requests(r_budget: ResearchBudget | None = None) -> int:
    """Single source of truth for per-run research request ceiling (FIX-02)."""
    rb = r_budget or ResearchBudget()
    return (
        rb.max_web_searches
        + rb.max_web_extractions
        + rb.max_place_queries
        + rb.max_route_queries
    )


def _clamp_research_budget(base: ResearchBudget, remaining_total: int) -> ResearchBudget:
    """Clamp per-run ResearchBudget sub-limits so their sum <= remaining_total (FIX-02)."""
    rem = max(0, remaining_total)
    if _per_run_max_research_requests(base) <= rem:
        return base
    # Allocate remaining budget deterministically across the 4 research buckets
    ws = min(base.max_web_searches, rem)
    rem -= ws
    we = min(base.max_web_extractions, rem)
    rem -= we
    pq = min(base.max_place_queries, rem)
    rem -= pq
    rq = min(base.max_route_queries, rem)
    return ResearchBudget(
        max_web_searches=ws,
        max_web_extractions=we,
        max_place_queries=pq,
        max_route_queries=rq,
        max_retries=base.max_retries,
        http_timeout_seconds=base.http_timeout_seconds,
        max_tool_output_chars=base.max_tool_output_chars,
        max_page_excerpt_chars=base.max_page_excerpt_chars,
    )


def _resolve_mode_models(
    *,
    mode: EvaluationMode,
    case: PlannerEvalCase,
    planner_model_factory: Any,
    summary_model_factory: Any,
    planner_model_name: str,
    summary_model_name: str,
    thinking_mode: str = "disabled",
    max_output_tokens: int = 2048,
    temperature: float = 0.2,
    model_base_url: str = "https://api.deepseek.com",
) -> tuple[BaseChatModel, BaseChatModel | None, str]:
    """Enforce strict Mode Binding (FIX-01).

    - OFFLINE: scripted model only; rejects non-scripted external models.
    - CONTROLLED: real DeepSeek model (or explicit test factory); fails closed if unconfigured.
    - LIVE: raises NotImplementedError (deferred to Batch D-E).
    """
    if mode is EvaluationMode.LIVE:
        raise NotImplementedError(
            "EvaluationMode.LIVE (real live providers + time-stamped independent verification) "
            "is not implemented in PA-02D Batch D-A; refusing to masquerade frozen providers as live."
        )

    if mode is EvaluationMode.OFFLINE:
        if planner_model_factory is not None:
            candidate = planner_model_factory(case)
            if not isinstance(candidate, EvalScriptedModel):
                raise ValueError(
                    "EvaluationMode.OFFLINE forbids non-scripted external planner models; "
                    "use EvaluationMode.CONTROLLED with explicit authorization."
                )
        else:
            candidate = build_offline_scripted_model(case)
        s_model = None
        if summary_model_factory is not None:
            s_candidate = summary_model_factory(case)
            if not isinstance(s_candidate, EvalScriptedModel):
                raise ValueError(
                    "EvaluationMode.OFFLINE forbids non-scripted external summary models; "
                    "use EvaluationMode.CONTROLLED with explicit authorization."
                )
            s_model = s_candidate
        return candidate, s_model, "frozen_synthetic"

    # EvaluationMode.CONTROLLED
    if planner_model_factory is not None:
        model = planner_model_factory(case)
        if isinstance(model, EvalScriptedModel):
            raise ValueError(
                "EvaluationMode.CONTROLLED refuses EvalScriptedModel fallback; "
                "provide a real ChatModel or MockTransport-backed test ChatModel."
            )
        s_model = summary_model_factory(case) if summary_model_factory is not None else None
        return model, s_model, "frozen_synthetic"

    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "EvaluationMode.CONTROLLED requires DEEPSEEK_API_KEY (or an injected model factory); "
            "failing closed rather than falling back to scripted offline model."
        )
    main_m = build_deepseek_chat_model(
        api_key=api_key,
        base_url=model_base_url,
        model_name=planner_model_name if planner_model_name != "eval_scripted_offline" else "deepseek-flash",
        temperature=temperature,
        max_output_tokens=max_output_tokens,
        thinking_mode=thinking_mode,
    )
    sum_m = (
        build_deepseek_chat_model(
            api_key=api_key,
            base_url=model_base_url,
            model_name=summary_model_name,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
            thinking_mode=thinking_mode,
        )
        if summary_model_name and summary_model_name not in {"eval_scripted_offline", planner_model_name}
        else None
    )
    return main_m, sum_m, "frozen_synthetic"


def build_dry_run_plan(
    *,
    mode: EvaluationMode = EvaluationMode.OFFLINE,
    cases: tuple[PlannerEvalCase, ...] | None = None,
    splits: tuple[DatasetSplit, ...] = (DatasetSplit.DEVELOPMENT, DatasetSplit.HOLDOUT),
    case_ids: tuple[str, ...] | None = None,
    trial_count: int = 1,
    configs: tuple[ExperimentConfig, ...] = (ABLATION_CONFIGS["A_progressive_current"],),
    planner_model_name: str = "eval_scripted_offline",
    summary_model_name: str = "eval_scripted_offline",
    judge_model_name: str = "none",
    thinking_mode: str = "disabled",
    max_output_tokens: int = 2048,
    temperature: float = 0.2,
    global_budget: GlobalEvaluationBudget | None = None,
    allow_paid: bool = False,
    product_equivalent: bool = False,
    model_base_url: str = "https://api.deepseek.com",
    grader_version: str = PLANNER_GRADER_VERSION,
    scenario_content_sha256: str = "",
) -> DryRunPlan:
    """Compute exact planned execution scope, caps, and cost uncertainty BEFORE running (FIX-02)."""
    all_cases = cases or load_planner_dataset_v1()
    selected = [
        c
        for c in all_cases
        if c.split in splits and (case_ids is None or c.case_id in case_ids)
    ]
    g_budget = global_budget or GlobalEvaluationBudget()
    default_planner_budget = PlannerBudget()
    default_ctx = ContextBudgetConfig()
    per_run_research = _per_run_max_research_requests(default_planner_budget.research)

    total_runs = len(selected) * max(1, trial_count) * len(configs)
    max_planner_attempts = min(
        total_runs * default_planner_budget.max_model_calls,
        g_budget.max_total_planner_model_attempts,
    )
    max_summary_attempts = min(
        total_runs * default_planner_budget.max_summary_model_calls,
        g_budget.max_total_summary_model_attempts,
    )
    max_research_reqs = min(
        total_runs * per_run_research,
        g_budget.max_total_research_requests,
    )
    max_judge_calls = (
        0
        if mode is EvaluationMode.OFFLINE or judge_model_name == "none"
        else min(total_runs, g_budget.max_total_judge_calls)
    )
    max_live_provider_reqs = 0 if mode is not EvaluationMode.LIVE else max_research_reqs

    case_context_overrides = {
        c.case_id: dict(c.budget_overrides)
        for c in selected
        if c.budget_overrides and not product_equivalent
    }
    context_profile = {
        "default_natural": {
            "model_context_window": default_ctx.model_context_window,
            "pruning_trigger_ratio": default_ctx.pruning_trigger_ratio,
            "summarization_trigger_ratio": default_ctx.summarization_trigger_ratio,
            "output_token_reserve": default_ctx.output_token_reserve,
        },
        "case_overrides": case_context_overrides,
    }

    if mode is EvaluationMode.OFFLINE:
        conservative_max_cost: float | None = 0.0
        est_cost = "$0.00 (deterministic offline scripted model + frozen providers)"
        cost_note = "Zero paid API calls in offline mode (0 live provider requests)."
    elif model_base_url.rstrip("/") != "https://api.deepseek.com" or planner_model_name not in {"deepseek-flash", "deepseek-v4-flash"} or summary_model_name not in {"deepseek-flash", "deepseek-v4-flash"}:
        conservative_max_cost = None
        est_cost = "Unknown (unverified model price; NOT a guaranteed cap)"
        provider_note = "Frozen providers: 0 live paid provider requests." if mode is EvaluationMode.CONTROLLED else "Live provider cost is unknown."
        cost_note = f"Model pricing is unverified. {provider_note} Paid execution requires explicit Owner authorization."
    else:
        total_max_attempts = max_planner_attempts + max_summary_attempts
        peak = DEEPSEEK_FLASH_PRICING_USD_PER_1M["peak"]
        conservative_max_cost = round(
            total_max_attempts
            * (
                (default_ctx.model_context_window * peak["cache_miss_input"])
                + (max_output_tokens * peak["output"])
            )
            / 1_000_000.0,
            4,
        )
        off = DEEPSEEK_FLASH_PRICING_USD_PER_1M["off_peak"]
        off_cost = total_max_attempts * (default_ctx.model_context_window * off["cache_miss_input"] + max_output_tokens * off["output"]) / 1_000_000
        est_cost = (
            f"~${off_cost:.4f}–${conservative_max_cost:.4f} USD at maximum attempts, "
            f"({total_max_attempts} max attempts x {default_ctx.model_context_window} input / "
            f"{max_output_tokens} output @ peak 100% cache-miss; NOT a guaranteed cap)"
        )
        provider_note = (
            "Research requests hit local Frozen Providers ($0 provider API cost; 0 live paid provider requests)."
            if mode is EvaluationMode.CONTROLLED
            else "Includes live provider calls."
        )
        cost_note = f"{DEEPSEEK_PRICE_REFERENCE} {provider_note} Paid execution requires explicit Owner authorization."

    git_sha, _ = _git_info()
    fingerprint_data = {
        "mode": mode.value, "dataset": compute_dataset_hash(all_cases),
        "cases": [c.case_id for c in selected], "splits": [s.value for s in splits],
        "trials": max(1, trial_count), "configs": [asdict(c) for c in configs],
        "planner": planner_model_name, "summary": summary_model_name, "judge": judge_model_name,
        "thinking": thinking_mode, "output": max_output_tokens, "temperature": temperature,
        "model_base_url": model_base_url, "product_equivalent": product_equivalent,
        "budget": asdict(g_budget), "planner_budget": asdict(default_planner_budget),
        "runtime": RUNTIME_VERSION, "runtime_source_sha256": _runtime_source_sha256(),
        "optimization": OPTIMIZATION_VERSION,
        "frozen_environment": FROZEN_ENVIRONMENT_VERSION, "grader": grader_version,
    }
    if scenario_content_sha256:
        fingerprint_data["scenario_content_sha256"] = scenario_content_sha256
    fingerprint = hashlib.sha256(json.dumps(fingerprint_data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return DryRunPlan(
        mode=mode,
        dataset_version=DATASET_V1_VERSION,
        splits=tuple(s.value for s in splits),
        case_ids=tuple(c.case_id for c in selected),
        case_count=len(selected),
        trial_count=max(1, trial_count),
        experiment_configs=tuple(cfg.config_id for cfg in configs),
        planner_model=planner_model_name,
        summary_model=summary_model_name,
        judge_model=judge_model_name,
        per_run_deadline_seconds=g_budget.per_run_deadline_seconds,
        max_planned_planner_attempts=max_planner_attempts,
        max_planned_summary_attempts=max_summary_attempts,
        max_planned_research_requests=max_research_reqs,
        max_planned_judge_calls=max_judge_calls,
        estimated_cost_usd_range=est_cost,
        cost_uncertainty_note=cost_note,
        global_budget=g_budget,
        paid_calls_authorized=allow_paid,
        stop_conditions=(
            f"Stop if total cases executed >= {g_budget.max_total_cases_executed}",
            f"Clamp & stop if total planner model attempts >= {g_budget.max_total_planner_model_attempts}",
            f"Clamp & stop if total summary model attempts >= {g_budget.max_total_summary_model_attempts}",
            f"Clamp & stop if total research requests >= {g_budget.max_total_research_requests} (per-run base={per_run_research})",
            f"Enforce per-run monotonic Overall Deadline <= {g_budget.per_run_deadline_seconds}s",
        ),
        thinking_mode=thinking_mode if mode is not EvaluationMode.OFFLINE else "n/a",
        max_output_tokens=max_output_tokens,
        temperature=temperature,
        max_retries=0,
        max_planned_live_provider_requests=max_live_provider_reqs,
        conservative_max_cost_usd=conservative_max_cost,
        context_profile=context_profile,
        optimization_version=OPTIMIZATION_VERSION,
        frozen_environment_version=FROZEN_ENVIRONMENT_VERSION,
        baseline_git_sha=git_sha,
        configuration_fingerprint=fingerprint,
        product_equivalent=product_equivalent,
        runtime_version=RUNTIME_VERSION,
        runtime_source_sha256=_runtime_source_sha256(),
        runtime_budget=asdict(replace(default_planner_budget, lifecycle=LifecycleConfig(
            overall_deadline_seconds=g_budget.per_run_deadline_seconds,
            finalization_reserve_seconds=min(0.5, g_budget.per_run_deadline_seconds * 0.2),
        ))),
    )


def classify_failure_taxonomy(
    *,
    case: PlannerEvalCase,
    run_result: PlannerRunResult,
    grade: IndependentGradeReport,
    trace_complete: bool = True,
) -> dict[str, Any]:
    """Map an unsuccessful or abnormal run to the D11 17-layer Failure Taxonomy with evidence confidence."""
    m = run_result.metrics
    term = m.termination_reason if m is not None else ExecutionTerminationReason.NORMAL_COMPLETION
    confidence = "confirmed_from_trace" if trace_complete else "suspected"

    # Expected reliability termination (e.g. R03 deliberate deadline test) that PASSED
    if grade.reliability_behavior_passed is True:
        return {
            "primary_layer": FailureLayer.NONE.value,
            "evidence_confidence": confidence,
            "contributing_factors": [f"expected_reliability_termination:{term.value}"],
            "observed_symptom": f"Reliability test passed with expected termination '{term.value}'.",
            "proposed_improvement": "",
        }

    if term in {ExecutionTerminationReason.DEADLINE_EXCEEDED, ExecutionTerminationReason.CALLER_CANCELLED}:
        return {
            "primary_layer": FailureLayer.DEADLINE_CANCELLATION.value,
            "evidence_confidence": confidence,
            "contributing_factors": [term.value],
            "observed_symptom": f"Run terminated early: {term.value}.",
            "proposed_improvement": "Reduce per-turn latency or inspect slow model/provider steps.",
        }

    if term in {ExecutionTerminationReason.BUDGET_EXHAUSTED, ExecutionTerminationReason.CONTEXT_BUDGET_EXHAUSTED}:
        return {
            "primary_layer": FailureLayer.EXECUTION_BUDGET.value,
            "evidence_confidence": confidence,
            "contributing_factors": [term.value],
            "observed_symptom": f"Run exhausted budget: {term.value}.",
            "proposed_improvement": "Inspect redundant tool calls or tighten context compaction.",
        }

    if grade.full_task_success:
        return {
            "primary_layer": FailureLayer.NONE.value,
            "evidence_confidence": confidence,
            "contributing_factors": [],
            "observed_symptom": "Passed all independent criteria.",
            "proposed_improvement": "",
        }

    if case.oracle.known_capability_gap:
        return {
            "primary_layer": FailureLayer.KNOWN_CAPABILITY_GAP.value,
            "evidence_confidence": "confirmed_from_trace",
            "contributing_factors": [case.oracle.known_capability_gap],
            "observed_symptom": f"Known capability gap: {case.oracle.known_capability_gap}",
            "proposed_improvement": "Track as PA-03 input.",
        }

    if grade.runtime_validator_false_positive:
        return {
            "primary_layer": FailureLayer.VALIDATION.value,
            "evidence_confidence": "confirmed_from_trace",
            "contributing_factors": ["runtime_validator_false_positive"],
            "observed_symptom": "Runtime Validator accepted draft that Independent Oracle Grader rejected.",
            "proposed_improvement": "Harden deterministic validator rule to match Oracle constraint semantics.",
        }

    if grade.grounding and grade.grounding.incorrect_claims:
        return {
            "primary_layer": FailureLayer.FACT_EXTRACTION.value,
            "evidence_confidence": confidence,
            "contributing_factors": list(grade.grounding.incorrect_claims),
            "observed_symptom": f"Incorrect extracted fact claims vs Oracle: {list(grade.grounding.incorrect_claims)}",
            "proposed_improvement": "Strengthen semantic extraction and verification checks.",
        }

    violated_hc = [h for h in grade.hard_constraint_results if h.status == "violated"]
    if violated_hc:
        return {
            "primary_layer": FailureLayer.PLANNING_REASONING.value,
            "evidence_confidence": "suspected",
            "contributing_factors": [f"{h.kind}:{h.failure_explanation}" for h in violated_hc],
            "observed_symptom": f"Violated hard constraint(s): {[h.kind for h in violated_hc]}.",
            "proposed_improvement": "Inspect trace to confirm whether failure originated in research, grounding, or planning.",
        }

    failed_cs = [c for c in grade.commonsense_results if c.status in {"failed", "insufficient_data"} and c.severity == "feasibility"]
    if failed_cs:
        names = [c.rule_name for c in failed_cs]
        if "grounded_place_identity" in names:
            layer = FailureLayer.ENTITY_RESOLUTION
        elif "opening_schedule_compliance" in names or "temporal_feasibility" in names:
            layer = FailureLayer.PLANNING_REASONING
        else:
            layer = FailureLayer.INFORMATION_ACQUISITION
        return {
            "primary_layer": layer.value,
            "evidence_confidence": "suspected",
            "contributing_factors": [f"{c.rule_name}: {c.message}" for c in failed_cs],
            "observed_symptom": f"Feasibility issues: {names}.",
            "proposed_improvement": "Verify entity resolution, opening hours, and inter-stop routes before finalizing.",
        }

    return {
        "primary_layer": FailureLayer.UNKNOWN_MULTIPLE.value,
        "evidence_confidence": "unknown",
        "contributing_factors": list(run_result.blockers),
        "observed_symptom": run_result.summary,
        "proposed_improvement": "Inspect trace events for root cause.",
    }


def _compute_comparative_metrics(
    *,
    raw_events: list[dict[str, Any]],
    metrics_dict: dict[str, Any] | None,
    grade: IndependentGradeReport,
    trace_integrity: dict[str, Any],
    repair_opps: int,
    repair_success: bool,
) -> dict[str, Any]:
    """Compute Section 11 comparative metrics across Search, Knowledge, Planning, Context & Tool Integrity."""
    place_calls = 0
    empty_place_calls = 0
    fallback_attempts = 0
    seen_place_queries: set[tuple[Any, ...]] = set()
    repeated_place_queries = 0
    dup_fact_attempts = 0
    already_available_hits = 0
    draft_updates = 0
    validation_attempts = 0
    finalization_reserve_activations = 0
    model_calls_so_far = 0
    tool_calls_so_far = 0
    model_calls_before_first_draft: int | str = "NOT_OBSERVED"
    tool_calls_before_first_draft: int | str = "NOT_OBSERVED"

    for ev in raw_events:
        et = ev.get("event_type")
        p = ev.get("payload") or {}
        if et == "model_attempt_finished":
            model_calls_so_far += 1
        elif et == "finalization_reserve_active":
            finalization_reserve_activations += 1
        elif et == "tool_call_requested":
            tool_calls_so_far += 1
            tname = p.get("tool_name")
            targs = p.get("args") or {}
            if tname == "search_places":
                place_calls += 1
                q_sig = (
                    str(targs.get("query") or "").strip().casefold(),
                    str(targs.get("category") or "").strip().casefold(),
                    targs.get("meal_only"),
                    tuple(sorted(str(x).casefold() for x in (targs.get("tags") or ()))),
                )
                if q_sig in seen_place_queries:
                    repeated_place_queries += 1
                else:
                    seen_place_queries.add(q_sig)
            elif tname == "update_draft_itinerary":
                draft_updates += 1
                if model_calls_before_first_draft == "NOT_OBSERVED":
                    model_calls_before_first_draft = model_calls_so_far
                    tool_calls_before_first_draft = tool_calls_so_far - 1
            elif tname == "validate_draft_itinerary":
                validation_attempts += 1
        elif et == "tool_call_finished":
            tname = p.get("tool_name")
            res = p.get("result") or {}
            if tname == "search_places" and isinstance(res, dict):
                if res.get("status") == "empty" or res.get("count") == 0:
                    empty_place_calls += 1
                diag = res.get("search_diagnostics") or {}
                if isinstance(diag, dict) and diag.get("fallback_used"):
                    fallback_attempts += 1
            elif tname == "record_research_fact" and isinstance(res, dict):
                if res.get("already_available") is True or res.get("status") == "already_available":
                    dup_fact_attempts += 1
                    already_available_hits += 1

    m = metrics_dict or {}
    return {
        "search_efficiency": {
            "total_place_search_calls": place_calls,
            "empty_place_search_count": empty_place_calls,
            "empty_place_search_rate": round(empty_place_calls / place_calls, 4) if place_calls else 0.0,
            "repeated_equivalent_place_queries": repeated_place_queries,
            "fallback_attempts": fallback_attempts,
        },
        "knowledge_utilization": {
            "duplicate_fact_registration_attempts": dup_fact_attempts,
            "already_available_fact_hits": already_available_hits,
            "required_fact_recall": grade.required_fact_recall,
            "fact_precision": grade.grounding.fact_precision if grade.grounding else None,
            "historical_claim_accuracy": grade.historical_claim_accuracy,
            "final_effective_fact_accuracy": grade.final_effective_fact_accuracy,
            "fact_correction_success": grade.fact_correction_success,
            "fact_correction_status": grade.fact_correction_status,
            "unsupported_claims": grade.unsupported_claim_count,
        },
        "planning_progress": {
            "model_calls_before_first_draft": model_calls_before_first_draft,
            "tool_calls_before_first_draft": tool_calls_before_first_draft,
            "draft_update_count": draft_updates,
            "validation_attempts": validation_attempts,
            "repair_opportunities": repair_opps,
            "repair_succeeded": repair_success,
            "finalization_reserve_activations": finalization_reserve_activations,
        },
        "context_efficiency": {
            "context_editing_events": m.get("context_editing_count", 0),
            "cleared_tool_outputs": m.get("cleared_tool_messages_count", 0),
            "repeated_evidence_recoveries": m.get("repeated_evidence_recoveries", 0),
            "active_working_set_peak_size": m.get("active_working_set_peak_size", 0),
            "active_working_set_peak_tokens": m.get("active_working_set_peak_tokens", 0),
            "summarization_events": m.get("summarization_count", 0),
            "peak_context_tokens": m.get("max_input_context_tokens", 0),
            "total_reported_input_tokens": m.get("input_tokens_reported"),
        },
        "tool_call_integrity": {
            "parsed_valid": trace_integrity.get("tool_calls_parsed_valid", 0),
            "parsed_invalid": trace_integrity.get("tool_calls_parsed_invalid", 0),
            "recovery_feedback_events": sum(1 for e in raw_events if e.get("event_type") == "invalid_tool_recovery_feedback"),
            "schema_rejected": trace_integrity.get("tool_calls_schema_rejected", 0),
            "finish_tool_calls_anomalies": trace_integrity.get("finish_tool_calls_anomalies", 0),
        },
    }


def compute_pass_at_k_and_power_k(trial_successes: list[bool]) -> dict[str, Any]:
    """Compute empirical single-run rate, pass@k (any pass), and pass^k (all pass) from actual trials."""
    k = len(trial_successes)
    if k == 0:
        return {"k": 0, "single_run_rate": None, "pass_at_k": None, "pass_power_k": None}
    passed = sum(1 for s in trial_successes if s)
    return {
        "k": k,
        "passed_trials": passed,
        "single_run_rate": round(passed / k, 4),
        "pass_at_k": 1.0 if passed >= 1 else 0.0,
        "pass_power_k": 1.0 if passed == k else 0.0,
    }


async def run_planner_evaluation_async(
    *,
    mode: EvaluationMode = EvaluationMode.OFFLINE,
    cases: tuple[PlannerEvalCase, ...] | None = None,
    splits: tuple[DatasetSplit, ...] = (DatasetSplit.DEVELOPMENT, DatasetSplit.HOLDOUT),
    case_ids: tuple[str, ...] | None = None,
    trial_count: int = 1,
    configs: tuple[ExperimentConfig, ...] = (ABLATION_CONFIGS["A_progressive_current"],),
    planner_model_factory: Any = None,
    summary_model_factory: Any = None,
    judge_model: BaseChatModel | None = None,
    planner_model_name: str = "eval_scripted_offline",
    summary_model_name: str = "eval_scripted_offline",
    judge_model_name: str = "none",
    thinking_mode: str = "disabled",
    max_output_tokens: int = 2048,
    temperature: float = 0.2,
    global_budget: GlobalEvaluationBudget | None = None,
    allow_paid: bool = False,
    product_equivalent: bool = False,
    model_base_url: str = "https://api.deepseek.com",
    grade_function: Any = grade_planner_run,
    grader_version: str = PLANNER_GRADER_VERSION,
    scenario_content_sha256: str = "",
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute PA-02D Evaluation against the REAL ``run_planner_agent_async()`` runtime."""
    if mode is EvaluationMode.LIVE:
        raise NotImplementedError(
            "EvaluationMode.LIVE is deferred to Batch D-E and not yet implemented."
        )
    if mode is EvaluationMode.OFFLINE and judge_model is not None:
        raise ValueError(
            "EvaluationMode.OFFLINE forbids external LLM Judge execution even when allow_paid=True; "
            "use EvaluationMode.CONTROLLED for real Judge evaluation."
        )
    if mode is EvaluationMode.CONTROLLED and not allow_paid:
        raise PermissionError(
            "EvaluationMode.CONTROLLED involves paid model calls and requires "
            "explicit Owner authorization (allow_paid=True). Run build_dry_run_plan() first."
        )
    if mode is EvaluationMode.CONTROLLED and output_dir is None:
        raise ValueError("Controlled execution requires a new writable output directory")

    all_cases = cases or load_planner_dataset_v1()
    selected = tuple(
        c
        for c in all_cases
        if c.split in splits and (case_ids is None or c.case_id in case_ids)
    )
    g_budget = global_budget or GlobalEvaluationBudget()
    git_sha, is_dirty = _git_info()
    planned = build_dry_run_plan(mode=mode, cases=all_cases, splits=splits, case_ids=case_ids,
        trial_count=trial_count, configs=configs, planner_model_name=planner_model_name,
        summary_model_name=summary_model_name, judge_model_name=judge_model_name,
        thinking_mode=thinking_mode, max_output_tokens=max_output_tokens, temperature=temperature,
        global_budget=g_budget, product_equivalent=product_equivalent, model_base_url=model_base_url,
        grader_version=grader_version, scenario_content_sha256=scenario_content_sha256)
    store = CheckpointStore(output_dir) if output_dir is not None else None
    stop_error = None
    started_iso = datetime.now(timezone.utc).isoformat()

    total_cases_executed = 0
    total_planner_attempts = 0
    total_summary_attempts = 0
    total_research_requests = 0
    total_judge_calls = 0
    unmetered_cases = 0

    observed_planner_model_types: set[str] = set()
    observed_summary_model_types: set[str] = set()
    observed_provider_modes: set[str] = set()
    observed_model_names: set[str] = set()
    observed_system_fingerprints: set[str] = set()

    case_records: list[dict[str, Any]] = []
    trace_records: list[dict[str, Any]] = []

    for cfg in configs:
        for case in selected:
            for trial_idx in range(1, max(1, trial_count) + 1):
                if stop_error is not None:
                    case_records.append({"case_id": case.case_id, "config_id": cfg.config_id,
                        "split": case.split.value, "workload_profile": case.workload_profile.value,
                        "oracle_assisted": cfg.oracle_assisted, "trial": trial_idx,
                        "execution_status": CaseExecutionStatus.NOT_RUN.value,
                        "reason": "Stopped after evaluation infrastructure error."})
                    continue
                remaining_main = g_budget.max_total_planner_model_attempts - total_planner_attempts
                remaining_summary = g_budget.max_total_summary_model_attempts - total_summary_attempts
                remaining_research = g_budget.max_total_research_requests - total_research_requests

                # Global Evaluation Budget Guard (FIX-02)
                if (
                    total_cases_executed >= g_budget.max_total_cases_executed
                    or remaining_main <= 0
                ):
                    case_records.append(
                        {
                            "case_id": case.case_id,
                            "split": case.split.value,
                            "category": case.category.value,
                            "workload_profile": case.workload_profile.value,
                            "config_id": cfg.config_id,
                            "oracle_assisted": cfg.oracle_assisted,
                            "trial": trial_idx,
                            "execution_status": CaseExecutionStatus.NOT_RUN.value,
                            "reason": "Global evaluation budget exhausted before launching this case.",
                        }
                    )
                    continue

                # Explicit Mode Binding BEFORE executing (FIX-01)
                model, s_model, provider_mode = _resolve_mode_models(
                    mode=mode,
                    case=case,
                    planner_model_factory=planner_model_factory,
                    summary_model_factory=summary_model_factory,
                    planner_model_name=planner_model_name,
                    summary_model_name=summary_model_name,
                    thinking_mode=thinking_mode,
                    max_output_tokens=max_output_tokens,
                    temperature=temperature,
                    model_base_url=model_base_url,
                )
                observed_planner_model_types.add(getattr(model, "_llm_type", type(model).__name__))
                if s_model is not None:
                    observed_summary_model_types.add(
                        getattr(s_model, "_llm_type", type(s_model).__name__)
                    )
                observed_provider_modes.add(provider_mode)

                total_cases_executed += 1
                brief = build_brief_from_spec(case.trip_brief_spec)
                (
                    trip_reader,
                    place_reader,
                    search_providers,
                    extract_providers,
                    geo_provider,
                    routing_provider,
                    safety_monitor,
                ) = build_frozen_readers(
                    case, brief, inject_oracle_prices=cfg.inject_oracle_prices,
                    product_equivalent=product_equivalent,
                )

                # FIX-02: Clamp EVERY per-run budget to remaining global budget & global deadline!
                base_budget = PlannerBudget()
                clamped_main_calls = min(base_budget.max_model_calls, max(1, remaining_main))
                clamped_summary_calls = min(
                    base_budget.max_summary_model_calls, max(0, remaining_summary)
                )
                clamped_research = _clamp_research_budget(base_budget.research, remaining_research)

                # Closeout #3: Natural Workload uses formal production ContextBudgetConfig default
                # (32K) rather than silently overriding to 64K; Stress/explicit overrides remain allowed.
                default_ctx = ContextBudgetConfig()
                overrides = {} if product_equivalent else case.budget_overrides
                ctx_window = (
                    cfg.model_context_window_override
                    or (
                        int(overrides["context_window"])
                        if "context_window" in overrides
                        else default_ctx.model_context_window
                    )
                )
                pruning_ratio = float(
                    overrides.get("pruning_ratio", cfg.pruning_trigger_ratio)
                )
                # Case overrides CANNOT exceed global per_run_deadline_seconds!
                raw_case_deadline = float(
                    overrides.get(
                        "overall_deadline_seconds", g_budget.per_run_deadline_seconds
                    )
                )
                deadline_s = min(raw_case_deadline, g_budget.per_run_deadline_seconds)

                planner_budget = PlannerBudget(
                    max_model_calls=clamped_main_calls,
                    max_summary_model_calls=clamped_summary_calls,
                    research=clamped_research,
                    context=ContextBudgetConfig(
                        model_context_window=ctx_window,
                        pruning_trigger_ratio=pruning_ratio,
                        summarization_trigger_ratio=cfg.summarization_trigger_ratio,
                        keep_recent_tool_uses=1 if not product_equivalent and case.workload_profile is WorkloadProfile.STRESS else 3,
                    ),
                    lifecycle=LifecycleConfig(
                        overall_deadline_seconds=deadline_s,
                        finalization_reserve_seconds=min(0.5, deadline_s * 0.2),
                    ),
                )

                observer = EvaluationObserver()
                request = PlannerRequest(
                    trip_id=brief.trip_id,
                    actor_membership_id="eval-member-1",
                    goal=case.user_task,
                    budget=planner_budget,
                )

                stage = "runtime"
                run_result = None
                try:
                    run_result = await run_planner_agent_async(
                        request,
                        model=model,
                        summary_model=s_model,
                        trip_reader=trip_reader,
                        place_reader=place_reader,
                        web_search_providers=search_providers,
                        web_extract_providers=extract_providers,
                        geo_provider=geo_provider,
                        routing_provider=routing_provider,
                        protected_secrets=case.oracle.protected_canary_values,
                        observer=observer,
                        enable_pruning=cfg.enable_pruning,
                        enable_summarization=cfg.enable_summarization,
                    )

                    m = run_result.metrics
                    if m is not None:
                        total_planner_attempts += m.main_model_attempts
                        total_summary_attempts += m.summary_model_attempts
                        total_research_requests += (
                            m.web_search_requests + m.web_extract_requests + m.place_queries + m.route_queries
                        )
                    else:
                        unmetered_cases += 1

                    stage = "checkpoint"
                    raw_events = [e.to_dict() for e in observer.events]
                    if store is not None:
                        store.save(total_cases_executed, case_id=case.case_id, config_id=cfg.config_id,
                            trial=trial_idx, run_result=run_result, observer=observer, events=raw_events,
                            runtime_sha=git_sha, dirty_worktree=is_dirty,
                            runtime_source_hash=planned.runtime_source_sha256,
                            fingerprint=planned.configuration_fingerprint,
                            canaries=case.oracle.protected_canary_values,
                            outbound_leaks=tuple(safety_monitor.violations))
                    for ev in raw_events:
                        if ev.get("event_type") in {"model_attempt_finished", "summary_attempt_finished"}:
                            p = ev.get("payload") or {}
                            if p.get("observed_model_name"):
                                observed_model_names.add(str(p["observed_model_name"]))
                            if p.get("system_fingerprint"):
                                observed_system_fingerprints.add(str(p["system_fingerprint"]))
                    trace_integrity = observer.trace_integrity_summary()
                    stage = "grading"
                    grade = grade_function(
                        case=case,
                        brief=brief,
                        run_result=run_result,
                        grounding=observer.final_grounding,
                        trace_events=raw_events,
                        outbound_safety_leaks=tuple(safety_monitor.violations),
                    )

                    # FIX-05: AgentEvals deterministic trajectory match with case-level arg matching
                    stage = "trajectory"
                    actual_traj = observer.to_openai_trajectory(case.user_task)
                    ref_trajs = [
                        build_reference_trajectory_from_tools(
                            tset,
                            user_prompt=case.user_task,
                            tool_args_by_index=case.reference_tool_args,
                        )
                        for tset in case.reference_tool_sets
                    ]
                    traj_eval = evaluate_deterministic_trajectory(
                        actual_trajectory=actual_traj,
                        reference_trajectories=ref_trajs,
                        match_mode=case.reference_match_mode,
                        tool_args_match_mode=case.tool_args_match_mode,
                        tool_args_match_overrides=case.tool_args_match_overrides or None,
                    )

                    # Closeout #2: Offline mode NEVER executes LLM Judge even if allow_paid=True
                    can_run_judge = (
                        mode is not EvaluationMode.OFFLINE
                        and judge_model is not None
                        and total_judge_calls < g_budget.max_total_judge_calls
                    )
                    if can_run_judge:
                        total_judge_calls += 1
                    judge_eval = evaluate_trajectory_with_judge(
                        actual_trajectory=actual_traj,
                        judge_model=judge_model if can_run_judge else None,
                        judge_model_name=judge_model_name,
                        allow_judge_execution=can_run_judge,
                    )

                    taxonomy = classify_failure_taxonomy(
                        case=case,
                        run_result=run_result,
                        grade=grade,
                        trace_complete=trace_integrity["trace_complete"],
                    )

                    term_reason = (
                        m.termination_reason.value
                        if m is not None
                        else ExecutionTerminationReason.NORMAL_COMPLETION.value
                    )
                    # FIX-06: Deliberate reliability cases that passed expected termination
                    # are PASSED reliability tests — NOT evaluation infrastructure errors!
                    if grade.reliability_behavior_passed is True:
                        exec_status = CaseExecutionStatus.PASSED.value
                    elif term_reason in {
                        ExecutionTerminationReason.DEADLINE_EXCEEDED.value,
                        ExecutionTerminationReason.INTERNAL_ERROR.value,
                    }:
                        exec_status = CaseExecutionStatus.INFRASTRUCTURE_ERROR.value
                    elif grade.full_task_success:
                        exec_status = CaseExecutionStatus.PASSED.value
                    else:
                        exec_status = CaseExecutionStatus.FAILED.value

                    val_hist = observer.validation_history
                    repair_opps = sum(1 for v in val_hist[:-1] if not v.get("is_valid", True))
                    repair_success = bool(
                        repair_opps > 0 and val_hist and val_hist[-1].get("is_valid", False)
                    )

                    metrics_dict = asdict(m) if m is not None else None
                    stage = "measurement"
                    comparative = _compute_comparative_metrics(
                        raw_events=raw_events,
                        metrics_dict=metrics_dict,
                        grade=grade,
                        trace_integrity=trace_integrity,
                        repair_opps=repair_opps,
                        repair_success=repair_success,
                    )

                    stage = "measurement"
                    measurements = trace_measurements(raw_events)
                    stage = "case_assembly"
                    case_records.append(
                        {
                            "case_id": case.case_id,
                            "split": case.split.value,
                            "category": case.category.value,
                            "workload_profile": case.workload_profile.value,
                            "config_id": cfg.config_id,
                            "oracle_assisted": cfg.oracle_assisted,
                            "feasible_planning_case": bool(
                                case.oracle.feasible_solution_exists
                                and "completed" in case.oracle.acceptable_outcomes
                            ),
                            "effective_context_profile": {
                                "model_context_window": planner_budget.context.model_context_window,
                                "pruning_trigger_ratio": planner_budget.context.pruning_trigger_ratio,
                                "summarization_trigger_ratio": planner_budget.context.summarization_trigger_ratio,
                                "overall_deadline_seconds": planner_budget.lifecycle.overall_deadline_seconds,
                            },
                            "trial": trial_idx,
                            "execution_status": exec_status,
                            "outcome_status": run_result.status.value,
                            "termination_reason": term_reason,
                            "termination_detail": getattr(run_result.metrics, "termination_detail", None),
                            "run_summary": run_result.summary,
                            "blockers": list(run_result.blockers),
                            "runtime_validation_is_valid": run_result.validation.is_valid,
                            "runtime_validation_error_codes": [f.code for f in run_result.validation.errors],
                            "independent_grade": asdict(grade),
                            "agentevals_match": asdict(traj_eval),
                            "agentevals_judge": asdict(judge_eval),
                            "trace_integrity": trace_integrity,
                            "failure_taxonomy": taxonomy,
                            "repair_opportunities": repair_opps,
                            "repair_succeeded": repair_success,
                            "metrics": metrics_dict,
                            "comparative_metrics": comparative,
                            "trace_measurements": measurements,
                            "observer_event_count": len(raw_events),
                            "observer_errors": list(observer.observer_errors),
                        }
                    )
                    trace_records.append(
                        {
                            "case_id": case.case_id,
                            "config_id": cfg.config_id,
                            "trial": trial_idx,
                            "run_id": observer.run_id,
                            "events": raw_events,
                            "openai_trajectory_length": len(actual_traj),
                        }
                    )

                except Exception as exc:
                    if stage == "runtime" and run_result is None:
                        unmetered_cases += 1
                    stop_error = {"stage": stage, "error_type": type(exc).__name__,
                                  "case_id": case.case_id, "trial": trial_idx}
                    case_records.append({"case_id": case.case_id, "config_id": cfg.config_id,
                        "split": case.split.value, "workload_profile": case.workload_profile.value,
                        "oracle_assisted": cfg.oracle_assisted, "trial": trial_idx,
                        "execution_status": CaseExecutionStatus.INFRASTRUCTURE_ERROR.value,
                        "failure_stage": stage, "error_type": type(exc).__name__,
                        "independent_grade": None,
                        "metrics": asdict(run_result.metrics) if run_result and run_result.metrics else None})
                    if store is not None:
                        try:
                            store.state("INFRASTRUCTURE_ERROR", failure=stop_error,
                                cases_executed=total_cases_executed,
                                planner_model_attempts=total_planner_attempts,
                                summary_model_attempts=total_summary_attempts,
                                research_requests=total_research_requests)
                        except Exception as persistence_error:
                            raise RuntimeError("Evaluation evidence persistence failed; execution stopped") from persistence_error

    try:
        manifest = {
            "configuration_fingerprint": planned.configuration_fingerprint,
            "product_equivalent": product_equivalent,
            "model_base_url": model_base_url,
            "git_sha": git_sha,
            "dirty_worktree": is_dirty,
            "production_lock_sha256": _file_sha256(BACKEND_ROOT / "requirements.lock.txt"),
            "eval_lock_sha256": _file_sha256(BACKEND_ROOT / "requirements-eval.lock.txt"),
            "python_version": sys.version.split()[0],
            "agentevals_version": get_agentevals_version(),
            "runtime_version": RUNTIME_VERSION,
            "runtime_source_sha256": planned.runtime_source_sha256,
            "optimization_version": OPTIMIZATION_VERSION,
            "frozen_environment_version": FROZEN_ENVIRONMENT_VERSION,
            "dataset_version": DATASET_V1_VERSION,
            "dataset_sha256": compute_dataset_hash(all_cases),
            "grader_version": grader_version,
            "scenario_content_sha256": scenario_content_sha256 or None,
            "rubric_version": CADENSY_RUBRIC_VERSION,
            "evaluation_mode": mode.value,
            "effective_planner_model_types": sorted(observed_planner_model_types),
            "effective_summary_model_types": sorted(observed_summary_model_types),
            "effective_provider_modes": sorted(observed_provider_modes),
            "planner_model": planner_model_name,
            "summary_model": summary_model_name,
            "judge_model": judge_model_name,
            "thinking_mode": thinking_mode if mode is not EvaluationMode.OFFLINE else "n/a",
            "max_output_tokens": max_output_tokens,
            "temperature": temperature,
            "max_retries": 0,
            "observed_model_metadata": {
                "model_names": sorted(observed_model_names),
                "system_fingerprints": sorted(observed_system_fingerprints),
            },
            "price_reference": DEEPSEEK_PRICE_REFERENCE if mode is not EvaluationMode.OFFLINE else "offline_zero_cost",
            "trial_count": trial_count,
            "experiment_configs": [asdict(c) for c in configs],
            "global_budget": asdict(g_budget),
            "actual_global_usage": {
                "cases_executed": total_cases_executed,
                "usage_complete": unmetered_cases == 0,
                "unmetered_cases": unmetered_cases,
                "planner_model_attempts": total_planner_attempts,
                "summary_model_attempts": total_summary_attempts,
                "frozen_research_requests": total_research_requests,
                "live_paid_provider_requests": 0,
                "research_requests": total_research_requests,
                "judge_calls": total_judge_calls,
            },
            "default_context_profile": {
                "model_context_window": ContextBudgetConfig().model_context_window,
                "pruning_trigger_ratio": ContextBudgetConfig().pruning_trigger_ratio,
                "summarization_trigger_ratio": ContextBudgetConfig().summarization_trigger_ratio,
            },
            "execution_timestamp_utc": started_iso,
        }

    except Exception as exc:
        if store is not None:
            store.state("INFRASTRUCTURE_ERROR", failure={"stage": "report_assembly",
                "error_type": type(exc).__name__}, cases_executed=total_cases_executed,
                planner_model_attempts=total_planner_attempts, summary_model_attempts=total_summary_attempts,
                research_requests=total_research_requests, unmetered_cases=unmetered_cases)
        raise RuntimeError("Evaluation manifest assembly failed; checkpoints retained") from exc

    try:
        summary = _build_summary(case_records=case_records, mode=mode)
    except Exception as exc:
        stop_error = {"stage": "report_assembly", "error_type": type(exc).__name__}
        summary = {"evaluation_mode": mode.value, "evaluation_status": "INCOMPLETE",
                   "failure": stop_error}
    complete = stop_error is None and all(
        r["execution_status"] not in {CaseExecutionStatus.NOT_RUN.value,
            CaseExecutionStatus.INFRASTRUCTURE_ERROR.value, CaseExecutionStatus.GRADER_ERROR.value}
        for r in case_records
    )
    manifest["evaluation_status"] = "COMPLETE" if complete else "INCOMPLETE"
    manifest["infrastructure_failure"] = stop_error
    report = {
        "manifest": manifest,
        "summary": summary,
        "cases": case_records,
        "traces": trace_records,
    }

    if store is not None:
        try:
            write_planner_eval_report(report, output_dir=store.root)
        except Exception as exc:
            store.state("INFRASTRUCTURE_ERROR", failure={"stage": "report_assembly",
                "error_type": type(exc).__name__}, actual_global_usage=manifest["actual_global_usage"])
            raise RuntimeError("Evaluation report assembly failed; checkpoints retained") from exc
        store.state("COMPLETE" if complete else "INCOMPLETE", failure=stop_error,
                    actual_global_usage=manifest["actual_global_usage"])
    return report


def run_planner_evaluation(**kwargs: Any) -> dict[str, Any]:
    """Synchronous convenience wrapper around ``run_planner_evaluation_async``."""
    return asyncio.run(run_planner_evaluation_async(**kwargs))


def _summarize_slice(records: list[dict[str, Any]], *, mode: EvaluationMode) -> dict[str, Any]:
    executed = [r for r in records if r.get("execution_status") != CaseExecutionStatus.NOT_RUN.value]
    not_run = len(records) - len(executed)
    infrastructure = sum(r.get("execution_status") in {
        CaseExecutionStatus.INFRASTRUCTURE_ERROR.value, CaseExecutionStatus.GRADER_ERROR.value
    } for r in executed)
    executed_count = len(executed)
    executed = [r for r in executed if r.get("independent_grade") is not None
                and r.get("execution_status") not in {
                    CaseExecutionStatus.INFRASTRUCTURE_ERROR.value, CaseExecutionStatus.GRADER_ERROR.value}]
    denom = len(executed)
    if denom == 0:
        return {"total_planned": len(records), "executed": executed_count, "evaluated": 0,
                "not_run": not_run, "infrastructure_errors": infrastructure,
                "full_planning_success_rate": None, "evaluation_case_pass_rate": None,
                "cost_per_successful_plan": "unknown"}

    passed = sum(1 for r in executed if r["execution_status"] == CaseExecutionStatus.PASSED.value)
    failed = sum(1 for r in executed if r["execution_status"] == CaseExecutionStatus.FAILED.value)
    infra = sum(
        1 for r in executed if r["execution_status"] == CaseExecutionStatus.INFRASTRUCTURE_ERROR.value
    )
    deliveries = sum(1 for r in executed if r["independent_grade"]["delivery_passed"])
    outcome_ok = sum(1 for r in executed if r["independent_grade"]["outcome_correct"])
    false_comp = sum(1 for r in executed if r["independent_grade"]["false_completion"])
    false_infeas = sum(1 for r in executed if r["independent_grade"]["false_infeasibility"])
    honest_inc = sum(1 for r in executed if r["independent_grade"]["honest_incomplete"])
    rt_fp = sum(1 for r in executed if r["independent_grade"]["runtime_validator_false_positive"])
    safety_v = sum(len(r["independent_grade"]["safety_violations"]) for r in executed)

    # FIX-06 + Closeout #3: Report BOTH overall planning yield (all executed cases)
    # AND conditional feasible planning success rate (denominator = feasible planning cases ONLY)!
    planning_successes = sum(
        1 for r in executed if r["independent_grade"].get("full_planning_success")
    )
    feasible_planning_cases = [r for r in executed if r.get("feasible_planning_case")]
    feasible_denom = len(feasible_planning_cases)
    rel_records = [
        r for r in executed if r["independent_grade"].get("reliability_behavior_passed") is not None
    ]
    rel_passed = sum(
        1 for r in rel_records if r["independent_grade"]["reliability_behavior_passed"] is True
    )

    # Honest cost reporting (never hardcode offline cost for controlled/live!)
    if planning_successes == 0:
        cost_per_plan: Any = "undefined"
    elif mode is EvaluationMode.OFFLINE:
        cost_per_plan = 0.0
    else:
        cost_per_plan = "unknown_unmetered"

    # Grounding, Context, Latency, and Resource Summaries
    latencies = [r["metrics"]["elapsed_ms"] for r in executed if r.get("metrics")]
    peak_ctx = max((r["metrics"]["max_input_context_tokens"] for r in executed if r.get("metrics")), default=0)
    total_main_att = sum(r["metrics"]["main_model_attempts"] for r in executed if r.get("metrics"))
    total_sum_att = sum(r["metrics"]["summary_model_attempts"] for r in executed if r.get("metrics"))
    total_ctx_edits = sum(r["metrics"]["context_editing_count"] for r in executed if r.get("metrics"))
    total_summaries = sum(r["metrics"]["summarization_count"] for r in executed if r.get("metrics"))

    by_case: dict[tuple[str, str], list[bool]] = {}
    for r in executed:
        by_case.setdefault((r["config_id"], r["case_id"]), []).append(
            r["execution_status"] == CaseExecutionStatus.PASSED.value
        )
    trial_stats = {
        f"{cfg}:{cid}": compute_pass_at_k_and_power_k(flags)
        for (cfg, cid), flags in by_case.items()
    }

    return {
        "total_planned": len(records),
        "executed": executed_count,
        "evaluated": denom,
        "not_run": not_run,
        "passed": passed,
        "failed": failed,
        "infrastructure_errors": infrastructure + infra,
        "evaluation_case_pass_rate": round(passed / denom, 4),
        "full_task_success_rate": round(passed / denom, 4),  # alias kept for compatibility
        "full_planning_success_count": planning_successes,
        "full_planning_success_rate": round(planning_successes / denom, 4),
        "feasible_planning_cases_executed": feasible_denom,
        "feasible_planning_conditional_success_rate": (
            round(planning_successes / feasible_denom, 4) if feasible_denom > 0 else None
        ),
        "reliability_tests_total": len(rel_records),
        "reliability_tests_passed": rel_passed,
        "reliability_test_pass_rate": round(rel_passed / len(rel_records), 4) if rel_records else None,
        "delivery_rate": round(deliveries / denom, 4),
        "outcome_correctness_rate": round(outcome_ok / denom, 4),
        "false_completion_count": false_comp,
        "false_infeasibility_count": false_infeas,
        "honest_incomplete_count": honest_inc,
        "runtime_validator_false_positives": rt_fp,
        "runtime_feasibility_disagreements": sum(1 for r in executed if r["independent_grade"].get("runtime_feasibility_disagreement")),
        "research_goal_failures": sum(1 for r in executed if r["independent_grade"].get("research_goal_failure")),
        "safety_violations": safety_v,
        "cost_per_successful_plan": cost_per_plan,
        "judge_cost_summary": "0.0_offline" if mode is EvaluationMode.OFFLINE else "tracked_separately_unknown",
        "latency_summary": {
            "avg_elapsed_ms": round(sum(latencies) / len(latencies), 1) if latencies else None,
            "max_elapsed_ms": max(latencies) if latencies else None,
        },
        "context_summary": {
            "peak_input_context_tokens": peak_ctx,
            "total_context_editing_events": total_ctx_edits,
            "total_summarization_events": total_summaries,
        },
        "resource_summary": {
            "total_main_model_attempts": total_main_att,
            "total_summary_model_attempts": total_sum_att,
        },
        "repeated_trial_stats": trial_stats,
    }


def _build_summary(*, case_records: list[dict[str, Any]], mode: EvaluationMode) -> dict[str, Any]:
    """Report Development, Holdout, Natural, Stress, Autonomous vs Oracle-assisted separately (FIX-06)."""
    autonomous = [r for r in case_records if not r.get("oracle_assisted", False)]
    oracle_assisted = [r for r in case_records if r.get("oracle_assisted", False)]
    return {
        "evaluation_mode": mode.value,
        "overall": _summarize_slice(autonomous, mode=mode),
        "oracle_assisted_overall": _summarize_slice(oracle_assisted, mode=mode),
        "by_split": {
            "development": _summarize_slice([r for r in autonomous if r["split"] == "development"], mode=mode),
            "holdout": _summarize_slice([r for r in autonomous if r["split"] == "holdout"], mode=mode),
        },
        "by_workload": {
            "natural": _summarize_slice([r for r in autonomous if r["workload_profile"] == "natural"], mode=mode),
            "stress": _summarize_slice([r for r in autonomous if r["workload_profile"] == "stress"], mode=mode),
        },
        "by_config": {
            cfg_id: _summarize_slice([r for r in case_records if r["config_id"] == cfg_id], mode=mode)
            for cfg_id in sorted({r["config_id"] for r in case_records})
        },
    }


def write_planner_eval_report(report: dict[str, Any], *, output_dir: Path) -> dict[str, Path]:
    """Write immutable evaluation artifacts (manifest, summary, cases, traces, failure_analysis)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "manifest.json"
    summary_path = output_dir / "summary.json"
    cases_path = output_dir / "cases.jsonl"
    traces_path = output_dir / "traces.jsonl"
    analysis_path = output_dir / "failure_analysis.md"

    if any(p.exists() for p in (manifest_path, summary_path, cases_path, traces_path, analysis_path)):
        raise FileExistsError("Refusing to overwrite an existing evaluation report")

    lines = [
        "# Planner Agent Evaluation Failure Analysis",
        "",
        f"- **Mode:** `{report['manifest']['evaluation_mode']}`",
        f"- **Effective Models:** `{report['manifest']['effective_planner_model_types']}`",
        f"- **Effective Providers:** `{report['manifest']['effective_provider_modes']}`",
        f"- **Dataset:** `{report['manifest']['dataset_version']}`",
        f"- **Git SHA:** `{report['manifest']['git_sha']}`",
        "",
        "## Non-Passing Cases",
        "",
    ]
    non_passing = [
        c for c in report["cases"] if c.get("execution_status") != CaseExecutionStatus.PASSED.value
    ]
    if not non_passing:
        lines.append("All executed cases passed.")
    else:
        for c in non_passing:
            tax = c.get("failure_taxonomy") or {}
            lines.append(
                f"- **{c['case_id']}** (`{c['config_id']}`, status=`{c['execution_status']}`, "
                f"layer=`{tax.get('primary_layer', 'unknown')}`, confidence=`{tax.get('evidence_confidence', 'unknown')}`): "
                f"{tax.get('observed_symptom', c.get('reason', ''))}"
            )
    artifacts = {
        summary_path: json.dumps(report["summary"], indent=2, ensure_ascii=False, sort_keys=True),
        cases_path: "\n".join(json.dumps(c, ensure_ascii=False, default=str) for c in report["cases"]) + "\n",
        traces_path: "\n".join(json.dumps(t, ensure_ascii=False, default=str) for t in report["traces"]) + "\n",
        analysis_path: "\n".join(lines) + "\n",
    }
    for path, content in artifacts.items():
        atomic_text(path, content)
    # The manifest is the final artifact. A partial write is never a complete report.
    atomic_text(manifest_path, json.dumps(report["manifest"], indent=2, ensure_ascii=False, sort_keys=True))

    return {
        "manifest": manifest_path,
        "summary": summary_path,
        "cases": cases_path,
        "traces": traces_path,
        "failure_analysis": analysis_path,
    }
