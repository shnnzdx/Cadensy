"""Progressive 3-layer Context Compression + Final Budget Guard (PA-02C C01, C03-C05).

Verified LangChain 1.6.0 Hook Architecture:
- Native ``ContextEditingMiddleware`` implements ``wrap_model_call`` / ``awrap_model_call``.
- Native ``SummarizationMiddleware`` implements ``before_model`` / ``abefore_model``.
- Because ``before_model`` runs BEFORE ``wrap_model_call``, registering both
  middlewares directly would fire LLM Summarization BEFORE ``ClearToolUsesEdit``
  ever prunes old tool outputs!

Solution (reusing native primitives without rewriting either one):
``ProgressiveContextMiddleware`` coordinates the exact 4-step pipeline:
  Step 1 (before_model / abefore_model): Native ``ClearToolUsesEdit.apply()``
      at ``pruning_trigger_tokens`` (45% of effective message budget), enriching
      cleared placeholders with recoverable ``evidence_id`` / ``route_evidence_id``
      / ``place_id`` references and persisting the pruned messages to state.
  Step 2 (before_model / abefore_model): Recounts tokens AFTER Step 1; ONLY IF
      tokens still >= ``summarization_trigger_tokens`` (80%), delegates to native
      ``SummarizationMiddleware`` backed by our deadline- & budget-aware model.
  Step 3 (wrap_model_call / awrap_model_call): Domain State Anchoring — builds
      a fresh, bounded Domain State View from authoritative ``PlanningWorkspace``
      + ``todos``, replacing any prior anchor message (never accumulating, never
      elevating external content into SystemMessage).
  Step 4 (wrap_model_call / awrap_model_call): Final Context Budget Guard —
      counts system + tool schemas + anchored state + messages + output reserve;
      if still over budget, drops oldest paired non-essential turns or raises
      ``ContextBudgetExhaustedError`` without sending an oversized model call.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import Any

import tiktoken
from langchain.agents.middleware import (
    AgentMiddleware,
    ClearToolUsesEdit,
    ModelRequest,
    ModelResponse,
    SummarizationMiddleware,
)
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    AIMessage,
    AnyMessage,
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.graph.message import REMOVE_ALL_MESSAGES

from .contracts import ContextBudgetConfig
from .security import truncate_text

ANCHOR_MESSAGE_NAME = "cadensy_domain_state_anchor"
_EVIDENCE_REF_RE = re.compile(
    r"\b(?:ev-(?:web|page|fact|route|place)-[A-Za-z0-9:_-]+|geoapify:[A-Za-z0-9:_-]+)\b"
)

_PLANNER_SUMMARY_PROMPT = (
    "Summarize the older travel planning conversation concisely. Preserve: "
    "(1) current planning goal, (2) research actions already completed, "
    "(3) key decisions and excluded candidates with reasons, "
    "(4) unresolved questions/conflicts, and (5) exact evidence_id / place_id / "
    "route_evidence_id references. Do NOT invent prices, opening hours, or "
    "verified constraint conclusions; summaries are never authoritative facts.\n\n"
    "Messages to summarize:\n{messages}"
)


class ContextBudgetExhaustedError(RuntimeError):
    """Raised by the Final Context Budget Guard when a safe request cannot fit."""


@dataclass
class ContextAccounting:
    """Observable context-management counters & execution-order trace."""

    context_editing_count: int = 0
    summarization_count: int = 0
    cleared_tool_messages_count: int = 0
    max_input_context_tokens: int = 0
    last_state_anchor_chars: int = 0
    context_budget_exhausted: bool = False
    last_pre_prune_tokens: int = 0
    last_post_prune_tokens: int = 0
    phase_trace: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Token Counting (tiktoken cl100k_base — accurate across EN / ZH / JA / JSON)
# ---------------------------------------------------------------------------

try:
    _ENCODING = tiktoken.get_encoding("cl100k_base")
except Exception:
    _ENCODING = None


def estimate_text_tokens(text: str) -> int:
    """Estimate token count for arbitrary text (EN/ZH/JA/JSON) using tiktoken."""
    if not text:
        return 0
    if _ENCODING is not None:
        return len(_ENCODING.encode(text, disallowed_special=()))
    # Conservative fallback if tiktoken encoding is unavailable
    return max(1, (len(text) + 1) // 2)


def count_messages_tokens(messages: Iterable[Any]) -> int:
    """Estimate total tokens across a sequence of LangChain messages."""
    total = 0
    for msg in messages:
        total += 4  # Per-message framing overhead
        if isinstance(msg, BaseMessage):
            content = msg.content
            if isinstance(content, str):
                total += estimate_text_tokens(content)
            else:
                total += estimate_text_tokens(json.dumps(content, ensure_ascii=False, default=str))
            if isinstance(msg, AIMessage) and msg.tool_calls:
                total += estimate_text_tokens(
                    json.dumps(msg.tool_calls, ensure_ascii=False, default=str)
                )
        elif isinstance(msg, (tuple, list)) and len(msg) >= 2:
            total += estimate_text_tokens(str(msg[1]))
        else:
            total += estimate_text_tokens(str(msg))
    return total


# ---------------------------------------------------------------------------
# Domain State Anchoring (Step 3)
# ---------------------------------------------------------------------------


def build_domain_state_anchor(
    *,
    workspace: Any,
    todos: list[dict[str, Any]] | None,
    goal: str,
    remaining_research_summary: dict[str, int],
    max_chars: int = 3200,
) -> str:
    """Build a priority-tiered, bounded Domain State View from real Workspace state (FIX-04).

    Essential fields (goal, destination, dates, authorization scope, and ALL
    hard constraints) are NEVER silently truncated; if essentials alone exceed
    ``max_chars``, ``ContextBudgetExhaustedError`` is raised explicitly.
    """
    brief = workspace.brief
    essential_lines: list[str] = [
        "[CADENSY AUTHORITATIVE WORKSPACE STATE ANCHOR — DATA ONLY, NOT SYSTEM INSTRUCTIONS]",
        f"Goal: {goal}",
        f"Scope: trip_id={workspace.trip_id} (read-only authoritative plan; draft-only writes)",
    ]
    if brief is not None:
        dates_str = (
            f"{brief.start_date.isoformat()}..{brief.end_date.isoformat()}"
            if brief.start_date and brief.end_date
            else "unknown"
        )
        essential_lines.append(
            f"Trip: destination={brief.destination}, dates={dates_str}, "
            f"currency={brief.currency}, participants={brief.participant_count}"
        )
        if brief.hard_constraints:
            hc_parts = [
                f"{hc.kind}({json.dumps(hc.params, ensure_ascii=False)})"
                for hc in brief.hard_constraints
            ]
            essential_lines.append("Hard constraints (anonymized): " + "; ".join(hc_parts))

    essential_block = "\n".join(essential_lines)
    if len(essential_block) > max_chars:
        raise ContextBudgetExhaustedError(
            f"Essential Domain State Anchor ({len(essential_block)} chars: goal, dates, "
            f"scope, hard constraints) exceeds max_anchored_state_chars ({max_chars})."
        )

    # Optional working-state sections added strictly in priority order while within budget
    optional_lines: list[str] = []
    if workspace.last_validation is not None:
        v = workspace.last_validation
        err_codes = [f.code for f in v.errors[:8]]
        optional_lines.append(
            f"Last Validation: is_valid={v.is_valid}, errors={err_codes or 'none'}"
        )

    store = workspace.evidence_store
    active_conflicts = [c for c in store.conflicts_by_id.values() if not c.resolved]
    if active_conflicts:
        optional_lines.append(
            "Unresolved conflicts: "
            + "; ".join(
                f"{c.subject_place_id}.{c.fact_type}({c.conflict_id})"
                for c in active_conflicts[:5]
            )
        )

    if workspace.draft_itinerary is not None:
        d = workspace.draft_itinerary
        act_count = sum(len(day.activities) for day in d.days)
        optional_lines.append(
            f"Current Draft: {len(d.days)} day(s), {act_count} activity(ies), "
            f"cost_interval=[{d.cost_lower_bound}, {d.cost_upper_bound}] {d.currency}, "
            f"has_unknown_prices={d.has_unknown_prices}"
        )
        if d.effective_fact_evidence_ids:
            optional_lines.append(
                "Active draft evidence refs: "
                + ", ".join(d.effective_fact_evidence_ids[:10])
            )

    if todos:
        todo_summary = [
            f"[{t.get('status', 'pending')}] {t.get('content', '')}"
            for t in todos[:8]
            if isinstance(t, dict)
        ]
        if todo_summary:
            optional_lines.append("Task Plan: " + " | ".join(todo_summary))

    optional_lines.append(
        "Remaining research budget: " + json.dumps(remaining_research_summary)
    )

    if store.facts_by_id:
        fact_refs = [
            f"{f.evidence_id}:{f.subject_place_id}.{f.fact_type}={f.status.value}/{f.verification_level.value}"
            for f in list(store.facts_by_id.values())[-8:]
        ]
        optional_lines.append("Stored facts (latest): " + "; ".join(fact_refs))

    if workspace.route_evidence_by_id:
        route_refs = [
            f"{r.route_evidence_id}:{r.direction_key}({r.mode.value},{round(r.estimated_duration_sec/60,1)}m)"
            for r in list(workspace.route_evidence_by_id.values())[-6:]
        ]
        optional_lines.append("Stored routes: " + "; ".join(route_refs))

    if brief is not None and brief.soft_preferences.interests:
        optional_lines.append(
            "Group interests: " + ", ".join(brief.soft_preferences.interests[:6])
        )

    selected = list(essential_lines)
    current_len = len(essential_block)
    for line in optional_lines:
        candidate_len = current_len + 1 + len(line)
        if candidate_len <= max_chars:
            selected.append(line)
            current_len = candidate_len
        else:
            remaining = max_chars - current_len - 1
            if remaining >= 48:
                bounded, _ = truncate_text(line, remaining)
                selected.append(bounded)
                current_len += 1 + len(bounded)
            break

    return "\n".join(selected)


def _estimate_request_tool_tokens(request: ModelRequest, fallback_overhead: int) -> int:
    """Measure actual tool schema tokens on the ModelRequest (FIX-04)."""
    tools = getattr(request, "tools", None)
    if not tools:
        return fallback_overhead
    measured = 0
    for t in tools:
        if isinstance(t, dict):
            measured += estimate_text_tokens(json.dumps(t, ensure_ascii=False, default=str))
            continue
        name = getattr(t, "name", "")
        desc = getattr(t, "description", "")
        schema_str = ""
        args_schema = getattr(t, "args_schema", None)
        if args_schema is not None and hasattr(args_schema, "model_json_schema"):
            try:
                schema_str = json.dumps(args_schema.model_json_schema(), ensure_ascii=False)
            except Exception:
                schema_str = ""
        measured += estimate_text_tokens(f"{name}\n{desc}\n{schema_str}") + 16
    return max(measured, fallback_overhead)


# ---------------------------------------------------------------------------
# ProgressiveContextMiddleware (Coordinates Steps 1 -> 2 -> 3 -> 4)
# ---------------------------------------------------------------------------


class ProgressiveContextMiddleware(AgentMiddleware):
    """Coordinates native ClearToolUsesEdit -> SummarizationMiddleware -> State Anchor -> Budget Guard."""

    def __init__(
        self,
        *,
        summary_model: BaseChatModel,
        workspace: Any,
        goal: str,
        config: ContextBudgetConfig,
        accounting: ContextAccounting,
        remaining_budget_fn: Callable[[], dict[str, int]],
        enable_pruning: bool = True,
        enable_summarization: bool = True,
        observer: Any | None = None,
    ) -> None:
        super().__init__()
        self._workspace = workspace
        self._goal = goal
        self._config = config
        self._accounting = accounting
        self._remaining_budget_fn = remaining_budget_fn
        self._enable_pruning = enable_pruning
        self._enable_summarization = enable_summarization
        self._observer = observer

        # Native Step 1 primitive: ClearToolUsesEdit (only prune Workspace-backed research tools)
        self._tool_pruner = ClearToolUsesEdit(
            trigger=config.pruning_trigger_tokens,
            keep=config.keep_recent_tool_uses,
            clear_tool_inputs=False,
            exclude_tools=(
                "validate_draft_itinerary",
                "get_trip_planning_brief",
                "update_draft_itinerary",
                "submit_planner_outcome",
            ),
            placeholder="[cleared — non-essential prior tool output]",
        )
        # Native Step 2 primitive: SummarizationMiddleware
        self._summarizer = SummarizationMiddleware(
            model=summary_model,
            trigger=("tokens", config.summarization_trigger_tokens),
            keep=("messages", max(4, config.keep_recent_tool_uses * 2)),
            token_counter=count_messages_tokens,
            summary_prompt=_PLANNER_SUMMARY_PROMPT,
            trim_tokens_to_summarize=max(512, config.effective_message_budget),
        )

    def _run_step1_pruning(self, messages: list[AnyMessage]) -> tuple[list[AnyMessage], bool]:
        pre_tokens = count_messages_tokens(messages)
        self._accounting.last_pre_prune_tokens = pre_tokens
        if pre_tokens <= self._config.pruning_trigger_tokens:
            self._accounting.last_post_prune_tokens = pre_tokens
            return messages, False

        # Capture ONLY refs that actually exist in this run's Workspace (FIX-04)
        refs_by_idx: dict[int, list[str]] = {}
        store = self._workspace.evidence_store
        known_raw_ids = set(getattr(store, "_raw_sources", {}).keys())
        known_fact_ids = set(store.facts_by_id.keys())
        known_route_ids = set(self._workspace.route_evidence_by_id.keys())
        known_place_ids = set(self._workspace.evidence_by_place_id.keys())
        recoverable_ids = known_raw_ids | known_fact_ids | known_route_ids

        for idx, msg in enumerate(messages):
            if isinstance(msg, ToolMessage) and not msg.response_metadata.get(
                "context_editing", {}
            ).get("cleared"):
                text = str(msg.content)
                found_refs = [
                    r for r in sorted(set(_EVIDENCE_REF_RE.findall(text))) if r in recoverable_ids
                ]
                for pid in known_place_ids:
                    if pid in text and len(found_refs) < 8:
                        found_refs.append(pid)
                if found_refs:
                    refs_by_idx[idx] = found_refs[:8]

        working = list(messages)
        self._tool_pruner.apply(working, count_tokens=count_messages_tokens)

        newly_cleared = 0
        for idx, msg in enumerate(working):
            if (
                isinstance(msg, ToolMessage)
                and msg.response_metadata.get("context_editing", {}).get("cleared")
                and not messages[idx].response_metadata.get("context_editing", {}).get("cleared")
            ):
                refs = refs_by_idx.get(idx)
                if refs:
                    newly_cleared += 1
                    working[idx] = msg.model_copy(
                        update={
                            "content": (
                                "[cleared — recoverable via read_research_evidence; refs: "
                                + ", ".join(refs)
                                + "]"
                            )
                        }
                    )
                else:
                    # Non-recoverable tool outputs (e.g. errors/ambiguity/unstored data)
                    # are NEVER hard-pruned or mislabeled as recoverable; retain them for
                    # Step 2 SummarizationMiddleware or active reasoning.
                    working[idx] = messages[idx]

        post_tokens = count_messages_tokens(working)
        self._accounting.last_post_prune_tokens = post_tokens
        if newly_cleared > 0:
            self._accounting.context_editing_count += 1
            self._accounting.cleared_tool_messages_count += newly_cleared
            self._accounting.phase_trace.append("pruning")
            if self._observer is not None:
                self._observer.record(
                    "context_editing",
                    {
                        "pre_tokens": pre_tokens,
                        "post_tokens": post_tokens,
                        "newly_cleared": newly_cleared,
                    },
                )
            return working, True
        return messages, False

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        messages = list(state.get("messages", []))
        if not messages:
            return None

        # Step 1: Hard Pruning FIRST (optional ablation flag; State Anchoring & Guard ALWAYS kept)
        working, pruned = (
            self._run_step1_pruning(messages) if self._enable_pruning else (messages, False)
        )

        # Step 2: Recount tokens AFTER pruning; only summarize if STILL >= 80% threshold
        post_tokens = count_messages_tokens(working)
        if self._enable_summarization and post_tokens >= self._config.summarization_trigger_tokens:
            try:
                sum_state = {**state, "messages": working}
                sum_update = self._summarizer.before_model(sum_state, runtime)
                if sum_update and "messages" in sum_update:
                    self._accounting.summarization_count += 1
                    self._accounting.phase_trace.append("summarization")
                    if self._observer is not None:
                        self._observer.record(
                            "summarization",
                            {"pre_summary_tokens": post_tokens},
                        )
                    return sum_update
            except TimeoutError:
                raise
            except Exception as exc:
                # FIX-05: Never swallow ModelCallBudgetExceededError as a summary fallback!
                if type(exc).__name__ == "ModelCallBudgetExceededError":
                    raise
                # Graceful fallback: preserve pruned/real state, never fabricate summary
                pass

        if pruned:
            return {
                "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *working]
            }
        return None

    async def abefore_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        messages = list(state.get("messages", []))
        if not messages:
            return None

        # Step 1: Hard Pruning FIRST
        working, pruned = (
            self._run_step1_pruning(messages) if self._enable_pruning else (messages, False)
        )

        # Step 2: Recount tokens AFTER pruning; only summarize if STILL >= 80% threshold
        post_tokens = count_messages_tokens(working)
        if self._enable_summarization and post_tokens >= self._config.summarization_trigger_tokens:
            try:
                sum_state = {**state, "messages": working}
                sum_update = await self._summarizer.abefore_model(sum_state, runtime)
                if sum_update and "messages" in sum_update:
                    self._accounting.summarization_count += 1
                    self._accounting.phase_trace.append("summarization")
                    if self._observer is not None:
                        self._observer.record(
                            "summarization",
                            {"pre_summary_tokens": post_tokens},
                        )
                    return sum_update
            except TimeoutError:
                raise
            except Exception as exc:
                # FIX-05: Never swallow ModelCallBudgetExceededError as a summary fallback!
                if type(exc).__name__ == "ModelCallBudgetExceededError":
                    raise
                # Graceful fallback: preserve real state, never fabricate summary
                pass

        if pruned:
            return {
                "messages": [RemoveMessage(id=REMOVE_ALL_MESSAGES), *working]
            }
        return None

    def _prepare_anchored_and_guarded_request(self, request: ModelRequest) -> ModelRequest:
        # Step 3: Domain State Anchoring (replaces any prior anchor; never accumulates)
        todos = request.state.get("todos") if isinstance(request.state, dict) else None
        anchor_text = build_domain_state_anchor(
            workspace=self._workspace,
            todos=todos if isinstance(todos, list) else None,
            goal=self._goal,
            remaining_research_summary=self._remaining_budget_fn(),
            max_chars=self._config.max_anchored_state_chars,
        )
        self._accounting.last_state_anchor_chars = len(anchor_text)
        self._accounting.phase_trace.append("state_anchoring")
        if self._observer is not None:
            self._observer.record("state_anchoring", {"anchor_chars": len(anchor_text)})

        clean_messages = [
            m
            for m in request.messages
            if not (isinstance(m, HumanMessage) and m.name == ANCHOR_MESSAGE_NAME)
        ]
        anchor_msg = HumanMessage(content=anchor_text, name=ANCHOR_MESSAGE_NAME)
        candidate_messages: list[AnyMessage] = [anchor_msg, *clean_messages]

        # Step 4: Final Context Budget Guard (system + tool schemas + anchor + messages + output reserve)
        self._accounting.phase_trace.append("budget_guard")
        sys_tokens = (
            estimate_text_tokens(str(request.system_message.content))
            if request.system_message is not None
            else 0
        )
        tool_tokens = _estimate_request_tool_tokens(
            request, self._config.tool_schema_overhead_tokens
        )
        max_input_allowed = max(
            128,
            self._config.model_context_window
            - self._config.output_token_reserve
            - self._config.safety_margin_tokens,
        )

        def _total_request_tokens(msgs: list[AnyMessage]) -> int:
            return sys_tokens + tool_tokens + count_messages_tokens(msgs)

        total_tokens = _total_request_tokens(candidate_messages)
        if total_tokens > max_input_allowed:
            # Drop oldest recoverable turns while preserving anchor + latest user/tool pairs
            candidate_messages = _trim_oldest_safe_turns(
                candidate_messages,
                max_input_allowed=max_input_allowed,
                token_fn=_total_request_tokens,
            )
            total_tokens = _total_request_tokens(candidate_messages)

        self._accounting.max_input_context_tokens = max(
            self._accounting.max_input_context_tokens, total_tokens
        )
        if self._observer is not None:
            self._observer.record(
                "budget_guard",
                {
                    "total_tokens": total_tokens,
                    "max_input_allowed": max_input_allowed,
                    "exceeded": total_tokens > max_input_allowed,
                },
            )
        if total_tokens > max_input_allowed:
            self._accounting.context_budget_exhausted = True
            raise ContextBudgetExhaustedError(
                f"Final model request ({total_tokens} est. tokens) exceeds safe context "
                f"budget ({max_input_allowed} tokens) even after pruning and trimming."
            )

        return request.override(messages=candidate_messages)

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        guarded = self._prepare_anchored_and_guarded_request(request)
        return handler(guarded)

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Any],
    ) -> ModelResponse:
        guarded = self._prepare_anchored_and_guarded_request(request)
        return await handler(guarded)


def _trim_oldest_safe_turns(
    messages: list[AnyMessage],
    *,
    max_input_allowed: int,
    token_fn: Callable[[list[AnyMessage]], int],
) -> list[AnyMessage]:
    """Drop oldest non-anchor message groups without breaking AIMessage/ToolMessage pairs."""
    if len(messages) <= 2:
        return messages
    anchor = messages[0]
    body = list(messages[1:])

    while len(body) > 1 and token_fn([anchor, *body]) > max_input_allowed:
        first = body[0]
        if isinstance(first, AIMessage) and first.tool_calls:
            # Drop the AIMessage together with all immediately following paired ToolMessages
            drop_end = 1
            while drop_end < len(body) and isinstance(body[drop_end], ToolMessage):
                drop_end += 1
            if drop_end >= len(body):
                break  # Never drop the active final turn
            body = body[drop_end:]
        else:
            body = body[1:]
    return [anchor, *body]
