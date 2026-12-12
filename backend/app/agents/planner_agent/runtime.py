"""LangChain + LangGraph Planner Agent Harness and runtime entry point.

Architecture decisions (PA-01):
- Built on ``langchain==1.6.0`` (``create_agent`` + native middleware) and
  ``langgraph==1.3.3`` (``CompiledStateGraph``).
- Travel-scoped Harness middleware:
  1. ``TodoListMiddleware`` — manages ephemeral Task Plan (``write_todos``).
  2. ``ModelCallLimitMiddleware`` — enforces per-run model call budget.
  3. ``ToolCallLimitMiddleware`` — enforces per-run tool call budget.
  4. ``ModelRefusalMiddleware`` — handles model refusals cleanly.
- Explicitly omits ``deepagents`` default ``FilesystemMiddleware`` /
  ``SubAgentMiddleware`` / shell execution so the model-visible tool inventory
  is strictly limited to travel-scoped tools + ``write_todos``.
- Independent post-loop validation gate: the model cannot bypass final
  deterministic validation by declaring ``completed``.
- No unauthorized external tracing: LangSmith tracing is not enabled by this
  runtime.
"""

from __future__ import annotations

from datetime import date
import time
import uuid
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelRefusalMiddleware,
    TodoListMiddleware,
    ToolCallLimitMiddleware,
)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError

from .capabilities import PlaceEvidenceReader, TripFactsReader
from .contracts import (
    ExecutionMetrics,
    PlannerBudget,
    PlannerOutcomeStatus,
    PlannerRequest,
    PlannerRunResult,
    TaskPlanItem,
    TripPlanningBrief,
)
from .tools import PlanningWorkspace, build_planner_tools
from .validator import validate_draft_itinerary

PLANNER_SYSTEM_PROMPT = """You are Cadensy's collaborative travel Planner Agent.

Your mission is to turn a travel goal, authorized group facts, and verified place
evidence into a feasible, well-explained multi-day candidate itinerary for a
single destination.

Core rules:
1. Ground every fact: call `get_trip_planning_brief` first, then discover places
   with `search_destination_places` (and `inspect_place_details` when needed).
   Never invent places, prices, opening hours, durations, or dietary support.
2. Respect state separation:
   - Use `write_todos` only for your own Task Plan when helpful.
   - Use `update_draft_itinerary` to maintain the candidate Draft Itinerary.
   - You have no access to mutate the Authoritative Plan.
3. Validate before finishing: call `validate_draft_itinerary` after updating the
   draft. If validation reports errors, repair the draft within your budget.
4. Be honest when blocked:
   - If required trip information (such as dates) is missing or ambiguous, call
     `submit_planner_outcome` with status="needs_clarification" and concrete
     clarifying_questions.
   - If hard constraints cannot be satisfied with available verified places,
     call `submit_planner_outcome` with status="infeasible" and clear blockers.
   - If you cannot complete a valid draft within budget, use status="incomplete".
5. Privacy: never speculate about which member owns a constraint. Keep all
   explanations anonymized and focused on group trade-offs.
"""

EXPECTED_EXPOSED_TOOL_NAMES: frozenset[str] = frozenset(
    {
        "write_todos",
        "get_trip_planning_brief",
        "search_destination_places",
        "inspect_place_details",
        "update_draft_itinerary",
        "validate_draft_itinerary",
        "submit_planner_outcome",
    }
)


def build_deepseek_chat_model(
    *,
    api_key: str,
    model_name: str = "deepseek-chat",
    base_url: str = "https://api.deepseek.com",
    temperature: float = 0.2,
    timeout: float = 45.0,
) -> BaseChatModel:
    """Build an OpenAI-compatible DeepSeek ChatModel lazily (no call at build time).

    Model binding is intentionally injected at the edge so the Planner Agent
    architecture stays model-agnostic.
    """
    from langchain_openai import ChatOpenAI

    return ChatOpenAI(
        model=model_name,
        api_key=api_key,
        base_url=base_url,
        temperature=temperature,
        timeout=timeout,
        max_retries=1,
    )


