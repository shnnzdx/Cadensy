"""Lightweight HTTP Provider Adapters for PA-02A Agentic Search & Place Discovery.

Official API contracts verified 2026-12-12:
- DeepSeek Search: POST https://api.deepseek.com/v1/tools/search (Bearer auth)
- DeepSeek Fetch:  POST https://api.deepseek.com/v1/tools/fetch  (Bearer auth)
- Tavily Search:   POST https://api.tavily.com/search            (Bearer auth)
- Tavily Extract:  POST https://api.tavily.com/extract           (Bearer auth)
- Geoapify Places: GET  https://api.geoapify.com/v2/places       (x-api-key header)
- Geoapify Place Details: GET https://api.geoapify.com/v2/place-details (x-api-key header)
- Geoapify Geocode: GET https://api.geoapify.com/v1/geocode/search (x-api-key header)

Reserved for future evaluation (NOT implemented in PA-02A):
- Parallel Search (https://docs.parallel.ai/)
- Firecrawl Advanced Extraction (https://docs.firecrawl.dev/)

Every adapter accepts an optional ``transport: httpx.BaseTransport`` so unit and
integration tests verify real HTTP request construction, auth headers, payload
minimization, response parsing, and error handling with ``httpx.MockTransport``
and zero live paid API calls.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
import threading
from typing import Any, Protocol

import httpx

from .contracts import FactProvenance, FactSourceKind, PlaceEvidence
from .security import truncate_text
from .http_diagnostics import DiagnosticClient, DiagnosticAsyncClient, diagnostics_active

DEEPSEEK_SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
DEEPSEEK_FETCH_URL = "https://api.deepseek.com/v1/tools/fetch"
TAVILY_SEARCH_URL = "https://api.tavily.com/search"
TAVILY_EXTRACT_URL = "https://api.tavily.com/extract"
GEOAPIFY_GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
GEOAPIFY_PLACES_URL = "https://api.geoapify.com/v2/places"
GEOAPIFY_PLACE_DETAILS_URL = "https://api.geoapify.com/v2/place-details"


# ---------------------------------------------------------------------------
# Typed Technical Provider Errors (distinct from Semantic Failures)
# ---------------------------------------------------------------------------


class ProviderError(RuntimeError):
    """Base technical error from an external search/extract/places provider."""

    def __init__(self, provider: str, code: str, message: str) -> None:
        super().__init__(message)
        self.provider = provider
        self.code = code
        self.message = message


class ProviderAuthError(ProviderError):
    """401/403 or missing API key — disable provider for remainder of run."""


class ProviderRateLimitError(ProviderError):
    """429 Too Many Requests — carries optional Retry-After seconds."""

    def __init__(
        self,
        provider: str,
        message: str,
        *,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(provider, "rate_limited", message)
        self.retry_after_seconds = retry_after_seconds


class ProviderTimeoutError(ProviderError):
    """HTTP request exceeded configured per-request timeout."""


class ProviderUnavailableError(ProviderError):
    """5xx, network error, or malformed provider response."""


# ---------------------------------------------------------------------------
# Raw normalized provider DTOs
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RawWebHit:
    title: str
    url: str
    snippet: str
    source_provider: str
    summary: str = ""
    published_at: str | None = None
    authority: int | None = None


@dataclass(frozen=True)
class RawExtractedPage:
    url: str
    title: str
    content: str
    source_provider: str
    truncated: bool = False


# ---------------------------------------------------------------------------
# Lightweight Adapter Protocols
# ---------------------------------------------------------------------------


class WebSearchProvider(Protocol):
    provider_name: str

    def search(
        self,
        *,
        query: str,
        max_results: int = 5,
        timeout_seconds: float = 12.0,
        ori_question: str | None = None,
        search_depth: str = "basic",
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
        time_range: str | None = None,
    ) -> tuple[RawWebHit, ...]: ...


class WebExtractProvider(Protocol):
    provider_name: str

    def extract(
        self,
        *,
        url: str,
        query: str | None = None,
        timeout_seconds: float = 12.0,
        max_chars: int = 3000,
    ) -> RawExtractedPage | None: ...


class GeoPlacesProvider(Protocol):
    provider_name: str

    def search_places(
        self,
        *,
        destination: str,
        categories: Sequence[str] = (),
        query: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 10,
        timeout_seconds: float = 12.0,
    ) -> tuple[PlaceEvidence, ...]: ...

    def get_place_details(
        self,
        *,
        destination: str,
        provider_place_id: str,
        timeout_seconds: float = 12.0,
    ) -> PlaceEvidence | None: ...


# ---------------------------------------------------------------------------
# Helper for HTTP status classification
# ---------------------------------------------------------------------------


def _parse_retry_after(response: httpx.Response) -> float | None:
    raw = response.headers.get("Retry-After")
    if not raw:
        return None
    try:
        val = float(raw.strip())
        return max(0.0, val)
    except ValueError:
        return None


def _raise_for_provider_status(provider: str, response: httpx.Response) -> None:
    status = response.status_code
    if 200 <= status < 300:
        return
    if status in {401, 403}:
        raise ProviderAuthError(
            provider,
            "auth_failed",
            f"{provider} rejected authentication (HTTP {status}).",
        )
    if status == 429:
        raise ProviderRateLimitError(
            provider,
            f"{provider} rate limit exceeded (HTTP 429).",
            retry_after_seconds=_parse_retry_after(response),
        )
    if status >= 500:
        raise ProviderUnavailableError(
            provider,
            "provider_5xx",
            f"{provider} service unavailable (HTTP {status}).",
        )
    raise ProviderUnavailableError(
        provider,
        f"http_{status}",
        f"{provider} returned unexpected HTTP {status}.",
    )


def _make_client(
    *, timeout_seconds: float, transport: httpx.BaseTransport | None
) -> httpx.Client:
    kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(timeout_seconds),
        "follow_redirects": False,  # Prevent unvalidated redirect SSRF
    }
    if transport is not None:
        kwargs["transport"] = transport
    return (DiagnosticClient if diagnostics_active() else httpx.Client)(**kwargs)


def _make_async_client(
    *, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None
) -> httpx.AsyncClient:
    kwargs: dict[str, Any] = {
        "timeout": httpx.Timeout(timeout_seconds),
        "follow_redirects": False,
    }
    if transport is not None:
        kwargs["transport"] = transport
    return (DiagnosticAsyncClient if diagnostics_active() else httpx.AsyncClient)(**kwargs)


# ---------------------------------------------------------------------------
# DeepSeek Search & Fetch Adapters
# ---------------------------------------------------------------------------


class DeepSeekSearchAdapter:
    """Adapter for ``POST https://api.deepseek.com/v1/tools/search``."""

    provider_name = "deepseek_search"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEEPSEEK_SEARCH_URL,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._url = base_url
        self._transport = transport
        self._async_transport = async_transport
        # Run/instance-scoped city boundary cache: (normalized_destination, lang) -> geoapify place_id.
        # Prevents redundant /v1/geocode/search calls across thematic category searches in one run
        # without cross-city contamination or persistent state.
        self._destination_lock = threading.Lock()
        self._destination_place_ids: dict[tuple[str, str], str] = {}

    def _cached_destination_place_id(self, destination: str, lang: str = "en") -> str | None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            return self._destination_place_ids.get(key)

    def _store_destination_place_id(self, destination: str, place_id: str, lang: str = "en") -> None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            self._destination_place_ids[key] = place_id

    async def asearch(
        self,
        *,
        query: str,
        max_results: int = 5,
        timeout_seconds: float = 12.0,
        ori_question: str | None = None,
        search_depth: str = "basic",
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
        time_range: str | None = None,
    ) -> tuple[RawWebHit, ...]:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "DeepSeek API key is missing."
            )
        effective_query = query
        if include_domains:
            site_clause = " ".join(f"site:{d.strip()}" for d in include_domains if d.strip())
            if site_clause and len(effective_query) + 1 + len(site_clause) <= 128:
                effective_query = f"{effective_query} {site_clause}"
        if exclude_domains:
            excl_clause = " ".join(f"-site:{d.strip()}" for d in exclude_domains if d.strip())
            if excl_clause and len(effective_query) + 1 + len(excl_clause) <= 128:
                effective_query = f"{effective_query} {excl_clause}"
        body: dict[str, Any] = {
            "query": effective_query[:128],
            "count": max(1, min(max_results, 50)),
            "need_content": False,
        }
        if ori_question and ori_question.strip():
            body["ori_question"] = ori_question.strip()[:128]
        try:
            async with _make_async_client(
                timeout_seconds=timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "DeepSeek Search request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "DeepSeek Search network failure."
            ) from exc
        _raise_for_provider_status(self.provider_name, resp)
        data = resp.json()
        return tuple(
            RawWebHit(
                title=str(item.get("title") or item.get("url") or "").strip(),
                url=str(item.get("url") or "").strip(),
                snippet=str(item.get("snippet") or str(item.get("summary") or "")[:240]).strip(),
                summary=str(item.get("summary") or "").strip(),
                source_provider=self.provider_name,
                authority=int(item["authority"]) if isinstance(item.get("authority"), int) else None,
            )
            for item in (data.get("results") or ())
            if isinstance(item, dict) and str(item.get("url") or "").strip()
        )

    def search(
        self,
        *,
        query: str,
        max_results: int = 5,
        timeout_seconds: float = 12.0,
        ori_question: str | None = None,
        search_depth: str = "basic",
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
        time_range: str | None = None,
    ) -> tuple[RawWebHit, ...]:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "DeepSeek API key is missing."
            )
        # Preserve domain filters via DeepSeek's documented site:/-site: operators
        effective_query = query
        if include_domains:
            site_clause = " ".join(f"site:{d.strip()}" for d in include_domains if d.strip())
            if site_clause and len(effective_query) + 1 + len(site_clause) <= 128:
                effective_query = f"{effective_query} {site_clause}"
        if exclude_domains:
            excl_clause = " ".join(f"-site:{d.strip()}" for d in exclude_domains if d.strip())
            if excl_clause and len(effective_query) + 1 + len(excl_clause) <= 128:
                effective_query = f"{effective_query} {excl_clause}"

        body: dict[str, Any] = {
            "query": effective_query[:128],
            "count": max(1, min(max_results, 50)),
            "need_content": False,
        }
        if ori_question and ori_question.strip():
            body["ori_question"] = ori_question.strip()[:128]

        try:
            with _make_client(
                timeout_seconds=timeout_seconds, transport=self._transport
            ) as client:
                resp = client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "DeepSeek Search request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "DeepSeek Search network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, resp)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "DeepSeek Search returned invalid JSON."
            ) from exc

        hits: list[RawWebHit] = []
        for item in data.get("results") or ():
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            if not url:
                continue
            snippet = str(item.get("snippet") or "").strip()
            summary = str(item.get("summary") or "").strip()
            authority_raw = item.get("authority")
            authority = int(authority_raw) if isinstance(authority_raw, int) else None
            hits.append(
                RawWebHit(
                    title=title or url,
                    url=url,
                    snippet=snippet or summary[:240],
                    summary=summary,
                    source_provider=self.provider_name,
                    authority=authority,
                )
            )
        return tuple(hits)


