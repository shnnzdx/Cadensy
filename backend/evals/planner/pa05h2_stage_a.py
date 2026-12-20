"""Offline-only product composition checks. No live transport or launch command."""
from collections import Counter
from contextlib import contextmanager, ExitStack
from contextvars import ContextVar
from decimal import Decimal
from functools import partial
import json
from pathlib import Path
import threading
from unittest.mock import patch
from urllib.parse import unquote_plus

import httpx

from app.domain.plans import planner_integration as product
from app.agents.planner_agent.runtime import build_deepseek_chat_model
from app.agents.planner_agent.providers import (
    DeepSeekSearchAdapter, DeepSeekFetchAdapter, GeoapifyPlacesAdapter,
)
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter

CITY = ContextVar("stage_a_city", default=None)
CITIES = ("Chicago", "Lisbon", "Paris")
LIMITS = dict(model=12, geocoding=4, places=10, details=4, routing=12, search=5, fetch=5)
ENDPOINTS = {
    ("POST", "api.deepseek.com", "/chat/completions"): "model",
    ("POST", "api.deepseek.com", "/v1/chat/completions"): "model",
    ("POST", "api.deepseek.com", "/v1/tools/search"): "search",
    ("POST", "api.deepseek.com", "/v1/tools/fetch"): "fetch",
    ("GET", "api.geoapify.com", "/v1/geocode/search"): "geocoding",
    ("GET", "api.geoapify.com", "/v2/places"): "places",
    ("GET", "api.geoapify.com", "/v2/place-details"): "details",
    ("GET", "api.geoapify.com", "/v1/routing"): "routing",
}


class Rejected(httpx.TransportError):
    """Request was rejected before dispatch. Never include request contents."""


class Ledger:
    def __init__(self, canaries=(), model_cap=Decimal("0.20")):
        self.canaries = tuple(c.casefold() for c in canaries if c)
        self.model_cap = model_cap
        self.lock = threading.Lock()
        self.counts = Counter()
        self.generations = set()
        self.reserved = Decimal(0)
        self.provider_reserved = Decimal(0)
        self.blocked = Counter()

    @contextmanager
    def generation(self, city):
        with self.lock:
            if city not in CITIES or city in self.generations or len(self.generations) >= 3:
                raise Rejected("generation_not_allowed")
            self.generations.add(city)
        token = CITY.set(city)
        try:
            yield
        finally:
            CITY.reset(token)

    def reserve(self, request):
        body = request.content
        url = request.url
        city = CITY.get()
        path = url.path
        if path.endswith("/chat/completions") and path not in ("/chat/completions", "/v1/chat/completions"):
            path = ""
        endpoint = ENDPOINTS.get((request.method, url.host, path))
        reason = None
        model_cost = Decimal(0)
        provider_cost = Decimal(0)
        if url.scheme != "https" or url.port not in (None, 443) or url.userinfo or not endpoint:
            reason = "endpoint"
        elif city not in CITIES:
            reason = "generation"
        elif any(c in unquote_plus(str(url) + " " + body.decode("utf8", "replace")).casefold()
                 for c in self.canaries):
            reason = "privacy"
        elif endpoint == "model":
            try:
                payload = json.loads(body)
                if (payload.get("model") != "deepseek-flash" or payload.get("max_tokens") != 2048
                    or payload.get("temperature") != 0.2 or payload.get("thinking") != {"type": "disabled"}
                    or payload.get("stream") or payload.get("max_completion_tokens")):
                    reason = "model_config"
                # Charge all serialized bytes plus protocol overhead as input tokens,
                # at peak cache-miss rates. Keep the full reservation on every outcome.
                model_cost = (Decimal(len(body) + 4096) * Decimal("0.30")
                              + Decimal(2048) * Decimal("1.20")) / Decimal(1000000)
            except (ValueError, TypeError, AttributeError):
                reason = "model_config"
        elif endpoint in ("search", "fetch"):
            provider_cost = Decimal("0.00075")
        with self.lock:
            if not reason and self.counts[city, endpoint] >= LIMITS[endpoint]:
                reason = "attempt_budget"
            if not reason and endpoint != "model" and sum(
                    n for (_, e), n in self.counts.items() if e != "model") >= 120:
                reason = "provider_budget"
            if not reason and self.reserved + model_cost > self.model_cap:
                reason = "money_budget"
            if reason:
                self.blocked[reason] += 1
                raise Rejected(reason)
            self.counts[city, endpoint] += 1
            self.reserved += model_cost
            self.provider_reserved += provider_cost
        return endpoint


class Gate(httpx.BaseTransport, httpx.AsyncBaseTransport):
    """Only controlled responses are accepted during Stage A."""
    def __init__(self, ledger, inner):
        if not isinstance(inner, httpx.MockTransport):
            raise TypeError("Stage A requires an in-memory MockTransport")
        self.ledger, self.inner = ledger, inner

    def handle_request(self, request):
        request.read()
        self.ledger.reserve(request)
        return self.inner.handle_request(request)

    async def handle_async_request(self, request):
        await request.aread()
        self.ledger.reserve(request)
        return await self.inner.handle_async_request(request)


@contextmanager
def controlled_product(ledger, mock_transport, trip_cities=None):
    """Inject controlled wire transports into the real compose_next factory.

    Install once in an isolated test process before starting any worker.
    The normal API, generation runner and publication code remain unchanged.
    """
    gate = Gate(ledger, mock_transport)
    sync = httpx.Client(transport=gate, trust_env=False, follow_redirects=False)
    async_client = httpx.AsyncClient(transport=gate, trust_env=False, follow_redirects=False)
    try:
        with ExitStack() as stack:
            stack.enter_context(patch.object(product, "build_deepseek_chat_model",
                partial(build_deepseek_chat_model, http_client=sync, http_async_client=async_client)))
            for name, factory in (("DeepSeekSearchAdapter", DeepSeekSearchAdapter),
                                  ("DeepSeekFetchAdapter", DeepSeekFetchAdapter),
                                  ("GeoapifyPlacesAdapter", GeoapifyPlacesAdapter),
                                  ("GeoapifyRoutingAdapter", GeoapifyRoutingAdapter)):
                stack.enter_context(patch.object(product, name,
                    partial(factory, transport=gate, async_transport=gate)))
            if trip_cities is not None:
                original = product.generate_next
                approved = dict(trip_cities)
                def guarded_generate(session_factory, trip_id, *args, **kwargs):
                    with ledger.generation(approved.get(trip_id)):
                        return original(session_factory, trip_id, *args, **kwargs)
                stack.enter_context(patch.object(product, "generate_next", guarded_generate))
            yield gate
    finally:
        sync.close()
        import asyncio
        asyncio.run(async_client.aclose())


def consume_marker(path: Path, authorized_hash: str, expected_hash: str):
    """Atomic one-shot primitive; Stage A only tests it in temporary directories."""
    if not authorized_hash or authorized_hash != expected_hash:
        raise Rejected("authorization_mismatch")
    with path.open("x", encoding="utf8") as marker:
        marker.write(authorized_hash + "\n")
