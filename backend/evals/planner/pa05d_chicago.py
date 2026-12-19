"""Single authorized Chicago L01 evaluation on the PA-05C runtime baseline."""
import asyncio
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
import hashlib
import json
import re
from zoneinfo import ZoneInfo

from app.agents.planner_agent import EvaluationObserver, run_planner_agent_async
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from . import live_baseline as live
from .checkpoint import CheckpointStore, atomic_json, atomic_text
from .runner import _runtime_source_sha256, DEEPSEEK_FLASH_PRICING_USD_PER_1M

BASELINE_SHA = "368c17f2f31eeb0a292176b0b9c7f1f31b631239"
RUNTIME_SHA256 = "e49002db035702c05acfc22392d58e2ecc6c259150cd4fb74ecdb7788a0b0c98"
OUTPUT = Path(__file__).resolve().parents[1] / "reports/pa05d_chicago_l01_live_v1"


def preflight():
    from app.agents.base import provider_catalog
    plan = live.live_dry_run()
    budget = live.live_run_budget()
    attempts = budget.max_model_calls + budget.max_summary_model_calls
    inputs = attempts * budget.context.model_context_window
    outputs = attempts * 2048
    costs = {name: round((inputs * rate["cache_miss_input"] + outputs * rate["output"]) / 1e6, 6)
             for name, rate in DEEPSEEK_FLASH_PRICING_USD_PER_1M.items()}
    config = provider_catalog()["deepseek"]
    keys = [os.environ.get(f"GEOAPIFY_API_KEY{i}", "").strip() for i in (1, 2)]
    config_ok = (config.model == plan["model"] and bool(config.api_key)
                 and (config.base_url or "").rstrip("/") == "https://api.deepseek.com"
                 and all(keys) and keys[0] != keys[1])
    today = datetime.now(ZoneInfo("America/Chicago")).date()
    return {"case": "L01", "baseline_sha": BASELINE_SHA, "runtime_sha256": _runtime_source_sha256(),
        "baseline_matches": _runtime_source_sha256() == RUNTIME_SHA256,
        "dates": plan["case_dates"], "dates_valid": today <= live.LIVE_CASES[0].start,
        "configuration_ready": bool(config_ok), "configured_model": config.model,
        "model": plan["model"], "thinking": plan["thinking"], "temperature": plan["temperature"],
        "max_output_tokens": 2048, "max_main": budget.max_model_calls,
        "max_summary": budget.max_summary_model_calls, "deadline_seconds": 120,
        "research_limits": plan["provider_limits"], "max_research_http": 30,
        "http_bound_reason": "6 search + 4 fetch + 6 place operations x up to 2 HTTP + 8 routing",
        "estimated_input_tokens": inputs, "estimated_output_tokens": outputs,
        "model_usd_100pct_cache_miss": costs, "search_fetch_usd_max_estimate": .0075,
        "estimated_total_usd": {k: round(v + .0075, 6) for k,v in costs.items()},
        "pricing_source": "https://api-docs.deepseek.com/quick_start/pricing/",
        "pricing_checked": "2026-12-18", "cost_is_guaranteed_cap": False,
        "geo_quota_evidence": "Owner confirmed 3000 available on 2026-12-18; subsequent consumption not independently measured",
        "deepseek_quota_evidence": "Owner confirmed sufficient balance for the estimate on 2026-12-18; hard limits unspecified",
        "exact_lookup_enabled": True, "automatic_retries": False, "key_rotation": False,
        "output_exists": OUTPUT.exists(), "configuration_fingerprint": plan["configuration_fingerprint"]}


