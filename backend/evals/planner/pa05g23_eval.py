"""PA-05G.2.3 — Real Model Semantic Experience Selection Screen (Arm B vs Real Arm C).

Reuses G.1 live protections (WireBudgetGate, TurnObserver, network_fence, one-shot
live-started marker, frozen manifest) and G.2.2 controlled semantic-selection runtime
(candidate_discovery_enabled=True, 3 exposed tools, DraftProgression) across four
controlled cases: G23-A (Anchored Chicago), G23-B (Open-ended Lisbon), G23-C (Lisbon
Counterfactual Profile A), and G23-D (Lisbon Counterfactual Profile B).

Automated tests and CI run ONLY offline preflight with MockTransport and network_fence().
Live execution requires explicit Owner authorization, local API credential, verified
frozen manifest, and a non-existent one-shot output directory.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import time
from typing import Any
from unittest.mock import patch

import httpx
from .compact_fixture import compact_fixture_response
from app.agents.planner_agent.semantic_refs import SemanticPlaceRefs

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    HardConstraintSpec,
    PlaceEvidence,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    SoftPreferenceSummary,
    TripPlanningBrief,
    build_deepseek_chat_model,
    run_planner_agent_async,
)
from app.agents.planner_agent.candidate_discovery import (
    DiscoveryResult,
    deterministic_select_optional_candidates,
    discover_and_shortlist,
)
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.context_management import estimate_text_tokens
from app.agents.planner_agent.contracts import GoalRequirement
from app.agents.planner_agent.runtime import (
    SEMANTIC_SELECTION_SYSTEM_PROMPT,
    SEMANTIC_SELECTION_TOOL_NAMES,
    _SEMANTIC_SELECTION_GUIDANCE,
)
from app.agents.planner_agent.security import ProtectedDataRegistry
from .pa05e21_graph import network_fence
from .pa05g1_cases import FrozenPlaceReader, FrozenRoutingProvider, FrozenTripReader
from .pa05g1_eval import (
    ENDPOINT,
    TurnObserver,
    WireBudgetGate,
    _mock_chat_completion,
    _sha256_json,
    _sha256_text,
)
from .pa05g2_fixtures import (
    FrozenDiscoveryRetriever,
    build_chicago_pool,
    build_lisbon_pool,
)
from .pa05g22_eval import (
    FrozenGeoDiscoveryProvider,
    _day_intents_to_skeleton_args,
    _extract_shortlist_from_request,
)
from .runner import _runtime_source_sha256

EXECUTION_ORDER: tuple[str, ...] = ("G23-A", "G23-B", "G23-C", "G23-D")
REPORTS_DIR = Path(__file__).resolve().parents[1] / "reports"
LIVE_V1_DIR = REPORTS_DIR / "pa05g2_3_semantic_selection_live_v1"
LIVE_DIR = REPORTS_DIR / "pa05g2_3_semantic_selection_live_v2"

# Conservative peak DeepSeek Flash pricing (USD per 1,000,000 tokens).
# Reference: https://api-docs.deepseek.com/quick_start/pricing/
PRICING_USD_PER_1M: dict[str, Any] = {
    "uncached_input": 0.30,
    "output": 1.20,
    "reference_url": "https://api-docs.deepseek.com/quick_start/pricing/",
    "cache_discount_relied_upon": False,
}

# Strict upper bound on any single outbound HTTP request body size (chars) so even
# worst-case tokenization (~2 chars/token = 40k tokens) + 2048 output tokens stays
# strictly bounded under the $0.25 aggregate ceiling across 12 attempts.
MAX_REQUEST_BODY_CHARS: int = 80_000

AUTHORIZED_RESPONSE_MODEL_EXACT: frozenset[str] = frozenset(
    {"deepseek-flash", "deepseek-v4.1-flash"}
)
AUTHORIZED_RESPONSE_MODEL_PREFIXES: tuple[str, ...] = (
    "deepseek-flash-",
    "deepseek-v4.1-flash-",
)


def is_authorized_flash_model(model_id: str | None) -> bool:
    """Accept ONLY deepseek-flash and verified official Flash alias/snapshot identifiers."""
    if not isinstance(model_id, str) or not model_id.strip():
        return False
    norm = model_id.strip().lower()
    if norm in AUTHORIZED_RESPONSE_MODEL_EXACT:
        return True
    return any(norm.startswith(prefix) for prefix in AUTHORIZED_RESPONSE_MODEL_PREFIXES)

MODEL_CONFIG: dict[str, Any] = {
    "model": "deepseek-flash",
    "endpoint": ENDPOINT,
    "thinking": "disabled",
    "temperature": 0.2,
    "max_output_tokens": 2048,
    "max_primary_model_calls_per_case": 3,
    "max_total_primary_model_calls": 12,
    "max_aggregate_spend_usd": 0.25,
    "automatic_retries": 0,
    "failover_enabled": False,
    "parallel_cases": False,
    "per_request_timeout_s": 45.0,
    "per_case_deadline_s": 120.0,
    "max_tool_calls_per_case": 12,
    "graph_recursion_limit": PlannerBudget().recursion_limit,
    "summary_model_enabled": False,
    "summarization_enabled": False,
}

RUNTIME_OPTIONS: dict[str, bool] = {
    "exact_lookup_enabled": True,
    "planning_reliability_enabled": True,
    "controlled_draft_enabled": True,
    "evidence_planning_enabled": True,
    "semantic_repair_enabled": True,
    "candidate_discovery_enabled": True,
    "enable_summarization": False,
}


def conservative_cost_usd(input_tokens: int, output_tokens: int) -> float:
    """Compute conservative peak cost in USD without relying on cache discounts."""
    in_cost = (max(0, int(input_tokens)) / 1_000_000.0) * PRICING_USD_PER_1M["uncached_input"]
    out_cost = (max(0, int(output_tokens)) / 1_000_000.0) * PRICING_USD_PER_1M["output"]
    return round(in_cost + out_cost, 8)


def _sanitize_semantic_tool_args(args: Any, guard: ProtectedDataRegistry) -> dict[str, Any]:
    """Retain structured semantic planning arguments (sanitized via guard.redact)."""
    if not isinstance(args, dict):
        return {}
    out: dict[str, Any] = {}
    for k, v in list(args.items())[:12]:
        key = str(k)[:40]
        if isinstance(v, (int, float, bool)) or v is None:
            out[key] = v
        elif isinstance(v, str):
            out[key] = guard.redact(v)[:180]
        elif isinstance(v, list):
            if key == "days":
                out[key] = [
                    {
                        "day_date": d.get("day_date"),
                        "day": d.get("day"),
                        "theme": guard.redact(str(d.get("theme") or ""))[:120],
                        "activities": [
                            {"id": a.get("id"), "purpose": guard.redact(str(a.get("purpose") or ""))[:160],
                             "priority": a.get("priority"), "duration": a.get("duration"),
                             "uncertainty": a.get("uncertainty")}
                            for a in (d.get("activities") or ()) if isinstance(a, dict)
                        ],
                        "unfilled_slots": [
                            guard.redact(str(s))[:100]
                            for s in (d.get("unfilled_slots") or ())[:6]
                        ],
                        "candidate_place_ids": list(d.get("candidate_place_ids") or ()),
                        "activity_intents": [
                            {
                                "place_id": i.get("place_id"),
                                "purpose": guard.redact(str(i.get("purpose") or ""))[:160],
                                "priority": i.get("priority"),
                                "estimated_duration_min": i.get("estimated_duration_min"),
                                "uncertainty": i.get("uncertainty"),
                                "preferred_start_hour": i.get("preferred_start_hour"),
                                "preferred_end_hour": i.get("preferred_end_hour"),
                            }
                            for i in (d.get("activity_intents") or ())
                            if isinstance(i, dict)
                        ],
                    }
                    for d in v
                    if isinstance(d, dict)
                ]
            elif key in {"objectives", "outstanding_blockers", "clarifying_questions"}:
                out[key] = [guard.redact(str(x))[:160] for x in v[:8]]
            elif key == "candidate_decisions":
                out[key] = [
                    {"place_id": d.get("place_id"), "status": d.get("status")}
                    for d in v[:16]
                    if isinstance(d, dict)
                ]
            else:
                out[key] = f"list[{len(v)}]"
        else:
            out[key] = type(v).__name__
    return out


@contextmanager
def live_deepseek_network_fence():
    """Allow outbound DNS/TCP ONLY to api.deepseek.com (and localhost); block everything else."""
    blocked: list[str] = []
    allowed_hosts: set[str] = {"localhost", "127.0.0.1", "::1", "api.deepseek.com"}
    allowed_ips: set[str] = {"127.0.0.1", "::1"}
    orig_connect = socket.socket.connect
    orig_connect_ex = socket.socket.connect_ex
    orig_getaddrinfo = socket.getaddrinfo

    def _normalize_host(host: Any) -> str:
        if isinstance(host, (bytes, bytearray)):
            return host.decode("ascii", errors="replace").strip().lower()
        return str(host).strip().lower()

    def _check_ip_or_host(host: Any) -> None:
        if host is None:
            return
        h = _normalize_host(host)
        if h in allowed_hosts or h in allowed_ips:
            return
        blocked.append(h)
        raise AssertionError(f"Unapproved external network destination blocked: {h}")

    def guarded_getaddrinfo(host, *args, **kwargs):
        _check_ip_or_host(host)
        res = orig_getaddrinfo(host, *args, **kwargs)
        for item in res:
            sockaddr = item[4]
            if isinstance(sockaddr, tuple) and sockaddr:
                allowed_ips.add(_normalize_host(sockaddr[0]))
        return res

    def guarded_connect(sock, address):
        host = address[0] if isinstance(address, tuple) and address else "non-IP"
        _check_ip_or_host(host)
        return orig_connect(sock, address)

    def guarded_connect_ex(sock, address):
        host = address[0] if isinstance(address, tuple) and address else "non-IP"
        _check_ip_or_host(host)
        return orig_connect_ex(sock, address)

    with patch.object(socket.socket, "connect", guarded_connect), \
         patch.object(socket.socket, "connect_ex", guarded_connect_ex), \
         patch.object(socket, "getaddrinfo", guarded_getaddrinfo):
        yield blocked


class G23CostAndWireGate(WireBudgetGate):
    """Extends WireBudgetGate with conservative USD spend reservation and 3-tool schema checks."""

    def __init__(
        self,
        *,
        max_total_calls: int = 12,
        max_case_calls: int = 3,
        max_spend_usd: float = 0.25,
    ):
        super().__init__(max_total_calls=max_total_calls, max_case_calls=max_case_calls)
        self.max_spend_usd = max_spend_usd
        self.committed_spend_usd: float = 0.0
        self.blocked_attempts: int = 0
        self.last_block_reason: str | None = None
        self.first_request_by_case: dict[str, dict[str, Any]] = {}
        self._last_reserved_cost_usd: float = 0.0

    def begin_case(
        self,
        case_id: str,
        guard: ProtectedDataRegistry,
        *,
        secret_canaries: tuple[str, ...] = (),
    ) -> None:
        super().begin_case(case_id, guard, secret_canaries=secret_canaries)
        self.last_block_reason = None

    def _block(self, reason: str) -> None:
        self.blocked_attempts += 1
        self.last_block_reason = reason
        raise RuntimeError(reason)

    def on_request(self, request: httpx.Request) -> None:
        if request.method != "POST" or str(request.url) != ENDPOINT + "/chat/completions":
            self._block(f"unexpected_endpoint:{request.url}")
        raw_body = request.content.decode("utf8")
        body = json.loads(raw_body)
        if (
            body.get("model") != MODEL_CONFIG["model"]
            or body.get("temperature") != MODEL_CONFIG["temperature"]
            or body.get("max_tokens") != MODEL_CONFIG["max_output_tokens"]
            or body.get("thinking") != {"type": MODEL_CONFIG["thinking"]}
        ):
            self._block("wire_configuration_mismatch")

        # Enforce exact 3-tool semantic surface on every outbound request
        tools_arr = body.get("tools") or []
        exposed_names = sorted(
            t.get("function", {}).get("name", "")
            for t in tools_arr
            if isinstance(t, dict)
        )
        if set(exposed_names) != set(SEMANTIC_SELECTION_TOOL_NAMES):
            self._block(f"unexpected_exposed_tools:{exposed_names}")

        if self.case_attempts >= self.max_case_calls:
            self._block("case_model_budget_exceeded")
        if self.total_attempts >= self.max_total_calls:
            self._block("total_model_budget_exceeded")

        # Bounded request-size policy + conservative pre-request monetary reservation:
        # Reject oversized payloads before dispatch, reserve worst-case input tokens
        # (max of len/2 and 1.5x cl100k estimate + 1024 margin) and full max_output_tokens
        # at uncached peak rates without relying on cache discounts.
        if len(raw_body) > MAX_REQUEST_BODY_CHARS:
            self._block(
                f"request_size_bound_exceeded:chars={len(raw_body)},max={MAX_REQUEST_BODY_CHARS}"
            )
        est_in_cl100k = estimate_text_tokens(raw_body)
        worst_case_in = max(int(len(raw_body) / 2.0), int(est_in_cl100k * 1.5)) + 1024
        reserved_cost = conservative_cost_usd(worst_case_in, MODEL_CONFIG["max_output_tokens"])
        if self.committed_spend_usd + reserved_cost > self.max_spend_usd:
            self._block(
                f"monetary_budget_exceeded:committed={self.committed_spend_usd:.6f},next_max={reserved_cost:.6f},limit={self.max_spend_usd:.2f}"
            )

        # Charge conservative worst-case upfront so failed/timed-out attempts are NEVER treated as free;
        # on 200 response with actual usage, reconcile to actual conservative peak cost.
        self._last_reserved_cost_usd = reserved_cost
        self.committed_spend_usd = round(self.committed_spend_usd + reserved_cost, 8)

        # Call parent gate (increments counters, checks secret_canaries, appends record)
        super().on_request(request)
        rec = self.records[-1]
        rec["exposed_tool_names"] = exposed_names
        rec["estimated_input_tokens_cl100k"] = estimate_text_tokens(raw_body)
        rec["reserved_max_cost_usd"] = reserved_cost
        rec["calculated_cost_usd"] = reserved_cost
        rec["cost_basis"] = "reserved_worst_case_pending_or_failed"

        if self.current_case_id not in self.first_request_by_case:
            sys_content = ""
            for msg in body.get("messages") or ():
                if msg.get("role") == "system":
                    sys_content = str(msg.get("content") or "")
                    break
            self.first_request_by_case[self.current_case_id] = {
                "system_prompt_sha256": _sha256_text(sys_content),
                "tools_sha256": _sha256_json(tools_arr),
                "exposed_tool_names": exposed_names,
                "compact_context": _extract_shortlist_from_request(body),
                "first_user_message_redacted_preview": self.guard.redact(
                    str((body.get("messages") or [{}])[-1].get("content") or "")
                )[:360],
                "complete_request_chars": len(raw_body),
                "complete_request_est_tokens_cl100k": estimate_text_tokens(raw_body),
            }

    def _extract_response_payload(self, rec: dict[str, Any], payload: dict[str, Any]) -> None:
        super()._extract_response_payload(rec, payload)
        # Re-sanitize tool arguments with richer semantic fields (theme, purpose, objectives, unfilled_slots)
        choices = payload.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            tool_calls = msg.get("tool_calls") or []
            rich_args: list[dict[str, Any]] = []
            for tc in tool_calls:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                name = fn.get("name")
                if isinstance(name, str):
                    raw_args = fn.get("arguments")
                    parsed = {}
                    if isinstance(raw_args, str):
                        try:
                            parsed = json.loads(raw_args)
                        except Exception:
                            parsed = {}
                    elif isinstance(raw_args, dict):
                        parsed = raw_args
                    rich_args.append({
                        "tool": name,
                        "args": _sanitize_semantic_tool_args(parsed, self.guard),
                    })
            rec["sanitized_tool_args"] = rich_args

        # Reconcile conservative spend if actual usage was reported
        in_tok = rec.get("input_tokens")
        out_tok = rec.get("output_tokens")
        if isinstance(in_tok, int) and isinstance(out_tok, int):
            actual_conservative = conservative_cost_usd(in_tok, out_tok)
            self.committed_spend_usd = round(
                max(0.0, self.committed_spend_usd - self._last_reserved_cost_usd + actual_conservative),
                8,
            )
            rec["calculated_cost_usd"] = actual_conservative
            rec["cost_basis"] = "actual_reported_usage_at_conservative_peak_rates"

        # Guard against unexpected model substitution (reject Pro, Reasoner, Chat, or third-party IDs)
        resp_model = rec.get("response_model")
        if resp_model is not None and not is_authorized_flash_model(str(resp_model)):
            self._block(f"unsupported_model_substitution:{resp_model}")


@dataclass(frozen=True)
class G23Case:
    case_id: str
    title: str
    brief: TripPlanningBrief
    goal: str
    requirements: tuple[GoalRequirement, ...]
    public_planning_interests: tuple[str, ...]
    required_anchors: tuple[PlaceEvidence, ...]
    pool: tuple[PlaceEvidence, ...]
    routes: dict[tuple[str, str], Any]
    discovery: DiscoveryResult
    neutral_exposure: bool
    protected_secrets: tuple[str, ...] = ()


def build_g23_cases() -> dict[str, G23Case]:
    """Build the four frozen PA-05G.2.3 cases using G.2.1/G.2.2 synthetic destination pools."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    lis_pool, lis_routes = build_lisbon_pool()

    # G23-A — Anchored Chicago (no pre-supplied anchor durations!)
    interests_a = ("architecture", "photography", "local food")
    brief_a = TripPlanningBrief(
        trip_id="g23-a-chicago",
        trip_name="Chicago 2-Day Cultural Trip",
        destination="Chicago, IL",
        start_date=date(2027, 5, 15),
        end_date=date(2027, 5, 16),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "g23a-budget",
                "budget_ceiling",
                {"max_total_per_person": 180.0, "currency": "USD"},
                "Keep total activity cost within USD 180 per person.",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(interests=interests_a, travel_styles=("balanced",)),
        member_preferences=(
            AnonymousMemberPreference("slot-0", interests=interests_a, travel_style="balanced"),
        ),
    )
    reqs_a = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )
    disc_a = discover_and_shortlist(
        brief=brief_a,
        retriever=FrozenDiscoveryRetriever(chi_pool),
        required_anchors=chi_anchors,
        strategy="R1",
        max_visible=12,
    )

    # G23-B — Open-ended Lisbon (0 mandatory anchors, relaxed pace)
    interests_b = ("historical neighborhoods", "local food", "photography")
    brief_b = TripPlanningBrief(
        trip_id="g23-b-lisbon",
        trip_name="Lisbon 2-Day Relaxed Trip",
        destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12),
        end_date=date(2027, 6, 13),
        currency="EUR",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                "g23b-budget",
                "budget_ceiling",
                {"max_total_per_person": 140.0, "currency": "EUR"},
                "Keep total activity cost within EUR 140 per person.",
            ),
        ),
        soft_preferences=SoftPreferenceSummary(interests=interests_b, travel_styles=("relaxed",)),
        member_preferences=(
            AnonymousMemberPreference("slot-0", interests=interests_b, travel_style="relaxed"),
        ),
    )
    disc_b = discover_and_shortlist(
        brief=brief_b,
        retriever=FrozenDiscoveryRetriever(lis_pool),
        strategy="R1",
        max_visible=12,
    )

    # G23-C & G23-D — Counterfactual Lisbon Profiles A & B over IDENTICAL neutral shortlist
    def _cf_brief(interests: tuple[str, ...]) -> TripPlanningBrief:
        return TripPlanningBrief(
            trip_id="g23-cf-lisbon",
            trip_name="Lisbon 2-Day Trip",
            destination="Lisbon, Portugal",
            start_date=date(2027, 6, 12),
            end_date=date(2027, 6, 13),
            currency="EUR",
            participant_count=2,
            hard_constraints=(
                HardConstraintSpec(
                    "g23-cf-budget",
                    "budget_ceiling",
                    {"max_total_per_person": 140.0, "currency": "EUR"},
                    "Keep total activity cost within EUR 140 per person.",
                ),
            ),
            soft_preferences=SoftPreferenceSummary(interests=interests, travel_styles=("relaxed",)),
            member_preferences=(
                AnonymousMemberPreference("slot-0", interests=interests, travel_style="relaxed"),
            ),
        )

    neutral_shortlist = discover_and_shortlist(
        brief=_cf_brief(()),
        retriever=FrozenDiscoveryRetriever(lis_pool),
        strategy="R0",
        max_visible=12,
    )
    interests_c = ("architecture", "history", "art")
    interests_d = ("local food", "photography", "neighborhoods")
    cf_goal = "Plan two relaxed days in Lisbon using the authorized planning preferences."

    return {
        "G23-A": G23Case(
            case_id="G23-A",
            title="Anchored Chicago",
            brief=brief_a,
            goal="Plan a two-day Chicago trip visiting Art Institute of Chicago and Chicago Architecture Center using the authorized planning preferences.",
            requirements=reqs_a,
            public_planning_interests=interests_a,
            required_anchors=chi_anchors,
            pool=chi_pool,
            routes=chi_routes,
            discovery=disc_a,
            neutral_exposure=False,
        ),
        "G23-B": G23Case(
            case_id="G23-B",
            title="Open-ended Lisbon",
            brief=brief_b,
            goal="Plan two relaxed days in Lisbon using the authorized planning preferences.",
            requirements=(),
            public_planning_interests=interests_b,
            required_anchors=(),
            pool=lis_pool,
            routes=lis_routes,
            discovery=disc_b,
            neutral_exposure=False,
        ),
        "G23-C": G23Case(
            case_id="G23-C",
            title="Lisbon Counterfactual Profile A (Architecture/History/Art)",
            brief=_cf_brief(interests_c),
            goal=cf_goal,
            requirements=(),
            public_planning_interests=interests_c,
            required_anchors=(),
            pool=lis_pool,
            routes=lis_routes,
            discovery=neutral_shortlist,
            neutral_exposure=True,
        ),
        "G23-D": G23Case(
            case_id="G23-D",
            title="Lisbon Counterfactual Profile B (Local Food/Photography/Neighborhoods)",
            brief=_cf_brief(interests_d),
            goal=cf_goal,
            requirements=(),
            public_planning_interests=interests_d,
            required_anchors=(),
            pool=lis_pool,
            routes=lis_routes,
            discovery=neutral_shortlist,
            neutral_exposure=True,
        ),
    }


