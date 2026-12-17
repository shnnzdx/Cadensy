"""Zero-paid PA-05 preflight summaries. No credentials or provider calls."""
from dataclasses import asdict
import json

from .live_baseline import live_dry_run
from .pa05_holdout import holdout_configuration
from .runner import DEEPSEEK_FLASH_PRICING_USD_PER_1M, build_dry_run_plan

# Standalone Search/Fetch rates, published 2026-12-17.
SEARCH_FETCH_USD_PER_REQUEST = 0.75 / 1000

LIVE_REVIEW_CHECKLIST = (
    "Resolve each required venue to its exact identity, address and branch.",
    "Check scheduled local start/end against date-specific public hours and last entry.",
    "Check holiday closures, special exhibitions and exceptions for each date.",
    "Verify price, currency, adult applicability, residency and extra ticket requirements.",
    "Verify each directed route, mode, departure date/time and travel duration.",
    "Verify applicable per-person fares, transfers and reliable upper bounds; retain unknowns.",
    "Sum all applicable activities, meals and ground transport per person against the ceiling.",
    "Check both named required activities and their required opening-hour and price evidence.",
    "Record source URLs, retrieval time, applicable dates and unresolved conflicts independently.",
)


def preflight():
    holdout = asdict(build_dry_run_plan(**holdout_configuration()))
    live = live_dry_run()
    attempts = live["maximum_main_attempts"] + live["maximum_summary_attempts"]
    context = live["per_case_budget"]["context"]["model_context_window"]
    output = live["max_output_tokens"]
    model = {}
    for period, rates in DEEPSEEK_FLASH_PRICING_USD_PER_1M.items():
        model[period] = round(attempts * (context * rates["cache_miss_input"]
                              + output * rates["output"]) / 1_000_000, 6)
    limits = live["provider_limits"]
    search = round(limits["deepseek_search"] * SEARCH_FETCH_USD_PER_REQUEST, 6)
    fetch = round(limits["deepseek_fetch"] * SEARCH_FETCH_USD_PER_REQUEST, 6)
    return {
        "holdout": holdout, "blocked_cases": ["H01_osaka_multiday_dietary"],
        "live": live, "live_review_checklist": LIVE_REVIEW_CHECKLIST,
        "live_estimate": {
            "model_usd_max_attempts_cache_miss": model,
            "deepseek_search_usd": search, "deepseek_fetch_usd": fetch,
            "model_and_search_fetch_usd": {
                period: round(cost + search + fetch, 6) for period, cost in model.items()},
            "geoapify": "6 combined place operations and 8 routes; geocoding may add up to 6 HTTP requests. "
                        "Illustrative 14–26 credits for simple local requests, depending on returned places "
                        "and geocoding. Actual credits and USD depend on account plan and usage.",
            "billing_usd": None,
        },
        "suggested_owner_budgets_usd": {"holdout": 0.50, "live": 0.50},
        "budget_note": "Suggestions only. Live assumes existing Geoapify quota; verify account limits and "
                       "pricing before authorization. Provider billing is not guaranteed.",
        "paid_calls_authorized": False,
    }


if __name__ == "__main__":
    print(json.dumps(preflight(), indent=2, ensure_ascii=False))

