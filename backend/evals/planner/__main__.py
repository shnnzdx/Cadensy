"""CLI entrypoint for Cadensy PA-02D Planner Agent Evaluation Harness.

Examples:
    python -m evals.planner --mode offline --output evals/reports/local/pa02d_offline
    python -m evals.planner --mode controlled --pilot --dry-run
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .contracts import DatasetSplit, EvaluationMode, GlobalEvaluationBudget
from .runner import (
    ABLATION_CONFIGS,
    CONTROLLED_PILOT_CASE_IDS,
    build_dry_run_plan,
    run_planner_evaluation,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="Cadensy PA-02D Planner Agent Evaluation Harness")
    parser.add_argument(
        "--mode",
        choices=["offline", "controlled", "live"],
        default="offline",
        help="Evaluation mode (default: offline, zero paid calls).",
    )
    parser.add_argument(
        "--split",
        choices=["all", "development", "holdout"],
        default="all",
    )
    parser.add_argument(
        "--pilot",
        action="store_true",
        help="Select the 3 representative D-B Controlled Pilot cases (1 trial each by default).",
    )
    parser.add_argument(
        "--config",
        default="A_progressive_current",
        choices=sorted(ABLATION_CONFIGS.keys()),
    )
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--deadline", type=float, default=30.0)
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Planner model ID for controlled/live modes (default: deepseek-flash).",
    )
    parser.add_argument(
        "--summary-model",
        type=str,
        default=None,
        help="Summary model ID for controlled/live modes (default: same as --model).",
    )
    parser.add_argument(
        "--thinking-mode",
        choices=["disabled", "enabled"],
        default="disabled",
        help="DeepSeek thinking mode for controlled/live modes (default: disabled).",
    )
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=2048,
        help="Maximum output tokens per model request (default: 2048).",
    )
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--allow-paid",
        action="store_true",
        help="Explicitly authorize paid model/provider calls for controlled/live modes.",
    )
    parser.add_argument("--output", type=str, default=None)
    args = parser.parse_args()

    mode = EvaluationMode(args.mode)
    splits = (
        (DatasetSplit.DEVELOPMENT, DatasetSplit.HOLDOUT)
        if args.split == "all"
        else (DatasetSplit(args.split),)
    )
    case_ids = CONTROLLED_PILOT_CASE_IDS if args.pilot else None
    cfg = ABLATION_CONFIGS[args.config]
    g_budget = GlobalEvaluationBudget(per_run_deadline_seconds=args.deadline)
    planner_model_name = (
        "eval_scripted_offline"
        if mode is EvaluationMode.OFFLINE
        else (args.model or "deepseek-flash")
    )
    summary_model_name = (
        "eval_scripted_offline"
        if mode is EvaluationMode.OFFLINE
        else (args.summary_model or planner_model_name)
    )

    if args.dry_run:
        # Closeout #3: Pilot Dry Run and actual execution share the EXACT same config
        # (including judge_model="none" -> 0 planned Judge calls for first Pilot).
        plan = build_dry_run_plan(
            mode=mode,
            splits=splits,
            case_ids=case_ids,
            trial_count=args.trials,
            configs=(cfg,),
            planner_model_name=planner_model_name,
            summary_model_name=summary_model_name,
            judge_model_name="none",
            thinking_mode=args.thinking_mode,
            max_output_tokens=args.max_output_tokens,
            global_budget=g_budget,
            allow_paid=args.allow_paid,
        )
        print(json.dumps(asdict(plan), indent=2, ensure_ascii=False))
        return 0

    report = run_planner_evaluation(
        mode=mode,
        splits=splits,
        case_ids=case_ids,
        trial_count=args.trials,
        configs=(cfg,),
        planner_model_name=planner_model_name,
        summary_model_name=summary_model_name,
        judge_model_name="none",
        thinking_mode=args.thinking_mode,
        max_output_tokens=args.max_output_tokens,
        global_budget=g_budget,
        allow_paid=args.allow_paid,
        output_dir=Path(args.output) if args.output else None,
    )
    print(json.dumps(report["summary"], indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