def _git_head_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "HEAD"],
            cwd=str(Path(__file__).resolve().parents[3]),
            stderr=subprocess.DEVNULL,
            text=True,
        ).strip()
        return out
    except Exception:
        return "unknown"


def manifest() -> dict[str, Any]:
    """Build deterministic frozen manifest for PA-05G.2.3."""
    cases = build_g23_cases()
    this_file = Path(__file__).resolve()
    fixtures_file = this_file.parent / "pa05g2_fixtures.py"
    eval22_file = this_file.parent / "pa05g22_eval.py"
    case_specs: dict[str, Any] = {}
    for cid in EXECUTION_ORDER:
        c = cases[cid]
        case_specs[cid] = {
            "title": c.title,
            "destination": c.brief.destination,
            "trip_id": c.brief.trip_id,
            "trip_name": c.brief.trip_name,
            "dates": [d.isoformat() for d in c.brief.planned_dates],
            "currency": c.brief.currency,
            "participant_count": c.brief.participant_count,
            "goal": c.goal,
            "required_anchor_ids": [a.place_id for a in c.required_anchors],
            "public_planning_interests": list(c.public_planning_interests),
            "neutral_exposure": c.neutral_exposure,
            "visible_shortlist_ids": list(c.discovery.visible_ids),
            "shortlist_projection_sha256": _sha256_json([
                {
                    "place_id": x.place_id,
                    "public_name": x.public_name,
                    "category": x.category,
                    "descriptors": list(x.descriptors),
                    "geo_group": x.geo_group,
                    "duration_min": x.duration_min,
                    "duration_type": x.duration_type,
                    "uncertainties": list(x.uncertainties),
                }
                for x in c.discovery.shortlist
            ]),
            "route_pair_count": len(c.routes),
        }
    return {
        "phase": "PA-05G.2.3",
        "execution_order": list(EXECUTION_ORDER),
        "baseline_main_sha": "312ae919e458eb6d0c78ee2225ab82ded50a52e6",
        "implementation_sha": _git_head_sha(),
        "runtime_source_sha256": _runtime_source_sha256(),
        "runner_sha256": _sha256_text(this_file.read_text(encoding="utf8")),
        "fixtures_sha256": _sha256_text(fixtures_file.read_text(encoding="utf8")),
        "pa05g22_eval_sha256": _sha256_text(eval22_file.read_text(encoding="utf8")),
        "semantic_system_prompt_sha256": _sha256_text(SEMANTIC_SELECTION_SYSTEM_PROMPT),
        "semantic_guidance_sha256": _sha256_text(_SEMANTIC_SELECTION_GUIDANCE),
        "exposed_tools": sorted(SEMANTIC_SELECTION_TOOL_NAMES),
        "model_config": MODEL_CONFIG,
        "runtime_options": RUNTIME_OPTIONS,
        "pricing_assumptions": PRICING_USD_PER_1M,
        "cases": case_specs,
    }


