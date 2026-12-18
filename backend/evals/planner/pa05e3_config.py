"""Frozen candidate configuration. Importing this module performs no I/O."""
from dataclasses import asdict
import hashlib
import json

from . import live_baseline as live

MODEL = "deepseek-v4-flash"
FLAGS = {"exact_lookup_enabled": True, "planning_reliability_enabled": True,
         "controlled_draft_enabled": True, "evidence_planning_enabled": True,
         "semantic_repair_enabled": True}


def runtime_options():
    return dict(FLAGS)


def configuration():
    budget = live.live_run_budget()
    assert (budget.max_model_calls, budget.max_summary_model_calls, budget.max_tool_calls,
            budget.research.max_place_queries, budget.lifecycle.overall_deadline_seconds,
            budget.research.max_retries) == (12, 3, 24, 6, 120, 0)
    return {"experiment": "PA-05E.3 Chicago L01", "case": "L01", "model": MODEL,
            "thinking": "disabled", "temperature": 0.2, "max_output_tokens": 2048,
            "model_timeout_seconds": 45,
            "flags": runtime_options(), "budget": asdict(budget), "key_rotation": False,
            "automatic_retries": False, "provider_selection": ["deepseek_search", "deepseek_fetch",
                "geoapify_places_KEY1", "geoapify_routing_KEY2"],
            "requirements": [asdict(r) for r in live.live_request("L01").requirements],
            "dates": [live.LIVE_CASES[0].start.isoformat(), live.LIVE_CASES[0].end.isoformat()]}


def fingerprint():
    return hashlib.sha256(json.dumps(configuration(), sort_keys=True, separators=(",", ":")).encode()).hexdigest()
