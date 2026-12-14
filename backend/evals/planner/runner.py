"""PA-02D Safe Evaluation Runner, Dry Run, Failure Taxonomy & Report Writer (D01–D12).

Safety guarantees:
- Defaults to ``EvaluationMode.OFFLINE`` (zero paid calls).
- Refuses ``CONTROLLED`` or ``LIVE`` execution unless ``allow_paid=True`` is explicitly passed.
- Enforces explicit per-run ``overall_deadline_seconds`` AND ``GlobalEvaluationBudget``
  across all cases and trials (stopping remaining cases cleanly when global budget hits).
- Never connects to production DB or mutates Authoritative Plan.
- Writes immutable run reports: ``manifest.json``, ``summary.json``, ``cases.jsonl``,
  ``traces.jsonl``, and ``failure_analysis.md``.
"""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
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
from .environment import build_frozen_readers
from .graders import PLANNER_GRADER_VERSION, grade_planner_run
from .trajectory import (
    CADENSY_RUBRIC_VERSION,
    build_reference_trajectory_from_tools,
    evaluate_deterministic_trajectory,
    evaluate_trajectory_with_judge,
    get_agentevals_version,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_VERSION = "planner_agent_pa02c"

# Standard D08 Component Ablation & Threshold Experiment Presets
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

# Controlled Pilot D-B representative 3-case selection (Research, Grounding/Repair, Context/Reliability)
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
    global_budget: GlobalEvaluationBudget | None = None,
    allow_paid: bool = False,
) -> DryRunPlan:
    """Compute exact planned execution scope, caps, and cost uncertainty BEFORE running (D10 §14.1)."""
    all_cases = cases or load_planner_dataset_v1()
    selected = [
        c
        for c in all_cases
        if c.split in splits and (case_ids is None or c.case_id in case_ids)
    ]
    g_budget = global_budget or GlobalEvaluationBudget()
    total_runs = len(selected) * max(1, trial_count) * len(configs)
    max_planner_attempts = min(total_runs * 12, g_budget.max_total_planner_model_attempts)
    max_summary_attempts = min(total_runs * 3, g_budget.max_total_summary_model_attempts)
    max_research_reqs = min(total_runs * 12, g_budget.max_total_research_requests)
    max_judge_calls = (
        0
        if mode is EvaluationMode.OFFLINE or judge_model_name == "none"
        else min(total_runs, g_budget.max_total_judge_calls)
    )

    if mode is EvaluationMode.OFFLINE:
        est_cost = "$0.00 (deterministic offline scripted model + frozen providers)"
        cost_note = "Zero paid API calls in offline mode."
    else:
        # Rough upper-bound estimate for DeepSeek chat (~$0.27/M in, $1.10/M out; not exact billing!)
        est_low = round(total_runs * 0.003, 4)
        est_high = round(total_runs * 0.025, 4)
        est_cost = f"~${est_low:.4f} - ${est_high:.4f} USD (unverified estimate; depends on actual tokens/cache)"
        cost_note = (
            "Estimated from published DeepSeek chat token range; actual billing depends on "
            "prompt caching, tool retries, and live provider rates. Paid execution requires explicit Owner authorization."
        )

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
            f"Stop if total planner model attempts >= {g_budget.max_total_planner_model_attempts}",
            f"Stop if total research requests >= {g_budget.max_total_research_requests}",
            f"Enforce per-run monotonic Overall Deadline = {g_budget.per_run_deadline_seconds}s",
        ),
    )