class ActionObserver(EvaluationObserver):
    """Keep structured actions only. Discard model content and free-form arguments."""
    def __init__(self, event_path):
        super().__init__()
        self.event_path = Path(event_path)
        self.seen_tools = set()
        self._write_lock = threading.Lock()

    def record(self, event_type, payload=None, *, tool_call_id=None):
        with self._write_lock:
            self._record_action(event_type, payload, tool_call_id=tool_call_id)

    def _record_action(self, event_type, payload=None, *, tool_call_id=None):
        p = payload or {}
        safe = {}
        numeric = ("est_input_tokens", "est_output_tokens", "reported_input_tokens",
                   "reported_output_tokens", "reported_cache_hit_tokens", "reported_cache_miss_tokens",
                   "valid_tool_call_count", "invalid_tool_call_count", "latency_ms", "message_count",
                   "activity_count", "error_count", "anchor_chars")
        for key in numeric:
            if type(p.get(key)) in (int, float):
                safe[key] = p[key]
        for key in ("role", "tool_name", "status", "termination_reason", "termination_detail",
                    "error_type", "argument_parsing_status", "finish_reason",
                    "observed_model_name", "system_fingerprint"):
            value = p.get(key)
            if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", value):
                safe[key] = value
        for key in ("is_valid", "completion_ready"):
            if isinstance(p.get(key), bool):
                safe[key] = p[key]
        if event_type == "tool_call_requested":
            signature = hashlib.sha256(json.dumps([p.get("tool_name"), p.get("args")],
                sort_keys=True, default=str).encode()).digest()
            safe["repeated"] = signature in self.seen_tools
            self.seen_tools.add(signature)
        if event_type in {"tool_call_finished", "tool_call_error"}:
            result = p.get("result")
            if isinstance(result, dict):
                status = result.get("status")
                if isinstance(status, str) and re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", status):
                    safe["result_status"] = status
                if isinstance(result.get("is_valid"), bool):
                    safe["is_valid"] = result["is_valid"]
        if event_type in {"model_attempt_finished", "summary_attempt_finished"}:
            safe["tool_names"] = [c["name"] for c in p.get("tool_calls", ())
                                  if isinstance(c, dict) and isinstance(c.get("name"), str)
                                  and re.fullmatch(r"[a-z_]{1,80}", c["name"])]
        super().record(event_type, safe, tool_call_id=tool_call_id)
        # Append only the sanitized event. Each line survives an interrupted run.
        with self._lock:
            event = self.events[-1].to_dict()
            with self.event_path.open("a", encoding="utf8") as f:
                f.write(json.dumps(event, ensure_ascii=False) + "\n")

    def record_validation_snapshot(self, report_dict):
        super().record_validation_snapshot({"is_valid": bool(report_dict.get("is_valid")),
            "error_count": len(report_dict.get("errors") or [])})


def diagnostics(events, http_events, result=None):
    def payload(e): return e.get("payload") or {}
    def of(kind): return [e for e in events if e["event_type"] == kind]
    models, summaries = of("model_attempt_started"), of("summary_attempt_started")
    finished = of("model_attempt_finished") + of("summary_attempt_finished")
    fields = ("reported_input_tokens", "reported_output_tokens")
    tokens = {k: sum(payload(e).get(k, 0) or 0 for e in finished) for k in fields}
    valid = [e for e in of("validation_completed") if payload(e).get("is_valid")]
    drafts = [e for e in of("draft_updated") if payload(e).get("status") == "draft_updated"]
    tools = of("tool_call_requested")
    counts = {}
    for e in http_events:
        stage = e.get("stage", "other")
        counts[stage] = counts.get(stage, 0) + 1
    return {"main_model_attempts": len(models), "summary_model_attempts": len(summaries),
        "tokens": tokens, "token_usage_complete": bool(finished) and all(
            all(type(payload(e).get(k)) is int for k in fields) for e in finished)
            and not (of("model_attempt_failed") or of("summary_attempt_failed")),
        "tool_sequence": [payload(e).get("tool_name") for e in tools],
        "repeated_tool_requests": sum(bool(payload(e).get("repeated")) for e in tools),
        "tool_errors": len(of("tool_call_error")) + len(of("tool_call_schema_error")) + sum(
            payload(e).get("result_status") in {"rejected", "blocked", "budget_exceeded", "invalid_request"}
            for e in of("tool_call_finished")),
        "draft_creation_count": int(bool(drafts)), "draft_update_count": max(0, len(drafts)-1),
        "draft_updates": len(drafts),
        "first_draft_ms": drafts[0]["elapsed_ms"] if drafts else None,
        "first_valid_draft_ms": valid[0]["elapsed_ms"] if valid else None,
        "validation_attempts": len(of("validation_completed")),
        "provider_http_requests": len(http_events), "provider_http_by_stage": counts,
        "provider_latency_ms": round(sum(e.get("elapsed_ms") or 0 for e in http_events), 2),
        "remaining": {"main": max(0, 12-len(models)), "summary": max(0, 3-len(summaries)),
                      "tools": max(0, 24-len(tools))},
        "outcome": result.status.value if result else None,
        "termination_reason": result.metrics.termination_reason.value if result else None,
        "termination_detail": result.metrics.termination_detail if result else None,
        "completion_checks": [{"code": c.code, "status": c.status.value}
                              for c in (result.completion_checks or ())] if result else [],
        "validation_error_codes": sorted({f.code for f in result.validation.errors}) if result else [],
        "unmet_completion_codes": [c.code for c in (result.completion_checks or ())
                                   if c.status.value != "satisfied"] if result else [],
        "runtime_metrics": {"retries": result.metrics.retries, "failovers": result.metrics.failovers,
            "budget_exhausted": result.metrics.budget_exhausted,
            "remaining_place_queries": max(0, 6-result.metrics.place_queries),
            "remaining_route_queries": max(0, 8-result.metrics.route_queries),
            "remaining_search_requests": max(0, 6-result.metrics.web_search_requests),
            "remaining_extract_requests": max(0, 4-result.metrics.web_extract_requests)}
            if result and result.metrics else None}