class DeepSeekFetchAdapter:
    """Adapter for ``POST https://api.deepseek.com/v1/tools/fetch``."""

    provider_name = "deepseek_fetch"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = DEEPSEEK_FETCH_URL,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._url = base_url
        self._transport = transport
        self._async_transport = async_transport
        # Run/instance-scoped city boundary cache: (normalized_destination, lang) -> geoapify place_id.
        # Prevents redundant /v1/geocode/search calls across thematic category searches in one run
        # without cross-city contamination or persistent state.
        self._destination_lock = threading.Lock()
        self._destination_place_ids: dict[tuple[str, str], str] = {}

    def _cached_destination_place_id(self, destination: str, lang: str = "en") -> str | None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            return self._destination_place_ids.get(key)

    def _store_destination_place_id(self, destination: str, place_id: str, lang: str = "en") -> None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            self._destination_place_ids[key] = place_id

    async def aextract(
        self,
        *,
        url: str,
        query: str | None = None,
        timeout_seconds: float = 12.0,
        max_chars: int = 3000,
    ) -> RawExtractedPage | None:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "DeepSeek API key is missing."
            )
        try:
            async with _make_async_client(
                timeout_seconds=timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"url": url},
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "DeepSeek Fetch request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "DeepSeek Fetch network failure."
            ) from exc
        _raise_for_provider_status(self.provider_name, resp)
        data = resp.json()
        content = str(data.get("content") or "").strip()
        if not content:
            return None
        excerpt, truncated = truncate_text(content, max_chars)
        return RawExtractedPage(
            url=url,
            title=str(data.get("title") or url).strip(),
            content=excerpt,
            source_provider=self.provider_name,
            truncated=truncated,
        )

    def extract(
        self,
        *,
        url: str,
        query: str | None = None,
        timeout_seconds: float = 12.0,
        max_chars: int = 3000,
    ) -> RawExtractedPage | None:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "DeepSeek API key is missing."
            )
        try:
            with _make_client(
                timeout_seconds=timeout_seconds, transport=self._transport
            ) as client:
                resp = client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"url": url},
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "DeepSeek Fetch request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "DeepSeek Fetch network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, resp)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "DeepSeek Fetch returned invalid JSON."
            ) from exc

        content = str(data.get("content") or "").strip()
        if not content:
            return None
        title = str(data.get("title") or url).strip()
        excerpt, truncated = truncate_text(content, max_chars)
        return RawExtractedPage(
            url=url,
            title=title,
            content=excerpt,
            source_provider=self.provider_name,
            truncated=truncated,
        )


