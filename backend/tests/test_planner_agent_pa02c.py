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
    # The PA-03A skeleton tool expands the real tool schema. Keep this fixture
    # large enough to test pruning order rather than preflight exhaustion.
    budget = PlannerBudget(
        max_model_calls=10,
        max_tool_calls=10,
        context=ContextBudgetConfig(
            model_context_window=9500,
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
    # (window=12000 accounts for actual measured 12-tool JSON schemas ~5k tokens)
    budget = PlannerBudget(
        max_model_calls=10,
        max_tool_calls=10,
        context=ContextBudgetConfig(
            model_context_window=12000,
            output_token_reserve=1000,
            tool_schema_overhead_tokens=1500,
            domain_state_reserve_tokens=1000,
            safety_margin_tokens=500,
            pruning_trigger_ratio=0.05,
            summarization_trigger_ratio=0.06,  # ~480 tokens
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
            model_context_window=9500,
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
                model_context_window=9500,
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


# ---------------------------------------------------------------------------
# PA-02C Targeted Corrections Regressions (FIX-01 through FIX-06)
# ---------------------------------------------------------------------------


def test_fix01_async_places_chain_and_atomic_workspace_commit_fence() -> None:
    """Async search_places & get_place_details use async Geoapify; closed run rejects late writes."""
    from app.agents.planner_agent import GeoapifyPlacesAdapter

    async def _run() -> None:
        calls: list[str] = []

        async def _geo_handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            calls.append(path)
            if "geocode" in path:
                return httpx.Response(200, json={"results": [{"place_id": "city-kyoto"}]})
            if "place-details" in path:
                return httpx.Response(
                    200,
                    json={
                        "features": [
                            {
                                "properties": {
                                    "place_id": "gp-101",
                                    "name": "Philosopher's Path",
                                    "categories": ["tourism.sights"],
                                    "lat": 35.0268,
                                    "lon": 135.7955,
                                    "opening_hours": "Mo-Su 00:00-24:00",
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "features": [
                        {
                            "properties": {
                                "place_id": "gp-101",
                                "name": "Philosopher's Path",
                                "categories": ["tourism.sights"],
                                "lat": 35.0268,
                                "lon": 135.7955,
                            }
                        }
                    ]
                },
            )

        brief = _kyoto_brief()
        trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
        empty_place_reader = InMemoryPlaceEvidenceReader({})
        geo_adapter = GeoapifyPlacesAdapter(
            api_key="test-key",
            async_transport=httpx.MockTransport(_geo_handler),
        )
        lifecycle = RunLifecycleController(
            lifecycle=LifecycleConfig(overall_deadline_seconds=10.0),
            concurrency=ConcurrencyConfig(),
        )
        ws = PlanningWorkspace(
            run_id="run-fix01",
            trip_id=brief.trip_id,
            actor_membership_id="m-1",
            brief=brief,
        )
        router = AdaptiveResearchRouter(
            budget=ResearchBudget(),
            evidence_store=ws.evidence_store,
            protected_registry=ws.protected_registry,
            place_reader=empty_place_reader,
            geo_provider=geo_adapter,
            lifecycle=lifecycle,
        )
        tools_by_name = {
            t.name: t
            for t in build_planner_tools(
                workspace=ws,
                trip_reader=trip_reader,
                place_reader=empty_place_reader,
                research_router=router,
                lifecycle=lifecycle,
            )
        }

        # 1. Async search_places -> async router -> async Geoapify adapter
        res = await tools_by_name["search_places"].ainvoke({"query": "Philosopher"})
        assert res["status"] == "ok"
        assert res["count"] == 1
        assert "geoapify:gp-101" in ws.evidence_by_place_id
        assert any("places" in c for c in calls)

        # 2. Async get_place_details for an uncached geoapify ID
        ws.evidence_by_place_id.clear()
        det = await tools_by_name["get_place_details"].ainvoke(
            {"place_id": "geoapify:gp-101"}
        )
        assert det["status"] == "found"
        assert any("place-details" in c for c in calls)

        # 3. Close lifecycle -> atomic commit fence rejects ALL late workspace writes
        lifecycle.close_and_record_termination(ExecutionTerminationReason.CALLER_CANCELLED)
        late_fact = tools_by_name["record_research_fact"].invoke(
            {
                "subject_place_id": "geoapify:gp-101",
                "fact_type": "price",
                "value": 0.0,
                "supporting_excerpt": "Free path",
            }
        )
        assert late_fact["status"] == "rejected"
        late_outcome = tools_by_name["submit_planner_outcome"].invoke(
            {"status": "completed", "summary": "Should be ignored"}
        )
        assert late_outcome["recorded"] is False
        assert ws.proposed_outcome is None

    asyncio.run(_run())


def test_fix02_structured_cancellation_reclaims_tasks_on_external_cancel_and_init_error() -> None:
    """External Task.cancel(), simultaneous deadline+cancel_event, and init auth error clean up cleanly."""

    async def _run() -> None:
        brief = _kyoto_brief()
        trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
        place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})

        # Case A: External task.cancel() on run_planner_agent_async
        slow_model = RecordingScriptedModel(
            responses=[AIMessage(content="Never")],
            delay_seconds=3.0,
        )
        cancel_event = asyncio.Event()
        outer_task = asyncio.create_task(
            run_planner_agent_async(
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
        )
        await asyncio.sleep(0.06)
        outer_task.cancel()
        result = await outer_task
        assert result.metrics.termination_reason is ExecutionTerminationReason.CALLER_CANCELLED
        assert result.metrics.cleanup_completed is True
        assert result.status is PlannerOutcomeStatus.INCOMPLETE

        # Verify no orphaned invoke_task/cancel_task remains running in the loop
        await asyncio.sleep(0.02)
        pending_others = [
            t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()
        ]
        assert pending_others == []

        # Case B: Init authorization failure propagates cleanly
        with pytest.raises(PlannerAuthorizationError):
            await run_planner_agent_async(
                PlannerRequest(
                    trip_id=brief.trip_id,
                    actor_membership_id="m-unauthorized",
                    goal="Plan Kyoto",
                ),
                model=RecordingScriptedModel(responses=[]),
                trip_reader=trip_reader,
                place_reader=place_reader,
            )

    asyncio.run(_run())


def test_fix03_async_adaptive_search_parity_crosscheck_supplementary_retry_and_budget() -> None:
    """asearch_web preserves cross_check fusion, supplementary selection, timeout retry, and budget cap."""

    async def _run() -> None:
        ds_calls = 0
        tv_calls = 0

        async def _ds_handler(request: httpx.Request) -> httpx.Response:
            nonlocal ds_calls
            ds_calls += 1
            q = json.loads(request.content.decode())["query"]
            if q == "flaky-timeout" and ds_calls == 1:
                raise httpx.ReadTimeout("Simulated timeout")
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Shared Official Page",
                            "url": "https://kyoto.example.org/shared",
                            "snippet": "Official details from DeepSeek.",
                        },
                        {
                            "title": "DeepSeek Unique",
                            "url": "https://ds-only.example.org/page",
                            "snippet": "Unique DS hit.",
                        },
                    ]
                },
            )

        async def _tv_handler(request: httpx.Request) -> httpx.Response:
            nonlocal tv_calls
            tv_calls += 1
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Shared Official Page (via Tavily)",
                            "url": "https://kyoto.example.org/shared",
                            "content": "Official details from Tavily.",
                        },
                        {
                            "title": "Tavily Unique",
                            "url": "https://tv-only.example.org/page",
                            "content": "Unique TV hit.",
                        },
                    ]
                },
            )

        ds = DeepSeekSearchAdapter(
            api_key="k1", async_transport=httpx.MockTransport(_ds_handler)
        )
        tv = TavilySearchAdapter(
            api_key="k2", async_transport=httpx.MockTransport(_tv_handler)
        )
        lifecycle = RunLifecycleController(
            lifecycle=LifecycleConfig(overall_deadline_seconds=10.0),
            concurrency=ConcurrencyConfig(),
        )
        router = AdaptiveResearchRouter(
            budget=ResearchBudget(max_web_searches=6, max_retries=1),
            evidence_store=EvidenceStore(),
            protected_registry=ProtectedDataRegistry(),
            web_search_providers=(ds, tv),
            lifecycle=lifecycle,
        )

        # 1. Timeout followed by bounded async retry succeeds
        retry_res = await router.asearch_web(query="flaky-timeout", mode=SearchMode.STANDARD)
        assert retry_res.status == "ok"
        assert router.usage.retries == 1

        # 2. Supplementary mode selects the previously untried provider (Tavily)
        supp_res = await router.asearch_web(query="flaky-timeout", mode=SearchMode.SUPPLEMENTARY)
        assert supp_res.status == "ok"
        assert supp_res.providers_used == ("tavily_search",)

        # 3. Cross-check queries BOTH providers and fuses/deduplicates canonical URLs
        cc_res = await router.asearch_web(query="kyoto cross check", mode=SearchMode.CROSS_CHECK)
        assert cc_res.status == "ok"
        assert set(cc_res.providers_used) == {"deepseek_search", "tavily_search"}
        assert "https://kyoto.example.org/shared" in cc_res.shared_original_urls
        assert len(cc_res.hits) == 3  # 1 shared deduplicated + 1 DS unique + 1 TV unique

        # 4. Budget exhausted stops before launching new requests (used 2+1+2=5 of 6, 1 left)
        _ = await router.asearch_web(query="last-slot", mode=SearchMode.STANDARD)
        exhausted = await router.asearch_web(query="over-budget", mode=SearchMode.STANDARD)
        assert exhausted.status == "budget_exceeded"
        assert router.usage.web_search_requests == 6

    asyncio.run(_run())


