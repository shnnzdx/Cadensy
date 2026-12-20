"""No network: exercise the product composition and wire limits with synthetic data."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import json
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

import httpx
import pytest

from app.domain.plans import planner_integration as product
from evals.planner import pa05g3_eval as g3
from evals.planner.pa05g1_cases import FrozenTripReader, FrozenPlaceReader
from evals.planner.pa05e21_graph import network_fence
from evals.planner.pa05h2_stage_a import Gate, Ledger, Rejected, controlled_product, consume_marker, ENDPOINTS, LIMITS


def model_request(content=""):
    return httpx.Request("POST", "https://api.deepseek.com/chat/completions", json={
        "model": "deepseek-flash", "max_tokens": 2048, "temperature": 0.2,
        "thinking": {"type": "disabled"}, "messages": [{"role": "user", "content": content}]})


def test_limits_before_dispatch_and_concurrency():
    dispatched = []
    def handler(request):
        dispatched.append(1)
        if len(dispatched) == 1:
            raise httpx.ReadTimeout("synthetic")
        return httpx.Response(503)
    ledger = Ledger(canaries=("PRIVATE-CANARY",))
    gate = Gate(ledger, httpx.MockTransport(handler))
    with httpx.Client(transport=gate, trust_env=False) as client:
        with ledger.generation("Chicago"):
            with pytest.raises(httpx.ReadTimeout):
                client.send(model_request())
            with pytest.raises(Rejected, match="privacy"):
                client.send(model_request("PRIVATE-CANARY"))
            with pytest.raises(Rejected, match="endpoint"):
                client.get("https://example.com/")
            def attempt(_):
                try:
                    ledger.reserve(model_request())
                    return True
                except Rejected:
                    return False
            # Threads have no implicit city context, so bind it explicitly.
            def scoped_attempt(i):
                from evals.planner.pa05h2_stage_a import CITY
                token = CITY.set("Chicago")
                try:
                    return attempt(i)
                finally:
                    CITY.reset(token)
            with ThreadPoolExecutor(max_workers=8) as pool:
                assert sum(pool.map(scoped_attempt, range(30))) == 11
            with pytest.raises(Rejected, match="attempt_budget"):
                client.send(model_request())
        with pytest.raises(Rejected, match="generation_not_allowed"):
            with ledger.generation("Chicago"):
                pass
    assert len(dispatched) == 1
    assert ledger.reserved > 0


def test_async_provider_and_money_and_marker(tmp_path):
    seen = []
    async def exercise():
        ledger = Ledger(model_cap=Decimal("0"))
        gate = Gate(ledger, httpx.MockTransport(lambda req: seen.append(1) or httpx.Response(200)))
        async with httpx.AsyncClient(transport=gate, trust_env=False) as client:
            with ledger.generation("Lisbon"):
                with pytest.raises(Rejected, match="money_budget"):
                    await client.send(model_request())
                await client.post("https://api.deepseek.com/v1/tools/search")
                await client.post("https://api.deepseek.com/v1/tools/fetch")
        assert ledger.provider_reserved == Decimal("0.00150")
    asyncio.run(exercise())
    assert len(seen) == 2
    marker = tmp_path / "consumed"
    with pytest.raises(Rejected):
        consume_marker(marker, "wrong", "expected")
    consume_marker(marker, "expected", "expected")
    with pytest.raises(FileExistsError):
        consume_marker(marker, "expected", "expected")


def test_all_endpoint_ceilings_across_cities():
    seen = []
    ledger = Ledger(canaries=("PRIVATE-CANARY",), model_cap=Decimal("10"))
    gate = Gate(ledger, httpx.MockTransport(lambda req: seen.append(1) or httpx.Response(500)))
    with httpx.Client(transport=gate, trust_env=False) as client:
        for city in ("Chicago", "Lisbon", "Paris"):
            with ledger.generation(city):
                for (method, host, path), endpoint in ENDPOINTS.items():
                    if path == "/v1/chat/completions":
                        continue
                    if endpoint == "model":
                        for _ in range(LIMITS[endpoint]):
                            client.send(model_request())
                        with pytest.raises(Rejected, match="attempt_budget"):
                            client.send(model_request())
                    else:
                        url = f"https://{host}{path}"
                        with pytest.raises(Rejected, match="privacy"):
                            client.request(method, url + "?q=PRIVATE%2DCANARY")
                        for _ in range(LIMITS[endpoint]):
                            client.request(method, url)
                        with pytest.raises(Rejected, match="attempt_budget"):
                            client.request(method, url)
    assert len(seen) == 3 * sum(LIMITS.values())
    assert sum(n for (_, e), n in ledger.counts.items() if e != "model") == 120


def test_real_product_composition_and_execute_with_mock_wire():
    scenario = g3.build_g31_scenarios()["G31-B"]
    geo = g3.make_geoapify_mock_transport(scenario, expected_api_key="offline-geo")
    model = g3.make_dynamic_deepseek_mock_transport(scenario)
    def dispatch(req):
        return (geo if req.url.host == "api.geoapify.com" else model).handle_request(req)
    ledger = Ledger()
    config = SimpleNamespace(api_key="offline-deepseek", model="deepseek-flash",
                             base_url="https://api.deepseek.com")
    with network_fence() as external, patch.object(product.base, "is_mocked", return_value=False), \
         patch.object(product.base, "deepseek_runtime_configuration_ready", return_value=True), \
         patch.object(product.base, "provider_catalog", return_value={"deepseek": config}), \
         patch.object(product.base, "_clean_env", return_value="offline-geo"), \
         patch.object(product, "SqlAlchemyTripFactsReader", return_value=FrozenTripReader(scenario.brief)), \
         patch.object(product, "CadensyPlaceCacheReader", return_value=FrozenPlaceReader(())), \
         patch.object(product, "read_snapshot", return_value=SimpleNamespace(brief=scenario.brief)), \
         patch.object(product, "publish", return_value={"status": "active"}), \
         controlled_product(ledger, httpx.MockTransport(dispatch), {scenario.brief.trip_id: "Lisbon"}):
        composition = product.compose_next(None)
        assert composition["web_search_providers"] and composition["web_extract_providers"]
        assert all(composition[k] for k in ("geo_provider", "routing_provider", "candidate_discovery_enabled"))
        model_config = composition["model"]
        assert model_config.model_name == "deepseek-flash"
        assert model_config.temperature == 0.2
        assert model_config.request_timeout == 45
        assert model_config.max_retries == 0
        assert model_config.extra_body == {"thinking": {"type": "disabled"}, "max_tokens": 2048}
        result = product.generate_next(MagicMock(), scenario.brief.trip_id, "eval-member", "test-key")
        assert result["status"] == "active"
        with pytest.raises(Rejected, match="generation_not_allowed"):
            product.generate_next(MagicMock(), scenario.brief.trip_id, "eval-member", "test-key")
    assert not external
    assert ledger.counts["Lisbon", "model"] > 0
    assert ledger.counts["Lisbon", "places"] > 0