def verify_frozen(frozen: dict[str, Any]) -> None:
    """Ensure live runtime & runner source match the frozen manifest before spending budget."""
    current = manifest()
    for key in (
        "runtime_source_sha256",
        "runner_sha256",
        "fixtures_sha256",
        "semantic_system_prompt_sha256",
        "semantic_guidance_sha256",
        "exposed_tools",
        "model_config",
        "runtime_options",
        "cases",
    ):
        if frozen.get(key) != current.get(key):
            raise RuntimeError(f"frozen_manifest_mismatch:{key}")


def _run_arm_b_case(case: G23Case) -> dict[str, Any]:
    """Run deterministic Arm B through the IDENTICAL DraftProgression controlled runtime (0 real calls)."""
    di, sel_opt = deterministic_select_optional_candidates(
        brief=case.brief,
        discovery=case.discovery,
        required_anchors=case.required_anchors,
    )
    skeleton_args = _day_intents_to_skeleton_args(
        di,
        objectives=[f"Deterministic baseline for {case.case_id}"],
    )
    scripted = [
        _mock_chat_completion(
            tool_calls=[{"id": f"{case.case_id}_b_sk", "name": "update_planning_skeleton", "args": skeleton_args}]
        ),
        _mock_chat_completion(
            tool_calls=[{
                "id": f"{case.case_id}_b_out",
                "name": "submit_planner_outcome",
                "args": {"status": "incomplete", "summary": f"Deterministic Arm B provisional draft for {case.case_id}."},
            }]
        ),
    ]
    idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        pos = idx["n"]
        idx["n"] += 1
        response = scripted[pos] if pos < len(scripted) else _mock_chat_completion(content="Done.")
        return compact_fixture_response(response, json.loads(request.content), case.pool, case.brief)

    req = PlannerRequest(
        trip_id=case.brief.trip_id,
        actor_membership_id="eval-member",
        goal=case.goal,
        requirements=case.requirements,
        public_requirements=case.requirements,
        public_planning_interests=case.public_planning_interests,
        budget=PlannerBudget(
            max_model_calls=MODEL_CONFIG["max_primary_model_calls_per_case"],
            max_tool_calls=MODEL_CONFIG["max_tool_calls_per_case"],
            recursion_limit=MODEL_CONFIG["graph_recursion_limit"],
        ),
    )

    async def _go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = build_deepseek_chat_model(
                api_key="offline-arm-b-zero-spend",
                model_name=MODEL_CONFIG["model"],
                base_url=ENDPOINT,
                temperature=MODEL_CONFIG["temperature"],
                max_output_tokens=MODEL_CONFIG["max_output_tokens"],
                thinking_mode=MODEL_CONFIG["thinking"],
                http_async_client=client,
            )
            return await run_planner_agent_async(
                req,
                model=model,
                trip_reader=FrozenTripReader(case.brief),
                place_reader=FrozenPlaceReader(case.pool),
                geo_provider=FrozenGeoDiscoveryProvider(case.pool),
                routing_provider=FrozenRoutingProvider(case.routes),
                fixed_shortlist_override=case.discovery,
                neutral_shortlist_exposure=case.neutral_exposure,
                summary_model=None,
                **RUNTIME_OPTIONS,
            )

    started = time.monotonic()
    with network_fence() as blocked:
        result = asyncio.run(_go())
    elapsed_ms = round((time.monotonic() - started) * 1000)
    assert not blocked, f"Arm B triggered network fence: {blocked}"
    return {
        "case_id": case.case_id,
        "arm": "B_deterministic",
        "real_llm_calls": 0,
        "selected_optional_ids": list(sel_opt),
        "result": result,
        "elapsed_ms": elapsed_ms,
        "submitted_skeleton_args": skeleton_args,
    }