def test_fix04_context_integrity_priority_anchor_workspace_recovery_and_pagination_cap() -> None:
    """Priority anchor never drops hard constraints; read_research_evidence recovers places/routes & reconciles pagination."""
    from app.agents.planner_agent import (
        ContextBudgetExhaustedError,
        RouteEvidence,
        build_domain_state_anchor,
    )

    brief = _kyoto_brief()
    ws = PlanningWorkspace(
        run_id="run-fix04",
        trip_id=brief.trip_id,
        actor_membership_id="m-1",
        brief=brief,
    )
    for p in _kyoto_places():
        ws.evidence_by_place_id[p.place_id] = p

    # 1. Priority-tiered anchor preserves ALL hard constraints; raises if essentials exceed max_chars
    anchor_ok = build_domain_state_anchor(
        workspace=ws,
        todos=[{"content": "Long optional todo " * 40, "status": "in_progress"}],
        goal="Plan Kyoto",
        remaining_research_summary={"web_searches": 5},
        max_chars=450,
    )
    assert "Required constraints are enforced by the server" in anchor_ok
    assert "budget_ceiling" not in anchor_ok
    assert "2026-10-10..2026-10-11" in anchor_ok

    with pytest.raises(ContextBudgetExhaustedError):
        build_domain_state_anchor(
            workspace=ws,
            todos=None,
            goal="Plan Kyoto",
            remaining_research_summary={},
            max_chars=80,
        )

    # 2. Nested payload capping strictly respects max_chars
    nested = {
        "status": "ok",
        "details": {"deep": {"items": ["very long string " * 30 for _ in range(10)]}},
    }
    capped_nested = cap_tool_output(nested, max_chars=350)
    assert len(json.dumps(capped_nested, ensure_ascii=False)) <= 350
    assert capped_nested["output_truncated"] is True

    # 3. read_research_evidence recovers stored Place & Route at zero provider cost
    #    AND reconciles pagination cursor/has_more when cap_tool_output trims facts!
    route = RouteEvidence(
        route_evidence_id="route-fix04-1",
        origin_place_id="kyoto-kiyomizu",
        destination_place_id="kyoto-nishiki",
        origin_lat=34.9949,
        origin_lon=135.7850,
        destination_lat=35.0050,
        destination_lon=135.7649,
        direction_key="kyoto-kiyomizu->kyoto-nishiki",
        mode=TransportMode.WALK,
        route_distance_m=1800.0,
        walking_distance_m=1800.0,
        estimated_duration_sec=1320.0,
        provider="geoapify_routing",
        retrieval_timestamp=datetime.now(timezone.utc).isoformat(),
    )
    ws.route_evidence_by_id[route.route_evidence_id] = route

    for i in range(6):
        h = ws.evidence_store.register_web_hit(
            title=f"Source {i}",
            url=f"https://example.org/f{i}",
            snippet=f"Kiyomizu-dera Adult admission is USD {10 + i} per person. " + ("Note " * 25),
            summary="",
            source_provider="deepseek_search",
        )
        ws.evidence_store.record_candidate_fact(
            subject_place_id="kyoto-kiyomizu",
            fact_type="price",
            value=10.0 + i,
            source_evidence_id=h.evidence_id,
            supporting_excerpt=f"Kiyomizu-dera Adult admission is USD {10 + i} per person.",
            currency="USD",
            unit="per_person",
            audience="adult",
            verified_entity_names=("Kiyomizu-dera",),
        )

    trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
    tools_by_name = {
        t.name: t
        for t in build_planner_tools(
            workspace=ws,
            trip_reader=trip_reader,
            place_reader=place_reader,
            research_budget=ResearchBudget(max_tool_output_chars=1400),
        )
    }

    route_rec = tools_by_name["read_research_evidence"].invoke(
        {"evidence_id": "route-fix04-1"}
    )
    assert route_rec["stored_route"]["route_evidence_id"] == "route-fix04-1"

    place_rec = tools_by_name["read_research_evidence"].invoke(
        {"subject_place_id": "kyoto-kiyomizu", "limit": 6, "cursor": 0}
    )
    assert place_rec["stored_place"]["place_id"] == "kyoto-kiyomizu"
    # Pagination MUST match actual returned facts (never skipping trimmed items)
    returned_n = len(place_rec["facts"])
    assert place_rec["returned_fact_count"] == returned_n
    if returned_n < place_rec["total_fact_count"]:
        assert place_rec["has_more"] is True
        assert place_rec["next_cursor"] == returned_n


