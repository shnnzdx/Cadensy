"""PA-05A Pilot 04 configuration. The module CLI only performs a dry run."""

from dataclasses import asdict
import json
from urllib.parse import urlsplit

from app.agents.base import APPROVED_DEEPSEEK_MODELS, provider_catalog

from .contracts import EvaluationMode, GlobalEvaluationBudget
from .runner import ABLATION_CONFIGS, CONTROLLED_PILOT_CASE_IDS, build_dry_run_plan


def pilot_configuration() -> dict:
    """Shared arguments for the dry run and a separately authorized execution."""
    config = provider_catalog()["deepseek"]
    if config.model not in APPROVED_DEEPSEEK_MODELS:
        raise ValueError("Pilot requires an approved product DeepSeek model")
    url = urlsplit(config.base_url or "")
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ValueError("Pilot requires a credential-free HTTPS model endpoint")
    return dict(
        mode=EvaluationMode.CONTROLLED,
        case_ids=CONTROLLED_PILOT_CASE_IDS,
        trial_count=1,
        configs=(ABLATION_CONFIGS["A_progressive_current"],),
        planner_model_name=config.model,
        summary_model_name=config.model,
        model_base_url=config.base_url,
        judge_model_name="none",
        thinking_mode="disabled",
        max_output_tokens=2048,
        temperature=0.2,
        global_budget=GlobalEvaluationBudget(
            max_total_cases_executed=3,
            max_total_planner_model_attempts=36,
            max_total_summary_model_attempts=9,
            max_total_research_requests=72,
            max_total_judge_calls=0,
            per_run_deadline_seconds=120,
        ),
        product_equivalent=True,
    )


def main() -> int:
    print(json.dumps(asdict(build_dry_run_plan(**pilot_configuration())), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
