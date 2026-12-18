"""Project an existing V2 run to code-only evidence. Never invokes a model."""
import argparse
import hashlib
import json
from pathlib import Path


def project(source):
    files = sorted(p for p in source.iterdir() if p.is_file())
    read = lambda p: json.loads(p.read_text(encoding="utf8"))
    summary = read(source / "summary.json")
    attempts = []
    for path in sorted(source.glob("result-*.json")):
        row = read(path)
        quality = row.get("quality", {})
        proposal = row.get("proposal", {})
        activities = proposal.get("activity_intents", [])
        safe = {k: row.get(k) for k in ("attempt", "transport_success", "response_received", "parse_success",
            "schema_success", "semantic_success", "scheduling_ready", "http_requests")}
        # Only publish model names from the known, public set.
        for key in ("requested_model", "response_model"):
            value = row.get(key)
            safe[key] = value if value in {"deepseek-flash", "DeepSeek-V4.1-Flash-1214"} else None
        safe["model_identity_status"] = row.get("model_identity_status") if row.get("model_identity_status") in {
            "exact", "owner_declared_alias", "unexpected", "unavailable"} else "unknown"
        safe["usage"] = {k: v for k in ("input_tokens", "output_tokens", "total_tokens")
                         if type(v := row.get("usage", {}).get(k)) is int}
        safe["quality"] = {k: quality.get(k) for k in ("required_dispositions", "scheduled_places",
            "covered_dates", "duration_decisions", "estimated_durations", "unknown_durations")}
        safe["duration_dispositions"] = [a["duration"]["disposition"] for a in activities
            if a.get("duration", {}).get("disposition") in {"verified", "estimated", "insufficient_basis", "needs_clarification"}]
        safe["scheduling"] = {k: row.get("scheduling", {}).get(k) for k in
            ("attempted", "provisional_draft", "independently_valid", "full_completion")}
        attempts.append(safe)
    return {"experiment": "PA-05E.4.1 V2", "evidence_type": "sanitized observed results",
        "summary": {k: summary[k] for k in ("attempts_reserved", "model_http_requests", "travel_provider_http",
            "automatic_retries", "full_l01_runs", "stopped", "elapsed_seconds", "results_written", "v1_included")},
        "attempts": attempts, "billing_usd": "unavailable",
        "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files},
        "note": "Original proposals and execution markers remain local. V1 is excluded."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "summary.json").write_text(json.dumps(project(args.source), indent=2) + "\n", encoding="utf8")