# ---------------------------------------------------------------------------
# Tavily Search & Extract Adapters
# ---------------------------------------------------------------------------


class TavilySearchAdapter:
    """Adapter for ``POST https://api.tavily.com/search``."""

    provider_name = "tavily_search"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = TAVILY_SEARCH_URL,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._url = base_url
        self._transport = transport
        self._async_transport = async_transport
        # Run/instance-scoped city boundary cache: (normalized_destination, lang) -> geoapify place_id.
        # Prevents redundant /v1/geocode/search calls across thematic category searches in one run
        # without cross-city contamination or persistent state.
        self._destination_lock = threading.Lock()
        self._destination_place_ids: dict[tuple[str, str], str] = {}

    def _cached_destination_place_id(self, destination: str, lang: str = "en") -> str | None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            return self._destination_place_ids.get(key)

    def _store_destination_place_id(self, destination: str, place_id: str, lang: str = "en") -> None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            self._destination_place_ids[key] = place_id

    async def asearch(
        self,
        *,
        query: str,
        max_results: int = 5,
        timeout_seconds: float = 12.0,
        ori_question: str | None = None,
        search_depth: str = "basic",
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
        time_range: str | None = None,
    ) -> tuple[RawWebHit, ...]:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Tavily API key is missing."
            )
        body: dict[str, Any] = {
            "query": query,
            "search_depth": search_depth if search_depth in {"basic", "advanced"} else "basic",
            "max_results": max(1, min(max_results, 20)),
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }
        if include_domains:
            body["include_domains"] = [d.strip() for d in include_domains if d.strip()]
        if exclude_domains:
            body["exclude_domains"] = [d.strip() for d in exclude_domains if d.strip()]
        if time_range in {"day", "week", "month", "year"}:
            body["time_range"] = time_range

        try:
            async with _make_async_client(
                timeout_seconds=timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Tavily Search request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Tavily Search network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, resp)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Tavily Search returned invalid JSON."
            ) from exc
        return self._parse_search_response(data)

    def _parse_search_response(self, data: dict[str, Any]) -> tuple[RawWebHit, ...]:
        hits: list[RawWebHit] = []
        for item in data.get("results") or ():
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            if not url:
                continue
            content = str(item.get("content") or "").strip()
            pub = item.get("published_date")
            hits.append(
                RawWebHit(
                    title=title or url,
                    url=url,
                    snippet=content[:300],
                    summary=content,
                    source_provider=self.provider_name,
                    published_at=str(pub).strip() if pub else None,
                )
            )
        return tuple(hits)

    def search(
        self,
        *,
        query: str,
        max_results: int = 5,
        timeout_seconds: float = 12.0,
        ori_question: str | None = None,
        search_depth: str = "basic",
        include_domains: Sequence[str] = (),
        exclude_domains: Sequence[str] = (),
        time_range: str | None = None,
    ) -> tuple[RawWebHit, ...]:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Tavily API key is missing."
            )
        body: dict[str, Any] = {
            "query": query,
            "search_depth": search_depth if search_depth in {"basic", "advanced"} else "basic",
            "max_results": max(1, min(max_results, 20)),
            "include_answer": False,
            "include_raw_content": False,
            "include_images": False,
        }
        if include_domains:
            body["include_domains"] = [d.strip() for d in include_domains if d.strip()]
        if exclude_domains:
            body["exclude_domains"] = [d.strip() for d in exclude_domains if d.strip()]
        if time_range in {"day", "week", "month", "year"}:
            body["time_range"] = time_range

        try:
            with _make_client(
                timeout_seconds=timeout_seconds, transport=self._transport
            ) as client:
                resp = client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Tavily Search request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Tavily Search network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, resp)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Tavily Search returned invalid JSON."
            ) from exc

        hits: list[RawWebHit] = []
        for item in data.get("results") or ():
            if not isinstance(item, dict):
                continue
            url = str(item.get("url") or "").strip()
            title = str(item.get("title") or "").strip()
            if not url:
                continue
            content = str(item.get("content") or "").strip()
            pub = item.get("published_date")
            hits.append(
                RawWebHit(
                    title=title or url,
                    url=url,
                    snippet=content[:300],
                    summary=content,
                    source_provider=self.provider_name,
                    published_at=str(pub).strip() if pub else None,
                )
            )
        return tuple(hits)


