"""Generate reproducible offline artifacts using synthetic responses and mock HTTP only."""
import copy
import json
from pathlib import Path
import tempfile

import httpx

from . import pa05e4_semantic_planning as sp
from .pa05e21_graph import network_fence


def synthetic_proposal(data):
    """Test fixture only. Never included in the model messages."""
    return {"activity_intents": [{"place_id": p.id, "disposition": "scheduled",
        "proposed_date": str(data.dates[i % len(data.dates)]), "purpose": "Explore the requested experience",
        "priority": 2, "duration": {"disposition": "estimated", "minutes": 90,
        "uncertainty": "medium", "source": "planning_estimate"}}
        for i, p in enumerate(data.required_places)]}


def run():
    data = sp.frozen_input()
    good = synthetic_proposal(data)
    wire, results = [], {}

    def respond(request):
        body = json.loads(request.content)
        wire.append({"endpoint_matches": str(request.url) == sp.ENDPOINT + "/chat/completions",
            "model": body["model"], "temperature": body["temperature"], "max_tokens": body["max_tokens"],
            "thinking": body["thinking"], "response_format": body["response_format"],
            "tools_present": "tools" in body, "timeout": request.extensions.get("timeout")})
        return httpx.Response(200, json={"id": "offline", "object": "chat.completion", "created": 0,
            "model": sp.MODEL, "choices": [{"index": 0, "message": {"role": "assistant",
            "content": json.dumps(good)}, "finish_reason": "stop"}]})

    timeout_calls = []
    def timeout(request):
        timeout_calls.append(1)
        raise httpx.ReadTimeout("offline timeout", request=request)

    with network_fence() as blocked, tempfile.TemporaryDirectory() as tmp:
        ledger = sp.ExclusiveAttemptLedger(Path(tmp) / "mock-run")
        with httpx.Client(transport=httpx.MockTransport(respond)) as client:
            results["mock_response"] = sp.run_attempt(sp.build_probe_adapter(api_key="offline-placeholder",
                http_client=client), data, ledger)
        with httpx.Client(transport=httpx.MockTransport(timeout)) as client:
            results["mock_timeout"] = sp.run_attempt(sp.build_probe_adapter(api_key="offline-placeholder",
                http_client=client), data, ledger)
        # Illustrative counterfactuals, not a replay of unavailable historical arguments.
        durations_only = copy.deepcopy(good)
        for a in durations_only["activity_intents"]: a["proposed_date"] = None
        dates_only = copy.deepcopy(good)
        for a in dates_only["activity_intents"]:
            a["duration"] = {"disposition": "insufficient_basis", "minutes": None, "uncertainty": None,
                "source": None, "missing_information": "Visit scope"}
        results["simulated_counterfactuals"] = {
            name: sp.parse_response(json.dumps(obj), data) for name, obj in (
                ("durations_without_dates", durations_only), ("dates_without_durations", dates_only),
                ("dates_and_durations", good))}
        blocked_count = len(blocked)
    assert blocked_count == 0 and len(wire) == len(timeout_calls) == 1
    assert results["mock_response"]["scheduling_ready"] and results["mock_timeout"]["failure"] == "timeout"
    return {"evidence_type": "synthetic offline evaluator and mock transport only",
        "real_model_calls": 0, "real_travel_provider_http": 0, "full_l01_runs": 0, "paid_cost_usd": 0,
        "external_connection_attempts": blocked_count, "mock_success_http_requests": len(wire),
        "mock_timeout_http_requests": len(timeout_calls), "mock_wire": wire, **results}


def main():
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    data = sp.frozen_input()
    outputs = {"candidate_manifest.json": sp.manifest(), "frozen_input.json": data.model_dump(mode="json"),
               "output_schema.json": sp.Proposal.model_json_schema(), "results.json": run()}
    for name, value in outputs.items():
        (args.output / name).write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    (args.output / "prompt.txt").write_text(sp.PROMPT + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
