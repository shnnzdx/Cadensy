"""Isolated Stage B wire and worker bindings. Never imported by production."""
import asyncio
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from functools import partial
import json
from pathlib import Path
import threading
from unittest.mock import patch

import httpx

from app.domain.plans import planner_integration as product
from app.agents.planner_agent.runtime import build_deepseek_chat_model
from app.agents.planner_agent.providers import (
    DeepSeekSearchAdapter, DeepSeekFetchAdapter, GeoapifyPlacesAdapter,
)
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from evals.planner.pa05h2_stage_a import CITIES, Ledger, Rejected

RUN = ContextVar("pa05h2_run", default=None)


class SyncGate(httpx.BaseTransport):
    """Borrow a generation-owned transport. Provider clients may close freely."""
    def __init__(self, ledger, inner):
        self.ledger, self.inner = ledger, inner

    def handle_request(self, request):
        request.read()
        self.ledger.reserve(request)
        return self.inner.handle_request(request)


class AsyncGate(httpx.AsyncBaseTransport):
    def __init__(self, ledger, inner):
        self.ledger, self.inner = ledger, inner

    async def handle_async_request(self, request):
        await request.aread()
        self.ledger.reserve(request)
        return await self.inner.handle_async_request(request)


class RunWire:
    """One generation owns both pools. The async pool closes on its serving loop."""
    def __init__(self, ledger, sync_inner, async_inner):
        self.sync_inner, self.async_inner = sync_inner, async_inner
        self.sync_gate = SyncGate(ledger, sync_inner)
        self.async_gate = AsyncGate(ledger, async_inner)
        self.sync = httpx.Client(transport=self.sync_gate, trust_env=False, follow_redirects=False)
        self.async_client = httpx.AsyncClient(
            transport=self.async_gate, trust_env=False, follow_redirects=False)
        self.async_closed = False

    async def close_async(self):
        if not self.async_closed:
            await self.async_client.aclose()
            await self.async_inner.aclose()
            self.async_closed = True

    def close(self):
        # If execution failed before entering the planner loop, the pool is unused.
        try:
            if not self.async_closed:
                asyncio.run(self.close_async())
        finally:
            self.sync.close()
            self.sync_inner.close()


def real_pools():
    return (httpx.HTTPTransport(retries=0, trust_env=False),
            httpx.AsyncHTTPTransport(retries=0, trust_env=False))


@contextmanager
def install(ledger, registry, pools=real_pools, on_finish=lambda: None):
    """Install once in the isolated API/worker process before serving requests."""
    original_generate, original_execute = product.generate_next, product._execute
    serial = threading.Lock()

    def current():
        wire = RUN.get()
        if wire is None:
            raise Rejected("generation_not_allowed")
        return wire

    def model_factory(**kwargs):
        wire = current()
        return build_deepseek_chat_model(
            **kwargs, http_client=wire.sync, http_async_client=wire.async_client)

    def provider_factory(factory, **kwargs):
        wire = current()
        return factory(**kwargs, transport=wire.sync_gate, async_transport=wire.async_gate)

    async def execute(*args, **kwargs):
        wire = current()
        try:
            return await original_execute(*args, **kwargs)
        finally:
            await wire.close_async()

    def generate(session_factory, trip_id, *args, **kwargs):
        # The browser registers each newly created trip in the owned control directory.
        # A second claim, an unknown trip, or an overlapping generation fails closed.
        mapping = json.loads(Path(registry).read_text(encoding="utf8"))
        city = mapping.get(str(trip_id))
        if city not in CITIES or not serial.acquire(blocking=False):
            raise Rejected("generation_not_allowed")
        try:
            if len(ledger.generations) >= len(CITIES) or CITIES[len(ledger.generations)] != city:
                raise Rejected("generation_order")
            with ledger.generation(city):
                wire = RunWire(ledger, *pools())
                token = RUN.set(wire)
                try:
                    return original_generate(session_factory, trip_id, *args, **kwargs)
                finally:
                    RUN.reset(token)
                    wire.close()
                    on_finish()
        finally:
            serial.release()

    with ExitStack() as stack:
        stack.enter_context(patch.object(product, "generate_next", generate))
        stack.enter_context(patch.object(product, "_execute", execute))
        stack.enter_context(patch.object(product, "build_deepseek_chat_model", model_factory))
        for name, factory in (("DeepSeekSearchAdapter", DeepSeekSearchAdapter),
                              ("DeepSeekFetchAdapter", DeepSeekFetchAdapter),
                              ("GeoapifyPlacesAdapter", GeoapifyPlacesAdapter),
                              ("GeoapifyRoutingAdapter", GeoapifyRoutingAdapter)):
            stack.enter_context(patch.object(product, name, partial(provider_factory, factory)))
        yield


def ledger_summary(ledger):
    """Only fixed categories and totals. Never serialize URLs, bodies or headers."""
    with ledger.lock:
        return {"generations": sorted(ledger.generations),
                "attempts": {city: {kind: n for (c, kind), n in ledger.counts.items() if c == city}
                             for city in CITIES},
                "model_usd_reserved": str(ledger.reserved),
                "search_fetch_usd_reserved": str(ledger.provider_reserved),
                "blocked": dict(ledger.blocked)}
