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
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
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

# Globally bounded shared ThreadPoolExecutor for short-lived synchronous DB /
# place-cache reads so concurrent runs never spawn unbounded OS threads (FIX-02).
_GLOBAL_SYNC_DB_MAX_WORKERS = 8
_GLOBAL_SYNC_DB_LOCK = threading.Lock()
_GLOBAL_SYNC_DB_EXECUTOR: ThreadPoolExecutor | None = None


def _get_global_sync_db_executor() -> ThreadPoolExecutor:
    global _GLOBAL_SYNC_DB_EXECUTOR
    with _GLOBAL_SYNC_DB_LOCK:
        if _GLOBAL_SYNC_DB_EXECUTOR is None:
            _GLOBAL_SYNC_DB_EXECUTOR = ThreadPoolExecutor(
                max_workers=_GLOBAL_SYNC_DB_MAX_WORKERS,
                thread_name_prefix="cadensy-planner-db",
            )
        return _GLOBAL_SYNC_DB_EXECUTOR


class RunDeadlineExceededError(TimeoutError):
    """Raised when the monotonic overall run deadline expires."""


class RunCancelledError(asyncio.CancelledError):
    """Raised when caller cancellation is observed at a safe boundary."""


class ModelCallBudgetExceededError(RuntimeError):
    """Raised when total model calls (main + summary) reach the configured cap."""


