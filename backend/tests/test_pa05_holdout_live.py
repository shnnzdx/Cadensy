import asyncio
import json
import socket
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from app.agents.planner_agent.contracts import PlannerOutcomeStatus, PlannerRunResult, ValidationReport
from evals.planner import live_baseline as live
from evals.planner.pa05_holdout import EXECUTABLE_HOLDOUT_IDS, HOLDOUT_IDS, holdout_configuration
from evals.planner.runner import build_dry_run_plan


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    connect = socket.socket.connect
    def guarded(sock, address):
        if isinstance(address, tuple) and address[0] in {"127.0.0.1", "::1"}:
            return connect(sock, address)
        raise AssertionError("External network forbidden in zero-paid tests")
    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-v4-flash")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    # Historical frozen runner tests use their original reviewed model ID.
    monkeypatch.setattr(live, "provider_catalog", lambda: {"deepseek": SimpleNamespace(
        api_key="offline-placeholder", model="deepseek-v4-flash", base_url="https://api.deepseek.com")})
    monkeypatch.delenv("GEOAPIFY_API_KEY2", raising=False)


def test_holdout_dry_run_excludes_blocked_case():
    config = holdout_configuration()
    plan = build_dry_run_plan(**config)
    assert plan.case_ids == EXECUTABLE_HOLDOUT_IDS == HOLDOUT_IDS[1:]
    assert (plan.max_planned_planner_attempts, plan.max_planned_summary_attempts,
            plan.max_planned_research_requests) == (24, 6, 48)
    assert plan.max_planned_live_provider_requests == plan.max_planned_judge_calls == 0
    assert not plan.paid_calls_authorized and plan.product_equivalent


def test_l01_contract_and_independent_reviews():
    plan = live.live_dry_run()
    request = live.live_request("L01")
    assert plan["case_ids"] == ["L01"] and not plan["execution_enabled"]
    assert plan["provider_limits"] == {"deepseek_search": 6, "deepseek_fetch": 4,
        "geoapify_places_and_details": 6, "geoapify_routing": 8}
    assert request.budget.research.max_retries == 0
    assert [r.kind for r in request.requirements].count("activity") == 2
    assert [r.kind for r in request.requirements].count("fact") == 4
    from app.agents.planner_agent.completion import requirements_from_goal
    assert not requirements_from_goal(request.goal)
    day = date(2026, 12, 22)
    requirements = [{"entity": "Museum", "date": day.isoformat(), "fields": ["price"]}]
    review = live.FactReview(entity="Museum", source_url="https://example.org/tickets",
        retrieved_at=datetime(2026, 12, 17, tzinfo=timezone.utc), applicable_date=day,
        price=20, currency="USD", audience="adult", verdict="verified")
    assert live.evaluate_live_reviews(requirements, ())[0]["status"] == "unverified"
    assert live.evaluate_live_reviews(requirements, (review,))[0]["status"] == "verified"
    assert live.evaluate_live_reviews(requirements, (review, review))[0]["status"] == "unverified"
    mismatch = [dict(requirements[0], claimed_values={"price": 25})]
    assert live.evaluate_live_reviews(mismatch, (review,))[0]["status"] == "claim_mismatch"


