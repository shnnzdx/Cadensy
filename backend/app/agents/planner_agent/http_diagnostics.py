"""Opt-in, URL-free HTTP diagnostics for isolated Planner evaluation."""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

import httpx

_events = ContextVar("planner_http_diagnostics", default=None)
_STAGES = {
    ("api.geoapify.com", "/v1/geocode/search"): "geocoding",
    ("api.geoapify.com", "/v2/places"): "places",
    ("api.geoapify.com", "/v2/place-details"): "details",
    ("api.geoapify.com", "/v1/routing"): "routing",
    ("api.deepseek.com", "/v1/tools/search"): "search",
    ("api.deepseek.com", "/v1/tools/fetch"): "fetch",
}


@contextmanager
def capture_http_diagnostics():
    """Collect bounded metadata only. No URLs, headers, queries or bodies are retained."""
    events = []
    token = _events.set(events)
    try:
        yield events
    finally:
        _events.reset(token)


def diagnostics_active():
    return _events.get() is not None


def _record(request, started, response=None, error=None):
    events = _events.get()
    if events is None or len(events) >= 256:
        return
    status = response.status_code if response is not None else None
    outcome = ("cancelled" if isinstance(error, asyncio.CancelledError) else
               "timeout" if isinstance(error, httpx.TimeoutException) else
               "transport_error" if error else
               "authentication" if status in (401, 403) else
               "rate_limited" if status == 429 else
               "http_error" if status is not None and status >= 400 else "response")
    if outcome == "response" and response is not None:
        try:
            data = response.json()
            if isinstance(data, dict) and any(
                key in data and data[key] == [] for key in ("features", "results")
            ):
                outcome = "empty"
        except (ValueError, httpx.ResponseNotRead):
            pass
    events.append({"stage": _STAGES.get((request.url.host, request.url.path), "other"),
                   "status_code": status, "outcome": outcome,
                   "elapsed_ms": round((monotonic() - started) * 1000, 2)})


class DiagnosticClient(httpx.Client):
    def send(self, request, **kwargs):
        started = monotonic()
        try:
            response = super().send(request, **kwargs)
        except httpx.HTTPError as exc:
            _record(request, started, error=exc)
            raise
        _record(request, started, response=response)
        return response


class DiagnosticAsyncClient(httpx.AsyncClient):
    async def send(self, request, **kwargs):
        started = monotonic()
        try:
            response = await super().send(request, **kwargs)
        except (httpx.HTTPError, asyncio.CancelledError) as exc:
            _record(request, started, error=exc)
            raise
        _record(request, started, response=response)
        return response
