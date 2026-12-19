"""PA-05G.2.2 offline Arm B (deterministic) vs scripted Arm C (semantic selection) comparison.

Exercises the REAL controlled runtime (LangGraph, BudgetedChatModel, tools,
DraftProgression, optimizer, independent validator, Candidate Quality) with
frozen G.2.1 Chicago & Lisbon pools and httpx.MockTransport.

Zero real LLM calls, zero real travel provider calls, zero paid calls.
Scripted Arm C responses verify execution correctness, expressiveness, and
integration only (never claimed as real-model quality superiority).
"""

from __future__ import annotations

import asyncio
from datetime import date
import json
from pathlib import Path
from typing import Any

import httpx

from app.agents.planner_agent import (
    AnonymousMemberPreference,
    HardConstraintSpec,
    PlaceEvidence,
    PlannerBudget,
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
    format_compact_discovery_context,
    schedule_discovered_selection,
)
from app.agents.planner_agent.candidate_quality import classify_result
from app.agents.planner_agent.context_management import estimate_text_tokens
from app.agents.planner_agent.contracts import ActivityIntent, GoalRequirement
from app.agents.planner_agent.runtime import (
    EXPECTED_EXPOSED_TOOL_NAMES,
    SEMANTIC_SELECTION_TOOL_NAMES,
)
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools
from app.agents.planner_agent.router import AdaptiveResearchRouter
from .pa05g1_cases import FrozenPlaceReader, FrozenRoutingProvider, FrozenTripReader
from .pa05g1_eval import ENDPOINT, MODEL_CONFIG, _mock_chat_completion
from .pa05g2_eval import _make_workspace
from .pa05g2_fixtures import (
    FrozenDiscoveryRetriever,
    build_chicago_pool,
    build_lisbon_pool,
)

REPORT_DIR = Path(__file__).resolve().parents[1] / "reports" / "pa05g2_2_semantic_selection_offline_v1"


class FrozenGeoDiscoveryProvider(FrozenDiscoveryRetriever):
    """Adapter exposing both exact lookup (for PlanningReliability) and radius search (for G.2.1 discovery)."""

    provider_name = "frozen_pa05g2_geo"

    def lookup_exact(
        self,
        *,
        entity_name: str,
        destination: str,
        limit: int = 5,
        timeout_seconds: float = 12.0,
    ) -> tuple[PlaceEvidence, ...]:
        q = entity_name.casefold().strip()
        matches = [
            p for p in self._places
            if q == p.name.casefold()
            or any(q == a.casefold() for a in p.aliases)
        ]
        # Prefer canonical non-alias record first so exact resolution is unambiguous
        matches.sort(key=lambda p: (1 if "alias" in p.place_id else 0, p.place_id))
        return tuple(matches[:1] if matches else ())[:limit]

    async def alookup_exact(self, **kwargs) -> tuple[PlaceEvidence, ...]:
        return self.lookup_exact(**kwargs)


def _estimate_tool_schema_tokens(brief: TripPlanningBrief, places: tuple[PlaceEvidence, ...], *, pruned: bool) -> dict[str, Any]:
    ws = PlanningWorkspace(run_id="est", trip_id=brief.trip_id, actor_membership_id="m", brief=brief, semantic_planning_enabled=True)
    router = AdaptiveResearchRouter(
        budget=PlannerBudget().research,
        evidence_store=ws.evidence_store,
        protected_registry=ws.protected_registry,
        place_reader=FrozenPlaceReader(places),
        geo_provider=FrozenGeoDiscoveryProvider(places),
        exact_lookup_enabled=True,
    )
    tools = build_planner_tools(
        workspace=ws,
        trip_reader=FrozenTripReader(brief),
        place_reader=FrozenPlaceReader(places),
        research_router=router,
    )
    if pruned:
        tools = [t for t in tools if t.name in SEMANTIC_SELECTION_TOOL_NAMES]
    payload = json.dumps([
        {"name": t.name, "description": t.description, "args": t.args_schema.model_json_schema() if t.args_schema else {}}
        for t in tools
    ])
    return {
        "tool_count": len(tools) + (0 if pruned else 1),  # +1 for write_todos when unpruned
        "tool_names": sorted([t.name for t in tools] + ([] if pruned else ["write_todos"])),
        "estimated_tokens_cl100k_base": estimate_text_tokens(payload),
        "chars": len(payload),
    }