def create_planner_agent(
    *,
    model: BaseChatModel,
    workspace: PlanningWorkspace,
    trip_reader: TripFactsReader,
    place_reader: PlaceEvidenceReader,
    budget: PlannerBudget,
) -> tuple[Any, tuple[str, ...]]:
    """Assemble the travel-scoped LangChain/LangGraph Planner Agent."""
    domain_tools = build_planner_tools(
        workspace=workspace,
        trip_reader=trip_reader,
        place_reader=place_reader,
    )
    middleware = [
        TodoListMiddleware(),
        ModelCallLimitMiddleware(
            run_limit=budget.max_model_calls,
            exit_behavior="end",
        ),
        ToolCallLimitMiddleware(
            run_limit=budget.max_tool_calls,
            exit_behavior="continue",
        ),
        ModelRefusalMiddleware(),
    ]
    agent = create_agent(
        model=model,
        tools=domain_tools,
        system_prompt=PLANNER_SYSTEM_PROMPT,
        middleware=middleware,
        name="cadensy_planner_agent",
    )
    exposed_names = inspect_exposed_tool_names(agent)
    return agent, exposed_names


def inspect_exposed_tool_names(agent: Any) -> tuple[str, ...]:
    """Return the exact sorted tool names registered on the compiled LangGraph agent."""
    names: set[str] = set()
    nodes = getattr(agent, "nodes", None)
    if isinstance(nodes, dict) and "tools" in nodes:
        tool_node = nodes["tools"]
        bound = getattr(tool_node, "bound", None)
        tools_by_name = getattr(bound, "tools_by_name", None)
        if isinstance(tools_by_name, dict):
            names.update(tools_by_name.keys())
    return tuple(sorted(names))


def run_planner_agent(
    request: PlannerRequest,
    *,
    model: BaseChatModel,
    trip_reader: TripFactsReader,
    place_reader: PlaceEvidenceReader,
) -> PlannerRunResult:
    """Execute one isolated, bounded Planner Agent run with independent final validation."""
    started = time.perf_counter()
    run_id = uuid.uuid4().hex

    # Fail-closed authorization and detached brief load BEFORE model inference.
    brief: TripPlanningBrief = trip_reader.read_trip_brief(
        trip_id=request.trip_id,
        actor_membership_id=request.actor_membership_id,
    )
    workspace = PlanningWorkspace(
        run_id=run_id,
        trip_id=request.trip_id,
        actor_membership_id=request.actor_membership_id,
        brief=brief,
    )

    agent, exposed_tool_names = create_planner_agent(
        model=model,
        workspace=workspace,
        trip_reader=trip_reader,
        place_reader=place_reader,
        budget=request.budget,
    )

    budget_exhausted = False
    raw_state: dict[str, Any] = {}
    user_message = (
        f"Plan a candidate multi-day itinerary for trip '{brief.trip_name}' "
        f"in {brief.destination}.\nGoal: {request.goal}"
    )

    try:
        raw_state = agent.invoke(
            {"messages": [("user", user_message)]},
            config={
                "recursion_limit": request.budget.recursion_limit,
                "run_name": f"cadensy-planner-{run_id[:8]}",
            },
        )
    except GraphRecursionError:
        budget_exhausted = True

    messages = raw_state.get("messages", []) if isinstance(raw_state, dict) else []
    model_calls = sum(1 for msg in messages if isinstance(msg, AIMessage))

    # Detect middleware-triggered model or tool budget exhaustion
    if model_calls >= request.budget.max_model_calls and workspace.proposed_outcome is None:
        budget_exhausted = True
    if any(
        isinstance(msg, AIMessage)
        and isinstance(msg.content, str)
        and "Model call limits exceeded" in msg.content
        for msg in messages
    ):
        budget_exhausted = True
    if len(workspace.tool_call_names) >= request.budget.max_tool_calls and workspace.proposed_outcome is None:
        budget_exhausted = True

    # Extract ephemeral Task Plan from LangGraph state (TodoListMiddleware)
    task_plan = _extract_task_plan(raw_state)

    # INDEPENDENT FINAL VALIDATION (outside model discretion)
    final_validation = validate_draft_itinerary(
        brief=brief,
        draft=workspace.draft_itinerary,
        verified_places=workspace.evidence_by_place_id,
    )

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    metrics = ExecutionMetrics(
        run_id=run_id,
        model_calls=model_calls,
        tool_calls=len(workspace.tool_call_names),
        tool_names_called=tuple(workspace.tool_call_names),
        exposed_tool_names=exposed_tool_names,
        budget_exhausted=budget_exhausted,
        elapsed_ms=elapsed_ms,
    )

    return _finalize_outcome(
        workspace=workspace,
        final_validation=final_validation,
        task_plan=task_plan,
        messages=messages,
        budget_exhausted=budget_exhausted,
        metrics=metrics,
    )


