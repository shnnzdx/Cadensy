"""PA-05C zero-paid contracts. All provider traffic uses MockTransport."""
import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path

import httpx
import pytest

from evals.planner.pa05c_exact_lookup import (
    Boundary, NAMES, execute, quota_verified, distance_km,
)
from evals.planner.pa05c_references import REFERENCES
from tests.test_pa05_exact_entity_resolution import no_network
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter

KEYS = ("synthetic-key-one", "synthetic-key-two")


def quota():
    return {"utc_date": datetime.now(timezone.utc).date().isoformat(),
            "owner_confirmed_available_credits": 3000,
            "scope": "KEY1 forward and KEY2 walking routes", "source": "Owner confirmation"}


def mock_response(request):
    if request.url.path == "/v1/routing":
        return httpx.Response(200, json={"features": [{"properties": {"distance": 5000, "time": 3600}}]})
    text = request.url.params["text"]
    name, city = next((n, c) for n, c in NAMES if text == f"{n}, {c}")
    ref = REFERENCES[name]
    street = {"Art Institute of Chicago": "South Michigan Avenue",
              "Chicago Architecture Center": "East Wacker Drive",
              "The Metropolitan Museum of Art": "Fifth Avenue",
              "Museum of Modern Art": "West 53rd Street"}[name]
    return httpx.Response(200, json={"results": [{
        "place_id": name, "name": name, "city": city, "country": "United States",
        "country_code": "us", "state": "Illinois" if city == "Chicago" else "New York",
        "street": street, "formatted": " ".join(ref["address_tokens"]) + " " + street + ", " + city,
        "lat": ref["coordinates"][0], "lon": ref["coordinates"][1],
        "result_type": "building", "rank": {"confidence": .9}}]})


def run_mock(tmp_path, handler):
    transport = httpx.MockTransport(handler)
    return execute(tmp_path / "run", quota=quota(), keys=KEYS, implementation_sha="test",
                   sync_transport=transport, async_transport=transport)


def test_full_runtime_path_and_exclusive_checkpoint(tmp_path):
    calls = []
    def respond(request):
        calls.append((request.url.path, request.headers["x-api-key"]))
        return mock_response(request)
    result = run_mock(tmp_path, respond)
    assert result["status"] == "PASS", result
    assert calls == [("/v1/geocode/search", KEYS[0])]*4 + [("/v1/routing", KEYS[1])]*2
    assert all(e["eligible_count"] == 1 and e["registered"] for e in result["entities"])
    assert all(d["unknown_prices"] and not d["complete_validation"] for d in result["drafts"])
    assert len(json.loads((tmp_path / "run/report.json").read_text())["http_events"]) == 6
    with pytest.raises(FileExistsError):
        run_mock(tmp_path, respond)
    assert len(calls) == 6


@pytest.mark.parametrize("status", [401, 403, 429])
def test_stop_after_auth_or_rate_limit(tmp_path, status):
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(status)
    result = run_mock(tmp_path, respond)
    assert result["stopped"] and len(calls) == len(result["http_events"]) == 1
    assert result["http_events"][0]["status_code"] == status


def test_timeout_no_retry_and_no_dependent_route(tmp_path):
    calls = []
    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ReadTimeout("synthetic", request=request)
        return mock_response(request)
    result = run_mock(tmp_path, respond)
    assert result["status"] == "PARTIAL"
    assert len(calls) == 5
    assert result["routes"][0]["status"] == "BLOCKED"
    assert result["http_events"][0]["outcome"] == "ReadTimeout"


def test_ambiguous_identity_never_routes(tmp_path):
    def respond(request):
        response = mock_response(request)
        if request.url.path == "/v1/geocode/search" and "Art Institute" in request.url.params["text"]:
            data = response.json()
            data["results"].append(dict(data["results"][0], place_id="other"))
            return httpx.Response(200, json=data)
        return response
    result = run_mock(tmp_path, respond)
    assert result["status"] == "PARTIAL"
    assert result["routes"][0]["status"] == "BLOCKED"
    assert len(result["http_events"]) == 5