class TavilyExtractAdapter:
    """Adapter for ``POST https://api.tavily.com/extract``."""

    provider_name = "tavily_extract"

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str = TAVILY_EXTRACT_URL,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._url = base_url
        self._transport = transport
        self._async_transport = async_transport
        # Run/instance-scoped city boundary cache: (normalized_destination, lang) -> geoapify place_id.
        # Prevents redundant /v1/geocode/search calls across thematic category searches in one run
        # without cross-city contamination or persistent state.
        self._destination_lock = threading.Lock()
        self._destination_place_ids: dict[tuple[str, str], str] = {}

    def _cached_destination_place_id(self, destination: str, lang: str = "en") -> str | None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            return self._destination_place_ids.get(key)

    def _store_destination_place_id(self, destination: str, place_id: str, lang: str = "en") -> None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            self._destination_place_ids[key] = place_id

    async def aextract(
        self,
        *,
        url: str,
        query: str | None = None,
        timeout_seconds: float = 12.0,
        max_chars: int = 3000,
    ) -> RawExtractedPage | None:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Tavily API key is missing."
            )
        body: dict[str, Any] = {
            "urls": [url],
            "extract_depth": "basic",
            "include_images": False,
        }
        if query and query.strip():
            body["query"] = query.strip()[:128]
            body["chunks_per_source"] = 3

        try:
            async with _make_async_client(
                timeout_seconds=timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Tavily Extract request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Tavily Extract network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, resp)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Tavily Extract returned invalid JSON."
            ) from exc

        results = data.get("results") or []
        if not results or not isinstance(results[0], dict):
            return None
        raw_content = str(results[0].get("raw_content") or "").strip()
        if not raw_content:
            return None
        excerpt, truncated = truncate_text(raw_content, max_chars)
        return RawExtractedPage(
            url=str(results[0].get("url") or url),
            title=str(results[0].get("title") or url).strip(),
            content=excerpt,
            source_provider=self.provider_name,
            truncated=truncated,
        )

    def extract(
        self,
        *,
        url: str,
        query: str | None = None,
        timeout_seconds: float = 12.0,
        max_chars: int = 3000,
    ) -> RawExtractedPage | None:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Tavily API key is missing."
            )
        body: dict[str, Any] = {
            "urls": [url],
            "extract_depth": "basic",
            "include_images": False,
        }
        if query and query.strip():
            body["query"] = query.strip()[:128]
            body["chunks_per_source"] = 3

        try:
            with _make_client(
                timeout_seconds=timeout_seconds, transport=self._transport
            ) as client:
                resp = client.post(
                    self._url,
                    headers={
                        "Authorization": f"Bearer {self._api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Tavily Extract request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Tavily Extract network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, resp)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Tavily Extract returned invalid JSON."
            ) from exc

        results = data.get("results") or []
        if not results or not isinstance(results[0], dict):
            return None
        raw_content = str(results[0].get("raw_content") or "").strip()
        if not raw_content:
            return None
        excerpt, truncated = truncate_text(raw_content, max_chars)
        return RawExtractedPage(
            url=str(results[0].get("url") or url),
            title=str(results[0].get("title") or url).strip(),
            content=excerpt,
            source_provider=self.provider_name,
            truncated=truncated,
        )


# ---------------------------------------------------------------------------
# Geoapify Places v2 & Place Details v2 Adapter
# ---------------------------------------------------------------------------


class GeoapifyPlacesAdapter:
    """Adapter for Geoapify Places API v2 & Place Details API v2 (x-api-key header)."""

    provider_name = "geoapify_places"

    def __init__(
        self,
        *,
        api_key: str,
        geocode_url: str = GEOAPIFY_GEOCODE_URL,
        places_url: str = GEOAPIFY_PLACES_URL,
        details_url: str = GEOAPIFY_PLACE_DETAILS_URL,
        transport: httpx.BaseTransport | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._api_key = api_key.strip()
        self._geocode_url = geocode_url
        self._places_url = places_url
        self._details_url = details_url
        self._transport = transport
        self._async_transport = async_transport
        # Run/instance-scoped city boundary cache: (normalized_destination, lang) -> geoapify place_id.
        # Prevents redundant /v1/geocode/search calls across thematic category searches in one run
        # without cross-city contamination or persistent state.
        self._destination_lock = threading.Lock()
        self._destination_place_ids: dict[tuple[str, str], str] = {}

    def _cached_destination_place_id(self, destination: str, lang: str = "en") -> str | None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            return self._destination_place_ids.get(key)

    def _store_destination_place_id(self, destination: str, place_id: str, lang: str = "en") -> None:
        key = (" ".join(destination.strip().casefold().split()), lang)
        with self._destination_lock:
            self._destination_place_ids[key] = place_id

    @staticmethod
    def _exact_params(entity_name: str, destination: str) -> dict[str, Any]:
        return {"text": f"{entity_name}, {destination}", "limit": 10,
                "format": "json", "lang": "en", "bias": "countrycode:none"}

    def _parse_exact(self, response: httpx.Response, destination: str) -> tuple[PlaceEvidence, ...]:
        _raise_for_provider_status(self.provider_name, response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderUnavailableError(self.provider_name, "invalid_json",
                                           "Geoapify Geocoding returned invalid JSON.") from exc
        rows = payload.get("results") if isinstance(payload, dict) else None
        if (not isinstance(rows, list) or len(rows) >= 10
                or any(not isinstance(row, dict) for row in rows)):
            raise ProviderUnavailableError(self.provider_name, "invalid_response",
                                           "Geoapify Geocoding returned incomplete results.")
        now = datetime.now(timezone.utc).isoformat()
        results = []
        for row in rows:
            raw_id = row.get("place_id")
            name = row.get("name")
            if not isinstance(raw_id, str) or not raw_id.strip() or not isinstance(name, str):
                raise ProviderUnavailableError(self.provider_name, "invalid_response",
                                               "Geoapify Geocoding returned an unidentified result.")
            pid = f"geoapify:{raw_id.strip()}"
            rank = row.get("rank")
            confidence = rank.get("confidence") if isinstance(rank, dict) else None
            aliases = tuple(v for k, v in row.items()
                            if isinstance(k, str) and k.startswith("name:")
                            and isinstance(v, str) and v.strip())
            def string_field(key):
                value = row.get(key)
                return value.strip() if isinstance(value, str) and value.strip() else None
            results.append(PlaceEvidence(
                place_id=pid, name=name, destination=destination, category=None,
                address=string_field("formatted"),
                latitude=row.get("lat"), longitude=row.get("lon"),
                price_per_person=None, duration_min=None, opens_hour=None, closes_hour=None,
                opening_hours_text=None, is_meal_venue=False,
                local_name=string_field("name:local"), aliases=aliases,
                city=string_field("city"), country=string_field("country"),
                country_code=string_field("country_code"), state=string_field("state"),
                state_code=string_field("state_code"),
                street=string_field("street"), result_type=string_field("result_type"),
                confidence=confidence,
                provenance=FactProvenance(FactSourceKind.GEOAPIFY_GEOCODING, pid, now, True),
            ))
        return tuple(results)

    def lookup_exact(self, *, entity_name: str, destination: str,
                     timeout_seconds: float = 12.0) -> tuple[PlaceEvidence, ...]:
        if not self._api_key:
            raise ProviderAuthError(self.provider_name, "missing_api_key", "Geoapify API key is missing.")
        try:
            with _make_client(timeout_seconds=timeout_seconds, transport=self._transport) as client:
                response = client.get(self._geocode_url, headers={"x-api-key": self._api_key},
                                      params=self._exact_params(entity_name, destination))
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.provider_name, "timeout", "Geoapify Geocoding timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(self.provider_name, "network_error",
                                           "Geoapify Geocoding network failure.") from exc
        return self._parse_exact(response, destination)

    async def alookup_exact(self, *, entity_name: str, destination: str,
                            timeout_seconds: float = 12.0) -> tuple[PlaceEvidence, ...]:
        if not self._api_key:
            raise ProviderAuthError(self.provider_name, "missing_api_key", "Geoapify API key is missing.")
        try:
            async with _make_async_client(timeout_seconds=timeout_seconds, transport=self._async_transport) as client:
                response = await client.get(self._geocode_url, headers={"x-api-key": self._api_key},
                                            params=self._exact_params(entity_name, destination))
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(self.provider_name, "timeout", "Geoapify Geocoding timed out.") from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(self.provider_name, "network_error",
                                           "Geoapify Geocoding network failure.") from exc
        return self._parse_exact(response, destination)

    async def asearch_places(
        self,
        *,
        destination: str,
        categories: Sequence[str] = (),
        query: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 10,
        timeout_seconds: float = 12.0,
    ) -> tuple[PlaceEvidence, ...]:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Geoapify API key is missing."
            )
        headers = {"x-api-key": self._api_key}
        cat_param = ",".join(c.strip() for c in categories if c.strip()) or "tourism.sights"

        try:
            async with _make_async_client(
                timeout_seconds=timeout_seconds, transport=self._async_transport
            ) as client:
                params: dict[str, Any] = {
                    "categories": cat_param,
                    "limit": max(1, min(limit, 30)),
                    "lang": "en",
                }
                if query and query.strip():
                    params["name"] = query.strip()[:120]

                if latitude is not None and longitude is not None:
                    r_m = max(100, min(radius_m or 3000, 25000))
                    params["filter"] = f"circle:{longitude},{latitude},{r_m}"
                else:
                    city_place_id = self._cached_destination_place_id(destination, "en")
                    if city_place_id is None:
                        geo_resp = await client.get(
                            self._geocode_url,
                            headers=headers,
                            params={
                                "text": destination,
                                "type": "city",
                                "limit": 1,
                                "format": "json",
                                "lang": "en",
                            },
                        )
                        _raise_for_provider_status(self.provider_name, geo_resp)
                        try:
                            geo_payload = geo_resp.json()
                        except ValueError as exc:
                            raise ProviderUnavailableError(
                                self.provider_name,
                                "invalid_json",
                                "Geoapify Geocoding returned invalid JSON.",
                            ) from exc
                        geo_results = geo_payload.get("results") or [] if isinstance(geo_payload, dict) else []
                        if not geo_results or not geo_results[0].get("place_id"):
                            return ()
                        city_place_id = str(geo_results[0]["place_id"]).strip()
                        if not city_place_id:
                            return ()
                        self._store_destination_place_id(destination, city_place_id, "en")
                    params["filter"] = f"place:{city_place_id}"

                places_resp = await client.get(
                    self._places_url,
                    headers=headers,
                    params=params,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Geoapify Places request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Geoapify Places network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, places_resp)
        try:
            payload = places_resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Geoapify Places returned invalid JSON."
            ) from exc

        now_iso = datetime.now(timezone.utc).isoformat()
        results: list[PlaceEvidence] = []
        for feature in payload.get("features") or ():
            place = _feature_to_place_evidence(
                feature,
                destination=destination,
                source_kind=FactSourceKind.GEOAPIFY_PLACES,
                retrieved_at_iso=now_iso,
            )
            if place is not None:
                results.append(place)
        return tuple(results)

    async def aget_place_details(
        self,
        *,
        destination: str,
        provider_place_id: str,
        timeout_seconds: float = 12.0,
    ) -> PlaceEvidence | None:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Geoapify API key is missing."
            )
        raw_id = provider_place_id.removeprefix("geoapify:").strip()
        if not raw_id:
            return None
        try:
            async with _make_async_client(
                timeout_seconds=timeout_seconds, transport=self._async_transport
            ) as client:
                resp = await client.get(
                    self._details_url,
                    headers={"x-api-key": self._api_key},
                    params={"id": raw_id, "features": "details"},
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "geoapify_place_details", "timeout", "Geoapify Place Details timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                "geoapify_place_details",
                "network_error",
                "Geoapify Place Details network failure.",
            ) from exc

        _raise_for_provider_status("geoapify_place_details", resp)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                "geoapify_place_details",
                "invalid_json",
                "Geoapify Place Details returned invalid JSON.",
            ) from exc

        features = payload.get("features") or []
        if not features:
            return None
        now_iso = datetime.now(timezone.utc).isoformat()
        return _feature_to_place_evidence(
            features[0],
            destination=destination,
            source_kind=FactSourceKind.GEOAPIFY_PLACE_DETAILS,
            retrieved_at_iso=now_iso,
        )

    def search_places(
        self,
        *,
        destination: str,
        categories: Sequence[str] = (),
        query: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        radius_m: int | None = None,
        limit: int = 10,
        timeout_seconds: float = 12.0,
    ) -> tuple[PlaceEvidence, ...]:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Geoapify API key is missing."
            )
        headers = {"x-api-key": self._api_key}
        cat_param = ",".join(c.strip() for c in categories if c.strip()) or "tourism.sights"

        try:
            with _make_client(
                timeout_seconds=timeout_seconds, transport=self._transport
            ) as client:
                params: dict[str, Any] = {
                    "categories": cat_param,
                    "limit": max(1, min(limit, 30)),
                    "lang": "en",
                }
                if query and query.strip():
                    params["name"] = query.strip()[:120]

                if latitude is not None and longitude is not None:
                    r_m = max(100, min(radius_m or 3000, 25000))
                    params["filter"] = f"circle:{longitude},{latitude},{r_m}"
                else:
                    city_place_id = self._cached_destination_place_id(destination, "en")
                    if city_place_id is None:
                        geo_resp = client.get(
                            self._geocode_url,
                            headers=headers,
                            params={
                                "text": destination,
                                "type": "city",
                                "limit": 1,
                                "format": "json",
                                "lang": "en",
                            },
                        )
                        _raise_for_provider_status(self.provider_name, geo_resp)
                        try:
                            geo_payload = geo_resp.json()
                        except ValueError as exc:
                            raise ProviderUnavailableError(
                                self.provider_name,
                                "invalid_json",
                                "Geoapify Geocoding returned invalid JSON.",
                            ) from exc
                        geo_results = geo_payload.get("results") or [] if isinstance(geo_payload, dict) else []
                        if not geo_results or not geo_results[0].get("place_id"):
                            return ()
                        city_place_id = str(geo_results[0]["place_id"]).strip()
                        if not city_place_id:
                            return ()
                        self._store_destination_place_id(destination, city_place_id, "en")
                    params["filter"] = f"place:{city_place_id}"

                places_resp = client.get(
                    self._places_url,
                    headers=headers,
                    params=params,
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                self.provider_name, "timeout", "Geoapify Places request timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "network_error", "Geoapify Places network failure."
            ) from exc

        _raise_for_provider_status(self.provider_name, places_resp)
        try:
            payload = places_resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                self.provider_name, "invalid_json", "Geoapify Places returned invalid JSON."
            ) from exc

        now_iso = datetime.now(timezone.utc).isoformat()
        results: list[PlaceEvidence] = []
        for feature in payload.get("features") or ():
            place = _feature_to_place_evidence(
                feature,
                destination=destination,
                source_kind=FactSourceKind.GEOAPIFY_PLACES,
                retrieved_at_iso=now_iso,
            )
            if place is not None:
                results.append(place)
        return tuple(results)

    def get_place_details(
        self,
        *,
        destination: str,
        provider_place_id: str,
        timeout_seconds: float = 12.0,
    ) -> PlaceEvidence | None:
        if not self._api_key:
            raise ProviderAuthError(
                self.provider_name, "missing_api_key", "Geoapify API key is missing."
            )
        raw_id = provider_place_id.removeprefix("geoapify:").strip()
        if not raw_id:
            return None
        try:
            with _make_client(
                timeout_seconds=timeout_seconds, transport=self._transport
            ) as client:
                resp = client.get(
                    self._details_url,
                    headers={"x-api-key": self._api_key},
                    params={"id": raw_id, "features": "details"},
                )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(
                "geoapify_place_details", "timeout", "Geoapify Place Details timed out."
            ) from exc
        except httpx.HTTPError as exc:
            raise ProviderUnavailableError(
                "geoapify_place_details",
                "network_error",
                "Geoapify Place Details network failure.",
            ) from exc

        _raise_for_provider_status("geoapify_place_details", resp)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise ProviderUnavailableError(
                "geoapify_place_details",
                "invalid_json",
                "Geoapify Place Details returned invalid JSON.",
            ) from exc

        features = payload.get("features") or []
        if not features:
            return None
        now_iso = datetime.now(timezone.utc).isoformat()
        return _feature_to_place_evidence(
            features[0],
            destination=destination,
            source_kind=FactSourceKind.GEOAPIFY_PLACE_DETAILS,
            retrieved_at_iso=now_iso,
        )