def test_live_requires_authorization_before_composition(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No provider composition without authorization")
    monkeypatch.setattr(live, "compose_live", forbidden)
    with pytest.raises(PermissionError):
        asyncio.run(live.run_live_evaluation(output_dir=tmp_path / "not-created"))
    assert not (tmp_path / "not-created").exists()


def test_live_runner_checkpoints_before_review_without_network(tmp_path, monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, tzinfo=timezone.utc)
    monkeypatch.setattr(live, "datetime", FixedDatetime)
    monkeypatch.setattr(live, "compose_live", lambda *a, **k: {"protected_secrets": ("synthetic-secret",)})
    async def scripted(request, **kwargs):
        kwargs["observer"].record("finalization", {"is_valid": False})
        return PlannerRunResult(status=PlannerOutcomeStatus.INCOMPLETE, summary="",
            draft_itinerary=None, validation=ValidationReport(False), task_plan=())
    monkeypatch.setattr("app.agents.planner_agent.run_planner_agent_async", scripted)
    out = tmp_path / "live"
    summary = asyncio.run(live.run_live_evaluation(output_dir=out, owner_authorized=True))
    assert summary["status"] == "REVIEW_PENDING" and summary["independent_quality"] == "unknown"
    assert (out / "checkpoints" / "case-0001.json").exists()
    assert (out / "manifest.json").exists()
    with pytest.raises(FileExistsError):
        asyncio.run(live.run_live_evaluation(output_dir=out, owner_authorized=True))


def test_live_runtime_failure_preserves_redacted_partial_trace(tmp_path, monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, tzinfo=timezone.utc)
    monkeypatch.setattr(live, "datetime", FixedDatetime)
    monkeypatch.setattr(live, "compose_live", lambda *a, **k: {"protected_secrets": ("synthetic-secret",)})
    async def fail(request, **kwargs):
        kwargs["observer"].record("model_attempt_started", {"message": "synthetic-secret"})
        raise RuntimeError("injected failure")
    monkeypatch.setattr("app.agents.planner_agent.run_planner_agent_async", fail)
    out = tmp_path / "partial"
    with pytest.raises(RuntimeError, match="injected failure"):
        asyncio.run(live.run_live_evaluation(output_dir=out, owner_authorized=True))
    partial = (out / "checkpoints" / "case-0001-partial.json").read_text(encoding="utf-8")
    assert "synthetic-secret" not in partial
    assert json.loads(partial)["status"] == "PARTIAL"
    assert json.loads((out / "run_state.json").read_text(encoding="utf-8"))["status"] == "INFRASTRUCTURE_ERROR"


def test_live_wrapper_with_real_runtime_and_frozen_dependencies(tmp_path, monkeypatch):
    from app.agents.planner_agent.capabilities import InMemoryTripFactsReader
    from evals.planner.dataset_v1 import build_brief_from_spec, build_offline_scripted_model, load_planner_dataset_v1
    from evals.planner.environment import build_frozen_readers
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 17, tzinfo=timezone.utc)
    monkeypatch.setattr(live, "datetime", FixedDatetime)
    case = next(c for c in load_planner_dataset_v1() if c.case_id.startswith("H02"))
    trip, places, search, extract, geo, routes, _ = build_frozen_readers(
        case, build_brief_from_spec(case.trip_brief_spec), product_equivalent=True)
    brief = live.LIVE_CASES[0].brief()
    composition = dict(model=build_offline_scripted_model(case),
        trip_reader=InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"eval-member-1"}}),
        place_reader=places, web_search_providers=search, web_extract_providers=extract,
        geo_provider=geo, routing_provider=routes, protected_secrets=("synthetic-secret",))
    monkeypatch.setattr(live, "compose_live", lambda *a, **k: composition)
    result = asyncio.run(live.run_live_evaluation(output_dir=tmp_path / "real-runtime", owner_authorized=True))
    assert result["status"] == "REVIEW_PENDING"
    assert (tmp_path / "real-runtime" / "checkpoints" / "case-0001.json").is_file()