def test_fix05_atomic_model_budget_failed_attempts_partial_usage_and_summary_limit() -> None:
    """Atomic pre-call reservation, failed attempt tracking, partial usage flag, and explicit summary cap."""
    from app.agents.planner_agent import (
        BudgetedChatModel,
        ModelCallBudgetExceededError,
        build_deepseek_chat_model,
    )

    # 1. build_deepseek_chat_model disables hidden SDK retries
    ds_model = build_deepseek_chat_model(api_key="test-key-unused")
    assert getattr(ds_model, "max_retries", None) == 0

    # 2. Failed attempt still consumes attempt budget & is tracked; partial usage sets token_usage_complete=False
    lifecycle = RunLifecycleController(
        lifecycle=LifecycleConfig(overall_deadline_seconds=10.0),
        concurrency=ConcurrencyConfig(),
    )
    mixed_inner = RecordingScriptedModel(
        responses=[
            AIMessage(
                content="Call 1 with usage",
                usage_metadata={"input_tokens": 100, "output_tokens": 25, "total_tokens": 125},
            ),
            AIMessage(content="Call 2 without usage metadata"),
        ]
    )
    budgeted = BudgetedChatModel(
        inner=mixed_inner,
        lifecycle=lifecycle,
        role="main",
        max_role_calls=3,
        max_total_calls=3,
    )
    budgeted.invoke([HumanMessage(content="Hi 1")])
    assert lifecycle.model_usage.token_usage_complete is True
    budgeted.invoke([HumanMessage(content="Hi 2")])
    # Partial usage MUST NOT claim token_usage_complete=True
    assert lifecycle.model_usage.token_usage_complete is False
    assert lifecycle.model_usage.input_tokens_reported == 100

    failing_inner = RecordingScriptedModel(responses=[], fail_with="Simulated 500")
    budgeted_fail = BudgetedChatModel(
        inner=failing_inner,
        lifecycle=lifecycle,
        role="main",
        max_role_calls=3,
        max_total_calls=3,
    )
    with pytest.raises(RuntimeError, match="Simulated 500"):
        budgeted_fail.invoke([HumanMessage(content="Hi 3")])
    assert lifecycle.model_usage.main_model_attempts == 3
    assert lifecycle.model_usage.failed_model_attempts == 1
    assert lifecycle.model_usage.successful_model_calls == 2

    # 4th attempt is blocked BEFORE hitting the inner model
    with pytest.raises(ModelCallBudgetExceededError):
        budgeted.invoke([HumanMessage(content="Hi 4")])
    assert len(mixed_inner.recorded_batches) == 2

    # 3. Explicit max_summary_model_calls=0 is NOT swallowed by summary fallback
    brief = _kyoto_brief()
    trip_reader = InMemoryTripFactsReader({brief.trip_id: brief}, {brief.trip_id: {"m-1"}})
    place_reader = InMemoryPlaceEvidenceReader({"Kyoto": _kyoto_places()})
    long_reasoning = "Detailed Kyoto itinerary trade-offs across temples and gardens. " * 25
    main_m = RecordingScriptedModel(
        responses=[
            AIMessage(
                content=long_reasoning,
                tool_calls=[{"id": "c1", "name": "get_trip_planning_brief", "args": {}}],
            ),
            AIMessage(
                content=long_reasoning,
                tool_calls=[{"id": "c2", "name": "search_places", "args": {"limit": 5}}],
            ),
            AIMessage(content="Done"),
        ]
    )
    res = run_planner_agent(
        PlannerRequest(
            trip_id=brief.trip_id,
            actor_membership_id="m-1",
            goal="Plan Kyoto",
            budget=PlannerBudget(
                max_model_calls=8,
                max_summary_model_calls=0,
                context=ContextBudgetConfig(
                    model_context_window=12000,
                    output_token_reserve=1000,
                    tool_schema_overhead_tokens=1500,
                    domain_state_reserve_tokens=1000,
                    safety_margin_tokens=500,
                    pruning_trigger_ratio=0.05,
                    summarization_trigger_ratio=0.06,
                    keep_recent_tool_uses=1,
                ),
            ),
        ),
        model=main_m,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )
    assert res.metrics.termination_reason is ExecutionTerminationReason.BUDGET_EXHAUSTED
    assert res.metrics.budget_exhausted is True


