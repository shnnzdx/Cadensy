"""Pilot 05 configuration. CLI performs a dry run only."""

from dataclasses import asdict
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


def main():
    config = pilot05_configuration()
    config.pop("grade_function")
    print(json.dumps(asdict(build_dry_run_plan(**config)), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