def test_live_geoapify_keys_are_scoped_and_redacted(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("GEOAPIFY_API_KEY0", "places-test-key")
    monkeypatch.setenv("GEOAPIFY_API_KEY1", "routing-test-key")
    monkeypatch.setenv("GEOAPIFY_API_KEY", "legacy-test-key")
    monkeypatch.setattr(live, "provider_catalog", lambda: {"deepseek": SimpleNamespace(
        api_key="model-test-key", model="deepseek-v4-flash", base_url="https://api.deepseek.com")})
    monkeypatch.setattr(live, "build_deepseek_chat_model", lambda **kwargs: object())
    monkeypatch.setattr(live, "GeoapifyPlacesAdapter", lambda **kwargs: kwargs["api_key"])
    monkeypatch.setattr(live, "GeoapifyRoutingAdapter", lambda **kwargs: kwargs["api_key"])
    composition = live.compose_live("L01", owner_authorized=True)
    assert composition["geo_provider"] == "places-test-key"
    assert composition["routing_provider"] == "routing-test-key"
    assert set(composition["protected_secrets"]) == {"model-test-key", "places-test-key", "routing-test-key"}


def test_live_geoapify_partial_pair_fails_closed(monkeypatch):
    monkeypatch.setenv("GEOAPIFY_API_KEY0", "places-test-key")
    monkeypatch.delenv("GEOAPIFY_API_KEY1", raising=False)
    monkeypatch.setenv("GEOAPIFY_API_KEY", "legacy-test-key")
    with pytest.raises(RuntimeError, match="Both Geoapify"):
        live._geoapify_keys()


def test_live_geoapify_legacy_key_remains_supported(monkeypatch):
    monkeypatch.delenv("GEOAPIFY_API_KEY0", raising=False)
    monkeypatch.delenv("GEOAPIFY_API_KEY1", raising=False)
    monkeypatch.setenv("GEOAPIFY_API_KEY", "legacy-test-key")
    assert live._geoapify_keys() == ("legacy-test-key", "legacy-test-key")


def test_live_geoapify_primary_and_backup_keys(monkeypatch):
    for i in range(3):
        monkeypatch.setenv(f"GEOAPIFY_API_KEY{i}", f"test-key-{i}")
    assert live._geoapify_live_keys() == ("test-key-1", "test-key-2", "test-key-0")
    monkeypatch.delenv("GEOAPIFY_API_KEY0")
    with pytest.raises(RuntimeError, match="distinct"):
        live._geoapify_live_keys()
    monkeypatch.setenv("GEOAPIFY_API_KEY0", "test-key-1")
    with pytest.raises(RuntimeError, match="distinct"):
        live._geoapify_live_keys()


def test_live_composition_protects_all_three_keys(monkeypatch):
    from types import SimpleNamespace
    for i in range(3):
        monkeypatch.setenv(f"GEOAPIFY_API_KEY{i}", f"test-key-{i}")
    monkeypatch.setattr(live, "provider_catalog", lambda: {"deepseek": SimpleNamespace(
        api_key="model-test-key", model="deepseek-v4-flash", base_url="https://api.deepseek.com")})
    monkeypatch.setattr(live, "build_deepseek_chat_model", lambda **kwargs: object())
    composition = live.compose_live("L01", owner_authorized=True)
    assert composition["geo_provider"].primary._api_key == "test-key-1"
    assert composition["routing_provider"].primary._api_key == "test-key-2"
    assert composition["geo_provider"].backup._api_key == "test-key-0"
    assert composition["routing_provider"].backup._api_key == "test-key-0"
    assert set(composition["protected_secrets"]) == {"model-test-key", "test-key-0", "test-key-1", "test-key-2"}


@pytest.mark.parametrize("error_kind", ["auth", "rate", "timeout"])
def test_live_geoapify_failover_is_bounded(error_kind):
    from app.agents.planner_agent.providers import (
        ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError,
    )
    calls = []
    errors = {
        "auth": ProviderAuthError("geo", "auth_failed", "test"),
        "rate": ProviderRateLimitError("geo", "test"),
        "timeout": ProviderTimeoutError("geo", "timeout", "test"),
    }
    class Adapter:
        provider_name = "geo"
        def __init__(self, primary):
            self.primary = primary
        async def asearch_places(self, **kwargs):
            calls.append(self.primary)
            if self.primary:
                raise errors[error_kind]
            return ("place",)
        def get_route(self, **kwargs):
            calls.append(self.primary)
            if self.primary:
                raise errors[error_kind]
            return "route"
    counts = {}
    provider = live._GeoapifyFailover(Adapter(True), Adapter(False), counts, "places")
    if error_kind == "timeout":
        with pytest.raises(ProviderTimeoutError):
            asyncio.run(provider.asearch_places(destination="Chicago"))
        assert calls == [True] and counts == {}
    else:
        assert asyncio.run(provider.asearch_places(destination="Chicago")) == ("place",)
        assert provider.get_route() == "route"
        assert calls == [True, False, True, False] and counts == {"places": 2}
