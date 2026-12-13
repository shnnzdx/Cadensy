"""PA-02C Acceptance Tests — Context Engineering & Execution Lifecycle (C01–C10).

Tests use real LangChain 1.6.0 / LangGraph 1.3.3 runtime, native ClearToolUsesEdit,
native SummarizationMiddleware, httpx.MockTransport, and scripted models — ZERO
paid API calls, ZERO mocks replacing the framework runtime.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import json
from typing import Any

import httpx
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.agents.planner_agent import (
    CancellationState,
    ConcurrencyConfig,
    ContextAccounting,
    ContextBudgetConfig,
    DeepSeekSearchAdapter,
    EvidenceStatus,
    EvidenceStore,
    ExecutionTerminationReason,
    FactEvidence,
    FactProvenance,
    FactSourceKind,
    GeoapifyRoutingAdapter,
    HardConstraintSpec,
    InMemoryPlaceEvidenceReader,
    InMemoryTripFactsReader,
    LifecycleConfig,
    PlaceEvidence,
    PlannerAuthorizationError,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    ProtectedDataRegistry,
    ResearchBudget,
    RunLifecycleController,
    SearchMode,
    TavilySearchAdapter,
    TransportMode,
    TripPlanningBrief,
    VerificationLevel,
    cap_tool_output,
    deserialize_run_snapshot,
    estimate_text_tokens,
    export_run_snapshot,
    restore_workspace_from_snapshot,
    run_planner_agent,
    run_planner_agent_async,
    serialize_run_snapshot,
)
from app.agents.planner_agent.context_management import ANCHOR_MESSAGE_NAME
from app.agents.planner_agent.router import AdaptiveResearchRouter
from app.agents.planner_agent.tools import PlanningWorkspace, build_planner_tools


# ---------------------------------------------------------------------------
# Deterministic Scripted Models (Sync + Async)
# ---------------------------------------------------------------------------


class RecordingScriptedModel(BaseChatModel):
    """Scripted BaseChatModel recording every message batch it receives."""

    responses: list[AIMessage]
    recorded_batches: list[list[BaseMessage]] = []
    delay_seconds: float = 0.0
    fail_with: str | None = None
    _cursor: int = 0

    @property
    def _llm_type(self) -> str:
        return "recording_scripted"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        return self

    def _next_result(self, messages: list[BaseMessage]) -> ChatResult:
        self.recorded_batches.append(list(messages))
        if self.fail_with:
            raise RuntimeError(self.fail_with)
        if self._cursor < len(self.responses):
            msg = self.responses[self._cursor]
            self._cursor += 1
        else:
            msg = AIMessage(content="Done.")
        return ChatResult(generations=[ChatGeneration(message=msg)])

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._next_result(messages)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.delay_seconds > 0:
            await asyncio.sleep(self.delay_seconds)
        return self._next_result(messages)


# ---------------------------------------------------------------------------
# Shared Fixtures
# ---------------------------------------------------------------------------


def _kyoto_brief(trip_id: str = "trip-pa02c") -> TripPlanningBrief:
    return TripPlanningBrief(
        trip_id=trip_id,
        trip_name="Kyoto Autumn",
        destination="Kyoto",
        start_date=date(2026, 10, 10),
        end_date=date(2026, 10, 11),
        currency="USD",
        participant_count=2,
        hard_constraints=(
            HardConstraintSpec(
                constraint_id="hc-budget",
                kind="budget_ceiling",
                params={"max_total_per_person": 120.0, "currency": "USD"},
                safe_summary="Keep total per-person spend within USD 120.",
            ),
        ),
    )


def _kyoto_places() -> tuple[PlaceEvidence, ...]:
    now = datetime.now(timezone.utc).isoformat()
    return (
        PlaceEvidence(
            place_id="kyoto-kiyomizu",
            name="Kiyomizu-dera",
            destination="Kyoto",
            category="tourism.sights",
            address="1-294 Kiyomizu, Higashiyama, Kyoto",
            latitude=34.9949,
            longitude=135.7850,
            price_per_person=5.0,
            duration_min=90,
            opens_hour=6.0,
            closes_hour=18.0,
            opening_hours_text="Mo-Su 06:00-18:00",
            is_meal_venue=False,
            provenance=FactProvenance(
                source=FactSourceKind.CADENSY_PLACE_CACHE,
                source_ref="cache:kyoto-kiyomizu",
                retrieved_at_iso=now,
                verified=True,
            ),
        ),
        PlaceEvidence(
            place_id="kyoto-nishiki",
            name="Nishiki Market Lunch",
            destination="Kyoto",
            category="catering.restaurant",
            address="Nishikikoji-dori, Nakagyo, Kyoto",
            latitude=35.0050,
            longitude=135.7649,
            price_per_person=20.0,
            duration_min=60,
            opens_hour=9.0,
            closes_hour=18.0,
            opening_hours_text="Mo-Su 09:00-18:00",
            is_meal_venue=True,
            provenance=FactProvenance(
                source=FactSourceKind.CADENSY_PLACE_CACHE,
                source_ref="cache:kyoto-nishiki",
                retrieved_at_iso=now,
                verified=True,
            ),
        ),
        PlaceEvidence(
            place_id="kyoto-fushimi",
            name="Fushimi Inari Shrine",
            destination="Kyoto",
            category="tourism.sights",
            address="68 Fukakusa Yabunouchicho, Fushimi, Kyoto",
            latitude=34.9671,
            longitude=135.7727,
            price_per_person=0.0,
            duration_min=90,
            opens_hour=0.0,
            closes_hour=24.0,
            opening_hours_text="Mo-Su 00:00-24:00",
            is_meal_venue=False,
            provenance=FactProvenance(
                source=FactSourceKind.CADENSY_PLACE_CACHE,
                source_ref="cache:kyoto-fushimi",
                retrieved_at_iso=now,
                verified=True,
            ),
        ),
    )


# ---------------------------------------------------------------------------
# A. Workspace, Selective Retrieval & Whole-Payload Output Capping (C01–C02)
# ---------------------------------------------------------------------------


def test_c02_paginated_selective_retrieval_and_whole_payload_capping() -> None:
    brief = _kyoto_brief()
    workspace = PlanningWorkspace(
        run_id="run-c02",
        trip_id=brief.trip_id,
        actor_membership_id="m-1",
        brief=brief,
    )
    store = workspace.evidence_store
    for idx in range(5):
        hit = store.register_web_hit(
            title=f"Page {idx}",
            url=f"https://example.org/p{idx}",
            snippet=f"Kiyomizu-dera Adult admission is USD {10 + idx} per person.",
            summary="",
            source_provider="deepseek_search",
        )
        store.record_candidate_fact(
            subject_place_id="kyoto-kiyomizu",
            fact_type="ticket_price",
            value=10.0 + idx,
            source_evidence_id=hit.evidence_id,
            supporting_excerpt=f"Kiyomizu-dera Adult admission is USD {10 + idx} per person.",
            applicable_date="2026-10-10" if idx < 3 else "2026-10-11",
            currency="USD",
            unit="per_person",
            audience="adult",
            subject_entity_name="Kiyomizu-dera",
            verified_entity_names=("Kiyomizu-dera",),
        )

    # Filter by applicable_date + bounded pagination
    page1 = store.query(
        subject_place_id="kyoto-kiyomizu",
        fact_type="ticket_price",
        applicable_date="2026-10-10",
        limit=2,
        cursor=0,
    )
    assert len(page1["facts"]) == 2
    assert page1["total_fact_count"] == 3
    assert page1["has_more"] is True
    assert page1["next_cursor"] == 2

    page2 = store.query(
        subject_place_id="kyoto-kiyomizu",
        fact_type="ticket_price",
        applicable_date="2026-10-10",
        limit=2,
        cursor=page1["next_cursor"],
    )
    assert len(page2["facts"]) == 1
    assert page2["has_more"] is False
    assert page2["next_cursor"] is None

    # Whole-payload JSON capping bounds wrapper + fields, not only raw text
    huge_payload = {
        "status": "ok",
        "hits": [
            {
                "evidence_id": f"ev_src_{i}",
                "title": f"Very Long Title Number {i} " + ("x" * 200),
                "url": f"https://example.org/long/{i}",
                "snippet": "Detailed travel guide text " * 40,
            }
            for i in range(25)
        ],
    }
    capped = cap_tool_output(huge_payload, max_chars=900)
    assert len(json.dumps(capped, ensure_ascii=False)) <= 900
    assert capped["output_truncated"] is True


# ---------------------------------------------------------------------------
# B. Progressive 3-Layer Context Compression & Budget Guard (C03–C04)
# ---------------------------------------------------------------------------


def test_c03_pruning_runs_before_summarization_and_skips_summary_when_sufficient() -> None:
    """When ClearToolUsesEdit drops tokens below 80%, SummarizationMiddleware must NOT run."""
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    # Mock search returning substantial payloads with server-minted evidence IDs
    def _search_handler(request: httpx.Request) -> httpx.Response:
        q = json.loads(request.content.decode())["query"]
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": f"Kyoto Guide for {q}",
                        "url": f"https://kyoto-guide.example.org/{abs(hash(q)) % 1000}",
                        "snippet": ("Historic Kyoto sightseeing details and seasonal notes. " * 25),
                    }
                ]
            },
        )

    search_provider = DeepSeekSearchAdapter(
        api_key="test-key",
        transport=httpx.MockTransport(_search_handler),
    )

    main_model = RecordingScriptedModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[{"id": "c1", "name": "search_web", "args": {"query": "Kyoto temples"}}],
                usage_metadata={"input_tokens": 120, "output_tokens": 20, "total_tokens": 140},
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "c2", "name": "search_web", "args": {"query": "Kyoto gardens"}}],
                usage_metadata={"input_tokens": 250, "output_tokens": 20, "total_tokens": 270},
            ),
            AIMessage(
                content="",
                tool_calls=[{"id": "c3", "name": "search_web", "args": {"query": "Kyoto tea houses"}}],
                usage_metadata={"input_tokens": 310, "output_tokens": 20, "total_tokens": 330},
            ),
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "id": "c4",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "incomplete",
                            "summary": "Gathered Kyoto research.",
                            "blockers": ["Draft not yet constructed."],
                        },
                    }
                ],
                usage_metadata={"input_tokens": 200, "output_tokens": 30, "total_tokens": 230},
            ),
            AIMessage(content="Finished research."),
        ]
    )
    summary_model = RecordingScriptedModel(
        responses=[AIMessage(content="SHOULD NOT BE CALLED")]
    )

    # Configure effective message budget so 45% pruning triggers (~250 tokens)
    # while post-pruning tokens stay comfortably below 80% (~2000 tokens).
    # model_context_window=8000, reserves=1000+1500+1000+500=4000 => effective=4000
    # pruning_trigger_ratio=0.06 => ~240 tokens; summarization_trigger_ratio=0.80 => 3200 tokens
    budget = PlannerBudget(
        max_model_calls=10,
        max_tool_calls=10,
        context=ContextBudgetConfig(
            model_context_window=8000,
            output_token_reserve=1000,
            tool_schema_overhead_tokens=1500,
            domain_state_reserve_tokens=1000,
            safety_margin_tokens=500,
            pruning_trigger_ratio=0.06,
            summarization_trigger_ratio=0.80,
            keep_recent_tool_uses=1,
        ),
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-1",
            goal="Research Kyoto temples and gardens",
            budget=budget,
        ),
        model=main_model,
        summary_model=summary_model,
        trip_reader=trip_reader,
        place_reader=place_reader,
        web_search_providers=(search_provider,),
    )

    assert result.metrics.context_editing_count >= 1
    assert result.metrics.cleared_tool_messages_count >= 1
    assert result.metrics.summarization_count == 0
    assert result.metrics.summary_model_calls == 0
    assert result.metrics.main_model_calls == 5
    assert result.metrics.input_tokens_reported == 880
    assert result.metrics.output_tokens_reported == 90

    # Verify cleared ToolMessage preserved recoverable evidence_id references
    # AND Domain State Anchor appeared exactly once per model call (never duplicated)
    # AND never elevated into SystemMessage.
    saw_cleared_with_ref = False
    for batch in main_model.recorded_batches:
        anchor_msgs = [
            m for m in batch if isinstance(m, HumanMessage) and m.name == ANCHOR_MESSAGE_NAME
        ]
        assert len(anchor_msgs) == 1
        assert not any(
            isinstance(m, SystemMessage) and "Authoritative Domain State View" in str(m.content)
            for m in batch
        )
        for m in batch:
            if "[cleared — recoverable via read_research_evidence; refs:" in str(m.content):
                saw_cleared_with_ref = True
                assert "ev-web-" in str(m.content)
    assert saw_cleared_with_ref


def test_c03_summarization_triggers_only_when_post_pruning_still_exceeds_threshold() -> None:
    """When context stays >= 80% even after pruning, SummarizationMiddleware runs and is accounted."""
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    long_reasoning = "Detailed multi-day itinerary analysis comparing Kiyomizu-dera and Nishiki. " * 25
    main_model = RecordingScriptedModel(
        responses=[
            AIMessage(
                content=long_reasoning,
                tool_calls=[{"id": "c1", "name": "get_trip_planning_brief", "args": {}}],
            ),
            AIMessage(
                content=long_reasoning,
                tool_calls=[{"id": "c2", "name": "search_places", "args": {"limit": 5}}],
            ),
            AIMessage(
                content=long_reasoning,
                tool_calls=[
                    {
                        "id": "c3",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "incomplete",
                            "summary": "Partial progress after compaction.",
                            "blockers": ["Needs more work."],
                        },
                    }
                ],
            ),
            AIMessage(content="Done after summarization."),
        ]
    )
    summary_model = RecordingScriptedModel(
        responses=[
            AIMessage(
                content="Summary: Researched Kyoto brief and places; remaining budget intact.",
                usage_metadata={"input_tokens": 500, "output_tokens": 40, "total_tokens": 540},
            )
        ]
    )

    # Very tight effective message budget so post-pruning AI messages exceed 80%
    budget = PlannerBudget(
        max_model_calls=10,
        max_tool_calls=10,
        context=ContextBudgetConfig(
            model_context_window=8000,
            output_token_reserve=1000,
            tool_schema_overhead_tokens=1500,
            domain_state_reserve_tokens=1000,
            safety_margin_tokens=500,
            pruning_trigger_ratio=0.05,
            summarization_trigger_ratio=0.10,  # 400 tokens
            keep_recent_tool_uses=1,
        ),
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-1",
            goal="Plan Kyoto",
            budget=budget,
        ),
        model=main_model,
        summary_model=summary_model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    assert result.metrics.summarization_count >= 1
    assert result.metrics.summary_model_calls >= 1
    # Main model calls still accurately counted across compaction
    assert result.metrics.main_model_calls == 4
    assert result.metrics.model_calls == result.metrics.main_model_calls + result.metrics.summary_model_calls


def test_c03_summary_failure_degrades_gracefully_without_fabricating_summary() -> None:
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    long_reasoning = "Comparing Kyoto options for autumn foliage and walking pace. " * 25
    main_model = RecordingScriptedModel(
        responses=[
            AIMessage(
                content=long_reasoning,
                tool_calls=[{"id": "c1", "name": "get_trip_planning_brief", "args": {}}],
            ),
            AIMessage(
                content=long_reasoning,
                tool_calls=[
                    {
                        "id": "c2",
                        "name": "submit_planner_outcome",
                        "args": {
                            "status": "incomplete",
                            "summary": "Continued safely despite summary error.",
                            "blockers": ["Pending draft."],
                        },
                    }
                ],
            ),
            AIMessage(content="Finished safely."),
        ]
    )
    failing_summary_model = RecordingScriptedModel(
        responses=[],
        fail_with="Simulated summary provider 503",
    )

    budget = PlannerBudget(
        max_model_calls=8,
        max_tool_calls=8,
        context=ContextBudgetConfig(
            model_context_window=8000,
            output_token_reserve=1000,
            tool_schema_overhead_tokens=1500,
            domain_state_reserve_tokens=1000,
            safety_margin_tokens=500,
            pruning_trigger_ratio=0.05,
            summarization_trigger_ratio=0.08,
            keep_recent_tool_uses=1,
        ),
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-1",
            goal="Plan Kyoto",
            budget=budget,
        ),
        model=main_model,
        summary_model=failing_summary_model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    # No fake summary fabricated; run degraded cleanly and finished normally
    assert result.metrics.summarization_count == 0
    assert result.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION
    assert result.status is PlannerOutcomeStatus.INCOMPLETE


def test_c04_context_budget_guard_blocks_oversized_model_call() -> None:
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

    main_model = RecordingScriptedModel(responses=[AIMessage(content="Should not run")])
    # Impossibly small context window so system + tool schemas + output reserve exceed it
    budget = PlannerBudget(
        context=ContextBudgetConfig(
            model_context_window=500,
            output_token_reserve=300,
            tool_schema_overhead_tokens=400,
            domain_state_reserve_tokens=100,
            safety_margin_tokens=50,
        )
    )

    result = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-1",
            goal="Plan Kyoto",
            budget=budget,
        ),
        model=main_model,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )

    assert result.metrics.termination_reason is ExecutionTerminationReason.CONTEXT_BUDGET_EXHAUSTED
    assert result.metrics.context_budget_exhausted is True
    assert result.status is PlannerOutcomeStatus.INCOMPLETE
    # Oversized request was NEVER sent to the main model
    assert len(main_model.recorded_batches) == 0


# ---------------------------------------------------------------------------
# C. Token-aware Context Budget across EN / ZH / JA / JSON (C05)
# ---------------------------------------------------------------------------


def test_c05_token_counting_multilingual_and_budget_reserves() -> None:
    en_tokens = estimate_text_tokens("Visit Kiyomizu-dera temple in Kyoto at 09:00 AM.")
    zh_tokens = estimate_text_tokens("上午九点游览京都清水寺，午餐去锦市场品尝素食料理。")
    ja_tokens = estimate_text_tokens("午前9時に京都の清水寺を訪れ、昼食は錦市場でいただきます。")
    json_tokens = estimate_text_tokens(
        json.dumps({"place_id": "kyoto-kiyomizu", "price": 5.0, "currency": "USD"})
    )

    assert en_tokens > 5
    assert zh_tokens > 10
    assert ja_tokens > 10
    assert json_tokens > 10

    cfg = ContextBudgetConfig(
        model_context_window=64_000,
        output_token_reserve=4_096,
        tool_schema_overhead_tokens=3_200,
        domain_state_reserve_tokens=2_400,
        safety_margin_tokens=2_000,
        pruning_trigger_ratio=0.45,
        summarization_trigger_ratio=0.80,
    )
    assert cfg.effective_message_budget == 64_000 - (4_096 + 3_200 + 2_400 + 2_000)
    assert cfg.pruning_trigger_tokens == int(cfg.effective_message_budget * 0.45)
    assert cfg.summarization_trigger_tokens == int(cfg.effective_message_budget * 0.80)


# ---------------------------------------------------------------------------
# D & E. Native Async Runtime, Deadline, Cancellation & Lifecycle (C06–C07)
# ---------------------------------------------------------------------------


def test_c06_native_async_runtime_end_to_end_with_async_providers() -> None:
    async def _run() -> None:
        brief = _kyoto_brief()
        trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
        place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

        async def _async_search(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Kiyomizu-dera Official",
                            "url": "https://kiyomizudera.example.org/visit",
                            "snippet": "Open daily 06:00-18:00. Admission USD 5.",
                        }
                    ]
                },
            )

        async def _async_route(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "properties": {
                                "distance": 1800,
                                "time": 1320,
                                "mode": "walk",
                            }
                        }
                    ]
                },
            )

        search_adapter = DeepSeekSearchAdapter(
            api_key="test-key",
            async_transport=httpx.MockTransport(_async_search),
        )
        routing_adapter = GeoapifyRoutingAdapter(
            api_key="test-key",
            async_transport=httpx.MockTransport(_async_route),
        )

        model = RecordingScriptedModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {"id": "t1", "name": "get_trip_planning_brief", "args": {}},
                        {"id": "t2", "name": "search_places", "args": {"limit": 5}},
                        {"id": "t3", "name": "search_web", "args": {"query": "Kiyomizu-dera hours"}},
                    ],
                ),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "t4",
                            "name": "get_route",
                            "args": {
                                "origin_place_id": "kyoto-kiyomizu",
                                "destination_place_id": "kyoto-nishiki",
                                "mode": "walk",
                            },
                        }
                    ],
                ),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "t5",
                            "name": "update_draft_itinerary",
                            "args": {
                                "days": [
                                    {
                                        "day_index": 1,
                                        "day_date": "2026-10-10",
                                        "theme": "Higashiyama & Market",
                                        "activities": [
                                            {
                                                "place_id": "kyoto-kiyomizu",
                                                "start_hour": 9.0,
                                                "duration_min": 90,
                                                "rationale": "Morning temple",
                                            },
                                            {
                                                "place_id": "kyoto-nishiki",
                                                "start_hour": 12.0,
                                                "duration_min": 60,
                                                "rationale": "Lunch",
                                            },
                                        ],
                                        "planned_legs": [
                                            {
                                                "origin_place_id": "kyoto-kiyomizu",
                                                "destination_place_id": "kyoto-nishiki",
                                                "mode": "walk",
                                            }
                                        ],
                                    },
                                    {
                                        "day_index": 2,
                                        "day_date": "2026-10-11",
                                        "theme": "Second Day",
                                        "activities": [
                                            {
                                                "place_id": "kyoto-fushimi",
                                                "start_hour": 10.0,
                                                "duration_min": 90,
                                                "rationale": "Morning shrine visit",
                                            }
                                        ],
                                    },
                                ],
                                "assumptions": ["Walking between venues."],
                            },
                        }
                    ],
                ),
                AIMessage(
                    content="",
                    tool_calls=[{"id": "t6", "name": "validate_draft_itinerary", "args": {}}],
                ),
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "id": "t7",
                            "name": "submit_planner_outcome",
                            "args": {
                                "status": "completed",
                                "summary": "Validated 2-day Kyoto itinerary.",
                            },
                        }
                    ],
                ),
                AIMessage(content="All set!"),
            ]
        )

        result = await run_planner_agent_async(
            PlannerRequest(
                trip_id=brief.trip_id,
                actor_membership_id="m-1",
                goal="Plan 2 days in Kyoto",
                budget=PlannerBudget(
                    lifecycle=LifecycleConfig(overall_deadline_seconds=15.0)
                ),
            ),
            model=model,
            trip_reader=trip_reader,
            place_reader=place_reader,
            web_search_providers=(search_adapter,),
            routing_provider=routing_adapter,
        )

        assert result.status is PlannerOutcomeStatus.COMPLETED
        assert result.metrics.termination_reason is ExecutionTerminationReason.NORMAL_COMPLETION
        assert result.metrics.wall_clock_timeout_enforced is True
        assert result.metrics.cleanup_completed is True
        assert result.metrics.web_search_requests == 1
        assert result.metrics.route_queries == 1
        assert result.metrics.main_model_calls == 6

    asyncio.run(_run())


def test_c06_overall_deadline_interrupts_slow_async_model_and_never_claims_completed() -> None:
    async def _run() -> None:
        brief = _kyoto_brief()
        trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
        place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

        slow_model = RecordingScriptedModel(
            responses=[AIMessage(content="Too slow")],
            delay_seconds=2.0,
        )

        result = await run_planner_agent_async(
            PlannerRequest(
                trip_id=brief.trip_id,
                actor_membership_id="m-1",
                goal="Plan Kyoto",
                budget=PlannerBudget(
                    lifecycle=LifecycleConfig(
                        overall_deadline_seconds=0.15,
                        finalization_reserve_seconds=0.02,
                    )
                ),
            ),
            model=slow_model,
            trip_reader=trip_reader,
            place_reader=place_reader,
        )

        assert result.metrics.termination_reason is ExecutionTerminationReason.DEADLINE_EXCEEDED
        assert result.metrics.cancellation_state is CancellationState.TERMINATED
        assert result.metrics.wall_clock_timeout_enforced is True
        assert result.metrics.cleanup_completed is True
        assert result.status is PlannerOutcomeStatus.INCOMPLETE

    asyncio.run(_run())


def test_c06_caller_cancellation_interrupts_run_and_fences_late_commits() -> None:
    async def _run() -> None:
        brief = _kyoto_brief()
        trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
        place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
        cancel_event = asyncio.Event()

        slow_model = RecordingScriptedModel(
            responses=[AIMessage(content="Never completes")],
            delay_seconds=2.0,
        )

        async def _trigger_cancel() -> None:
            await asyncio.sleep(0.08)
            cancel_event.set()

        canceller = asyncio.create_task(_trigger_cancel())
        try:
            result = await run_planner_agent_async(
                PlannerRequest(
                    trip_id=brief.trip_id,
                    actor_membership_id="m-1",
                    goal="Plan Kyoto",
                    budget=PlannerBudget(
                        lifecycle=LifecycleConfig(overall_deadline_seconds=10.0)
                    ),
                ),
                model=slow_model,
                trip_reader=trip_reader,
                place_reader=place_reader,
                cancel_event=cancel_event,
            )
        finally:
            await canceller

        assert result.metrics.termination_reason is ExecutionTerminationReason.CALLER_CANCELLED
        assert result.metrics.cancellation_state is CancellationState.TERMINATED
        assert result.status is PlannerOutcomeStatus.INCOMPLETE
        assert result.metrics.cleanup_completed is True

        # Verify state-commit fence rejects late writes after termination
        ctrl = RunLifecycleController(
            lifecycle=LifecycleConfig(overall_deadline_seconds=10.0),
            concurrency=ConcurrencyConfig(),
        )
        assert ctrl.can_commit_state() is True
        ctrl.close_and_record_termination(ExecutionTerminationReason.CALLER_CANCELLED)
        assert ctrl.can_commit_state() is False
        # Idempotent single-finalization: cannot overwrite CALLER_CANCELLED with NORMAL_COMPLETION
        ctrl.close_and_record_termination(ExecutionTerminationReason.NORMAL_COMPLETION)
        assert ctrl.termination_reason is ExecutionTerminationReason.CALLER_CANCELLED

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# F. Application-level Snapshot & Recovery-ready State (C08)
# ---------------------------------------------------------------------------


def test_c08_snapshot_roundtrip_reauthorization_and_unbacked_fact_downgrade() -> None:
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader(
        {brief.trip_id: brief},
        {brief.trip_id: {"m-1"}},
    )
    workspace = PlanningWorkspace(
        run_id="run-snap",
        trip_id=brief.trip_id,
        actor_membership_id="m-1",
        brief=brief,
    )
    places = _kyoto_places()
    for p in places:
        workspace.evidence_by_place_id[p.place_id] = p

    # Record one backed fact (with real raw source) and one unbacked fact (empty excerpt/source)
    hit = workspace.evidence_store.register_web_hit(
        title="Kiyomizu Official",
        url="https://kiyomizudera.example.org/tickets",
        snippet="Kiyomizu-dera Adult admission is USD 5 per person.",
        summary="",
        source_provider="deepseek_search",
    )
    backed, _ = workspace.evidence_store.record_candidate_fact(
        subject_place_id="kyoto-kiyomizu",
        fact_type="price",
        value=5.0,
        source_evidence_id=hit.evidence_id,
        supporting_excerpt="Kiyomizu-dera Adult admission is USD 5 per person.",
        currency="USD",
        unit="per_person",
        audience="adult",
        subject_entity_name="Kiyomizu-dera",
        verified_entity_names=("Kiyomizu-dera",),
    )
    unbacked = FactEvidence(
        evidence_id="ev-fact-unbacked-01",
        subject_place_id="kyoto-nishiki",
        fact_type="ticket_price",
        value=20.0,
        source_provider="deepseek_search",
        original_source_url="",
        retrieval_timestamp=datetime.now(timezone.utc).isoformat(),
        supporting_excerpt="",
        status=EvidenceStatus.SUPPORTED,
        currency="USD",
        verification_level=VerificationLevel.CONSTRAINT_ELIGIBLE,
    )
    workspace.evidence_store.facts_by_id[unbacked.evidence_id] = unbacked

    snap = export_run_snapshot(
        workspace=workspace,
        goal="Plan 2 days in Kyoto",
        consumed_usage={"web_search_requests": 3, "route_queries": 1},
    )
    raw_json = serialize_run_snapshot(snap)

    # Zero credentials or raw sessions in serialized snapshot
    assert "api_key" not in raw_json.lower()
    assert "bearer" not in raw_json.lower()

    restored_snap = deserialize_run_snapshot(raw_json)
    assert restored_snap.consumed_usage["web_search_requests"] == 3

    # Cross-trip or unauthorized actor MUST fail closed
    with pytest.raises(PlannerAuthorizationError):
        restore_workspace_from_snapshot(
            snapshot=restored_snap,
            trip_reader=trip_reader,
            expected_actor_membership_id="m-intruder",
            expected_trip_id=brief.trip_id,
        )
    with pytest.raises(PlannerAuthorizationError):
        restore_workspace_from_snapshot(
            snapshot=restored_snap,
            trip_reader=trip_reader,
            expected_actor_membership_id="m-1",
            expected_trip_id="trip-other",
        )

    # Authorized restore preserves backed fact and downgrades unbacked fact
    restored_ws, restored_usage = restore_workspace_from_snapshot(
        snapshot=restored_snap,
        trip_reader=trip_reader,
        expected_actor_membership_id="m-1",
        expected_trip_id=brief.trip_id,
    )
    assert restored_usage["web_search_requests"] == 3
    assert "kyoto-kiyomizu" in restored_ws.evidence_by_place_id

    f_backed = restored_ws.evidence_store.facts_by_id[backed.evidence_id]
    assert f_backed.status is EvidenceStatus.SUPPORTED
    assert f_backed.verification_level is VerificationLevel.CONSTRAINT_ELIGIBLE

    f_unbacked = restored_ws.evidence_store.facts_by_id[unbacked.evidence_id]
    assert f_unbacked.status is EvidenceStatus.UNKNOWN
    assert f_unbacked.verification_level is VerificationLevel.UNVERIFIED


# ---------------------------------------------------------------------------
# G. Bounded Concurrency & Atomic Budget Reservation (C10)
# ---------------------------------------------------------------------------


def test_c10_bounded_concurrency_semaphore_and_atomic_budget_reservation() -> None:
    async def _run() -> None:
        in_flight = 0
        max_seen = 0

        async def _slow_search(request: httpx.Request) -> httpx.Response:
            nonlocal in_flight, max_seen
            in_flight += 1
            max_seen = max(max_seen, in_flight)
            await asyncio.sleep(0.05)
            in_flight -= 1
            q = json.loads(request.content.decode())["query"]
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": f"Result {q}",
                            "url": f"https://example.org/{q}",
                            "snippet": f"Snippet for {q}",
                        }
                    ]
                },
            )

        provider = TavilySearchAdapter(
            api_key="test-key",
            async_transport=httpx.MockTransport(_slow_search),
        )
        lifecycle = RunLifecycleController(
            lifecycle=LifecycleConfig(overall_deadline_seconds=10.0),
            concurrency=ConcurrencyConfig(max_external_io_concurrency=2),
        )
        router = AdaptiveResearchRouter(
            budget=ResearchBudget(max_web_searches=3),
            evidence_store=EvidenceStore(),
            protected_registry=ProtectedDataRegistry(),
            web_search_providers=(provider,),
            lifecycle=lifecycle,
        )

        # Launch 5 concurrent distinct searches against budget=3 and concurrency=2
        outcomes = await asyncio.gather(
            *[
                router.asearch_web(query=f"query-{i}", mode=SearchMode.STANDARD)
                for i in range(5)
            ]
        )
        ok_count = sum(1 for o in outcomes if o.status == "ok")
        budget_exceeded_count = sum(1 for o in outcomes if o.status == "budget_exceeded")

        assert max_seen <= 2
        assert ok_count == 3
        assert budget_exceeded_count == 2
        assert router.usage.web_search_requests == 3

    asyncio.run(_run())


def test_c06_summary_model_obeys_overall_deadline() -> None:
    """Slow summary model call during compaction MUST obey Overall Deadline (not be swallowed)."""

    async def _run() -> None:
        brief = _kyoto_brief()
        trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
        place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

        long_reasoning = "Detailed Kyoto itinerary trade-offs across temples and gardens. " * 25
        main_model = RecordingScriptedModel(
            responses=[
                AIMessage(
                    content=long_reasoning,
                    tool_calls=[{"id": "c1", "name": "get_trip_planning_brief", "args": {}}],
                ),
                AIMessage(
                    content=long_reasoning,
                    tool_calls=[{"id": "c2", "name": "search_places", "args": {"limit": 5}}],
                ),
                AIMessage(content="Should not reach here."),
            ]
        )
        slow_summary_model = RecordingScriptedModel(
            responses=[AIMessage(content="Too slow summary")],
            delay_seconds=2.0,
        )

        budget = PlannerBudget(
            max_model_calls=8,
            max_tool_calls=8,
            context=ContextBudgetConfig(
                model_context_window=8000,
                output_token_reserve=1000,
                tool_schema_overhead_tokens=1500,
                domain_state_reserve_tokens=1000,
                safety_margin_tokens=500,
                pruning_trigger_ratio=0.05,
                summarization_trigger_ratio=0.08,
                keep_recent_tool_uses=1,
            ),
            lifecycle=LifecycleConfig(
                overall_deadline_seconds=0.2,
                finalization_reserve_seconds=0.02,
            ),
        )

        result = await run_planner_agent_async(
            PlannerRequest(
                trip_id=brief.trip_id,
                actor_membership_id="m-1",
                goal="Plan Kyoto",
                budget=budget,
            ),
            model=main_model,
            summary_model=slow_summary_model,
            trip_reader=trip_reader,
            place_reader=place_reader,
        )

        assert result.metrics.termination_reason is ExecutionTerminationReason.DEADLINE_EXCEEDED
        assert result.status is PlannerOutcomeStatus.INCOMPLETE
        assert result.metrics.cleanup_completed is True

    asyncio.run(_run())


def test_c06_sync_db_timeout_during_init_tracks_unfinished_op() -> None:
    """Slow sync DB reader hitting Overall Deadline terminates cleanly and records unfinished op."""
    import time as _time

    class _SlowTripReader:
        def read_trip_brief(self, *, trip_id: str, actor_membership_id: str) -> TripPlanningBrief:
            _time.sleep(0.35)
            return _kyoto_brief(trip_id)

    async def _run() -> None:
        place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
        model = RecordingScriptedModel(responses=[AIMessage(content="Unused")])

        result = await run_planner_agent_async(
            PlannerRequest(
                trip_id="trip-slow-db",
                actor_membership_id="m-1",
                goal="Plan Kyoto",
                budget=PlannerBudget(
                    lifecycle=LifecycleConfig(
                        overall_deadline_seconds=0.1,
                        finalization_reserve_seconds=0.01,
                    )
                ),
            ),
            model=model,
            trip_reader=_SlowTripReader(),  # type: ignore[arg-type]
            place_reader=place_reader,
        )

        assert result.metrics.termination_reason is ExecutionTerminationReason.DEADLINE_EXCEEDED
        assert result.status is PlannerOutcomeStatus.INCOMPLETE
        assert result.metrics.cleanup_completed is True
        assert result.metrics.unfinished_sync_operations >= 1
        assert len(model.recorded_batches) == 0

    asyncio.run(_run())
