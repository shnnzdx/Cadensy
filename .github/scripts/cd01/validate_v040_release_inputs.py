"""Fail-closed validation for V040 daily release inputs, CI provenance, RDS backup, and ECS rollout.

All workflow_dispatch values are read from environment variables or JSON files
and checked against strict allowlists. Rejected raw input values are never
echoed back to logs.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import os
import re
from pathlib import Path
from typing import Any


SHA_RE = re.compile(r"^[0-9a-f]{40}$")
RUN_ID_RE = re.compile(r"^[1-9][0-9]{0,19}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
# RDS manual snapshot identifiers / attestation references (no shell metacharacters).
EVIDENCE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
SNAPSHOT_ID_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9-]{0,254}$")

CONFIRMATION_VALUE = "RELEASE_CADENSY_V040"
DISPOSAL_CONFIRMATION_VALUE = "ALLOW_V035_DATA_DISPOSAL"
APPROVED_DB_INSTANCE_ID = "tripsync-postgres-pr06b-prod-20261020-01"
MAX_INPUT_LENGTH = 300

REQUIRED_BACKEND_CI_JOBS = frozenset(
    {
        "Backend — Full Regression",
        "Backend — Production Pydantic Image Proof",
        "Backend — Migration Runner Image Proof",
    }
)
REQUIRED_FRONTEND_CI_JOBS = frozenset({"Frontend — Regression and Builds"})


class ReleaseValidationError(ValueError):
    """A release input, CI provenance record, backup, or ECS rollout failed validation."""


def _fail(message: str) -> None:
    raise ReleaseValidationError(message)


def _require_pattern(pattern: re.Pattern[str], value: str, label: str) -> str:
    if not isinstance(value, str) or len(value) > MAX_INPUT_LENGTH or not value.isascii():
        _fail(f"{label} has an invalid format.")
    if not pattern.fullmatch(value):
        _fail(f"{label} has an invalid format.")
    return value


def validate_release_inputs(env: dict[str, str]) -> dict[str, Any]:
    """Validate all release-daily-v040 workflow_dispatch inputs from env."""
    confirmation = env.get("CONFIRMATION", "")
    if confirmation != CONFIRMATION_VALUE:
        _fail("confirmation does not match the required V040 release phrase.")

    source_sha = _require_pattern(SHA_RE, env.get("SOURCE_SHA", ""), "source_sha")
    ci_run_id = _require_pattern(RUN_ID_RE, env.get("CI_RUN_ID", ""), "ci_run_id")

    component = env.get("COMPONENT", "")
    if component not in {"backend", "frontend", "full"}:
        _fail("component must be one of backend, frontend, or full.")

    schema_mode = env.get("SCHEMA_MODE", "")
    if schema_mode not in {"none", "auto", "v035_disposal"}:
        _fail("schema_mode must be one of none, auto, or v035_disposal.")

    backend_digest = env.get("BACKEND_DIGEST", "")
    migration_digest = env.get("MIGRATION_DIGEST", "")
    frontend_digest = env.get("FRONTEND_DIGEST", "")
    backup_ref = env.get("BACKUP_REF", "")
    window_ref = env.get("WINDOW_REF", "")
    disposal_confirmation = env.get("DISPOSAL_CONFIRMATION", "")

    if component == "frontend":
        if schema_mode != "none":
            _fail("frontend-only releases must use schema_mode=none.")
        _require_pattern(DIGEST_RE, frontend_digest, "frontend_digest")
        if disposal_confirmation:
            _fail("disposal_confirmation is forbidden for frontend-only releases.")
        return {
            "source_sha": source_sha,
            "ci_run_id": ci_run_id,
            "component": component,
            "schema_mode": schema_mode,
            "is_destructive_transition": False,
        }

    # Backend or Full release
    if schema_mode == "none":
        _fail("backend and full releases must use schema_mode=auto or v035_disposal.")
    _require_pattern(DIGEST_RE, backend_digest, "backend_runtime_digest")
    _require_pattern(DIGEST_RE, migration_digest, "backend_migration_digest")
    if component == "full":
        _require_pattern(DIGEST_RE, frontend_digest, "frontend_digest")

    if schema_mode == "v035_disposal":
        if component != "full":
            _fail(
                "v035_disposal is a breaking cross-schema/API transition and requires component=full."
            )
        if disposal_confirmation != DISPOSAL_CONFIRMATION_VALUE:
            _fail("v035_disposal requires disposal_confirmation=ALLOW_V035_DATA_DISPOSAL.")
        _require_pattern(SNAPSHOT_ID_RE, backup_ref, "backup_restore_evidence_ref")
        _require_pattern(EVIDENCE_REF_RE, window_ref, "maintenance_window_ref")
        is_destructive = True
    else:
        # Same-schema backend/full release does not require unnecessary backup or maintenance refs.
        if disposal_confirmation:
            _fail("disposal_confirmation is only permitted when schema_mode=v035_disposal.")
        if backup_ref:
            _require_pattern(EVIDENCE_REF_RE, backup_ref, "backup_restore_evidence_ref")
        if window_ref:
            _require_pattern(EVIDENCE_REF_RE, window_ref, "maintenance_window_ref")
        is_destructive = False

    return {
        "source_sha": source_sha,
        "ci_run_id": ci_run_id,
        "component": component,
        "schema_mode": schema_mode,
        "is_destructive_transition": is_destructive,
    }


def validate_ci_provenance(
    run_payload: dict[str, Any],
    jobs_payload: dict[str, Any],
    *,
    source_sha: str,
    component: str,
) -> None:
    """Verify CI run metadata AND prove required application jobs succeeded (not skipped)."""
    _require_pattern(SHA_RE, source_sha, "source_sha")
    if component not in {"backend", "frontend", "full"}:
        _fail("component must be backend, frontend, or full.")

    if run_payload.get("name") != "CI Regression Gates":
        _fail("CI run must belong to workflow 'CI Regression Gates'.")
    if run_payload.get("conclusion") != "success":
        _fail("CI run conclusion must be success.")
    if run_payload.get("event") != "push":
        _fail("CI run must come from a push event on main.")
    if run_payload.get("head_branch") != "main":
        _fail("CI run head_branch must be main.")
    if run_payload.get("head_sha") != source_sha:
        _fail("CI run head_sha does not match source_sha.")

    jobs = jobs_payload.get("jobs")
    if not isinstance(jobs, list) or not jobs:
        _fail("CI run jobs payload is missing or empty.")

    job_conclusions: dict[str, str] = {}
    for job in jobs:
        if isinstance(job, dict) and isinstance(job.get("name"), str):
            job_conclusions[job["name"]] = str(job.get("conclusion") or "")

    required: set[str] = set()
    if component in {"backend", "full"}:
        required.update(REQUIRED_BACKEND_CI_JOBS)
    if component in {"frontend", "full"}:
        required.update(REQUIRED_FRONTEND_CI_JOBS)

    sharded_backend_ok = all(
        job_conclusions.get(f"Backend — Full Regression ({i})") == "success"
        for i in (1, 2, 3, 4)
    )
    missing_or_unsuccessful = sorted(
        name
        for name in required
        if not (
            job_conclusions.get(name) == "success"
            or (name == "Backend — Full Regression" and sharded_backend_ok)
        )
    )
    if missing_or_unsuccessful:
        _fail(
            "CI run did not execute and pass all required application checks "
            "(docs-only or skipped runs are rejected): "
            + ", ".join(missing_or_unsuccessful)
        )


def validate_rds_backup_readiness(
    db_instances_payload: dict[str, Any],
    db_snapshots_payload: dict[str, Any],
    *,
    expected_db_instance_id: str = APPROVED_DB_INSTANCE_ID,
    expected_snapshot_id: str,
    max_snapshot_age_hours: int = 72,
    now_utc: datetime | None = None,
) -> None:
    """Verify the exact active RDS instance and a recent available manual snapshot for it."""
    _require_pattern(SNAPSHOT_ID_RE, expected_snapshot_id, "backup_restore_evidence_ref")
    instances = db_instances_payload.get("DBInstances")
    if not isinstance(instances, list) or len(instances) != 1:
        _fail("Expected exactly one matching active RDS instance.")
    instance = instances[0]
    if instance.get("DBInstanceIdentifier") != expected_db_instance_id:
        _fail("Active RDS instance identifier does not match the approved production database.")
    if instance.get("DBInstanceStatus") != "available":
        _fail("Active RDS instance must be available before a destructive schema transition.")

    snapshots = db_snapshots_payload.get("DBSnapshots")
    if not isinstance(snapshots, list) or len(snapshots) != 1:
        _fail("Required RDS recovery snapshot was not found.")
    snapshot = snapshots[0]
    if snapshot.get("DBSnapshotIdentifier") != expected_snapshot_id:
        _fail("RDS snapshot identifier does not match backup_restore_evidence_ref.")
    if snapshot.get("DBInstanceIdentifier") != expected_db_instance_id:
        _fail("RDS snapshot does not belong to the approved active production database.")
    if snapshot.get("SnapshotType") != "manual":
        _fail("RDS recovery snapshot must have SnapshotType 'manual'.")
    if snapshot.get("Status") != "available":
        _fail("RDS recovery snapshot must have status 'available'.")

    created_raw = snapshot.get("SnapshotCreateTime")
    if not isinstance(created_raw, str) or not created_raw.strip():
        _fail("RDS recovery snapshot is missing SnapshotCreateTime.")
    try:
        created_at = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ReleaseValidationError("RDS recovery snapshot has an invalid SnapshotCreateTime.") from exc
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    reference_now = now_utc or datetime.now(timezone.utc)
    if reference_now - created_at > timedelta(hours=max_snapshot_age_hours):
        _fail(
            f"RDS recovery snapshot is older than the allowed {max_snapshot_age_hours}-hour recovery window."
        )


def validate_same_schema_v040_compatibility(live_backend_td_payload: dict[str, Any]) -> None:
    """Prove the live backend task definition is already V040-compatible before same-schema rollout/rollback."""
    helper_path = Path(__file__).with_name("prepare_v040_backend_task_definition.py")
    spec = importlib.util.spec_from_file_location("v040_td_compat_check", helper_path)
    assert spec and spec.loader
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    try:
        helper.validate_v040_backend_task_definition(live_backend_td_payload)
    except Exception as exc:
        raise ReleaseValidationError(
            "Live backend task definition is not V040-compatible (component-only release or "
            f"same-schema rollback is forbidden before the coordinated V035->V040 cutover): {exc}"
        ) from exc


def validate_ecs_candidate_deployment(
    service_payload: dict[str, Any],
    *,
    expected_task_definition_arn: str,
    minimum_running_count: int = 1,
) -> None:
    """Prove the live PRIMARY ECS deployment is the requested candidate, not a rollback."""
    services = service_payload.get("services")
    if not isinstance(services, list) or len(services) != 1:
        _fail("Expected exactly one ECS service description.")
    service = services[0]
    if service.get("status") != "ACTIVE":
        _fail("ECS service is not ACTIVE.")
    if service.get("taskDefinition") != expected_task_definition_arn:
        _fail("ECS service active taskDefinition does not match the requested candidate ARN.")
    desired = int(service.get("desiredCount") or 0)
    running = int(service.get("runningCount") or 0)
    if desired < minimum_running_count or running < desired:
        _fail("ECS service runningCount has not reached desiredCount.")

    deployments = service.get("deployments")
    if not isinstance(deployments, list) or not deployments:
        _fail("ECS service has no deployment records.")
    primaries = [d for d in deployments if isinstance(d, dict) and d.get("status") == "PRIMARY"]
    if len(primaries) != 1:
        _fail("Expected exactly one PRIMARY ECS deployment.")
    primary = primaries[0]
    if primary.get("taskDefinition") != expected_task_definition_arn:
        _fail("PRIMARY ECS deployment does not match the requested candidate ARN (possible rollback).")
    if primary.get("rolloutState") != "COMPLETED":
        _fail(
            f"PRIMARY ECS deployment rolloutState is {primary.get('rolloutState')!r}, not 'COMPLETED'."
        )
    if int(primary.get("runningCount") or 0) < desired:
        _fail("PRIMARY ECS deployment runningCount is below desiredCount.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        required=True,
        choices=(
            "release-inputs",
            "ci-provenance",
            "rds-backup",
            "ecs-deployment",
            "same-schema-compatibility",
        ),
    )
    parser.add_argument("--run-json", type=Path)
    parser.add_argument("--jobs-json", type=Path)
    parser.add_argument("--source-sha")
    parser.add_argument("--component")
    parser.add_argument("--db-instances-json", type=Path)
    parser.add_argument("--db-snapshots-json", type=Path)
    parser.add_argument("--expected-db-instance-id", default=APPROVED_DB_INSTANCE_ID)
    parser.add_argument("--expected-snapshot-id")
    parser.add_argument("--max-snapshot-age-hours", type=int, default=72)
    parser.add_argument("--service-json", type=Path)
    parser.add_argument("--task-def-json", type=Path)
    parser.add_argument("--expected-task-definition-arn")
    parser.add_argument("--github-output", type=Path)
    args = parser.parse_args()

    try:
        if args.mode == "release-inputs":
            result = validate_release_inputs(dict(os.environ))
            if args.github_output:
                with args.github_output.open("a", encoding="utf-8") as handle:
                    handle.write(f"source_sha={result['source_sha']}\n")
                    handle.write(f"component={result['component']}\n")
                    handle.write(f"schema_mode={result['schema_mode']}\n")
                    handle.write(
                        "is_destructive_transition="
                        + ("true" if result["is_destructive_transition"] else "false")
                        + "\n"
                    )
        elif args.mode == "ci-provenance":
            if not args.run_json or not args.jobs_json or not args.source_sha or not args.component:
                _fail("ci-provenance requires --run-json, --jobs-json, --source-sha, and --component.")
            validate_ci_provenance(
                json.loads(args.run_json.read_text(encoding="utf-8")),
                json.loads(args.jobs_json.read_text(encoding="utf-8")),
                source_sha=args.source_sha,
                component=args.component,
            )
        elif args.mode == "rds-backup":
            if not args.db_instances_json or not args.db_snapshots_json or not args.expected_snapshot_id:
                _fail("rds-backup requires --db-instances-json, --db-snapshots-json, and --expected-snapshot-id.")
            validate_rds_backup_readiness(
                json.loads(args.db_instances_json.read_text(encoding="utf-8")),
                json.loads(args.db_snapshots_json.read_text(encoding="utf-8")),
                expected_db_instance_id=args.expected_db_instance_id,
                expected_snapshot_id=args.expected_snapshot_id,
                max_snapshot_age_hours=args.max_snapshot_age_hours,
            )
        elif args.mode == "ecs-deployment":
            if not args.service_json or not args.expected_task_definition_arn:
                _fail("ecs-deployment requires --service-json and --expected-task-definition-arn.")
            validate_ecs_candidate_deployment(
                json.loads(args.service_json.read_text(encoding="utf-8")),
                expected_task_definition_arn=args.expected_task_definition_arn,
            )
        elif args.mode == "same-schema-compatibility":
            if not args.task_def_json:
                _fail("same-schema-compatibility requires --task-def-json.")
            validate_same_schema_v040_compatibility(
                json.loads(args.task_def_json.read_text(encoding="utf-8"))
            )
    except (OSError, json.JSONDecodeError, ReleaseValidationError) as exc:
        raise SystemExit(f"V040 release validation failed: {exc}") from exc


if __name__ == "__main__":
    main()
