"""Phase C contracts for the V2 release tooling target."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
BACKEND_ROOT = REPOSITORY_ROOT / "backend"
V2_HEAD = "d31f07b4c82a"
A2_HEAD = "a2c1e7d9f204"
OPTION_C_HEAD = "c0b2f9e5a6d3"


def _workflow(name: str) -> dict:
    return yaml.load(
        (REPOSITORY_ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )


def _load_checker():
    path = REPOSITORY_ROOT / ".github" / "scripts" / "cd01" / "validate_bound_gate_m_evidence.py"
    spec = importlib.util.spec_from_file_location("phase_c_gate_m_evidence", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_v040_release_contract_pins_artifacts_and_daily_schema_decision_to_v040_head():
    artifact = _workflow("artifact-backend-images.yml")
    release = _workflow("release-daily-v040.yml")

    assert artifact["jobs"]["build-and-push"]["env"]["BUILD_ALEMBIC_HEAD"] == "pe0220261218"
    assert release["env"]["CURRENT_ALEMBIC_HEAD"] == V2_HEAD
    assert release["on"]["workflow_dispatch"]["inputs"]["component"]["options"] == ["backend", "frontend", "full"]
    assert release["on"]["workflow_dispatch"]["inputs"]["schema_mode"]["options"] == ["none", "auto", "v035_disposal"]


def test_v2_schema_verifier_requires_a2_and_realtime_catalog():
    source = (BACKEND_ROOT / "scripts" / "cd01" / "verify_pr06b_schema.py").read_text(encoding="utf-8")

    for required in (
        V2_HEAD,
        A2_HEAD,
        "item_approval",
        "plan_item_change_request",
        "trip_plan_change_seen",
        "content_version",
        "consensus_protected_at",
        "cadensy_notify_trip_change",
        "cadensy_realtime_item_approval",
    ):
        assert required in source


def test_gate_m_evidence_accepts_the_complete_option_c_to_v2_chain():
    checker = _load_checker()
    expected = (
        (OPTION_C_HEAD, A2_HEAD),
        (A2_HEAD, "d4e5f6a7b8c9"),
    )

    assert checker.APPROVED_UPGRADE_CHAINS[OPTION_C_HEAD] == expected