def _feature_to_place_evidence(
    feature: Any,
    *,
    destination: str,
    source_kind: FactSourceKind,
    retrieved_at_iso: str,
) -> PlaceEvidence | None:
    if not isinstance(feature, dict):
        return None
    props = feature.get("properties") or {}
    raw_id = str(props.get("place_id") or "").strip()
    name = str(props.get("name") or props.get("address_line1") or "").strip()
    if not raw_id or not name:
        return None

    lat = props.get("lat")
    lon = props.get("lon")
    coords = (feature.get("geometry") or {}).get("coordinates") or ()
    if (lat is None or lon is None) and len(coords) >= 2:
        lon, lat = coords[0], coords[1]

    categories = tuple(str(c) for c in (props.get("categories") or ()) if c)
    primary_cat = categories[0] if categories else None
    is_meal = any(
        c.startswith("catering.") or c in {"catering", "restaurant", "cafe"}
        for c in categories
    )
    address_parts = [
        str(props.get("address_line1") or "").strip(),
        str(props.get("address_line2") or "").strip(),
    ]
    address = ", ".join(p for p in address_parts if p) or str(props.get("formatted") or "").strip() or None
    opening_hours = str(props.get("opening_hours") or "").strip() or None

    # Derive normalized semantic tags alongside raw Geoapify dotted categories so local
    # preference matching and hard avoid_tag exclusions (e.g. "museum") never miss dotted IDs.
    semantic_tags: list[str] = list(categories)
    _GEO_CATEGORY_SEMANTICS: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("entertainment.museum", ("museum", "art", "culture")),
        ("entertainment.culture.gallery", ("gallery", "art", "culture")),
        ("entertainment.culture.arts_centre", ("art", "culture", "architecture")),
        ("building.historic", ("architecture", "historic", "history", "landmark")),
        ("heritage", ("history", "heritage", "architecture", "landmark")),
        ("tourism.sights.memorial", ("history", "landmark", "architecture")),
        ("tourism.sights.castle", ("history", "architecture", "landmark")),
        ("tourism.sights.place_of_worship", ("architecture", "history", "landmark")),
        ("tourism.sights", ("landmark", "sightseeing")),
        ("tourism.attraction.viewpoint", ("viewpoint", "photography", "scenic")),
        ("tourism.attraction", ("landmark", "attraction")),
        ("leisure.park", ("park", "nature", "scenic", "photography")),
        ("natural", ("nature", "scenic", "photography")),
        ("catering.restaurant", ("restaurant", "local food", "food")),
        ("catering.cafe", ("cafe", "coffee", "local food")),
        ("commercial.marketplace", ("market", "local food", "neighborhood")),
        ("populated_place", ("neighborhood", "historic")),
    )
    for cat in categories:
        cat_low = cat.strip().casefold()
        for prefix, tokens in _GEO_CATEGORY_SEMANTICS:
            if cat_low == prefix or cat_low.startswith(prefix + "."):
                for tok in tokens:
                    if tok not in semantic_tags:
                        semantic_tags.append(tok)
    catering_meta = props.get("catering")
    if isinstance(catering_meta, dict):
        cuisine = str(catering_meta.get("cuisine") or "").strip()
        if cuisine:
            for part in cuisine.replace(";", ",").split(","):
                clean = part.strip().casefold()
                if clean and clean not in semantic_tags:
                    semantic_tags.append(clean)

    def _str_prop(key: str) -> str | None:
        val = props.get(key)
        return val.strip() if isinstance(val, str) and val.strip() else None

    aliases = tuple(
        v.strip()
        for k, v in props.items()
        if isinstance(k, str) and k.startswith("name:") and isinstance(v, str) and v.strip()
    )

    # Geoapify does not provide reliable ticket prices or visit durations -> keep None
    return PlaceEvidence(
        place_id=f"geoapify:{raw_id}",
        name=name,
        destination=destination,
        category=primary_cat,
        address=address,
        latitude=float(lat) if isinstance(lat, (int, float)) else None,
        longitude=float(lon) if isinstance(lon, (int, float)) else None,
        price_per_person=None,
        duration_min=None,
        opens_hour=None,
        closes_hour=None,
        opening_hours_text=opening_hours,
        is_meal_venue=is_meal,
        tags=tuple(semantic_tags),
        dietary_tags=(),
        local_name=_str_prop("name:local"),
        aliases=aliases,
        city=_str_prop("city"),
        country=_str_prop("country"),
        country_code=_str_prop("country_code"),
        state=_str_prop("state"),
        state_code=_str_prop("state_code"),
        street=_str_prop("street"),
        result_type=_str_prop("result_type"),
        provenance=FactProvenance(
            source=source_kind,
            source_ref=f"geoapify:{raw_id}",
            retrieved_at_iso=retrieved_at_iso,
            verified=True,
        ),
    )
