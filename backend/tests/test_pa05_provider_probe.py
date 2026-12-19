import json
import socket

import httpx
import pytest

from evals.planner.pa05_provider_probe import ProbeStopped, bounded_http, execute_probe


def test_probe_requires_authorization(tmp_path):
    with pytest.raises(PermissionError):
        execute_probe(tmp_path / "not-created")
    assert not (tmp_path / "not-created").exists()


def test_http_boundary_stops_on_rate_limit_without_retry():
    events = []
    calls = []
    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(429)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client, bounded_http(events, lambda: None):
        with pytest.raises(ProbeStopped):
            client.get("https://api.geoapify.com/v1/geocode/search")
        with pytest.raises(ProbeStopped):
            client.get("https://api.geoapify.com/v1/geocode/search")
    assert len(calls) == len(events) == 1
    assert events[0]["outcome"] == "rate_limited"


def test_probe_full_path_with_mock_http_only(tmp_path, monkeypatch):
    for k in ("GEOAPIFY_API_KEY1", "GEOAPIFY_API_KEY2", "DEEPSEEK_API_KEY"):
        monkeypatch.setenv(k, "synthetic-" + k)
    def forbidden(*args, **kwargs):
        raise AssertionError("Real network forbidden")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    def respond(self, request):
        path = request.url.path
        if path in ("/v1/geocode/search", "/v2/places"):
            assert request.headers["x-api-key"] == "synthetic-GEOAPIFY_API_KEY1"
            assert request.extensions["timeout"]["read"] == 12
        if path == "/v1/geocode/search":
            assert request.url.params["type"] == "city"
            return httpx.Response(200, json={"results": [{"place_id": "city"}]})
        if path == "/v2/places":
            assert request.url.params["filter"] == "place:city"
            assert len(request.url.params["categories"].split(",")) == 14
            assert request.url.params["limit"] == "10"
            name = request.url.params["name"]
            ident = "a" if name.startswith("Art Institute") else "b"
            return httpx.Response(200, json={"features": [{"properties": {
                "place_id": ident, "name": name, "address_line1": "12 Public Street",
                "address_line2": "Chicago", "lat": 41.8 if ident == "a" else 41.9,
                "lon": -87.6, "categories": ["tourism.sights"]}}]})
        if path == "/v2/place-details":
            return httpx.Response(200, json={"features": [{"properties": {
                "place_id": "a", "name": "Art Institute of Chicago", "address_line1": "12 Public Street",
                "lat": 41.8, "lon": -87.6}}]})
        if path == "/v1/routing":
            return httpx.Response(200, json={"features": [{"properties": {"distance": 100, "time": 80}}]})
        if path == "/v1/tools/search":
            return httpx.Response(200, json={"results": [{"url": "https://www.artic.edu/visit",
                "title": "Visitor hours", "snippet": "Public visiting information"}]})
        if path == "/v1/tools/fetch":
            return httpx.Response(200, json={"content": "Public visiting information"})
        raise AssertionError(path)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    report = execute_probe(tmp_path / "probe", owner_authorized=True)
    assert report["status"] == "PASS"
    # Run-scoped city boundary reuse eliminates the redundant 2nd Chicago geocode (1 geocode + 2 places + 1 details + 1 routing + 1 search + 1 fetch = 7).
    assert len(report["http_events"]) == 7
    assert sum(e["stage"] == "geocoding" for e in report["http_events"]) == 1
    assert all(stage["status"] == "PASS" for stage in report["stages"].values())
    saved = (tmp_path / "probe" / "report.json").read_text(encoding="utf-8")
    assert "synthetic-" not in saved and json.loads(saved)["llm_calls"] == 0