def test_fix06_snapshot_evidence_integrity_missing_source_stale_revision_and_validator_rerun() -> None:
    """Missing raw_source downgrades even non-empty excerpt/URL; stale trip_revision downgrades; validator re-runs."""
    from app.agents.planner_agent import AuthoritativePlanSummary

    brief_v1 = _kyoto_brief()
    trip_reader_v1 = InMemoryTripFactsReader(
        {brief_v1.trip_id: brief_v1}, {brief_v1.trip_id: {"m-1"}}
    )
    ws = PlanningWorkspace(
        run_id="run-fix06",
        trip_id=brief_v1.trip_id,
        actor_membership_id="m-1",
        brief=brief_v1,
    )
    for p in _kyoto_places():
        ws.evidence_by_place_id[p.place_id] = p

    # Forged fact with NON-EMPTY excerpt & URL, claiming CONSTRAINT_ELIGIBLE, but NO backing raw_source!
    forged = FactEvidence(
        evidence_id="ev-fact-forged-01",
        subject_place_id="kyoto-kiyomizu",
        fact_type="price",
        value=5.0,
        source_provider="deepseek_search",
        original_source_url="https://kiyomizudera.example.org/tickets",
        retrieval_timestamp=datetime.now(timezone.utc).isoformat(),
        supporting_excerpt="Kiyomizu-dera Adult admission is USD 5 per person.",
        status=EvidenceStatus.SUPPORTED,
        currency="USD",
        unit="per_person",
        audience="adult",
        source_evidence_id="ev-web-nonexistent",
        verification_level=VerificationLevel.CONSTRAINT_ELIGIBLE,
    )
    ws.evidence_store.facts_by_id[forged.evidence_id] = forged

    # Legitimate backed fact
    hit = ws.evidence_store.register_web_hit(
        title="Nishiki Official",
        url="https://nishiki.example.org/menu",
        snippet="Nishiki Market Lunch Adult meal is USD 20 per person.",
        summary="",
        source_provider="deepseek_search",
    )
    legit, _ = ws.evidence_store.record_candidate_fact(
        subject_place_id="kyoto-nishiki",
        fact_type="price",
        value=20.0,
        source_evidence_id=hit.evidence_id,
        supporting_excerpt="Nishiki Market Lunch Adult meal is USD 20 per person.",
        currency="USD",
        unit="per_person",
        audience="adult",
        verified_entity_names=("Nishiki Market Lunch",),
    )

    snap = export_run_snapshot(workspace=ws, goal="Plan Kyoto", consumed_usage={"web_search_requests": 2})
    restored_snap = deserialize_run_snapshot(serialize_run_snapshot(snap))

    # 1. Same revision: forged fact is downgraded to UNKNOWN/UNVERIFIED; legit fact re-verified; validator ran
    ws_fresh, _ = restore_workspace_from_snapshot(
        snapshot=restored_snap,
        trip_reader=trip_reader_v1,
        expected_trip_id=brief_v1.trip_id,
        expected_actor_membership_id="m-1",
    )
    assert ws_fresh.snapshot_stale is False
    assert ws_fresh.last_validation is not None
    assert ws_fresh.evidence_store.facts_by_id[forged.evidence_id].status is EvidenceStatus.UNKNOWN
    assert (
        ws_fresh.evidence_store.facts_by_id[forged.evidence_id].verification_level
        is VerificationLevel.UNVERIFIED
    )
    assert (
        ws_fresh.evidence_store.facts_by_id[legit.evidence_id].verification_level
        is VerificationLevel.CONSTRAINT_ELIGIBLE
    )

    # 2. Stale revision (authoritative trip advanced to revision=2): snapshot marked stale & downgraded
    brief_v2 = TripPlanningBrief(
        trip_id=brief_v1.trip_id,
        trip_name=brief_v1.trip_name,
        destination=brief_v1.destination,
        start_date=brief_v1.start_date,
        end_date=brief_v1.end_date,
        currency=brief_v1.currency,
        participant_count=brief_v1.participant_count,
        hard_constraints=brief_v1.hard_constraints,
        authoritative_plan=AuthoritativePlanSummary(revision=2),
    )
    trip_reader_v2 = InMemoryTripFactsReader(
        {brief_v2.trip_id: brief_v2}, {brief_v2.trip_id: {"m-1"}}
    )
    ws_stale, _ = restore_workspace_from_snapshot(
        snapshot=restored_snap,
        trip_reader=trip_reader_v2,
        expected_trip_id=brief_v2.trip_id,
        expected_actor_membership_id="m-1",
    )
    assert ws_stale.snapshot_stale is True
    assert ws_stale.snapshot_stale_reason is not None
    assert ws_stale.evidence_store.facts_by_id[legit.evidence_id].status is EvidenceStatus.UNKNOWN
    assert (
        ws_stale.evidence_store.facts_by_id[legit.evidence_id].verification_level
        is not VerificationLevel.CONSTRAINT_ELIGIBLE
    )


