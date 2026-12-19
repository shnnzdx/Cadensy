"""Single authorized PA-05D.1 Chicago retest. Importing never invokes a provider."""
import asyncio
import hashlib
import json
from pathlib import Path

from app.agents.planner_agent import run_planner_agent_async
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from . import live_baseline as live
from . import pa05d_chicago as previous
from .checkpoint import CheckpointStore, atomic_json
from .runner import _git_info, _runtime_source_sha256

BASELINE_SHA = "df5e4cff50422f18902499ee689148049b4dbd47"
RUNTIME_SHA256 = "1329cf22ba155e6961bd75e39d208a51fbd2966fd6a0ad9c4647d0dc239443bf"
OUTPUT = Path(__file__).resolve().parents[1] / "reports/pa05d1_chicago_l01_live_v1"


def preflight():
    p = previous.preflight()
    return {**p, "baseline_sha": BASELINE_SHA,
            "baseline_matches": _runtime_source_sha256() == RUNTIME_SHA256,
            "runtime_sha256": _runtime_source_sha256(), "output_exists": OUTPUT.exists(),
            "planning_reliability_enabled": True, "exact_lookup_enabled": True,
            "authorization_scope": "One Chicago L01 retest, unchanged budgets and model",
            "geo_quota_evidence": "Owner reported 3000 available on December 18; subsequent PA-05C and PA-05D usage recorded, balance not independently verified",
            "deepseek_quota_evidence": "Owner previously confirmed sufficient balance for approximately $0.19; actual billing and remaining balance unverified"}


async def run_chicago(*, owner_authorized=False):
    if owner_authorized is not True:
        raise PermissionError("Separate Owner authorization required")
    plan = preflight()
    if not all(plan[k] for k in ("baseline_matches", "dates_valid", "configuration_ready")):
        raise RuntimeError("Frozen runtime, dates or approved configuration do not match")
    if plan["output_exists"]:
        raise FileExistsError("A retest already exists")
    request = live.live_request("L01")
    assert (request.budget.max_model_calls, request.budget.max_summary_model_calls,
            request.budget.max_tool_calls, request.budget.research.max_place_queries,
            request.budget.lifecycle.overall_deadline_seconds, request.budget.research.max_retries) == (12, 3, 24, 6, 120, 0)
    composition = live.compose_live("L01", owner_authorized=True, frozen_exact=True)
    composition.pop("_geoapify_failover_counts", None)
    store = CheckpointStore(OUTPUT)
    observer = previous.ActionObserver(store.root / "actions.jsonl")
    sha, dirty = _git_info()
    fingerprint = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()
    atomic_json(store.root / "manifest.json", {"git_sha": sha, "dirty_worktree": dirty,
        "preflight": plan, "owner_authorized": True, "configuration_fingerprint": fingerprint})
    http_events = []
    try:
        with capture_http_diagnostics() as http_events:
            result = await run_planner_agent_async(request, **composition, exact_lookup_enabled=True,
                planning_reliability_enabled=True, observer=observer)
        events = [e.to_dict() for e in observer.events]
        store.save(1, case_id="L01", config_id="pa05d1_frozen", trial=1,
            run_result=result, observer=observer, events=events, runtime_sha=sha,
            dirty_worktree=dirty, runtime_source_hash=RUNTIME_SHA256, fingerprint=fingerprint,
            canaries=composition["protected_secrets"], outbound_leaks=())
        summary = previous.diagnostics(events, http_events, result)
        m = result.metrics
        research = [e for e in m.reliability_diagnostics if e["kind"] == "research_operation"]
        blocked = [e for e in m.reliability_diagnostics if e["kind"] == "research_blocked"]
        required = [e for e in m.reliability_diagnostics if e["kind"] == "required_resolution"]
        summary.update(status="REVIEW_PENDING", first_draft_turn=m.first_draft_turn,
            draft_updates=m.draft_update_count, validation_attempts=m.validation_attempt_count,
            main_model_attempts=m.main_model_attempts, summary_model_attempts=m.summary_model_attempts,
            logical_place_queries=m.place_queries, web_searches=m.web_search_requests,
            web_extracts=m.web_extract_requests, route_queries=m.route_queries,
            remaining_main=max(0, 12-m.main_model_attempts), remaining_places=max(0, 6-m.place_queries),
            remaining_tools=max(0, 24-m.tool_calls), required_resolution=required,
            research_operations=research, blocked_research=blocked,
            prevented_repeats=sum(e.get("reason_code") == "REPEATED_BLOCKED_REQUEST" for e in blocked),
            estimated_model_cost_usd=live._model_cost_estimate(events),
            provider_billing_usd=None, independent_quality="unknown")
        atomic_json(store.root / "summary.json", summary)
        store.state("REVIEW_PENDING", checkpoint="checkpoints/case-0001.json")
        return summary
    except BaseException as exc:
        if observer.events and not (store.cases / "case-0001.json").exists():
            store.save_partial(case_id="L01", observer=observer, canaries=composition["protected_secrets"],
                runtime_sha=sha, runtime_source_hash=RUNTIME_SHA256, fingerprint=fingerprint)
        store.state("PARTIAL", error_type=type(exc).__name__, automatic_restart=False)
        raise
    finally:
        atomic_json(store.root / "http_diagnostics.json", http_events)


if __name__ == "__main__":
    print(json.dumps(preflight(), indent=2))
