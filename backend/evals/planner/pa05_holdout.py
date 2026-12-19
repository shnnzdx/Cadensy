"""Pilot 07 holdout configuration. The CLI performs a zero-paid dry run only."""

from dataclasses import asdict, replace
import argparse
import json

from .pa05a import pilot_configuration
from .runner import build_dry_run_plan

HOLDOUT_IDS = (
    "H01_osaka_multiday_dietary",
    "H02_seattle_split_schedule",
    "H03_kyoto_same_name_branch_trap",
)


EXECUTABLE_HOLDOUT_IDS = HOLDOUT_IDS[1:]


def holdout_configuration():
    config = pilot_configuration()
    if config["model_base_url"].rstrip("/") != "https://api.deepseek.com":
        raise ValueError("Holdout requires the approved DeepSeek endpoint")
    return dict(config, case_ids=EXECUTABLE_HOLDOUT_IDS, planner_model_name="deepseek-v4-flash",
                summary_model_name="deepseek-v4-flash",
                global_budget=replace(config["global_budget"], max_total_cases_executed=2,
                    max_total_planner_model_attempts=24, max_total_summary_model_attempts=6,
                    max_total_research_requests=48))


def check_holdout_reachability():
    """Run scripted models with product-equivalent frozen providers and no paid calls."""
    from .contracts import EvaluationMode
    from .runner import run_planner_evaluation
    report = run_planner_evaluation(mode=EvaluationMode.OFFLINE, case_ids=EXECUTABLE_HOLDOUT_IDS,
                                    product_equivalent=True)
    return [{"case_id": c["case_id"], "status": c["execution_status"],
             "runtime_valid": c.get("runtime_validation_is_valid"),
             "full_planning_success": (c.get("independent_grade") or {}).get("full_planning_success"),
             "validation_errors": c.get("runtime_validation_error_codes")} for c in report["cases"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Zero-paid holdout preflight")
    parser.add_argument("--check-reachability", action="store_true")
    args = parser.parse_args()
    result = (check_holdout_reachability() if args.check_reachability
              else asdict(build_dry_run_plan(**holdout_configuration())))
    print(json.dumps(result, indent=2))
