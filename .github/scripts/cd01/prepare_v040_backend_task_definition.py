"""Prepare and validate the narrow V040 production backend ECS task definition.

Unlike the historical CD-03 helper (which required retired activation latches,
``CHAT_AGENT_RUNTIME``, and ``DISABLE_SCHEDULER=1``), this helper produces the
official V040 production runtime profile:

- Strips retired B2C/B2D/B2E/B3 gates, obsolete runtime-switching/activation
  latches, and retired ``CADENSY_B2C_HMAC_KEY`` references.
- Preserves production safety invariants (``APP_ENV=production``,
  ``DEV_ALLOW_MEMBERSHIP_HEADER=0``, ``MOCK_AI=0``,
  ``CADENSY_E2E_FAKE_RUNTIME=0``, ``CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED=1``).
- Explicitly configures the in-process conversation-retention scheduler
  (``DISABLE_SCHEDULER=0``, ``CADENSY_CONVERSATION_PURGE_ENABLED=1``,
  ``CONVERSATION_PURGE_INTERVAL_SECONDS=3600``).
- Preserves DeepSeek provider config, approved-account SSM/Secrets Manager
  secret references, networking, IAM roles, CPU/memory, awslogs, and health
  check.
- Remains strictly separate from the one-off migration-runner task definition
  (which uses ``prepare_ecs_task_definition.py``).
"""

from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import re
from pathlib import Path
from typing import Any


_RELEASE_HELPER_PATH = Path(__file__).with_name("prepare_ecs_task_definition.py")
_SPEC = importlib.util.spec_from_file_location("cd01_release_helper_v040", _RELEASE_HELPER_PATH)
assert _SPEC and _SPEC.loader
_release_helper = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_release_helper)

ContractError = _release_helper.ContractError

_SSM_PARAMETER_ARN_RE = re.compile(
    r"^arn:aws:ssm:us-east-1:448678332746:parameter/[A-Za-z0-9_./+=,@-]+$"
)
_SECRETS_MANAGER_ARN_RE = re.compile(
    r"^arn:aws:secretsmanager:us-east-1:448678332746:secret:[A-Za-z0-9/_+=.@-]+$"
)
_OLLAMA_NAMESPACE_RE = re.compile(r"^OLLAMA(?:_|$)", re.IGNORECASE)
_AI_PROVIDER_SELECTOR_RE = re.compile(r"(?:^|_)AI_PROVIDER$", re.IGNORECASE)
_RETIRED_PREFIXES = (
    "CADENSY_B2C_",
    "CADENSY_B2D_",
    "CADENSY_B2E_",
    "CADENSY_B3_",
)
_RETIRED_EXACT_NAMES = frozenset(
    {
        "CHAT_AGENT_RUNTIME",
        "CADENSY_DURABLE_CONVERSATION_PRODUCTION_ACTIVATION_ENABLED",
        "CADENSY_B2C_HMAC_KEY",
    }
)
_REQUIRED_V040_ENV = {
    "APP_ENV": "production",
    "DEV_ALLOW_MEMBERSHIP_HEADER": "0",
    "MOCK_AI": "0",
    "CADENSY_E2E_FAKE_RUNTIME": "0",
    "CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED": "1",
    "DISABLE_SCHEDULER": "0",
    "CADENSY_CONVERSATION_PURGE_ENABLED": "1",
    "DEEPSEEK_BASE_URL": "https://api.deepseek.com",
    "DEEPSEEK_MODEL": "deepseek-flash",
    "DEEPSEEK_THINKING": "disabled",
}
_DEFAULT_PURGE_INTERVAL_SECONDS = "3600"
_ALLOWED_DEEPSEEK_ENV_NAMES = frozenset(
    {"DEEPSEEK_BASE_URL", "DEEPSEEK_MODEL", "DEEPSEEK_THINKING"}
)
_REQUIRED_SECRET_NAMES = (
    "DATABASE_URL",
    "DEEPSEEK_API_KEY",
    "CONVERSATION_SUBMISSION_HMAC_KEY",
)
_OTHER_PROVIDER_PREFIXES = tuple(
    f"{prefix}_"
    for prefix in _release_helper.AI_PROVIDER_CREDENTIAL_PREFIXES
    if prefix != "DEEPSEEK"
)