def _extract_task_plan(raw_state: dict[str, Any]) -> tuple[TaskPlanItem, ...]:
    raw_todos = raw_state.get("todos") if isinstance(raw_state, dict) else None
    if not isinstance(raw_todos, list):
        return ()
    items: list[TaskPlanItem] = []
    for entry in raw_todos:
        if isinstance(entry, dict) and entry.get("content"):
            items.append(
                TaskPlanItem(
                    content=str(entry["content"]),
                    status=str(entry.get("status", "pending")),
                )
            )
    return tuple(items)


def _last_ai_text(messages: list[Any]) -> str:
    for msg in reversed(messages):
        if isinstance(msg, AIMessage) and isinstance(msg.content, str) and msg.content.strip():
            return msg.content.strip()
    return ""


def _finalize_outcome(
    *,
    workspace: PlanningWorkspace,
    final_validation: Any,
    task_plan: tuple[TaskPlanItem, ...],
    messages: list[Any],
    budget_exhausted: bool,
    metrics: ExecutionMetrics,
) -> PlannerRunResult:
    proposed = workspace.proposed_outcome
    fallback_text = _last_ai_text(messages)

    # Case 1: Agent explicitly reported needs_clarification
    if proposed is not None and proposed.status is PlannerOutcomeStatus.NEEDS_CLARIFICATION:
        return PlannerRunResult(
            status=PlannerOutcomeStatus.NEEDS_CLARIFICATION,
            summary=proposed.summary or fallback_text or "Clarification required before planning.",
            draft_itinerary=workspace.draft_itinerary,
            validation=final_validation,
            task_plan=task_plan,
            clarifying_questions=proposed.clarifying_questions,
            blockers=proposed.blockers,
            assumptions=proposed.assumptions,
            tradeoffs=proposed.tradeoffs,
            metrics=metrics,
        )

    # Case 1b: Agent proposed infeasible — accept ONLY when deterministic
    # infeasibility is established from verified facts; otherwise downgrade to
    # INCOMPLETE so "model didn't find a plan" or "data unavailable" is never
    # presented as mathematically proven infeasible.
    if proposed is not None and proposed.status is PlannerOutcomeStatus.INFEASIBLE:
        proof_reason = _deterministic_infeasibility_proof(workspace)
        if proof_reason is not None:
            blockers = proposed.blockers or (proof_reason,)
            return PlannerRunResult(
                status=PlannerOutcomeStatus.INFEASIBLE,
                summary=proposed.summary or fallback_text or proof_reason,
                draft_itinerary=workspace.draft_itinerary,
                validation=final_validation,
                task_plan=task_plan,
                clarifying_questions=proposed.clarifying_questions,
                blockers=blockers,
                assumptions=proposed.assumptions,
                tradeoffs=proposed.tradeoffs,
                metrics=metrics,
            )
        downgrade_note = (
            "Model reported infeasible, but deterministic infeasibility was not "
            "proven from verified evidence (e.g. search returned no data, prices "
            "are unknown, or feasible combinations were not ruled out); returning incomplete."
        )
        return PlannerRunResult(
            status=PlannerOutcomeStatus.INCOMPLETE,
            summary=proposed.summary or fallback_text or downgrade_note,
            draft_itinerary=workspace.draft_itinerary,
            validation=final_validation,
            task_plan=task_plan,
            clarifying_questions=proposed.clarifying_questions,
            blockers=(*proposed.blockers, downgrade_note),
            assumptions=proposed.assumptions,
            tradeoffs=proposed.tradeoffs,
            metrics=metrics,
        )

    # Case 2: Agent proposed completed (or exited with a draft) — MUST pass independent validation
    if proposed is not None and proposed.status is PlannerOutcomeStatus.COMPLETED:
        if final_validation.is_valid and workspace.draft_itinerary is not None:
            return PlannerRunResult(
                status=PlannerOutcomeStatus.COMPLETED,
                summary=proposed.summary or fallback_text or "Candidate itinerary ready for review.",
                draft_itinerary=workspace.draft_itinerary,
                validation=final_validation,
                task_plan=task_plan,
                assumptions=proposed.assumptions or workspace.draft_itinerary.assumptions,
                tradeoffs=proposed.tradeoffs or workspace.draft_itinerary.tradeoffs,
                metrics=metrics,
            )
        # Independent validator rejected the agent's claim of completion!
        rejection_reasons = tuple(f.message for f in final_validation.errors)
        return PlannerRunResult(
            status=PlannerOutcomeStatus.INCOMPLETE,
            summary=(
                "Planner proposed completion, but independent final validation "
                "rejected the candidate draft."
            ),
            draft_itinerary=workspace.draft_itinerary,
            validation=final_validation,
            task_plan=task_plan,
            blockers=rejection_reasons,
            assumptions=proposed.assumptions,
            tradeoffs=proposed.tradeoffs,
            metrics=metrics,
        )

    # Case 3: Agent proposed incomplete, or stopped without submit_planner_outcome
    if budget_exhausted:
        blockers = (
            proposed.blockers
            if proposed and proposed.blockers
            else ("Execution budget limit reached before a validated itinerary was completed.",)
        )
        return PlannerRunResult(
            status=PlannerOutcomeStatus.INCOMPLETE,
            summary=(
                proposed.summary
                if proposed and proposed.summary
                else "Planner reached its execution budget before producing a validated itinerary."
            ),
            draft_itinerary=workspace.draft_itinerary,
            validation=final_validation,
            task_plan=task_plan,
            blockers=blockers,
            metrics=metrics,
        )

    if final_validation.is_valid and workspace.draft_itinerary is not None and (
        proposed is None or proposed.status is not PlannerOutcomeStatus.INCOMPLETE
    ):
        return PlannerRunResult(
            status=PlannerOutcomeStatus.COMPLETED,
            summary=fallback_text or "Candidate itinerary ready for review.",
            draft_itinerary=workspace.draft_itinerary,
            validation=final_validation,
            task_plan=task_plan,
            assumptions=workspace.draft_itinerary.assumptions,
            tradeoffs=workspace.draft_itinerary.tradeoffs,
            metrics=metrics,
        )

    blockers = (
        proposed.blockers
        if proposed and proposed.blockers
        else tuple(f.message for f in final_validation.errors)
    )
    return PlannerRunResult(
        status=PlannerOutcomeStatus.INCOMPLETE,
        summary=(
            (proposed.summary if proposed and proposed.summary else None)
            or fallback_text
            or "Planner could not complete a validated candidate itinerary."
        ),
        draft_itinerary=workspace.draft_itinerary,
        validation=final_validation,
        task_plan=task_plan,
        clarifying_questions=proposed.clarifying_questions if proposed else (),
        blockers=blockers,
        metrics=metrics,
    )