# ---------------------------------------------------------------------------
# PA-02C Final Closeout Regressions (Queued DB, Usage Completeness, Offloading)
# ---------------------------------------------------------------------------


def test_closeout_queued_sync_db_work_aborts_before_execution_and_distinguishes_running_vs_queued() -> None:
    """Queued sync DB work aborts before fn() on cancellation and stays distinct from running threads."""
    import threading
    import time as _time

    async def _run() -> None:
        started_first = threading.Event()
        release_first = threading.Event()
        executed_second = False

        def _first_op() -> str:
            started_first.set()
            release_first.wait(timeout=2.0)
            return "first-done"

        def _second_op() -> str:
            nonlocal executed_second
            executed_second = True
            return "should-never-run"

        ctrl = RunLifecycleController(
            lifecycle=LifecycleConfig(overall_deadline_seconds=10.0),
            concurrency=ConcurrencyConfig(max_sync_db_workers=1),
        )
        t1 = asyncio.create_task(ctrl.run_sync_db(_first_op))
        await asyncio.to_thread(started_first.wait, 2.0)

        t2 = asyncio.create_task(ctrl.run_sync_db(_second_op))
        await asyncio.sleep(0.05)

        # Running vs queued ops are clearly distinguished
        assert ctrl.unfinished_sync_operations == 1
        assert ctrl.queued_sync_operations == 1

        # Cancel run while t2 is still queued -> t2 must abort BEFORE entering _second_op
        ctrl.request_cancel()
        ctrl.cleanup()
        with pytest.raises((asyncio.CancelledError, Exception)):
            await t2
        assert executed_second is False

        # Release the already-running thread cleanly
        release_first.set()
        res1 = await t1
        assert res1 == "first-done"
        assert ctrl.unfinished_sync_operations == 0

    asyncio.run(_run())


