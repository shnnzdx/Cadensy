"""v0.4.0 Pydantic-only Chat Runtime factory composition tests."""

from __future__ import annotations

import pytest

from app.agents.e2e_runtime import LocalE2ERuntime
from app.agents.pydantic_runtime import PydanticChatAgentRuntime
from app.agents.runtime_factory import (
    ChatRuntimeConfigurationError,
    build_chat_runtime,
    chat_runtime_configuration_ready,
)


def test_missing_selector_uses_official_pydantic_runtime(monkeypatch):
    monkeypatch.delenv("CHAT_AGENT_RUNTIME", raising=False)
    selected = object()

    runtime = build_chat_runtime(
        system_prompt="test prompt",
        pydantic_runtime_factory=lambda: selected,
    )

    assert runtime is selected


def test_explicit_pydantic_selector_uses_official_pydantic_runtime(monkeypatch):
    monkeypatch.setenv("CHAT_AGENT_RUNTIME", "pydantic")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setenv("MOCK_AI", "0")

    runtime = build_chat_runtime(system_prompt="test prompt")

    assert isinstance(runtime, PydanticChatAgentRuntime)


@pytest.mark.parametrize("bad_selector", ["legacy", "unknown", "ollama"])
def test_retired_or_unknown_selector_fails_closed(monkeypatch, bad_selector):
    monkeypatch.setenv("CHAT_AGENT_RUNTIME", bad_selector)

    with pytest.raises(ChatRuntimeConfigurationError):
        build_chat_runtime(system_prompt="test prompt")


def test_local_e2e_runtime_is_allowed_only_in_mocked_test_environment(monkeypatch):
    monkeypatch.delenv("CHAT_AGENT_RUNTIME", raising=False)
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("MOCK_AI", "1")
    monkeypatch.setenv("CADENSY_E2E_FAKE_RUNTIME", "1")

    runtime = build_chat_runtime(system_prompt="test prompt")

    assert isinstance(runtime, LocalE2ERuntime)
    assert chat_runtime_configuration_ready(system_prompt="test prompt") is True

    monkeypatch.setenv("APP_ENV", "production")
    assert chat_runtime_configuration_ready(system_prompt="test prompt") is False
    with pytest.raises(ChatRuntimeConfigurationError):
        build_chat_runtime(system_prompt="test prompt")


def test_local_e2e_runtime_rejects_non_mocked_test_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("MOCK_AI", "0")
    monkeypatch.setenv("CADENSY_E2E_FAKE_RUNTIME", "1")

    assert chat_runtime_configuration_ready(system_prompt="test prompt") is False
    with pytest.raises(ChatRuntimeConfigurationError, match="MOCK_AI=1"):
        build_chat_runtime(system_prompt="test prompt")


def test_production_fails_closed_when_deepseek_api_key_is_missing(monkeypatch):
    monkeypatch.delenv("CHAT_AGENT_RUNTIME", raising=False)
    monkeypatch.delenv("CADENSY_E2E_FAKE_RUNTIME", raising=False)
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MOCK_AI", "0")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)

    assert chat_runtime_configuration_ready(system_prompt="test prompt") is False
