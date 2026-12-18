"""Generate offline artifacts in a new directory. No live credentials or requests."""
import argparse
import json
from pathlib import Path

from . import pa05e42_duration_ablation as ab
from . import pa05e42_history as history


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--history-source", type=Path)
    args = parser.parse_args()
    manifest = ab.manifest()
    mock = ab.preflight()
    reviewed = history.project(args.history_source) if args.history_source else None
    args.output.mkdir(parents=True, exist_ok=False)
    outputs = {"candidate_manifest.json": manifest, "mock_results.json": mock,
        "group_c_input.json": ab.input_for("C").model_dump(mode="json"),
        "differences.json": {"fingerprints": ab.verify_differences(), "variables": {
            "prompt": ["original", "duration guidance only", "original"],
            "input": ["original", "original", "remove duration from unknown_facts"],
            "schema": ["same"] * 3, "evaluator": ["same"] * 3,
            "adapter_and_parameters": ["same"] * 3}, "column_order": ["A", "B", "C"]}}
    if reviewed:
        outputs["historical_review.json"] = reviewed
    for name, value in outputs.items():
        (args.output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    (args.output / "group_b_prompt.txt").write_text(ab.prompt("B") + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
