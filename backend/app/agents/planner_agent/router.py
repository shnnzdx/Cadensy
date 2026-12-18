"""Adaptive Hybrid Research Router (Plan D — PA-02A).

Responsibility separation:
- Planner Agent decides WHAT to research, WHICH mode (standard / supplementary /
  cross_check), whether to extract a webpage, and how to react to semantic
  gaps or conflicts.
- ResearchRouter owns provider selection, technical failover, bounded retries,
  Retry-After handling, auth-failure circuit breaking, layered research budgets,
  run-scoped deduplication, and untrusted-content normalization.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import Future
from collections.abc import Sequence
from dataclasses import dataclass, field
import threading
from math import isfinite
import re
from typing import Any

from .capabilities import PlaceEvidenceReader
from .contracts import (
    ExtractedPage,
    PlaceEvidence,
    EntityResolutionStatus,
    ResearchBudget,
    RouteEvidence,
    SearchMode,
    TransportMode,
    WebSearchHit,
)
from .evidence import EvidenceStore
from .entity_resolution import resolve_web_candidate_to_places
from .place_query import (
    build_empty_search_diagnostics,
    normalize_place_category,
    normalize_place_query,
    place_matches_category,
)
from .providers import (
    GeoPlacesProvider,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RawWebHit,
    WebExtractProvider,
    WebSearchProvider,
)
from .routing import RouteOutcome, RoutingProvider
from .security import (
    DnsResolver,
    ProtectedDataRegistry,
    SecurityBoundaryError,
    canonicalize_url,
    sanitize_and_guard_outbound_query,
    validate_public_http_url,
)

# Places requires categories even for a name search. Include the main POI
# families so exact lookup does not inherit the discovery tourism filter.
_NAMED_PLACE_CATEGORIES = (
    "tourism", "entertainment", "catering", "commercial", "leisure",
    "heritage", "religion", "natural", "education", "accommodation",
    "office", "healthcare", "service", "public_transport",
)


@dataclass
class ResearchUsageCounters:
    """Truthful per-run research request counters (including retries & fallbacks)."""

    web_search_requests: int = 0
    web_extract_requests: int = 0
    place_queries: int = 0
    place_fallback_queries: int = 0
    route_queries: int = 0
    cache_hits: int = 0
    failovers: int = 0
    retries: int = 0
    blocked_security_requests: int = 0
    disabled_providers: set[str] = field(default_factory=set)


@dataclass
class SearchOutcome:
    status: str  # ok | empty | research_unavailable | budget_exceeded | blocked
    mode: SearchMode
    hits: tuple[WebSearchHit, ...] = ()
    providers_used: tuple[str, ...] = ()
    deduplicated_from_cache: bool = False
    shared_original_urls: tuple[str, ...] = ()
    errors: tuple[dict[str, str], ...] = ()
    message: str = ""


@dataclass
class ExtractOutcome:
    status: str  # ok | empty | extract_unavailable | budget_exceeded | blocked
    page: ExtractedPage | None = None
    provider_used: str | None = None
    deduplicated_from_cache: bool = False
    errors: tuple[dict[str, str], ...] = ()
    message: str = ""


class AdaptiveResearchRouter:
    """Run-scoped router coordinating DeepSeek, Tavily, and Geoapify/Cache."""

    def __init__(
        self,
        *,
        budget: ResearchBudget,
        evidence_store: EvidenceStore,
        protected_registry: ProtectedDataRegistry,
        web_search_providers: Sequence[WebSearchProvider] = (),
        web_extract_providers: Sequence[WebExtractProvider] = (),
        place_reader: PlaceEvidenceReader | None = None,
        geo_provider: GeoPlacesProvider | None = None,
        routing_provider: RoutingProvider | None = None,
        lifecycle: Any = None,
        state_lock: Any = None,
        resolve_dns_on_extract: bool = False,
        dns_resolver: DnsResolver | None = None,
        exact_lookup_enabled: bool = False,
    ) -> None:
        self._budget = budget
        self._evidence = evidence_store
        self._protected = protected_registry
        self._search_providers = tuple(web_search_providers)
        self._extract_providers = tuple(web_extract_providers)
        self._place_reader = place_reader
        self._geo_provider = geo_provider
        self._routing_provider = routing_provider
        self._lifecycle = lifecycle
        self._state_lock = state_lock
        self._resolve_dns = resolve_dns_on_extract
        self._dns_resolver = dns_resolver
        self.exact_lookup_enabled = exact_lookup_enabled

        self.usage = ResearchUsageCounters()
        self._lock = threading.Lock()
        # Run-scoped deduplication caches: key -> cached result
        self._search_cache: dict[tuple[Any, ...], tuple[WebSearchHit, ...]] = {}
        self._extract_cache: dict[tuple[str, str], ExtractedPage] = {}
        self._route_cache: dict[tuple[Any, ...], RouteEvidence] = {}
        self._exact_cache: dict[tuple[str, str], tuple[PlaceEvidence, ...]] = {}
        self._exact_observed: dict[tuple[str, str], tuple[PlaceEvidence, ...]] = {}
        self._exact_pending: dict[tuple[str, str], Future] = {}
        self._exact_reserved: set[tuple[str, str]] = set()
        self._ambiguous_exact_ids: set[str] = set()
        # Track which providers already ran for a normalized query (for supplementary mode)
        self._providers_tried_by_query: dict[str, list[str]] = {}
        self.last_place_search_diagnostics: dict[str, Any] = {}

    def _effective_http_timeout(self) -> float:
        if self._lifecycle is not None:
            self._lifecycle.check_active()
            return self._lifecycle.clock.effective_timeout(
                self._budget.http_timeout_seconds
            )
        return self._budget.http_timeout_seconds

    def _guard_place_query(self, query: str, exact_name: bool) -> str:
        # Only a complete, explicitly public place name may use this path.
        # The registry still checks query shape and credential/PII patterns.
        registry = self._protected
        if exact_name and query.strip().casefold() in registry.public_place_names:
            registry = registry.public_place_guards.get(query.strip().casefold(), registry)
        return sanitize_and_guard_outbound_query(query, protected_registry=registry)

    def _exact_key(self, name: str | None, destination: str) -> tuple[str, str]:
        if not isinstance(name, str) or name.strip().casefold() not in self._protected.public_place_names:
            raise SecurityBoundaryError("UNAUTHORIZED_ENTITY", "An explicitly public entity name is required.")
        if (not isinstance(destination, str) or any(
            re.search(r"://|[\x00-\x1f\x7f]|(?:^|\s)www\.", value, re.IGNORECASE)
            for value in (name, destination)
        )):
            raise SecurityBoundaryError("INVALID_QUERY", "Entity and destination must be plain public names.")
        name = self._guard_place_query(name, True)
        destination = sanitize_and_guard_outbound_query(destination, protected_registry=self._protected)
        return name.casefold(), destination.casefold()

    def _begin_exact(self, key, local, method):
        with self._lock:
            observed = self._merge_exact(self._exact_observed.get(key, ()),
                                         self._exact_cache.get(key, ()), local)
            match = resolve_web_candidate_to_places(candidate_name=key[0], destination=key[1],
                known_places=observed, require_entity_evidence=True)
            if key in self._exact_pending:
                self._exact_observed[key] = observed
                return False, self._exact_pending[key]
            if match.status in (EntityResolutionStatus.RESOLVED, EntityResolutionStatus.AMBIGUOUS):
                self._exact_observed[key] = observed
                if match.status == EntityResolutionStatus.AMBIGUOUS:
                    self._ambiguous_exact_ids.update(match.candidate_place_ids)
                    self._exact_cache.pop(key, None)
                self.usage.cache_hits += 1
                return False, observed
            if self._geo_provider is None or self._geo_provider.provider_name in self.usage.disabled_providers:
                return False, ()
            if not callable(getattr(self._geo_provider, method, None)):
                return False, ProviderUnavailableError(self._geo_provider.provider_name, "exact_lookup_unsupported",
                    "Configured provider does not support exact lookup. Select a compatible adapter.")
            if self.usage.place_queries + len(self._exact_reserved) >= self._budget.max_place_queries:
                return False, None
            self._exact_reserved.add(key)
            future = Future()
            self._exact_observed[key] = observed
            self._exact_pending[key] = future
            return True, future

    @staticmethod
    def _merge_exact(*groups):
        # Keep conflicting records even when they share a provider ID.
        merged = []
        for group in groups:
            for place in group:
                if place not in merged:
                    merged.append(place)
        return tuple(merged)

    def _finish_exact(self, key, future, result):
        places, errors, status = result
        with self._lock:
            observed = self._merge_exact(self._exact_observed.get(key, ()), places)
            match = resolve_web_candidate_to_places(candidate_name=key[0], destination=key[1],
                known_places=observed, require_entity_evidence=True)
            self._exact_observed[key] = observed
            if status == "ok":
                result = self._exact_immediate(observed, key)
            if match.status == EntityResolutionStatus.AMBIGUOUS:
                self._ambiguous_exact_ids.update(match.candidate_place_ids)
                self._exact_cache.pop(key, None)
            if status == "ok" and result[2] == "ok" and self._can_commit():
                self._exact_cache[key] = result[0]
            self._exact_reserved.discard(key)
            self._exact_pending.pop(key, None)
            future.set_result(result)
        return result

    def _start_exact(self, key):
        with self._lock:
            self._exact_reserved.remove(key)
            if self.usage.place_queries >= self._budget.max_place_queries:
                return False
            self.usage.place_queries += 1
            return True

    def _exact_immediate(self, value, key):
        if isinstance(value, ProviderError):
            return (), [{"provider": value.provider, "code": value.code, "message": value.message}], "empty"
        if value is None:
            return (), [{"code": "budget_exceeded", "message": "Place research budget exhausted."}], "budget_exceeded"
        match = resolve_web_candidate_to_places(candidate_name=key[0], destination=key[1],
                                                known_places=value, require_entity_evidence=True)
        if match.status == EntityResolutionStatus.AMBIGUOUS:
            return tuple(value), [], "ambiguous"
        if match.status == EntityResolutionStatus.RESOLVED:
            if self.exact_identity_blocked(match.matched_place_id):
                return tuple(value), [], "ambiguous"
            return tuple(p for p in value if p.place_id == match.matched_place_id), [], "ok"
        return (), [], "empty"

    def reject_exact_identity(self, place_ids):
        with self._lock:
            self._ambiguous_exact_ids.update(place_ids)

    def exact_identity_blocked(self, place_id):
        return place_id in self._ambiguous_exact_ids

    def _exact_error(self, exc):
        if isinstance(exc, ProviderAuthError):
            with self._lock:
                self.usage.disabled_providers.add(self._geo_provider.provider_name)
        return (), [{"provider": exc.provider, "code": exc.code, "message": exc.message}], "empty"

    def _valid_route_endpoints(self, origin_id, destination_id, *coordinates):
        return (bool(origin_id and destination_id and origin_id != destination_id)
                and origin_id not in self._ambiguous_exact_ids
                and destination_id not in self._ambiguous_exact_ids
                and all(type(v) in (int, float) and isfinite(v) for v in coordinates)
                and -90 <= coordinates[0] <= 90 and -180 <= coordinates[1] <= 180
                and -90 <= coordinates[2] <= 90 and -180 <= coordinates[3] <= 180
                and coordinates[:2] != coordinates[2:])

    def _lookup_exact(self, name, destination, known_places=()):
        try:
            key = self._exact_key(name, destination)
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return (), [{"code": exc.code, "message": exc.message}], "blocked"
        timeout = self._effective_http_timeout()
        local = self._place_reader.search_places(destination=destination, query=name, limit=10) if self._place_reader else ()
        local = self._merge_exact(known_places, local)
        owner, value = self._begin_exact(key, local, "lookup_exact")
        if not owner:
            return value.result() if isinstance(value, Future) else self._exact_immediate(value, key)
        try:
            lookup = getattr(self._geo_provider, "lookup_exact", None)
            if not callable(lookup):
                raise ProviderUnavailableError(self._geo_provider.provider_name, "exact_lookup_unsupported",
                    "Configured provider does not support exact lookup. Select a compatible adapter.")
            if not self._start_exact(key):
                return self._finish_exact(key, value, self._exact_immediate(None, key))
            places = lookup(entity_name=" ".join(name.split()),
                                                    destination=" ".join(destination.split()), timeout_seconds=timeout)
            result = (places, [], "ok" if places else "empty")
        except ProviderError as exc:
            result = self._exact_error(exc)
        except BaseException:
            self._finish_exact(key, value, ((), [], "empty"))
            raise
        return self._finish_exact(key, value, result)

    async def _alookup_exact(self, name, destination, known_places=()):
        try:
            key = self._exact_key(name, destination)
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return (), [{"code": exc.code, "message": exc.message}], "blocked"
        if self._lifecycle is not None:
            self._lifecycle.check_active()
        local = ()
        if self._place_reader:
            def read_local():
                return self._place_reader.search_places(destination=destination, query=name, limit=10)
            local = (await self._lifecycle.run_sync_db(read_local) if self._lifecycle is not None
                     else await asyncio.to_thread(read_local))
        local = self._merge_exact(known_places, local)
        owner, value = self._begin_exact(key, local, "alookup_exact")
        if not owner:
            if isinstance(value, Future):
                return await asyncio.shield(asyncio.wrap_future(value))
            return self._exact_immediate(value, key)
        try:
            sem = self._lifecycle.get_io_semaphore() if self._lifecycle is not None else asyncio.Semaphore(4)
            async with sem:
                timeout = self._effective_http_timeout()
                lookup = getattr(self._geo_provider, "alookup_exact", None)
                if not callable(lookup):
                    raise ProviderUnavailableError(self._geo_provider.provider_name, "exact_lookup_unsupported",
                        "Configured provider does not support async exact lookup. Select a compatible adapter.")
                if not self._start_exact(key):
                    return self._finish_exact(key, value, self._exact_immediate(None, key))
                places = await asyncio.wait_for(lookup(
                    entity_name=" ".join(name.split()), destination=" ".join(destination.split()),
                    timeout_seconds=timeout), timeout=timeout)
            result = (places, [], "ok" if places else "empty")
        except asyncio.TimeoutError:
            if self._lifecycle is not None and self._lifecycle.clock.is_expired():
                self._finish_exact(key, value, ((), [], "empty"))
                self._lifecycle.check_active()
            result = ((), [{"code": "timeout", "message": "Geoapify Geocoding timed out."}], "empty")
        except ProviderError as exc:
            result = self._exact_error(exc)
        except BaseException:
            self._finish_exact(key, value, ((), [], "empty"))
            raise
        return self._finish_exact(key, value, result)

    def _can_commit(self) -> bool:
        if self._lifecycle is not None:
            return bool(self._lifecycle.can_commit_state())
        return True

    def remaining_budget_summary(self) -> dict[str, int]:
        with self._lock:
            return {
                "web_searches_left": max(
                    0, self._budget.max_web_searches - self.usage.web_search_requests
                ),
                "web_extractions_left": max(
                    0, self._budget.max_web_extractions - self.usage.web_extract_requests
                ),
                "place_queries_left": max(
                    0, self._budget.max_place_queries - self.usage.place_queries
                ),
                "route_queries_left": max(
                    0, self._budget.max_route_queries - self.usage.route_queries
                ),
            }

    async def asearch_web(
        self,
        *,
        query: str,
        mode: SearchMode = SearchMode.STANDARD,
        max_results: int = 5,
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
        time_range: str | None = None,
        force_refresh: bool = False,
    ) -> SearchOutcome:
        """Native async web search bounded by lifecycle deadline and I/O semaphore."""
        if self._lifecycle is not None:
            self._lifecycle.check_active()
        try:
            clean_query = sanitize_and_guard_outbound_query(
                query, protected_registry=self._protected
            )
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return SearchOutcome(
                status="blocked",
                mode=mode,
                errors=({"code": exc.code, "message": exc.message},),
                message=exc.message,
            )

        active = [
            p
            for p in self._search_providers
            if p.provider_name not in self.usage.disabled_providers
        ]
        if not active:
            return SearchOutcome(
                status="research_unavailable",
                mode=mode,
                message="No enabled web search providers are available.",
            )

        sem = (
            self._lifecycle.get_io_semaphore()
            if self._lifecycle is not None
            else asyncio.Semaphore(4)
        )
        bounded_max = max(1, min(max_results, 15))
        norm_domains = tuple(sorted(d.strip().lower() for d in include_domains if d.strip()))
        norm_excl = tuple(sorted(d.strip().lower() for d in exclude_domains if d.strip()))

        if mode is SearchMode.CROSS_CHECK:
            return await self._arun_cross_check(
                active=active,
                query=clean_query,
                max_results=bounded_max,
                include_domains=norm_domains,
                exclude_domains=norm_excl,
                time_range=time_range,
                force_refresh=force_refresh,
                sem=sem,
            )

        ordered = self._order_providers_for_mode(active, clean_query, mode)
        errors: list[dict[str, str]] = []

        for idx, provider in enumerate(ordered):
            if self._lifecycle is not None:
                self._lifecycle.check_active()
            cache_key = (
                provider.provider_name,
                clean_query.casefold(),
                bounded_max,
                norm_domains,
                norm_excl,
                time_range,
            )
            with self._lock:
                if not force_refresh and cache_key in self._search_cache:
                    self.usage.cache_hits += 1
                    cached_hits = self._search_cache[cache_key]
                    return SearchOutcome(
                        status="ok" if cached_hits else "empty",
                        mode=mode,
                        hits=cached_hits,
                        providers_used=(provider.provider_name,),
                        deduplicated_from_cache=True,
                        message="Returned deduplicated run-scoped search results.",
                    )
                if idx > 0:
                    self.usage.failovers += 1

            raw_hits, err = await self._acall_search_with_retry(
                provider=provider,
                query=clean_query,
                max_results=bounded_max,
                include_domains=norm_domains,
                exclude_domains=norm_excl,
                time_range=time_range,
                sem=sem,
            )
            if err is not None:
                errors.append(err)
                if err.get("code") == "budget_exceeded":
                    return SearchOutcome(
                        status="budget_exceeded",
                        mode=mode,
                        errors=tuple(errors),
                        message=err.get("message", "Web search budget exhausted."),
                    )
                continue

            def _commit_hits() -> tuple[WebSearchHit, ...]:
                with self._lock:
                    reg = self._register_raw_hits(raw_hits)
                    self._search_cache[cache_key] = reg
                    self._providers_tried_by_query.setdefault(
                        clean_query.casefold(), []
                    ).append(provider.provider_name)
                    return reg

            if self._lifecycle is not None:
                ok, registered = self._lifecycle.commit_if_active(_commit_hits)
                if not ok or registered is None:
                    return SearchOutcome(
                        status="research_unavailable",
                        mode=mode,
                        message="Run closed or cancelled before search results could be committed.",
                    )
            else:
                registered = _commit_hits()

            return SearchOutcome(
                status="ok" if registered else "empty",
                mode=mode,
                hits=registered,
                providers_used=(provider.provider_name,),
                errors=tuple(errors),
                message=(
                    f"Retrieved {len(registered)} results from {provider.provider_name}."
                    if registered
                    else f"{provider.provider_name} returned no results for this query."
                ),
            )

        return SearchOutcome(
            status="research_unavailable",
            mode=mode,
            errors=tuple(errors),
            message="All enabled web search providers failed.",
        )

    async def _acall_search_with_retry(
        self,
        *,
        provider: WebSearchProvider,
        query: str,
        max_results: int,
        include_domains: tuple[str, ...],
        exclude_domains: tuple[str, ...],
        time_range: str | None,
        sem: asyncio.Semaphore,
    ) -> tuple[tuple[RawWebHit, ...], dict[str, str] | None]:
        """Bounded async search with atomic budget reservation, retries, and deadline awareness."""
        attempts = 0
        max_attempts = 1 + max(0, self._budget.max_retries)
        last_err: dict[str, str] | None = None

        while attempts < max_attempts:
            if self._lifecycle is not None:
                self._lifecycle.check_active()
            with self._lock:
                if self.usage.web_search_requests >= self._budget.max_web_searches:
                    return (), {
                        "provider": provider.provider_name,
                        "code": "budget_exceeded",
                        "message": f"Web search budget exhausted ({self._budget.max_web_searches} requests).",
                    }
                self.usage.web_search_requests += 1
                if attempts > 0:
                    self.usage.retries += 1
            attempts += 1

            async with sem:
                timeout_s = self._effective_http_timeout()
                try:
                    if hasattr(provider, "asearch"):
                        raw_hits = await asyncio.wait_for(
                            provider.asearch(
                                query=query,
                                max_results=max_results,
                                timeout_seconds=timeout_s,
                                include_domains=include_domains,
                                exclude_domains=exclude_domains,
                                time_range=time_range,
                            ),
                            timeout=timeout_s,
                        )
                    else:
                        raw_hits = await asyncio.wait_for(
                            asyncio.to_thread(
                                provider.search,
                                query=query,
                                max_results=max_results,
                                timeout_seconds=timeout_s,
                                include_domains=include_domains,
                                exclude_domains=exclude_domains,
                                time_range=time_range,
                            ),
                            timeout=timeout_s,
                        )
                    return raw_hits, None
                except ProviderAuthError as exc:
                    with self._lock:
                        self.usage.disabled_providers.add(provider.provider_name)
                    return (), {
                        "provider": exc.provider,
                        "code": exc.code,
                        "message": exc.message,
                    }
                except ProviderRateLimitError as exc:
                    last_err = {
                        "provider": exc.provider,
                        "code": exc.code,
                        "message": exc.message,
                    }
                    if attempts < max_attempts:
                        wait_s = min(
                            exc.retry_after_seconds
                            or getattr(self._budget, "retry_backoff_seconds", 0.05),
                            2.0,
                        )
                        if self._lifecycle is not None:
                            rem = self._lifecycle.clock.remaining_for_work()
                            if rem is not None and rem <= wait_s:
                                self._lifecycle.check_active()
                                break
                        await asyncio.sleep(max(0.0, wait_s))
                        continue
                    return (), last_err
                except (ProviderTimeoutError, asyncio.TimeoutError) as exc:
                    last_err = {
                        "provider": provider.provider_name,
                        "code": "timeout",
                        "message": (
                            exc.message
                            if isinstance(exc, ProviderTimeoutError)
                            else f"{provider.provider_name} timed out."
                        ),
                    }
                    if self._lifecycle is not None and self._lifecycle.clock.is_expired():
                        self._lifecycle.check_active()
                    if attempts < max_attempts:
                        backoff = min(
                            getattr(self._budget, "retry_backoff_seconds", 0.05), 1.0
                        )
                        if backoff > 0:
                            if self._lifecycle is not None:
                                rem = self._lifecycle.clock.remaining_for_work()
                                if rem is not None and rem <= backoff:
                                    break
                            await asyncio.sleep(backoff)
                        continue
                    return (), last_err
                except ProviderError as exc:
                    return (), {
                        "provider": exc.provider,
                        "code": exc.code,
                        "message": exc.message,
                    }

        return (), last_err

    async def _arun_cross_check(
        self,
        *,
        active: list[WebSearchProvider],
        query: str,
        max_results: int,
        include_domains: tuple[str, ...],
        exclude_domains: tuple[str, ...],
        time_range: str | None,
        force_refresh: bool,
        sem: asyncio.Semaphore,
    ) -> SearchOutcome:
        """Async cross_check: query up to 2 providers and fuse by canonical URL (FIX-03)."""
        targets = active[:2]
        by_canonical_url: dict[str, dict[str, Any]] = {}
        providers_used: list[str] = []
        shared_urls: list[str] = []
        errors: list[dict[str, str]] = []

        for provider in targets:
            if self._lifecycle is not None:
                self._lifecycle.check_active()
            cache_key = (
                provider.provider_name,
                query.casefold(),
                max_results,
                include_domains,
                exclude_domains,
                time_range,
            )
            cached: tuple[WebSearchHit, ...] | None = None
            with self._lock:
                if not force_refresh and cache_key in self._search_cache:
                    self.usage.cache_hits += 1
                    cached = self._search_cache[cache_key]
            if cached is not None:
                providers_used.append(provider.provider_name)
                for hit in cached:
                    self._merge_cross_check_hit(
                        by_canonical_url, shared_urls, hit.canonical_url, hit
                    )
                continue

            raw_hits, err = await self._acall_search_with_retry(
                provider=provider,
                query=query,
                max_results=max_results,
                include_domains=include_domains,
                exclude_domains=exclude_domains,
                time_range=time_range,
                sem=sem,
            )
            if err is not None:
                errors.append(err)
                if err.get("code") == "budget_exceeded":
                    break
                continue

            def _commit_provider_hits() -> tuple[WebSearchHit, ...]:
                with self._lock:
                    reg = self._register_raw_hits(raw_hits)
                    self._search_cache[cache_key] = reg
                    self._providers_tried_by_query.setdefault(
                        query.casefold(), []
                    ).append(provider.provider_name)
                    return reg

            if self._lifecycle is not None:
                ok, registered = self._lifecycle.commit_if_active(_commit_provider_hits)
                if not ok or registered is None:
                    return SearchOutcome(
                        status="research_unavailable",
                        mode=SearchMode.CROSS_CHECK,
                        message="Run closed or cancelled before cross-check results could be committed.",
                    )
            else:
                registered = _commit_provider_hits()

            providers_used.append(provider.provider_name)
            for hit in registered:
                self._merge_cross_check_hit(
                    by_canonical_url, shared_urls, hit.canonical_url, hit
                )

        if not providers_used:
            status = (
                "budget_exceeded"
                if any(e.get("code") == "budget_exceeded" for e in errors)
                else "research_unavailable"
            )
            return SearchOutcome(
                status=status,
                mode=SearchMode.CROSS_CHECK,
                errors=tuple(errors),
                message="Cross-check search could not retrieve results from any provider.",
            )

        merged_hits = tuple(entry["hit"] for entry in by_canonical_url.values())
        return SearchOutcome(
            status="ok" if merged_hits else "empty",
            mode=SearchMode.CROSS_CHECK,
            hits=merged_hits,
            providers_used=tuple(providers_used),
            shared_original_urls=tuple(shared_urls),
            errors=tuple(errors),
            message=(
                f"Cross-checked {len(providers_used)} provider(s): {len(merged_hits)} unique "
                f"URLs ({len(shared_urls)} shared original URLs deduplicated)."
            ),
        )

    async def aread_web_page(
        self,
        *,
        url: str,
        query: str | None = None,
        force_refresh: bool = False,
    ) -> ExtractOutcome:
        """Native async web page extraction bounded by deadline and I/O semaphore."""
        if self._lifecycle is not None:
            self._lifecycle.check_active()
        try:
            clean_url = await asyncio.to_thread(
                validate_public_http_url,
                url,
                resolve_dns=self._resolve_dns,
                dns_resolver=self._dns_resolver,
            )
            clean_query = (
                sanitize_and_guard_outbound_query(query, protected_registry=self._protected)
                if query and query.strip()
                else None
            )
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return ExtractOutcome(
                status="blocked",
                errors=({"code": exc.code, "message": exc.message},),
                message=exc.message,
            )

        active = [
            p
            for p in self._extract_providers
            if p.provider_name not in self.usage.disabled_providers
        ]
        if not active:
            return ExtractOutcome(
                status="extract_unavailable",
                message="No enabled web extraction providers are available.",
            )

        sem = (
            self._lifecycle.get_io_semaphore()
            if self._lifecycle is not None
            else asyncio.Semaphore(4)
        )
        canon = canonicalize_url(clean_url)
        errors: list[dict[str, str]] = []

        for idx, provider in enumerate(active):
            cache_key = (provider.provider_name, canon)
            with self._lock:
                if not force_refresh and cache_key in self._extract_cache:
                    self.usage.cache_hits += 1
                    return ExtractOutcome(
                        status="ok",
                        page=self._extract_cache[cache_key],
                        provider_used=provider.provider_name,
                        deduplicated_from_cache=True,
                        message="Returned deduplicated run-scoped extracted page.",
                    )
                if self.usage.web_extract_requests >= self._budget.max_web_extractions:
                    return ExtractOutcome(
                        status="budget_exceeded",
                        errors=tuple(errors),
                        message=f"Web extraction budget exhausted ({self._budget.max_web_extractions} extractions).",
                    )
                self.usage.web_extract_requests += 1
                if idx > 0:
                    self.usage.failovers += 1

            async with sem:
                timeout_s = self._effective_http_timeout()
                try:
                    if hasattr(provider, "aextract"):
                        raw_page = await asyncio.wait_for(
                            provider.aextract(
                                url=clean_url,
                                query=clean_query,
                                timeout_seconds=timeout_s,
                                max_chars=self._budget.max_page_excerpt_chars,
                            ),
                            timeout=timeout_s,
                        )
                    else:
                        raw_page = await asyncio.wait_for(
                            asyncio.to_thread(
                                provider.extract,
                                url=clean_url,
                                query=clean_query,
                                timeout_seconds=timeout_s,
                                max_chars=self._budget.max_page_excerpt_chars,
                            ),
                            timeout=timeout_s,
                        )
                except asyncio.TimeoutError:
                    errors.append(
                        {"provider": provider.provider_name, "code": "timeout", "message": "Extraction timed out."}
                    )
                    if self._lifecycle is not None and self._lifecycle.clock.is_expired():
                        self._lifecycle.check_active()
                    continue
                except ProviderAuthError as exc:
                    self.usage.disabled_providers.add(provider.provider_name)
                    errors.append({"provider": exc.provider, "code": exc.code, "message": exc.message})
                    continue
                except ProviderError as exc:
                    errors.append({"provider": exc.provider, "code": exc.code, "message": exc.message})
                    continue

            if raw_page is None or not raw_page.content.strip():
                continue
            if not self._can_commit():
                return ExtractOutcome(
                    status="extract_unavailable",
                    message="Run closed or cancelled before page could be committed.",
                )
            with self._lock:
                def _register() -> ExtractedPage:
                    stored_page = self._evidence.register_extracted_page(
                        url=raw_page.url,
                        title=raw_page.title,
                        content_excerpt=raw_page.content,
                        source_provider=raw_page.source_provider,
                        truncated=raw_page.truncated,
                    )
                    self._extract_cache[cache_key] = stored_page
                    return stored_page
                if self._state_lock is not None:
                    with self._state_lock:
                        stored = _register()
                else:
                    stored = _register()
            return ExtractOutcome(
                status="ok",
                page=stored,
                provider_used=provider.provider_name,
                errors=tuple(errors),
                message=f"Extracted page content via {provider.provider_name}.",
            )

        return ExtractOutcome(
            status="extract_unavailable",
            errors=tuple(errors),
            message="Failed to extract readable content from the requested URL.",
        )

    async def aget_route(
        self,
        *,
        origin_place_id: str,
        destination_place_id: str,
        origin_lat: float,
        origin_lon: float,
        destination_lat: float,
        destination_lon: float,
        mode: TransportMode,
        departure_time_iso: str | None = None,
        force_refresh: bool = False,
    ) -> RouteOutcome:
        """Native async directional route lookup bounded by deadline & semaphore."""
        if self.exact_lookup_enabled and not self._valid_route_endpoints(
            origin_place_id, destination_place_id, origin_lat, origin_lon, destination_lat, destination_lon
        ):
            return RouteOutcome(status="invalid_request", message="Distinct valid geographic endpoints required.")
        if self._lifecycle is not None:
            self._lifecycle.check_active()
        if self._routing_provider is None:
            return RouteOutcome(
                status="route_unavailable",
                message="No routing provider is configured for this run.",
            )
        if self._routing_provider.provider_name in self.usage.disabled_providers:
            return RouteOutcome(
                status="route_unavailable",
                message=f"Routing provider '{self._routing_provider.provider_name}' is disabled.",
            )
        cache_key = (
            self._routing_provider.provider_name,
            origin_place_id,
            destination_place_id,
            round(origin_lat, 5),
            round(origin_lon, 5),
            round(destination_lat, 5),
            round(destination_lon, 5),
            mode.value,
            departure_time_iso or "",
        )
        with self._lock:
            if not force_refresh and cache_key in self._route_cache:
                self.usage.cache_hits += 1
                return RouteOutcome(
                    status="ok",
                    route=self._route_cache[cache_key],
                    deduplicated_from_cache=True,
                    message="Returned cached directional route evidence.",
                )
            if self.usage.route_queries >= self._budget.max_route_queries:
                return RouteOutcome(
                    status="budget_exceeded",
                    message=f"Routing request budget exhausted ({self._budget.max_route_queries} requests).",
                )
            self.usage.route_queries += 1

        sem = (
            self._lifecycle.get_io_semaphore()
            if self._lifecycle is not None
            else asyncio.Semaphore(4)
        )
        async with sem:
            timeout_s = self._effective_http_timeout()
            try:
                if hasattr(self._routing_provider, "aget_route"):
                    route = await asyncio.wait_for(
                        self._routing_provider.aget_route(
                            origin_place_id=origin_place_id,
                            destination_place_id=destination_place_id,
                            origin_lat=origin_lat,
                            origin_lon=origin_lon,
                            destination_lat=destination_lat,
                            destination_lon=destination_lon,
                            mode=mode,
                            departure_time_iso=departure_time_iso,
                            timeout_seconds=timeout_s,
                        ),
                        timeout=timeout_s,
                    )
                else:
                    route = await asyncio.wait_for(
                        asyncio.to_thread(
                            self._routing_provider.get_route,
                            origin_place_id=origin_place_id,
                            destination_place_id=destination_place_id,
                            origin_lat=origin_lat,
                            origin_lon=origin_lon,
                            destination_lat=destination_lat,
                            destination_lon=destination_lon,
                            mode=mode,
                            departure_time_iso=departure_time_iso,
                            timeout_seconds=timeout_s,
                        ),
                        timeout=timeout_s,
                    )
            except asyncio.TimeoutError:
                if self._lifecycle is not None and self._lifecycle.clock.is_expired():
                    self._lifecycle.check_active()
                return RouteOutcome(
                    status="route_unavailable",
                    errors=({"code": "timeout", "message": "Routing request timed out."},),
                    message="Routing request timed out.",
                )
            except ProviderAuthError as exc:
                self.usage.disabled_providers.add(self._routing_provider.provider_name)
                return RouteOutcome(
                    status="route_unavailable",
                    errors=({"provider": exc.provider, "code": exc.code, "message": exc.message},),
                    message=exc.message,
                )
            except ProviderError as exc:
                return RouteOutcome(
                    status="route_unavailable",
                    errors=({"provider": exc.provider, "code": exc.code, "message": exc.message},),
                    message=exc.message,
                )

        if not self._can_commit():
            return RouteOutcome(
                status="route_unavailable",
                message="Run closed or cancelled before route could be committed.",
            )
        with self._lock:
            self._route_cache[cache_key] = route
        return RouteOutcome(
            status="ok",
            route=route,
            message=f"Retrieved {mode.value} route via {self._routing_provider.provider_name}.",
        )

    # ------------------------------------------------------------------
    # Web Search (standard / supplementary / cross_check)
    # ------------------------------------------------------------------

    def search_web(
        self,
        *,
        query: str,
        mode: SearchMode = SearchMode.STANDARD,
        max_results: int = 5,
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
        time_range: str | None = None,
        force_refresh: bool = False,
    ) -> SearchOutcome:
        try:
            clean_query = sanitize_and_guard_outbound_query(
                query, protected_registry=self._protected
            )
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return SearchOutcome(
                status="blocked",
                mode=mode,
                errors=({"code": exc.code, "message": exc.message},),
                message=exc.message,
            )

        active = [
            p
            for p in self._search_providers
            if p.provider_name not in self.usage.disabled_providers
        ]
        if not active:
            return SearchOutcome(
                status="research_unavailable",
                mode=mode,
                message="No enabled web search providers are available.",
            )

        bounded_max = max(1, min(max_results, 15))
        norm_domains = tuple(sorted(d.strip().lower() for d in include_domains if d.strip()))
        norm_excl = tuple(sorted(d.strip().lower() for d in exclude_domains if d.strip()))

        if mode is SearchMode.CROSS_CHECK:
            return self._run_cross_check(
                active=active,
                query=clean_query,
                max_results=bounded_max,
                include_domains=norm_domains,
                exclude_domains=norm_excl,
                time_range=time_range,
                force_refresh=force_refresh,
            )

        ordered = self._order_providers_for_mode(active, clean_query, mode)
        errors: list[dict[str, str]] = []

        for idx, provider in enumerate(ordered):
            cache_key = (
                provider.provider_name,
                clean_query.casefold(),
                bounded_max,
                norm_domains,
                norm_excl,
                time_range,
            )
            if not force_refresh and cache_key in self._search_cache:
                self.usage.cache_hits += 1
                cached_hits = self._search_cache[cache_key]
                return SearchOutcome(
                    status="ok" if cached_hits else "empty",
                    mode=mode,
                    hits=cached_hits,
                    providers_used=(provider.provider_name,),
                    deduplicated_from_cache=True,
                    message="Returned deduplicated run-scoped search results.",
                )

            if self.usage.web_search_requests >= self._budget.max_web_searches:
                return SearchOutcome(
                    status="budget_exceeded",
                    mode=mode,
                    errors=tuple(errors),
                    message=(
                        f"Web search budget exhausted ({self._budget.max_web_searches} requests)."
                    ),
                )

            if idx > 0:
                self.usage.failovers += 1

            raw_hits, err = self._call_search_with_retry(
                provider=provider,
                query=clean_query,
                max_results=bounded_max,
                include_domains=norm_domains,
                exclude_domains=norm_excl,
                time_range=time_range,
            )
            if err is not None:
                errors.append(err)
                continue

            registered = self._register_raw_hits(raw_hits)
            self._search_cache[cache_key] = registered
            self._providers_tried_by_query.setdefault(clean_query.casefold(), []).append(
                provider.provider_name
            )
            return SearchOutcome(
                status="ok" if registered else "empty",
                mode=mode,
                hits=registered,
                providers_used=(provider.provider_name,),
                errors=tuple(errors),
                message=(
                    f"Retrieved {len(registered)} results from {provider.provider_name}."
                    if registered
                    else f"{provider.provider_name} returned no results for this query."
                ),
            )

        return SearchOutcome(
            status="research_unavailable",
            mode=mode,
            errors=tuple(errors),
            message="All enabled web search providers failed.",
        )

    def _run_cross_check(
        self,
        *,
        active: list[WebSearchProvider],
        query: str,
        max_results: int,
        include_domains: tuple[str, ...],
        exclude_domains: tuple[str, ...],
        time_range: str | None,
        force_refresh: bool,
    ) -> SearchOutcome:
        targets = active[:2]
        by_canonical_url: dict[str, dict[str, Any]] = {}
        providers_used: list[str] = []
        shared_urls: list[str] = []
        errors: list[dict[str, str]] = []

        for provider in targets:
            cache_key = (
                provider.provider_name,
                query.casefold(),
                max_results,
                include_domains,
                exclude_domains,
                time_range,
            )
            if not force_refresh and cache_key in self._search_cache:
                self.usage.cache_hits += 1
                providers_used.append(provider.provider_name)
                for hit in self._search_cache[cache_key]:
                    self._merge_cross_check_hit(
                        by_canonical_url, shared_urls, hit.canonical_url, hit
                    )
                continue

            if self.usage.web_search_requests >= self._budget.max_web_searches:
                errors.append(
                    {
                        "provider": provider.provider_name,
                        "code": "budget_exceeded",
                        "message": "Web search budget exhausted before querying second provider.",
                    }
                )
                break

            raw_hits, err = self._call_search_with_retry(
                provider=provider,
                query=query,
                max_results=max_results,
                include_domains=include_domains,
                exclude_domains=exclude_domains,
                time_range=time_range,
            )
            if err is not None:
                errors.append(err)
                continue

            providers_used.append(provider.provider_name)
            registered = self._register_raw_hits(raw_hits)
            self._search_cache[cache_key] = registered
            self._providers_tried_by_query.setdefault(query.casefold(), []).append(
                provider.provider_name
            )
            for hit in registered:
                self._merge_cross_check_hit(
                    by_canonical_url, shared_urls, hit.canonical_url, hit
                )

        if not providers_used:
            status = (
                "budget_exceeded"
                if any(e.get("code") == "budget_exceeded" for e in errors)
                else "research_unavailable"
            )
            return SearchOutcome(
                status=status,
                mode=SearchMode.CROSS_CHECK,
                errors=tuple(errors),
                message="Cross-check could not query any web search provider.",
            )

        merged_hits: list[WebSearchHit] = []
        for entry in by_canonical_url.values():
            primary: WebSearchHit = entry["hit"]
            extras: tuple[str, ...] = tuple(entry["extra_providers"])
            if extras:
                merged_hits.append(
                    WebSearchHit(**{**primary.__dict__, "also_returned_by": extras})
                )
            else:
                merged_hits.append(primary)

        return SearchOutcome(
            status="ok" if merged_hits else "empty",
            mode=SearchMode.CROSS_CHECK,
            hits=tuple(merged_hits),
            providers_used=tuple(providers_used),
            shared_original_urls=tuple(shared_urls),
            errors=tuple(errors),
            message=(
                f"Cross-check queried {len(providers_used)} provider(s), yielding "
                f"{len(merged_hits)} unique original URL(s) "
                f"({len(shared_urls)} shared original URL(s) deduplicated)."
            ),
        )

    def _merge_cross_check_hit(
        self,
        by_canonical_url: dict[str, dict[str, Any]],
        shared_urls: list[str],
        canon: str,
        hit: WebSearchHit,
    ) -> None:
        if canon not in by_canonical_url:
            by_canonical_url[canon] = {"hit": hit, "extra_providers": []}
        else:
            existing_provider = by_canonical_url[canon]["hit"].source_provider
            if (
                hit.source_provider != existing_provider
                and hit.source_provider not in by_canonical_url[canon]["extra_providers"]
            ):
                by_canonical_url[canon]["extra_providers"].append(hit.source_provider)
                if canon not in shared_urls:
                    shared_urls.append(canon)

    def _order_providers_for_mode(
        self,
        active: list[WebSearchProvider],
        query: str,
        mode: SearchMode,
    ) -> list[WebSearchProvider]:
        if mode is not SearchMode.SUPPLEMENTARY:
            return list(active)
        tried = set(self._providers_tried_by_query.get(query.casefold(), ()))
        untried = [p for p in active if p.provider_name not in tried]
        already = [p for p in active if p.provider_name in tried]
        return untried + already

    def _call_search_with_retry(
        self,
        *,
        provider: WebSearchProvider,
        query: str,
        max_results: int,
        include_domains: tuple[str, ...],
        exclude_domains: tuple[str, ...],
        time_range: str | None,
    ) -> tuple[tuple[RawWebHit, ...], dict[str, str] | None]:
        attempts = 0
        max_attempts = 1 + max(0, self._budget.max_retries)
        last_err: dict[str, str] | None = None

        while attempts < max_attempts:
            with self._lock:
                if self.usage.web_search_requests >= self._budget.max_web_searches:
                    return (), {
                        "provider": provider.provider_name,
                        "code": "budget_exceeded",
                        "message": "Web search budget exhausted during retry.",
                    }
                self.usage.web_search_requests += 1
                if attempts > 0:
                    self.usage.retries += 1
            attempts += 1

            try:
                hits = provider.search(
                    query=query,
                    max_results=max_results,
                    timeout_seconds=self._budget.http_timeout_seconds,
                    include_domains=include_domains,
                    exclude_domains=exclude_domains,
                    time_range=time_range,
                )
                return hits, None
            except ProviderAuthError as exc:
                self.usage.disabled_providers.add(provider.provider_name)
                return (), {
                    "provider": provider.provider_name,
                    "code": exc.code,
                    "message": exc.message,
                }
            except ProviderRateLimitError as exc:
                # Do not blindly hammer rate-limited providers; respect Retry-After
                last_err = {
                    "provider": provider.provider_name,
                    "code": exc.code,
                    "message": exc.message,
                    "retry_after_seconds": (
                        str(exc.retry_after_seconds)
                        if exc.retry_after_seconds is not None
                        else "unspecified"
                    ),
                }
                return (), last_err
            except ProviderTimeoutError as exc:
                last_err = {
                    "provider": provider.provider_name,
                    "code": exc.code,
                    "message": exc.message,
                }
                continue
            except ProviderError as exc:
                last_err = {
                    "provider": provider.provider_name,
                    "code": exc.code,
                    "message": exc.message,
                }
                return (), last_err

        return (), last_err

    def _register_raw_hits(self, raw_hits: Sequence[RawWebHit]) -> tuple[WebSearchHit, ...]:
        if self._state_lock is not None:
            with self._state_lock:
                return self._register_raw_hits_unlocked(raw_hits)
        return self._register_raw_hits_unlocked(raw_hits)

    def _register_raw_hits_unlocked(self, raw_hits: Sequence[RawWebHit]) -> tuple[WebSearchHit, ...]:
        seen_urls: set[str] = set()
        registered: list[WebSearchHit] = []
        for raw in raw_hits:
            canon = canonicalize_url(raw.url)
            if canon in seen_urls:
                continue
            seen_urls.add(canon)
            registered.append(
                self._evidence.register_web_hit(
                    title=raw.title,
                    url=raw.url,
                    snippet=raw.snippet,
                    summary=raw.summary,
                    source_provider=raw.source_provider,
                    published_at=raw.published_at,
                    authority=raw.authority,
                )
            )
        return tuple(registered)

    # ------------------------------------------------------------------
    # Web Page Fetch / Extract (Level 2 on-demand)
    # ------------------------------------------------------------------

    def read_web_page(
        self,
        *,
        url: str,
        query: str | None = None,
        force_refresh: bool = False,
    ) -> ExtractOutcome:
        try:
            clean_url = validate_public_http_url(
                url,
                resolve_dns=self._resolve_dns,
                dns_resolver=self._dns_resolver,
            )
            clean_query = (
                sanitize_and_guard_outbound_query(
                    query, protected_registry=self._protected
                )
                if query and query.strip()
                else None
            )
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return ExtractOutcome(
                status="blocked",
                errors=({"code": exc.code, "message": exc.message},),
                message=exc.message,
            )

        active = [
            p
            for p in self._extract_providers
            if p.provider_name not in self.usage.disabled_providers
        ]
        if not active:
            return ExtractOutcome(
                status="extract_unavailable",
                message="No enabled web extraction providers are available.",
            )

        canon = canonicalize_url(clean_url)
        errors: list[dict[str, str]] = []

        for idx, provider in enumerate(active):
            cache_key = (provider.provider_name, canon)
            if not force_refresh and cache_key in self._extract_cache:
                self.usage.cache_hits += 1
                return ExtractOutcome(
                    status="ok",
                    page=self._extract_cache[cache_key],
                    provider_used=provider.provider_name,
                    deduplicated_from_cache=True,
                    message="Returned deduplicated run-scoped extracted page.",
                )

            if self.usage.web_extract_requests >= self._budget.max_web_extractions:
                return ExtractOutcome(
                    status="budget_exceeded",
                    errors=tuple(errors),
                    message=(
                        f"Web extraction budget exhausted "
                        f"({self._budget.max_web_extractions} extractions)."
                    ),
                )

            if idx > 0:
                self.usage.failovers += 1

            self.usage.web_extract_requests += 1
            try:
                raw_page = provider.extract(
                    url=clean_url,
                    query=clean_query,
                    timeout_seconds=self._budget.http_timeout_seconds,
                    max_chars=self._budget.max_page_excerpt_chars,
                )
            except ProviderAuthError as exc:
                self.usage.disabled_providers.add(provider.provider_name)
                errors.append(
                    {
                        "provider": provider.provider_name,
                        "code": exc.code,
                        "message": exc.message,
                    }
                )
                continue
            except ProviderError as exc:
                errors.append(
                    {
                        "provider": provider.provider_name,
                        "code": exc.code,
                        "message": exc.message,
                    }
                )
                continue

            if raw_page is None or not raw_page.content.strip():
                errors.append(
                    {
                        "provider": provider.provider_name,
                        "code": "empty_extraction",
                        "message": f"{provider.provider_name} returned empty page content.",
                    }
                )
                continue

            def _register() -> ExtractedPage:
                stored_page = self._evidence.register_extracted_page(
                    url=raw_page.url,
                    title=raw_page.title,
                    content_excerpt=raw_page.content,
                    source_provider=raw_page.source_provider,
                    truncated=raw_page.truncated,
                )
                self._extract_cache[cache_key] = stored_page
                return stored_page
            if self._state_lock is not None:
                with self._state_lock:
                    stored = _register()
            else:
                stored = _register()
            return ExtractOutcome(
                status="ok",
                page=stored,
                provider_used=provider.provider_name,
                errors=tuple(errors),
                message=f"Extracted page content via {provider.provider_name}.",
            )

        return ExtractOutcome(
            status="extract_unavailable",
            errors=tuple(errors),
            message="Failed to extract readable content from the requested URL.",
        )

    # ------------------------------------------------------------------
    # Structured Place Discovery (Cache / Fixture + optional Geoapify v2)
    # ------------------------------------------------------------------

    def _guard_place_filters(self, category, tags):
        if self._protected is None:
            return
        from .group_intelligence import PUBLIC_RESEARCH_CATEGORIES
        if category and category.strip().casefold() not in PUBLIC_RESEARCH_CATEGORIES:
            self._protected.check_outbound_text(category)
        for tag in tags:
            self._protected.check_outbound_text(tag)

    def search_places(
        self,
        *,
        destination: str,
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: Sequence[str] = (),
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 12,
        exact_name: bool = False,
        known_places: Sequence[PlaceEvidence] = (),
    ) -> tuple[tuple[PlaceEvidence, ...], list[dict[str, str]], str]:
        if exact_name and self.exact_lookup_enabled:
            return self._lookup_exact(query, destination, known_places)
        try:
            self._guard_place_filters(category, tags)
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return (), [{"code": exc.code, "message": exc.message}], "blocked"
        if query and query.strip():
            try:
                query = self._guard_place_query(query, exact_name)
            except SecurityBoundaryError as exc:
                self.usage.blocked_security_requests += 1
                return (), [{"code": exc.code, "message": exc.message}], "blocked"

        if self.usage.place_queries >= self._budget.max_place_queries:
            return (
                (),
                [
                    {
                        "code": "budget_exceeded",
                        "message": f"Place research budget exhausted ({self._budget.max_place_queries}).",
                    }
                ],
                "budget_exceeded",
            )
        self.usage.place_queries += 1

        errors: list[dict[str, str]] = []
        found: list[PlaceEvidence] = []
        geo_received_count = 0
        geo_filtered_count = 0
        seen_ids: set[str] = set()
        norm_cat = normalize_place_category(category)
        norm_q = normalize_place_query(query, destination=destination)
        effective_query = query.strip() if exact_name and query else (
            norm_q.destination_stripped_query or norm_q.normalized_query or None)

        def _append_unique(items: Sequence[PlaceEvidence]) -> None:
            for p in items:
                if exact_name and not resolve_web_candidate_to_places(
                    candidate_name=effective_query or "", destination=destination, known_places=(p,)
                ).navigable:
                    continue
                if p.place_id not in seen_ids:
                    seen_ids.add(p.place_id)
                    found.append(p)

        def _query_local(q_val: str | None, c_val: str | None) -> tuple[PlaceEvidence, ...]:
            if self._place_reader is None:
                return ()
            return self._place_reader.search_places(
                destination=destination,
                query=q_val,
                category=c_val,
                meal_only=meal_only,
                tags=tags,
                limit=limit,
            )

        def _query_geo(q_val: str | None, cats: tuple[str, ...]) -> tuple[PlaceEvidence, ...]:
            if (
                self._geo_provider is None
                or self._geo_provider.provider_name in self.usage.disabled_providers
            ):
                return ()
            try:
                raw_geo = self._geo_provider.search_places(
                    destination=destination,
                    categories=cats,
                    query=q_val,
                    latitude=latitude,
                    longitude=longitude,
                    radius_m=radius_m,
                    limit=limit,
                    timeout_seconds=self._budget.http_timeout_seconds,
                )
                return raw_geo
            except ProviderAuthError as exc:
                self.usage.disabled_providers.add(self._geo_provider.provider_name)
                errors.append(
                    {"provider": exc.provider, "code": exc.code, "message": exc.message}
                )
            except ProviderError as exc:
                errors.append(
                    {"provider": exc.provider, "code": exc.code, "message": exc.message}
                )
            return ()

        # 1. Local / detached Place Cache or deterministic fixture reader first
        _append_unique(_query_local(query, category))

        # 2. Optional live/mocked Geoapify Places v2 adapter when configured and needed
        if self._geo_provider is not None and (
            exact_name or not found or (latitude is not None and longitude is not None)
        ):
            geo_cats = _NAMED_PLACE_CATEGORIES if exact_name else (
                norm_cat.provider_categories if norm_cat.raw_category else ())
            geo_results = _query_geo(effective_query, geo_cats)
            geo_received_count = len(geo_results)
            if norm_cat.raw_category and not norm_cat.is_provider_taxonomy:
                geo_results = tuple(
                    p for p in geo_results if place_matches_category(p, norm_cat)[0]
                )
            geo_filtered_count = geo_received_count - len(geo_results)
            _append_unique(geo_results)

        # 3. At most ONE bounded technical fallback when strict search returns empty
        #    (never relaxes destination, meal_only, tags, or explicit geo bounds).
        fallback_used = False
        fallback_reason: str | None = None
        if not exact_name and not found and (
            (norm_cat.raw_category and norm_cat.supported and norm_cat.canonical_category != "restaurant")
            or (effective_query and len(norm_q.destination_stripped_tokens) >= 2)
        ):
            # Drop redundant category words from query (e.g., "Art Institute of Chicago museum" -> "Art Institute of Chicago")
            stripped_cat_tokens = tuple(
                t
                for t in norm_q.destination_stripped_tokens
                if t not in norm_cat.semantic_keywords
            )
            relaxed_q = (
                " ".join(stripped_cat_tokens)
                if stripped_cat_tokens and stripped_cat_tokens != norm_q.destination_stripped_tokens
                else effective_query
            )
            relaxed_cat = None if (norm_cat.raw_category and relaxed_q) else category
            if relaxed_q != query or relaxed_cat != category:
                fallback_used = True
                fallback_reason = "relaxed_category_or_query_tokens"
                self.usage.place_fallback_queries += 1
                _append_unique(_query_local(relaxed_q, relaxed_cat))
                if (
                    not found
                    and self._geo_provider is not None
                    and self.usage.place_queries < self._budget.max_place_queries
                ):
                    self.usage.place_queries += 1
                    _append_unique(_query_geo(relaxed_q, ()))

        diag_meta = {
            "lookup_mode": "exact_name" if exact_name else "discovery",
            "provider_received_count": geo_received_count,
            "category_filtered_count": geo_filtered_count,
            "original_query": norm_q.raw_query,
            "normalized_query": norm_q.normalized_query or None,
            "destination_stripped_query": (
                norm_q.destination_stripped_query
                if norm_q.destination_stripped_query != norm_q.normalized_query
                else None
            ),
            "raw_category": norm_cat.raw_category,
            "canonical_category": norm_cat.canonical_category,
            "mapped_provider_categories": list(norm_cat.provider_categories),
            "category_supported": norm_cat.supported,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "query_mismatches": 1 if (not found and norm_q.raw_query) else 0,
            "category_mismatches": 1 if (not found and norm_cat.raw_category) else 0,
        }
        if not found:
            diag_meta.update(
                build_empty_search_diagnostics(
                    meta=diag_meta,
                    meal_only=meal_only,
                    tags=tags,
                    fallback_used=fallback_used,
                )
            )
            if errors:
                diag_meta["empty_reason"] = "provider_error"
            elif geo_filtered_count:
                diag_meta["empty_reason"] = "candidate_category_mismatch"
        with self._lock:
            self.last_place_search_diagnostics = diag_meta

        return tuple(found[:limit]), errors, ("ok" if found else "empty")

    def get_place_details(
        self, *, destination: str, place_id: str
    ) -> tuple[PlaceEvidence | None, list[dict[str, str]]]:
        errors: list[dict[str, str]] = []
        if self._place_reader is not None:
            local = self._place_reader.get_place(
                destination=destination, place_id=place_id
            )
            if local is not None:
                return local, errors

        if (
            self._geo_provider is not None
            and self._geo_provider.provider_name not in self.usage.disabled_providers
            and place_id.startswith("geoapify:")
        ):
            if self.usage.place_queries < self._budget.max_place_queries:
                self.usage.place_queries += 1
                try:
                    detail = self._geo_provider.get_place_details(
                        destination=destination,
                        provider_place_id=place_id,
                        timeout_seconds=self._budget.http_timeout_seconds,
                    )
                    if detail is not None:
                        return detail, errors
                except ProviderAuthError as exc:
                    self.usage.disabled_providers.add(self._geo_provider.provider_name)
                    errors.append(
                        {"provider": exc.provider, "code": exc.code, "message": exc.message}
                    )
                except ProviderError as exc:
                    errors.append(
                        {"provider": exc.provider, "code": exc.code, "message": exc.message}
                    )
        return None, errors

    async def asearch_places(
        self,
        *,
        destination: str,
        query: str | None = None,
        category: str | None = None,
        meal_only: bool | None = None,
        tags: Sequence[str] = (),
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 12,
        exact_name: bool = False,
        known_places: Sequence[PlaceEvidence] = (),
    ) -> tuple[tuple[PlaceEvidence, ...], list[dict[str, str]], str]:
        """Native async place discovery: bounded sync cache reader + async Geoapify (FIX-01)."""
        if exact_name and self.exact_lookup_enabled:
            return await self._alookup_exact(query, destination, known_places)
        if self._lifecycle is not None:
            self._lifecycle.check_active()
        try:
            self._guard_place_filters(category, tags)
        except SecurityBoundaryError as exc:
            self.usage.blocked_security_requests += 1
            return (), [{"code": exc.code, "message": exc.message}], "blocked"
        if query and query.strip():
            try:
                query = self._guard_place_query(query, exact_name)
            except SecurityBoundaryError as exc:
                self.usage.blocked_security_requests += 1
                return (), [{"code": exc.code, "message": exc.message}], "blocked"

        with self._lock:
            if self.usage.place_queries >= self._budget.max_place_queries:
                return (
                    (),
                    [
                        {
                            "code": "budget_exceeded",
                            "message": f"Place research budget exhausted ({self._budget.max_place_queries}).",
                        }
                    ],
                    "budget_exceeded",
                )
            self.usage.place_queries += 1

        errors: list[dict[str, str]] = []
        found: list[PlaceEvidence] = []
        geo_received_count = 0
        geo_filtered_count = 0
        seen_ids: set[str] = set()
        norm_cat = normalize_place_category(category)
        norm_q = normalize_place_query(query, destination=destination)
        effective_query = query.strip() if exact_name and query else (
            norm_q.destination_stripped_query or norm_q.normalized_query or None)

        def _append_unique(items: Sequence[PlaceEvidence]) -> None:
            for p in items:
                if exact_name and not resolve_web_candidate_to_places(
                    candidate_name=effective_query or "", destination=destination, known_places=(p,)
                ).navigable:
                    continue
                if p.place_id not in seen_ids:
                    seen_ids.add(p.place_id)
                    found.append(p)

        async def _aquery_local(q_val: str | None, c_val: str | None) -> tuple[PlaceEvidence, ...]:
            if self._place_reader is None:
                return ()

            def _read_local() -> Sequence[PlaceEvidence]:
                return self._place_reader.search_places(  # type: ignore[union-attr]
                    destination=destination,
                    query=q_val,
                    category=c_val,
                    meal_only=meal_only,
                    tags=tags,
                    limit=limit,
                )

            if self._lifecycle is not None:
                return tuple(await self._lifecycle.run_sync_db(_read_local))
            return tuple(await asyncio.to_thread(_read_local))

        async def _aquery_geo(q_val: str | None, cats: tuple[str, ...]) -> tuple[PlaceEvidence, ...]:
            if (
                self._geo_provider is None
                or self._geo_provider.provider_name in self.usage.disabled_providers
            ):
                return ()
            if self._lifecycle is not None:
                self._lifecycle.check_active()
            sem = (
                self._lifecycle.get_io_semaphore()
                if self._lifecycle is not None
                else asyncio.Semaphore(4)
            )
            async with sem:
                timeout_s = self._effective_http_timeout()
                try:
                    if hasattr(self._geo_provider, "asearch_places"):
                        geo_places = await asyncio.wait_for(
                            self._geo_provider.asearch_places(
                                destination=destination,
                                categories=cats,
                                query=q_val,
                                latitude=latitude,
                                longitude=longitude,
                                radius_m=radius_m,
                                limit=limit,
                                timeout_seconds=timeout_s,
                            ),
                            timeout=timeout_s,
                        )
                    else:
                        geo_places = await asyncio.wait_for(
                            asyncio.to_thread(
                                self._geo_provider.search_places,
                                destination=destination,
                                categories=cats,
                                query=q_val,
                                latitude=latitude,
                                longitude=longitude,
                                radius_m=radius_m,
                                limit=limit,
                                timeout_seconds=timeout_s,
                            ),
                            timeout=timeout_s,
                        )
                    return tuple(geo_places)
                except asyncio.TimeoutError:
                    errors.append(
                        {
                            "provider": self._geo_provider.provider_name,
                            "code": "timeout",
                            "message": "Geoapify Places request timed out.",
                        }
                    )
                    if self._lifecycle is not None and self._lifecycle.clock.is_expired():
                        self._lifecycle.check_active()
                except ProviderAuthError as exc:
                    with self._lock:
                        self.usage.disabled_providers.add(self._geo_provider.provider_name)
                    errors.append(
                        {"provider": exc.provider, "code": exc.code, "message": exc.message}
                    )
                except ProviderError as exc:
                    errors.append(
                        {"provider": exc.provider, "code": exc.code, "message": exc.message}
                    )
            return ()

        # 1. Local / detached Place Cache via bounded sync worker pool
        _append_unique(await _aquery_local(query, category))

        # 2. Optional async Geoapify Places v2 adapter
        if self._geo_provider is not None and (
            exact_name or not found or (latitude is not None and longitude is not None)
        ):
            geo_cats = _NAMED_PLACE_CATEGORIES if exact_name else (
                norm_cat.provider_categories if norm_cat.raw_category else ())
            geo_results = await _aquery_geo(effective_query, geo_cats)
            geo_received_count = len(geo_results)
            if norm_cat.raw_category and not norm_cat.is_provider_taxonomy:
                geo_results = tuple(
                    p for p in geo_results if place_matches_category(p, norm_cat)[0]
                )
            geo_filtered_count = geo_received_count - len(geo_results)
            _append_unique(geo_results)

        # 3. At most ONE bounded technical fallback when strict search returns empty
        fallback_used = False
        fallback_reason: str | None = None
        if not exact_name and not found and (
            (norm_cat.raw_category and norm_cat.supported and norm_cat.canonical_category != "restaurant")
            or (effective_query and len(norm_q.destination_stripped_tokens) >= 2)
        ):
            stripped_cat_tokens = tuple(
                t
                for t in norm_q.destination_stripped_tokens
                if t not in norm_cat.semantic_keywords
            )
            relaxed_q = (
                " ".join(stripped_cat_tokens)
                if stripped_cat_tokens and stripped_cat_tokens != norm_q.destination_stripped_tokens
                else effective_query
            )
            relaxed_cat = None if (norm_cat.raw_category and relaxed_q) else category
            if relaxed_q != query or relaxed_cat != category:
                fallback_used = True
                fallback_reason = "relaxed_category_or_query_tokens"
                with self._lock:
                    self.usage.place_fallback_queries += 1
                _append_unique(await _aquery_local(relaxed_q, relaxed_cat))
                if not found and self._geo_provider is not None:
                    can_geo_fallback = False
                    with self._lock:
                        if self.usage.place_queries < self._budget.max_place_queries:
                            self.usage.place_queries += 1
                            can_geo_fallback = True
                    if can_geo_fallback:
                        _append_unique(await _aquery_geo(relaxed_q, ()))

        diag_meta = {
            "lookup_mode": "exact_name" if exact_name else "discovery",
            "provider_received_count": geo_received_count,
            "category_filtered_count": geo_filtered_count,
            "original_query": norm_q.raw_query,
            "normalized_query": norm_q.normalized_query or None,
            "destination_stripped_query": (
                norm_q.destination_stripped_query
                if norm_q.destination_stripped_query != norm_q.normalized_query
                else None
            ),
            "raw_category": norm_cat.raw_category,
            "canonical_category": norm_cat.canonical_category,
            "mapped_provider_categories": list(norm_cat.provider_categories),
            "category_supported": norm_cat.supported,
            "fallback_used": fallback_used,
            "fallback_reason": fallback_reason,
            "query_mismatches": 1 if (not found and norm_q.raw_query) else 0,
            "category_mismatches": 1 if (not found and norm_cat.raw_category) else 0,
        }
        if not found:
            diag_meta.update(
                build_empty_search_diagnostics(
                    meta=diag_meta,
                    meal_only=meal_only,
                    tags=tags,
                    fallback_used=fallback_used,
                )
            )
            if errors:
                diag_meta["empty_reason"] = "provider_error"
            elif geo_filtered_count:
                diag_meta["empty_reason"] = "candidate_category_mismatch"
        with self._lock:
            self.last_place_search_diagnostics = diag_meta

        return tuple(found[:limit]), errors, ("ok" if found else "empty")

    async def aget_place_details(
        self, *, destination: str, place_id: str
    ) -> tuple[PlaceEvidence | None, list[dict[str, str]]]:
        """Native async place detail lookup via bounded sync cache + async Geoapify (FIX-01)."""
        if self._lifecycle is not None:
            self._lifecycle.check_active()
        errors: list[dict[str, str]] = []
        if self._place_reader is not None:
            def _read_one() -> PlaceEvidence | None:
                return self._place_reader.get_place(  # type: ignore[union-attr]
                    destination=destination, place_id=place_id
                )

            if self._lifecycle is not None:
                local = await self._lifecycle.run_sync_db(_read_one)
            else:
                local = await asyncio.to_thread(_read_one)
            if local is not None:
                return local, errors

        if (
            self._geo_provider is not None
            and self._geo_provider.provider_name not in self.usage.disabled_providers
            and place_id.startswith("geoapify:")
        ):
            with self._lock:
                can_query = self.usage.place_queries < self._budget.max_place_queries
                if can_query:
                    self.usage.place_queries += 1
            if can_query:
                sem = (
                    self._lifecycle.get_io_semaphore()
                    if self._lifecycle is not None
                    else asyncio.Semaphore(4)
                )
                async with sem:
                    timeout_s = self._effective_http_timeout()
                    try:
                        if hasattr(self._geo_provider, "aget_place_details"):
                            detail = await asyncio.wait_for(
                                self._geo_provider.aget_place_details(
                                    destination=destination,
                                    provider_place_id=place_id,
                                    timeout_seconds=timeout_s,
                                ),
                                timeout=timeout_s,
                            )
                        else:
                            detail = await asyncio.wait_for(
                                asyncio.to_thread(
                                    self._geo_provider.get_place_details,
                                    destination=destination,
                                    provider_place_id=place_id,
                                    timeout_seconds=timeout_s,
                                ),
                                timeout=timeout_s,
                            )
                        if detail is not None:
                            return detail, errors
                    except asyncio.TimeoutError:
                        errors.append(
                            {
                                "provider": "geoapify_place_details",
                                "code": "timeout",
                                "message": "Geoapify Place Details timed out.",
                            }
                        )
                        if self._lifecycle is not None and self._lifecycle.clock.is_expired():
                            self._lifecycle.check_active()
                    except ProviderAuthError as exc:
                        with self._lock:
                            self.usage.disabled_providers.add(self._geo_provider.provider_name)
                        errors.append(
                            {"provider": exc.provider, "code": exc.code, "message": exc.message}
                        )
                    except ProviderError as exc:
                        errors.append(
                            {"provider": exc.provider, "code": exc.code, "message": exc.message}
                        )
        return None, errors
    # ------------------------------------------------------------------

    def get_route(
        self,
        *,
        origin_place_id: str,
        destination_place_id: str,
        origin_lat: float,
        origin_lon: float,
        destination_lat: float,
        destination_lon: float,
        mode: TransportMode,
        departure_time_iso: str | None = None,
        force_refresh: bool = False,
    ) -> RouteOutcome:
        if self.exact_lookup_enabled and not self._valid_route_endpoints(
            origin_place_id, destination_place_id, origin_lat, origin_lon, destination_lat, destination_lon
        ):
            return RouteOutcome(status="invalid_request", message="Distinct valid geographic endpoints required.")
        if self._routing_provider is None:
            return RouteOutcome(
                status="route_unavailable",
                message="No routing provider is configured for this run.",
            )
        if self._routing_provider.provider_name in self.usage.disabled_providers:
            return RouteOutcome(
                status="route_unavailable",
                message=f"Routing provider '{self._routing_provider.provider_name}' is disabled due to prior auth failure.",
            )

        # Directional cache key: A->B is distinct from B->A!
        cache_key = (
            self._routing_provider.provider_name,
            origin_place_id,
            destination_place_id,
            round(origin_lat, 5),
            round(origin_lon, 5),
            round(destination_lat, 5),
            round(destination_lon, 5),
            mode.value,
            departure_time_iso or "",
        )
        with self._lock:
            if not force_refresh and cache_key in self._route_cache:
                self.usage.cache_hits += 1
                return RouteOutcome(
                    status="ok",
                    route=self._route_cache[cache_key],
                    deduplicated_from_cache=True,
                    message="Returned cached directional route evidence.",
                )

        attempts = 0
        max_attempts = 1 + max(0, self._budget.max_retries)
        errors: list[dict[str, str]] = []

        while attempts < max_attempts:
            with self._lock:
                if self.usage.route_queries >= self._budget.max_route_queries:
                    return RouteOutcome(
                        status="budget_exceeded",
                        errors=tuple(errors),
                        message=f"Routing request budget exhausted ({self._budget.max_route_queries} requests).",
                    )
                self.usage.route_queries += 1
                if attempts > 0:
                    self.usage.retries += 1
            attempts += 1

            try:
                route = self._routing_provider.get_route(
                    origin_place_id=origin_place_id,
                    destination_place_id=destination_place_id,
                    origin_lat=origin_lat,
                    origin_lon=origin_lon,
                    destination_lat=destination_lat,
                    destination_lon=destination_lon,
                    mode=mode,
                    departure_time_iso=departure_time_iso,
                    timeout_seconds=self._budget.http_timeout_seconds,
                )
                with self._lock:
                    self._route_cache[cache_key] = route
                return RouteOutcome(
                    status="ok",
                    route=route,
                    message=f"Retrieved {mode.value} route via {self._routing_provider.provider_name}.",
                )
            except ProviderAuthError as exc:
                with self._lock:
                    self.usage.disabled_providers.add(self._routing_provider.provider_name)
                errors.append({"provider": exc.provider, "code": exc.code, "message": exc.message})
                return RouteOutcome(
                    status="route_unavailable",
                    errors=tuple(errors),
                    message=exc.message,
                )
            except ProviderTimeoutError as exc:
                errors.append({"provider": exc.provider, "code": exc.code, "message": exc.message})
                continue
            except ProviderError as exc:
                errors.append({"provider": exc.provider, "code": exc.code, "message": exc.message})
                return RouteOutcome(
                    status="route_unavailable",
                    errors=tuple(errors),
                    message=exc.message,
                )

        return RouteOutcome(
            status="route_unavailable",
            errors=tuple(errors),
            message="Routing request failed after bounded retries.",
        )
