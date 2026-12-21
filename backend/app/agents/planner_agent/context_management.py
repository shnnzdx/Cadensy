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
class ActiveEvidencePin:
    """One bounded entry in the Active Evidence Working Set (P04)."""

    evidence_id: str
    pinned_at_turn: int
    expires_at_turn: int
    last_used_turn: int
    priority: int = 1  # higher = keep longer; lowered once structured into facts/draft


class ActiveEvidenceWorkingSet:
    """Bounded working set protecting recently recovered evidence from immediate re-pruning (P04).

    Enforces explicit caps on reference count, turn lifetime, and token budget.
    Final Context Budget Guard always retains ultimate authority over request size.
    """

    def __init__(
        self,
        *,
        max_refs: int = 4,
        protection_turns: int = 2,
        max_tokens: int = 1200,
    ) -> None:
        self.max_refs = max(1, max_refs)
        self.protection_turns = max(1, protection_turns)
        self.max_tokens = max(128, max_tokens)
        self._pins: dict[str, ActiveEvidencePin] = {}

    def pin(self, evidence_id: str, *, current_turn: int, priority: int = 1) -> None:
        if not evidence_id:
            return
        expires = current_turn + self.protection_turns
        existing = self._pins.get(evidence_id)
        if existing is not None:
            existing.expires_at_turn = max(existing.expires_at_turn, expires)
            existing.last_used_turn = current_turn
            existing.priority = max(existing.priority, priority)
        else:
            self._pins[evidence_id] = ActiveEvidencePin(
                evidence_id=evidence_id,
                pinned_at_turn=current_turn,
                expires_at_turn=expires,
                last_used_turn=current_turn,
                priority=priority,
            )
        self._evict_if_over_max_refs()

    def deprioritize(self, evidence_id: str) -> None:
        pin = self._pins.get(evidence_id)
        if pin is not None:
            pin.priority = 0

    def evict_expired(self, *, current_turn: int) -> None:
        expired = [eid for eid, p in self._pins.items() if current_turn > p.expires_at_turn]
        for eid in expired:
            self._pins.pop(eid, None)

    def _evict_if_over_max_refs(self) -> None:
        while len(self._pins) > self.max_refs:
            victim = min(
                self._pins.values(),
                key=lambda p: (p.priority, p.last_used_turn, p.pinned_at_turn),
            )
            self._pins.pop(victim.evidence_id, None)

    def active_ids(self, *, current_turn: int) -> set[str]:
        self.evict_expired(current_turn=current_turn)
        return set(self._pins.keys())

    @property
    def size(self) -> int:
        return len(self._pins)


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
    active_working_set_peak_size: int = 0
    active_working_set_peak_tokens: int = 0
    finalization_reserve_activations: int = 0
    current_model_turn: int = 0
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
    progress_state: dict[str, Any] | None = None,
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
            essential_lines.append("Required constraints are enforced by the server.")
        if brief.protected_commitments:
            essential_lines.append(
                "Protected commitments (read-only): " + "; ".join(
                    f"{c.item_id}@{c.day_date.isoformat()} {c.start_hour} "
                    f"{workspace.protected_registry.redact(c.title)} ({c.protection})"
                    for c in brief.protected_commitments
                )
            )

    essential_block = "\n".join(essential_lines)
    if len(essential_block) > max_chars:
        raise ContextBudgetExhaustedError(
            f"Essential Domain State Anchor ({len(essential_block)} chars: goal, dates, "
            f"scope, hard constraints) exceeds max_anchored_state_chars ({max_chars})."
        )

    # Optional working-state sections added strictly in priority order while within budget
    optional_lines: list[str] = []
    if workspace.required_public_entities:
        entities = []
        for name, status in list(workspace.required_public_entities.items())[:8]:
            match = workspace.entity_matches.get(name.strip().casefold())
            pid = (match.matched_place_id if match and match.navigable
                   and workspace.evidence_store.is_place_eligible(match.matched_place_id) else None)
            if match and match.navigable and pid is None:
                status = "invalidated"
            entities.append(f"{name}={status}" + (f"({pid})" if pid else ""))
        optional_lines.append("Required public entities: " + " | ".join(entities))
    if progress_state:
        gaps = progress_state.get("known_required_research_gaps") or []
        optional_lines.append(
            f"Progress: rem_model={progress_state.get('remaining_main_model_calls')}, "
            f"rem_tool={progress_state.get('remaining_tool_calls')}, "
            f"rem_time={progress_state.get('remaining_time_seconds')}, "
            f"draft={'yes' if progress_state.get('draft_exists') else 'no'}, "
            f"val={progress_state.get('validation_status')}, "
            f"gaps={','.join(gaps) if gaps else 'none'}, "
            f"next={progress_state.get('recommended_next_action')}"
        )
        optional_lines.append(
            f"Planning: skeleton={'yes' if progress_state.get('skeleton_exists') else 'no'}, "
            f"candidates={progress_state.get('candidate_decision_counts')}, "
            f"repeated_empty={progress_state.get('repeated_empty_search_count')}, "
            f"relevant_gaps={progress_state.get('relevant_research_gaps') or []}"
        )
        if progress_state.get("group_research_actions"):
            optional_lines.append(f"Public research actions: {progress_state['group_research_actions'][:3]}")
        if progress_state.get("outstanding_required_tasks"):
            optional_lines.append(f"Required tasks outstanding: {progress_state['outstanding_required_tasks'][:6]}. "
                                  "Use the caller request to gather evidence or adjust the Draft.")
        if progress_state.get("repair_guidance"):
            optional_lines.append(f"Repair guidance: {progress_state['repair_guidance'][:3]}")
    if workspace.planning_skeleton is not None:
        s = workspace.planning_skeleton
        optional_lines.append(
            f"Skeleton r{s.revision}: objectives={list(s.objectives)[:4]}, "
            f"dates={[d.day_date.isoformat() for d in s.days]}, "
            f"unfilled={sum(len(d.unfilled_slots) for d in s.days)}, "
            f"coverage={list(s.required_experiences)[:4]}, "
            f"pace={list(s.pace_considerations)}"
        )
        if workspace.semantic_planning_enabled:
            intents = [{"date": day.day_date.isoformat(), "place_id": i.place_id,
                        "priority": i.priority, "window": [i.preferred_start_hour, i.preferred_end_hour],
                        "estimate_min": i.estimated_duration_min, "uncertainty": i.uncertainty}
                       for day in s.days for i in day.activity_intents
                       if workspace.evidence_store.is_place_eligible(i.place_id)]
            optional_lines.append("Planning intents (model proposals): " + json.dumps(intents[:20]))
    if brief is not None and brief.flexible_constraints:
        optional_lines.append("Coordinate flexible preferences across the whole trip.")
    if workspace.last_validation is not None:
        v = workspace.last_validation
        err_codes = [f.code for f in v.errors[:8]]
        optional_lines.append(
            f"Last Validation: is_valid={v.is_valid}, errors={err_codes or 'none'}"
        )

    store = workspace.evidence_store
    shown_gaps = set(
        (progress_state.get("known_required_research_gaps") or [])
        + (progress_state.get("relevant_research_gaps") or [])
    ) if progress_state else None
    active_conflicts = [
        c for c in store.conflicts_by_id.values()
        if not c.resolved and (
            shown_gaps is None or f"conflict:{c.subject_place_id}.{c.fact_type}" in shown_gaps
        )
    ]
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
        if workspace.semantic_planning_enabled:
            schedule = [{"date": day.day_date.isoformat(), "place_id": a.place_id,
                         "start": a.start_hour, "minutes": a.duration_min, "source": a.duration_source}
                        for day in d.days for a in day.activities
                        if workspace.evidence_store.is_place_eligible(a.place_id)]
            optional_lines.append("Draft schedule (review only): " + json.dumps(schedule[:20]))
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
        progress_state_fn: Callable[[], dict[str, Any]] | None = None,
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
        self._progress_state_fn = progress_state_fn
        self._working_set = ActiveEvidenceWorkingSet(
            max_refs=config.active_evidence_max_refs,
            protection_turns=config.active_evidence_protection_turns,
            max_tokens=config.active_evidence_max_tokens,
        )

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

    def _sync_active_working_set(self, *, current_turn: int) -> set[str]:
        """Register genuinely recovered Workspace evidence IDs and evict expired pins (P04)."""
        store = self._workspace.evidence_store
        valid_ids = (
            set(getattr(store, "_raw_sources", {}).keys())
            | set(store.facts_by_id.keys())
            | set(self._workspace.route_evidence_by_id.keys())
        )
        # Pin newly recovered evidence IDs recorded by read_research_evidence
        recent = getattr(self._workspace, "recently_recovered_evidence_ids", None)
        if isinstance(recent, list) and recent:
            for ev_id in list(recent):
                if ev_id in valid_ids:
                    self._working_set.pin(ev_id, current_turn=current_turn, priority=2)
            recent.clear()

        # Deprioritize raw evidence already recorded into structured facts or active draft
        incorporated_sources = {
            f.source_evidence_id
            for f in store.facts_by_id.values()
            if f.source_evidence_id
        }
        if self._workspace.draft_itinerary is not None:
            incorporated_sources.update(self._workspace.draft_itinerary.effective_fact_evidence_ids)
        for ev_id in incorporated_sources:
            self._working_set.deprioritize(ev_id)

        active = self._working_set.active_ids(current_turn=current_turn)
        self._accounting.active_working_set_peak_size = max(
            self._accounting.active_working_set_peak_size, len(active)
        )
        return active

    def _run_step1_pruning(self, messages: list[AnyMessage]) -> tuple[list[AnyMessage], bool]:
        current_turn = self._accounting.current_model_turn
        active_protected_ids = self._sync_active_working_set(current_turn=current_turn)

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
        protected_tokens_used = 0
        protected_count = 0
        # Walk newest-to-oldest when deciding active protection so recent recoveries win token cap
        for idx in range(len(working) - 1, -1, -1):
            msg = working[idx]
            if (
                isinstance(msg, ToolMessage)
                and msg.response_metadata.get("context_editing", {}).get("cleared")
                and not messages[idx].response_metadata.get("context_editing", {}).get("cleared")
            ):
                refs = refs_by_idx.get(idx)
                if not refs:
                    # Non-recoverable tool outputs (e.g. errors/ambiguity/unstored data)
                    # are NEVER hard-pruned or mislabeled as recoverable; retain them for
                    # Step 2 SummarizationMiddleware or active reasoning.
                    working[idx] = messages[idx]
                    continue

                # P04: Protect recently recovered evidence in Active Evidence Working Set
                # within bounded max_tokens cap so ClearToolUsesEdit does not thrash!
                if active_protected_ids and any(r in active_protected_ids for r in refs):
                    orig_tokens = estimate_text_tokens(str(messages[idx].content))
                    if protected_tokens_used + orig_tokens <= self._working_set.max_tokens:
                        working[idx] = messages[idx]
                        protected_tokens_used += orig_tokens
                        protected_count += 1
                        continue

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

        if protected_tokens_used > 0:
            self._accounting.active_working_set_peak_tokens = max(
                self._accounting.active_working_set_peak_tokens, protected_tokens_used
            )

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
                        "protected_tool_messages": protected_count,
                        "protected_tokens": protected_tokens_used,
                        "working_set_size": len(active_protected_ids),
                    },
                )
            return working, True
        return messages, False

    def before_model(self, state: Any, runtime: Any) -> dict[str, Any] | None:
        self._accounting.current_model_turn += 1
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
        self._accounting.current_model_turn += 1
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
        progress_state = self._progress_state_fn() if self._progress_state_fn is not None else None
        anchor_text = build_domain_state_anchor(
            workspace=self._workspace,
            todos=todos if isinstance(todos, list) else None,
            goal=self._goal,
            remaining_research_summary=self._remaining_budget_fn(),
            max_chars=self._config.max_anchored_state_chars,
            progress_state=progress_state,
        )
        self._accounting.last_state_anchor_chars = len(anchor_text)
        self._accounting.phase_trace.append("state_anchoring")
        if self._observer is not None:
            self._observer.record("state_anchoring", {"anchor_chars": len(anchor_text)})

        # P05: Deterministic Finalization Reserve — when remaining main calls enter the
        # reserve window AND no decision-linked required gaps remain AND at least one
        # non-discarded verified place exists, remove broad discovery tools
        # (search_web, read_web_page)
        # so the final turns cannot be wasted on redundant research instead of drafting/validating.
        # Never blocks required research when known_required_research_gaps is non-empty!
        effective_tools = request.tools
        if (
            progress_state
            and progress_state.get("in_finalization_reserve")
            and not progress_state.get("draft_exists")
            and not progress_state.get("known_required_research_gaps")
            and not progress_state.get("outstanding_required_tasks")
            and any(
                self._workspace.candidate_decisions.get(pid) != "discarded"
                for pid in self._workspace.evidence_by_place_id
            )
            and request.tools
        ):
            filtered = [
                t
                for t in request.tools
                if getattr(t, "name", "") not in {"search_web", "read_web_page"}
            ]
            if filtered and len(filtered) < len(request.tools):
                effective_tools = filtered
                self._accounting.finalization_reserve_activations += 1
                if self._observer is not None:
                    self._observer.record(
                        "finalization_reserve_active",
                        {
                            "remaining_main_model_calls": progress_state.get("remaining_main_model_calls"),
                            "removed_tools": ["search_web", "read_web_page"],
                        },
                    )

        clean_messages = [
            m
            for m in request.messages
            if not (isinstance(m, HumanMessage) and m.name == ANCHOR_MESSAGE_NAME)
        ]
        registry = self._workspace.protected_registry
        def redact_value(value):
            if isinstance(value, str):
                return registry.redact(value)
            if isinstance(value, dict):
                return {k: redact_value(v) for k, v in value.items()}
            if isinstance(value, list):
                return [redact_value(v) for v in value]
            return value
        # Historical model messages may echo a private value supplied in the
        # user goal or in a rejected tool call. Only the next request is copied.
        clean_messages = [
            m.model_copy(update={"content": redact_value(m.content),
                                 "tool_calls": redact_value(m.tool_calls),
                                 "additional_kwargs": redact_value(m.additional_kwargs)})
            if isinstance(m, AIMessage) else m for m in clean_messages
        ]
        # Explicit private custom/venue/commitment text is never sent merely
        # because it happened to appear in provider data or an earlier tool result.
        def private_model_value(value):
            if isinstance(value, str):
                return registry.redact_model_private(value)
            if isinstance(value, list):
                return [private_model_value(v) for v in value]
            if isinstance(value, dict):
                return {k: private_model_value(v) for k, v in value.items()}
            return value

        def scrub_message(message):
            content = message.content
            if isinstance(message, ToolMessage) and isinstance(content, str):
                try:
                    content = json.dumps(private_model_value(json.loads(content)), ensure_ascii=False)
                except (ValueError, TypeError):
                    content = registry.redact_model_private(content)
            elif isinstance(content, str):
                content = registry.redact_model_private(content)
            return message.model_copy(update={"content": content})

        if registry.model_private_literals:
            clean_messages = [scrub_message(m) for m in clean_messages]
            anchor_text = registry.redact_model_private(anchor_text)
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

        if effective_tools is not request.tools:
            return request.override(messages=candidate_messages, tools=effective_tools)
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