def test_closeout_usage_completeness_false_when_failed_attempt_lacks_usage_but_preserves_partial() -> None:
    """Failed/cancelled attempt without usage sets token_usage_complete=False while keeping partial totals."""
    from app.agents.planner_agent import BudgetedChatModel

    lifecycle = RunLifecycleController(
        lifecycle=LifecycleConfig(overall_deadline_seconds=10.0),
        concurrency=ConcurrencyConfig(),
    )
    ok_model = BudgetedChatModel(
        inner=RecordingScriptedModel(
            responses=[
                AIMessage(
                    content="Confirmed response",
                    usage_metadata={"input_tokens": 120, "output_tokens": 30, "total_tokens": 150},
                )
            ]
        ),
        lifecycle=lifecycle,
        role="main",
        max_role_calls=5,
        max_total_calls=5,
    )
    fail_model = BudgetedChatModel(
        inner=RecordingScriptedModel(responses=[], fail_with="Simulated timeout/error"),
        lifecycle=lifecycle,
        role="main",
        max_role_calls=5,
        max_total_calls=5,
    )

    ok_model.invoke([HumanMessage(content="Call 1")])
    assert lifecycle.model_usage.token_usage_complete is True
    assert lifecycle.model_usage.input_tokens_reported == 120
    assert lifecycle.model_usage.output_tokens_reported == 30

    with pytest.raises(RuntimeError, match="Simulated timeout/error"):
        fail_model.invoke([HumanMessage(content="Call 2")])

    # Must NOT claim usage is complete once a failed attempt lacked provider usage
    assert lifecycle.model_usage.token_usage_complete is False
    # Confirmed partial usage from successful calls is preserved
    assert lifecycle.model_usage.input_tokens_reported == 120
    assert lifecycle.model_usage.output_tokens_reported == 30