def _fail(message: str) -> None:
    raise ContractError(message)


def _is_retired_var(name: str) -> bool:
    return name in _RETIRED_EXACT_NAMES or name.startswith(_RETIRED_PREFIXES)


def _is_retired_provider(name: str) -> bool:
    return bool(_OLLAMA_NAMESPACE_RE.match(name)) or bool(_AI_PROVIDER_SELECTOR_RE.search(name))


def _validate_secret_arn(name: str, value_from: object) -> None:
    if not isinstance(value_from, str) or not (
        _SSM_PARAMETER_ARN_RE.fullmatch(value_from)
        or _SECRETS_MANAGER_ARN_RE.fullmatch(value_from)
    ):
        _fail(
            f"Secret {name!r} must use an approved-account, approved-region SSM parameter "
            "or Secrets Manager ARN."
        )


def _task_definition(payload: dict[str, Any]) -> dict[str, Any]:
    td = payload.get("taskDefinition", payload)
    if not isinstance(td, dict):
        _fail("Task-definition input must be a JSON object.")
    return td


def _validate_structural_fargate_contract(td: dict[str, Any], container: dict[str, Any]) -> None:
    """Validate ECS Fargate structural invariants without CD-01's obsolete DISABLE_SCHEDULER=1 check."""
    if td.get("networkMode") != "awsvpc":
        _fail("Production Fargate task definition must use awsvpc networking.")
    if "FARGATE" not in td.get("requiresCompatibilities", []):
        _fail("Production task definition is not Fargate-compatible.")
    if not td.get("executionRoleArn"):
        _fail("The ECS execution role must be preserved.")
    if not td.get("taskRoleArn"):
        _fail("The ECS task role must be preserved.")
    if not td.get("cpu") or not td.get("memory"):
        _fail("Task CPU and memory must be present.")
    if container.get("logConfiguration", {}).get("logDriver") != "awslogs":
        _fail("The backend container must retain its awslogs configuration.")


def validate_v040_backend_task_definition(payload: dict[str, Any]) -> None:
    """Validate that a backend task definition satisfies the V040 production contract."""
    td = _task_definition(payload)
    container = _release_helper._application_container(td)
    _validate_structural_fargate_contract(td, container)

    image = container.get("image")
    if not isinstance(image, str) or not _release_helper.APPROVED_IMAGE_RE.fullmatch(image):
        _fail("Task definition must use the approved backend ECR repository pinned by sha256 digest.")

    _, env = _release_helper._environment_map(container)
    secret_names = _release_helper._secret_names(container)
    collisions = sorted(set(env).intersection(secret_names))
    if collisions:
        _fail("Variables configured as both environment and secrets are forbidden: " + ", ".join(collisions))

    for name in env:
        if _is_retired_var(name):
            _fail(f"Retired V035/legacy configuration {name!r} must not remain in V040 production.")
        if _is_retired_provider(name):
            _fail(f"Retired provider configuration {name!r} is forbidden.")
        upper = name.upper()
        if upper.startswith(_OTHER_PROVIDER_PREFIXES):
            _fail(f"Non-DeepSeek provider configuration {name!r} is forbidden.")
        if upper.startswith("DEEPSEEK_") and name not in _ALLOWED_DEEPSEEK_ENV_NAMES:
            _fail(f"Unexpected DeepSeek environment setting {name!r} is forbidden.")
        if _release_helper._is_provider_credential(name):
            _fail("Provider credentials must be ECS secret references, never plaintext environment variables.")
        if _release_helper._is_unclassified_api_key(name):
            _fail(f"Unclassified API-key environment variable {name!r} is forbidden.")

    for name, expected in _REQUIRED_V040_ENV.items():
        if env.get(name) != expected:
            _fail(f"V040 production profile requires {name}={expected}.")

    interval = env.get("CONVERSATION_PURGE_INTERVAL_SECONDS", "")
    if not interval.isdigit() or not (60 <= int(interval) <= 86400):
        _fail("V040 production profile requires CONVERSATION_PURGE_INTERVAL_SECONDS between 60 and 86400.")

    for name in secret_names:
        if _is_retired_var(name):
            _fail(f"Retired secret reference {name!r} must not remain in V040 production.")
        if _is_retired_provider(name):
            _fail(f"Retired provider secret reference {name!r} is forbidden.")
        if _release_helper._is_provider_credential(name) and name != "DEEPSEEK_API_KEY":
            _fail(f"Non-DeepSeek provider credential {name!r} is forbidden.")
        if _release_helper._is_unclassified_api_key(name):
            _fail(f"Unclassified API-key secret {name!r} is forbidden.")

    secrets_by_name = {
        entry["name"]: entry.get("valueFrom")
        for entry in container.get("secrets", [])
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
    }
    for required_secret in _REQUIRED_SECRET_NAMES:
        if secret_names.count(required_secret) != 1:
            _fail(f"V040 production profile requires exactly one {required_secret} secret reference.")
        _validate_secret_arn(required_secret, secrets_by_name.get(required_secret))


