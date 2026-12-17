"""Pilot 05 configuration. CLI performs a dry run only."""

import argparse
from dataclasses import asdict, replace
import hashlib
import json

from .pa05a import pilot_configuration
from .runner import build_dry_run_plan
from .scenarios_pa05bc import GRADER_VERSION, grade_pilot_scenario, pilot_cases


def pilot05_configuration():
    config = pilot_configuration()
    cases = pilot_cases()
    digest = hashlib.sha256(json.dumps([asdict(c) for c in cases], sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    return dict(config, cases=cases, case_ids=tuple(c.case_id for c in cases),
                grade_function=grade_pilot_scenario, grader_version=GRADER_VERSION,
                scenario_content_sha256=digest)


def remaining_pilot_configuration():
    """Dry-run scope for the two unlaunched Pilot 06 cases. Requires new authorization to run."""
    config = pilot05_configuration()
    cases = tuple(c for c in config["cases"] if c.case_id.split("_", 1)[0] in {"P02", "R02"})
    digest = hashlib.sha256(json.dumps([asdict(c) for c in cases], sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    budget = replace(config["global_budget"], max_total_cases_executed=2,
                     max_total_planner_model_attempts=24, max_total_summary_model_attempts=6,
                     max_total_research_requests=48)
    return dict(config, cases=cases, case_ids=tuple(c.case_id for c in cases),
                global_budget=budget, scenario_content_sha256=digest)


def main():
    parser = argparse.ArgumentParser(description="Print a dry run without model calls")
    parser.add_argument("--remaining", action="store_true", help="Show only unlaunched P02 and R02")
    args = parser.parse_args()
    config = remaining_pilot_configuration() if args.remaining else pilot05_configuration()
    config.pop("grade_function")
    print(json.dumps(asdict(build_dry_run_plan(**config)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
