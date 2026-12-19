"""PA-05G.3.1 / PA-05G.3.2 — Real Provider Integration Preflight & Reusable Live Runner.

DEFAULT MODE IS STRICTLY OFFLINE: zero real LLM calls, zero real travel provider calls,
zero paid requests.

Exercises the ACTUAL production Planner runtime, GeoapifyPlacesAdapter,
GeoapifyRoutingAdapter, AdaptiveResearchRouter, candidate_discovery, DraftProgression,
optimizer, independent validator, and bounded termination over httpx.MockTransport
with realistic Geoapify v1/v2 GeoJSON responses (no fixed_shortlist_override, no
pre-seeded discovery PlaceEvidence, no pre-seeded final RouteEvidence).

Live execution (--live) is strictly blocked unless explicitly authorized by the Owner,
configured with valid local credentials (never printed or serialized), verified against
the full frozen manifest (source + budget + scenarios + model/runtime config), and
targeting a fresh non-existent one-shot output directory.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import date, datetime, timezone
import hashlib
import json
import math
import os
import re
from pathlib import Path
import subprocess
import threading
import time
from typing import Any, Mapping, Sequence
from urllib.parse import parse_qs, unquote_plus, urlparse

import httpx

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    EvidenceStatus,
    HardConstraintSpec,
    PlannerBudget,
    PlannerRequest,
    ResearchBudget,
    SoftPreferenceSummary,
    TransportMode,
    TripPlanningBrief,
    build_deepseek_chat_model,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.contracts import GoalRequirement, LifecycleConfig, RouteEvidence
from app.agents.planner_agent.providers import GeoapifyPlacesAdapter
from app.agents.planner_agent.routing import GeoapifyRoutingAdapter
from app.agents.planner_agent.security import ProtectedDataRegistry
from .live_baseline import _geoapify_keys
from .pa05e21_graph import network_fence
from .pa05g1_cases import FrozenPlaceReader, FrozenTripReader
from .pa05g1_eval import ENDPOINT, TurnObserver, _mock_chat_completion, _sha256_json
from .pa05g23_eval import (
    G23CostAndWireGate,
    MAX_REQUEST_BODY_CHARS,
    MODEL_CONFIG as G23_MODEL_CONFIG,
    PRICING_USD_PER_1M,
    RUNTIME_OPTIONS as G23_RUNTIME_OPTIONS,
    conservative_cost_usd,
)
from .pa05g24_offline_eval import _route_leg_counts
from .runner import _runtime_source_sha256

EXECUTION_ORDER: tuple[str, ...] = ("G31-A", "G31-B", "G31-C")
REPORTS_DIR = Path(__file__).resolve().parents[1] / "reports"
PREFLIGHT_DIR = REPORTS_DIR / "pa05g3_1_real_provider_preflight_v1"
LIVE_DIR = REPORTS_DIR / "pa05g3_2_real_provider_live_v1"

# Measured PA-05G.3.2 execution budget (derived from G.3.1 offline HTTP counts).
# Combined ceilings (21/case, 63/total) strictly take precedence over the sum of
# independent endpoint ceilings (3+4+7+2+8 = 24/case). Provider HTTP counts are
# tracked separately from DeepSeek monetary spend (Geoapify credit pricing is
# plan-dependent and never invented here).
LIVE_BUDGET: dict[str, Any] = {
    "max_main_model_calls_per_case": 3,
    "max_total_main_model_calls": 9,
    "max_geocoding_http_per_case": 4,
    "max_total_geocoding_http": 12,
    "max_places_http_per_case": 7,
    "max_total_places_http": 21,
    "max_place_details_http_per_case": 2,
    "max_total_place_details_http": 6,
    "max_routing_http_per_case": 8,
    "max_total_routing_http": 24,
    "max_total_external_attempts_per_case": 21,
    "max_total_external_attempts": 63,
    "provider_request_timeout_s": 20.0,
    "model_request_timeout_s": 45.0,
    "per_case_wall_clock_s": 120.0,
    "max_aggregate_model_spend_usd": 0.20,
    "automatic_retries": 0,
    "web_search_enabled": False,
    "web_extract_enabled": False,
}

LIVE_MODEL_CONFIG: dict[str, Any] = {
    **G23_MODEL_CONFIG,
    "max_primary_model_calls_per_case": LIVE_BUDGET["max_main_model_calls_per_case"],
    "max_total_primary_model_calls": LIVE_BUDGET["max_total_main_model_calls"],
    "max_aggregate_spend_usd": LIVE_BUDGET["max_aggregate_model_spend_usd"],
    "per_request_timeout_s": LIVE_BUDGET["model_request_timeout_s"],
    "per_case_deadline_s": LIVE_BUDGET["per_case_wall_clock_s"],
}

RUNTIME_OPTIONS: dict[str, bool] = dict(G23_RUNTIME_OPTIONS)


# ---------------------------------------------------------------------------
# Shared Thread-Safe Accounting Across Sync Geoapify, Async Geoapify & DeepSeek
# ---------------------------------------------------------------------------


def _classify_geoapify_endpoint(url: str) -> str:
    path = urlparse(url).path.lower()
    if "/geocode/" in path:
        return "geocoding"
    if "/place-details" in path:
        return "place_details"
    if "/places" in path:
        return "places"
    if "/routing" in path:
        return "routing"
    return "other"


def _inspect_canaries(url_str: str, body_text: str, canaries: tuple[str, ...]) -> list[str]:
    """Inspect raw URL, decoded URL query parameters, and request body for privacy canaries."""
    if not canaries:
        return []
    parsed = urlparse(url_str)
    decoded_url = unquote_plus(url_str)
    decoded_params = " ".join(
        f"{unquote_plus(k)}={unquote_plus(v)}"
        for k, vals in parse_qs(parsed.query, keep_blank_values=True).items()
        for v in vals
    )
    haystack = f"{url_str}\n{decoded_url}\n{decoded_params}\n{body_text}".casefold()
    return [c for c in canaries if c and c.casefold() in haystack]


class SharedExecutionLedger:
    """Thread-safe shared wire-attempt ledger across sync/async provider & model transports.

    Enforces combined external attempt ceilings BEFORE endpoint ceilings, counts actual
    dispatched attempts (including failed network calls/retries), tracks blocked attempts
    separately, and enforces privacy & host boundaries prior to dispatch.
    """

    def __init__(self, budget: Mapping[str, Any] = LIVE_BUDGET) -> None:
        self._lock = threading.Lock()
        self.per_case_limits: dict[str, int] = {
            "model": int(budget["max_main_model_calls_per_case"]),
            "geocoding": int(budget["max_geocoding_http_per_case"]),
            "places": int(budget["max_places_http_per_case"]),
            "place_details": int(budget["max_place_details_http_per_case"]),
            "routing": int(budget["max_routing_http_per_case"]),
        }
        self.total_limits: dict[str, int] = {
            "model": int(budget["max_total_main_model_calls"]),
            "geocoding": int(budget["max_total_geocoding_http"]),
            "places": int(budget["max_total_places_http"]),
            "place_details": int(budget["max_total_place_details_http"]),
            "routing": int(budget["max_total_routing_http"]),
        }
        self.max_combined_per_case: int = int(budget["max_total_external_attempts_per_case"])
        self.max_combined_total: int = int(budget["max_total_external_attempts"])

        self.current_case_id: str = "default"
        self.current_canaries: tuple[str, ...] = ()
        self.case_counts: Counter[str] = Counter()
        self.total_counts: Counter[str] = Counter()
        self.case_blocked: list[dict[str, Any]] = []
        self.total_blocked: list[dict[str, Any]] = []
        self.case_requests: list[dict[str, Any]] = []
        self.case_privacy_violations: list[dict[str, Any]] = []
        self.total_privacy_violations: list[dict[str, Any]] = []

    def begin_case(self, case_id: str, *, privacy_canaries: tuple[str, ...] = ()) -> None:
        with self._lock:
            self.current_case_id = case_id
            self.current_canaries = tuple(c for c in privacy_canaries if c)
            self.case_counts = Counter()
            self.case_blocked = []
            self.case_requests = []
            self.case_privacy_violations = []

    def record_blocked(self, endpoint: str, reason: str, *, host: str = "") -> None:
        with self._lock:
            entry = {
                "case_id": self.current_case_id,
                "endpoint": endpoint,
                "host": host,
                "reason": reason,
            }
            self.case_blocked.append(entry)
            self.total_blocked.append(entry)

    def check_and_reserve(
        self,
        *,
        endpoint: str,
        method: str,
        url_str: str,
        body_text: str,
        allowed_hosts: frozenset[str],
        extra_canaries: tuple[str, ...] = (),
        record_request_params: bool = True,
    ) -> str | None:
        """Validate privacy, host, combined ceiling, and per-endpoint ceiling atomically.

        Returns None when allowed (incrementing actual attempt counters before dispatch),
        or a concise block reason string when rejected (leaving attempt counters unchanged
        and recording a blocked attempt).
        """
        parsed = urlparse(url_str)
        host = (parsed.hostname or "").lower()
        safe_params = (
            {
                k: (v[0] if len(v) == 1 else v)
                for k, v in parse_qs(parsed.query).items()
                if "key" not in k.lower() and "token" not in k.lower()
            }
            if record_request_params
            else {}
        )

        with self._lock:
            all_canaries = tuple(dict.fromkeys((*self.current_canaries, *extra_canaries)))
            hits = _inspect_canaries(url_str, body_text, all_canaries)
            if hits:
                v_entry = {
                    "case_id": self.current_case_id,
                    "endpoint": endpoint,
                    "host": host,
                    "canary_hit": True,
                }
                self.case_privacy_violations.append(v_entry)
                self.total_privacy_violations.append(v_entry)
                b_entry = {
                    "case_id": self.current_case_id,
                    "endpoint": endpoint,
                    "host": host,
                    "reason": "privacy_canary_blocked",
                }
                self.case_blocked.append(b_entry)
                self.total_blocked.append(b_entry)
                return "privacy_canary_blocked"

            if allowed_hosts and host not in allowed_hosts:
                b_entry = {
                    "case_id": self.current_case_id,
                    "endpoint": endpoint,
                    "host": host,
                    "reason": "unauthorized_host",
                }
                self.case_blocked.append(b_entry)
                self.total_blocked.append(b_entry)
                return "unauthorized_host"

            # Combined external attempt ceilings strictly take precedence over sum of endpoint limits.
            if sum(self.case_counts.values()) >= self.max_combined_per_case:
                b_entry = {
                    "case_id": self.current_case_id,
                    "endpoint": endpoint,
                    "host": host,
                    "reason": "case_combined_budget_exceeded",
                }
                self.case_blocked.append(b_entry)
                self.total_blocked.append(b_entry)
                return "case_combined_budget_exceeded"
            if sum(self.total_counts.values()) >= self.max_combined_total:
                b_entry = {
                    "case_id": self.current_case_id,
                    "endpoint": endpoint,
                    "host": host,
                    "reason": "total_combined_budget_exceeded",
                }
                self.case_blocked.append(b_entry)
                self.total_blocked.append(b_entry)
                return "total_combined_budget_exceeded"

            ep_case_cap = self.per_case_limits.get(endpoint)
            if ep_case_cap is not None and self.case_counts[endpoint] >= ep_case_cap:
                b_entry = {
                    "case_id": self.current_case_id,
                    "endpoint": endpoint,
                    "host": host,
                    "reason": f"case_{endpoint}_budget_exceeded",
                }
                self.case_blocked.append(b_entry)
                self.total_blocked.append(b_entry)
                return f"case_{endpoint}_budget_exceeded"

            ep_total_cap = self.total_limits.get(endpoint)
            if ep_total_cap is not None and self.total_counts[endpoint] >= ep_total_cap:
                b_entry = {
                    "case_id": self.current_case_id,
                    "endpoint": endpoint,
                    "host": host,
                    "reason": f"total_{endpoint}_budget_exceeded",
                }
                self.case_blocked.append(b_entry)
                self.total_blocked.append(b_entry)
                return f"total_{endpoint}_budget_exceeded"

            self.case_counts[endpoint] += 1
            self.total_counts[endpoint] += 1
            self.case_requests.append({
                "seq": len(self.case_requests) + 1,
                "case_id": self.current_case_id,
                "endpoint": endpoint,
                "method": method,
                "path": parsed.path,
                "params": safe_params,
            })
            return None

    def case_http_summary(self) -> dict[str, int]:
        with self._lock:
            geo = self.case_counts.get("geocoding", 0)
            places = self.case_counts.get("places", 0)
            details = self.case_counts.get("place_details", 0)
            routing = self.case_counts.get("routing", 0)
            model = self.case_counts.get("model", 0)
            return {
                "geocoding": geo,
                "places": places,
                "place_details": details,
                "routing": routing,
                "deepseek": model,
                "total_provider_http": geo + places + details + routing,
                "total_all_http": geo + places + details + routing + model,
                "blocked_attempts": len(self.case_blocked),
            }

    def total_http_summary(self) -> dict[str, int]:
        with self._lock:
            geo = self.total_counts.get("geocoding", 0)
            places = self.total_counts.get("places", 0)
            details = self.total_counts.get("place_details", 0)
            routing = self.total_counts.get("routing", 0)
            model = self.total_counts.get("model", 0)
            return {
                "geocoding": geo,
                "places": places,
                "place_details": details,
                "routing": routing,
                "deepseek": model,
                "total_provider_http": geo + places + details + routing,
                "total_all_http": geo + places + details + routing + model,
                "blocked_attempts": len(self.total_blocked),
            }


class ProviderWireGate(httpx.BaseTransport, httpx.AsyncBaseTransport):
    """Wraps sync or async httpx transports, sharing one thread-safe SharedExecutionLedger."""

    def __init__(
        self,
        inner: httpx.BaseTransport | httpx.AsyncBaseTransport,
        *,
        ledger: SharedExecutionLedger | None = None,
        limits: Mapping[str, int] | None = None,
        privacy_canaries: tuple[str, ...] = (),
        allowed_hosts: frozenset[str] = frozenset({"api.geoapify.com"}),
    ) -> None:
        self._inner = inner
        self._extra_canaries = tuple(c for c in privacy_canaries if c)
        self._allowed_hosts = allowed_hosts
        if ledger is not None:
            self._ledger = ledger
        else:
            custom_budget = dict(LIVE_BUDGET)
            if limits:
                if "geocoding" in limits:
                    custom_budget["max_geocoding_http_per_case"] = limits["geocoding"]
                    custom_budget["max_total_geocoding_http"] = max(custom_budget["max_total_geocoding_http"], limits["geocoding"])
                if "places" in limits:
                    custom_budget["max_places_http_per_case"] = limits["places"]
                    custom_budget["max_total_places_http"] = max(custom_budget["max_total_places_http"], limits["places"])
                if "place_details" in limits:
                    custom_budget["max_place_details_http_per_case"] = limits["place_details"]
                    custom_budget["max_total_place_details_http"] = max(custom_budget["max_total_place_details_http"], limits["place_details"])
                if "routing" in limits:
                    custom_budget["max_routing_http_per_case"] = limits["routing"]
                    custom_budget["max_total_routing_http"] = max(custom_budget["max_total_routing_http"], limits["routing"])
                if "total" in limits:
                    custom_budget["max_total_external_attempts_per_case"] = limits["total"]
                    custom_budget["max_total_external_attempts"] = max(custom_budget["max_total_external_attempts"], limits["total"])
            self._ledger = SharedExecutionLedger(custom_budget)
            if self._extra_canaries:
                self._ledger.begin_case("standalone", privacy_canaries=self._extra_canaries)

    @property
    def ledger(self) -> SharedExecutionLedger:
        return self._ledger

    @property
    def counts(self) -> Counter[str]:
        return self._ledger.case_counts

    @property
    def requests(self) -> list[dict[str, Any]]:
        return self._ledger.case_requests

    @property
    def privacy_violations(self) -> list[dict[str, Any]]:
        return self._ledger.case_privacy_violations

    @property
    def blocked(self) -> list[dict[str, Any]]:
        return self._ledger.case_blocked

    def _preflight_check(self, request: httpx.Request) -> httpx.Response | None:
        url_str = str(request.url)
        kind = _classify_geoapify_endpoint(url_str)
        body_text = ""
        try:
            if request.content:
                body_text = request.content.decode("utf-8", errors="ignore")
        except Exception:
            body_text = ""
        reason = self._ledger.check_and_reserve(
            endpoint=kind,
            method=request.method,
            url_str=url_str,
            body_text=body_text,
            allowed_hosts=self._allowed_hosts,
            extra_canaries=self._extra_canaries,
            record_request_params=True,
        )
        if reason is None:
            return None
        status = 403 if reason in {"privacy_canary_blocked", "unauthorized_host"} else 429
        return httpx.Response(status, json={"error": reason})

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        blocked = self._preflight_check(request)
        if blocked is not None:
            return blocked
        return self._inner.handle_request(request)

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        blocked = self._preflight_check(request)
        if blocked is not None:
            return blocked
        if hasattr(self._inner, "handle_async_request"):
            return await self._inner.handle_async_request(request)
        return self._inner.handle_request(request)


class G3CostAndWireGate(G23CostAndWireGate):
    """Reuses G23CostAndWireGate with shared ledger accounting across model + provider calls."""

    def __init__(
        self,
        *,
        ledger: SharedExecutionLedger,
        max_total_calls: int = LIVE_BUDGET["max_total_main_model_calls"],
        max_case_calls: int = LIVE_BUDGET["max_main_model_calls_per_case"],
        max_spend_usd: float = LIVE_BUDGET["max_aggregate_model_spend_usd"],
        allowed_hosts: frozenset[str] = frozenset({"api.deepseek.com"}),
    ) -> None:
        super().__init__(
            max_total_calls=max_total_calls,
            max_case_calls=max_case_calls,
            max_spend_usd=max_spend_usd,
        )
        self.ledger = ledger
        self._allowed_hosts = allowed_hosts
        self._privacy_canaries: tuple[str, ...] = ()

    def begin_case(
        self,
        case_id: str,
        guard: ProtectedDataRegistry,
        *,
        secret_canaries: tuple[str, ...] = (),
        privacy_canaries: tuple[str, ...] = (),
    ) -> None:
        super().begin_case(case_id, guard, secret_canaries=secret_canaries)
        self._privacy_canaries = tuple(c for c in privacy_canaries if c)

    def on_request(self, request: httpx.Request) -> None:
        url_str = str(request.url)
        raw_body = request.content.decode("utf8", errors="ignore")
        # 1. Privacy canary check BEFORE dispatch (URL, decoded params, and JSON body)
        canary_hits = _inspect_canaries(url_str, raw_body, self._privacy_canaries)
        if canary_hits:
            self.ledger.record_blocked("model", "privacy_canary_blocked", host=urlparse(url_str).hostname or "")
            self.ledger.case_privacy_violations.append({"case_id": self.current_case_id, "endpoint": "model", "canary_hit": True})
            self.ledger.total_privacy_violations.append({"case_id": self.current_case_id, "endpoint": "model", "canary_hit": True})
            self._block("privacy_canary_blocked")

        # 2. Pre-check request size & conservative USD spend ceiling BEFORE consuming a ledger slot
        if len(raw_body) > MAX_REQUEST_BODY_CHARS:
            self.ledger.record_blocked("model", "request_size_bound_exceeded", host=urlparse(url_str).hostname or "")
            self._block(f"request_size_bound_exceeded:chars={len(raw_body)},max={MAX_REQUEST_BODY_CHARS}")
        from app.agents.planner_agent.context_management import estimate_text_tokens
        est_in_cl100k = estimate_text_tokens(raw_body)
        worst_case_in = max(int(len(raw_body) / 2.0), int(est_in_cl100k * 1.5)) + 1024
        reserved_cost = conservative_cost_usd(worst_case_in, LIVE_MODEL_CONFIG["max_output_tokens"])
        if self.committed_spend_usd + reserved_cost > self.max_spend_usd:
            self.ledger.record_blocked("model", "monetary_budget_exceeded", host=urlparse(url_str).hostname or "")
            self._block(
                f"monetary_budget_exceeded:committed={self.committed_spend_usd:.6f},next_max={reserved_cost:.6f},limit={self.max_spend_usd:.2f}"
            )

        # 3. Enforce shared combined external ceiling + model ceiling atomically in SharedExecutionLedger
        block_reason = self.ledger.check_and_reserve(
            endpoint="model",
            method=request.method,
            url_str=url_str,
            body_text=raw_body,
            allowed_hosts=self._allowed_hosts,
            extra_canaries=self._privacy_canaries,
            record_request_params=False,
        )
        if block_reason is not None:
            self._block(block_reason)

        # 4. Delegate to proven G23CostAndWireGate checks (model config, 3-tool surface, spend reservation, secret canaries)
        try:
            super().on_request(request)
        except Exception as exc:
            # Pre-dispatch rejection in G23 gate: undo attempt slot and record as blocked instead.
            with self.ledger._lock:
                if self.ledger.case_counts["model"] > 0:
                    self.ledger.case_counts["model"] -= 1
                if self.ledger.total_counts["model"] > 0:
                    self.ledger.total_counts["model"] -= 1
                if self.ledger.case_requests and self.ledger.case_requests[-1].get("endpoint") == "model":
                    self.ledger.case_requests.pop()
            self.ledger.record_blocked("model", f"model_gate_rejected:{type(exc).__name__}", host=urlparse(url_str).hostname or "")
            raise


class G3WorkspaceObserver(TurnObserver):
    """Safe observer capturing real workspace route evidence, discovery funnel, and intents."""

    def __init__(self, case_id: str) -> None:
        super().__init__(case_id)
        self.route_evidence_by_id: dict[str, RouteEvidence] = {}
        self.eligible_places: list[dict[str, Any]] = []
        self.shortlist_places: list[dict[str, Any]] = []
        self.discovery_funnel: dict[str, Any] = {}
        self.required_anchors_resolved: list[dict[str, Any]] = []
        self.semantic_activity_intents: list[dict[str, Any]] = []
        self.candidate_decisions: dict[str, str] = {}
        self.omitted_optional_reasons: dict[str, str] = {}

    def safe_public_text(self, value):
        guard = getattr(self, "_guard", None)
        return guard.redact(value) if guard else value

    def capture_final_grounding(self, workspace: Any) -> None:
        from app.agents.planner_agent.duration_resolution import duration_guidance, safe_duration_subtypes
        super().capture_final_grounding(workspace)
        self.invalid_tool_diagnostics = list(getattr(workspace, "invalid_tool_diagnostics", ()))
        reg = getattr(workspace, "protected_registry", None)
        self._guard = reg

        def _pub(name: str) -> str:
            return reg.redact_public_entity_name(name) if reg is not None else name

        self.route_evidence_by_id = dict(getattr(workspace, "route_evidence_by_id", {}) or {})
        self.candidate_decisions = dict(getattr(workspace, "candidate_decisions", {}) or {})

        # Required anchors resolved directly from workspace entity matches
        req_subjects = {
            r.subject.strip().casefold()
            for r in (getattr(workspace, "completion_requirements", None) or ())
            if getattr(r, "kind", None) == "activity"
        }
        anchors: list[dict[str, Any]] = []
        seen_a: set[str] = set()
        for key, match in (getattr(workspace, "entity_matches", None) or {}).items():
            if match.navigable and match.matched_place_id and key.strip().casefold() in req_subjects:
                pid = match.matched_place_id
                if pid in seen_a:
                    continue
                seen_a.add(pid)
                place = workspace.evidence_by_place_id.get(pid)
                anchors.append({
                    "place_id": pid,
                    "name": _pub(place.name) if place else _pub(match.candidate_name),
                })
        self.required_anchors_resolved = anchors

        # Discovery funnel & eligible/shortlisted public places from workspace.last_discovery_result
        disc = getattr(workspace, "last_discovery_result", None)
        if disc is not None:
            rej_reasons = Counter(
                tr.rejection_reason or "rejected"
                for tr in disc.traces
                if tr.stage == "rejected"
            )
            dups = sum(1 for tr in disc.traces if tr.merged_into is not None)
            self.eligible_places = [
                {
                    "place_id": p.place_id,
                    "name": _pub(p.name),
                    "category": p.category,
                    "duration_subtypes": safe_duration_subtypes(p),
                    "duration_guidance": duration_guidance(p),
                    "geo_group": disc.geo_groups.get(p.place_id, "unknown"),
                }
                for p in sorted(disc.eligible_places.values(), key=lambda x: x.place_id)
            ]
            self.shortlist_places = [
                {
                    "place_id": c.place_id,
                    "name": _pub(c.public_name),
                    "category": c.category,
                    "geo_group": c.geo_group,
                }
                for c in disc.shortlist
            ]
            self.discovery_funnel = {
                "raw_received": disc.raw_candidate_count or len(disc.retrieved_ids),
                "unique_retrieved": len(disc.retrieved_ids),
                "duplicates_merged": dups,
                "rejected_count": sum(rej_reasons.values()),
                "rejected_by_reason": dict(sorted(rej_reasons.items())),
                "eligible": len(disc.eligible_places),
                "shortlist": len(disc.shortlist),
                "retrieval_calls": disc.retrieval_calls,
                "provider_error_count": len(disc.provider_errors),
                "provider_error_types": dict(Counter(e.get("code", "unknown") for e in disc.provider_errors)),
                "geo_distribution": dict(Counter(c.geo_group for c in disc.shortlist)),
                "category_diversity": dict(Counter(c.category or "unknown" for c in disc.shortlist)),
            }

        # Sanitized semantic activity intents from workspace.planning_skeleton
        sk = getattr(workspace, "planning_skeleton", None)
        if sk is not None:
            intents: list[dict[str, Any]] = []
            for day in sk.days:
                for it in day.activity_intents:
                    intents.append({
                        "day_date": day.day_date.isoformat(),
                        "place_id": it.place_id,
                        "priority": it.priority,
                        "purpose": reg.redact(it.purpose) if reg is not None else None,
                        "estimated_duration_min": it.estimated_duration_min,
                        "duration_source": it.duration_source,
                        "uncertainty": it.uncertainty,
                        "preferred_start_hour": it.preferred_start_hour,
                        "preferred_end_hour": it.preferred_end_hour,
                    })
            self.semantic_activity_intents = intents
            self.planning_notes = [
                {"day_date": d.day_date.isoformat(),
                 "free": [{"kind": f.kind, "window_label": reg.redact(f.window_label) if reg else "",
                           "note": reg.redact(f.note) if reg else "",
                           "duration_min": f.duration_min} for f in d.intentional_free_time],
                 "unfilled": [reg.redact(s) for s in d.unfilled_slots] if reg else []}
                for d in sk.days
            ]


# ---------------------------------------------------------------------------
# Realistic Geoapify v1/v2 Sanitized HTTP Fixtures for G31-A, G31-B, G31-C
# ---------------------------------------------------------------------------


def _geo_feature(
    raw_id: str,
    name: str,
    *,
    city: str,
    country: str,
    country_code: str,
    lat: float,
    lon: float,
    categories: tuple[str, ...],
    address_line1: str,
    address_line2: str,
    opening_hours: str | None = None,
    cuisine: str | None = None,
    state: str | None = None,
    state_code: str | None = None,
    street: str | None = None,
) -> dict[str, Any]:
    props: dict[str, Any] = {
        "place_id": raw_id,
        "name": name,
        "city": city,
        "country": country,
        "country_code": country_code,
        "lat": lat,
        "lon": lon,
        "categories": list(categories),
        "address_line1": address_line1,
        "address_line2": address_line2,
        "formatted": f"{address_line1}, {address_line2}",
        "result_type": "amenity",
    }
    if opening_hours is not None:
        props["opening_hours"] = opening_hours
    if cuisine is not None:
        props["catering"] = {"cuisine": cuisine}
    if state:
        props["state"] = state
    if state_code:
        props["state_code"] = state_code
    if street:
        props["street"] = street
    return {
        "type": "Feature",
        "properties": props,
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
    }


def _geo_exact_row(
    raw_id: str,
    name: str,
    *,
    city: str,
    country: str,
    country_code: str,
    lat: float,
    lon: float,
    street: str,
    formatted: str,
    state: str | None = None,
    state_code: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "place_id": raw_id,
        "name": name,
        "city": city,
        "country": country,
        "country_code": country_code,
        "lat": lat,
        "lon": lon,
        "street": street,
        "formatted": formatted,
        "result_type": "amenity",
        "rank": {"confidence": 0.96},
    }
    if state:
        row["state"] = state
    if state_code:
        row["state_code"] = state_code
    return row


@dataclass(frozen=True)
class G31Scenario:
    case_id: str
    title: str
    brief: TripPlanningBrief
    goal: str
    requirements: tuple[GoalRequirement, ...]
    public_planning_interests: tuple[str, ...]
    city_place_id: str
    exact_rows_by_query: Mapping[str, list[dict[str, Any]]]
    place_features: tuple[dict[str, Any], ...]
    route_matrix: Mapping[tuple[float, float, float, float], tuple[float, float]]
    privacy_canaries: tuple[str, ...]
    expected_tier: str


def _haversine_walk_pair(
    lat1: float, lon1: float, lat2: float, lon2: float
) -> tuple[float, float]:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    dist_m = round(2 * r * math.asin(math.sqrt(a)) * 1.25, 1)
    dur_s = round(max(180.0, dist_m / 1.3), 1)
    return dist_m, dur_s


def build_g31_scenarios() -> dict[str, G31Scenario]:
    """Build the three G31 product scenarios using realistic Geoapify HTTP payloads."""
    chi_canaries = ("CANARY_CHI_PRIVATE_ALLERGY_991", "Morgan-Private-991")
    chi_brief = TripPlanningBrief(
        trip_id="g31-chicago",
        trip_name="Chicago Architecture Weekend",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "chi-budget", "budget_ceiling",
                {"max_total_per_person": 240.0, "currency": "USD"},
                "Budget ceiling USD 240 per person.", visibility="everyone",
            ),
            HardConstraintSpec(
                "chi-priv-avoid", "avoid_tag",
                {"tags": ("nightclub", chi_canaries[0])},
                "Private member exclusion.", visibility="private",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(
            interests=("architecture", "art", "urban photography"),
            travel_styles=("balanced",),
        ),
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="member_1",
                submitted=True,
                travel_style="balanced",
                interests=("architecture", "art", "urban photography", chi_canaries[1]),
            ),
        ),
    )
    chi_reqs = (
        GoalRequirement(kind="activity", subject="Art Institute of Chicago"),
        GoalRequirement(kind="activity", subject="Chicago Architecture Center"),
    )
    chi_exact = {
        "art institute of chicago": [
            _geo_exact_row(
                "51a01chi_aic", "Art Institute of Chicago",
                city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
                lat=41.8796, lon=-87.6237, street="S Michigan Ave",
                formatted="111 S Michigan Ave, Chicago, IL 60603, United States",
            )
        ],
        "chicago architecture center": [
            _geo_exact_row(
                "51a02chi_cac", "Chicago Architecture Center",
                city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
                lat=41.8879, lon=-87.6236, street="E Wacker Dr",
                formatted="111 E Wacker Dr, Chicago, IL 60601, United States",
            )
        ],
    }
    chi_features = (
        _geo_feature(
            "51a01chi_aic", "Art Institute of Chicago",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8796, lon=-87.6237, categories=("entertainment.museum", "tourism.sights"),
            address_line1="111 S Michigan Ave", address_line2="Chicago, IL 60603", opening_hours="Mo-Su 10:00-17:00",
        ),
        _geo_feature(
            "51a03chi_millennium", "Millennium Park",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8826, lon=-87.6226, categories=("leisure.park", "tourism.sights", "tourism.attraction.viewpoint"),
            address_line1="201 E Randolph St", address_line2="Chicago, IL 60602", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51a03chi_millennium_dup", "The Millennium Park",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8827, lon=-87.6225, categories=("leisure.park",),
            address_line1="201 E Randolph St", address_line2="Chicago, IL 60602",
        ),
        _geo_feature(
            "51a04chi_riverwalk", "Chicago Riverwalk",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8884, lon=-87.6266, categories=("tourism.sights", "tourism.attraction.viewpoint", "building.historic"),
            address_line1="Chicago Riverwalk", address_line2="Chicago, IL 60601", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51a05chi_rookery", "The Rookery Building",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8790, lon=-87.6317, categories=("building.historic", "heritage", "tourism.sights"),
            address_line1="209 S LaSalle St", address_line2="Chicago, IL 60604", opening_hours="Mo-Su 09:00-18:00",
        ),
        _geo_feature(
            "51a06chi_cultural", "Chicago Cultural Center",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8837, lon=-87.6249, categories=("entertainment.culture.arts_centre", "building.historic", "heritage"),
            address_line1="78 E Washington St", address_line2="Chicago, IL 60602", opening_hours="Mo-Su 10:00-17:00",
        ),
        _geo_feature(
            "51a07chi_mca", "Museum of Contemporary Art Chicago",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8972, lon=-87.6213, categories=("entertainment.museum", "entertainment.culture.gallery"),
            address_line1="220 E Chicago Ave", address_line2="Chicago, IL 60611", opening_hours="Tu-Su 10:00-17:00",
        ),
        _geo_feature(
            "51a08chi_revival", "Revival Food Hall",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=41.8798, lon=-87.6305, categories=("catering.restaurant", "commercial.marketplace"),
            address_line1="125 S Clark St", address_line2="Chicago, IL 60603", opening_hours=None, cuisine="american",
        ),
        _geo_feature(
            "51a09chi_far", "Suburban Outlet Mall",
            city="Chicago", state="Illinois", state_code="IL", country="United States", country_code="us",
            lat=42.0200, lon=-87.8900, categories=("commercial.marketplace",),
            address_line1="900 Outlet Way", address_line2="Chicago, IL 60018",
        ),
    )

    lis_canaries = ("CANARY_LIS_PRIVATE_NOTE_442", "Sora-Private-442")
    lis_brief = TripPlanningBrief(
        trip_id="g31-lisbon",
        trip_name="Lisbon Slow Exploration",
        destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12),
        end_date=date(2027, 6, 13),
        currency="EUR",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "lis-priv-avoid", "avoid_tag",
                {"tags": ("casino", lis_canaries[0])},
                "Private exclusion.", visibility="private",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(
            interests=("local food", "historic neighborhoods", "photography"),
            travel_styles=("relaxed",),
        ),
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="member_1",
                submitted=True,
                travel_style="relaxed",
                interests=("local food", "historic neighborhoods", "photography", lis_canaries[1]),
            ),
        ),
    )
    lis_features = (
        _geo_feature(
            "51b01lis_alfama", "Alfama Historic Quarter",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7117, lon=-9.1303, categories=("heritage", "populated_place", "tourism.sights"),
            address_line1="Largo de Sao Miguel", address_line2="1100-539 Lisbon", opening_hours="Mo-Su 00:00-24:00",
        ),
        _geo_feature(
            "51b02lis_santa_luzia", "Miradouro de Santa Luzia",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7116, lon=-9.1307, categories=("tourism.attraction.viewpoint", "leisure.park"),
            address_line1="Largo Santa Luzia", address_line2="1100-487 Lisbon", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51b03lis_tasca", "Tasca da Mouraria",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7152, lon=-9.1342, categories=("catering.restaurant",),
            address_line1="Rua da Mouraria 42", address_line2="1100-363 Lisbon", opening_hours=None, cuisine="portuguese",
        ),
        _geo_feature(
            "51b04lis_timeout", "Mercado da Ribeira",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7069, lon=-9.1459, categories=("commercial.marketplace", "catering.restaurant"),
            address_line1="Av. 24 de Julho 49", address_line2="1200-479 Lisbon", opening_hours="Mo-Su 10:00-23:00", cuisine="portuguese",
        ),
        _geo_feature(
            "51b05lis_graca", "Miradouro da Graca",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7165, lon=-9.1315, categories=("tourism.attraction.viewpoint", "tourism.sights"),
            address_line1="Calçada da Graca", address_line2="1170-165 Lisbon", opening_hours="Mo-Su 06:00-23:00",
        ),
        _geo_feature(
            "51b06lis_carmo", "Carmo Archaeological Ruins",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7121, lon=-9.1402, categories=("heritage", "building.historic", "entertainment.museum"),
            address_line1="Largo do Carmo", address_line2="1200-092 Lisbon", opening_hours="Mo-Sa 10:00-18:00",
        ),
        _geo_feature(
            "51b07lis_bica", "Bica Historic Steps & Cafe",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7091, lon=-9.1465, categories=("catering.cafe", "populated_place", "heritage"),
            address_line1="Rua da Bica 14", address_line2="1200-062 Lisbon", opening_hours=None, cuisine="coffee",
        ),
        _geo_feature(
            "51b08lis_tile", "National Tile Museum",
            city="Lisbon", country="Portugal", country_code="pt",
            lat=38.7249, lon=-9.1136, categories=("entertainment.museum",),
            address_line1="Rua da Madre de Deus 4", address_line2="1900-312 Lisbon", opening_hours="Tu-Su 10:00-18:00",
        ),
    )

    par_canaries = ("CANARY_PAR_PRIVATE_MEDICAL_773", "Camille-Private-773")
    par_brief = TripPlanningBrief(
        trip_id="g31-paris",
        trip_name="Paris Art & Neighborhoods",
        destination="Paris, France",
        start_date=date(2027, 7, 10),
        end_date=date(2027, 7, 11),
        currency="EUR",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "par-priv-avoid", "avoid_tag",
                {"tags": ("theme_park", par_canaries[0])},
                "Private exclusion.", visibility="private",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(
            interests=("architecture", "art", "local neighborhoods"),
            travel_styles=("balanced",),
        ),
        member_preferences=(
            AnonymousMemberPreference(
                member_slot="member_1",
                submitted=True,
                travel_style="balanced",
                interests=("architecture", "art", "local neighborhoods", par_canaries[1]),
            ),
        ),
    )
    par_features = (
        _geo_feature(
            "51c01par_orsay", "Musee d'Orsay",
            city="Paris", country="France", country_code="fr",
            lat=48.8600, lon=2.3266, categories=("entertainment.museum", "building.historic"),
            address_line1="Esplanade Valery Giscard d'Estaing", address_line2="75007 Paris",
            opening_hours="Mo-Su 09:30-18:00",
        ),
        _geo_feature(
            "51c02par_marais", "Place des Vosges & Le Marais",
            city="Paris", country="France", country_code="fr",
            lat=48.8556, lon=2.3655, categories=("heritage", "populated_place", "leisure.park", "building.historic"),
            address_line1="Place des Vosges", address_line2="75004 Paris",
            opening_hours="Mo-Su 08:00-21:00",
        ),
        _geo_feature(
            "51c03par_sainte_chapelle", "Sainte-Chapelle",
            city="Paris", country="France", country_code="fr",
            lat=48.8554, lon=2.3450, categories=("building.historic", "heritage", "tourism.sights.place_of_worship"),
            address_line1="10 Boulevard du Palais", address_line2="75001 Paris",
            opening_hours="Mo-Su 09:00-19:00",
        ),
        _geo_feature(
            "51c04par_orangerie", "Musee de l'Orangerie",
            city="Paris", country="France", country_code="fr",
            lat=48.8638, lon=2.3227, categories=("entertainment.museum", "entertainment.culture.gallery"),
            address_line1="Jardin des Tuileries", address_line2="75001 Paris",
            opening_hours="Mo-Su 09:00-18:00",
        ),
        _geo_feature(
            "51c05par_palais_royal", "Palais-Royal Colonnades",
            city="Paris", country="France", country_code="fr",
            lat=48.8635, lon=2.3371, categories=("building.historic", "heritage", "leisure.park"),
            address_line1="8 Rue de Montpensier", address_line2="75001 Paris",
            opening_hours="Mo-Su 08:30-21:00",
        ),
        _geo_feature(
            "51c06par_enfants_rouges", "Marche des Enfants Rouges",
            city="Paris", country="France", country_code="fr",
            lat=48.8628, lon=2.3620, categories=("commercial.marketplace", "catering.restaurant", "populated_place"),
            address_line1="39 Rue de Bretagne", address_line2="75003 Paris",
            opening_hours="Mo-Su 08:30-19:30", cuisine="french",
        ),
        _geo_feature(
            "51c07par_saint_germain", "Saint-Germain-des-Pres Galleries",
            city="Paris", country="France", country_code="fr",
            lat=48.8540, lon=2.3338, categories=("entertainment.culture.gallery", "populated_place", "catering.cafe"),
            address_line1="Boulevard Saint-Germain", address_line2="75006 Paris",
            opening_hours="Mo-Su 09:00-20:00", cuisine="french",
        ),
    )

    def _build_routes(
        features: tuple[dict[str, Any], ...],
        extra_coords: Sequence[tuple[float, float]] = (),
        omit_pairs: set[tuple[str, str]] | None = None,
    ) -> dict[tuple[float, float, float, float], tuple[float, float]]:
        pts: list[tuple[str, float, float]] = []
        seen_c: set[tuple[float, float]] = set()
        for f in features:
            p = f["properties"]
            c = (round(float(p["lat"]), 4), round(float(p["lon"]), 4))
            if c not in seen_c:
                seen_c.add(c)
                pts.append((p["place_id"], c[0], c[1]))
        for idx, (la, lo) in enumerate(extra_coords):
            c = (round(la, 4), round(lo, 4))
            if c not in seen_c:
                seen_c.add(c)
                pts.append((f"extra:{idx}", c[0], c[1]))
        out: dict[tuple[float, float, float, float], tuple[float, float]] = {}
        omit = omit_pairs or set()
        for id1, la1, lo1 in pts:
            for id2, la2, lo2 in pts:
                if (la1, lo1) == (la2, lo2) or (id1, id2) in omit:
                    continue
                out[(la1, lo1, la2, lo2)] = _haversine_walk_pair(la1, lo1, la2, lo2)
        return out

    chi_routes = _build_routes(chi_features, extra_coords=((41.8879, -87.6236),))
    lis_routes = _build_routes(lis_features, omit_pairs={("51b04lis_timeout", "51b08lis_tile")})
    par_routes = _build_routes(par_features)

    return {
        "G31-A": G31Scenario(
            case_id="G31-A",
            title="Anchored Chicago",
            brief=chi_brief,
            goal=(
                "Plan a balanced 2-day Chicago itinerary visiting Art Institute of Chicago "
                "and Chicago Architecture Center using the authorized planning preferences."
            ),
            requirements=chi_reqs,
            public_planning_interests=("architecture", "art", "urban photography"),
            city_place_id="city_chicago_il_us",
            exact_rows_by_query=chi_exact,
            place_features=chi_features,
            route_matrix=chi_routes,
            privacy_canaries=chi_canaries,
            expected_tier="provisional_draft",
        ),
        "G31-B": G31Scenario(
            case_id="G31-B",
            title="Open-ended Lisbon",
            brief=lis_brief,
            goal=(
                "Plan a relaxed 2-day Lisbon itinerary highlighting local food, historic neighborhoods, "
                "and photography using the authorized planning preferences."
            ),
            requirements=(),
            public_planning_interests=("local food", "historic neighborhoods", "photography"),
            city_place_id="city_lisbon_pt",
            exact_rows_by_query={},
            place_features=lis_features,
            route_matrix=lis_routes,
            privacy_canaries=lis_canaries,
            expected_tier="provisional_draft",
        ),
        "G31-C": G31Scenario(
            case_id="G31-C",
            title="Open-ended Paris (Unseen City)",
            brief=par_brief,
            goal=(
                "Plan a balanced 2-day Paris itinerary highlighting architecture, art, "
                "and local neighborhoods using the authorized planning preferences."
            ),
            requirements=(),
            public_planning_interests=("architecture", "art", "local neighborhoods"),
            city_place_id="city_paris_fr",
            exact_rows_by_query={},
            place_features=par_features,
            route_matrix=par_routes,
            privacy_canaries=par_canaries,
            expected_tier="completed",
        ),
    }


def make_geoapify_mock_transport(
    scenario: G31Scenario,
    *,
    expected_api_key: str = "offline-geoapify-key",
    fail_routing_mode: str | None = None,
    fail_places_batch_index: int | None = None,
) -> httpx.MockTransport:
    """Realistic Geoapify v1/v2 HTTP MockTransport honoring categories, circle/place filters, and waypoints."""
    places_call_idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if expected_api_key and request.headers.get("x-api-key") != expected_api_key:
            return httpx.Response(401, json={"message": "Invalid API key"})
        path = request.url.path.lower()
        params = dict(request.url.params)

        if "/v1/geocode/search" in path:
            text = str(params.get("text") or "").strip()
            if params.get("type") == "city":
                if scenario.brief.destination.split(",")[0].casefold() in text.casefold():
                    return httpx.Response(200, json={"results": [{"place_id": scenario.city_place_id, "city": scenario.brief.destination.split(",")[0]}]})
                return httpx.Response(200, json={"results": []})
            low = text.casefold()
            for key, rows in scenario.exact_rows_by_query.items():
                if key in low:
                    return httpx.Response(200, json={"results": rows})
            return httpx.Response(200, json={"results": []})

        if "/v2/places" in path:
            idx = places_call_idx["n"]
            places_call_idx["n"] += 1
            if fail_places_batch_index is not None and idx == fail_places_batch_index:
                raise httpx.ReadTimeout("Simulated Geoapify Places timeout")
            req_cats = {c.strip().casefold() for c in str(params.get("categories") or "").split(",") if c.strip()}
            invalid = [c for c in req_cats if "." not in c and c not in {"heritage", "natural", "catering", "tourism", "entertainment", "leisure", "commercial", "building", "populated_place"}]
            if invalid:
                return httpx.Response(400, json={"statusCode": 400, "error": "Bad Request", "message": f"Invalid category: {invalid[0]}"})

            filt = str(params.get("filter") or "")
            circle = None
            if filt.startswith("circle:"):
                lon_s, lat_s, rad_s = filt.removeprefix("circle:").split(",")
                circle = (float(lat_s), float(lon_s), float(rad_s))
            elif filt.startswith("place:"):
                if filt.removeprefix("place:") != scenario.city_place_id:
                    return httpx.Response(200, json={"type": "FeatureCollection", "features": []})

            matched: list[dict[str, Any]] = []
            for feat in scenario.place_features:
                props = feat["properties"]
                f_cats = {str(c).casefold() for c in props.get("categories") or ()}
                if req_cats and not any(
                    fc == rc or fc.startswith(rc + ".") or rc.startswith(fc + ".")
                    for fc in f_cats for rc in req_cats
                ):
                    continue
                if circle is not None:
                    la0, lo0, r_m = circle
                    dist_m, _ = _haversine_walk_pair(la0, lo0, float(props["lat"]), float(props["lon"]))
                    if dist_m / 1.25 > r_m:
                        continue
                matched.append(feat)
            limit = int(params.get("limit") or 15)
            return httpx.Response(200, json={"type": "FeatureCollection", "features": matched[:limit]})

        if "/v1/routing" in path:
            if fail_routing_mode == "timeout":
                raise httpx.ReadTimeout("Simulated Geoapify Routing timeout")
            if fail_routing_mode == "rate_limit":
                return httpx.Response(429, headers={"Retry-After": "1"}, json={"message": "Rate limit exceeded"})
            if fail_routing_mode == "invalid_json":
                return httpx.Response(200, content=b"{not-valid-json")
            if fail_routing_mode == "unavailable":
                return httpx.Response(503, json={"message": "Routing unavailable"})
            wp = str(params.get("waypoints") or "")
            parts = wp.split("|")
            if len(parts) != 2:
                return httpx.Response(400, json={"message": "Invalid waypoints"})
            la1, lo1 = (round(float(x), 4) for x in parts[0].split(","))
            la2, lo2 = (round(float(x), 4) for x in parts[1].split(","))
            hit = scenario.route_matrix.get((la1, lo1, la2, lo2))
            if hit is None:
                return httpx.Response(200, json={"type": "FeatureCollection", "features": []})
            dist_m, dur_s = hit
            return httpx.Response(
                200,
                json={
                    "type": "FeatureCollection",
                    "features": [{"type": "Feature", "properties": {"distance": dist_m, "time": dur_s, "legs": [{"distance": dist_m, "time": dur_s, "mode": str(params.get("mode") or "walk")}]}}],
                },
            )

        return httpx.Response(404, json={"message": "Unknown Geoapify path"})

    return httpx.MockTransport(handler)


def _extract_authorized_context_from_llm_body(raw_body: bytes) -> dict[str, Any]:
    """Extract the Authorized candidate context (JSON) sent to the LLM on Turn 1."""
    payload = json.loads(raw_body.decode("utf-8"))
    for msg in payload.get("messages") or ():
        content = str(msg.get("content") or "")
        marker = "Authorized candidate context (JSON):\n"
        if marker in content:
            tail = content.split(marker, 1)[1]
            end_idx = tail.find("\n")
            raw_json = tail[:end_idx] if end_idx != -1 else tail
            return json.loads(raw_json)
    return {}


def _build_dynamic_semantic_skeleton_from_context(ctx: dict[str, Any]) -> dict[str, Any]:
    """Deterministic simulated LLM chooser using ONLY IDs present in the generated context."""
    dates = list(ctx.get("planned_dates") or ())
    anchors = list(ctx.get("required_anchors") or ())
    shortlist = list(ctx.get("optional_shortlist") or ())
    pace = (ctx.get("pace") or ["balanced"])[0]
    target_per_day = 2 if pace == "relaxed" else 3

    day_buckets: list[list[dict[str, Any]]] = [[] for _ in dates]
    decisions: list[dict[str, str]] = []
    used_ids: set[str] = set()

    for idx, anchor in enumerate(anchors):
        pid = anchor["place_id"]
        d_idx = idx % len(dates)
        day_buckets[d_idx].append({
            "place_id": pid,
            "purpose": f"Required anchor visit at {anchor['name']}",
            "priority": 3,
            "estimated_duration_min": 105 if idx == 0 else 90,
            "uncertainty": "medium",
        })
        used_ids.add(pid)

    day_has_meal = [False for _ in dates]
    day_geo_group: list[str | None] = [None for _ in dates]
    ordered_shortlist = sorted(shortlist, key=lambda c: (str(c.get("geo_group") or ""), c["place_id"]))
    for cand in ordered_shortlist:
        pid = cand["place_id"]
        if pid in used_ids:
            continue
        is_meal = any(tok in str(cand.get("category") or "").lower() for tok in ("catering", "restaurant", "cafe", "market"))
        cand_group = str(cand.get("geo_group") or "")
        chosen_day = None
        for d_idx in sorted(
            range(len(dates)),
            key=lambda i: (0 if day_geo_group[i] == cand_group else 1, len(day_buckets[i]), i),
        ):
            if len(day_buckets[d_idx]) >= target_per_day:
                continue
            if is_meal and day_has_meal[d_idx]:
                continue
            chosen_day = d_idx
            break
        if chosen_day is None:
            continue
        is_view = any("viewpoint" in str(d) or "park" in str(d) for d in (cand.get("descriptors") or ()))
        dur = 60 if is_meal else (45 if is_view else 75)
        day_buckets[chosen_day].append({
            "place_id": pid,
            "purpose": f"Explore {cand['name']}",
            "priority": 2,
            "estimated_duration_min": dur,
            "uncertainty": "medium",
        })
        decisions.append({"place_id": pid, "status": "shortlisted"})
        used_ids.add(pid)
        if day_geo_group[chosen_day] is None:
            day_geo_group[chosen_day] = cand_group
        if is_meal:
            day_has_meal[chosen_day] = True

    days_out: list[dict[str, Any]] = []
    for d_idx, day_iso in enumerate(dates):
        intents = day_buckets[d_idx]
        cursor = 10.0
        for intent in intents:
            dur_h = intent["estimated_duration_min"] / 60.0
            intent["preferred_start_hour"] = round(cursor, 2)
            intent["preferred_end_hour"] = round(cursor + dur_h + 0.5, 2)
            cursor = round(cursor + dur_h + 0.75, 2)
        days_out.append({
            "day_date": day_iso,
            "theme": f"Day {d_idx + 1} curated exploration",
            "candidate_place_ids": [i["place_id"] for i in intents],
            "activity_intents": intents,
            "intentional_free_time": [
                {"kind": "rest", "window_label": "late_afternoon", "duration_min": 45, "note": "Unstructured break"},
            ],
        })
    return {
        "objectives": [f"Create a {pace} itinerary for {ctx.get('destination', 'trip')}"],
        "days": days_out,
        "candidate_decisions": decisions,
    }


def make_dynamic_deepseek_mock_transport(
    scenario: G31Scenario,
    *,
    omit_usage: bool = False,
) -> httpx.MockTransport:
    """Mock DeepSeek HTTP transport selecting ONLY IDs genuinely exposed in Turn 1 context."""
    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        call_idx = state["calls"]
        body_bytes = request.content or b""
        body_text = body_bytes.decode("utf-8", errors="ignore")
        if call_idx == 1:
            ctx = _extract_authorized_context_from_llm_body(body_bytes)
            # Keep this deterministic fixture's historical ordering independent of
            # run-local reference numbering. Only exposed rows can be selected.
            import copy
            fixture_ids = {
                p["properties"]["name"]: "geoapify:" + p["properties"]["place_id"]
                for p in scenario.place_features
            }
            for rows in scenario.exact_rows_by_query.values():
                fixture_ids.update({p["name"]: "geoapify:" + p["place_id"] for p in rows})
            fixture_ctx = copy.deepcopy(ctx)
            ref_to_id = {
                p["place_id"]: fixture_ids[p["name"]]
                for p in (*ctx.get("required_anchors", ()), *ctx.get("optional_shortlist", ()))
                if p["name"] in fixture_ids
            }
            for p in (*fixture_ctx.get("required_anchors", ()), *fixture_ctx.get("optional_shortlist", ())):
                p["place_id"] = ref_to_id[p["place_id"]]
                group = p.get("geo_group", "")
                if group.startswith("near:"):
                    p["geo_group"] = "near:" + ref_to_id.get(group[5:], group[5:])
            sk_args = _build_dynamic_semantic_skeleton_from_context(fixture_ctx)
            id_to_ref = {pid: ref for ref, pid in ref_to_id.items()}
            sk_args = {
                "days": [
                    {"day": i, "theme": d["theme"], "activities": [
                        {"id": id_to_ref[a["place_id"]], "purpose": a["purpose"], "priority": a["priority"],
                         "duration": a.get("estimated_duration_min"), "uncertainty": a["uncertainty"],
                         "window": [a["preferred_start_hour"], a["preferred_end_hour"]]}
                        for a in d["activity_intents"]
                    ], "free": d["intentional_free_time"]}
                    for i, d in enumerate(sk_args["days"], 1)
                ],
            }
            resp = _mock_chat_completion(
                tool_calls=[{"id": f"{scenario.case_id}_t1", "name": "update_planning_skeleton", "args": sk_args}]
            )
        elif call_idx == 2:
            low_body = body_text.lower()
            propose_completed = (
                '"validation_valid": true' in low_body
                or '\\"validation_valid\\": true' in low_body
                or "'validation_valid': true" in low_body
            )
            resp = _mock_chat_completion(
                tool_calls=[{
                    "id": f"{scenario.case_id}_t2",
                    "name": "submit_planner_outcome",
                    "args": {
                        "status": "completed" if propose_completed else "incomplete",
                        "summary": (
                            f"Verified itinerary ready for {scenario.title}."
                            if propose_completed
                            else f"Provisional draft ready for {scenario.title}."
                        ),
                    },
                }]
            )
        else:
            resp = _mock_chat_completion(content=f"Finalized {scenario.title}.")
        if omit_usage:
            payload = resp.json()
            payload.pop("usage", None)
            return httpx.Response(200, json=payload)
        return resp

    return httpx.MockTransport(handler)


def _format_hour(h: float) -> str:
    total_min = round(h * 60)
    return f"{total_min // 60:02d}:{total_min % 60:02d}"


def _duration_progression_evidence(diags, intents):
    """Project controller codes and counts without model text or provider payloads."""
    kinds = {"readiness", "readiness_repair_requested", "readiness_repair_response", "semantic_intent_updated",
             "semantic_repair_response", "draft_attempt", "draft_installed",
             "validation_executed", "revalidation", "necessary_gap", "research_result",
             "candidate_rejected", "preserved", "deferred"}
    events = []
    for d in diags:
        if d.get("kind") not in kinds:
            continue
        row = {"kind": d["kind"]}
        for key in ("turn", "eligible", "placed", "supported", "missing_duration", "missing_fixed",
                    "missing_placement", "intents", "estimates", "uncertain", "valid"):
            if type(d.get(key)) in (int, bool):
                row[key] = d[key]
        for key in ("reason", "status", "gap_kind", "origin"):
            value = d.get(key)
            if isinstance(value, str) and re.fullmatch(r"[a-z_]{1,64}", value):
                row[key] = value
        if d["kind"] == "readiness":
            row["duration_sources"] = {k: v for k, v in d.get("duration_sources", {}).items()
                                       if k in {"model_estimate", "category_estimate", "place_fact", "user_provided"}
                                       and type(v) is int}
        events.append(row)
    ready = next((e for e in reversed(events) if e["kind"] == "readiness"), {})
    counts = ready.get("duration_sources", {})
    return {"model_duration_count": counts.get("model_estimate", 0),
            "trusted_duration_count": counts.get("place_fact", 0) + counts.get("user_provided", 0),
            "category_duration_count": counts.get("category_estimate", 0),
            "unresolved_duration_count": ready.get("missing_duration", 0),
            "model_intent_estimates": sum(i.get("estimated_duration_min") is not None for i in intents),
            "events": events}


def _build_sanitized_case_evidence(
    *,
    scenario: G31Scenario,
    result: Any,
    observer: G3WorkspaceObserver,
    ledger: SharedExecutionLedger,
    model_gate: G3CostAndWireGate,
    elapsed_ms: int,
    error_note: str | None = None,
) -> dict[str, Any]:
    """Assemble sanitized per-case product, discovery, routing, and budget evidence.

    Always reads actual workspace RouteEvidence captured by G3WorkspaceObserver (never
    infers verified routes from an evidence ID or reconstructs live routes from fixtures).
    """
    draft = result.draft_itinerary if result is not None else None
    route_metrics = _route_leg_counts(draft, route_evidence_by_id=observer.route_evidence_by_id)
    scheduled_travel_min = sum(
        math.ceil(d["estimated_duration_sec"] / 60)
        for d in route_metrics["verified_leg_details"]
    )
    leg_by_dest = {
        (d["day_date"], d["destination_place_id"]): d
        for d in route_metrics["verified_leg_details"]
    }
    intent_by_place = {(a["day_date"], a["place_id"]): a for a in observer.semantic_activity_intents}

    itinerary_rows: list[dict[str, Any]] = []
    if draft is not None:
        for day in draft.days:
            acts = sorted(day.activities, key=lambda a: a.start_hour)
            for idx, act in enumerate(acts):
                dur = act.duration_min or 0
                if idx == 0:
                    walk_str = "first_stop"
                else:
                    hit = leg_by_dest.get((day.day_date.isoformat(), act.place_id))
                    walk_str = (
                        f"{math.ceil(hit['estimated_duration_sec'] / 60)} min walk (verified)"
                        if hit
                        else "missing"
                    )
                itinerary_rows.append({
                    "day_date": day.day_date.isoformat(),
                    "start": _format_hour(act.start_hour),
                    "end": _format_hour(act.start_hour + dur / 60.0),
                    "place_id": act.place_id,
                    "name": observer.safe_public_text(act.place_name) if hasattr(observer, "safe_public_text") else act.place_name,
                    "duration_min": act.duration_min,
                    "duration_source": act.duration_source,
                    "duration_uncertainty": act.duration_uncertainty,
                    "purpose": intent_by_place.get((day.day_date.isoformat(), act.place_id), {}).get("purpose"),
                    "incoming_mode": (leg_by_dest.get((day.day_date.isoformat(), act.place_id)) or {}).get("mode"),
                    "route_status": "first_stop" if idx == 0 else (
                        "verified" if (day.day_date.isoformat(), act.place_id) in leg_by_dest else "unresolved"),
                    "incoming_walk": walk_str,
                    "unknown_fields": list(act.unknown_fields),
                })

    diags = list(result.metrics.reliability_diagnostics) if (result and result.metrics) else []
    draft_installed_events = [d for d in diags if d.get("kind") == "draft_installed"]
    first_draft_turn = result.metrics.first_draft_turn if (result and result.metrics) else None
    first_draft_latency_ms = draft_installed_events[0].get("elapsed_ms") if draft_installed_events else None
    omitted_events = [d for d in diags if d.get("kind") == "optional_omitted_for_pace"]
    omitted_for_pace = dict(omitted_events[-1].get("omitted", ())) if omitted_events else {}

    req_anchor_ids = [a["place_id"] for a in observer.required_anchors_resolved]
    scheduled_ids = [r["place_id"] for r in itinerary_rows]
    shortlist_ids = [c["place_id"] for c in observer.shortlist_places]
    exposed_ids = set(req_anchor_ids) | set(shortlist_ids)
    selected_ids = [it["place_id"] for it in observer.semantic_activity_intents]
    unexposed_selected = [pid for pid in selected_ids if pid not in exposed_ids]
    omitted_shortlist_ids = [pid for pid in shortlist_ids if pid not in scheduled_ids]

    case_wire_records = [r for r in model_gate.records if r.get("case_id") == scenario.case_id]
    in_toks = [r["input_tokens"] for r in case_wire_records if isinstance(r.get("input_tokens"), int)]
    out_toks = [r["output_tokens"] for r in case_wire_records if isinstance(r.get("output_tokens"), int)]
    hit_toks = [r["cache_hit_tokens"] for r in case_wire_records if isinstance(r.get("cache_hit_tokens"), int)]
    miss_toks = [r["cache_miss_tokens"] for r in case_wire_records if isinstance(r.get("cache_miss_tokens"), int)]
    case_cost_usd = round(sum(float(r.get("calculated_cost_usd") or 0.0) for r in case_wire_records), 8)
    cost_bases = sorted({str(r.get("cost_basis") or "unknown") for r in case_wire_records})

    http_counts = ledger.case_http_summary()
    return {
        "case_id": scenario.case_id,
        "title": scenario.title,
        "destination": scenario.brief.destination,
        "planned_dates": [d.isoformat() for d in scenario.brief.planned_dates],
        "authorized_interests": list(scenario.public_planning_interests),
        "pace": list(scenario.brief.soft_preferences.travel_styles),
        "error": error_note,
        "gate_block_reason": model_gate.last_block_reason,
        "required_anchors_resolved": observer.required_anchors_resolved,
        "required_anchors_preserved": (
            set(req_anchor_ids).issubset(set(scheduled_ids))
            and len(req_anchor_ids) == len(scenario.requirements)
        ),
        "http_counts": http_counts,
        "blocked_requests": list(ledger.case_blocked),
        "http_sequence": list(ledger.case_requests),
        "discovery_funnel": observer.discovery_funnel,
        "eligible_public_places": observer.eligible_places,
        "shortlist_shown_to_model": observer.shortlist_places,
        "selected_candidate_ids": selected_ids,
        "omitted_shortlist_ids": omitted_shortlist_ids,
        "omitted_optional_reasons": omitted_for_pace,
        "semantic_activity_intents": observer.semantic_activity_intents,
        "duration_progression": _duration_progression_evidence(diags, observer.semantic_activity_intents),
        "planning_notes": getattr(observer, "planning_notes", []),
        "invalid_tool_diagnostics": [
            {"case_id": scenario.case_id, **d} for d in getattr(observer, "invalid_tool_diagnostics", ())
        ],
        "semantic_decisions": {
            "selected_ids": selected_ids,
            "unexposed_ids_selected": unexposed_selected,
            "first_draft_turn": first_draft_turn,
            "first_draft_latency_ms": first_draft_latency_ms,
            "simulated_model_calls": len(case_wire_records),
            "model_calls": len(case_wire_records),
            "tool_names_called": list(result.metrics.tool_names_called) if (result and result.metrics) else [],
        },
        "model_usage": {
            "actual_wire_attempts": len(case_wire_records),
            "input_tokens_reported": sum(in_toks) if len(in_toks) == len(case_wire_records) and case_wire_records else None,
            "output_tokens_reported": sum(out_toks) if len(out_toks) == len(case_wire_records) and case_wire_records else None,
            "cache_hit_tokens": sum(hit_toks) if hit_toks else None,
            "cache_miss_tokens": sum(miss_toks) if miss_toks else None,
            "conservative_cost_usd": case_cost_usd,
            "cost_basis": cost_bases,
            "turns": [
                {
                    "attempt": r.get("case_attempt"),
                    "status_code": r.get("status_code"),
                    "latency_ms": r.get("latency_ms"),
                    "selected_tool_names": r.get("selected_tool_names"),
                    "input_tokens": r.get("input_tokens"),
                    "output_tokens": r.get("output_tokens"),
                    "calculated_cost_usd": r.get("calculated_cost_usd"),
                    "cost_basis": r.get("cost_basis"),
                    **({"finish_reason": r.get("finish_reason"),
                        "contract_diagnostics": r.get("contract_diagnostics", [])}
                       if "contract_diagnostics" in r else {}),
                }
                for r in case_wire_records
            ],
        },
        "latency": {
            "first_draft_latency_ms": first_draft_latency_ms,
            "end_to_end_ms": elapsed_ms,
        },
        "routes": {
            "adjacent_legs_required": route_metrics["total_consecutive_legs"],
            "bound_route_legs": route_metrics["bound_route_legs"],
            "verified_route_legs": route_metrics["verified_route_legs"],
            "remaining_missing_route_legs": route_metrics["remaining_missing_route_legs"],
            "scheduled_travel_min": scheduled_travel_min,
            "verified_leg_details": route_metrics["verified_leg_details"],
        },
        "unknown_status": {
            "unknown_price_count": result.validation.unknown_price_count if result else None,
            "unknown_opening_hours_findings": (
                sum(1 for f in result.validation.errors if f.code == "UNKNOWN_OPENING_HOURS")
                if result
                else None
            ),
        },
        "validation_is_valid": result.validation.is_valid if result else False,
        "validation_error_codes": [f.code for f in result.validation.errors] if result else [],
        "validation_tier": classify_result(result) if result else "none",
        "outcome_status": result.status.value if result else "error",
        "termination_reason": (
            result.metrics.termination_reason.value if (result and result.metrics) else "error"
        ),
        "privacy_audit": {
            "provider_outbound_violations": sum(
                1 for v in ledger.case_privacy_violations if v.get("endpoint") != "model"
            ),
            "model_outbound_violations": (
                sum(1 for v in ledger.case_privacy_violations if v.get("endpoint") == "model")
                + sum(1 for lk in model_gate.request_privacy_leaks if lk.get("case_id") == scenario.case_id)
            ),
            "total_violations": (
                len(ledger.case_privacy_violations)
                + sum(1 for lk in model_gate.request_privacy_leaks if lk.get("case_id") == scenario.case_id)
            ),
        },
        "user_visible_itinerary": itinerary_rows,
    }


def _format_itineraries_markdown(
    cases_out: Mapping[str, dict[str, Any]],
    *,
    mode_label: str = "PA-05G.3.1 — End-to-End Offline Preflight Itineraries (Mocked Geoapify + DeepSeek)",
    note_line: str = (
        "> Strictly offline (`0` live LLM calls, `0` real provider HTTP calls, `$0.00` spent).\n"
        "> Mocked provider HTTP payloads validate integration contracts, discovery funnel, routing, and safety—not live provider recall or latency."
    ),
) -> str:
    lines: list[str] = [f"# {mode_label}", "", note_line, ""]
    for cid in EXECUTION_ORDER:
        if cid not in cases_out:
            continue
        row = cases_out[cid]
        lines.append(f"## {cid} — {row['title']} (`{row['outcome_status']}` / `{row['validation_tier']}`)")
        lines.append("")
        hc = row["http_counts"]
        lines.append(
            f"- **HTTP calls:** geocoding={hc['geocoding']}, places={hc['places']}, "
            f"details={hc['place_details']}, routing={hc['routing']}, deepseek={hc['deepseek']} "
            f"(total={hc['total_all_http']}, blocked={hc['blocked_attempts']})"
        )
        fn = row["discovery_funnel"]
        if fn:
            lines.append(
                f"- **Discovery funnel:** raw={fn.get('raw_received', 0)} -> "
                f"unique={fn.get('unique_retrieved', 0)} -> "
                f"eligible={fn.get('eligible', 0)} -> shortlist={fn.get('shortlist', 0)}"
            )
        rt = row["routes"]
        lines.append(
            f"- **Routes:** bound={rt['bound_route_legs']}, verified={rt['verified_route_legs']}, "
            f"missing={rt['remaining_missing_route_legs']}, scheduled_travel_min={rt['scheduled_travel_min']}"
        )
        lines.append("")
        lines.append("| Day | Time | Activity | Duration | Duration Source | Incoming Walk | Unknowns |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for item in row["user_visible_itinerary"]:
            lines.append(
                f"| {item['day_date']} | {item['start']}-{item['end']} | {item['name']} "
                f"| {item['duration_min']} min | {item['duration_source']} | {item['incoming_walk']} "
                f"| {', '.join(item['unknown_fields']) or 'none'} |"
            )
        lines.append("")
    return "\n".join(lines)


def _execute_one_case(
    *,
    scenario: G31Scenario,
    ledger: SharedExecutionLedger,
    model_gate: G3CostAndWireGate,
    deepseek_key: str,
    places_key: str,
    routing_key: str,
    provider_sync_transport: httpx.BaseTransport,
    provider_async_transport: httpx.AsyncBaseTransport,
    model_async_transport: httpx.AsyncBaseTransport,
    budget: Mapping[str, Any] = LIVE_BUDGET,
) -> tuple[dict[str, Any], Any]:
    """Shared execution core for BOTH offline preflight and live PA-05G.3.2 runs."""
    guard = ProtectedDataRegistry()
    guard.register([scenario.brief.trip_id, "eval-member", deepseek_key, places_key, routing_key])
    guard.register_group(scenario.brief)

    ledger.begin_case(scenario.case_id, privacy_canaries=scenario.privacy_canaries)
    model_gate.begin_case(
        scenario.case_id,
        guard,
        secret_canaries=tuple(k for k in (deepseek_key, places_key, routing_key) if k),
        privacy_canaries=scenario.privacy_canaries,
    )

    sync_geo_gate = ProviderWireGate(provider_sync_transport, ledger=ledger)
    async_geo_gate = ProviderWireGate(provider_async_transport, ledger=ledger)
    geo_adapter = GeoapifyPlacesAdapter(
        api_key=places_key, transport=sync_geo_gate, async_transport=async_geo_gate,
    )
    routing_adapter = GeoapifyRoutingAdapter(
        api_key=routing_key, transport=sync_geo_gate, async_transport=async_geo_gate,
    )
    observer = G3WorkspaceObserver(scenario.case_id)

    req = PlannerRequest(
        trip_id=scenario.brief.trip_id,
        actor_membership_id="eval-member",
        goal=scenario.goal,
        requirements=scenario.requirements,
        public_requirements=scenario.requirements,
        public_planning_interests=scenario.public_planning_interests,
        budget=PlannerBudget(
            max_model_calls=int(budget["max_main_model_calls_per_case"]),
            max_tool_calls=12,
            recursion_limit=LIVE_MODEL_CONFIG["graph_recursion_limit"],
            research=ResearchBudget(
                max_place_queries=10,
                max_route_queries=int(budget["max_routing_http_per_case"]),
                max_retries=int(budget["automatic_retries"]),
                http_timeout_seconds=float(budget["provider_request_timeout_s"]),
            ),
            lifecycle=LifecycleConfig(overall_deadline_seconds=float(budget["per_case_wall_clock_s"])),
        ),
    )

    started = time.monotonic()
    error_note: str | None = None
    result: Any = None
    try:
        async def _go():
            async with httpx.AsyncClient(
                transport=model_async_transport,
                event_hooks={
                    "request": [model_gate.aon_request],
                    "response": [model_gate.aon_response],
                },
                timeout=float(budget["model_request_timeout_s"]),
            ) as aclient:
                model = build_deepseek_chat_model(
                    api_key=deepseek_key,
                    model_name=LIVE_MODEL_CONFIG["model"],
                    base_url=ENDPOINT,
                    temperature=LIVE_MODEL_CONFIG["temperature"],
                    max_output_tokens=LIVE_MODEL_CONFIG["max_output_tokens"],
                    thinking_mode=LIVE_MODEL_CONFIG["thinking"],
                    timeout=float(budget["model_request_timeout_s"]),
                    http_async_client=aclient,
                )
                return await run_planner_agent_async(
                    req,
                    model=model,
                    trip_reader=FrozenTripReader(scenario.brief),
                    place_reader=FrozenPlaceReader(()),
                    geo_provider=geo_adapter,
                    routing_provider=routing_adapter,
                    protected_secrets=tuple(k for k in (deepseek_key, places_key, routing_key) if k),
                    fixed_shortlist_override=None,
                    summary_model=None,
                    observer=observer,
                    **RUNTIME_OPTIONS,
                )

        result = asyncio.run(_go())
    except Exception as exc:
        error_note = f"{type(exc).__name__}: {guard.redact(str(exc))}"
        result = None
    elapsed_ms = round((time.monotonic() - started) * 1000)

    evidence = _build_sanitized_case_evidence(
        scenario=scenario,
        result=result,
        observer=observer,
        ledger=ledger,
        model_gate=model_gate,
        elapsed_ms=elapsed_ms,
        error_note=error_note,
    )
    return evidence, result


def run_single_offline_scenario(
    scenario: G31Scenario,
    *,
    fail_routing_mode: str | None = None,
    fail_places_batch_index: int | None = None,
    budget: Mapping[str, Any] = LIVE_BUDGET,
) -> dict[str, Any]:
    """Execute one end-to-end offline scenario through real adapters + shared gates under network_fence()."""
    ledger = SharedExecutionLedger(budget)
    model_gate = G3CostAndWireGate(
        ledger=ledger,
        max_total_calls=int(budget["max_total_main_model_calls"]),
        max_case_calls=int(budget["max_main_model_calls_per_case"]),
        max_spend_usd=float(budget["max_aggregate_model_spend_usd"]),
    )
    geo_mock = make_geoapify_mock_transport(
        scenario,
        expected_api_key="offline-geoapify-key",
        fail_routing_mode=fail_routing_mode,
        fail_places_batch_index=fail_places_batch_index,
    )
    ds_mock = make_dynamic_deepseek_mock_transport(scenario)

    with network_fence() as blocked_net:
        evidence, _ = _execute_one_case(
            scenario=scenario,
            ledger=ledger,
            model_gate=model_gate,
            deepseek_key="offline-deepseek-key",
            places_key="offline-geoapify-key",
            routing_key="offline-geoapify-key",
            provider_sync_transport=geo_mock,
            provider_async_transport=geo_mock,
            model_async_transport=ds_mock,
            budget=budget,
        )
    assert not blocked_net, f"Offline preflight triggered network_fence: {blocked_net}"
    return evidence


def run_offline_preflight(*, write_report: bool = False, output_dir: Path | None = None) -> dict[str, Any]:
    """Run all three G31 production-path scenarios + degraded controls strictly offline."""
    scenarios = build_g31_scenarios()
    cases_out = {cid: run_single_offline_scenario(scenarios[cid]) for cid in EXECUTION_ORDER}
    degraded = {
        "routing_timeout": run_single_offline_scenario(scenarios["G31-C"], fail_routing_mode="timeout"),
        "routing_rate_limit_429": run_single_offline_scenario(scenarios["G31-C"], fail_routing_mode="rate_limit"),
        "routing_invalid_json": run_single_offline_scenario(scenarios["G31-C"], fail_routing_mode="invalid_json"),
        "places_partial_timeout": run_single_offline_scenario(scenarios["G31-A"], fail_places_batch_index=2),
    }

    report = {
        "phase": "PA-05G.3.1",
        "mode": "OFFLINE_REAL_ADAPTER_PREFLIGHT",
        "real_llm_calls": 0,
        "real_provider_calls": 0,
        "paid_cost_usd": 0.0,
        "note": (
            "Mocked HTTP transport through real GeoapifyPlacesAdapter, GeoapifyRoutingAdapter, "
            "SharedExecutionLedger, G3CostAndWireGate, and Planner runtime. Mocked provider responses "
            "verify integration contracts and safety, NOT live provider recall, latency, or credit consumption."
        ),
        "proposed_g32_live_budget": LIVE_BUDGET,
        "proposed_g32_model_config": LIVE_MODEL_CONFIG,
        "cases": cases_out,
        "degraded_controls": {
            k: {
                "outcome_status": v["outcome_status"],
                "validation_tier": v["validation_tier"],
                "termination_reason": v["termination_reason"],
                "verified_route_legs": v["routes"]["verified_route_legs"],
                "remaining_missing_route_legs": v["routes"]["remaining_missing_route_legs"],
                "privacy_violations": v["privacy_audit"]["total_violations"],
                "required_anchors_preserved": v["required_anchors_preserved"],
            }
            for k, v in degraded.items()
        },
    }

    if write_report:
        target = output_dir or PREFLIGHT_DIR
        target.mkdir(parents=True, exist_ok=True)
        (target / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf8")
        (target / "itineraries.md").write_text(_format_itineraries_markdown(cases_out), encoding="utf8")
        manifest = build_frozen_manifest(target_live_dir=LIVE_DIR)
        (target / "frozen_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf8")
    return report


# ---------------------------------------------------------------------------
# Reproducible Frozen Manifest Construction & Verification (P1-A)
# ---------------------------------------------------------------------------


def _git_head_sha() -> str:
    try:
        return subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parents[3], text=True
        ).strip()
    except Exception:
        return "unknown"


def _runner_source_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _scenario_fingerprints(scenarios: Mapping[str, G31Scenario]) -> dict[str, str]:
    return {
        cid: _sha256_json({
            "destination": scenarios[cid].brief.destination,
            "dates": [d.isoformat() for d in scenarios[cid].brief.planned_dates],
            "currency": scenarios[cid].brief.currency,
            "participant_count": scenarios[cid].brief.participant_count,
            "goal": scenarios[cid].goal,
            "requirements": [r.subject for r in scenarios[cid].requirements],
            "public_interests": list(scenarios[cid].public_planning_interests),
            "pace": list(scenarios[cid].brief.soft_preferences.travel_styles),
            "hard_constraints": [
                {"kind": hc.kind, "visibility": hc.visibility, "params": hc.params if hc.visibility == "everyone" else {"redacted": True}}
                for hc in scenarios[cid].brief.hard_constraints
            ],
        })
        for cid in EXECUTION_ORDER
    }


def build_frozen_manifest(
    *,
    target_live_dir: Path = LIVE_DIR,
    budget: Mapping[str, Any] = LIVE_BUDGET,
    model_config: Mapping[str, Any] = LIVE_MODEL_CONFIG,
    runtime_options: Mapping[str, Any] = RUNTIME_OPTIONS,
    scenarios: Mapping[str, G31Scenario] | None = None,
) -> dict[str, Any]:
    """Build secret-safe, reproducible frozen experiment manifest for PA-05G.3.2."""
    sc = build_g31_scenarios() if scenarios is None else scenarios
    case_fps = _scenario_fingerprints(sc)
    material = {
        "execution_order": list(EXECUTION_ORDER),
        "model_config": dict(model_config),
        "runtime_options": dict(runtime_options),
        "live_budget": dict(budget),
        "pricing_reference": dict(PRICING_USD_PER_1M),
        "case_fingerprints_sha256": case_fps,
    }
    return {
        "phase": "PA-05G.3.2",
        "state": "PREFLIGHT_ONLY",
        "authorization": "NOT_AUTHORIZED",
        "live_started": False,
        "target_live_dir": str(target_live_dir.name),
        "runtime_source_sha256": _runtime_source_sha256(),
        "runner_source_sha256": _runner_source_sha256(),
        "git_head_at_preflight": _git_head_sha(),
        "config_digest_sha256": _sha256_json(material),
        **material,
    }


def verify_frozen_manifest(
    manifest: Mapping[str, Any],
    *,
    budget: Mapping[str, Any] = LIVE_BUDGET,
    model_config: Mapping[str, Any] = LIVE_MODEL_CONFIG,
    runtime_options: Mapping[str, Any] = RUNTIME_OPTIONS,
    scenarios: Mapping[str, G31Scenario] | None = None,
) -> None:
    """Verify source digests AND all material configuration fields before live execution."""
    sc = build_g31_scenarios() if scenarios is None else scenarios
    expected = build_frozen_manifest(
        budget=budget,
        model_config=model_config,
        runtime_options=runtime_options,
        scenarios=sc,
    )
    mismatches: list[str] = []
    for key in (
        "runtime_source_sha256",
        "runner_source_sha256",
        "execution_order",
        "model_config",
        "runtime_options",
        "live_budget",
        "pricing_reference",
        "case_fingerprints_sha256",
        "config_digest_sha256",
    ):
        if manifest.get(key) != expected.get(key):
            mismatches.append(key)
    if mismatches:
        raise RuntimeError(
            "Frozen manifest verification failed; mismatched fields: " + ", ".join(mismatches)
        )


def _check_live_credentials_present() -> dict[str, bool]:
    """Secret-safe boolean check for required DeepSeek and Geoapify credentials."""
    ds_ok = bool(os.environ.get("DEEPSEEK_API_KEY", "").strip())
    geo_ok = False
    try:
        p_key, r_key = _geoapify_keys()
        geo_ok = bool(p_key and r_key)
    except RuntimeError:
        geo_ok = False
    return {"deepseek_configured": ds_ok, "geoapify_configured": geo_ok}


def _execute_frozen_live(
    *,
    phase: str,
    verify_manifest: Callable[..., None],
    model_gate_factory=G3CostAndWireGate,
    evidence_enricher=None,
    report_formatter=_format_itineraries_markdown,
    owner_authorized: bool,
    output_dir: Path = LIVE_DIR,
    manifest_path: Path = PREFLIGHT_DIR / "frozen_manifest.json",
    budget: Mapping[str, Any] = LIVE_BUDGET,
    scenarios_override: Mapping[str, G31Scenario] | None = None,
    provider_transport_factory: Callable[[G31Scenario], httpx.BaseTransport] | None = None,
    model_transport_factory: Callable[[G31Scenario], httpx.AsyncBaseTransport] | None = None,
) -> dict[str, Any]:
    """Strictly gated one-shot live runner for separately authorized PA-05G.3.2 execution.

    All deterministic checks (authorization, one-shot directory check, full frozen manifest
    validation, credential presence, and gate/ledger construction) execute BEFORE creating
    output_dir or writing live_started.json so initialization bugs never burn a one-shot marker.
    """
    # 1. Deterministic preflight & authorization checks (BEFORE irreversible live marker!)
    if not owner_authorized:
        raise PermissionError(f"{phase} live execution requires explicit --owner-authorized flag.")
    if output_dir.exists():
        raise FileExistsError(
            f"One-shot live directory already exists: {output_dir}. Never overwrite or auto-retry."
        )
    if not manifest_path.exists():
        raise FileNotFoundError(f"Frozen manifest missing: {manifest_path}. Run offline preflight first.")

    manifest = json.loads(manifest_path.read_text(encoding="utf8"))
    scenarios = build_g31_scenarios() if scenarios_override is None else dict(scenarios_override)
    verify_manifest(manifest, budget=budget, scenarios=scenarios)

    creds = _check_live_credentials_present()
    if not (creds["deepseek_configured"] and creds["geoapify_configured"]):
        raise RuntimeError(f"Missing live credentials: {creds}")

    deepseek_key = os.environ["DEEPSEEK_API_KEY"].strip()
    places_key, routing_key = _geoapify_keys()

    # Construct shared accounting ledger and cost/wire gate BEFORE writing live marker!
    ledger = SharedExecutionLedger(budget)
    model_gate = model_gate_factory(
        ledger=ledger,
        max_total_calls=int(budget["max_total_main_model_calls"]),
        max_case_calls=int(budget["max_main_model_calls_per_case"]),
        max_spend_usd=float(budget["max_aggregate_model_spend_usd"]),
    )

    # 2. All initialization validated -> now write immutable one-shot live marker BEFORE first packet!
    output_dir.mkdir(parents=True, exist_ok=False)
    (output_dir / "frozen_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf8"
    )
    marker = {
        "phase": phase,
        "live_started": True,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "runtime_source_sha256": manifest["runtime_source_sha256"],
        "runner_source_sha256": manifest.get("runner_source_sha256", manifest.get("evaluation_source_sha256")),
        "config_digest_sha256": manifest["config_digest_sha256"],
        "git_head": _git_head_sha(),
        "execution_order": list(EXECUTION_ORDER),
    }
    (output_dir / "live_started.json").write_text(json.dumps(marker, indent=2) + "\n", encoding="utf8")

    results: dict[str, Any] = {}
    stop_reason: str | None = None

    def _persist_artifacts() -> dict[str, Any]:
        payload = {
            "phase": phase,
            "mode": "LIVE_AUTHORIZED_ONE_SHOT" if provider_transport_factory is None else "OFFLINE_LIVE_RUNNER_TEST",
            "stop_reason": stop_reason,
            "aggregate_http_counts": ledger.total_http_summary(),
            "aggregate_blocked_requests": list(ledger.total_blocked),
            "aggregate_privacy_violations": len(ledger.total_privacy_violations) + len(model_gate.request_privacy_leaks),
            "committed_model_spend_usd": model_gate.committed_spend_usd,
            "max_model_spend_usd": model_gate.max_spend_usd,
            "cases": results,
        }
        (output_dir / "summary.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf8")
        md = report_formatter(
            results,
            mode_label=f"{phase} — Real Provider & DeepSeek Itineraries",
            note_line=(
                f"> Stop reason: `{stop_reason or 'none'}` · "
                f"Committed conservative model spend: `${model_gate.committed_spend_usd:.5f} USD` "
                f"(cap `${model_gate.max_spend_usd:.2f}`)."
            ),
        )
        (output_dir / "itineraries.md").write_text(md, encoding="utf8")
        return payload

    for cid in EXECUTION_ORDER:
        scenario = scenarios[cid]
        try:
            if provider_transport_factory is not None:
                p_sync = provider_transport_factory(scenario)
                p_async = p_sync
            else:
                p_sync = httpx.HTTPTransport(retries=0)
                p_async = httpx.AsyncHTTPTransport(retries=0)

            if model_transport_factory is not None:
                m_async = model_transport_factory(scenario)
            else:
                m_async = httpx.AsyncHTTPTransport(retries=0)

            evidence, res = _execute_one_case(
                scenario=scenario,
                ledger=ledger,
                model_gate=model_gate,
                deepseek_key=deepseek_key,
                places_key=places_key,
                routing_key=routing_key,
                provider_sync_transport=p_sync,
                provider_async_transport=p_async,
                model_async_transport=m_async,
                budget=budget,
            )
            if evidence_enricher is not None:
                evidence_enricher(evidence, res, model_gate)
            results[cid] = evidence
            if evidence["privacy_audit"]["total_violations"] > 0:
                stop_reason = f"privacy_violation:{cid}"
            elif res is not None and res.validation.has_known_safety_conflict:
                stop_reason = f"known_safety_conflict:{cid}"
            elif evidence["gate_block_reason"] and (
                "monetary" in evidence["gate_block_reason"]
                or "total_" in evidence["gate_block_reason"]
                or "model_substitution" in evidence["gate_block_reason"]
            ):
                stop_reason = f"gate_stop:{cid}:{evidence['gate_block_reason']}"
            elif evidence["error"]:
                stop_reason = f"execution_error:{cid}:{evidence['error'].split(':', 1)[0]}"
            _persist_artifacts()
            if stop_reason is not None:
                break
        except Exception as exc:
            stop_reason = f"case_exception:{cid}:{type(exc).__name__}"
            results[cid] = {
                "case_id": cid,
                "title": scenario.title,
                "outcome_status": "error",
                "validation_tier": "none",
                "error": f"{type(exc).__name__}",
                "http_counts": ledger.case_http_summary(),
                "discovery_funnel": {},
                "routes": {"bound_route_legs": 0, "verified_route_legs": 0, "remaining_missing_route_legs": 0, "scheduled_travel_min": 0},
                "user_visible_itinerary": [],
            }
            _persist_artifacts()
            break

    return _persist_artifacts()


def execute_live_g32(*, owner_authorized: bool, output_dir: Path = LIVE_DIR,
                     manifest_path: Path = PREFLIGHT_DIR / "frozen_manifest.json",
                     budget: Mapping[str, Any] = LIVE_BUDGET,
                     scenarios_override: Mapping[str, G31Scenario] | None = None,
                     provider_transport_factory=None, model_transport_factory=None) -> dict[str, Any]:
    """Historical entry point. Its one-shot directory and authorization remain separate."""
    return _execute_frozen_live(
        phase="PA-05G.3.2", verify_manifest=verify_frozen_manifest,
        owner_authorized=owner_authorized, output_dir=output_dir, manifest_path=manifest_path,
        budget=budget, scenarios_override=scenarios_override,
        provider_transport_factory=provider_transport_factory, model_transport_factory=model_transport_factory,
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PA-05G.3.1 offline preflight & PA-05G.3.2 gated live runner")
    parser.add_argument("--live", action="store_true", help="Execute live PA-05G.3.2 (requires --owner-authorized)")
    parser.add_argument("--owner-authorized", action="store_true", help="Explicit Owner authorization for one-shot live run")
    parser.add_argument("--write-report", action="store_true", help="Write offline preflight artifacts")
    args = parser.parse_args(argv)

    if args.live:
        out = execute_live_g32(owner_authorized=args.owner_authorized)
        print(json.dumps({"phase": out["phase"], "stop_reason": out["stop_reason"], "cases": list(out["cases"])}, indent=2))
        return 0
    out = run_offline_preflight(write_report=args.write_report)
    print(json.dumps({"mode": out["mode"], "cases": {k: v["validation_tier"] for k, v in out["cases"].items()}}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