def prepare_v040_backend_task_definition(
    payload: dict[str, Any],
    *,
    image: str,
) -> dict[str, Any]:
    """Clone live backend task definition into the clean V040 production profile."""
    if not _release_helper.APPROVED_IMAGE_RE.fullmatch(image):
        _fail("Image must be the approved backend ECR repository pinned by sha256 digest.")

    td = _task_definition(payload)
    container = _release_helper._application_container(td)
    _validate_structural_fargate_contract(td, container)

    prepared = {
        field: copy.deepcopy(td[field])
        for field in _release_helper.REGISTRABLE_FIELDS
        if field in td
    }
    target = _release_helper._application_container(prepared)
    target["image"] = image

    # Strip retired env vars and enforce V040 required runtime + retention settings.
    order, env = _release_helper._environment_map(target)
    cleaned_order = [name for name in order if not _is_retired_var(name)]
    cleaned_env = {name: val for name, val in env.items() if not _is_retired_var(name)}

    for name, value in _REQUIRED_V040_ENV.items():
        cleaned_env[name] = value
        if name not in cleaned_order:
            cleaned_order.append(name)

    if "CONVERSATION_PURGE_INTERVAL_SECONDS" not in cleaned_env:
        cleaned_env["CONVERSATION_PURGE_INTERVAL_SECONDS"] = _DEFAULT_PURGE_INTERVAL_SECONDS
        cleaned_order.append("CONVERSATION_PURGE_INTERVAL_SECONDS")

    target["environment"] = [
        {"name": name, "value": cleaned_env[name]} for name in cleaned_order
    ]

    # Strip retired secret references (e.g. CADENSY_B2C_HMAC_KEY) while preserving required secrets.
    if isinstance(target.get("secrets"), list):
        target["secrets"] = [
            entry
            for entry in target["secrets"]
            if not (isinstance(entry, dict) and isinstance(entry.get("name"), str) and _is_retired_var(entry["name"]))
        ]

    if container.get("healthCheck") and target.get("healthCheck") != container.get("healthCheck"):
        _fail("The backend container must retain its existing health check.")

    validate_v040_backend_task_definition(prepared)
    return prepared


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--image")
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args()

    try:
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        if args.validate_only:
            validate_v040_backend_task_definition(payload)
            return
        if not args.output or not args.image:
            _fail("--output and --image are required unless --validate-only is specified.")
        prepared = prepare_v040_backend_task_definition(payload, image=args.image)
        args.output.write_text(
            json.dumps(prepared, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    except (OSError, json.JSONDecodeError, ContractError) as exc:
        raise SystemExit(f"V040 backend task-definition contract failed: {exc}") from exc


if __name__ == "__main__":
    main()
