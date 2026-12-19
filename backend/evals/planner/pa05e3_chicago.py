"""Candidate runner. No live execution entry point is exposed by the CLI."""
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from app.agents.planner_agent import run_planner_agent_async
from app.agents.planner_agent.http_diagnostics import capture_http_diagnostics
from . import live_baseline as live
from . import pa05d_chicago as prior
from .checkpoint import CheckpointStore, atomic_json
from .pa05e3_config import MODEL, configuration, fingerprint, runtime_options
from .runner import _git_info, _runtime_source_sha256

REPORTS = Path(__file__).resolve().parents[1] / "reports"
MANIFEST = REPORTS / "pa05e21a_final_preflight_offline_v1/candidate_manifest.json"
OUTPUT = REPORTS / "pa05e3_chicago_l01_live_v1"


def manifest():
    root = Path(__file__).resolve().parent
    files = ("pa05e3_chicago.py", "pa05e3_config.py", "live_baseline.py", "pa05d_chicago.py", "runner.py")
    digest = hashlib.sha256()
    for name in files:
        digest.update(name.encode())
        digest.update((root / name).read_text(encoding="utf8").encode())
    return {"state": "PREFLIGHT_ONLY", "authorization": "NOT_AUTHORIZED",
            "configuration": configuration(), "configuration_fingerprint": fingerprint(),
            "runtime_sha256": _runtime_source_sha256(), "runner_sha256": digest.hexdigest(), "output_exists": OUTPUT.exists(),
            "live_started": False, "requires_separate_owner_authorization": True}


def verify_frozen(*, require_clean=False):
    frozen = json.loads(MANIFEST.read_text(encoding="utf8"))
    current = manifest()
    if any(json.dumps(frozen.get(k), sort_keys=True) != json.dumps(current[k], sort_keys=True)
           for k in ("state", "authorization", "configuration", "configuration_fingerprint", "runtime_sha256",
                     "runner_sha256", "live_started", "requires_separate_owner_authorization")):
        raise RuntimeError("Candidate manifest does not match current source and configuration")
    if current["output_exists"]:
        raise FileExistsError("A live output directory already exists")
    if datetime.now(ZoneInfo("America/Chicago")).date() > live.LIVE_CASES[0].start:
        raise RuntimeError("Frozen travel dates have passed")
    if require_clean and _git_info()[1]:
        raise RuntimeError("Live execution requires a clean reviewed worktree")
    return current


