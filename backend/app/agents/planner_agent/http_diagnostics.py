"""Opt-in, URL-free HTTP diagnostics for isolated Planner evaluation."""

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from time import monotonic

import httpx

from .execution_measurements import current_measurements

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
    return _events.get() is not None or current_measurements() is not None


def current_http_diagnostics():
    """Return the active opt-in collector for a nested evaluation boundary."""
    return _events.get()


def _request_shape(request):
    """Describe only the structure of URL parameters. Never retain their text."""
    params = request.url.params
    spatial = params.get("filter", "")
    prefix = spatial.partition(":")[0].lower()
    mode = prefix if prefix in {"circle", "place", "rect", "polygon"} else (
        "other" if spatial else "none")
    radius = None
    if mode == "circle":
        parts = spatial.partition(":")[2].split(",")
        if len(parts) == 3 and parts[2].isdigit() and len(parts[2]) <= 6:
            radius = int(parts[2])
    timeout = request.extensions.get("timeout", {})
    timeout = timeout if isinstance(timeout, dict) else {}
    return {
        "query_in_url": any(key in params for key in ("text", "name", "q", "query")),
        "category_count": len([part for part in params.get("categories", "").split(",") if part]),
        "spatial_filter": mode,
        "radius_m": radius,
        "timeout_seconds": {key: value if type(value) in (int, float) and 0 <= value <= 3600 else None
                            for key in ("connect", "read", "write", "pool")
                            for value in (timeout.get(key),)},
    }


def _error_type(error):
    for cls in (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout,
                httpx.TimeoutException, asyncio.CancelledError, httpx.ConnectError,
                httpx.ReadError, httpx.WriteError, httpx.HTTPError):
        if isinstance(error, cls):
            return cls.__name__
    return None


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
                   "exception_type": _error_type(error), "request_shape": _request_shape(request),
                   "elapsed_ms": round((monotonic() - started) * 1000, 2)})


class DiagnosticClient(httpx.Client):
    def send(self, request, **kwargs):
        started = monotonic()
        measurements = current_measurements()
        if measurements is not None:
            measurements.http_started(_STAGES.get((request.url.host, request.url.path), "other"))
        failed = True
        try:
            response = super().send(request, **kwargs)
        except httpx.HTTPError as exc:
            _record(request, started, error=exc)
            raise
        else:
            failed = not response.is_success
            _record(request, started, response=response)
            return response
        finally:
            if measurements is not None:
                measurements.http_finished(failed=failed)


class DiagnosticAsyncClient(httpx.AsyncClient):
    async def send(self, request, **kwargs):
        started = monotonic()
        measurements = current_measurements()
        if measurements is not None:
            measurements.http_started(_STAGES.get((request.url.host, request.url.path), "other"))
        failed = True
        try:
            response = await super().send(request, **kwargs)
        except (httpx.HTTPError, asyncio.CancelledError) as exc:
            _record(request, started, error=exc)
            raise
        else:
            failed = not response.is_success
            _record(request, started, response=response)
            return response
        finally:
            if measurements is not None:
                measurements.http_finished(failed=failed)
