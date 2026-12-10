from __future__ import annotations

import ast
import inspect
import threading
from dataclasses import fields

import pytest
from sqlalchemy.orm import Session

from app.agents import runtime_contract
from app.agents.execution import (
    AgentExecutionCapacityExceeded,
    AgentExecutionConfig,
    AgentRequestDeadlineExceeded,
    AgentToolDeadlineExceeded,
)
from app.agents.runtime_contract import (
    AgentClarification,
    AgentReplyOnly,
    AgentSuggestedChange,
    ReplacementCandidateEvidence,
    RuntimeHistoryTurn,
    RuntimeLimits,
    RuntimeObservation,
    RuntimeRequest,
    RuntimeResult,
    ToolExecutionEvidence,
)
from app.domain.chat import service as chat_service
from tests import runtime_contract_fake_runtime
from tests.runtime_contract_fake_runtime import FakeAlternativeRuntime


def _request(*, selected_item_ref: str | None = None) -> RuntimeRequest:
    return RuntimeRequest(
        message="Move the museum to 3 PM",
        history=(RuntimeHistoryTurn(role="user", text="Please help with Wednesday."),),
        selected_item_ref=selected_item_ref,
        request_id="runtime-contract-test",
        limits=RuntimeLimits(max_rounds=5, max_total_tokens=120000),
    )


def _execution() -> AgentExecutionConfig:
    return AgentExecutionConfig(
        request_timeout_seconds=1.0,
        provider_timeout_seconds=0.5,
        tool_timeout_seconds=0.25,
    )


class _RecordingCapability:
    def __init__(self) -> None:
        self.calls = 0

    def run_with_read_only_tools(self, operation):
        self.calls += 1
        return operation(())


def test_runtime_request_has_no_authoritative_scope_or_request_session_fields():
    field_names = {field.name for field in fields(RuntimeRequest)}

    assert field_names == {
        "message",
        "history",
        "selected_item_ref",
        "request_id",
        "limits",
    }
    assert "trip_id" not in field_names
    assert "actor_membership_id" not in field_names
    assert "session" not in field_names


def test_evidence_dtos_detach_mutable_inputs_and_reject_nested_mutation():
    class MutableText(str):
        pass

    candidate = ReplacementCandidateEvidence(
        candidate_id="trusted-cafe",
        title="Trusted Cafe",
        place="River North",
        lat=41.9,
        lng=-87.6,
        price_per_person=21.0,
    )
    fabricated = ReplacementCandidateEvidence(
        candidate_id="fabricated-cafe",
        title="Fabricated Cafe",
        place="River North",
        lat=41.9,
        lng=-87.6,
        price_per_person=21.0,
    )
    caller_candidates = [candidate]
    evidence = ToolExecutionEvidence(
        tool_name="find_replacement_place",
        status="succeeded",
        replacement_candidates=caller_candidates,
    )

    caller_candidates.append(fabricated)

    assert evidence.replacement_candidates == (candidate,)
    assert isinstance(evidence.replacement_candidates, tuple)
    with pytest.raises(AttributeError):
        evidence.replacement_candidates.append(fabricated)  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        evidence.replacement_candidates[0].title = "Changed"  # type: ignore[misc]
    with pytest.raises(ValueError, match="identity and location text"):
        ReplacementCandidateEvidence(
            candidate_id=MutableText("mutable-text"),
            title="Trusted Cafe",
            place="River North",
            lat=41.9,
            lng=-87.6,
            price_per_person=21.0,
        )


def test_runtime_result_detaches_evidence_collection_and_rejects_unvalidated_entries():
    evidence = ToolExecutionEvidence(tool_name="get_current_plan", status="succeeded")
    caller_evidence = [evidence]
    result = RuntimeResult(
        reply="Scoped plan read completed.",
        outcome=AgentReplyOnly(),
        candidate_options=(),
        observation=RuntimeObservation(
            trace_id="immutable-evidence", round_count=1, total_tokens=1, total_elapsed_ms=1
        ),
        tool_execution_evidence=caller_evidence,
    )

    caller_evidence.append(ToolExecutionEvidence(tool_name="get_trip_facts", status="succeeded"))

    assert result.tool_execution_evidence == (evidence,)
    assert isinstance(result.tool_execution_evidence, tuple)
    with pytest.raises(AttributeError):
        result.tool_execution_evidence.append(evidence)  # type: ignore[attr-defined]
    with pytest.raises(ValueError, match="validated DTOs"):
        ToolExecutionEvidence(
            tool_name="find_replacement_place",
            status="succeeded",
            replacement_candidates=[object()],  # type: ignore[list-item]
        )
    with pytest.raises(ValueError, match="validated DTOs"):
        RuntimeResult(
            reply="Invalid evidence is rejected.",
            outcome=AgentReplyOnly(),
            candidate_options=(),
            observation=RuntimeObservation(
                trace_id="invalid-evidence", round_count=1, total_tokens=1, total_elapsed_ms=1
            ),
            tool_execution_evidence=[object()],  # type: ignore[list-item]
        )


def _imported_modules(source: str) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            modules.add(node.module)
    return modules


def test_framework_neutral_contract_has_no_framework_provider_or_orm_imports():
    imports = _imported_modules(inspect.getsource(runtime_contract))
    forbidden = {"pydantic_ai", "openai", "fastapi", "sqlalchemy"}

    assert all(
        not any(module == name or module.startswith(f"{name}.") for name in forbidden)
        for module in imports
    )
    assert "pydantic_ai" in _imported_modules("from pydantic_ai import Agent")
    assert "sqlalchemy.orm" in _imported_modules("from sqlalchemy.orm import Session")


def test_clarification_outcome_requires_explicit_user_visible_reply():
    observation = RuntimeObservation(
        trace_id="trace-clarification",
        round_count=0,
        total_tokens=0,
        total_elapsed_ms=0.0,
    )

    result = RuntimeResult(
        reply="What time should I move the museum to?",
        outcome=AgentClarification(),
        candidate_options=(),
        observation=observation,
    )

    assert result.reply == "What time should I move the museum to?"
    with pytest.raises(ValueError, match="user-visible reply"):
        RuntimeResult(
            reply="",
            outcome=AgentClarification(),
            candidate_options=(),
            observation=observation,
        )