def _deterministic_infeasibility_proof(workspace: PlanningWorkspace) -> str | None:
    """Return a concrete deterministic proof of infeasibility if one holds, else None.

    Empty place search or missing prices are NOT proof of infeasibility (they are
    insufficient data -> INCOMPLETE). Proof requires a verifiable contradiction:
    1. Required date_range constraints leave zero valid dates within trip dates.
    2. Verified destination places were inspected, all have known prices, and even
       the cheapest possible 1-activity-per-day schedule exceeds a hard budget_ceiling.
    """
    brief = workspace.brief
    if brief is None:
        return None

    planned_dates = brief.planned_dates
    if brief.start_date is not None and brief.end_date is not None and not planned_dates:
        return "Trip end_date precedes start_date, leaving zero valid travel dates."

    # 1. Conflicting required date_range constraints
    if planned_dates:
        for hc in brief.hard_constraints:
            if hc.kind != "date_range":
                continue
            start_raw = hc.params.get("start")
            end_raw = hc.params.get("end")
            try:
                c_start = date.fromisoformat(start_raw) if isinstance(start_raw, str) else start_raw
                c_end = date.fromisoformat(end_raw) if isinstance(end_raw, str) else end_raw
            except ValueError:
                continue
            if c_start is not None and c_end is not None and c_end < c_start:
                return "Required member availability windows do not overlap."
            valid_days = [
                d
                for d in planned_dates
                if (c_start is None or d >= c_start) and (c_end is None or d <= c_end)
            ]
            if not valid_days:
                return "Trip dates fall completely outside required member availability windows."

    # 2. Deterministic budget lower-bound contradiction on known-price verified places
    places = tuple(workspace.evidence_by_place_id.values())
    if planned_dates and places and all(p.price_per_person is not None for p in places):
        known_prices = sorted(float(p.price_per_person) for p in places if p.price_per_person is not None)
        day_count = len(planned_dates)
        if len(known_prices) >= day_count:
            min_possible_cost = sum(known_prices[:day_count])
            for hc in brief.hard_constraints:
                if hc.kind == "budget_ceiling" and hc.params.get("max_total_per_person") is not None:
                    ceiling = float(hc.params["max_total_per_person"])
                    if min_possible_cost > ceiling + 1e-6:
                        return (
                            f"Minimum verified cost across {day_count} day(s) "
                            f"({min_possible_cost:.2f}) exceeds required budget ceiling ({ceiling:.2f})."
                        )

    return None