@dataclass
class ModelUsageAccounting:
    """Actual call-boundary model usage counters with atomic pre-call reservation (FIX-05).

    Distinguishes attempts (main/summary), successful responses, failed/cancelled
    attempts, provider-reported tokens (with completeness flag so partial usage
    is never misrepresented as complete), and local estimated tokens.
    """

    main_model_calls: int = 0
    summary_model_calls: int = 0
    main_model_attempts: int = 0
    summary_model_attempts: int = 0
    failed_model_attempts: int = 0
    blocked_model_attempts: int = 0
    successful_model_calls: int = 0
    input_tokens_reported: int | None = None
    output_tokens_reported: int | None = None
    _calls_missing_reported_usage: int = 0
    input_tokens_estimated: int = 0
    output_tokens_estimated: int = 0
    total_model_latency_ms: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def reserve_attempt(
        self,
        *,
        role: str,
        max_role_calls: int | None,
        max_total_calls: int | None,
    ) -> None:
        """Atomically reserve one model attempt BEFORE sending the request."""
        with self._lock:
            total_attempts = self.main_model_attempts + self.summary_model_attempts
            if max_total_calls is not None and total_attempts >= max_total_calls:
                self.blocked_model_attempts += 1
                raise ModelCallBudgetExceededError(
                    f"Total model call budget exhausted ({max_total_calls} attempts across main+summary)."
                )
            role_attempts = (
                self.summary_model_attempts if role == "summary" else self.main_model_attempts
            )
            if max_role_calls is not None and role_attempts >= max_role_calls:
                self.blocked_model_attempts += 1
                raise ModelCallBudgetExceededError(
                    f"{role.capitalize()} model call budget exhausted ({max_role_calls} attempts)."
                )
            if role == "summary":
                self.summary_model_attempts += 1
            else:
                self.main_model_attempts += 1

    def record_success(
        self,
        *,
        role: str,
        est_input_tokens: int,
        est_output_tokens: int,
        reported_input_tokens: int | None,
        reported_output_tokens: int | None,
        latency_ms: int,
    ) -> None:
        with self._lock:
            self.successful_model_calls += 1
            if role == "summary":
                self.summary_model_calls += 1
            else:
                self.main_model_calls += 1
            self.input_tokens_estimated += max(0, est_input_tokens)
            self.output_tokens_estimated += max(0, est_output_tokens)
            self.total_model_latency_ms += max(0, latency_ms)
            if reported_input_tokens is not None and reported_output_tokens is not None:
                self.input_tokens_reported = (
                    self.input_tokens_reported or 0
                ) + max(0, reported_input_tokens)
                self.output_tokens_reported = (
                    self.output_tokens_reported or 0
                ) + max(0, reported_output_tokens)
            else:
                self._calls_missing_reported_usage += 1

    def record_failure(self, *, est_input_tokens: int, latency_ms: int) -> None:
        with self._lock:
            self.failed_model_attempts += 1
            self.input_tokens_estimated += max(0, est_input_tokens)
            self.total_model_latency_ms += max(0, latency_ms)

    def measurement_snapshot(self) -> dict[str, int | bool | None]:
        """Retain actual partial accounting even when no PlannerRunResult returns."""
        with self._lock:
            return dict(main_attempts=self.main_model_attempts, summary_attempts=self.summary_model_attempts,
                failed_model_attempts=self.failed_model_attempts, model_ms=self.total_model_latency_ms,
                model_attempts_inflight=max(0, self.main_model_attempts + self.summary_model_attempts
                                            - self.successful_model_calls - self.failed_model_attempts),
                input_tokens_reported=self.input_tokens_reported, output_tokens_reported=self.output_tokens_reported,
                token_usage_complete=self._token_usage_complete_unlocked())

    def _token_usage_complete_unlocked(self) -> bool:
        return (self.successful_model_calls > 0 and self.failed_model_attempts == 0
                and self._calls_missing_reported_usage == 0
                and self.input_tokens_reported is not None
                and self.output_tokens_reported is not None
                and self.successful_model_calls == self.main_model_attempts + self.summary_model_attempts)

    @property
    def token_usage_complete(self) -> bool:
        """True ONLY when every attempted call succeeded AND reported provider usage.

        Failed or cancelled attempts without provider usage keep this ``False``
        while preserving any confirmed partial ``input_tokens_reported`` /
        ``output_tokens_reported`` from successful calls.
        """
        with self._lock:
            return self._token_usage_complete_unlocked()

    @property
    def total_calls(self) -> int:
        with self._lock:
            return self.main_model_calls + self.summary_model_calls

    @property
    def total_attempts(self) -> int:
        with self._lock:
            return self.main_model_attempts + self.summary_model_attempts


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
        self._finalization_exceeded_reserve = False
        self._queued_sync_ops = 0
        self._unfinished_sync_ops = 0
        self._pending_sync_futures: set[Any] = set()
        self._sync_db_semaphore = threading.Semaphore(
            max(1, concurrency.max_sync_db_workers)
        )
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

    def is_set(self) -> bool:
        """Thread-safe cancellation probe used by bounded worker operations."""
        return self.is_cancel_requested()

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
            return self._is_active_unlocked()

    def _is_active_unlocked(self) -> bool:
        if self._closed or self._cancellation_state is not CancellationState.NONE:
            return False
        if self._cancel_event is not None and self._cancel_event.is_set():
            return False
        return not self.clock.is_expired()

    def commit_if_active(self, fn: Callable[[], T]) -> tuple[bool, T | None]:
        """Atomically check active fence and execute an in-memory state commit (FIX-01).

        Eliminates TOCTOU between checking ``can_commit_state()`` and mutating
        ``PlanningWorkspace``. Never hold this lock across network or model I/O.
        """
        with self._lock:
            if not self._is_active_unlocked():
                return False, None
            return True, fn()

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

    async def run_sync_db(self, fn: Callable[[], T], *, allow_closed: bool = False) -> T:
        """Execute a short-lived sync DB function on the globally bounded worker pool.

        Distinguishes queued (not-yet-started, cancellable) work from already-running
        (non-cancellable) worker threads:
        - Pending futures are cancelled on ``cleanup()`` if not yet started.
        - Before entering ``fn()``, the worker re-checks Deadline & Cancellation and
          aborts immediately without executing DB work if the run is no longer active.
        - ``unfinished_sync_operations`` counts ONLY workers actively executing ``fn()``;
          ``queued_sync_operations`` counts tasks waiting to start.
        """
        self.check_active()
        executor = _get_global_sync_db_executor()
        loop = asyncio.get_running_loop()
        with self._lock:
            self._queued_sync_ops += 1

        def _tracked() -> T:
            acquired = False
            entered_fn = False
            try:
                while not acquired:
                    if not allow_closed and not self.can_commit_state():
                        if self.is_cancel_requested():
                            raise RunCancelledError(
                                "Queued sync DB work aborted before start due to cancellation."
                            )
                        raise RunDeadlineExceededError(
                            "Queued sync DB work aborted before start due to deadline."
                        )
                    acquired = self._sync_db_semaphore.acquire(timeout=0.02)

                # Re-check Deadline & Cancellation right before executing DB work
                if allow_closed:
                    self.check_active()
                elif not self.can_commit_state():
                    if self.is_cancel_requested():
                        raise RunCancelledError(
                            "Sync DB work aborted before execution due to cancellation."
                        )
                    raise RunDeadlineExceededError(
                        "Sync DB work aborted before execution due to deadline."
                    )

                with self._lock:
                    self._queued_sync_ops = max(0, self._queued_sync_ops - 1)
                    self._unfinished_sync_ops += 1
                entered_fn = True
                try:
                    return fn()
                finally:
                    with self._lock:
                        self._unfinished_sync_ops = max(0, self._unfinished_sync_ops - 1)
            except BaseException:
                if not entered_fn:
                    with self._lock:
                        self._queued_sync_ops = max(0, self._queued_sync_ops - 1)
                raise
            finally:
                if acquired:
                    self._sync_db_semaphore.release()

        raw_future = executor.submit(_tracked)
        with self._lock:
            self._pending_sync_futures.add(raw_future)

        def _on_done(f: Any) -> None:
            with self._lock:
                self._pending_sync_futures.discard(f)
                if f.cancelled():
                    self._queued_sync_ops = max(0, self._queued_sync_ops - 1)

        raw_future.add_done_callback(_on_done)
        async_fut = asyncio.wrap_future(raw_future, loop=loop)
        rem = self.clock.remaining_seconds() if allow_closed else self.clock.remaining_for_work()
        if rem is not None:
            try:
                return await asyncio.wait_for(asyncio.shield(async_fut), timeout=max(0.01, rem))
            except asyncio.TimeoutError as exc:
                raw_future.cancel()
                raise RunDeadlineExceededError(
                    "Overall run deadline expired while waiting for sync DB read."
                ) from exc
        return await async_fut

    def run_sync_db_blocking(self, fn: Callable[[], T], *, allow_closed: bool = False) -> T:
        """Run a short sync read on the same bounded pool under this run's deadline."""
        self.check_active()
        executor = _get_global_sync_db_executor()
        worker_started = threading.Event()

        def _tracked() -> T:
            worker_started.set()
            acquired = False
            entered = False
            try:
                while not acquired:
                    if not allow_closed and not self.can_commit_state():
                        self.check_active()
                    acquired = self._sync_db_semaphore.acquire(timeout=0.02)
                if allow_closed:
                    self.check_active()
                else:
                    self.check_active()
                with self._lock:
                    self._queued_sync_ops = max(0, self._queued_sync_ops - 1)
                    self._unfinished_sync_ops += 1
                entered = True
                try:
                    return fn()
                finally:
                    with self._lock:
                        self._unfinished_sync_ops = max(0, self._unfinished_sync_ops - 1)
            finally:
                if not entered:
                    with self._lock:
                        self._queued_sync_ops = max(0, self._queued_sync_ops - 1)
                if acquired:
                    self._sync_db_semaphore.release()

        with self._lock:
            self._queued_sync_ops += 1
        future = executor.submit(_tracked)
        with self._lock:
            self._pending_sync_futures.add(future)
        future.add_done_callback(lambda done: self._discard_sync_future(done, worker_started))
        remaining = self.clock.remaining_seconds() if allow_closed else self.clock.remaining_for_work()
        try:
            return future.result(timeout=remaining)
        except FutureTimeoutError as exc:
            future.cancel()
            raise RunDeadlineExceededError(
                "Overall run deadline expired while waiting for sync DB read."
            ) from exc

    def _discard_sync_future(self, future: Any, worker_started: threading.Event | None = None) -> None:
        with self._lock:
            self._pending_sync_futures.discard(future)
            if future.cancelled() and worker_started is not None and not worker_started.is_set():
                self._queued_sync_ops = max(0, self._queued_sync_ops - 1)

    def record_finalization_reserve_exceeded(self) -> None:
        with self._lock:
            self._finalization_exceeded_reserve = True

    def cleanup(self) -> None:
        """Release run-owned resources non-blockingly and cancel any queued sync DB futures.

        Note: ``cleanup_completed=True`` confirms run-owned cleanup finished,
        while ``unfinished_sync_operations`` separately reports any already-running
        non-cancellable sync DB threads so the two states are never conflated.
        """
        with self._lock:
            self._closed = True
            pending = list(self._pending_sync_futures)
            self._cleanup_completed = True
        for fut in pending:
            fut.cancel()

    @property
    def queued_sync_operations(self) -> int:
        with self._lock:
            return self._queued_sync_ops

    @property
    def finalization_exceeded_reserve(self) -> bool:
        with self._lock:
            return self._finalization_exceeded_reserve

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
    max_role_calls: int | None = None
    max_total_calls: int | None = None
    observer: Any | None = None  # Optional EvaluationObserver (PA-02D D07)
    outbound_guard: Any | None = None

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
            max_role_calls=self.max_role_calls,
            max_total_calls=self.max_total_calls,
            observer=self.observer,
            outbound_guard=self.outbound_guard,
        )

    def _reserve_before_call(self, *, check_authorization: bool = True) -> None:
        self.lifecycle.check_active()
        if check_authorization and self.outbound_guard is not None:
            self.outbound_guard.check()
        self.lifecycle.model_usage.reserve_attempt(
            role=self.role,
            max_role_calls=self.max_role_calls,
            max_total_calls=self.max_total_calls,
        )

    def _record_result(
        self, messages: list[BaseMessage], result: ChatResult, started: float
    ) -> None:
        est_in = count_messages_tokens(messages)
        est_out = 0
        rep_in: int | None = None
        rep_out: int | None = None
        rep_cache_hit: int | None = None
        rep_cache_miss: int | None = None
        observed_model_name: str | None = None
        system_fingerprint: str | None = None
        finish_reason: str | None = None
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
                in_details = usage.get("input_token_details")
                if isinstance(in_details, dict) and isinstance(in_details.get("cache_read"), int):
                    rep_cache_hit = (rep_cache_hit or 0) + in_details["cache_read"]
            resp_meta = getattr(msg, "response_metadata", None)
            if isinstance(resp_meta, dict):
                if isinstance(resp_meta.get("model_name"), str):
                    observed_model_name = resp_meta["model_name"]
                if isinstance(resp_meta.get("system_fingerprint"), str):
                    system_fingerprint = resp_meta["system_fingerprint"]
                if isinstance(resp_meta.get("finish_reason"), str):
                    finish_reason = resp_meta["finish_reason"]
                tok_usage = resp_meta.get("token_usage")
                if isinstance(tok_usage, dict):
                    if isinstance(tok_usage.get("prompt_cache_hit_tokens"), int):
                        rep_cache_hit = tok_usage["prompt_cache_hit_tokens"]
                    if isinstance(tok_usage.get("prompt_cache_miss_tokens"), int):
                        rep_cache_miss = tok_usage["prompt_cache_miss_tokens"]
        if rep_cache_miss is None and rep_in is not None and rep_cache_hit is not None:
            rep_cache_miss = max(0, rep_in - rep_cache_hit)
        self.lifecycle.model_usage.record_success(
            role=self.role,
            est_input_tokens=est_in,
            est_output_tokens=est_out,
            reported_input_tokens=rep_in,
            reported_output_tokens=rep_out,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        if self.observer is not None:
            first_msg = result.generations[0].message if result.generations else None
            tc_list = (
                [
                    {"id": tc.get("id"), "name": tc.get("name"), "args": tc.get("args")}
                    for tc in (first_msg.tool_calls or [])
                    if isinstance(tc, dict)
                ]
                if isinstance(first_msg, AIMessage)
                else []
            )
            raw_invalid = (
                getattr(first_msg, "invalid_tool_calls", None) or []
                if isinstance(first_msg, AIMessage)
                else []
            )
            invalid_tc_list = [
                {
                    "id": itc.get("id") if isinstance(itc, dict) else getattr(itc, "id", None),
                    "name": itc.get("name") if isinstance(itc, dict) else getattr(itc, "name", None),
                    "error": "invalid_arguments",
                    "argument_length": len(itc.get("args") or "") if isinstance(itc, dict)
                                       and isinstance(itc.get("args"), str) else None,
                }
                for itc in raw_invalid
            ]
            if invalid_tc_list:
                parsing_status = "invalid_tool_calls_present"
            elif finish_reason == "tool_calls" and not tc_list:
                parsing_status = "finish_tool_calls_without_parsed_calls"
            else:
                parsing_status = "ok"

            ev_name = (
                "summary_attempt_finished"
                if self.role == "summary"
                else "model_attempt_finished"
            )
            self.observer.record(
                ev_name,
                {
                    "role": self.role,
                    "est_input_tokens": est_in,
                    "est_output_tokens": est_out,
                    "reported_input_tokens": rep_in,
                    "reported_output_tokens": rep_out,
                    "reported_cache_hit_tokens": rep_cache_hit,
                    "reported_cache_miss_tokens": rep_cache_miss,
                    "observed_model_name": observed_model_name,
                    "system_fingerprint": system_fingerprint,
                    "finish_reason": finish_reason,
                    "valid_tool_call_count": len(tc_list),
                    "invalid_tool_call_count": len(invalid_tc_list),
                    "invalid_tool_calls": invalid_tc_list,
                    "argument_parsing_status": parsing_status,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "tool_calls": tc_list,
                    "content_preview": str(first_msg.content)[:300] if first_msg is not None else "",
                },
            )
            if parsing_status != "ok":
                self.observer.record(
                    "invalid_tool_call_detected",
                    {
                        "role": self.role,
                        "finish_reason": finish_reason,
                        "argument_parsing_status": parsing_status,
                        "valid_tool_call_count": len(tc_list),
                        "invalid_tool_call_count": len(invalid_tc_list),
                        "invalid_tool_calls": invalid_tc_list,
                        "reported_output_tokens": rep_out,
                    },
                )

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        self._reserve_before_call()
        started = time.perf_counter()
        if self.observer is not None:
            self.observer.record(
                "summary_attempt_started" if self.role == "summary" else "model_attempt_started",
                {"role": self.role, "message_count": len(messages)},
            )
        try:
            if isinstance(self.inner, BaseChatModel):
                result = self.inner._generate(
                    messages, stop=stop, run_manager=run_manager, **kwargs
                )
            else:
                from langchain_core.outputs import ChatGeneration

                invoke_kwargs = dict(kwargs)
                if stop is not None:
                    invoke_kwargs["stop"] = stop
                msg = self.inner.invoke(messages, **invoke_kwargs)
                result = ChatResult(generations=[ChatGeneration(message=msg)])
        except BaseException as exc:
            self.lifecycle.model_usage.record_failure(
                est_input_tokens=count_messages_tokens(messages),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            if self.observer is not None:
                self.observer.record(
                    "summary_attempt_failed" if self.role == "summary" else "model_attempt_failed",
                    {"role": self.role, "error_type": type(exc).__name__},
                )
            raise
        self._record_result(messages, result, started)
        return result

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        if self.outbound_guard is not None:
            await self.outbound_guard.acheck()
        self._reserve_before_call(check_authorization=False)
        started = time.perf_counter()
        if self.observer is not None:
            self.observer.record(
                "summary_attempt_started" if self.role == "summary" else "model_attempt_started",
                {"role": self.role, "message_count": len(messages)},
            )
        rem = self.lifecycle.clock.remaining_for_work()
        if isinstance(self.inner, BaseChatModel):
            coro = self.inner._agenerate(
                messages, stop=stop, run_manager=run_manager, **kwargs
            )

            async def _run_inner() -> ChatResult:
                return await coro
        else:
            from langchain_core.outputs import ChatGeneration

            invoke_kwargs = dict(kwargs)
            if stop is not None:
                invoke_kwargs["stop"] = stop

            async def _run_inner() -> ChatResult:
                msg = await self.inner.ainvoke(messages, **invoke_kwargs)
                return ChatResult(generations=[ChatGeneration(message=msg)])

        try:
            if rem is not None:
                try:
                    result = await asyncio.wait_for(_run_inner(), timeout=max(0.01, rem))
                except asyncio.TimeoutError as exc:
                    raise RunDeadlineExceededError(
                        f"Overall run deadline expired during {self.role} model call."
                    ) from exc
            else:
                result = await _run_inner()
        except BaseException as exc:
            self.lifecycle.model_usage.record_failure(
                est_input_tokens=count_messages_tokens(messages),
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
            if self.observer is not None:
                self.observer.record(
                    "summary_attempt_failed" if self.role == "summary" else "model_attempt_failed",
                    {"role": self.role, "error_type": type(exc).__name__},
                )
            raise
        self._record_result(messages, result, started)
        return result
