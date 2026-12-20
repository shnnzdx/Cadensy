"""Lightweight, optional Evaluation Observer for Planner Agent runs (PA-02D D07).

Design principles:
- Strictly optional (defaults to ``None`` in production so zero overhead when unused).
- Captures real execution events as they occur (BEFORE Context Compaction prunes or
  summarizes historical messages), preserving causal sequence and tool_call_id links.
- Never mutates Agent decisions, provider responses, budgets, or authoritative state.
- Sanitizes payloads against ``ProtectedDataRegistry`` and never uploads to external
  tracing services.
- Observer failures are recorded in ``observer_errors`` rather than silently faking
  a complete trace or crashing the Planner run.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import threading
import time
import uuid
from typing import Any


@dataclass(frozen=True)
class TraceEvent:
    """One timestamped, causally ordered execution event."""

    event_id: str
    seq: int
    run_id: str
    event_type: str
    timestamp_iso: str
    elapsed_ms: int
    tool_call_id: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "seq": self.seq,
            "run_id": self.run_id,
            "event_type": self.event_type,
            "timestamp_iso": self.timestamp_iso,
            "elapsed_ms": self.elapsed_ms,
            "tool_call_id": self.tool_call_id,
            "payload": self.payload,
        }


class EvaluationObserver:
    """In-memory, thread-safe observer attached to a single Planner Agent run."""

    def __init__(
        self,
        *,
        run_id: str = "",
        protected_registry: Any | None = None,
    ) -> None:
        self.run_id = run_id
        self._protected = protected_registry
        self._started = time.perf_counter()
        self._lock = threading.Lock()
        self._seq = 0
        self.events: list[TraceEvent] = []
        self.observer_errors: list[str] = []
        # Grounding observation snapshots captured at key boundaries (D07 §11.2)
        self.validation_history: list[dict[str, Any]] = []
        self.final_grounding: dict[str, Any] = {}

    def bind_run(self, *, run_id: str, protected_registry: Any | None = None) -> None:
        with self._lock:
            self.run_id = run_id
            if protected_registry is not None:
                self._protected = protected_registry

    def _sanitize_value(self, value: Any, *, depth: int = 0) -> Any:
        if depth > 4:
            return "[nested]"
        if hasattr(value, "model_dump"):
            return self._sanitize_value(value.model_dump(), depth=depth + 1)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and self._protected:
            if f"{value:g}" in self._protected.protected_numbers:
                return "[redacted_protected_value]"
        if isinstance(value, str):
            text = value[:500]
            if self._protected is not None:
                text = self._protected.redact(text)
            if self._protected is not None and self._protected.contains_protected_value(text):
                return "[redacted_protected_value]"
            lower = text.lower()
            if "bearer " in lower or "sk-" in lower:
                return "[redacted_credential]"
            return text
        if isinstance(value, dict):
            out: dict[str, Any] = {}
            for k, v in list(value.items())[:25]:
                ks = str(k)
                ks_low = ks.lower()
                is_numeric_token_counter = ks_low.endswith("_tokens") and (
                    v is None or isinstance(v, (int, float))
                )
                if not is_numeric_token_counter and any(
                    s in ks_low for s in ("api_key", "token", "secret", "password", "authorization")
                ):
                    out[ks] = "[redacted]"
                else:
                    out[ks] = self._sanitize_value(v, depth=depth + 1)
            return out
        if isinstance(value, (list, tuple)):
            return [self._sanitize_value(v, depth=depth + 1) for v in value[:20]]
        return value

    def record(
        self,
        event_type: str,
        payload: dict[str, Any] | None = None,
        *,
        tool_call_id: str | None = None,
    ) -> None:
        try:
            safe_payload = self._sanitize_value(payload or {})
            with self._lock:
                self._seq += 1
                ev = TraceEvent(
                    event_id=f"ev-{uuid.uuid4().hex[:10]}",
                    seq=self._seq,
                    run_id=self.run_id,
                    event_type=event_type,
                    timestamp_iso=datetime.now(timezone.utc).isoformat(),
                    elapsed_ms=int((time.perf_counter() - self._started) * 1000),
                    tool_call_id=tool_call_id,
                    payload=safe_payload if isinstance(safe_payload, dict) else {"value": safe_payload},
                )
                self.events.append(ev)
        except Exception as exc:  # pragma: no cover - defensive observer isolation
            with self._lock:
                self.observer_errors.append(f"{event_type}: {type(exc).__name__}: {exc}")

    def record_validation_snapshot(self, report_dict: dict[str, Any]) -> None:
        try:
            safe = self._sanitize_value(report_dict)
            with self._lock:
                if isinstance(safe, dict):
                    self.validation_history.append(safe)
        except Exception as exc:  # pragma: no cover
            with self._lock:
                self.observer_errors.append(f"validation_snapshot: {exc}")

    def capture_final_grounding(self, workspace: Any) -> None:
        """Capture verified places, facts, routes, and conflicts for independent grading."""
        try:
            places = {
                pid: {
                    "place_id": p.place_id,
                    "name": p.name,
                    "destination": p.destination,
                    "category": p.category,
                    "price_per_person": p.price_per_person,
                    "opening_hours_text": p.opening_hours_text,
                    "is_meal_venue": p.is_meal_venue,
                    "dietary_tags": list(p.dietary_tags),
                    "tags": list(p.tags),
                    "source": p.provenance.source.value,
                    "verified": p.provenance.verified,
                }
                for pid, p in workspace.evidence_by_place_id.items()
            }
            facts = [
                {
                    "evidence_id": f.evidence_id,
                    "subject_place_id": f.subject_place_id,
                    "fact_type": f.fact_type,
                    "value": f.value,
                    "status": f.status.value,
                    "verification_level": f.verification_level.value,
                    "source_provider": f.source_provider,
                    "original_source_url": f.original_source_url,
                    "source_evidence_id": f.source_evidence_id,
                    "supporting_excerpt": f.supporting_excerpt[:300],
                    "applicable_date": f.applicable_date,
                    "applicable_days": f.applicable_days,
                    "audience": f.audience,
                    "currency": f.currency,
                    "unit": f.unit,
                }
                for f in workspace.evidence_store.facts_by_id.values()
            ]
            routes = {
                rid: {
                    "route_evidence_id": r.route_evidence_id,
                    "origin_place_id": r.origin_place_id,
                    "destination_place_id": r.destination_place_id,
                    "direction_key": r.direction_key,
                    "mode": r.mode.value,
                    "route_distance_m": r.route_distance_m,
                    "walking_distance_m": r.walking_distance_m,
                    "walking_distance_complete": r.walking_distance_complete,
                    "estimated_duration_sec": r.estimated_duration_sec,
                    "provider": r.provider,
                    "status": r.status.value,
                }
                for rid, r in workspace.route_evidence_by_id.items()
            }
            conflicts = [
                {
                    "conflict_id": c.conflict_id,
                    "subject_place_id": c.subject_place_id,
                    "fact_type": c.fact_type,
                    "resolved": c.resolved,
                    "evidence_ids": list(c.evidence_ids),
                }
                for c in workspace.evidence_store.conflicts_by_id.values()
            ]
            raw_sources = {
                ev_id: {
                    "evidence_id": src.evidence_id,
                    "source_provider": src.source_provider,
                    "original_url": src.original_url,
                    "canonical_url": src.canonical_url,
                    "searchable_text": src.searchable_text[:600],
                }
                for ev_id, src in getattr(workspace.evidence_store, "_raw_sources", {}).items()
            }
            with self._lock:
                grounding = {
                    "places": places,
                    "facts": facts,
                    "raw_sources": raw_sources,
                    "routes": routes,
                    "conflicts": conflicts,
                    "entity_matches": {
                        k: {
                            "status": m.status.value,
                            "matched_place_id": m.matched_place_id,
                            "navigable": m.navigable,
                        }
                        for k, m in workspace.entity_matches.items()
                    },
                }
                def redact_grounding(value):
                    if isinstance(value, str):
                        return self._protected.redact(value) if self._protected else value
                    if isinstance(value, dict):
                        return {k: redact_grounding(v) for k, v in value.items()}
                    if isinstance(value, (list, tuple)):
                        return [redact_grounding(v) for v in value]
                    return value
                self.final_grounding = redact_grounding(grounding)
        except Exception as exc:  # pragma: no cover
            with self._lock:
                self.observer_errors.append(f"final_grounding: {exc}")

    def trace_integrity_summary(self) -> dict[str, Any]:
        """Report tool requested/executed/succeeded counts and trace completeness (FIX-05)."""
        with self._lock:
            events_copy = list(self.events)
            err_count = len(self.observer_errors)

        requested_from_model = 0
        parsed_valid = 0
        parsed_invalid = 0
        schema_rejected = 0
        finish_anomalies = 0
        executed = 0
        succeeded = 0
        tool_errors = 0
        for ev in events_copy:
            if ev.event_type == "model_attempt_finished":
                v_cnt = len(ev.payload.get("tool_calls") or [])
                inv_cnt = int(ev.payload.get("invalid_tool_call_count") or 0)
                parsed_valid += v_cnt
                parsed_invalid += inv_cnt
                requested_from_model += v_cnt + inv_cnt
                if ev.payload.get("argument_parsing_status") == "finish_tool_calls_without_parsed_calls":
                    finish_anomalies += 1
            elif ev.event_type == "tool_call_schema_error":
                schema_rejected += 1
                tool_errors += 1
            elif ev.event_type == "tool_call_requested":
                executed += 1
            elif ev.event_type == "tool_call_finished":
                res = ev.payload.get("result")
                if isinstance(res, dict) and res.get("status") in {"rejected", "blocked", "budget_exceeded", "invalid_request"}:
                    tool_errors += 1
                else:
                    succeeded += 1
            elif ev.event_type == "tool_call_error":
                tool_errors += 1

        return {
            "trace_complete": err_count == 0,
            "observer_error_count": err_count,
            "tool_calls_requested": requested_from_model,
            "tool_calls_parsed_valid": parsed_valid,
            "tool_calls_parsed_invalid": parsed_invalid,
            "tool_calls_schema_rejected": schema_rejected,
            "finish_tool_calls_anomalies": finish_anomalies,
            "tool_calls_executed": executed,
            "tool_calls_succeeded": succeeded,
            "tool_calls_failed_or_blocked": tool_errors,
        }

    def to_openai_trajectory(self, user_prompt: str) -> list[dict[str, Any]]:
        """Convert pre-compaction observed events into AgentEvals OpenAI-compatible trajectory.

        Preserves exact tool call requests and tool results even when Step 1/Step 2
        Context Compaction pruned or summarized messages during the run!
        """
        messages: list[dict[str, Any]] = [{"role": "user", "content": user_prompt}]
        with self._lock:
            events_copy = list(self.events)

        for ev in events_copy:
            if ev.event_type == "model_attempt_finished":
                tool_calls = ev.payload.get("tool_calls") or []
                content = str(ev.payload.get("content_preview") or "")
                msg: dict[str, Any] = {"role": "assistant", "content": content}
                if tool_calls:
                    import json as _json

                    msg["tool_calls"] = [
                        {
                            "id": str(tc.get("id") or f"call_{ev.seq}_{idx}"),
                            "type": "function",
                            "function": {
                                "name": str(tc.get("name") or ""),
                                "arguments": (
                                    tc.get("args")
                                    if isinstance(tc.get("args"), str)
                                    else _json.dumps(tc.get("args") or {}, ensure_ascii=False, sort_keys=True)
                                ),
                            },
                        }
                        for idx, tc in enumerate(tool_calls)
                        if isinstance(tc, dict)
                    ]
                messages.append(msg)
            elif ev.event_type in {"tool_call_finished", "tool_call_error"}:
                import json as _json

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": ev.tool_call_id or f"tool_{ev.seq}",
                        "name": str(ev.payload.get("tool_name") or ""),
                        "content": _json.dumps(ev.payload.get("result") or ev.payload, ensure_ascii=False),
                    }
                )
        return messages
