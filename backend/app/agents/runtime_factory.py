"""Application-composition entry point for Cadensy's official Pydantic Chat Runtime.

LegacyChatAgentRuntime was retired in v0.4.0.  Production always uses
PydanticChatAgentRuntime (fail-closed on missing provider configuration, never
falling back to a mock or legacy runtime).  Tests may inject a FunctionModel
runtime via ``pydantic_runtime_factory`` or enable ``LocalE2ERuntime`` strictly
in ``APP_ENV=test``.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from . import base
from .runtime_contract import ChatAgentRuntime


class ChatRuntimeConfigurationError(RuntimeError):
    """The configured runtime cannot be composed safely."""


PydanticRuntimeFactory = Callable[[], ChatAgentRuntime]

_PYDANTIC_CONFIGURATION_ERROR = "Pydantic Chat Runtime configuration is unavailable"


def chat_runtime_configuration_ready(*, system_prompt: str) -> bool:
    """Return configuration readiness without invoking a model provider."""
    fake_e2e = os.getenv("CADENSY_E2E_FAKE_RUNTIME") == "1"
    environment = os.getenv("APP_ENV", "development").strip().lower()
    if fake_e2e:
        return environment == "test" and base.is_mocked()
    if base.is_mocked():
        # Production and official Pydantic Chat Runtime never fall back to MOCK_AI.
        return False
    try:
        if not base.deepseek_runtime_configuration_ready():
            return False
        build_chat_runtime(system_prompt=system_prompt)
    except Exception:
        return False
    return True


def _build_production_pydantic_runtime(*, system_prompt: str) -> ChatAgentRuntime:
    from .pydantic_composition import build_pydantic_chat_runtime

    return build_pydantic_chat_runtime(system_prompt=system_prompt)


def build_chat_runtime(
    *,
    system_prompt: str,
    pydantic_runtime_factory: PydanticRuntimeFactory | None = None,
) -> ChatAgentRuntime:
    """Build the single official Pydantic Chat Runtime (or test-only E2E runtime)."""
    if os.getenv("CADENSY_E2E_FAKE_RUNTIME") == "1":
        if os.getenv("APP_ENV", "development").strip().lower() != "test":
            raise ChatRuntimeConfigurationError(
                "local E2E runtime is available only in APP_ENV=test"
            )
        if not base.is_mocked():
            raise ChatRuntimeConfigurationError(
                "local E2E runtime is available only when MOCK_AI=1"
            )
        from .e2e_runtime import LocalE2ERuntime

        return LocalE2ERuntime()

    selector = os.getenv("CHAT_AGENT_RUNTIME", "").strip().lower()
    if selector and selector != "pydantic":
        raise ChatRuntimeConfigurationError(
            "CHAT_AGENT_RUNTIME must be 'pydantic' (legacy runtime was retired in v0.4.0)"
        )

    if pydantic_runtime_factory is not None:
        return pydantic_runtime_factory()
    try:
        return _build_production_pydantic_runtime(system_prompt=system_prompt)
    except Exception as error:
        raise ChatRuntimeConfigurationError(_PYDANTIC_CONFIGURATION_ERROR) from error
