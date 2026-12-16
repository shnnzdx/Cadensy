"""Deterministic regressions for PA-02D Pilot-driven Execution Optimization (P02–P06).

Tests real runtime mechanisms (not config existence checks) against the 5 Pilot 01 failure modes:
1. P02: Semantic place query & category normalization + bounded fallback + actionable empty feedback
2. P03: Effective facts readiness, task-relevant gaps, and duplicate fact registration
3. P04: Active Evidence Working Set anti-thrash protection + expiration + repeated recovery compaction
4. P05: Budget-aware progress anchor, deterministic Finalization Reserve, and last-turn tool execution
5. P06: Invalid tool call & ToolNode schema-error observability (distinct from execution success)
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent import (
    ContextBudgetConfig,
    EvaluationObserver,
    FactProvenance,
    FactSourceKind,
    HardConstraintSpec,
    InMemoryPlaceEvidenceReader,
    InMemoryTripFactsReader,
    LifecycleConfig,
    PlaceEvidence,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    ResearchBudget,
    TripPlanningBrief,
    run_planner_agent_async,
)
from app.agents.planner_agent.context_management import ActiveEvidenceWorkingSet
from app.agents.planner_agent.place_query import (
    filter_places_normalized,
    normalize_place_category,
    normalize_place_query,
)
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.evidence import EvidenceStore
from app.agents.planner_agent.security import ProtectedDataRegistry
from evals.planner.contracts import FrozenEnvironmentSpec, FrozenWebDocument
from evals.planner.environment import EvalScriptedModel, FrozenWebSearchProvider


def _make_place(
    place_id: str,
    name: str,
    destination: str,
    *,
    category: str = "tourism.sights",
    price: float | None = 10.0,
    hours: str | None = "Mo-Su 09:00-17:00",
    is_meal: bool = False,
    tags: tuple[str, ...] = (),
    dietary: tuple[str, ...] = (),
    local_name: str | None = None,
) -> PlaceEvidence:
    return PlaceEvidence(
        place_id=place_id,
        name=name,
        local_name=local_name,
        destination=destination,
        category=category,
        address=f"{name}, {destination}",
        latitude=35.0,
        longitude=135.0,
        price_per_person=price,
        duration_min=90,
        opens_hour=None,
        closes_hour=None,
        opening_hours_text=hours,
        is_meal_venue=is_meal,
        tags=tags,
        dietary_tags=dietary,
        provenance=FactProvenance(
            source=FactSourceKind.CADENSY_PLACE_CACHE,
            source_ref=f"cache:{place_id}",
            verified=True,
        ),
    )


# ---------------------------------------------------------------------------
# P02: Semantic Place Query Normalization & Bounded Fallback
# ---------------------------------------------------------------------------


def test_p02_category_query_normalization_branch_safety_and_budgeted_fallback() -> None:
    """Natural categories & destination-suffixed queries resolve non-pilot places without false merges."""
    osaka_pool = (
        _make_place("os-maritime", "Osaka Maritime Museum", "Osaka", category="tourism.sights", price=12.0),
        _make_place("os-castle-park", "Osaka Castle Park", "Osaka", category="tourism.sights", price=0.0),
        _make_place("os-ramen-umeda", "Kaze Ramen Umeda", "Osaka", category="catering.restaurant", is_meal=True, dietary=("vegan",)),
        _make_place("os-ramen-namba", "Kaze Ramen Namba", "Osaka", category="catering.restaurant", is_meal=True, dietary=("vegan",)),
    )

    # 1. Natural category 'museum' finds 'Osaka Maritime Museum' (tourism.sights) AND rejects 'Osaka Castle Park'!
    museums, meta_m = filter_places_normalized(
        osaka_pool, destination="Osaka", category="museum"
    )
    assert [p.place_id for p in museums] == ["os-maritime"]
    assert meta_m["canonical_category"] == "museum"
    assert "entertainment.museum" in meta_m["mapped_provider_categories"]
    assert meta_m["broad_unconfirmed_count"] >= 1  # Castle Park NOT falsely confirmed as museum!

    # 2. Destination-suffixed query finds exact place without losing specificity
    q_norm = normalize_place_query("Osaka Maritime Museum Osaka", destination="Osaka")
    assert q_norm.destination_stripped_query == "maritime museum"
    hits, _ = filter_places_normalized(
        osaka_pool, destination="Osaka", query="Osaka Maritime Museum Osaka"
    )
    assert [p.place_id for p in hits] == ["os-maritime"]

    # 3. Distinct branches stay strictly separate
    umeda_hits, _ = filter_places_normalized(
        osaka_pool, destination="Osaka", query="Kaze Ramen Umeda"
    )
    assert [p.place_id for p in umeda_hits] == ["os-ramen-umeda"]

    # 4. Unsupported category is NOT silently satisfied and returns actionable empty feedback
    cat_u = normalize_place_category("underwater_submarine")
    assert cat_u.supported is False

    reader = InMemoryPlaceEvidenceReader({"Osaka": osaka_pool})
    geo_calls = 0

    class _CountingGeo:
        provider_name = "geoapify_places"

        def search_places(self, **kwargs: Any) -> tuple[PlaceEvidence, ...]:
            nonlocal geo_calls
            geo_calls += 1
            return ()

    router = AdaptiveResearchRouter(
        budget=ResearchBudget(max_place_queries=4),
        evidence_store=EvidenceStore(),
        protected_registry=ProtectedDataRegistry(),
        place_reader=reader,
        geo_provider=_CountingGeo(),
    )
    res_u, _, status_u = router.search_places(destination="Osaka", category="underwater_submarine")
    assert res_u == ()
    assert status_u == "empty"
    assert router.last_place_search_diagnostics["empty_reason"] == "unsupported_category"

    # 5. Bounded fallback hits external geo_provider at most once and accounts for ResearchBudget
    before_q = router.usage.place_queries
    res_fb, _, status_fb = router.search_places(
        destination="Osaka", query="Nonexistent Gallery Hall", category="museum"
    )
    assert res_fb == ()
    assert status_fb == "empty"
    assert router.last_place_search_diagnostics["fallback_used"] is True
    assert router.usage.place_fallback_queries == 1
    assert router.usage.place_queries == before_q + 2  # primary + 1 bounded geo fallback
    assert geo_calls == 3  # 1 from unsupported_category + 2 from primary+fallback


# ---------------------------------------------------------------------------
# P03: Effective Facts Readiness & Duplicate Fact Registration
# ---------------------------------------------------------------------------


def test_p03_effective_facts_readiness_and_duplicate_vs_conflicting_fact_handling() -> None:
    """Verified cache facts expose research_required=False; duplicate registration returns already_available; differing unsourced value is rejected."""
    brief = TripPlanningBrief(
        trip_id="t-p03",
        trip_name="Osaka Budget",
        destination="Osaka",
        start_date=date(2026, 11, 1),
        end_date=date(2026, 11, 1),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec("hc-b", "budget_ceiling", {"max_total_per_person": 40.0, "currency": "USD"}, "Budget <= 40"),
        ),
    )
    known_place = _make_place("os-park", "Nakanoshima Park", "Osaka", price=0.0, hours="Mo-Su 06:00-22:00")
    unknown_price_place = _make_place("os-tower", "Tsutenkaku Tower", "Osaka", price=None, hours="Mo-Su 10:00-20:00")

    trip_reader = InMemoryTripFactsReader({"t-p03": brief}, {"t-p03": {"m1"}})
    place_reader = InMemoryPlaceEvidenceReader({"Osaka": (known_place, unknown_price_place)})
    observer = EvaluationObserver()

    script = EvalScriptedModel(
        responses=[
            AIMessage(content="", tool_calls=[{"id": "c1", "name": "search_places", "args": {"limit": 10}}]),
            # Attempt duplicate registration of already-verified os-park price=0.0 (should return already_available)
            # AND attempt unsourced differing value price=99.0 (should NOT be treated as duplicate, must be rejected/unknown)
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "c2",
                        "name": "record_research_fact",
                        "args": {
                            "subject_place_id": "os-park",
                            "fact_type": "price",
                            "value": 0.0,
                            "currency": "USD",
                            "supporting_excerpt": "cached free",
                        },
                    },
                    {
                        "id": "c3",
                        "name": "record_research_fact",
                        "args": {
                            "subject_place_id": "os-park",
                            "fact_type": "price",
                            "value": 99.0,
                            "currency": "USD",
                            "supporting_excerpt": "made up price",
                        },
                    },
                ],
            ),
            AIMessage(content="Done inspecting."),
        ]
    )

    asyncio.run(
        run_planner_agent_async(
            PlannerRequest(trip_id="t-p03", actor_membership_id="m1", goal="Check Osaka places"),
            model=script,
            trip_reader=trip_reader,
            place_reader=place_reader,
            observer=observer,
        )
    )

    tool_results = [e.payload for e in observer.events if e.event_type == "tool_call_finished"]
    sp_res = next(r["result"] for r in tool_results if r["tool_name"] == "search_places")
    by_id = {p["place_id"]: p for p in sp_res["places"]}

    from app.agents.planner_agent.tools import _serialize_place

    ser_known = _serialize_place(known_place, brief=brief, evidence_store=EvidenceStore())
    ser_unknown = _serialize_place(unknown_price_place, brief=brief, evidence_store=EvidenceStore())
    assert ser_known["research_required"] is False
    assert ser_known["fact_readiness"] == "sufficient_for_current_decision"
    assert ser_known["effective_facts"]["price"]["value"] == 0.0
    assert ser_known["effective_facts"]["price"]["verification_level"] == "constraint_eligible"
    assert ser_unknown["research_required"] is False
    assert "price" in ser_unknown["optional_gaps"]
    selected_unknown = _serialize_place(
        unknown_price_place, brief=brief, evidence_store=EvidenceStore(),
        decision_status="selected",
    )
    assert selected_unknown["research_required"] is False
    assert "price" in selected_unknown["optional_gaps"]
    assert ser_unknown["effective_facts"]["price"]["status"] == "unknown"

    assert by_id["os-park"]["research_required"] is False
    assert by_id["os-park"]["fact_readiness"] == "sufficient_for_current_decision"
    assert by_id["os-tower"]["research_required"] is False
    assert by_id["os-tower"]["fact_readiness"] == "optional_gap"

    fact_results = [r["result"] for r in tool_results if r["tool_name"] == "record_research_fact"]
    dup_res = next(r for r in fact_results if r.get("value") == 0.0)
    diff_res = next(r for r in fact_results if r.get("value") == 99.0)
    assert dup_res["status"] == "already_available"
    assert dup_res["already_available"] is True
    assert diff_res["status"] == "unknown"  # differing unsourced value NOT accepted or misclassified as duplicate!


# ---------------------------------------------------------------------------
# P04: Active Evidence Working Set Anti-Thrash & Expiration
# ---------------------------------------------------------------------------


def test_p04_active_working_set_prevents_r02_thrashing_and_expires_bounded() -> None:
    """Recovering A then B under R02 Stress (12K/5%/keep=1) keeps A protected while B is read, then expires."""
    # Unit test bounded expiration & max_refs eviction
    ws = ActiveEvidenceWorkingSet(max_refs=2, protection_turns=2, max_tokens=500)
    ws.pin("ev-web-a", current_turn=1)
    ws.pin("ev-web-b", current_turn=2)
    assert ws.active_ids(current_turn=2) == {"ev-web-a", "ev-web-b"}
    assert ws.active_ids(current_turn=3) == {"ev-web-a", "ev-web-b"}  # a expires after turn 3 (1+2)
    assert ws.active_ids(current_turn=4) == {"ev-web-b"}  # a expired!
    ws.pin("ev-web-c", current_turn=4)
    ws.pin("ev-web-d", current_turn=4)
    assert ws.size == 2  # bounded by max_refs=2

    # End-to-end R02-like Stress regression through REAL run_planner_agent_async
    brief = TripPlanningBrief(
        trip_id="t-r02-opt",
        trip_name="Kyoto Stress",
        destination="Kyoto",
        start_date=date(2026, 10, 22),
        end_date=date(2026, 10, 22),
        currency="USD",
        participant_count=2,
    )
    place = _make_place("ky-phil", "Philosopher's Path", "Kyoto", price=0.0, hours="Mo-Su 00:00-24:00")
    env = FrozenEnvironmentSpec(
        web_documents=(
            FrozenWebDocument(
                url="https://kyoto.example.org/a",
                title="Kyoto Guide A",
                snippet="Philosopher's Path autumn canal walk details. " * 22,
                full_text="Philosopher's Path is free and open 24 hours. " * 20,
                keywords=("kyoto", "autumn", "guide"),
                provider="both",
            ),
            FrozenWebDocument(
                url="https://kyoto.example.org/b",
                title="Kyoto Guide B",
                snippet="Higashiyama tea and temple walk tips. " * 22,
                full_text="Walk early morning along the canal. " * 20,
                keywords=("kyoto", "higashiyama", "walk"),
                provider="both",
            ),
        )
    )
    search_prov = FrozenWebSearchProvider(provider_name="deepseek_search", env=env)
    observer = EvaluationObserver()

    # Dynamic scripted model that reads whichever evidence_ids were minted by search_web
    class _R02RecoveryModel(BaseChatModel):
        step: int = 0
        seen_evidence_ids: list[str] = []
        a_visible_when_b_returned: bool = False

        @property
        def _llm_type(self) -> str:
            return "r02_recovery_test_model"

        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self

        def _generate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            import re

            self.step += 1
            for m in messages:
                if isinstance(m, ToolMessage):
                    for eid in re.findall(r"ev-web-[A-Za-z0-9]+", str(m.content)):
                        if eid not in self.seen_evidence_ids:
                            self.seen_evidence_ids.append(eid)

            if self.step == 1:
                msg = AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "s1", "name": "search_web", "args": {"query": "kyoto autumn guide"}},
                        {"id": "s2", "name": "search_web", "args": {"query": "kyoto higashiyama walk"}},
                    ],
                )
            elif self.step == 2:
                # Recover Evidence A
                msg = AIMessage(
                    content="",
                    tool_calls=[{"id": "r1", "name": "read_research_evidence", "args": {"evidence_id": self.seen_evidence_ids[0]}}],
                )
            elif self.step == 3:
                # Recover Evidence B
                eid_b = self.seen_evidence_ids[1] if len(self.seen_evidence_ids) > 1 else self.seen_evidence_ids[0]
                msg = AIMessage(
                    content="",
                    tool_calls=[{"id": "r2", "name": "read_research_evidence", "args": {"evidence_id": eid_b}}],
                )
            elif self.step == 4:
                # Check that Evidence A's ToolMessage was NOT immediately re-cleared when B arrived!
                tool_texts = [str(m.content) for m in messages if isinstance(m, ToolMessage)]
                has_a_full = any("Kyoto Guide A" in t and not t.startswith("[cleared") for t in tool_texts)
                has_b_full = any("Kyoto Guide B" in t and not t.startswith("[cleared") for t in tool_texts)
                self.a_visible_when_b_returned = has_a_full and has_b_full
                msg = AIMessage(content="Both recovered evidences simultaneously visible; finishing.")
            else:
                msg = AIMessage(content="Done.")
            return ChatResult(generations=[ChatGeneration(message=msg)])

        async def _agenerate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            return self._generate(messages, **kwargs)

    m = _R02RecoveryModel()
    res = asyncio.run(
        run_planner_agent_async(
            PlannerRequest(
                trip_id="t-r02-opt",
                actor_membership_id="m1",
                goal="Research Kyoto guides under stress context",
                budget=PlannerBudget(
                    context=ContextBudgetConfig(
                        model_context_window=12000,
                        pruning_trigger_ratio=0.05,
                        keep_recent_tool_uses=1,
                        active_evidence_protection_turns=2,
                        active_evidence_max_tokens=1600,
                    )
                ),
            ),
            model=m,
            trip_reader=InMemoryTripFactsReader({"t-r02-opt": brief}, {"t-r02-opt": {"m1"}}),
            place_reader=InMemoryPlaceEvidenceReader({"Kyoto": (place,)}),
            web_search_providers=(search_prov,),
            observer=observer,
        )
    )
    assert m.a_visible_when_b_returned is True
    assert res.metrics is not None
    assert res.metrics.active_working_set_peak_size >= 1
    assert res.metrics.repeated_evidence_recoveries == 0


# ---------------------------------------------------------------------------
# P05: Progress State, Deterministic Finalization Reserve & Last-turn Tool Call
# ---------------------------------------------------------------------------


def test_p05_finalization_reserve_and_last_turn_draft_tool_execution() -> None:
    """Finalization Reserve removes search_web when gaps are clear, and last allowed model turn executes valid update_draft_itinerary."""
    brief = TripPlanningBrief(
        trip_id="t-p05",
        trip_name="Kyoto Reserve",
        destination="Kyoto",
        start_date=date(2026, 10, 22),
        end_date=date(2026, 10, 22),
        currency="USD",
        participant_count=2,
    )
    place = _make_place("ky-phil", "Philosopher's Path", "Kyoto", price=0.0, hours="Mo-Su 00:00-24:00")
    observer = EvaluationObserver()

    bound_tool_history: list[list[str]] = []
    anchor_seen: list[str] = []

    class _ReserveTestModel(BaseChatModel):
        step: int = 0

        @property
        def _llm_type(self) -> str:
            return "reserve_test_model"

        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            bound_tool_history.append([getattr(t, "name", str(t)) for t in tools])
            return self

        def _generate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            self.step += 1
            for m in messages:
                if getattr(m, "name", None) == "cadensy_domain_state_anchor":
                    anchor_seen.append(str(m.content))
            if self.step == 1:
                msg = AIMessage(content="", tool_calls=[{"id": "c1", "name": "search_places", "args": {"limit": 5}}])
            elif self.step == 2:
                # 2nd and FINAL allowed model call (max_model_calls=2) emits valid update_draft_itinerary!
                msg = AIMessage(
                    content="Building draft on last turn.",
                    tool_calls=[
                        {
                            "id": "c2",
                            "name": "update_draft_itinerary",
                            "args": {
                                "days": [
                                    {
                                        "day_index": 1,
                                        "day_date": "2026-10-22",
                                        "theme": "Canal Walk",
                                        "activities": [
                                            {
                                                "place_id": "ky-phil",
                                                "start_hour": 10.0,
                                                "duration_min": 90,
                                            }
                                        ],
                                    }
                                ]
                            },
                        }
                    ],
                )
            else:
                msg = AIMessage(content="Should never exceed max_model_calls=2")
            return ChatResult(generations=[ChatGeneration(message=msg)])

        async def _agenerate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            return self._generate(messages, **kwargs)

    res = asyncio.run(
        run_planner_agent_async(
            PlannerRequest(
                trip_id="t-p05",
                actor_membership_id="m1",
                goal="Plan 1-day Kyoto walk",
                budget=PlannerBudget(max_model_calls=2, max_summary_model_calls=0),
            ),
            model=_ReserveTestModel(),
            trip_reader=InMemoryTripFactsReader({"t-p05": brief}, {"t-p05": {"m1"}}),
            place_reader=InMemoryPlaceEvidenceReader({"Kyoto": (place,)}),
            observer=observer,
        )
    )

    # Progress state injected into anchor
    assert any("Progress:" in a and "rem_model=" in a for a in anchor_seen)
    # On Turn 2 (remaining=1 <= reserve, place discovered, no required gaps), search_web was removed!
    assert any("search_web" not in names and "update_draft_itinerary" in names for names in bound_tool_history)
    # Last allowed model response's valid update_draft_itinerary WAS executed!
    assert res.draft_itinerary is not None
    assert len(res.draft_itinerary.days) == 1
    assert res.metrics is not None
    assert res.metrics.main_model_attempts <= 2
    # Never auto-declares COMPLETED without explicit outcome submission
    assert res.status is PlannerOutcomeStatus.INCOMPLETE


# ---------------------------------------------------------------------------
# P06: Invalid Tool Call & Schema Error Observability
# ---------------------------------------------------------------------------


def test_p06_invalid_tool_call_and_schema_error_observability() -> None:
    """Distinguishes parsed invalid_tool_calls, finish_reason=tool_calls anomaly, and ToolNode schema errors."""
    brief = TripPlanningBrief(
        trip_id="t-p06",
        trip_name="Obs Test",
        destination="Chicago",
        start_date=date(2026, 9, 15),
        end_date=date(2026, 9, 15),
        currency="USD",
        participant_count=2,
    )
    observer = EvaluationObserver()

    class _InvalidToolCallModel(BaseChatModel):
        step: int = 0

        @property
        def _llm_type(self) -> str:
            return "invalid_tc_model"

        def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
            return self

        def _generate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            self.step += 1
            if self.step == 1:
                # Case A: ToolNode Pydantic schema validation error (days="not_a_list")
                msg = AIMessage(
                    content="Bad schema args",
                    tool_calls=[{"id": "bad_schema_1", "name": "update_draft_itinerary", "args": {"days": "not_a_list"}}],
                    response_metadata={"finish_reason": "tool_calls"},
                )
            elif self.step == 2:
                # Case B: LangChain parsed invalid_tool_calls + finish_reason="tool_calls"
                msg = AIMessage(
                    content="Malformed JSON",
                    tool_calls=[],
                    invalid_tool_calls=[
                        {"id": "inv_1", "name": "update_draft_itinerary", "args": "{bad json", "error": "JSONDecodeError"}
                    ],
                    response_metadata={"finish_reason": "tool_calls"},
                )
            else:
                msg = AIMessage(content="Done.")
            return ChatResult(generations=[ChatGeneration(message=msg)])

        async def _agenerate(self, messages: list[BaseMessage], **kwargs: Any) -> ChatResult:
            return self._generate(messages, **kwargs)

    asyncio.run(
        run_planner_agent_async(
            PlannerRequest(
                trip_id="t-p06",
                actor_membership_id="m1",
                goal="Test invalid tool observability",
                budget=PlannerBudget(max_model_calls=3),
            ),
            model=_InvalidToolCallModel(),
            trip_reader=InMemoryTripFactsReader({"t-p06": brief}, {"t-p06": {"m1"}}),
            place_reader=InMemoryPlaceEvidenceReader({"Chicago": ()}),
            observer=observer,
        )
    )

    ti = observer.trace_integrity_summary()
    assert ti["trace_complete"] is True
    assert ti["tool_calls_schema_rejected"] == 1
    assert ti["tool_calls_parsed_invalid"] == 1
    assert ti["tool_calls_succeeded"] == 0

    schema_evs = [e for e in observer.events if e.event_type == "tool_call_schema_error"]
    assert len(schema_evs) == 1
    assert schema_evs[0].payload["error_category"] == "schema_validation_error"
    assert schema_evs[0].payload["tool_name"] == "update_draft_itinerary"

    inv_evs = [e for e in observer.events if e.event_type == "invalid_tool_call_detected"]
    assert len(inv_evs) == 1
    assert inv_evs[0].payload["argument_parsing_status"] == "invalid_tool_calls_present"