async def run_chicago(*, owner_authorized=False, quota_confirmed=False):
    """One attempt only. Requires separate Owner authorization and quota confirmation."""
    if owner_authorized is not True or quota_confirmed is not True:
        raise PermissionError("Separate Owner authorization and quota confirmation required")
    plan = preflight()
    if not plan["baseline_matches"] or not plan["dates_valid"] or not plan["configuration_ready"]:
        raise RuntimeError("Frozen runtime, dates or approved configuration do not match")
    if OUTPUT.exists():
        raise FileExistsError("A live attempt already exists")
    composition = live.compose_live("L01", owner_authorized=True, frozen_exact=True)
    composition.pop("_geoapify_failover_counts", None)
    store = CheckpointStore(OUTPUT)
    observer = ActionObserver(store.root / "actions.jsonl")
    http_events = []
    try:
        with capture_http_diagnostics() as http_events:
            result = await run_planner_agent_async(live.live_request("L01"), **composition,
                exact_lookup_enabled=True, observer=observer)
        events = [e.to_dict() for e in observer.events]
        from .runner import _git_info
        sha, dirty = _git_info()
        fingerprint = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
        store.save(1, case_id="L01", config_id="pa05d_frozen_exact", trial=1,
            run_result=result, observer=observer, events=events, runtime_sha=sha,
            dirty_worktree=dirty, runtime_source_hash=RUNTIME_SHA256, fingerprint=fingerprint,
            canaries=composition["protected_secrets"], outbound_leaks=())
        saved = json.loads((store.cases / "case-0001.json").read_text(encoding="utf8"))
        summary = diagnostics(events, http_events, result)
        summary.update(status="REVIEW_PENDING", estimated_model_cost_usd=live._model_cost_estimate(events),
                       independent_quality="unknown", provider_billing_usd=None,
                       completion_requirements=[{"kind": r.kind, "fact_type": r.fact_type}
                                                for r in live.live_request("L01").requirements])
        atomic_json(store.root / "summary.json", summary)
        atomic_json(store.root / "manifest.json", {"baseline_sha": BASELINE_SHA,
            "runtime_sha256": RUNTIME_SHA256, "git_sha": sha, "dirty_worktree": dirty,
            "preflight": plan, "model_metadata": saved["model_metadata"], "owner_authorized": True})
        store.state("REVIEW_PENDING", checkpoint="checkpoints/case-0001.json")
        return summary
    except BaseException as exc:
        if observer.events and not (store.cases / "case-0001.json").exists():
            store.save_partial(case_id="L01", observer=observer, canaries=composition["protected_secrets"],
                runtime_sha=BASELINE_SHA, runtime_source_hash=RUNTIME_SHA256,
                fingerprint=plan["configuration_fingerprint"])
        store.state("PARTIAL", error_type=type(exc).__name__, automatic_restart=False)
        raise
    finally:
        atomic_json(store.root / "http_diagnostics.json", http_events)


if __name__ == "__main__":
    print(json.dumps(preflight(), indent=2))