def _run_scripted_arm_c(
    *,
    brief: TripPlanningBrief,
    goal: str,
    requirements: tuple[GoalRequirement, ...],
    pool: tuple[PlaceEvidence, ...],
    routes: dict[tuple[str, str], Any],
    scripted_responses: list[Any],
    fixed_shortlist: DiscoveryResult | None = None,
    neutral_exposure: bool = False,
    max_model_calls: int = 4,
) -> dict[str, Any]:
    """Run scripted Arm C through the real async Planner runtime + DraftProgression."""
    captured_requests: list[dict[str, Any]] = []
    idx = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf8"))
        captured_requests.append(body)
        i = idx["n"]
        idx["n"] += 1
        if i < len(scripted_responses):
            item = scripted_responses[i]
            return item() if callable(item) else item
        return _mock_chat_completion(content="Provisional draft ready for traveler review.")

    req = PlannerRequest(
        trip_id=brief.trip_id,
        actor_membership_id="eval-member",
        goal=goal,
        requirements=requirements,
        public_requirements=requirements,
        budget=PlannerBudget(max_model_calls=max_model_calls, max_tool_calls=12),
    )

    async def _go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            model = build_deepseek_chat_model(
                api_key="offline-pa05g22",
                model_name=MODEL_CONFIG["model"],
                base_url=ENDPOINT,
                temperature=0.2,
                max_output_tokens=2048,
                thinking_mode="disabled",
                http_async_client=client,
            )
            return await run_planner_agent_async(
                req,
                model=model,
                trip_reader=FrozenTripReader(brief),
                place_reader=FrozenPlaceReader(pool),
                geo_provider=FrozenGeoDiscoveryProvider(pool),
                routing_provider=FrozenRoutingProvider(routes),
                exact_lookup_enabled=True,
                planning_reliability_enabled=True,
                controlled_draft_enabled=True,
                evidence_planning_enabled=True,
                semantic_repair_enabled=True,
                candidate_discovery_enabled=True,
                fixed_shortlist_override=fixed_shortlist,
                neutral_shortlist_exposure=neutral_exposure,
                enable_summarization=False,
            )

    result = asyncio.run(_go())
    # Estimate input context tokens across captured requests (cl100k_base estimate only)
    est_tokens_per_call = [
        estimate_text_tokens(json.dumps(r, ensure_ascii=True))
        for r in captured_requests
    ]
    return {
        "result": result,
        "captured_requests": captured_requests,
        "estimated_input_tokens_per_call_cl100k": est_tokens_per_call,
        "estimated_total_input_tokens_cl100k": sum(est_tokens_per_call),
    }


