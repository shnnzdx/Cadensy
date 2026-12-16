"""Behavior-oriented contract tests for V040-C delivery, rollback, ECR, CI, and task-def safety."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path
from typing import Any

import pytest
import yaml


REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO_ROOT / ".github" / "workflows"
CD01_SCRIPTS = REPO_ROOT / ".github" / "scripts" / "cd01"
BACKEND_CD01_SCRIPTS = REPO_ROOT / "backend" / "scripts" / "cd01"


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_inputs_mod = _load_module(CD01_SCRIPTS / "validate_v040_release_inputs.py", "v040_release_inputs")
_ecr_mod = _load_module(CD01_SCRIPTS / "validate_v040_ecr_protection.py", "v040_ecr_protection")
_td_mod = _load_module(
    CD01_SCRIPTS / "prepare_v040_backend_task_definition.py",
    "v040_backend_td",
)
_schema_mod = _load_module(BACKEND_CD01_SCRIPTS / "release_v040_schema.py", "v040_release_schema")

SHA = "a" * 40
DIGEST_1 = "sha256:" + ("1" * 64)
DIGEST_2 = "sha256:" + ("2" * 64)
DIGEST_3 = "sha256:" + ("3" * 64)
DIGEST_LIVE = "sha256:" + ("9" * 64)
BACKEND_IMAGE = f"448678332746.dkr.ecr.us-east-1.amazonaws.com/tripsync-backend@{DIGEST_1}"
CANDIDATE_TD_ARN = "arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-backend:42"
PREVIOUS_TD_ARN = "arn:aws:ecs:us-east-1:448678332746:task-definition/tripsync-backend:41"


def _base_env(**overrides: str) -> dict[str, str]:
    env = {
        "CONFIRMATION": "RELEASE_CADENSY_V040",
        "SOURCE_SHA": SHA,
        "CI_RUN_ID": "48673859779",
        "COMPONENT": "backend",
        "SCHEMA_MODE": "auto",
        "BACKEND_DIGEST": DIGEST_1,
        "MIGRATION_DIGEST": DIGEST_2,
        "FRONTEND_DIGEST": "",
        "BACKUP_REF": "",
        "WINDOW_REF": "",
        "DISPOSAL_CONFIRMATION": "",
    }
    env.update(overrides)
    return env


def _live_v035_task_def() -> dict[str, Any]:
    return {
        "taskDefinition": {
            "taskDefinitionArn": PREVIOUS_TD_ARN,
            "family": "tripsync-backend",
            "taskRoleArn": "arn:aws:iam::448678332746:role/tripsync-backend-task",
            "executionRoleArn": "arn:aws:iam::448678332746:role/ecsTaskExecutionRole",
            "networkMode": "awsvpc",
            "requiresCompatibilities": ["FARGATE"],
            "cpu": "512",
            "memory": "1024",
            "containerDefinitions": [
                {
                    "name": "tripsync-backend",
                    "image": f"448678332746.dkr.ecr.us-east-1.amazonaws.com/tripsync-backend@{DIGEST_LIVE}",
                    "logConfiguration": {"logDriver": "awslogs"},
                    "healthCheck": {"command": ["CMD-SHELL", "curl -f http://localhost:8000/api/health || exit 1"]},
                    "environment": [
                        {"name": "APP_ENV", "value": "production"},
                        {"name": "DISABLE_SCHEDULER", "value": "1"},
                        {"name": "DEV_ALLOW_MEMBERSHIP_HEADER", "value": "0"},
                        {"name": "MOCK_AI", "value": "0"},
                        {"name": "CADENSY_E2E_FAKE_RUNTIME", "value": "0"},
                        {"name": "CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED", "value": "1"},
                        {"name": "CADENSY_DURABLE_CONVERSATION_PRODUCTION_ACTIVATION_ENABLED", "value": "1"},
                        {"name": "CHAT_AGENT_RUNTIME", "value": "pydantic"},
                        {"name": "CADENSY_B2C_PROTECTED_MANUAL_ITEM_WRITES", "value": "0"},
                        {"name": "CADENSY_B2D_PROTECTED_GENERATOR_WRITES", "value": "0"},
                        {"name": "CADENSY_B2E_PROTECTED_MEMBERSHIP_WRITES", "value": "0"},
                        {"name": "CADENSY_B3_PROTECTED_PREVIEW_APPLY", "value": "0"},
                        {"name": "DEEPSEEK_BASE_URL", "value": "https://api.deepseek.com"},
                        {"name": "DEEPSEEK_MODEL", "value": "deepseek-flash"},
                        {"name": "DEEPSEEK_THINKING", "value": "disabled"},
                    ],
                    "secrets": [
                        {
                            "name": "DATABASE_URL",
                            "valueFrom": "arn:aws:ssm:us-east-1:448678332746:parameter/tripsync/prod/DATABASE_URL",
                        },
                        {
                            "name": "DEEPSEEK_API_KEY",
                            "valueFrom": "arn:aws:ssm:us-east-1:448678332746:parameter/tripsync/prod/DEEPSEEK_API_KEY",
                        },
                        {
                            "name": "CONVERSATION_SUBMISSION_HMAC_KEY",
                            "valueFrom": "arn:aws:ssm:us-east-1:448678332746:parameter/tripsync/prod/CONVERSATION_SUBMISSION_HMAC_KEY",
                        },
                        {
                            "name": "CADENSY_B2C_HMAC_KEY",
                            "valueFrom": "arn:aws:ssm:us-east-1:448678332746:parameter/tripsync/prod/CADENSY_B2C_HMAC_KEY",
                        },
                    ],
                }
            ],
        }
    }


# ---------------------------------------------------------------------------
# P0: Preflight, Negative Paths, Shell Interpolation & CI Provenance
# ---------------------------------------------------------------------------

def test_same_schema_backend_release_needs_no_unnecessary_backup_or_window():
    result = _inputs_mod.validate_release_inputs(_base_env())
    assert result["component"] == "backend"
    assert result["schema_mode"] == "auto"
    assert result["is_destructive_transition"] is False


def test_destructive_v035_disposal_requires_coordinated_full_release_and_evidence():
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="requires component=full"):
        _inputs_mod.validate_release_inputs(
            _base_env(
                COMPONENT="backend",
                SCHEMA_MODE="v035_disposal",
                DISPOSAL_CONFIRMATION="ALLOW_V035_DATA_DISPOSAL",
                BACKUP_REF="cadensy-prod-pre-v040-20261210",
                WINDOW_REF="MW-20261210-01",
            )
        )

    with pytest.raises(_inputs_mod.ReleaseValidationError, match="disposal_confirmation"):
        _inputs_mod.validate_release_inputs(
            _base_env(
                COMPONENT="full",
                SCHEMA_MODE="v035_disposal",
                FRONTEND_DIGEST=DIGEST_3,
                BACKUP_REF="cadensy-prod-pre-v040-20261210",
                WINDOW_REF="MW-20261210-01",
            )
        )

    with pytest.raises(_inputs_mod.ReleaseValidationError, match="backup_restore_evidence_ref"):
        _inputs_mod.validate_release_inputs(
            _base_env(
                COMPONENT="full",
                SCHEMA_MODE="v035_disposal",
                FRONTEND_DIGEST=DIGEST_3,
                DISPOSAL_CONFIRMATION="ALLOW_V035_DATA_DISPOSAL",
                BACKUP_REF="$(rm -rf /)",
                WINDOW_REF="MW-20261210-01",
            )
        )

    ok = _inputs_mod.validate_release_inputs(
        _base_env(
            COMPONENT="full",
            SCHEMA_MODE="v035_disposal",
            FRONTEND_DIGEST=DIGEST_3,
            DISPOSAL_CONFIRMATION="ALLOW_V035_DATA_DISPOSAL",
            BACKUP_REF="cadensy-prod-pre-v040-20261210",
            WINDOW_REF="MW-20261210-01",
        )
    )
    assert ok["is_destructive_transition"] is True


@pytest.mark.parametrize(
    "overrides",
    [
        {"CONFIRMATION": "WRONG"},
        {"SOURCE_SHA": "not-a-sha"},
        {"CI_RUN_ID": "abc"},
        {"BACKEND_DIGEST": "latest"},
        {"COMPONENT": "frontend", "SCHEMA_MODE": "auto", "FRONTEND_DIGEST": DIGEST_3},
        {"COMPONENT": "frontend", "SCHEMA_MODE": "none", "FRONTEND_DIGEST": "bad"},
        {"COMPONENT": "backend", "SCHEMA_MODE": "none"},
        {"COMPONENT": "backend", "SCHEMA_MODE": "auto", "DISPOSAL_CONFIRMATION": "ALLOW_V035_DATA_DISPOSAL"},
    ],
)
def test_invalid_release_inputs_fail_closed(overrides: dict[str, str]):
    with pytest.raises(_inputs_mod.ReleaseValidationError):
        _inputs_mod.validate_release_inputs(_base_env(**overrides))


def test_ci_provenance_rejects_docs_only_skipped_application_checks():
    run_payload = {
        "name": "CI Regression Gates",
        "conclusion": "success",
        "event": "push",
        "head_branch": "main",
        "head_sha": SHA,
    }
    docs_only_jobs = {
        "jobs": [
            {"name": "CI — Classify Documentation or Code Change", "conclusion": "success"},
            {"name": "Documentation — Relative Link Check", "conclusion": "success"},
            {"name": "Backend — Full Regression", "conclusion": "skipped"},
            {"name": "Backend — Production Pydantic Image Proof", "conclusion": "skipped"},
            {"name": "Backend — Migration Runner Image Proof", "conclusion": "skipped"},
            {"name": "Frontend — Regression and Builds", "conclusion": "skipped"},
        ]
    }
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="docs-only or skipped"):
        _inputs_mod.validate_ci_provenance(
            run_payload, docs_only_jobs, source_sha=SHA, component="backend"
        )
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="docs-only or skipped"):
        _inputs_mod.validate_ci_provenance(
            run_payload, docs_only_jobs, source_sha=SHA, component="frontend"
        )

    full_success_jobs = {
        "jobs": [
            {"name": "Backend — Full Regression", "conclusion": "success"},
            {"name": "Backend — Production Pydantic Image Proof", "conclusion": "success"},
            {"name": "Backend — Migration Runner Image Proof", "conclusion": "success"},
            {"name": "Frontend — Regression and Builds", "conclusion": "success"},
        ]
    }
    _inputs_mod.validate_ci_provenance(
        run_payload, full_success_jobs, source_sha=SHA, component="full"
    )


# ---------------------------------------------------------------------------
# P0: Cross-Schema Rollback Safety, ECS Deployment Proof, RDS Backup & Locking
# ---------------------------------------------------------------------------

def test_ecs_deployment_validator_rejects_silent_circuit_breaker_rollback():
    # Automatic rollback restored PREVIOUS_TD_ARN even though services-stable succeeded!
    rolled_back = {
        "services": [
            {
                "status": "ACTIVE",
                "taskDefinition": PREVIOUS_TD_ARN,
                "desiredCount": 1,
                "runningCount": 1,
                "deployments": [
                    {
                        "status": "PRIMARY",
                        "taskDefinition": PREVIOUS_TD_ARN,
                        "rolloutState": "COMPLETED",
                        "runningCount": 1,
                    }
                ],
            }
        ]
    }
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="does not match"):
        _inputs_mod.validate_ecs_candidate_deployment(
            rolled_back, expected_task_definition_arn=CANDIDATE_TD_ARN
        )

    healthy_candidate = {
        "services": [
            {
                "status": "ACTIVE",
                "taskDefinition": CANDIDATE_TD_ARN,
                "desiredCount": 1,
                "runningCount": 1,
                "deployments": [
                    {
                        "status": "PRIMARY",
                        "taskDefinition": CANDIDATE_TD_ARN,
                        "rolloutState": "COMPLETED",
                        "runningCount": 1,
                    }
                ],
            }
        ]
    }
    _inputs_mod.validate_ecs_candidate_deployment(
        healthy_candidate, expected_task_definition_arn=CANDIDATE_TD_ARN
    )


def test_rds_backup_readiness_requires_exact_active_db_and_available_snapshot():
    from datetime import datetime, timezone

    now = datetime(2026, 12, 11, 2, 0, tzinfo=timezone.utc)
    db_ok = {
        "DBInstances": [
            {
                "DBInstanceIdentifier": "tripsync-postgres-pr06b-prod-20261020-01",
                "DBInstanceStatus": "available",
            }
        ]
    }
    snap_ok = {
        "DBSnapshots": [
            {
                "DBSnapshotIdentifier": "cadensy-prod-pre-v040-20261210",
                "DBInstanceIdentifier": "tripsync-postgres-pr06b-prod-20261020-01",
                "SnapshotType": "manual",
                "Status": "available",
                "SnapshotCreateTime": "2026-12-11T01:00:00Z",
            }
        ]
    }
    _inputs_mod.validate_rds_backup_readiness(
        db_ok,
        snap_ok,
        expected_snapshot_id="cadensy-prod-pre-v040-20261210",
        now_utc=now,
    )

    # Automated or stale snapshots are rejected.
    snap_automated = {
        "DBSnapshots": [{**snap_ok["DBSnapshots"][0], "SnapshotType": "automated"}]
    }
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="manual"):
        _inputs_mod.validate_rds_backup_readiness(
            db_ok, snap_automated, expected_snapshot_id="cadensy-prod-pre-v040-20261210", now_utc=now
        )

    snap_stale = {
        "DBSnapshots": [{**snap_ok["DBSnapshots"][0], "SnapshotCreateTime": "2026-11-01T00:00:00Z"}]
    }
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="older than"):
        _inputs_mod.validate_rds_backup_readiness(
            db_ok, snap_stale, expected_snapshot_id="cadensy-prod-pre-v040-20261210", now_utc=now
        )

    snap_wrong_db = {
        "DBSnapshots": [
            {
                **snap_ok["DBSnapshots"][0],
                "DBInstanceIdentifier": "tripsync-postgres",
            }
        ]
    }
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="does not belong"):
        _inputs_mod.validate_rds_backup_readiness(
            db_ok, snap_wrong_db, expected_snapshot_id="cadensy-prod-pre-v040-20261210", now_utc=now
        )


def test_same_schema_compatibility_blocks_v035_live_profile_and_allows_v040():
    # V035 live task def has retired CHAT_AGENT_RUNTIME / B2C gates -> must reject same-schema release/rollback.
    with pytest.raises(_inputs_mod.ReleaseValidationError, match="not V040-compatible"):
        _inputs_mod.validate_same_schema_v040_compatibility(_live_v035_task_def())

    # Prepared V040 task def passes same-schema compatibility.
    v040_td = _td_mod.prepare_v040_backend_task_definition(
        _live_v035_task_def(), image=BACKEND_IMAGE
    )
    _inputs_mod.validate_same_schema_v040_compatibility({"taskDefinition": v040_td})


def test_release_v040_schema_delegates_apply_to_advisory_locked_runner(monkeypatch):
    revisions = iter([_schema_mod.V035_HEAD, _schema_mod.CURRENT_HEAD])
    monkeypatch.setattr(_schema_mod, "current_revision", lambda _url: next(revisions))
    monkeypatch.setattr(
        _schema_mod,
        "verify_connected_database_name",
        lambda _url, *, expected_db_name=None: expected_db_name or "tripsync_prod",
    )
    calls: list[dict[str, Any]] = []

    class FakeLockedRunner:
        @staticmethod
        def run(*, expected_start: str, target: str, timeout_seconds: int) -> None:
            calls.append(
                {
                    "expected_start": expected_start,
                    "target": target,
                    "timeout_seconds": timeout_seconds,
                }
            )

    outcome = _schema_mod.run_schema_decision(
        database_url="postgresql+psycopg://u:p@approved.rds.local:5432/tripsync_prod",
        apply=True,
        destructive_opt_in=True,
        expected_db_name="tripsync_prod",
        expected_db_host="approved.rds.local",
        locked_runner=FakeLockedRunner,
    )
    assert outcome == "migrated-v035-to-cw07"
    assert calls == [
        {
            "expected_start": _schema_mod.V035_HEAD,
            "target": _schema_mod.CURRENT_HEAD,
            "timeout_seconds": 900,
        }
    ]

    with pytest.raises(_schema_mod.ReleaseSchemaError, match="hostname does not match"):
        _schema_mod.run_schema_decision(
            database_url="postgresql+psycopg://u:p@wrong.rds.local:5432/tripsync_prod",
            apply=False,
            destructive_opt_in=False,
            expected_db_name="tripsync_prod",
            expected_db_host="approved.rds.local",
        )

    with pytest.raises(_schema_mod.ReleaseSchemaError, match="not expected database"):
        _schema_mod.run_schema_decision(
            database_url="postgresql+psycopg://u:p@approved.rds.local:5432/wrong_db",
            apply=False,
            destructive_opt_in=False,
            expected_db_name="tripsync_prod",
            expected_db_host="approved.rds.local",
        )


def test_release_workflow_static_safety_invariants():
    text = (WORKFLOWS / "release-daily-v040.yml").read_text(encoding="utf-8")
    parsed = yaml.safe_load(text)
    jobs = parsed["jobs"]

    # Frontend release must never use always() and must gate on preflight == success.
    fe_if = str(jobs["frontend-release"]["if"])
    assert "always()" not in fe_if
    assert "needs.preflight.result == 'success'" in fe_if
    assert "!cancelled()" in fe_if

    # No raw ${{ inputs.* }} inside any executable run: block.
    for job_name, job in jobs.items():
        for step in job.get("steps", []):
            run_script = step.get("run") or ""
            assert not re.search(r"\$\{\{\s*inputs\.", run_script), (
                f"Job {job_name} interpolates raw inputs.* into shell run block"
            )

    # Referenced helper scripts must all exist on disk.
    for script_name in (
        "validate_v040_release_inputs.py",
        "validate_v040_ecr_protection.py",
        "prepare_ecs_task_definition.py",
        "prepare_v040_backend_task_definition.py",
        "prepare_frontend_task_definition.py",
    ):
        assert script_name in text
        assert (CD01_SCRIPTS / script_name).is_file()
    assert "prepare_frontend_release_task_definition.py" not in text

    # Cross-schema transition disables rollback, holds maintenance on both services,
    # verifies ALB target health, and NEVER falls back to an empty ECR preview.
    assert "rollback=false" in text
    assert "hold_maintenance" in text
    assert "rollback_same_schema" in text
    assert "--desired-count 0" in text
    assert "start-lifecycle-policy-preview" in text
    assert "get-lifecycle-policy-preview" in text
    assert "describe-target-health" in text
    assert 'echo \'{"previewResults":[]}\'' not in text


# ---------------------------------------------------------------------------
# P1: Consolidated CI Workflow Contract
# ---------------------------------------------------------------------------

def test_ci_workflow_removes_redundant_legacy_pydantic_split_and_uses_official_runtime():
    text = (WORKFLOWS / "build-validation.yml").read_text(encoding="utf-8")
    parsed = yaml.safe_load(text)
    jobs = parsed["jobs"]

    assert "pydantic-ai-compatibility-contracts" not in jobs
    assert "backend-full-regression" in jobs
    assert "frontend-regression" in jobs
    assert "backend-production-pydantic-image-proof" in jobs
    assert "backend-migration-runner-image-proof" in jobs
    assert "test_pydantic_ai_poc.py" not in text
    assert 'manifest["runtime"]["name"] == "pydantic_ai_runtime"' in text


# ---------------------------------------------------------------------------
# P1: Post-Change ECR Protection Under Lifecycle Cap (20)
# ---------------------------------------------------------------------------

def test_ecr_protection_validates_post_change_unique_digest_count_and_idempotency():
    # 19 existing keep-* images + 2 new candidates = 21 > 20 -> MUST FAIL CLOSED!
    existing_images = [
        {"imageDigest": f"sha256:{i:064x}", "imageTags": [f"keep-old-{i}"]}
        for i in range(1, 20)
    ]
    existing_images.append({"imageDigest": DIGEST_1, "imageTags": [SHA]})
    existing_images.append({"imageDigest": DIGEST_2, "imageTags": [f"{SHA}-migration"]})

    with pytest.raises(_ecr_mod.EcrProtectionError, match="not strictly below lifecycle cap"):
        _ecr_mod.plan_ecr_protection(
            describe_images_payload={"imageDetails": existing_images},
            candidate_tags={
                DIGEST_1: f"keep-candidate-{SHA}",
                DIGEST_2: f"keep-candidate-{SHA}-migration",
            },
            required_existing_digests={"sha256:" + ("0" * 63) + "1"},
            lifecycle_keep_limit=20,
        )

    # Lifecycle preview marking a required digest for expiration MUST fail closed.
    small_repo = {
        "imageDetails": [
            {"imageDigest": DIGEST_LIVE, "imageTags": ["keep-prod"]},
            {"imageDigest": DIGEST_1, "imageTags": [SHA, f"keep-candidate-{SHA}"]},
            {"imageDigest": DIGEST_2, "imageTags": [f"{SHA}-migration"]},
        ]
    }
    policy_payload = {
        "lifecyclePolicyText": '{"rules":[{"rulePriority":1,"selection":{"tagStatus":"tagged","tagPrefixList":["keep-"],"countType":"imageCountMoreThan","countNumber":20},"action":{"type":"expire"}}]}'
    }
    # Incomplete lifecycle preview (e.g. IN_PROGRESS or missing status) MUST fail closed.
    with pytest.raises(_ecr_mod.EcrProtectionError, match="COMPLETE"):
        _ecr_mod.plan_ecr_protection(
            describe_images_payload=small_repo,
            candidate_tags={DIGEST_1: f"keep-candidate-{SHA}"},
            required_existing_digests={DIGEST_LIVE},
            lifecycle_policy_payload=policy_payload,
            lifecycle_preview_payload={"status": "IN_PROGRESS", "previewResults": []},
            expected_repository="tripsync-backend",
        )

    # Mismatched repository in preview MUST fail closed.
    with pytest.raises(_ecr_mod.EcrProtectionError, match="repositoryName"):
        _ecr_mod.plan_ecr_protection(
            describe_images_payload=small_repo,
            candidate_tags={DIGEST_1: f"keep-candidate-{SHA}"},
            required_existing_digests={DIGEST_LIVE},
            lifecycle_policy_payload=policy_payload,
            lifecycle_preview_payload={
                "status": "COMPLETE",
                "repositoryName": "wrong-repo",
                "lifecyclePolicyText": policy_payload["lifecyclePolicyText"],
                "previewResults": [],
            },
            expected_repository="tripsync-backend",
        )

    # Completed preview marking a required digest for expiration MUST fail closed.
    with pytest.raises(_ecr_mod.EcrProtectionError, match="expiration candidates"):
        _ecr_mod.plan_ecr_protection(
            describe_images_payload=small_repo,
            candidate_tags={DIGEST_1: f"keep-candidate-{SHA}"},
            required_existing_digests={DIGEST_LIVE},
            lifecycle_policy_payload=policy_payload,
            lifecycle_preview_payload={
                "status": "COMPLETE",
                "repositoryName": "tripsync-backend",
                "lifecyclePolicyText": policy_payload["lifecyclePolicyText"],
                "previewResults": [
                    {"imageDigest": DIGEST_LIVE, "action": {"type": "expire"}}
                ],
            },
            expected_repository="tripsync-backend",
        )
    plan = _ecr_mod.plan_ecr_protection(
        describe_images_payload=small_repo,
        candidate_tags={
            DIGEST_1: f"keep-candidate-{SHA}",
            DIGEST_2: f"keep-candidate-{SHA}-migration",
        },
        required_existing_digests={DIGEST_LIVE},
    )
    assert plan["post_keep_digest_count"] == 3
    assert plan["tags_to_apply"] == [{"digest": DIGEST_2, "tag": f"keep-candidate-{SHA}-migration"}]

    # Missing referenced OCI child manifest fails closed.
    with pytest.raises(_ecr_mod.EcrProtectionError, match="child manifest"):
        _ecr_mod.plan_ecr_protection(
            describe_images_payload=small_repo,
            candidate_tags={DIGEST_1: f"keep-candidate-{SHA}"},
            required_existing_digests={DIGEST_LIVE},
            candidate_manifests={DIGEST_1: {"manifests": [{"digest": DIGEST_3}]}},
        )


# ---------------------------------------------------------------------------
# P1: V040 Production Task-Definition Profile
# ---------------------------------------------------------------------------

def test_v040_backend_task_definition_strips_retired_gates_and_enables_retention():
    prepared = _td_mod.prepare_v040_backend_task_definition(
        _live_v035_task_def(), image=BACKEND_IMAGE
    )
    container = prepared["containerDefinitions"][0]
    assert container["image"] == BACKEND_IMAGE

    env = {entry["name"]: entry["value"] for entry in container["environment"]}
    secret_names = [entry["name"] for entry in container["secrets"]]

    # Retired V035/legacy settings and secrets are removed.
    for retired in (
        "CHAT_AGENT_RUNTIME",
        "CADENSY_DURABLE_CONVERSATION_PRODUCTION_ACTIVATION_ENABLED",
        "CADENSY_B2C_PROTECTED_MANUAL_ITEM_WRITES",
        "CADENSY_B2D_PROTECTED_GENERATOR_WRITES",
        "CADENSY_B2E_PROTECTED_MEMBERSHIP_WRITES",
        "CADENSY_B3_PROTECTED_PREVIEW_APPLY",
    ):
        assert retired not in env
    assert "CADENSY_B2C_HMAC_KEY" not in secret_names

    # Required V040 runtime + retention controls are explicitly configured.
    assert env["APP_ENV"] == "production"
    assert env["DEV_ALLOW_MEMBERSHIP_HEADER"] == "0"
    assert env["MOCK_AI"] == "0"
    assert env["CADENSY_E2E_FAKE_RUNTIME"] == "0"
    assert env["CADENSY_DURABLE_CONVERSATION_RUNTIME_ENABLED"] == "1"
    assert env["DISABLE_SCHEDULER"] == "0"
    assert env["CADENSY_CONVERSATION_PURGE_ENABLED"] == "1"
    assert env["CONVERSATION_PURGE_INTERVAL_SECONDS"] == "3600"
    assert sorted(secret_names) == [
        "CONVERSATION_SUBMISSION_HMAC_KEY",
        "DATABASE_URL",
        "DEEPSEEK_API_KEY",
    ]

    # Mutating a required invariant fails validation.
    bad = _td_mod.prepare_v040_backend_task_definition(_live_v035_task_def(), image=BACKEND_IMAGE)
    bad["containerDefinitions"][0]["environment"].append({"name": "CHAT_AGENT_RUNTIME", "value": "pydantic"})
    with pytest.raises(_td_mod.ContractError, match="Retired V035/legacy"):
        _td_mod.validate_v040_backend_task_definition(bad)


def test_v040_backend_task_definition_allows_alb_only_health_check_and_preserves_existing():
    alb_only = _live_v035_task_def()
    alb_only["taskDefinition"]["containerDefinitions"][0].pop("healthCheck", None)
    prepared = _td_mod.prepare_v040_backend_task_definition(alb_only, image=BACKEND_IMAGE)
    assert "healthCheck" not in prepared["containerDefinitions"][0]

    with_hc = _live_v035_task_def()
    prepared_hc = _td_mod.prepare_v040_backend_task_definition(with_hc, image=BACKEND_IMAGE)
    assert prepared_hc["containerDefinitions"][0]["healthCheck"] == with_hc["taskDefinition"]["containerDefinitions"][0]["healthCheck"]


def test_migration_runner_dockerfile_and_ci_proof_include_release_v040_schema():
    dockerfile = (REPO_ROOT / "backend" / "Dockerfile.r5-migration-runner").read_text(encoding="utf-8")
    for script in (
        "scripts/cd01/release_v040_schema.py",
        "scripts/cd01/run_pr06b_schema_migration.py",
        "scripts/cd01/verify_pr06b_schema.py",
    ):
        assert f"COPY {script} ./{script}" in dockerfile

    ci_yaml = (REPO_ROOT / ".github" / "workflows" / "build-validation.yml").read_text(encoding="utf-8")
    assert "test -f scripts/cd01/release_v040_schema.py" in ci_yaml
    assert "python scripts/cd01/release_v040_schema.py --help" in ci_yaml


def test_release_workflow_migration_observability_and_jq_safety():
    wf = (REPO_ROOT / ".github" / "workflows" / "release-daily-v040.yml").read_text(encoding="utf-8")
    # Never index .imageDetails[0] after piping .imageDetails.
    assert ".imageDetails | length == 1 and (.imageDetails[0]" not in wf
    # Migration task observability records task ARN, TD ARN, stop/container reasons, and CloudWatch logs on failure.
    assert "Launched migration task:" in wf
    assert "stop_code=" in wf
    assert "stopped_reason=" in wf
    assert "container_reason=" in wf
    assert "aws logs get-log-events" in wf
    assert "exit 1" in wf
