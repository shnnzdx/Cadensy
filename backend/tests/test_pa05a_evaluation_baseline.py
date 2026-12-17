import socket
from dataclasses import replace
from datetime import date, datetime, timezone

import pytest

from evals.planner.contracts import EvaluationMode
from evals.planner.live_baseline import FactReview, LIVE_CASES, compose_live, live_run_budget
from evals.planner.measurement import interval_union_ms, trace_measurements
from evals.planner.pa05a import pilot_configuration
from evals.planner.runner import build_dry_run_plan, run_planner_evaluation_async


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def deny(*args, **kwargs):
        raise AssertionError("Network access forbidden in baseline tests")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")


def test_pilot_configuration_and_fingerprint(monkeypatch):
    config = pilot_configuration()
    plan = build_dry_run_plan(**config)
    assert plan.mode is EvaluationMode.CONTROLLED
    assert [c.split("_")[0] for c in plan.case_ids] == ["S03", "P02", "R02"]
    assert (plan.max_planned_planner_attempts, plan.max_planned_summary_attempts) == (36, 9)
    assert (plan.max_planned_research_requests, plan.max_planned_live_provider_requests) == (72, 0)
    assert plan.per_run_deadline_seconds == 120
    assert plan.context_profile["case_overrides"] == {}
    assert not plan.paid_calls_authorized
    assert len(plan.configuration_fingerprint) == 64
    assert plan.configuration_fingerprint == build_dry_run_plan(**config).configuration_fingerprint
    changed = dict(config, thinking_mode="enabled")
    assert plan.configuration_fingerprint != build_dry_run_plan(**changed).configuration_fingerprint
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-v4-pro")
    assert build_dry_run_plan(**pilot_configuration()).conservative_max_cost_usd is None


def test_live_is_independent_and_fails_closed(monkeypatch):
    assert [case.case_id for case in LIVE_CASES] == ["L01", "L02", "L03"]
    for case in LIVE_CASES:
        brief = case.brief()
        assert brief.start_date <= brief.end_date
        assert brief.participant_count == len(case.profiles)
        assert case.required and case.research and case.acceptance
    assert FactReview(entity="unknown").verdict == "unverified"
    assert live_run_budget().lifecycle.overall_deadline_seconds == 120
    with pytest.raises(PermissionError):
        compose_live("L01")
    with pytest.raises(ValueError):
        compose_live("unknown", owner_authorized=True)
    monkeypatch.delenv("GEOAPIFY_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        compose_live("L01", owner_authorized=True)
    with pytest.raises(NotImplementedError):
        run_planner_evaluation_async(mode=EvaluationMode.LIVE, allow_paid=True).send(None)
    with pytest.raises(PermissionError):
        run_planner_evaluation_async(**pilot_configuration()).send(None)


def test_live_composition_is_local_until_invocation(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-test-key")
    monkeypatch.setenv("GEOAPIFY_API_KEY", "synthetic-test-geo")
    composition = compose_live("L02", owner_authorized=True)
    assert composition["geo_provider"].provider_name == "geoapify_places"
    assert composition["routing_provider"].provider_name == "geoapify_routing"
    assert composition["trip_reader"] is not None


def test_live_fact_review_requires_applicable_independent_evidence():
    day = date(2027, 6, 8)
    review = FactReview(
        entity="Synthetic branch", source_url="https://example.org/menu",
        retrieved_at=datetime(2026, 12, 17, tzinfo=timezone.utc), applicable_date=day,
        price=1000, currency="JPY", audience="adult", verdict="verified",
    )
    assert review.verification_status(date_required=day, fields=("price",)) == "verified"
    assert replace(review, audience=None).verification_status(date_required=day, fields=("price",)) == "unverified"
    assert replace(review, conflicting_sources=("other",)).verification_status(
        date_required=day, fields=("price",)) == "unverified"
    assert review.verification_status(date_required=date(2027, 6, 9), fields=("price",)) == "unverified"


def test_trace_wall_time_does_not_sum_parallel_calls():
    assert interval_union_ms([(0, 10), (5, 15), (20, 25)]) == 20
    events = [
        {"event_type": "model_attempt_started", "elapsed_ms": 0},
        {"event_type": "model_attempt_finished", "elapsed_ms": 10, "payload": {"latency_ms": 10}},
        {"event_type": "tool_call_finished", "elapsed_ms": 30, "payload": {"tool_name": "search_web", "latency_ms": 20}},
        {"event_type": "tool_call_finished", "elapsed_ms": 35, "payload": {"tool_name": "search_places", "latency_ms": 15}},
        {"event_type": "tool_call_requested", "elapsed_ms": 36, "payload": {"tool_name": "optimize_itinerary"}},
        {"event_type": "draft_updated", "elapsed_ms": 40, "payload": {"status": "draft_updated", "activity_count": 2}},
        {"event_type": "validation_completed", "elapsed_ms": 45, "payload": {"is_valid": True}},
    ]
    measured = trace_measurements(events)
    assert measured["model_wall_ms_observed"] == 10
    assert measured["research_tool_wall_ms_observed"] == 25
    assert measured["time_to_first_valid_draft_ms"] == 45
    assert measured["model_attempts_before_valid_draft"] == 1
    assert measured["optimization_invocations"] == 1
    assert measured["provider_wall_ms"] is None
    assert trace_measurements([])["time_to_first_valid_draft_ms"] is None
