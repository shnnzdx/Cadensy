"""Generate offline evidence only. Never starts a live run or creates its marker."""
import asyncio
from dataclasses import asdict
import json
from pathlib import Path
from types import SimpleNamespace

import httpx

from app.agents.planner_agent.runtime import build_deepseek_chat_model
from . import pa05e21_facts as facts, pa05e21_graph as graph
from .pa05e21_semantics import Window, evaluate
from .pa05e3_chicago import manifest
from .pa05e3_config import configuration, runtime_options


def semantic_report(graph_result):
    snapshots = [tuple(Window(i["place_id"], i["start"], i["end"], "model") for i in snapshot)
                 for snapshot in graph_result["intent_snapshots"]]
    initial, revised = snapshots[0], snapshots[-1]
    draft = SimpleNamespace(days=[SimpleNamespace(activities=[
        SimpleNamespace(place_id=a["place_id"], start_hour=a["start"], duration_min=a["minutes"])
        for a in graph_result["schedule"]])])
    original = tuple(Window(**w) for w in graph_result["original_windows"])
    model_only = initial
    # Independent hard-constraint probe uses a separately specified caller snapshot.
    hard = tuple(Window(w.place_id, 9, 10, "user_hard") for w in original)
    return {"source": "structured caller preference snapshot and actual scripted graph schedule; hard probes use separate synthetic snapshots",
        "original": [asdict(w) for w in original], "initial": [asdict(w) for w in initial],
        "revised": [asdict(w) for w in revised], "schedule": graph_result["schedule"],
        "user_soft": evaluate(original, initial, revised, draft),
        "model_only": evaluate(model_only, initial, revised, draft),
        "hard_unchanged": evaluate(hard, initial, revised, draft,
                                   hard_before=hard, hard_after=hard),
        "hard_relaxation_probe": evaluate(hard, initial, revised, draft,
                                          hard_before=hard, hard_after=hard[:1]),
        "no_user_windows": evaluate((), initial, revised, draft),
        "authorized_soft_tradeoff": evaluate(original, initial, revised, draft,
            authorized_tradeoffs=(initial[1].place_id,))}


def model_adapter_check():
    calls = []
    def forbidden(request):
        calls.append("unexpected_model_request")
        raise AssertionError("Model invocation forbidden")
    transport = httpx.MockTransport(forbidden)
    with graph.network_fence() as blocked:
        with httpx.Client(transport=transport) as client:
            async_client = httpx.AsyncClient(transport=transport)
            try:
                model = build_deepseek_chat_model(api_key="offline-placeholder", model_name="deepseek-v4-flash",
                    http_client=client, http_async_client=async_client, max_output_tokens=2048)
                result = {"adapter": type(model).__name__, "model": model.model_name,
                          "retries": model.max_retries, "temperature": model.temperature,
                          "timeout_seconds": model.request_timeout,
                          "extra_body": model.extra_body}
            finally:
                asyncio.run(async_client.aclose())
    return {**result, "model_requests": len(calls), "external_attempts": len(blocked)}


def generate(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    results = [graph.run(s, asynchronous=a, user_preferences=s == "C") for s in "ABCDEF" for a in (False, True)]
    l01 = [graph.run("A", asynchronous=a, live_case=True) for a in (False, True)]
    timeout = graph.run("A", fault="timeout")
    flags = []
    keys = tuple(runtime_options())
    for enabled in (0, 3, 4, 5):
        config = {k: i < enabled for i, k in enumerate(keys)}
        flags.append(graph.run("A", flags=config))
    config = configuration()
    research = config["budget"]["research"]
    data = {"mode": "offline_only", "external_network": "blocked DNS and non-loopback sockets",
            "budget_audit": {"model_attempt_ceiling": 15, "provider_http_upper_bound":
                2 * research["max_place_queries"] + research["max_web_searches"] +
                research["max_web_extractions"] + research["max_route_queries"],
                "http_bound_assumption": "at most two HTTP requests per place query; no retries or failover",
                "provider_timeout_seconds": research["http_timeout_seconds"],
                "model_timeout_seconds": config["model_timeout_seconds"],
                "wall_clock_seconds": config["budget"]["lifecycle"]["overall_deadline_seconds"],
                "token_usage_and_cost": "unknown without real provider usage"},
            "semantics": semantic_report(next(r for r in results if r["scenario"] == "C" and not r["async"])),
            "graph": results, "l01_shape_preflight": l01, "timeout": timeout,
            "flag_matrix": flags, "model_adapter": model_adapter_check()}
    for name, value in (("candidate_manifest.json", manifest()), ("results.json", data),
                        ("facts.json", facts.run())):
        (directory / name).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    return data


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    generate(args.output)
