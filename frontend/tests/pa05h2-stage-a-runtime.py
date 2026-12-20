"""Run the existing controlled browser runtime with loopback-only Python egress."""
import os
from pathlib import Path
import runpy
import socket
import sys
import json
import re

os.environ["UNSPLASH_ACCESS_KEY"] = ""
os.environ["GEOAPIFY_API_KEY"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""
connect = socket.socket.connect
connect_ex = socket.socket.connect_ex
getaddrinfo = socket.getaddrinfo


def check(host):
    if host not in (None, "localhost", "127.0.0.1", "::1"):
        raise OSError("Stage A external network blocked")


def guarded_connect(sock, address):
    check(address[0] if isinstance(address, tuple) else "non-IP")
    return connect(sock, address)


def guarded_connect_ex(sock, address):
    check(address[0] if isinstance(address, tuple) else "non-IP")
    return connect_ex(sock, address)


def guarded_dns(host, *args, **kwargs):
    check(host)
    return getaddrinfo(host, *args, **kwargs)


socket.socket.connect = guarded_connect
socket.socket.connect_ex = guarded_connect_ex
socket.getaddrinfo = guarded_dns
if os.environ.get("CADENSY_STAGE_A_DIAG") == "1":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
    from app.agents.planner_agent import runtime
    finalize = runtime._finalize_outcome
    def traced_finalize(**kwargs):
        w = kwargs["workspace"]
        m = kwargs["metrics"]
        result = finalize(**kwargs)
        from langchain_core.messages import ToolMessage
        tool_results = []
        for message in kwargs.get("messages", ()):
            if isinstance(message, ToolMessage) and isinstance(message.content, str):
                fields = re.findall(r'"(status|code|next_action)"\s*:\s*"([A-Za-z_]+)"', message.content)
                tool_results.append(dict(fields))
        entry = {
            "stage_a_finalize": True, "status": result.status.value,
            "draft_present": w.draft_itinerary is not None,
            "first_draft_present": w.first_draft_turn is not None,
            "snapshot_stale": bool(w.snapshot_stale),
            "invalid_tool_call_unrecovered": bool(w.invalid_tool_call_unrecovered),
            "repair_active": bool(w.repair_active),
            "cleanup_completed": m.cleanup_completed,
            "unfinished_sync_operations": bool(m.unfinished_sync_operations),
            "cancellation": m.cancellation_state.value,
            "termination": m.termination_reason.value,
            "tool_names": list(w.tool_call_names),
            "tool_results": tool_results,
            "skeleton_present": w.planning_skeleton is not None,
            "shortlist_count": len(w.discovery_shortlist_ids),
            "evidence_count": len(w.evidence_by_place_id),
            "progression_events": [
                {k: v for k, v in event.items() if k in ("kind", "reason") and
                 isinstance(v, str) and re.fullmatch(r"[A-Za-z_]+", v)}
                for event in m.reliability_diagnostics
            ],
            "discovery": [
                {k: v for k, v in event.items() if k in (
                    "raw_received", "unique_retrieved", "eligible", "shortlist",
                    "rejected_count", "rejected_by_reason", "provider_error_count",
                    "retrieval_calls") and isinstance(v, (int, dict))}
                for event in m.reliability_diagnostics if event.get("kind") == "discovery_funnel"
            ],
            "validation_codes": [f.code for f in result.validation.findings],
        }
        trace = Path(os.environ["CADENSY_E2E_RUNTIME_CONTROL_DIR"]) / "pa04d-trace.jsonl"
        trace.parent.mkdir(parents=True, exist_ok=True)
        with trace.open("a", encoding="utf8") as out:
            out.write(json.dumps(entry) + "\n")
        return result
    runtime._finalize_outcome = traced_finalize
runpy.run_path(str(Path(__file__).with_name("pa05h2-controlled-runtime.py")), run_name="__main__")
