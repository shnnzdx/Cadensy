from evals.planner.pa05_preflight import preflight


def test_preflight_keeps_costs_and_authorization_separate():
    plan = preflight()
    assert plan["holdout"]["case_count"] == 2
    assert plan["live"]["case_ids"] == ["L01"]
    assert plan["live_estimate"]["model_usd_max_attempts_cache_miss"] == {
        "off_peak": 0.090432, "peak": 0.180864}
    assert plan["live_estimate"]["deepseek_search_usd"] == 0.0045
    assert plan["live_estimate"]["deepseek_fetch_usd"] == 0.003
    assert plan["live_estimate"]["billing_usd"] is None
    assert not plan["paid_calls_authorized"]
    assert len(plan["live_review_checklist"]) == 9
