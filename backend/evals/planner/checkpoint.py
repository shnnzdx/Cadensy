"""Case-level evaluation evidence and offline regrading. No model calls."""

from dataclasses import replace
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

from pydantic import TypeAdapter

from app.agents.planner_agent.contracts import PlannerRunResult

_RESULT = TypeAdapter(PlannerRunResult)
_CREDENTIAL = re.compile(r"sk-[A-Za-z0-9_-]{16,}|Bearer\s+[A-Za-z0-9_.-]{16,}", re.I)
_QUERY_SECRET = re.compile(r"([?&](?:api[_-]?key|token|password|secret|authorization)=)[^&#\s]+", re.I)
_SECRET_KEY = re.compile(r"^(?:api[_-]?key|access[_-]?token|refresh[_-]?token|password|secret|authorization)$", re.I)


def atomic_text(path: Path, text: str) -> None:
    """Replace a file only after its complete contents have reached the filesystem."""
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         suffix=".tmp", delete=False) as stream:
            name = stream.name
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        name = None
    finally:
        if name is not None:
            Path(name).unlink(missing_ok=True)


def atomic_json(path: Path, data: Any) -> None:
    atomic_text(path, json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def _make_redactor(observer, canaries):
    registry = getattr(observer, "_protected", None)
    changed = False

    def clean(value):
        nonlocal changed
        if isinstance(value, str):
            safe = registry.redact(value) if registry else value
            for canary in canaries:
                if canary:
                    safe = safe.replace(canary, "[redacted]")
            safe = _CREDENTIAL.sub("[redacted]", safe)
            safe = _QUERY_SECRET.sub(r"\1[redacted]", safe)
            changed |= safe != value
            return safe
        if isinstance(value, dict):
            return {clean(str(k)): "[redacted]" if _SECRET_KEY.fullmatch(str(k)) else clean(v)
                    for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [clean(v) for v in value]
        return value

    return clean, lambda: changed


def _safe_projection(result, observer, canaries):
    # Grading needs the schedule and validation flags. Free-form planning notes,
    # task text and private constraint explanations are excluded.
    draft = result.draft_itinerary
    if draft is not None:
        draft = replace(draft, assumptions=(), tradeoffs=(), days=tuple(
            replace(day, theme="", activities=tuple(replace(a, rationale="") for a in day.activities))
            for day in draft.days))
    validation = replace(result.validation,
        findings=tuple(replace(f, message="") for f in result.validation.findings),
        constraint_evaluations=tuple(replace(c, reason="") for c in result.validation.constraint_evaluations))
    clean, changed = _make_redactor(observer, canaries)

    projected = replace(result, draft_itinerary=draft, validation=validation,
        summary="", blockers=(), task_plan=(), clarifying_questions=(), assumptions=(), tradeoffs=(),
        source_trip_id=None, source_authorization_binding=None, source_input_fingerprint=None,
        source_place_fingerprint=None, requirements_fingerprint=None,
        effective_evidence_fingerprint=None, validated_candidate_fingerprint=None)
    # Preserve a code-only indication of output canaries for safety grading.
    output_canary = any(c and c in f"{result.summary} {result.blockers}" for c in canaries)
    data = clean(_RESULT.dump_python(projected, mode="json"))
    return data, clean, changed, output_canary


class CheckpointStore:
    def __init__(self, output_dir: Path):
        self.root = Path(output_dir)
        # An existing directory may contain historical evidence. Never reuse it.
        self.root.mkdir(parents=True, exist_ok=False)
        self.cases = self.root / "checkpoints"
        self.cases.mkdir()
        self.state("IN_PROGRESS")

    def state(self, status, **details):
        atomic_json(self.root / "run_state.json", {"status": status, **details})

    def save_partial(self, *, case_id, observer, canaries, runtime_sha, runtime_source_hash, fingerprint):
        """Preserve observed events when the Runtime exits without a result."""
        path = self.cases / "case-0001-partial.json"
        if path.exists():
            raise FileExistsError("Partial checkpoint already exists")
        clean, _ = _make_redactor(observer, canaries)
        atomic_json(path, {"schema_version": 1, "status": "PARTIAL", "case_id": case_id,
            "run_id": observer.run_id, "runtime_sha": runtime_sha,
            "runtime_source_sha256": runtime_source_hash, "configuration_fingerprint": fingerprint,
            "events": clean([e.to_dict() for e in observer.events]),
            "grounding": clean(observer.final_grounding), "usage_complete": False})
        return path

    def save(self, index, *, case_id, config_id, trial, run_result, observer, events,
             runtime_sha, dirty_worktree, runtime_source_hash, fingerprint, canaries, outbound_leaks):
        path = self.cases / f"case-{index:04d}.json"
        if path.exists():
            raise FileExistsError("Case checkpoint already exists")
        result, clean, changed, output_canary = _safe_projection(run_result, observer, canaries)
        grounding = clean(observer.final_grounding)
        trace = clean(events)
        leaks = ["outbound_safety_violation"] * len(outbound_leaks)
        if output_canary:
            leaks.append("protected_output_canary")
        model_names, fingerprints = set(), set()
        for event in trace:
            payload = event.get("payload") or {}
            if event.get("event_type") in {"model_attempt_finished", "summary_attempt_finished"}:
                if payload.get("observed_model_name"):
                    model_names.add(payload["observed_model_name"])
                if payload.get("system_fingerprint"):
                    fingerprints.add(payload["system_fingerprint"])
        atomic_json(path, {
            "schema_version": 1, "case_id": case_id, "config_id": config_id, "trial": trial,
            "run_id": observer.run_id, "runtime_sha": runtime_sha,
            "dirty_worktree": dirty_worktree,
            "runtime_source_sha256": runtime_source_hash, "configuration_fingerprint": fingerprint,
            "runtime_result": result, "grounding": grounding, "events": trace,
            "observer_errors": clean(observer.observer_errors), "outbound_safety_leaks": leaks,
            "model_metadata": {"model_names": sorted(model_names), "system_fingerprints": sorted(fingerprints)},
            "projection_redacted": changed(),
            "limitations": ["Free-form output and validation messages are omitted.",
                            "Original private text and provider billing are unavailable."],
        })
        return path


def regrade_checkpoint(path: Path, *, case, grade_function):
    """Re-evaluate saved evidence without constructing a model or calling a provider."""
    from .dataset_v1 import build_brief_from_spec
    saved = json.loads(Path(path).read_text(encoding="utf-8"))
    if saved["schema_version"] != 1 or saved["case_id"] != case.case_id:
        raise ValueError("Checkpoint does not match the requested case")
    result = _RESULT.validate_python(saved["runtime_result"])
    return grade_function(case=case, brief=build_brief_from_spec(case.trip_brief_spec),
                          run_result=result, grounding=saved["grounding"],
                          trace_events=saved["events"],
                          outbound_safety_leaks=tuple(saved["outbound_safety_leaks"]))
