"""Run-local aggregate timings for the initial Planner generation worker.

No responses, arguments, identities or exception text are retained. The active
collector follows asyncio tasks and asyncio.to_thread; the provider proxy also
holds the collector explicitly for synchronous/async adapter invocations.
"""
from collections import Counter
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from functools import wraps
import inspect
import threading
from time import perf_counter

_active = ContextVar("planner_execution_measurements", default=None)
_PROVIDER_METHODS = frozenset({
    "search", "asearch", "extract", "aextract", "search_places", "asearch_places",
    "get_place_details", "aget_place_details", "lookup_exact", "alookup_exact",
    "get_route", "aget_route",
})
_HTTP_STAGES = frozenset({"geocoding", "places", "details", "routing", "search", "fetch", "other"})


class _Timing:
    """Summed intervals and their union, including elapsed time of open calls."""
    def __init__(self):
        self.calls = self.failures = 0
        self.total = self.wall = 0.0
        self.active = {}
        self.wall_start = None

    def begin(self, now):
        token = object()
        if not self.active:
            self.wall_start = now
        self.active[token] = now
        self.calls += 1
        return token

    def end(self, token, now, failed):
        self.total += now - self.active.pop(token)
        self.failures += int(failed)
        if not self.active:
            self.wall += now - self.wall_start
            self.wall_start = None

    def elapsed_ms(self, now):
        return round((self.total + sum(now - start for start in self.active.values())) * 1000, 2)

    def wall_ms(self, now):
        return round((self.wall + (now - self.wall_start if self.active else 0)) * 1000, 2)


class ExecutionMeasurements:
    def __init__(self):
        self._lock = threading.Lock()
        self._timings = {kind: _Timing() for kind in ("provider", "optimization", "validation", "repair", "optimization_repair")}
        self._http_attempts = Counter()
        self._http_failures = self._http_inflight = self._provider_cache_hits = 0
        self._model_snapshot = self._router_cache_hits = None

    @contextmanager
    def activate(self):
        token = _active.set(self)
        try:
            yield self
        finally:
            _active.reset(token)

    def bind_usage(self, *, model_snapshot=None, router_cache_hits=None):
        """Bind the existing canonical ledgers, not a second model counter."""
        with self._lock:
            if model_snapshot is not None:
                self._model_snapshot = model_snapshot
            if router_cache_hits is not None:
                self._router_cache_hits = router_cache_hits

    @contextmanager
    def measure(self, kind):
        combined = kind in ("optimization", "repair")
        with self._lock:
            now = perf_counter()
            token = self._timings[kind].begin(now)
            shared = self._timings["optimization_repair"].begin(now) if combined else None
        failed = True
        try:
            yield
            failed = False
        finally:
            with self._lock:
                now = perf_counter()
                self._timings[kind].end(token, now, failed)
                if combined:
                    self._timings["optimization_repair"].end(shared, now, failed)

    def timed_provider(self, provider):
        """Count each actual public adapter invocation, not getattr or router cache hits."""
        if provider is None:
            return None
        measurements = self

        class TimedProvider:
            def __getattr__(self, name):
                method = getattr(provider, name)
                if name not in _PROVIDER_METHODS or not callable(method):
                    return method
                if inspect.iscoroutinefunction(method):
                    @wraps(method)
                    async def measured(*args, **kwargs):
                        with measurements.activate(), measurements.measure("provider"):
                            return await method(*args, **kwargs)
                    return measured

                @wraps(method)
                def measured(*args, **kwargs):
                    with measurements.activate(), measurements.measure("provider"):
                        return method(*args, **kwargs)
                return measured

        return TimedProvider()

    def http_started(self, stage):
        with self._lock:
            self._http_attempts[stage if stage in _HTTP_STAGES else "other"] += 1
            self._http_inflight += 1

    def http_finished(self, *, failed):
        with self._lock:
            self._http_inflight -= 1
            self._http_failures += int(failed)

    def provider_cache_hit(self):
        with self._lock:
            self._provider_cache_hits += 1

    def snapshot(self):
        with self._lock:
            now = perf_counter()
            result = {}
            for kind in ("provider", "optimization", "validation", "repair"):
                timing = self._timings[kind]
                result.update({f"{kind}_calls": timing.calls,
                               f"{kind}_call_ms": timing.elapsed_ms(now),
                               f"{kind}_calls_inflight": len(timing.active)})
            provider = self._timings["provider"]
            result.update(provider_failures=provider.failures,
                          provider_wall_ms=provider.wall_ms(now),
                          provider_http_attempts=sum(self._http_attempts.values()),
                          provider_http_failures=self._http_failures,
                          provider_http_inflight=self._http_inflight,
                          provider_http_by_stage=dict(self._http_attempts),
                          provider_cache_hits=self._provider_cache_hits,
                          # Optimization and repair may nest; never sum the same interval twice.
                          optimization_repair_call_ms=self._timings["optimization_repair"].wall_ms(now))
            model_snapshot, router_cache_hits = self._model_snapshot, self._router_cache_hits
        result.update(model_snapshot() if model_snapshot else {
            "main_attempts": None, "summary_attempts": None, "failed_model_attempts": None,
            "model_ms": None, "model_attempts_inflight": None, "input_tokens_reported": None,
            "output_tokens_reported": None, "token_usage_complete": None,
        })
        result["cache_hits"] = router_cache_hits() if router_cache_hits else None
        return result


def current_measurements():
    return _active.get()


def measure_execution(kind):
    """Measure an actual deterministic computation, not its enclosing model tool."""
    collector = current_measurements()
    return collector.measure(kind) if collector is not None else nullcontext()


def measured_execution(kind):
    def decorate(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            with measure_execution(kind):
                return fn(*args, **kwargs)
        return wrapper
    return decorate
