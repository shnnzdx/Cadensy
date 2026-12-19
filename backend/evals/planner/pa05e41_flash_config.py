"""Canonical Flash configuration for a separately reviewed semantic probe."""
import json
from pathlib import Path

from . import pa05e4_semantic_planning as frozen

MODEL = "deepseek-flash"
REVIEWED_PARENT = "df62809ea5bbe3ce27e2bfdade106bc252c682da"


def build_adapter(*, api_key, http_client=None):
    from app.agents.planner_agent.runtime import build_deepseek_chat_model
    return build_deepseek_chat_model(api_key=api_key, model_name=MODEL, base_url=frozen.ENDPOINT,
        temperature=0.2, timeout=45, max_output_tokens=2048, thinking_mode="disabled",
        http_client=http_client).bind(response_format={"type": "json_object"})


def manifest():
    previous = frozen.manifest()
    root = Path(__file__).resolve().parents[2]
    source = Path(__file__).read_text(encoding="utf8") + (root / "app/agents/base.py").read_text(encoding="utf8")
    return {**previous, "evaluation_version": "pa05e41-flash-v2", "model": MODEL,
        "resolved_model_configuration": {**previous["resolved_model_configuration"], "requested_model": MODEL},
        "source_revision": REVIEWED_PARENT,
        "source_revision_scope": "reviewed parent; candidate fingerprint includes canonical configuration",
        "runner_sha256": frozen.digest(previous["runner_sha256"] + source),
        "proposed_run_directory": "pa05e41_semantic_probe_live_v2",
        "prior_run": "PA-05E.4.1 stopped after one request; its marker and evidence remain unchanged",
        "requires_separate_owner_authorization": True}


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Write a preflight manifest without invoking a model")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "candidate_manifest.json").write_text(json.dumps(manifest(), indent=2) + "\n", encoding="utf8")