@pytest.mark.parametrize("asynchronous", [False, True])
def test_boundary_blocks_wrong_endpoint_and_repeat(asynchronous):
    calls = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or mock_response(r))
    gate = Boundary(KEYS, lambda: None, sync_transport=transport, async_transport=transport)
    gate.stage = ("forward", *NAMES[0])
    url = "https://api.geoapify.com/v1/geocode/search"
    params = {"text": ", ".join(NAMES[0]), "limit": "10", "format": "json", "lang": "en", "bias": "countrycode:none"}
    async def run():
        async with httpx.AsyncClient(transport=gate) as client:
            await client.get(url, params=params, headers={"x-api-key": KEYS[0]})
            with pytest.raises(httpx.RequestError):
                await client.get(url, params=params, headers={"x-api-key": KEYS[0]})
    if asynchronous:
        asyncio.run(run())
    else:
        with httpx.Client(transport=gate) as client:
            client.get(url, params=params, headers={"x-api-key": KEYS[0]})
            with pytest.raises(httpx.RequestError):
                client.get("https://api.geoapify.com/v2/places", headers={"x-api-key": KEYS[0]})
    assert len(calls) == 1 and gate.stopped and len(gate.events) == 1


def test_quota_and_redaction(tmp_path):
    assert quota_verified(quota())
    assert not quota_verified(dict(quota(), utc_date="2000-01-01"))
    with pytest.raises(PermissionError):
        execute(tmp_path / "no", quota={}, keys=KEYS, implementation_sha="test")
    result = run_mock(tmp_path, mock_response)
    payload = json.dumps(result)
    assert all(key not in payload for key in KEYS)
    assert "x-api-key" not in payload


def test_credential_echo_stops_without_persisting_secret(tmp_path):
    calls = []
    def respond(request):
        calls.append(request)
        response = mock_response(request)
        data = response.json()
        data["results"][0]["name"] = KEYS[0]
        return httpx.Response(200, json=data)
    result = run_mock(tmp_path, respond)
    assert result["stopped"] and len(calls) == 1
    assert KEYS[0] not in (tmp_path / "run/report.json").read_text(encoding="utf8")


def test_malformed_response_preserves_checkpoint_and_continues(tmp_path):
    calls = []
    def respond(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(200, content=b"not-json")
        return mock_response(request)
    result = run_mock(tmp_path, respond)
    assert result["status"] == "PARTIAL" and len(calls) == 5
    assert result["http_events"][0]["parse"] == "invalid_json"
    assert (tmp_path / "run/live_started.json").exists()


def test_wrong_role_blocked_before_dispatch():
    calls = []
    transport = httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200))
    gate = Boundary(KEYS, lambda: None, sync_transport=transport, async_transport=transport)
    gate.stage = ("forward", *NAMES[0])
    with httpx.Client(transport=gate) as client:
        with pytest.raises(httpx.RequestError):
            client.get("https://api.geoapify.com/v1/geocode/search",
                params=GeoapifyPlacesAdapter._exact_params(*NAMES[0]),
                headers={"x-api-key": KEYS[1]})
    assert gate.stopped and not calls and not gate.events


def test_live_moma_saturated_response_remains_blocked():
    # Sanitized reconstruction of the observed ten-result response. IDs are synthetic.
    from app.agents.planner_agent.providers import ProviderUnavailableError
    names = ["Museum of Modern Art (MoMA) films", "Museum of Modern Art (MoMA) films",
             "New York", "MoMA", "Museum of Modern Art", "National Museum of Modern Art",
             "Heide Museum of Modern Art", "Museum of Modern Art", "Museum of Modern Art",
             "Bechtler Museum Of Modern Art"]
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(200, json={"results": [
            {"place_id": f"synthetic-{i}", "name": name} for i, name in enumerate(names)]})
    transport = httpx.MockTransport(respond)
    adapter = GeoapifyPlacesAdapter(api_key=KEYS[0], transport=transport, async_transport=transport)
    with pytest.raises(ProviderUnavailableError) as error:
        adapter.lookup_exact(entity_name="Museum of Modern Art", destination="New York")
    assert error.value.code == "invalid_response"
    assert len(calls) == 1