def summarize(result, events, http_events, budget=None):
    """Codes and counts only. Model purpose is inferred solely from explicit tool names."""
    m = result.metrics
    budget = budget or live.live_run_budget()
    diagnostics = m.reliability_diagnostics
    counts = Counter(e.get("kind", "unknown") for e in diagnostics)
    activities = [a for d in (result.draft_itinerary.days if result.draft_itinerary else ()) for a in d.activities]
    actions = Counter(m.tool_names_called)
    purpose = {"update_planning_skeleton": "semantic_planning", "search_places": "exploration",
        "search_web": "exploration", "read_web_page": "fact_interpretation",
        "record_research_fact": "fact_interpretation", "repair_itinerary": "repair",
        "validate_draft_itinerary": "validation_request", "submit_planner_outcome": "finalization"}
    purpose_counts = Counter()
    for name, n in actions.items():
        if not name.startswith("program_"):
            purpose_counts[purpose.get(name, "unknown")] += n
    installed = [e for e in diagnostics if e.get("kind") == "draft_installed"]
    ready = [e for e in diagnostics if e.get("kind") == "readiness" and e.get("supported")]
    intents = [e for e in diagnostics if e.get("kind") == "semantic_intent_updated"]
    research = [e for e in diagnostics if e.get("kind") == "research_result"]
    program = {name: n for name, n in actions.items() if name.startswith("program_")}
    requested = [e for e in events if e["event_type"] == "tool_call_requested"]
    model_drafts = [e for e in events if e["event_type"] == "draft_updated"
                    and e["payload"].get("status") == "draft_updated"]
    first_install = installed[0] if installed else None
    first_ms = (first_install.get("elapsed_ms") if first_install and first_install.get("turn") == m.first_draft_turn
                and not first_install.get("replaced") else model_drafts[0].get("elapsed_ms") if model_drafts else None)
    model_validations = [e for e in events if e["event_type"] == "validation_completed"]
    program_validations = [e for e in diagnostics if e.get("kind") == "validation_executed"]
    return {**prior.diagnostics(events, http_events, result),
        "main_model_attempts": m.main_model_attempts, "main_model_successes": m.main_model_calls,
        "summary_model_attempts": m.summary_model_attempts,
        "model_requested_tool_calls": len(requested), "charged_tool_calls": m.tool_calls,
        "charged_model_tools": m.tool_calls - sum(program.values()),
        "remaining": {"main": max(0, budget.max_model_calls - m.main_model_attempts),
                      "summary": max(0, budget.max_summary_model_calls - m.summary_model_attempts),
                      "tools": max(0, budget.max_tool_calls - m.tool_calls)},
        "draft_creation_count": int(m.first_draft_turn is not None),
        "draft_update_count": sum(bool(e.get("replaced")) for e in installed) + sum(
            e["payload"].get("created") is False for e in model_drafts),
        "draft_updates": len(installed) + len(model_drafts),
        "first_draft_ms": first_ms, "first_valid_draft_ms": next(
            (e.get("elapsed_ms") for e in installed if e.get("valid")), None),
        "validation_attempts": len(program_validations) + len(model_validations),
        "model_draft_requests": sum(e["payload"].get("tool_name") in
            {"update_draft_itinerary", "optimize_itinerary", "repair_itinerary"} for e in requested),
        "model_created_drafts": sum(e["payload"].get("created") is True for e in model_drafts),
        "model_draft_writes": len(model_drafts), "program_construction_attempts": counts["draft_attempt"],
        "program_created_drafts": sum(not e.get("replaced", False) for e in installed),
        "candidate_replacements": sum(bool(e.get("replaced")) for e in installed),
        "program_revalidations": counts["revalidation"], "program_validation_executions": len(program_validations),
        "model_validation_events": len(model_validations), "first_successful_draft_turn": m.first_draft_turn,
        "logical_usage": {"places": m.place_queries, "search": m.web_search_requests,
                          "extract": m.web_extract_requests, "route": m.route_queries},
        "policy_blocks": m.security_blocks, "budget_blocks": counts["tool_budget_blocked"],
        "program_actions": program,
        "model_roles": dict(Counter(e["payload"].get("role", "unknown") for e in events
            if e["event_type"] in {"model_attempt_started", "summary_attempt_started"})),
        "explicit_action_purposes": dict(purpose_counts), "action_counts": dict(actions),
        "first_ready_turn": ready[0].get("turn") if ready else None,
        "first_construction_turn": installed[0].get("turn") if installed else None,
        "first_valid_candidate_turn": next((e.get("turn") for e in installed if e.get("valid")), None),
        "duration_sources": dict(Counter(a.duration_source or "unknown" for a in activities)),
        "semantic_planning_updates": len(intents),
        "proposed_duration_estimates": sum(e.get("estimates", 0) for e in intents),
        "semantic_repair_responses": counts["semantic_repair_response"],
        "research_results": dict(Counter(e.get("gap_kind", "unknown") + ":" + e.get("status", "unknown")
                                         for e in research)),
        "research_deduplications": counts["research_deduplicated"],
        "controller_events": dict(counts), "program_research_charges": sum(
            n for name, n in actions.items() if name.startswith("program_")),
        "semantic_repair_requests": counts["semantic_repair_requested"],
        "candidate_installations": len(installed), "preserved_candidates": counts["preserved"],
        "token_usage": {"input": m.input_tokens_reported, "output": m.output_tokens_reported},
        "estimated_model_cost_usd": live._model_cost_estimate(events)}


async def run_chicago(*, owner_authorized=False, quota_confirmed=False):
    """One future attempt only after independent Owner and quota authorization."""
    if owner_authorized is not True or quota_confirmed is not True:
        raise PermissionError("Separate Owner and quota authorization required")
    frozen = verify_frozen(require_clean=True)
    from app.agents.base import provider_catalog
    if provider_catalog()["deepseek"].model != MODEL:
        raise RuntimeError("Configured model differs from the frozen candidate")
    composition = live.compose_live("L01", owner_authorized=True, frozen_exact=True)
    composition.pop("_geoapify_failover_counts", None)
    sha, dirty = _git_info()
    if dirty:
        raise RuntimeError("Live execution requires a clean reviewed worktree")
    store = CheckpointStore(OUTPUT)
    observer = prior.ActionObserver(store.root / "actions.jsonl")
    http_events = []
    fp = fingerprint()
    atomic_json(store.root / "manifest.json", {**frozen, "git_sha": sha, "owner_authorized": True,
        "state": "IN_PROGRESS", "live_started": True})
    try:
        with capture_http_diagnostics() as http_events:
            result = await run_planner_agent_async(live.live_request("L01"), **composition,
                **runtime_options(), observer=observer)
        events = [e.to_dict() for e in observer.events]
        store.save(1, case_id="L01", config_id="pa05e3_frozen", trial=1, run_result=result,
            observer=observer, events=events, runtime_sha=sha, dirty_worktree=dirty,
            runtime_source_hash=frozen["runtime_sha256"], fingerprint=fp,
            canaries=composition["protected_secrets"], outbound_leaks=())
        summary = summarize(result, events, http_events)
        atomic_json(store.root / "summary.json", summary)
        store.state("REVIEW_PENDING", checkpoint="checkpoints/case-0001.json")
        return summary
    except BaseException as exc:
        if observer.events and not (store.cases / "case-0001.json").exists():
            store.save_partial(case_id="L01", observer=observer, canaries=composition["protected_secrets"],
                runtime_sha=sha, runtime_source_hash=frozen["runtime_sha256"], fingerprint=fp)
        store.state("PARTIAL", error_type=type(exc).__name__, automatic_restart=False)
        raise
    finally:
        atomic_json(store.root / "http_diagnostics.json", http_events)


if __name__ == "__main__":
    print(json.dumps(manifest(), indent=2))