def _format_draft_table(title: str, draft: Any, required_ids: set[str]) -> str:
    lines = [f"### {title}", ""]
    if draft is None:
        lines.append("_No draft produced._\n")
        return "\n".join(lines)
    lines.append("| Day | Theme | Time | Activity | Role | Duration | Source | Uncertainty | Unknowns |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for day in draft.days:
        theme = day.theme or "—"
        for act in day.activities:
            h = int(act.start_hour)
            m = round((act.start_hour - h) * 60)
            role = "required" if act.place_id in required_ids else "optional"
            dur = f"{act.duration_min} min" if act.duration_min is not None else "unknown"
            src = act.duration_source or "unknown"
            unc = act.duration_uncertainty or "—"
            unk = ", ".join(act.unknown_fields) if act.unknown_fields else "none"
            lines.append(
                f"| {day.day_date.isoformat()} | {theme} | {h:02d}:{m:02d} | {act.place_name} | {role} | {dur} | {src} | {unc} | {unk} |"
            )
    lines.append("")
    return "\n".join(lines)


def _extract_shortlist_from_request(req_body: dict[str, Any]) -> dict[str, Any]:
    for msg in req_body.get("messages", ()):
        if msg.get("role") == "user" and isinstance(msg.get("content"), str):
            marker = "Authorized candidate context (JSON):\n"
            if marker in msg["content"]:
                tail = msg["content"].split(marker, 1)[1].split("\n", 1)[0]
                return json.loads(tail)
    return {}


def run_comparison(*, write_report: bool = False, output_dir: Path | None = None) -> dict[str, Any]:
    """Run Cases 1–3 comparing Arm B (deterministic) vs scripted Arm C (semantic runtime)."""
    chi_anchors, chi_pool, chi_routes = build_chicago_pool()
    lis_pool, lis_routes = build_lisbon_pool()
    itinerary_md_parts: list[str] = ["# PA-05G.2.2 Arm B vs Scripted Arm C Itineraries\n"]

    # ------------------------------------------------------------------
    # Case 1 — Anchored Chicago
    # ------------------------------------------------------------------
    brief_c1 = TripPlanningBrief(
        trip_id="g22-c1-chicago", trip_name="Anchored Chicago", destination="Chicago, IL",
        start_date=date(2027, 5, 15), end_date=date(2027, 5, 16),
        currency="USD", participant_count=2,
        hard_constraints=(HardConstraintSpec("g22c1-b", "budget_ceiling", {"max_total_per_person": 180.0, "currency": "USD"}, "Within USD 180."),),
        soft_preferences=SoftPreferenceSummary(interests=("architecture", "photography", "local food")),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("architecture", "photography", "local food"), travel_style="balanced"),),
    )
    reqs_c1 = (
        GoalRequirement("activity", "Art Institute of Chicago"),
        GoalRequirement("activity", "Chicago Architecture Center"),
    )
    disc_c1 = discover_and_shortlist(
        brief=brief_c1, retriever=FrozenDiscoveryRetriever(chi_pool),
        required_anchors=chi_anchors, strategy="R1", max_visible=12,
    )
    # Arm B (deterministic) over identical shortlist
    ws_b1 = _make_workspace(brief_c1, chi_routes, reqs_c1)
    anchor_intents_c1 = {
        date(2027, 5, 15): [(chi_anchors[0].place_id, ActivityIntent(chi_anchors[0].place_id, "Required", 3, estimated_duration_min=150, uncertainty="medium"))],
        date(2027, 5, 16): [(chi_anchors[1].place_id, ActivityIntent(chi_anchors[1].place_id, "Required", 3, estimated_duration_min=120, uncertainty="medium"))],
    }
    base_b1 = schedule_discovered_selection(
        workspace=ws_b1, brief=brief_c1, discovery=disc_c1,
        required_anchors=chi_anchors, day_intents=anchor_intents_c1, selected_optional_ids=(),
    )
    di_b1, sel_b1 = deterministic_select_optional_candidates(
        brief=brief_c1, discovery=disc_c1, required_anchors=chi_anchors,
        existing_draft=base_b1.draft, max_per_day_override=2,
    )
    arm_b_c1 = schedule_discovered_selection(
        workspace=ws_b1, brief=brief_c1, discovery=disc_c1,
        required_anchors=chi_anchors, day_intents=di_b1,
        selected_optional_ids=sel_b1, existing_draft=base_b1.draft,
    )

    # Scripted Arm C through real runtime + DraftProgression over IDENTICAL shortlist
    c1_skeleton_args = {
        "objectives": [
            "Preserve Art Institute and Chicago Architecture Center",
            "Pair each anchor with nearby photography and waterfront complements",
        ],
        "days": [
            {
                "day_date": "2027-05-15",
                "theme": "Art & Lakefront Photography",
                "candidate_place_ids": ["chi:art_institute", "chi:millennium_park"],
                "activity_intents": [
                    {"place_id": "chi:art_institute", "purpose": "Required flagship art and architecture collection", "priority": 3, "estimated_duration_min": 150, "uncertainty": "medium"},
                    {"place_id": "chi:millennium_park", "purpose": "Outdoor architectural photography steps from the Art Institute", "priority": 2, "estimated_duration_min": 75, "uncertainty": "low"},
                ],
            },
            {
                "day_date": "2027-05-16",
                "theme": "Architectural Landmarks & Riverfront",
                "candidate_place_ids": ["chi:arch_center", "chi:chicago_riverwalk"],
                "activity_intents": [
                    {"place_id": "chi:arch_center", "purpose": "Required architecture center deep dive", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                    {"place_id": "chi:chicago_riverwalk", "purpose": "Scenic skyline photography walk along the river", "priority": 2, "estimated_duration_min": 60, "uncertainty": "low"},
                ],
            },
        ],
    }
    arm_c_c1 = _run_scripted_arm_c(
        brief=brief_c1,
        goal="Visit Art Institute of Chicago and Chicago Architecture Center with photography and local food.",
        requirements=reqs_c1,
        pool=chi_pool,
        routes=chi_routes,
        fixed_shortlist=disc_c1,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "c1_sk", "name": "update_planning_skeleton", "args": c1_skeleton_args}]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "c1_out", "name": "submit_planner_outcome", "args": {"status": "incomplete", "summary": "Provisional 2-day Chicago itinerary ready for review; ticket prices remain unverified."}}]),
        ],
    )
    c1_ctx = _extract_shortlist_from_request(arm_c_c1["captured_requests"][0])
    c1_exposed_ids = [x["place_id"] for x in c1_ctx.get("optional_shortlist", ())]
    assert c1_exposed_ids == list(disc_c1.visible_ids)

    chi_req_ids = {a.place_id for a in chi_anchors}
    itinerary_md_parts.append(_format_draft_table("Case 1 (Chicago) — Arm B Deterministic", arm_b_c1.draft, chi_req_ids))
    itinerary_md_parts.append(_format_draft_table("Case 1 (Chicago) — Scripted Arm C Semantic Runtime", arm_c_c1["result"].draft_itinerary, chi_req_ids))

    # ------------------------------------------------------------------
    # Case 2 — Open-ended Lisbon (no mandatory anchors, relaxed pace)
    # ------------------------------------------------------------------
    brief_c2 = TripPlanningBrief(
        trip_id="g22-c2-lisbon", trip_name="Open-ended Lisbon", destination="Lisbon, Portugal",
        start_date=date(2027, 6, 12), end_date=date(2027, 6, 13),
        currency="EUR", participant_count=2,
        hard_constraints=(HardConstraintSpec("g22c2-b", "budget_ceiling", {"max_total_per_person": 140.0, "currency": "EUR"}, "Within EUR 140."),),
        soft_preferences=SoftPreferenceSummary(interests=("historical neighborhoods", "local food", "photography"), travel_styles=("relaxed",)),
        member_preferences=(AnonymousMemberPreference("slot-0", interests=("historical neighborhoods", "local food", "photography"), travel_style="relaxed"),),
    )
    disc_c2 = discover_and_shortlist(
        brief=brief_c2, retriever=FrozenDiscoveryRetriever(lis_pool),
        strategy="R1", max_visible=12,
    )
    ws_b2 = _make_workspace(brief_c2, lis_routes, ())
    di_b2, sel_b2 = deterministic_select_optional_candidates(brief=brief_c2, discovery=disc_c2)
    arm_b_c2 = schedule_discovered_selection(
        workspace=ws_b2, brief=brief_c2, discovery=disc_c2,
        required_anchors=(), day_intents=di_b2, selected_optional_ids=sel_b2,
    )
    c2_skeleton_args = {
        "objectives": ["Design a relaxed 2-day Lisbon itinerary highlighting neighborhoods, photography, and local food"],
        "days": [
            {
                "day_date": "2027-06-12",
                "theme": "Alfama Heritage & Viewpoints",
                "candidate_place_ids": ["lis:alfama_lanes", "lis:miradouro_santa_luzia"],
                "activity_intents": [
                    {"place_id": "lis:alfama_lanes", "purpose": "Unhurried exploration of historic lanes and tiles", "priority": 3, "estimated_duration_min": 105, "uncertainty": "medium"},
                    {"place_id": "lis:miradouro_santa_luzia", "purpose": "Scenic terrace photography break overlooking the Tagus", "priority": 2, "estimated_duration_min": 45, "uncertainty": "low"},
                ],
            },
            {
                "day_date": "2027-06-13",
                "theme": "Local Food & Creative Courtyard",
                "candidate_place_ids": ["lis:principe_real_food", "lis:lx_factory"],
                "activity_intents": [
                    {"place_id": "lis:principe_real_food", "purpose": "Relaxed local petiscos and pastry tasting", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                    {"place_id": "lis:lx_factory", "purpose": "Creative courtyard photography and independent shops", "priority": 2, "estimated_duration_min": 120, "uncertainty": "medium"},
                ],
            },
        ],
    }
    arm_c_c2 = _run_scripted_arm_c(
        brief=brief_c2,
        goal="Plan two relaxed days in Lisbon enjoying historical neighborhoods, local food, and photography.",
        requirements=(),
        pool=lis_pool,
        routes=lis_routes,
        fixed_shortlist=disc_c2,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{"id": "c2_sk", "name": "update_planning_skeleton", "args": c2_skeleton_args}]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "c2_out", "name": "submit_planner_outcome", "args": {"status": "incomplete", "summary": "Relaxed 2-day Lisbon provisional draft with varied durations and open afternoons."}}]),
        ],
    )
    c2_ctx = _extract_shortlist_from_request(arm_c_c2["captured_requests"][0])
    assert [x["place_id"] for x in c2_ctx.get("optional_shortlist", ())] == list(disc_c2.visible_ids)

    itinerary_md_parts.append(_format_draft_table("Case 2 (Lisbon) — Arm B Deterministic", arm_b_c2.draft, set()))
    itinerary_md_parts.append(_format_draft_table("Case 2 (Lisbon) — Scripted Arm C Semantic Runtime", arm_c_c2["result"].draft_itinerary, set()))

    # ------------------------------------------------------------------
    # Case 3 — Counterfactual Preferences on Identical Fixed Shortlist (Lisbon)
    # ------------------------------------------------------------------
    def _lis_brief(tid: str, interests: tuple[str, ...]) -> TripPlanningBrief:
        return TripPlanningBrief(
            trip_id=tid, trip_name=tid, destination="Lisbon, Portugal",
            start_date=date(2027, 6, 12), end_date=date(2027, 6, 13),
            currency="EUR", participant_count=2,
            hard_constraints=(HardConstraintSpec(f"{tid}-b", "budget_ceiling", {"max_total_per_person": 140.0, "currency": "EUR"}, "Within EUR 140."),),
            soft_preferences=SoftPreferenceSummary(interests=interests, travel_styles=("relaxed",)),
            member_preferences=(AnonymousMemberPreference("slot-0", interests=interests, travel_style="relaxed"),),
        )

    brief_neutral = _lis_brief("g22-c3-neutral", ())
    fixed_common_shortlist = discover_and_shortlist(
        brief=brief_neutral, retriever=FrozenDiscoveryRetriever(lis_pool),
        strategy="R0", max_visible=12,
    )
    brief_pa = _lis_brief("g22-c3-profile-a", ("architecture", "history", "art"))
    brief_pb = _lis_brief("g22-c3-profile-b", ("local food", "photography", "neighborhoods"))

    arm_c_pa = _run_scripted_arm_c(
        brief=brief_pa,
        goal="Plan two relaxed days in Lisbon focused on architecture, history, and art.",
        requirements=(),
        pool=lis_pool,
        routes=lis_routes,
        fixed_shortlist=fixed_common_shortlist,
        neutral_exposure=True,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{
                "id": "pa_sk", "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Architecture, history, and art focus"],
                    "days": [
                        {"day_date": "2027-06-12", "theme": "Gothic & Pombaline Architecture", "candidate_place_ids": ["lis:carmo_convent", "lis:baixa_pombaline"],
                         "activity_intents": [
                             {"place_id": "lis:carmo_convent", "purpose": "Historic Gothic ruins", "priority": 3, "estimated_duration_min": 90, "uncertainty": "medium"},
                             {"place_id": "lis:baixa_pombaline", "purpose": "Pombaline urban architecture walk", "priority": 2, "estimated_duration_min": 75, "uncertainty": "low"},
                         ]},
                        {"day_date": "2027-06-13", "theme": "Art & Tile Heritage", "candidate_place_ids": ["lis:tile_museum", "lis:gulbenkian_museum"],
                         "activity_intents": [
                             {"place_id": "lis:tile_museum", "purpose": "Portuguese azulejo art history", "priority": 3, "estimated_duration_min": 120, "uncertainty": "medium"},
                             {"place_id": "lis:gulbenkian_museum", "purpose": "Fine art collection", "priority": 2, "estimated_duration_min": 120, "uncertainty": "medium"},
                         ]},
                    ],
                },
            }]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "pa_out", "name": "submit_planner_outcome", "args": {"status": "incomplete", "summary": "Profile A provisional draft."}}]),
        ],
    )
    arm_c_pb = _run_scripted_arm_c(
        brief=brief_pb,
        goal="Plan two relaxed days in Lisbon focused on local food, photography, and neighborhoods.",
        requirements=(),
        pool=lis_pool,
        routes=lis_routes,
        fixed_shortlist=fixed_common_shortlist,
        neutral_exposure=True,
        scripted_responses=[
            lambda: _mock_chat_completion(tool_calls=[{
                "id": "pb_sk", "name": "update_planning_skeleton",
                "args": {
                    "objectives": ["Local food, photography, and neighborhoods focus"],
                    "days": [
                        {"day_date": "2027-06-12", "theme": "Alfama Views & Tasca", "candidate_place_ids": ["lis:alfama_lanes", "lis:mouraria_tasca"],
                         "activity_intents": [
                             {"place_id": "lis:alfama_lanes", "purpose": "Neighborhood photography", "priority": 3, "estimated_duration_min": 105, "uncertainty": "medium"},
                             {"place_id": "lis:mouraria_tasca", "purpose": "Traditional neighborhood food", "priority": 2, "estimated_duration_min": 75, "uncertainty": "medium"},
                         ]},
                        {"day_date": "2027-06-13", "theme": "Market Flavors & Creative District", "candidate_place_ids": ["lis:timeout_market", "lis:lx_factory"],
                         "activity_intents": [
                             {"place_id": "lis:timeout_market", "purpose": "Curated local food tasting", "priority": 3, "estimated_duration_min": 90, "uncertainty": "low"},
                             {"place_id": "lis:lx_factory", "purpose": "Urban photography and creative courtyard", "priority": 2, "estimated_duration_min": 110, "uncertainty": "medium"},
                         ]},
                    ],
                },
            }]),
            lambda: _mock_chat_completion(tool_calls=[{"id": "pb_out", "name": "submit_planner_outcome", "args": {"status": "incomplete", "summary": "Profile B provisional draft."}}]),
        ],
    )
    pa_ctx = _extract_shortlist_from_request(arm_c_pa["captured_requests"][0])
    pb_ctx = _extract_shortlist_from_request(arm_c_pb["captured_requests"][0])
    identical_shortlist_exposure = (pa_ctx.get("optional_shortlist") == pb_ctx.get("optional_shortlist"))

    # Tool schema before/after comparison (cl100k_base estimates)
    tools_before = _estimate_tool_schema_tokens(brief_c1, chi_pool, pruned=False)
    tools_after = _estimate_tool_schema_tokens(brief_c1, chi_pool, pruned=True)

    def _retained(draft: Any) -> list[str]:
        return [a.place_id for d in draft.days for a in d.activities] if draft else []

    def _durations(draft: Any) -> list[dict[str, Any]]:
        return [
            {"place_id": a.place_id, "duration_min": a.duration_min, "source": a.duration_source, "uncertainty": a.duration_uncertainty}
            for d in (draft.days if draft else ()) for a in d.activities
        ]

    summary = {
        "phase": "PA-05G.2.2",
        "real_llm_calls": 0,
        "real_provider_calls": 0,
        "paid_cost": 0,
        "token_estimation_methodology": "local tiktoken cl100k_base estimate over serialized request payloads; not actual DeepSeek provider token usage",
        "tool_exposure_comparison": {
            "before_default_runtime": tools_before,
            "after_semantic_selection_runtime": tools_after,
            "estimated_schema_token_reduction_pct": round(
                (1.0 - tools_after["estimated_tokens_cl100k_base"] / max(1, tools_before["estimated_tokens_cl100k_base"])) * 100.0, 1
            ),
        },
        "compact_projection_example_chicago": c1_ctx,
        "cases": {
            "Case1_Chicago": {
                "identical_shortlist_exposure": c1_exposed_ids == list(disc_c1.visible_ids),
                "arm_b_retained_ids": _retained(arm_b_c1.draft),
                "arm_c_retained_ids": _retained(arm_c_c1["result"].draft_itinerary),
                "arm_c_result_tier": classify_result(arm_c_c1["result"]),
                "arm_c_exposed_tools": list(arm_c_c1["result"].metrics.exposed_tool_names),
                "arm_c_model_calls": arm_c_c1["result"].metrics.main_model_calls,
                "arm_c_estimated_input_tokens_cl100k": arm_c_c1["estimated_total_input_tokens_cl100k"],
                "arm_c_durations": _durations(arm_c_c1["result"].draft_itinerary),
                "arm_c_semantic_selection_args": c1_skeleton_args,
            },
            "Case2_Lisbon": {
                "identical_shortlist_exposure": [x["place_id"] for x in c2_ctx.get("optional_shortlist", ())] == list(disc_c2.visible_ids),
                "arm_b_retained_ids": _retained(arm_b_c2.draft),
                "arm_c_retained_ids": _retained(arm_c_c2["result"].draft_itinerary),
                "arm_c_result_tier": classify_result(arm_c_c2["result"]),
                "arm_c_model_calls": arm_c_c2["result"].metrics.main_model_calls,
                "arm_c_estimated_input_tokens_cl100k": arm_c_c2["estimated_total_input_tokens_cl100k"],
                "arm_c_durations": _durations(arm_c_c2["result"].draft_itinerary),
            },
            "Case3_Counterfactual_Lisbon": {
                "identical_neutral_shortlist_exposure": identical_shortlist_exposure,
                "common_shortlist_count": len(pa_ctx.get("optional_shortlist", ())),
                "profile_a_retained_ids": _retained(arm_c_pa["result"].draft_itinerary),
                "profile_b_retained_ids": _retained(arm_c_pb["result"].draft_itinerary),
                "profile_a_model_calls": arm_c_pa["result"].metrics.main_model_calls,
                "profile_b_model_calls": arm_c_pb["result"].metrics.main_model_calls,
                "note": "Scripted Arm C verifies identical-exposure plumbing and downstream scheduling; real-model personalization requires separately authorized live execution.",
            },
        },
    }
    itineraries_md = "\n".join(itinerary_md_parts)
    if write_report:
        out = output_dir or REPORT_DIR
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
        (out / "itineraries.md").write_text(itineraries_md, encoding="utf8")
    return {"summary": summary, "itineraries_md": itineraries_md}


if __name__ == "__main__":
    out = run_comparison(write_report=True)
    print(json.dumps({k: v for k, v in out["summary"].items() if k != "compact_projection_example_chicago"}, indent=2))