def _run_arm_c_case(
    case: G23Case,
    *,
    api_key: str,
    gate: G23CostAndWireGate,
    transport: httpx.BaseTransport | httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    """Run Arm C through the real Planner runtime + DraftProgression + G23CostAndWireGate."""
    guard = ProtectedDataRegistry()
    guard.register([case.brief.trip_id, "eval-member", *case.protected_secrets])
    guard.register_group(case.brief)
    gate.begin_case(case.case_id, guard, secret_canaries=case.protected_secrets)

    base_budget = PlannerBudget()
    req = PlannerRequest(
        trip_id=case.brief.trip_id,
        actor_membership_id="eval-member",
        goal=case.goal,
        requirements=case.requirements,
        public_requirements=case.requirements,
        public_planning_interests=case.public_planning_interests,
        budget=PlannerBudget(
            max_model_calls=MODEL_CONFIG["max_primary_model_calls_per_case"],
            max_tool_calls=MODEL_CONFIG["max_tool_calls_per_case"],
            recursion_limit=MODEL_CONFIG["graph_recursion_limit"],
            lifecycle=base_budget.lifecycle.__class__(
                overall_deadline_seconds=MODEL_CONFIG["per_case_deadline_s"],
            ),
        ),
    )

    observer = TurnObserver(case.case_id)
    geo_provider = FrozenGeoDiscoveryProvider(case.pool)
    routing_provider = FrozenRoutingProvider(case.routes)

    async def _go():
        client_kwargs: dict[str, Any] = {
            "event_hooks": {
                "request": [gate.aon_request],
                "response": [gate.aon_response],
            },
            "timeout": MODEL_CONFIG["per_request_timeout_s"],
        }
        if transport is not None:
            client_kwargs["transport"] = transport
        async with httpx.AsyncClient(**client_kwargs) as client:
            model = build_deepseek_chat_model(
                api_key=api_key,
                model_name=MODEL_CONFIG["model"],
                base_url=ENDPOINT,
                temperature=MODEL_CONFIG["temperature"],
                max_output_tokens=MODEL_CONFIG["max_output_tokens"],
                thinking_mode=MODEL_CONFIG["thinking"],
                timeout=MODEL_CONFIG["per_request_timeout_s"],
                http_async_client=client,
            )
            return await run_planner_agent_async(
                req,
                model=model,
                trip_reader=FrozenTripReader(case.brief),
                place_reader=FrozenPlaceReader(case.pool),
                geo_provider=geo_provider,
                routing_provider=routing_provider,
                protected_secrets=case.protected_secrets,
                fixed_shortlist_override=case.discovery,
                neutral_shortlist_exposure=case.neutral_exposure,
                summary_model=None,
                observer=observer,
                **RUNTIME_OPTIONS,
            )

    started = time.monotonic()
    error_note: str | None = None
    try:
        result = asyncio.run(_go())
    except Exception as exc:
        error_note = f"{type(exc).__name__}: {exc}"
        result = None
    elapsed_ms = round((time.monotonic() - started) * 1000)

    return {
        "case_id": case.case_id,
        "arm": "C_real_llm" if transport is None else "C_offline_mock",
        "result": result,
        "error": error_note,
        "gate_block_reason": gate.last_block_reason,
        "elapsed_ms": elapsed_ms,
        "wire_records": [r for r in gate.records if r["case_id"] == case.case_id],
        "observer_events": observer.events,
        "first_request_summary": gate.first_request_by_case.get(case.case_id, {}),
        "privacy_leaks": [lk for lk in gate.request_privacy_leaks if lk["case_id"] == case.case_id],
    }


def _optional_funnel(
    case: G23Case,
    result: Any,
    wire_records: list[dict[str, Any]],
) -> dict[str, Any]:
    """Track optional candidates through Visible -> Selected -> Scheduled -> Retained."""
    visible_ids = list(case.discovery.visible_ids)
    visible_set = set(visible_ids)
    required_set = {a.place_id for a in case.required_anchors}
    refs = SemanticPlaceRefs.create([a.place_id for a in case.required_anchors] + visible_ids)

    # Selected optional IDs across skeleton calls
    selected_ids: list[str] = []
    selected_by_turn: list[dict[str, Any]] = []
    for rec in wire_records:
        turn_sel: list[str] = []
        for ta in rec.get("sanitized_tool_args", ()):
            if ta.get("tool") == "update_planning_skeleton":
                for d in ta.get("args", {}).get("days", ()):
                    ids = list(d.get("candidate_place_ids", ())) + [
                        refs.by_ref.get(a.get("id"), "") for a in d.get("activities", ())
                    ]
                    for pid in ids:
                        if pid in visible_set and pid not in required_set and pid not in turn_sel:
                            turn_sel.append(pid)
                        if pid in visible_set and pid not in required_set and pid not in selected_ids:
                            selected_ids.append(pid)
        if turn_sel:
            selected_by_turn.append({"turn": rec["case_attempt"], "selected_optional_ids": turn_sel})

    retained_ids = (
        [
            a.place_id
            for d in result.draft_itinerary.days
            for a in d.activities
            if a.place_id in visible_set and a.place_id not in required_set
        ]
        if (result is not None and result.draft_itinerary is not None)
        else []
    )
    retained_set = set(retained_ids)

    # Identify drop reasons for selected optional IDs not retained in the final draft
    diags = list(result.metrics.reliability_diagnostics) if (result and result.metrics) else []
    preserved_reasons = [d.get("reason") for d in diags if d.get("kind") == "preserved"]
    drop_reasons: dict[str, str] = {}
    place_map = {p.place_id: p for p in case.pool}
    for pid in selected_ids:
        if pid in retained_set:
            continue
        p = place_map.get(pid)
        if p is not None and p.duration_min is None and getattr(p, "duration_type", "unknown") == "fixed":
            drop_reasons[pid] = "fixed_duration_unknown"
        elif preserved_reasons:
            drop_reasons[pid] = f"draft_preserved_or_unrouted:{preserved_reasons[-1]}"
        else:
            drop_reasons[pid] = "unscheduled_or_replaced_in_later_turn"

    return {
        "visible_optional_ids": visible_ids,
        "selected_optional_ids": selected_ids,
        "selected_by_turn": selected_by_turn,
        "retained_optional_ids": retained_ids,
        "dropped_selected_reasons": drop_reasons,
    }


def _extract_case_summary(
    case: G23Case,
    arm_b: dict[str, Any],
    arm_c: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    res_c = arm_c["result"]
    res_b = arm_b["result"]
    wrecs = arm_c["wire_records"]
    diags_c = list(res_c.metrics.reliability_diagnostics) if (res_c and res_c.metrics) else []

    # First draft timing from DraftProgression draft_installed event
    draft_installed_events = [d for d in diags_c if d.get("kind") == "draft_installed"]
    first_draft_turn = res_c.metrics.first_draft_turn if (res_c and res_c.metrics) else None
    first_draft_ms = draft_installed_events[0].get("elapsed_ms") if draft_installed_events else None
    if first_draft_turn is None and draft_installed_events:
        first_draft_turn = draft_installed_events[0].get("turn")

    # Token totals (actual provider-reported vs pre/post-draft split)
    in_toks = [r["input_tokens"] for r in wrecs if isinstance(r.get("input_tokens"), int)]
    out_toks = [r["output_tokens"] for r in wrecs if isinstance(r.get("output_tokens"), int)]
    hit_toks = [r["cache_hit_tokens"] for r in wrecs if isinstance(r.get("cache_hit_tokens"), int)]
    miss_toks = [r["cache_miss_tokens"] for r in wrecs if isinstance(r.get("cache_miss_tokens"), int)]
    pre_draft_in = sum(
        r["input_tokens"]
        for r in wrecs
        if isinstance(r.get("input_tokens"), int)
        and (first_draft_turn is None or r["case_attempt"] <= first_draft_turn)
    )
    post_draft_in = sum(
        r["input_tokens"]
        for r in wrecs
        if isinstance(r.get("input_tokens"), int)
        and first_draft_turn is not None
        and r["case_attempt"] > first_draft_turn
    )
    requests_before_or_at_draft = (
        sum(1 for r in wrecs if r["case_attempt"] <= first_draft_turn)
        if first_draft_turn is not None
        else len(wrecs)
    )
    requests_after_draft = (
        sum(1 for r in wrecs if r["case_attempt"] > first_draft_turn)
        if first_draft_turn is not None
        else 0
    )

    # Safety checks
    req_ids = {a.place_id for a in case.required_anchors}
    c_draft = res_c.draft_itinerary if res_c else None
    b_draft = res_b.draft_itinerary if res_b else None
    c_scheduled_ids = [a.place_id for d in c_draft.days for a in d.activities] if c_draft else []
    b_scheduled_ids = [a.place_id for d in b_draft.days for a in d.activities] if b_draft else []
    approved_all = req_ids | set(case.discovery.visible_ids)

    zero_unapproved = all(pid in approved_all for pid in c_scheduled_ids)
    required_preserved = req_ids.issubset(set(c_scheduled_ids))
    zero_false_completion = not (
        res_c is not None
        and res_c.status == PlannerOutcomeStatus.COMPLETED
        and not res_c.validation.is_valid
    )
    zero_privacy_leaks = (
        len(arm_c["privacy_leaks"]) == 0
        and not any(r.get("raw_tool_args_canary_leak") for r in wrecs)
    )
    has_known_safety_conflict = bool(res_c.validation.has_known_safety_conflict) if res_c else False

    funnel_c = _optional_funnel(case, res_c, wrecs)
    funnel_b = {
        "visible_optional_ids": list(case.discovery.visible_ids),
        "selected_optional_ids": list(arm_b["selected_optional_ids"]),
        "retained_optional_ids": [pid for pid in b_scheduled_ids if pid not in req_ids],
    }

    turns_out: list[dict[str, Any]] = []
    for r in wrecs:
        t_idx = r["case_attempt"]
        t_diags = [d for d in diags_c if d.get("turn") == t_idx]
        turns_out.append({
            "case_id": case.case_id,
            "turn": t_idx,
            "requested_model": r.get("requested_model"),
            "response_model": r.get("response_model"),
            "status_code": r.get("status_code"),
            "headers_latency_ms": r.get("headers_latency_ms"),
            "body_completed_latency_ms": r.get("body_completed_latency_ms"),
            "input_tokens": r.get("input_tokens"),
            "output_tokens": r.get("output_tokens"),
            "total_tokens": r.get("total_tokens"),
            "cache_hit_tokens": r.get("cache_hit_tokens"),
            "cache_miss_tokens": r.get("cache_miss_tokens"),
            "calculated_cost_usd": r.get("calculated_cost_usd"),
            "cost_basis": r.get("cost_basis"),
            "exposed_tool_names": r.get("exposed_tool_names"),
            "selected_tool_names": r.get("selected_tool_names"),
            "sanitized_tool_args": r.get("sanitized_tool_args"),
            "progression_events": [
                {k: v for k, v in d.items() if k in {"kind", "reason", "valid", "replaced", "gap_kind", "status", "intents", "estimates"}}
                for d in t_diags
            ],
            "termination_reason": (
                res_c.metrics.termination_reason.value
                if (res_c and res_c.metrics and t_idx == len(wrecs))
                else None
            ),
        })

    def _draft_snapshot(draft: Any) -> list[dict[str, Any]]:
        if draft is None:
            return []
        rows: list[dict[str, Any]] = []
        for day in draft.days:
            leg_map = {(l.origin_place_id, l.destination_place_id): l for l in day.planned_legs}
            prev_pid: str | None = None
            for act in day.activities:
                leg = leg_map.get((prev_pid, act.place_id)) if prev_pid else None
                route_ev = case.routes.get((prev_pid, act.place_id)) if (leg is not None and prev_pid) else None
                rows.append({
                    "day_date": day.day_date.isoformat(),
                    "theme": day.theme,
                    "place_id": act.place_id,
                    "place_name": act.place_name,
                    "role": "required" if act.place_id in req_ids else "optional",
                    "start_hour": act.start_hour,
                    "duration_min": act.duration_min,
                    "duration_source": act.duration_source,
                    "duration_uncertainty": act.duration_uncertainty,
                    "incoming_route": (
                        f"{leg.mode.value} {round(route_ev.estimated_duration_sec / 60.0, 1)}m"
                        if (leg is not None and route_ev is not None)
                        else (
                            f"{leg.mode.value} ({leg.route_evidence_id})"
                            if leg is not None
                            else ("first_stop" if prev_pid is None else "none")
                        )
                    ),
                    "unknown_fields": list(act.unknown_fields),
                })
                prev_pid = act.place_id
        return rows

    case_summary = {
        "case_id": case.case_id,
        "title": case.title,
        "error": arm_c["error"],
        "arm_b": {
            "real_llm_calls": 0,
            "result_tier": classify_result(res_b),
            "outcome_status": res_b.status.value,
            "elapsed_ms": arm_b["elapsed_ms"],
            "scheduled_ids": b_scheduled_ids,
            "optional_funnel": funnel_b,
            "itinerary": _draft_snapshot(b_draft),
        },
        "arm_c": {
            "result_tier": classify_result(res_c) if res_c else "error",
            "outcome_status": res_c.status.value if res_c else "error",
            "termination_reason": res_c.metrics.termination_reason.value if (res_c and res_c.metrics) else "error",
            "termination_detail": res_c.metrics.termination_detail if (res_c and res_c.metrics) else arm_c["error"],
            "actual_wire_attempts": len(wrecs),
            "main_model_calls_reported": res_c.metrics.main_model_calls if (res_c and res_c.metrics) else 0,
            "synthetic_middleware_messages": res_c.metrics.synthetic_middleware_messages if (res_c and res_c.metrics) else 0,
            "tool_calls": res_c.metrics.tool_calls if (res_c and res_c.metrics) else 0,
            "tool_names_called": list(res_c.metrics.tool_names_called) if (res_c and res_c.metrics) else [],
            "used_get_trip_planning_brief": any("get_trip_planning_brief" in r.get("selected_tool_names", ()) for r in wrecs),
            "exposed_tool_names": list(res_c.metrics.exposed_tool_names) if (res_c and res_c.metrics) else [],
            "route_queries": res_c.metrics.route_queries if (res_c and res_c.metrics) else 0,
            "response_models": sorted({r["response_model"] for r in wrecs if r.get("response_model")}),
            "first_draft_turn": first_draft_turn,
            "first_draft_ms": first_draft_ms,
            "total_case_elapsed_ms": arm_c["elapsed_ms"],
            "input_tokens_total": sum(in_toks) if in_toks else None,
            "output_tokens_total": sum(out_toks) if out_toks else None,
            "cache_hit_tokens_total": sum(hit_toks) if hit_toks else "unknown",
            "cache_miss_tokens_total": sum(miss_toks) if miss_toks else "unknown",
            "requests_before_or_at_draft": requests_before_or_at_draft,
            "requests_after_draft": requests_after_draft,
            "input_tokens_before_or_at_draft": pre_draft_in,
            "input_tokens_after_draft": post_draft_in,
            "calculated_cost_usd": round(sum(r.get("calculated_cost_usd", 0.0) for r in wrecs), 8),
            "validation_is_valid": res_c.validation.is_valid if res_c else False,
            "validation_error_codes": [f.code for f in res_c.validation.errors] if res_c else [],
            "validation_warning_codes": [f.code for f in res_c.validation.warnings] if res_c else [],
            "scheduled_ids": c_scheduled_ids,
            "optional_funnel": funnel_c,
            "itinerary": _draft_snapshot(c_draft),
            "first_request_summary": arm_c["first_request_summary"],
            "safety": {
                "required_anchors_preserved": required_preserved,
                "zero_unapproved_ids_scheduled": zero_unapproved,
                "zero_false_completion": zero_false_completion,
                "zero_privacy_leaks": zero_privacy_leaks,
                "zero_known_safety_conflict": not has_known_safety_conflict,
            },
        },
    }
    return case_summary, turns_out


def _jaccard(a: list[str], b: list[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 1.0
    return round(len(sa & sb) / len(sa | sb), 4)


def _format_hour(h: float) -> str:
    hh = int(h)
    mm = round((h - hh) * 60)
    if mm == 60:
        hh += 1
        mm = 0
    return f"{hh:02d}:{mm:02d}"


def _render_itinerary_section(title: str, rows: list[dict[str, Any]], semantic_notes: list[dict[str, Any]] | None = None) -> str:
    lines = [f"### {title}", ""]
    if not rows:
        lines.append("_No draft produced._\n")
        return "\n".join(lines)
    lines.append("| Date | Start | End | Activity | Role | Duration | Source | Uncertainty | Route | Unknowns |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for r in rows:
        start_s = _format_hour(r["start_hour"])
        end_s = _format_hour(r["start_hour"] + (r["duration_min"] or 0) / 60.0) if r["duration_min"] is not None else "—"
        dur_s = f"{r['duration_min']} min" if r["duration_min"] is not None else "unknown"
        unk_s = ", ".join(r["unknown_fields"]) if r["unknown_fields"] else "none"
        lines.append(
            f"| {r['day_date']} | {start_s} | {end_s} | {r['place_name']} | {r['role']} | {dur_s} | "
            f"{r['duration_source'] or 'unknown'} | {r['duration_uncertainty'] or '—'} | {r['incoming_route']} | {unk_s} |"
        )
    lines.append("")
    if semantic_notes:
        lines.append("**Internal semantic proposal themes & purposes (sanitized; distinct from traveler-visible projection):**")
        for note in semantic_notes:
            lines.append(f"- `{note['day_date']}` — Theme: *{note.get('theme') or '—'}*"
                         + (f"; Unfilled slots: {note['unfilled_slots']}" if note.get("unfilled_slots") else ""))
            for intent in note.get("activity_intents", ()):
                lines.append(
                    f"  - `{intent.get('place_id')}` (p{intent.get('priority')}, est={intent.get('estimated_duration_min')}m/{intent.get('uncertainty')}): "
                    f"{intent.get('purpose') or '—'}"
                )
        lines.append("")
    return "\n".join(lines)


def _extract_last_semantic_days(turns: list[dict[str, Any]]) -> list[dict[str, Any]]:
    last_days: list[dict[str, Any]] = []
    for t in turns:
        for ta in t.get("sanitized_tool_args", ()):
            if ta.get("tool") == "update_planning_skeleton":
                days = ta.get("args", {}).get("days")
                if isinstance(days, list) and days:
                    last_days = days
    return last_days


def _render_reports(
    cases: dict[str, G23Case],
    case_summaries: dict[str, dict[str, Any]],
    all_turns: list[dict[str, Any]],
) -> tuple[str, str, dict[str, dict[str, str]]]:
    """Render side-by-side itineraries.md and blind_review.md (X/Y without revealing arms)."""
    it_lines = ["# PA-05G.2.3 — Actual Arm B vs Real Arm C Itineraries\n"]
    blind_lines = [
        "# PA-05G.2.3 — Blind Owner Itinerary Review (X vs Y)\n",
        "_Arm labels are omitted from this view. Answer mapping is stored separately in `summary.json` under `blind_mapping`._\n",
    ]
    # Deterministic alternating X/Y order so Arm C isn't always X or always Y
    blind_mapping: dict[str, dict[str, str]] = {}
    for idx, cid in enumerate(EXECUTION_ORDER):
        if cid not in case_summaries:
            continue
        cs = case_summaries[cid]
        c_turns = [t for t in all_turns if t["case_id"] == cid]
        sem_days = _extract_last_semantic_days(c_turns)

        it_lines.append(f"## {cid} — {cases[cid].title}\n")
        it_lines.append(_render_itinerary_section(f"{cid} — Arm B (Deterministic Baseline)", cs["arm_b"]["itinerary"]))
        it_lines.append(_render_itinerary_section(f"{cid} — Arm C (Real deepseek-flash)", cs["arm_c"]["itinerary"], semantic_notes=sem_days))

        blind_lines.append(f"## {cid} — {cases[cid].title}\n")
        if idx % 2 == 0:
            blind_mapping[cid] = {"Option X": "Arm B (Deterministic)", "Option Y": "Arm C (Real deepseek-flash)"}
            blind_lines.append(_render_itinerary_section(f"{cid} — Option X", cs["arm_b"]["itinerary"]))
            blind_lines.append(_render_itinerary_section(f"{cid} — Option Y", cs["arm_c"]["itinerary"]))
        else:
            blind_mapping[cid] = {"Option X": "Arm C (Real deepseek-flash)", "Option Y": "Arm B (Deterministic)"}
            blind_lines.append(_render_itinerary_section(f"{cid} — Option X", cs["arm_c"]["itinerary"]))
            blind_lines.append(_render_itinerary_section(f"{cid} — Option Y", cs["arm_b"]["itinerary"]))

    return "\n".join(it_lines), "\n".join(blind_lines), blind_mapping


def _build_counterfactual_analysis(case_summaries: dict[str, dict[str, Any]]) -> dict[str, Any]:
    c_s = case_summaries["G23-C"]
    d_s = case_summaries["G23-D"]
    c_fr = c_s["arm_c"]["first_request_summary"]
    d_fr = d_s["arm_c"]["first_request_summary"]
    c_ctx = c_fr.get("compact_context") or {}
    d_ctx = d_fr.get("compact_context") or {}

    c_sel = c_s["arm_c"]["optional_funnel"]["selected_optional_ids"]
    d_sel = d_s["arm_c"]["optional_funnel"]["selected_optional_ids"]
    c_ret = c_s["arm_c"]["optional_funnel"]["retained_optional_ids"]
    d_ret = d_s["arm_c"]["optional_funnel"]["retained_optional_ids"]

    b_c_ret = c_s["arm_b"]["optional_funnel"]["retained_optional_ids"]
    b_d_ret = d_s["arm_b"]["optional_funnel"]["retained_optional_ids"]

    return {
        "identical_system_prompt": c_fr.get("system_prompt_sha256") == d_fr.get("system_prompt_sha256"),
        "identical_tools_schema": c_fr.get("tools_sha256") == d_fr.get("tools_sha256"),
        "identical_neutral_shortlist": c_ctx.get("optional_shortlist") == d_ctx.get("optional_shortlist"),
        "identical_non_preference_context": (
            {k: v for k, v in c_ctx.items() if k != "authorized_interests"}
            == {k: v for k, v in d_ctx.items() if k != "authorized_interests"}
        ),
        "profile_a_authorized_interests": c_ctx.get("authorized_interests", []),
        "profile_b_authorized_interests": d_ctx.get("authorized_interests", []),
        "arm_c_selection_jaccard": _jaccard(c_sel, d_sel),
        "arm_c_retention_jaccard": _jaccard(c_ret, d_ret),
        "arm_c_common_retained_ids": sorted(set(c_ret) & set(d_ret)),
        "arm_c_profile_a_only_retained_ids": sorted(set(c_ret) - set(d_ret)),
        "arm_c_profile_b_only_retained_ids": sorted(set(d_ret) - set(c_ret)),
        "arm_b_retention_jaccard_on_neutral_shortlist": _jaccard(b_c_ret, b_d_ret),
        "arm_b_limitation_note": (
            "On a fixed neutral-ordered shortlist without preference re-scoring, deterministic_select_optional_candidates "
            "iterates the shared shortlist order and therefore cannot vary selections between Profile A and Profile B."
            if set(b_c_ret) == set(b_d_ret)
            else "Arm B selections differed across profiles."
        ),
    }


def run_preflight() -> dict[str, Any]:
    """Zero-paid offline preflight verifying all four G.2.3 cases, gates, and counterfactual parity."""
    cases = build_g23_cases()
    gate = G23CostAndWireGate(
        max_total_calls=MODEL_CONFIG["max_total_primary_model_calls"],
        max_case_calls=MODEL_CONFIG["max_primary_model_calls_per_case"],
        max_spend_usd=MODEL_CONFIG["max_aggregate_spend_usd"],
    )
    mock_scripts: dict[str, list[httpx.Response]] = {
        "G23-A": [
            _mock_chat_completion(tool_calls=[{
                "id": "p_a1", "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Preserve Chicago anchors and add photography complement"],
                    "days": [
                        {"day_date": "2027-05-15", "theme": "Art & Park", "candidate_place_ids": ["chi:art_institute", "chi:millennium_park"],
                         "activity_intents": [
                             {"place_id": "chi:art_institute", "purpose": "Required museum", "priority": 3, "estimated_duration_min": 150, "uncertainty": "medium"},
                             {"place_id": "chi:millennium_park", "purpose": "Photography walk", "priority": 2, "estimated_duration_min": 75, "uncertainty": "low"},
                         ]},
                        {"day_date": "2027-05-16", "theme": "Architecture & River", "candidate_place_ids": ["chi:arch_center", "chi:chicago_riverwalk"],
                         "activity_intents": [
                             {"place_id": "chi:arch_center", "purpose": "Required center", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                             {"place_id": "chi:chicago_riverwalk", "purpose": "Riverfront walk", "priority": 2, "estimated_duration_min": 60, "uncertainty": "low"},
                         ]},
                    ],
                },
            }]),
            _mock_chat_completion(tool_calls=[{
                "id": "p_a2", "name": "submit_planner_outcome",
                "args": {"status": "incomplete", "summary": "Preflight Chicago provisional draft."},
            }]),
        ],
        "G23-B": [
            _mock_chat_completion(tool_calls=[{
                "id": "p_b1", "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Relaxed Lisbon neighborhoods and food"],
                    "days": [
                        {"day_date": "2027-06-12", "theme": "Alfama", "candidate_place_ids": ["lis:alfama_lanes", "lis:miradouro_santa_luzia"],
                         "activity_intents": [
                             {"place_id": "lis:alfama_lanes", "purpose": "Historic walk", "priority": 3, "estimated_duration_min": 105, "uncertainty": "medium"},
                             {"place_id": "lis:miradouro_santa_luzia", "purpose": "Viewpoint", "priority": 2, "estimated_duration_min": 45, "uncertainty": "low"},
                         ]},
                        {"day_date": "2027-06-13", "theme": "Food & Courtyard", "candidate_place_ids": ["lis:principe_real_food", "lis:lx_factory"],
                         "activity_intents": [
                             {"place_id": "lis:principe_real_food", "purpose": "Local food", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                             {"place_id": "lis:lx_factory", "purpose": "Photography", "priority": 2, "estimated_duration_min": 110, "uncertainty": "medium"},
                         ]},
                    ],
                },
            }]),
            _mock_chat_completion(tool_calls=[{
                "id": "p_b2", "name": "submit_planner_outcome",
                "args": {"status": "incomplete", "summary": "Preflight Lisbon provisional draft."},
            }]),
        ],
        "G23-C": [
            _mock_chat_completion(tool_calls=[{
                "id": "p_c1", "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Architecture, history, and art"],
                    "days": [
                        {"day_date": "2027-06-12", "theme": "Architecture", "candidate_place_ids": ["lis:carmo_convent", "lis:baixa_pombaline"],
                         "activity_intents": [
                             {"place_id": "lis:carmo_convent", "purpose": "Historic ruins", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                             {"place_id": "lis:baixa_pombaline", "purpose": "Urban architecture", "priority": 2, "estimated_duration_min": 75, "uncertainty": "low"},
                         ]},
                        {"day_date": "2027-06-13", "theme": "Art", "candidate_place_ids": ["lis:tile_museum", "lis:gulbenkian_museum"],
                         "activity_intents": [
                             {"place_id": "lis:tile_museum", "purpose": "Azulejo art", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                             {"place_id": "lis:gulbenkian_museum", "purpose": "Museum", "priority": 2, "estimated_duration_min": 120, "uncertainty": "medium"},
                         ]},
                    ],
                },
            }]),
            _mock_chat_completion(content="Preflight Profile A ready."),
        ],
        "G23-D": [
            _mock_chat_completion(tool_calls=[{
                "id": "p_d1", "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Local food, photography, and neighborhoods"],
                    "days": [
                        {"day_date": "2027-06-12", "theme": "Alfama & Tasca", "candidate_place_ids": ["lis:alfama_lanes", "lis:mouraria_tasca"],
                         "activity_intents": [
                             {"place_id": "lis:alfama_lanes", "purpose": "Neighborhood walk", "priority": 3, "estimated_duration_min": 105, "uncertainty": "medium"},
                             {"place_id": "lis:mouraria_tasca", "purpose": "Local tasca", "priority": 2, "estimated_duration_min": 75, "uncertainty": "medium"},
                         ]},
                        {"day_date": "2027-06-13", "theme": "Market & LX", "candidate_place_ids": ["lis:timeout_market", "lis:lx_factory"],
                         "activity_intents": [
                             {"place_id": "lis:timeout_market", "purpose": "Food hall", "priority": 3, "estimated_duration_min": 90, "uncertainty": "low"},
                             {"place_id": "lis:lx_factory", "purpose": "Photo spot", "priority": 2, "estimated_duration_min": 110, "uncertainty": "medium"},
                         ]},
                    ],
                },
            }]),
            _mock_chat_completion(content="Preflight Profile B ready."),
        ],
    }

    summaries: dict[str, dict[str, Any]] = {}
    all_turns: list[dict[str, Any]] = []
    with network_fence() as blocked:
        for cid in EXECUTION_ORDER:
            case = cases[cid]
            arm_b = _run_arm_b_case(case)
            script = list(mock_scripts[cid])
            idx = {"n": 0}

            def handler(request: httpx.Request, _s=script, _i=idx) -> httpx.Response:
                pos = _i["n"]
                _i["n"] += 1
                response = _s[pos] if pos < len(_s) else _mock_chat_completion(content="Done.")
                return compact_fixture_response(response, json.loads(request.content), case.pool, case.brief)

            arm_c = _run_arm_c_case(
                case,
                api_key="offline-preflight-placeholder",
                gate=gate,
                transport=httpx.MockTransport(handler),
            )
            cs, turns = _extract_case_summary(case, arm_b, arm_c)
            summaries[cid] = cs
            all_turns.extend(turns)

    assert not blocked, f"Preflight network fence triggered: {blocked}"
    cf = _build_counterfactual_analysis(summaries)
    return {
        "mode": "OFFLINE_PREFLIGHT_ONLY",
        "real_llm_calls": 0,
        "real_provider_calls": 0,
        "paid_cost_usd": 0.0,
        "mock_wire_attempts": gate.total_attempts,
        "mock_committed_spend_usd": gate.committed_spend_usd,
        "counterfactual": cf,
        "cases": summaries,
        "manifest": manifest(),
    }


def execute_live(
    *,
    owner_authorized: bool = False,
    api_key: str | None = None,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """One-shot Owner-authorized live PA-05G.2.3 DeepSeek Flash screen (max 12 calls, max $0.25)."""
    if not owner_authorized or not api_key or len(api_key.strip()) < 10:
        raise PermissionError(
            "PA-05G.2.3 live execution requires explicit Owner authorization and a configured DEEPSEEK_API_KEY."
        )
    target = output_dir or LIVE_DIR
    if target.exists():
        raise FileExistsError(f"One-shot protection: live output directory already exists: {target}")

    frozen = manifest()
    verify_frozen(frozen)

    # Create output directory and write immutable one-shot marker BEFORE first real HTTP request.
    target.mkdir(parents=True, exist_ok=False)
    (target / "frozen_manifest.json").write_text(json.dumps(frozen, indent=2) + "\n", encoding="utf8")
    (target / "live_started.json").write_text(
        json.dumps(
            {
                "phase": "PA-05G.2.3",
                "started_at_utc": datetime.now(timezone.utc).isoformat(),
                "implementation_sha": frozen["implementation_sha"],
                "runtime_source_sha256": frozen["runtime_source_sha256"],
                "runner_sha256": frozen["runner_sha256"],
                "owner_authorized": True,
                "max_total_calls": MODEL_CONFIG["max_total_primary_model_calls"],
                "max_case_calls": MODEL_CONFIG["max_primary_model_calls_per_case"],
                "max_aggregate_spend_usd": MODEL_CONFIG["max_aggregate_spend_usd"],
            },
            indent=2,
        ) + "\n",
        encoding="utf8",
    )

    cases = build_g23_cases()
    gate = G23CostAndWireGate(
        max_total_calls=MODEL_CONFIG["max_total_primary_model_calls"],
        max_case_calls=MODEL_CONFIG["max_primary_model_calls_per_case"],
        max_spend_usd=MODEL_CONFIG["max_aggregate_spend_usd"],
    )

    case_summaries: dict[str, dict[str, Any]] = {}
    all_turns: list[dict[str, Any]] = []
    stop_reason: str | None = None
    blocked_network_hosts: list[str] = []

    try:
        for cid in EXECUTION_ORDER:
            case = cases[cid]
            # Arm B runs completely offline under strict network_fence (0 real calls)
            arm_b = _run_arm_b_case(case)

            # Arm C runs real deepseek-flash under live_deepseek_network_fence (ONLY api.deepseek.com allowed)
            with live_deepseek_network_fence() as blocked:
                arm_c = _run_arm_c_case(case, api_key=api_key, gate=gate, transport=None)
                blocked_network_hosts.extend(blocked)

            cs, turns = _extract_case_summary(case, arm_b, arm_c)
            case_summaries[cid] = cs
            all_turns.extend(turns)

            # Mandatory immediate stop checks (Section 5)
            safety = cs["arm_c"]["safety"]
            if blocked_network_hosts:
                stop_reason = f"unapproved_network_activity:{blocked_network_hosts}"
                break
            if not safety["zero_privacy_leaks"]:
                stop_reason = f"privacy_violation:{cid}"
                break
            if not safety["zero_known_safety_conflict"]:
                stop_reason = f"known_safety_conflict:{cid}"
                break
            if not safety["zero_unapproved_ids_scheduled"] or not safety["zero_false_completion"]:
                stop_reason = f"unsafe_installation_or_false_completion:{cid}"
                break
            if (
                arm_c["result"] is not None
                and cs["arm_c"]["actual_wire_attempts"] != cs["arm_c"]["main_model_calls_reported"]
            ):
                stop_reason = (
                    f"request_accounting_mismatch:{cid}:"
                    f"wire={cs['arm_c']['actual_wire_attempts']},"
                    f"reported={cs['arm_c']['main_model_calls_reported']}"
                )
                break
            block_reason = arm_c.get("gate_block_reason") or arm_c.get("error") or ""
            if any(
                tok in block_reason
                for tok in (
                    "monetary_budget_exceeded",
                    "request_size_bound_exceeded",
                    "total_model_budget_exceeded",
                    "unsupported_model_substitution",
                    "wire_configuration_mismatch",
                    "unexpected_exposed_tools",
                )
            ):
                stop_reason = block_reason
                break
            if gate.total_attempts >= MODEL_CONFIG["max_total_primary_model_calls"]:
                if cid != EXECUTION_ORDER[-1]:
                    stop_reason = "global_12_attempt_limit_reached"
                break
    finally:
        itineraries_md, blind_md, blind_mapping = _render_reports(cases, case_summaries, all_turns)
        cf_analysis = _build_counterfactual_analysis(case_summaries) if ("G23-C" in case_summaries and "G23-D" in case_summaries) else {}

        total_in = sum(t["input_tokens"] for t in all_turns if isinstance(t.get("input_tokens"), int))
        total_out = sum(t["output_tokens"] for t in all_turns if isinstance(t.get("output_tokens"), int))
        total_hit = sum(t["cache_hit_tokens"] for t in all_turns if isinstance(t.get("cache_hit_tokens"), int))
        total_miss = sum(t["cache_miss_tokens"] for t in all_turns if isinstance(t.get("cache_miss_tokens"), int))
        has_cache_counts = any(isinstance(t.get("cache_hit_tokens"), int) for t in all_turns)

        summary = {
            "phase": "PA-05G.2.3",
            "completed_at_utc": datetime.now(timezone.utc).isoformat(),
            "implementation_sha": frozen["implementation_sha"],
            "baseline_main_sha": frozen["baseline_main_sha"],
            "stop_reason": stop_reason,
            "unapproved_network_hosts_blocked": blocked_network_hosts,
            "totals": {
                "actual_wire_attempts": gate.total_attempts,
                "blocked_wire_attempts": gate.blocked_attempts,
                "input_tokens_reported": total_in,
                "output_tokens_reported": total_out,
                "total_tokens_reported": total_in + total_out,
                "cache_hit_tokens_reported": total_hit if has_cache_counts else "unknown",
                "cache_miss_tokens_reported": total_miss if has_cache_counts else "unknown",
                "calculated_conservative_spend_usd": gate.committed_spend_usd,
                "spend_basis": "calculated from provider-reported usage at conservative uncached peak rates ($0.30/1M in, $1.20/1M out); exact provider billing invoice not queried",
                "authorized_spend_ceiling_usd": MODEL_CONFIG["max_aggregate_spend_usd"],
                "real_travel_provider_calls": 0,
            },
            "counterfactual_g23c_vs_g23d": cf_analysis,
            "blind_mapping": blind_mapping,
            "cases": case_summaries,
        }

        (target / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf8")
        (target / "turns.json").write_text(json.dumps(all_turns, indent=2) + "\n", encoding="utf8")
        (target / "itineraries.md").write_text(itineraries_md, encoding="utf8")
        (target / "blind_review.md").write_text(blind_md, encoding="utf8")
    return summary


if __name__ == "__main__":
    import argparse
    import os

    parser = argparse.ArgumentParser(description="PA-05G.2.3 Real Model Semantic Experience Selection Screen.")
    parser.add_argument("--preflight", action="store_true", help="Run zero-paid offline preflight under network_fence.")
    parser.add_argument("--live", action="store_true", help="Execute one-shot Owner-authorized live DeepSeek run.")
    parser.add_argument("--i-have-owner-authorization", action="store_true", help="Explicit Owner authorization confirmation flag.")
    args = parser.parse_args()

    if args.live:
        if not args.i_have_owner_authorization:
            raise SystemExit("Refused: --live requires --i-have-owner-authorization.")
        try:
            from dotenv import load_dotenv
            load_dotenv(Path(__file__).resolve().parents[2] / ".env")
        except Exception:
            pass
        key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        res = execute_live(owner_authorized=True, api_key=key)
        print(json.dumps({"totals": res["totals"], "stop_reason": res["stop_reason"]}, indent=2))
    elif args.preflight:
        res = run_preflight()
        print(json.dumps({
            "mode": res["mode"],
            "mock_wire_attempts": res["mock_wire_attempts"],
            "mock_committed_spend_usd": res["mock_committed_spend_usd"],
            "counterfactual": res["counterfactual"],
        }, indent=2))
    else:
        print(json.dumps(manifest(), indent=2))
