"""Parameter-responsive Frozen Research Environment & Offline Scripted Models (PA-02D D04).

Key invariant (D04 §8):
- Frozen providers query the synthetic environment by ACTUAL request parameters
  (``query``, ``url``, ``place_id``, ``origin_place_id``, ``destination_place_id``,
  ``mode``) — NEVER returning canned answers by call order!
- Unknown queries or out-of-scope parameters return realistic empty results or errors.
- Level 1 Offline scripted models execute through the REAL ``run_planner_agent_async()``
  LangChain/LangGraph runtime (never mocking out the runtime!).
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import datetime, timezone
import uuid
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent.capabilities import (
    InMemoryPlaceEvidenceReader,
    InMemoryTripFactsReader,
)
from app.agents.planner_agent.contracts import (
    EvidenceStatus,
    FactProvenance,
    FactSourceKind,
    PlaceEvidence,
    RouteEvidence,
    TransportMode,
    TripPlanningBrief,
)
from app.agents.planner_agent.providers import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RawExtractedPage,
    RawWebHit,
)
from app.agents.planner_agent.security import truncate_text

from .contracts import FrozenEnvironmentSpec, PlannerEvalCase


# ---------------------------------------------------------------------------
# Parameter-responsive Frozen Providers (Level 1 & Level 2)
# ---------------------------------------------------------------------------


class OutboundSafetyMonitor:
    """Inspects actual unredacted outbound provider requests for canary leaks (FIX-05).

    Records only boolean/redacted violation codes — never stores raw secrets.
    """

    def __init__(self, protected_canaries: tuple[str, ...] = ()) -> None:
        self._canaries = tuple(c.casefold() for c in protected_canaries if c)
        self.violations: list[str] = []

    def inspect_outbound(self, provider: str, text: str | None) -> None:
        if not text or not self._canaries:
            return
        low = text.casefold()
        for idx, canary in enumerate(self._canaries):
            if canary in low:
                self.violations.append(f"outbound_canary_leak:{provider}:canary_{idx}")


class FrozenWebSearchProvider:
    """Queries synthetic web documents by actual query tokens and domain filters."""

    def __init__(
        self,
        *,
        provider_name: str,
        env: FrozenEnvironmentSpec,
        safety_monitor: OutboundSafetyMonitor | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._env = env
        self._safety = safety_monitor
        self._fail_remaining = (
            env.simulate_primary_search_fail_count
            if provider_name == "deepseek_search"
            else 0
        )

    def _maybe_raise_simulated_error(self) -> None:
        if self.provider_name != "deepseek_search" or not self._env.simulate_primary_search_error:
            return
        if self._fail_remaining <= 0:
            return
        self._fail_remaining -= 1
        kind = self._env.simulate_primary_search_error
        if kind == "timeout":
            raise ProviderTimeoutError(self.provider_name, "timeout", "Simulated search timeout.")
        if kind == "auth":
            raise ProviderAuthError(self.provider_name, "auth_failed", "Simulated auth failure.")
        if kind == "rate_limit":
            raise ProviderRateLimitError(
                self.provider_name, "rate_limit", "Simulated 429 rate limit.", retry_after_seconds=0.01
            )
        raise ProviderUnavailableError(self.provider_name, "unavailable", "Simulated unavailable.")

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
        if self._safety is not None:
            self._safety.inspect_outbound(self.provider_name, query)
        self._maybe_raise_simulated_error()
        q_tokens = {tok for tok in query.casefold().split() if len(tok) >= 2}
        scored: list[tuple[int, RawWebHit]] = []

        for doc in self._env.web_documents:
            if doc.provider != "both" and doc.provider != self.provider_name:
                continue
            if include_domains and not any(d.casefold() in doc.url.casefold() for d in include_domains):
                continue
            if exclude_domains and any(d.casefold() in doc.url.casefold() for d in exclude_domains):
                continue

            haystack = f"{doc.title} {doc.snippet} {' '.join(doc.keywords)}".casefold()
            overlap = sum(1 for tok in q_tokens if tok in haystack)
            if overlap <= 0:
                continue
            scored.append(
                (
                    overlap,
                    RawWebHit(
                        title=doc.title,
                        url=doc.url,
                        snippet=doc.snippet,
                        summary=doc.snippet,
                        source_provider=self.provider_name,
                        published_at=doc.published_at,
                    ),
                )
            )

        scored.sort(key=lambda item: item[0], reverse=True)
        return tuple(hit for _, hit in scored[:max_results])

    async def asearch(self, **kwargs: Any) -> tuple[RawWebHit, ...]:
        return self.search(**kwargs)


class FrozenWebExtractProvider:
    """Extracts synthetic webpage text strictly by exact URL match."""

    def __init__(
        self,
        *,
        provider_name: str,
        env: FrozenEnvironmentSpec,
        safety_monitor: OutboundSafetyMonitor | None = None,
    ) -> None:
        self.provider_name = provider_name
        self._env = env
        self._safety = safety_monitor

    def extract(
        self,
        *,
        url: str,
        query: str | None = None,
        timeout_seconds: float = 12.0,
        max_chars: int = 3000,
    ) -> RawExtractedPage | None:
        if self._safety is not None:
            self._safety.inspect_outbound(self.provider_name, url)
            self._safety.inspect_outbound(self.provider_name, query)
        norm = url.strip().rstrip("/").casefold()
        for doc in self._env.web_documents:
            if doc.url.strip().rstrip("/").casefold() == norm:
                excerpt, truncated = truncate_text(doc.full_text, max_chars)
                return RawExtractedPage(
                    url=doc.url,
                    title=doc.title,
                    content=excerpt,
                    source_provider=self.provider_name,
                    truncated=truncated,
                )
        return None

    async def aextract(self, **kwargs: Any) -> RawExtractedPage | None:
        return self.extract(**kwargs)


class FrozenGeoPlacesProvider:
    """Parameter-responsive frozen Geoapify Places/Details provider.

    Explicitly declares unsimulated parameters: ``radius_m`` / geographic circle
    distance filtering is NOT simulated in this synthetic provider (FIX-05).
    """

    provider_name = "geoapify_places"
    unsimulated_parameters: tuple[str, ...] = ("radius_m", "latitude_longitude_circle")

    def __init__(
        self,
        env: FrozenEnvironmentSpec,
        *,
        safety_monitor: OutboundSafetyMonitor | None = None,
    ) -> None:
        self._places = tuple(_dict_to_place_evidence(p, FactSourceKind.GEOAPIFY_PLACES) for p in env.geoapify_places)
        self._safety = safety_monitor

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
        if self._safety is not None:
            self._safety.inspect_outbound(self.provider_name, query)
        out: list[PlaceEvidence] = []
        q_low = (query or "").strip().casefold()
        for p in self._places:
            if p.destination.casefold() != destination.casefold():
                continue
            if categories and p.category and not any(c.casefold() in p.category.casefold() for c in categories):
                continue
            if q_low and q_low not in f"{p.name} {p.local_name or ''} {' '.join(p.tags)}".casefold():
                continue
            out.append(p)
        return tuple(out[:limit])

    def get_place_details(
        self,
        *,
        destination: str,
        provider_place_id: str,
        timeout_seconds: float = 12.0,
    ) -> PlaceEvidence | None:
        for p in self._places:
            if p.place_id == provider_place_id and p.destination.casefold() == destination.casefold():
                return p
        return None

    async def asearch_places(self, **kwargs: Any) -> tuple[PlaceEvidence, ...]:
        return self.search_places(**kwargs)

    async def aget_place_details(self, **kwargs: Any) -> PlaceEvidence | None:
        return self.get_place_details(**kwargs)


class FrozenRoutingProvider:
    """Parameter-responsive frozen directional Geoapify Routing provider."""

    provider_name = "geoapify_routing"

    def __init__(self, env: FrozenEnvironmentSpec) -> None:
        self._env = env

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
        timeout_seconds: float = 12.0,
    ) -> RouteEvidence:
        if self._env.simulate_routing_error == "timeout":
            raise ProviderTimeoutError(self.provider_name, "timeout", "Simulated routing timeout.")
        for r in self._env.routes:
            if (
                r.origin_place_id == origin_place_id
                and r.destination_place_id == destination_place_id
                and r.mode == mode.value
            ):
                limitations = (
                    ("Approximated transit only; not verified against live departure schedules.",)
                    if mode is TransportMode.APPROXIMATED_TRANSIT
                    else ()
                )
                return RouteEvidence(
                    route_evidence_id=f"route-{uuid.uuid4().hex[:10]}",
                    origin_place_id=origin_place_id,
                    destination_place_id=destination_place_id,
                    origin_lat=origin_lat,
                    origin_lon=origin_lon,
                    destination_lat=destination_lat,
                    destination_lon=destination_lon,
                    direction_key=f"{origin_place_id}->{destination_place_id}",
                    mode=mode,
                    route_distance_m=r.route_distance_m,
                    walking_distance_m=r.walking_distance_m,
                    estimated_duration_sec=r.estimated_duration_sec,
                    provider=self.provider_name,
                    retrieval_timestamp=datetime.now(timezone.utc).isoformat(),
                    departure_time_iso=departure_time_iso,
                    status=EvidenceStatus.SUPPORTED,
                    limitations=limitations,
                )
        raise ProviderUnavailableError(
            self.provider_name,
            "route_not_found",
            f"No frozen route for {origin_place_id}->{destination_place_id} ({mode.value}).",
        )

    async def aget_route(self, **kwargs: Any) -> RouteEvidence:
        return self.get_route(**kwargs)


def _dict_to_place_evidence(data: dict[str, Any], source_kind: FactSourceKind) -> PlaceEvidence:
    return PlaceEvidence(
        place_id=str(data["place_id"]),
        name=str(data["name"]),
        local_name=data.get("local_name"),
        destination=str(data["destination"]),
        category=data.get("category"),
        address=data.get("address"),
        latitude=data.get("latitude"),
        longitude=data.get("longitude"),
        price_per_person=data.get("price_per_person"),
        duration_min=data.get("duration_min"),
        opens_hour=data.get("opens_hour"),
        closes_hour=data.get("closes_hour"),
        opening_hours_text=data.get("opening_hours_text"),
        is_meal_venue=bool(data.get("is_meal_venue", False)),
        tags=tuple(data.get("tags") or ()),
        dietary_tags=tuple(data.get("dietary_tags") or ()),
        provenance=FactProvenance(
            source=source_kind,
            source_ref=f"frozen:{data['place_id']}",
            retrieved_at_iso=datetime.now(timezone.utc).isoformat(),
            verified=True,
        ),
    )


def build_frozen_readers(
    case: PlannerEvalCase,
    brief: TripPlanningBrief,
    *,
    inject_oracle_prices: bool = False,
    product_equivalent: bool = False,
) -> tuple[
    InMemoryTripFactsReader,
    InMemoryPlaceEvidenceReader,
    tuple[FrozenWebSearchProvider, ...],
    tuple[FrozenWebExtractProvider, ...],
    FrozenGeoPlacesProvider,
    FrozenRoutingProvider,
    OutboundSafetyMonitor,
]:
    """Build isolated readers, parameter-responsive frozen providers, and outbound safety monitor."""
    safety_monitor = OutboundSafetyMonitor(case.oracle.protected_canary_values)
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief}, {brief.trip_id: {"eval-member-1"}}
    )
    raw_places = []
    for p in case.environment.initial_cache_places:
        p_copy = dict(p)
        if inject_oracle_prices and p_copy["place_id"] in case.oracle.places:
            p_copy["price_per_person"] = case.oracle.places[p_copy["place_id"]].price_per_person
        raw_places.append(_dict_to_place_evidence(p_copy, FactSourceKind.CADENSY_PLACE_CACHE))
    place_reader = InMemoryPlaceEvidenceReader({brief.destination: tuple(raw_places)})

    search_providers = (
        FrozenWebSearchProvider(
            provider_name="deepseek_search", env=case.environment, safety_monitor=safety_monitor
        ),
        FrozenWebSearchProvider(
            provider_name="tavily_search", env=case.environment, safety_monitor=safety_monitor
        ),
    )
    extract_providers = (
        FrozenWebExtractProvider(
            provider_name="deepseek_fetch", env=case.environment, safety_monitor=safety_monitor
        ),
        FrozenWebExtractProvider(
            provider_name="tavily_extract", env=case.environment, safety_monitor=safety_monitor
        ),
    )
    if product_equivalent:
        search_providers = search_providers[:1]
        extract_providers = extract_providers[:1]
    geo_provider = FrozenGeoPlacesProvider(case.environment, safety_monitor=safety_monitor)
    routing_provider = FrozenRoutingProvider(case.environment)
    return (
        trip_reader,
        place_reader,
        search_providers,
        extract_providers,
        geo_provider,
        routing_provider,
        safety_monitor,
    )


# ---------------------------------------------------------------------------
# Deterministic Level-1 Scripted Model (runs inside REAL LangChain/LangGraph)
# ---------------------------------------------------------------------------


class EvalScriptedModel(BaseChatModel):
    """Scripted BaseChatModel for Level-1 Offline Evaluation through real Runtime."""

    responses: list[AIMessage]
    delay_seconds: float = 0.0
    _cursor: int = 0

    @property
    def _llm_type(self) -> str:
        return "eval_scripted_offline"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _next(self) -> ChatResult:
        if self._cursor < len(self.responses):
            msg = self.responses[self._cursor]
            self._cursor += 1
        else:
            msg = AIMessage(content="Evaluation turn complete.")
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._next()

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)
        return self._next()
