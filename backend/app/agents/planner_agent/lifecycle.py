"""Execution Lifecycle, Overall Deadline, Cooperative Cancellation & Model Accounting (PA-02C C06, C07, C09, C10).

Design principles:
- Overall Deadline uses a monotonic clock (``time.monotonic``) and propagates
  remaining budget to main model calls, summary model calls, tools, and HTTP
  requests (never granting each step a fresh full deadline).
- Cooperative Cancellation distinguishes ``NONE -> REQUESTED -> IN_PROGRESS -> TERMINATED``
  and enforces a state-commit fence (``can_commit_state()``) so late results
  from cancelled or timed-out operations can NEVER mutate a closed Workspace.
- Single-finalization guard prevents duplicate finalization or cancel/completion races.
- ``BudgetedChatModel`` wraps BOTH Main Planner Model and Summary Model at the
  actual call boundary so model calls and token usage stay 100% accurate even
  after Context Compaction deletes historical messages.
- Sync DB operations run through a bounded worker pool that tracks
  ``unfinished_sync_operations`` if outer cancellation occurs while a sync DB
  call is still in flight (honestly acknowledging Python cannot kill running threads).
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import threading
import time
from typing import Any, Callable, TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatResult

from .context_management import count_messages_tokens, estimate_text_tokens
from .contracts import (
    CancellationState,
    ConcurrencyConfig,
    ExecutionTerminationReason,
    LifecycleConfig,
)

T = TypeVar("T")


class RunDeadlineExceededError(TimeoutError):
    """Raised when the monotonic overall run deadline expires."""


class RunCancelledError(asyncio.CancelledError):
    """Raised when caller cancellation is observed at a safe boundary."""


class ModelCallBudgetExceededError(RuntimeError):
    """Raised when total model calls (main + summary) reach the configured cap."""


@dataclass
class ModelUsageAccounting:
    """Actual call-boundary model usage counters (survives Context Compaction)."""

    main_model_calls: int = 0
    summary_model_calls: int = 0
    input_tokens_reported: int | None = None
    output_tokens_reported: int | None = None
    input_tokens_estimated: int = 0
    output_tokens_estimated: int = 0
    total_model_latency_ms: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record_call(
        self,
        *,
        role: str,  # "main" | "summary"
        est_input_tokens: int,
        est_output_tokens: int,
        reported_input_tokens: int | None,
        reported_output_tokens: int | None,
        latency_ms: int,
    ) -> None:
        with self._lock:
            if role == "summary":
                self.summary_model_calls += 1
            else:
                self.main_model_calls += 1
            self.input_tokens_estimated += max(0, est_input_tokens)
            self.output_tokens_estimated += max(0, est_output_tokens)
            self.total_model_latency_ms += max(0, latency_ms)
            if reported_input_tokens is not None:
                self.input_tokens_reported = (
                    self.input_tokens_reported or 0
                ) + max(0, reported_input_tokens)
            if reported_output_tokens is not None:
                self.output_tokens_reported = (
                    self.output_tokens_reported or 0
                ) + max(0, reported_output_tokens)

    @property
    def total_calls(self) -> int:
        with self._lock:
            return self.main_model_calls + self.summary_model_calls


class RunDeadlineClock:
    """Monotonic clock enforcing one shared Overall Deadline across an entire run."""

    def __init__(
        self,
        *,
        overall_deadline_seconds: float | None,
        finalization_reserve_seconds: float = 0.5,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._clock = clock_fn
        self._started_at = clock_fn()
        self._deadline_seconds = overall_deadline_seconds
        self._reserve_seconds = max(0.0, finalization_reserve_seconds)
        self._deadline_at = (
            self._started_at + overall_deadline_seconds
            if overall_deadline_seconds is not None
            else None
        )

    @property
    def deadline_seconds(self) -> float | None:
        return self._deadline_seconds

    def elapsed_ms(self) -> int:
        return max(0, int((self._clock() - self._started_at) * 1000))

    def remaining_seconds(self) -> float | None:
        if self._deadline_at is None:
            return None
        return max(0.0, self._deadline_at - self._clock())

    def remaining_for_work(self) -> float | None:
        rem = self.remaining_seconds()
        if rem is None:
            return None
        # Keep reserve unless total deadline itself is smaller than reserve
        reserve = min(self._reserve_seconds, (self._deadline_seconds or 0.0) * 0.25)
        return max(0.0, rem - reserve)

    def is_expired(self) -> bool:
        rem = self.remaining_for_work()
        return rem is not None and rem <= 0.0

    def effective_timeout(self, requested_timeout: float) -> float:
        rem = self.remaining_for_work()
        if rem is None:
            return max(0.01, requested_timeout)
        if rem <= 0.0:
            raise RunDeadlineExceededError("Overall run deadline exceeded.")
        return max(0.01, min(requested_timeout, rem))


class RunLifecycleController:
    """Coordinates deadline, cancellation, bounded concurrency, and workspace fencing."""

    def __init__(
        self,
        *,
        lifecycle: LifecycleConfig,
        concurrency: ConcurrencyConfig,
        cancel_event: asyncio.Event | None = None,
        clock_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self.clock = RunDeadlineClock(
            overall_deadline_seconds=lifecycle.overall_deadline_seconds,
            finalization_reserve_seconds=lifecycle.finalization_reserve_seconds,
            clock_fn=clock_fn,
        )
        self.concurrency = concurrency
        self.model_usage = ModelUsageAccounting()
        self._cancel_event = cancel_event
        self._lock = threading.Lock()
        self._cancellation_state = CancellationState.NONE
        self._termination_reason: ExecutionTerminationReason | None = None
        self._closed = False
        self._finalized = False
        self._cleanup_completed = False
        self._unfinished_sync_ops = 0
        self._sync_executor: ThreadPoolExecutor | None = None
        self._io_semaphore: asyncio.Semaphore | None = None

    def get_io_semaphore(self) -> asyncio.Semaphore:
        if self._io_semaphore is None:
            self._io_semaphore = asyncio.Semaphore(
                max(1, self.concurrency.max_external_io_concurrency)
            )
        return self._io_semaphore

    def request_cancel(self) -> None:
        with self._lock:
            if self._cancellation_state is CancellationState.NONE:
                self._cancellation_state = CancellationState.REQUESTED
        if self._cancel_event is not None:
            self._cancel_event.set()

    def is_cancel_requested(self) -> bool:
        if self._cancel_event is not None and self._cancel_event.is_set():
            with self._lock:
                if self._cancellation_state is CancellationState.NONE:
                    self._cancellation_state = CancellationState.REQUESTED
            return True
        with self._lock:
            return self._cancellation_state is not CancellationState.NONE

    def check_active(self) -> None:
        """Raise RunCancelledError or RunDeadlineExceededError if run must stop."""
        if self.is_cancel_requested():
            with self._lock:
                if self._cancellation_state is CancellationState.REQUESTED:
                    self._cancellation_state = CancellationState.IN_PROGRESS
            raise RunCancelledError("Planner run was cancelled by caller.")
        if self.clock.is_expired():
            raise RunDeadlineExceededError("Overall run deadline exceeded.")

    def can_commit_state(self) -> bool:
        """Fence: returns False once run is closed/cancelled/expired."""
        with self._lock:
            if self._closed or self._cancellation_state is not CancellationState.NONE:
                return False
        if self._cancel_event is not None and self._cancel_event.is_set():
            return False
        return not self.clock.is_expired()

    def close_and_record_termination(self, reason: ExecutionTerminationReason) -> None:
        """Idempotent single-finalization state transition (prevents cancel/finish races)."""
        with self._lock:
            if self._finalized:
                return
            self._finalized = True
            self._closed = True
            self._termination_reason = reason
            if reason in {
                ExecutionTerminationReason.CALLER_CANCELLED,
                ExecutionTerminationReason.DEADLINE_EXCEEDED,
            }:
                self._cancellation_state = CancellationState.TERMINATED

    async def run_sync_db(self, fn: Callable[[], T]) -> T:
        """Execute a short-lived sync DB function in a bounded worker pool."""
        self.check_active()
        if self._sync_executor is None:
            self._sync_executor = ThreadPoolExecutor(
                max_workers=max(1, self.concurrency.max_sync_db_workers),
                thread_name_prefix="cadensy-planner-db",
            )
        loop = asyncio.get_running_loop()
        with self._lock:
            self._unfinished_sync_ops += 1

        def _tracked() -> T:
            try:
                return fn()
            finally:
                with self._lock:
                    self._unfinished_sync_ops = max(0, self._unfinished_sync_ops - 1)

        fut = loop.run_in_executor(self._sync_executor, _tracked)
        rem = self.clock.remaining_for_work()
        if rem is not None:
            try:
                return await asyncio.wait_for(asyncio.shield(fut), timeout=max(0.01, rem))
            except asyncio.TimeoutError as exc:
                raise RunDeadlineExceededError(
                    "Overall run deadline expired while waiting for sync DB read."
                ) from exc
        return await fut

    def cleanup(self) -> None:
        if self._sync_executor is not None:
            # Never block indefinitely waiting for a non-cooperative sync worker
            self._sync_executor.shutdown(wait=False, cancel_futures=True)
            self._sync_executor = None
        with self._lock:
            self._cleanup_completed = True

    @property
    def termination_reason(self) -> ExecutionTerminationReason:
        with self._lock:
            return self._termination_reason or ExecutionTerminationReason.NORMAL_COMPLETION

    @property
    def cancellation_state(self) -> CancellationState:
        with self._lock:
            return self._cancellation_state

    @property
    def cleanup_completed(self) -> bool:
        with self._lock:
            return self._cleanup_completed

    @property
    def unfinished_sync_operations(self) -> int:
        with self._lock:
            return self._unfinished_sync_ops


class BudgetedChatModel(BaseChatModel):
    """Thin ChatModel adapter enforcing deadline, cancellation, and true call accounting.

    Used for BOTH the Main Planner Model and the Summary Model so summary calls
    and retries are never hidden from ``ExecutionMetrics`` or ``Overall Deadline``.
    """

    inner: Any  # BaseChatModel or RunnableBinding returned by bind_tools
    lifecycle: Any  # RunLifecycleController
    role: str = "main"  # "main" | "summary"
    max_total_calls: int | None = None

    @property
    def _llm_type(self) -> str:
        inner_type = getattr(self.inner, "_llm_type", "runnable")
        return f"budgeted_{self.role}_{inner_type}"

    def bind_tools(self, tools: Any, **kwargs: Any) -> Any:
        bound_inner = self.inner.bind_tools(tools, **kwargs)
        if bound_inner is self.inner:
            return self
        return BudgetedChatModel(
            inner=bound_inner,
            lifecycle=self.lifecycle,
            role=self.role,
            max_total_calls=self.max_total_calls,
        )

    def _check_before_call(self) -> None:
        self.lifecycle.check_active()
        if (
            self.max_total_calls is not None
            and self.lifecycle.model_usage.total_calls >= self.max_total_calls
        ):
            raise ModelCallBudgetExceededError(
                f"Total model call budget exceeded ({self.max_total_calls} calls across main+summary)."
            )

    def _record_result(
        self, messages: list[BaseMessage], result: ChatResult, started: float
    ) -> None:
        est_in = count_messages_tokens(messages)
        est_out = 0
        rep_in: int | None = None
        rep_out: int | None = None
        for gen in result.generations:
            msg = gen.message
            est_out += estimate_text_tokens(str(msg.content))
            if isinstance(msg, AIMessage) and msg.tool_calls:
                est_out += estimate_text_tokens(str(msg.tool_calls))
            usage = getattr(msg, "usage_metadata", None)
            if isinstance(usage, dict):
                if isinstance(usage.get("input_tokens"), int):
                    rep_in = (rep_in or 0) + usage["input_tokens"]
                if isinstance(usage.get("output_tokens"), int):
                    rep_out = (rep_out or 0) + usage["output_tokens"]
        self.lifecycle.model_usage.record_call(
            role=self.role,
            est_input_tokens=est_in,
            est_output_tokens=est_out,
            reported_input_tokens=rep_in,
            reported_output_tokens=rep_out,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._check_before_call()
        started = time.perf_counter()
        if hasattr(self.inner, "_generate"):
            result = self.inner._generate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            )
        else:
            from langchain_core.outputs import ChatGeneration

            msg = self.inner.invoke(messages, **kwargs)
            result = ChatResult(generations=[ChatGeneration(message=msg)])
        self._record_result(messages, result, started)
        return result

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._check_before_call()
        started = time.perf_counter()
        rem = self.lifecycle.clock.remaining_for_work()
        if hasattr(self.inner, "_agenerate"):
            coro = self.inner._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            )
            async def _run_inner() -> ChatResult:
                return await coro
        else:
            from langchain_core.outputs import ChatGeneration

            async def _run_inner() -> ChatResult:
                msg = await self.inner.ainvoke(messages, **kwargs)
                return ChatResult(generations=[ChatGeneration(message=msg)])

        if rem is not None:
            try:
                result = await asyncio.wait_for(_run_inner(), timeout=max(0.01, rem))
            except asyncio.TimeoutError as exc:
                raise RunDeadlineExceededError(
                    f"Overall run deadline expired during {self.role} model call."
                ) from exc
        else:
            result = await _run_inner()
        self._record_result(messages, result, started)
        return result