def test_closeout_non_recoverable_tool_output_is_retained_not_mislabeled_recoverable() -> None:
    """Only ToolMessages with real Workspace recovery IDs are pruned; unstored outputs stay intact."""
    from langchain_core.messages import ToolMessage
    from app.agents.planner_agent import ProgressiveContextMiddleware

    brief = _kyoto_brief()
    ws = PlanningWorkspace(
        run_id="run-closeout-offload",
        trip_id=brief.trip_id,
        actor_membership_id="m-1",
        brief=brief,
    )
    hit = ws.evidence_store.register_web_hit(
        title="Stored Kyoto Guide",
        url="https://kyoto.example.org/stored",
        snippet="Kiyomizu-dera opens at 06:00.",
        summary="",
        source_provider="deepseek_search",
    )

    accounting = ContextAccounting()
    mw = ProgressiveContextMiddleware(
        summary_model=RecordingScriptedModel(responses=[]),
        workspace=ws,
        goal="Plan Kyoto",
        config=ContextBudgetConfig(
            model_context_window=8000,
            output_token_reserve=1000,
            tool_schema_overhead_tokens=1500,
            domain_state_reserve_tokens=1000,
            safety_margin_tokens=500,
            pruning_trigger_ratio=0.02,  # low trigger to exercise Step 1 pruning
            summarization_trigger_ratio=0.80,
            keep_recent_tool_uses=1,
        ),
        accounting=accounting,
        remaining_budget_fn=lambda: {},
    )

    recoverable_msg = ToolMessage(
        content=f"Stored result {hit.evidence_id}: " + ("Kyoto temple details. " * 25),
        name="search_web",
        tool_call_id="tc-rec",
    )
    non_recoverable_msg = ToolMessage(
        content="Important unstored warning: provider returned ambiguous partial response. " * 15,
        name="search_web",
        tool_call_id="tc-nonrec",
    )
    recent_msg = ToolMessage(
        content="Most recent tool output kept by keep=1.",
        name="search_web",
        tool_call_id="tc-recent",
    )

    msgs = [
        HumanMessage(content="Plan Kyoto"),
        AIMessage(
            content="",
            tool_calls=[
                {"id": "tc-rec", "name": "search_web", "args": {"query": "q1"}},
                {"id": "tc-nonrec", "name": "search_web", "args": {"query": "q2"}},
                {"id": "tc-recent", "name": "search_web", "args": {"query": "q3"}},
            ],
        ),
        recoverable_msg,
        non_recoverable_msg,
        recent_msg,
    ]

    pruned_msgs, did_prune = mw._run_step1_pruning(msgs)
    assert did_prune is True
    # Recoverable output IS pruned with exact ref
    assert f"recoverable via read_research_evidence; refs: {hit.evidence_id}" in str(
        pruned_msgs[2].content
    )
    # Non-recoverable output is RETAINED intact (never pruned or mislabeled recoverable)
    assert pruned_msgs[3].content == non_recoverable_msg.content
    assert accounting.cleared_tool_messages_count == 1