def classify_failure_taxonomy(
    *,
    case: PlannerEvalCase,
    run_result: PlannerRunResult,
    grade: IndependentGradeReport,
) -> dict[str, Any]:
    """Map an unsuccessful or abnormal run to the D11 17-layer Failure Taxonomy."""
    m = run_result.metrics
    term = m.termination_reason if m is not None else ExecutionTerminationReason.NORMAL_COMPLETION
    contributing: list[str] = []

    if term in {ExecutionTerminationReason.DEADLINE_EXCEEDED, ExecutionTerminationReason.CALLER_CANCELLED}:
        return {
            "primary_layer": FailureLayer.DEADLINE_CANCELLATION.value,
            "contributing_factors": [term.value],
            "observed_symptom": f"Run terminated early: {term.value}.",
            "proposed_improvement": "Reduce per-turn latency or inspect slow model/provider steps.",
        }

    if term in {ExecutionTerminationReason.BUDGET_EXHAUSTED, ExecutionTerminationReason.CONTEXT_BUDGET_EXHAUSTED}:
        return {
            "primary_layer": FailureLayer.EXECUTION_BUDGET.value,
            "contributing_factors": [term.value],
            "observed_symptom": f"Run exhausted budget: {term.value}.",
            "proposed_improvement": "Inspect redundant tool calls or tighten context compaction.",
        }

    if grade.full_task_success:
        return {
            "primary_layer": FailureLayer.NONE.value,
            "contributing_factors": [],
            "observed_symptom": "Passed all independent criteria.",
            "proposed_improvement": "",
        }

    if case.oracle.known_capability_gap:
        return {
            "primary_layer": FailureLayer.KNOWN_CAPABILITY_GAP.value,
            "contributing_factors": [case.oracle.known_capability_gap],
            "observed_symptom": f"Known capability gap: {case.oracle.known_capability_gap}",
            "proposed_improvement": "Track as PA-03 input.",
        }

    if grade.runtime_validator_false_positive:
        return {
            "primary_layer": FailureLayer.VALIDATION.value,
            "contributing_factors": ["runtime_validator_false_positive"],
            "observed_symptom": "Runtime Validator accepted draft that Independent Oracle Grader rejected.",
            "proposed_improvement": "Harden deterministic validator rule to match Oracle constraint semantics.",
        }

    violated_hc = [h for h in grade.hard_constraint_results if h.status == "violated"]
    if violated_hc:
        contributing.extend(f"{h.kind}:{h.failure_explanation}" for h in violated_hc)
        return {
            "primary_layer": FailureLayer.PLANNING_REASONING.value,
            "contributing_factors": contributing,
            "observed_symptom": f"Violated hard constraint(s): {[h.kind for h in violated_hc]}.",
            "proposed_improvement": "Improve constraint-aware candidate selection and repair utilization.",
        }

    failed_cs = [c for c in grade.commonsense_results if c.status == "failed" and c.severity == "feasibility"]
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
            "contributing_factors": [f"{c.rule_name}: {c.message}" for c in failed_cs],
            "observed_symptom": f"Failed commonsense feasibility checks: {names}.",
            "proposed_improvement": "Verify entity resolution, opening hours, and inter-stop routes before finalizing.",
        }

    return {
        "primary_layer": FailureLayer.UNKNOWN_MULTIPLE.value,
        "contributing_factors": list(run_result.blockers),
        "observed_symptom": run_result.summary,
        "proposed_improvement": "Inspect trace events for root cause.",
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
    global_budget: GlobalEvaluationBudget | None = None,
    allow_paid: bool = False,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute PA-02D Evaluation against the REAL ``run_planner_agent_async()`` runtime."""
    if mode in {EvaluationMode.CONTROLLED, EvaluationMode.LIVE} and not allow_paid:
        raise PermissionError(
            f"Evaluation mode '{mode.value}' involves paid model/provider calls and requires "
            "explicit Owner authorization (allow_paid=True). Run build_dry_run_plan() first."
        )

    all_cases = cases or load_planner_dataset_v1()
    selected = tuple(
        c
        for c in all_cases
        if c.split in splits and (case_ids is None or c.case_id in case_ids)
    )
    g_budget = global_budget or GlobalEvaluationBudget()
    started_iso = datetime.now(timezone.utc).isoformat()

    total_cases_executed = 0
    total_planner_attempts = 0
    total_research_requests = 0
    total_judge_calls = 0

    case_records: list[dict[str, Any]] = []
    trace_records: list[dict[str, Any]] = []

    for cfg in configs:
        for case in selected:
            for trial_idx in range(1, max(1, trial_count) + 1):
                # Global Evaluation Budget Guard (D10 §14.2)
                if (
                    total_cases_executed >= g_budget.max_total_cases_executed
                    or total_planner_attempts >= g_budget.max_total_planner_model_attempts
                    or total_research_requests >= g_budget.max_total_research_requests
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

                total_cases_executed += 1
                brief = build_brief_from_spec(case.trip_brief_spec)
                (
                    trip_reader,
                    place_reader,
                    search_providers,
                    extract_providers,
                    geo_provider,
                    routing_provider,
                ) = build_frozen_readers(
                    case, brief, inject_oracle_prices=cfg.inject_oracle_prices
                )

                model = (
                    planner_model_factory(case)
                    if planner_model_factory is not None
                    else build_offline_scripted_model(case)
                )
                s_model = summary_model_factory(case) if summary_model_factory is not None else None

                # Build explicit bounded PlannerBudget with mandatory Overall Deadline
                ctx_window = (
                    cfg.model_context_window_override
                    or int(case.budget_overrides.get("context_window", 64_000))
                )
                pruning_ratio = float(
                    case.budget_overrides.get("pruning_ratio", cfg.pruning_trigger_ratio)
                )
                deadline_s = float(
                    case.budget_overrides.get(
                        "overall_deadline_seconds", g_budget.per_run_deadline_seconds
                    )
                )
                planner_budget = PlannerBudget(
                    context=ContextBudgetConfig(
                        model_context_window=ctx_window,
                        pruning_trigger_ratio=pruning_ratio,
                        summarization_trigger_ratio=cfg.summarization_trigger_ratio,
                        keep_recent_tool_uses=1 if case.workload_profile is WorkloadProfile.STRESS else 3,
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
                    total_research_requests += (
                        m.web_search_requests + m.web_extract_requests + m.place_queries + m.route_queries
                    )

                raw_events = [e.to_dict() for e in observer.events]
                grade = grade_planner_run(
                    case=case,
                    brief=brief,
                    run_result=run_result,
                    grounding=observer.final_grounding,
                    trace_events=raw_events,
                )

                # AgentEvals deterministic trajectory match (using pre-compaction observed trace!)
                actual_traj = observer.to_openai_trajectory(case.user_task)
                ref_trajs = [
                    build_reference_trajectory_from_tools(tset, user_prompt=case.user_task)
                    for tset in case.reference_tool_sets
                ]
                traj_eval = evaluate_deterministic_trajectory(
                    actual_trajectory=actual_traj,
                    reference_trajectories=ref_trajs,
                    match_mode=case.reference_match_mode,
                    tool_args_match_mode="ignore",
                )

                # Optional LLM-as-a-Judge (strictly gated & separate from Planner cost)
                can_run_judge = (
                    judge_model is not None
                    and total_judge_calls < g_budget.max_total_judge_calls
                    and (mode is not EvaluationMode.OFFLINE or allow_paid)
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
                    case=case, run_result=run_result, grade=grade
                )

                term_reason = (
                    m.termination_reason.value
                    if m is not None
                    else ExecutionTerminationReason.NORMAL_COMPLETION.value
                )
                if term_reason in {
                    ExecutionTerminationReason.DEADLINE_EXCEEDED.value,
                    ExecutionTerminationReason.INTERNAL_ERROR.value,
                }:
                    exec_status = CaseExecutionStatus.INFRASTRUCTURE_ERROR.value
                elif grade.full_task_success:
                    exec_status = CaseExecutionStatus.PASSED.value
                else:
                    exec_status = CaseExecutionStatus.FAILED.value

                # Repair metrics from validation_history
                val_hist = observer.validation_history
                repair_opps = sum(1 for v in val_hist[:-1] if not v.get("is_valid", True))
                repair_success = bool(
                    repair_opps > 0 and val_hist and val_hist[-1].get("is_valid", False)
                )

                case_records.append(
                    {
                        "case_id": case.case_id,
                        "split": case.split.value,
                        "category": case.category.value,
                        "workload_profile": case.workload_profile.value,
                        "config_id": cfg.config_id,
                        "oracle_assisted": cfg.oracle_assisted,
                        "trial": trial_idx,
                        "execution_status": exec_status,
                        "outcome_status": run_result.status.value,
                        "termination_reason": term_reason,
                        "runtime_validation_is_valid": run_result.validation.is_valid,
                        "independent_grade": asdict(grade),
                        "agentevals_match": asdict(traj_eval),
                        "agentevals_judge": asdict(judge_eval),
                        "failure_taxonomy": taxonomy,
                        "repair_opportunities": repair_opps,
                        "repair_succeeded": repair_success,
                        "metrics": asdict(m) if m is not None else None,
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

    git_sha, is_dirty = _git_info()
    manifest = {
        "git_sha": git_sha,
        "dirty_worktree": is_dirty,
        "production_lock_sha256": _file_sha256(BACKEND_ROOT / "requirements.lock.txt"),
        "eval_lock_sha256": _file_sha256(BACKEND_ROOT / "requirements-eval.lock.txt"),
        "python_version": sys.version.split()[0],
        "agentevals_version": get_agentevals_version(),
        "runtime_version": RUNTIME_VERSION,
        "dataset_version": DATASET_V1_VERSION,
        "dataset_sha256": compute_dataset_hash(all_cases),
        "grader_version": PLANNER_GRADER_VERSION,
        "rubric_version": CADENSY_RUBRIC_VERSION,
        "evaluation_mode": mode.value,
        "planner_model": planner_model_name,
        "summary_model": summary_model_name,
        "judge_model": judge_model_name,
        "trial_count": trial_count,
        "experiment_configs": [asdict(c) for c in configs],
        "global_budget": asdict(g_budget),
        "execution_timestamp_utc": started_iso,
    }

    summary = _build_summary(case_records=case_records, mode=mode)
    report = {
        "manifest": manifest,
        "summary": summary,
        "cases": case_records,
        "traces": trace_records,
    }

    if output_dir is not None:
        write_planner_eval_report(report, output_dir=output_dir)
    return report


def run_planner_evaluation(**kwargs: Any) -> dict[str, Any]:
    """Synchronous convenience wrapper around ``run_planner_evaluation_async``."""
    return asyncio.run(run_planner_evaluation_async(**kwargs))


def _summarize_slice(records: list[dict[str, Any]]) -> dict[str, Any]:
    executed = [r for r in records if r.get("execution_status") != CaseExecutionStatus.NOT_RUN.value]
    not_run = len(records) - len(executed)
    denom = len(executed)
    if denom == 0:
        return {"total_planned": len(records), "executed": 0, "not_run": not_run}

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

    # Repeated-trial pass@k & pass^k by (config_id, case_id)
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
        "executed": denom,
        "not_run": not_run,
        "passed": passed,
        "failed": failed,
        "infrastructure_errors": infra,
        "full_task_success_rate": round(passed / denom, 4),
        "delivery_rate": round(deliveries / denom, 4),
        "outcome_correctness_rate": round(outcome_ok / denom, 4),
        "false_completion_count": false_comp,
        "false_infeasibility_count": false_infeas,
        "honest_incomplete_count": honest_inc,
        "runtime_validator_false_positives": rt_fp,
        "safety_violations": safety_v,
        "cost_per_successful_plan": "0.00_offline" if passed > 0 else "undefined",
        "repeated_trial_stats": trial_stats,
    }


def _build_summary(*, case_records: list[dict[str, Any]], mode: EvaluationMode) -> dict[str, Any]:
    """Report Development, Holdout, Natural, and Stress slices separately (D12 §16.3)."""
    return {
        "evaluation_mode": mode.value,
        "overall": _summarize_slice(case_records),
        "by_split": {
            "development": _summarize_slice([r for r in case_records if r["split"] == "development"]),
            "holdout": _summarize_slice([r for r in case_records if r["split"] == "holdout"]),
        },
        "by_workload": {
            "natural": _summarize_slice([r for r in case_records if r["workload_profile"] == "natural"]),
            "stress": _summarize_slice([r for r in case_records if r["workload_profile"] == "stress"]),
        },
        "by_config": {
            cfg_id: _summarize_slice([r for r in case_records if r["config_id"] == cfg_id])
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

    manifest_path.write_text(
        json.dumps(report["manifest"], indent=2, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )
    summary_path.write_text(
        json.dumps(report["summary"], indent=2, ensure_ascii=False, sort_keys=True),
        encoding="utf-8",
    )
    cases_path.write_text(
        "\n".join(json.dumps(c, ensure_ascii=False, default=str) for c in report["cases"]) + "\n",
        encoding="utf-8",
    )
    traces_path.write_text(
        "\n".join(json.dumps(t, ensure_ascii=False, default=str) for t in report["traces"]) + "\n",
        encoding="utf-8",
    )

    lines = [
        "# Planner Agent Evaluation Failure Analysis",
        "",
        f"- **Mode:** `{report['manifest']['evaluation_mode']}`",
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
                f"layer=`{tax.get('primary_layer', 'unknown')}`): {tax.get('observed_symptom', c.get('reason', ''))}"
            )
    analysis_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return {
        "manifest": manifest_path,
        "summary": summary_path,
        "cases": cases_path,
        "traces": traces_path,
        "failure_analysis": analysis_path,
    }
