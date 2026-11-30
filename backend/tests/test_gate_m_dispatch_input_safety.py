"""Gate M dispatch inputs must not be interpolated into run: scripts.

The workflow_dispatch strings are untrusted. These tests parse the Gate M
workflow and exercise the allowlist used before any AWS call. They do not
contact GitHub or AWS.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW_PATH = REPOSITORY_ROOT / ".github" / "workflows" / "cd01-pr06b-schema-migration.yml"
VALIDATOR_PATH = REPOSITORY_ROOT / "scripts" / "cd01" / "validate_gate_m_dispatch_inputs.py"

spec = importlib.util.spec_from_file_location("validate_gate_m_dispatch_inputs", VALIDATOR_PATH)
assert spec and spec.loader
validator = importlib.util.module_from_spec(spec)
spec.loader.exec_module(validator)

FREE_TEXT_ENV = {
    "migration_owner": "OWNER",
    "backup_restore_evidence_ref": "BACKUP_EVIDENCE",
    "maintenance_window_ref": "WINDOW_EVIDENCE",
}
FREE_TEXT_LABELS = {
    "migration_owner": "Migration owner has an invalid format.",
    "backup_restore_evidence_ref": "Backup/restore evidence reference has an invalid format.",
    "maintenance_window_ref": "Maintenance window reference has an invalid format.",
}
# Shell, quote, newline, homoglyph, and length attacks. None of these strings
# are substrings of the validator's generic error text.
INJECTION_PAYLOADS = [
    "$(id)",
    "`id`",
    "; rm -rf /",
    "ok\n; rm -rf /",
    "ok\r\n; rm -rf /",
    'ok"; rm -rf /',
    "ok'; rm -rf /",
    "${IFS}",
    "${IFS}rm",
    "Ada${IFS}Lovelace",
    "Аdmin",  # Cyrillic A
    "operаtor",  # Cyrillic a
    "operator\u200b",
    "ｏperator",  # fullwidth o
    "operator\u202e",
    "operator\x00name",
    "operator\tname",
    "",
    "A" * 10000,
    "O'Brien",
    'Ada "Lovelace"',
]
LEGIT_FREE_TEXT = {
    "migration_owner": ["Ada Lovelace", "ada.lovelace", "ops-lead_1", "A", "A" * 80],
    "backup_restore_evidence_ref": [
        "https://github.com/shnnzdx/Cadensy/actions/runs/45046230145",
        "CHG-2026-1130",
        "backup.rehearsal/2026-11-22",
        "A" * 200,
    ],
    "maintenance_window_ref": [
        "https://github.com/shnnzdx/Cadensy/issues/65",
        "WINDOW-2026-1130",
        "ops/maintenance/window-42",
        "B" * 200,
    ],
}
SOURCE_SHA = "b" * 40
MIGRATION_DIGEST = "sha256:" + "a" * 64
MIGRATION_IMAGE = (
    "448678332746.dkr.ecr.us-east-1.amazonaws.com/tripsync-backend@" + MIGRATION_DIGEST
)
TASK_ARN = (
    "arn:aws:ecs:us-east-1:448678332746:task/tripsync-cluster/"
    + "3995fcb60ca3417e87dd87fa891cf65a"
)
CONFIRMATION = "EXECUTE_PR06B_SCHEMA_MIGRATION"


def _workflow() -> dict:
    return yaml.load(WORKFLOW_PATH.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)


def _run_steps(workflow: dict):
    for job_name, job in workflow["jobs"].items():
        for step in job.get("steps", []):
            if "run" in step:
                yield job_name, step


def _legit(**overrides) -> dict:
    values = {
        "source_sha": SOURCE_SHA,
        "migration_digest": MIGRATION_DIGEST,
        "migration_mode": "initial",
        "expected_start": validator.INITIAL_START,
        "migration_owner": "Ada Lovelace",
        "backup_restore_evidence_ref": "https://github.com/shnnzdx/Cadensy/actions/runs/45046230145",
        "maintenance_window_ref": "CHG-2026-1130",
        "confirmation": CONFIRMATION,
        "migration_task": TASK_ARN,
        "migration_status": validator.VERIFIED_STATUS,
        "migration_image": MIGRATION_IMAGE,
    }
    values.update(overrides)
    return values


def test_run_scripts_contain_no_untrusted_expressions():
    """No inputs, github.event, head ref, or any other ${{ }} inside run:."""

    workflow = _workflow()
    offenders: list[str] = []
    for job_name, step in _run_steps(workflow):
        script = step["run"]
        if "${{" in script:
            offenders.append(f"{job_name} / {step.get('name')}: {script}")
    assert offenders == []


def test_free_text_inputs_are_mapped_through_env_and_quoted():
    workflow = _workflow()
    for input_name, env_name in FREE_TEXT_ENV.items():
        expression = "${{ inputs." + input_name + " }}"
        mapped: list[str] = []
        for _job_name, step in _run_steps(workflow):
            env = step.get("env") or {}
            if expression not in env.values():
                continue
            assert env[env_name] == expression
            assert expression not in step["run"]
            assert '"${' + env_name + '}"' in step["run"]
            mapped.append(step["name"])
        assert mapped == [
            "Fail closed unless Main has required reviewers and evidence references are present",
            "Validate immutable Gate M inputs",
            "Write Gate M evidence summary",
        ]


def _run_invokes_checkout_code(script: str) -> bool:
    """True when a run script starts an interpreter on a checked-out path."""

    for line in script.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith(("python ", "python3 ", "bash ", "sh ", "source ", ". ")):
            return True
    return False


def test_migrate_ancestry_check_precedes_checkout_code():
    """source_sha scripts run only after main ancestry, and still before AWS."""

    workflow = _workflow()
    for job in workflow["jobs"].values():
        for step in job.get("steps", []):
            if str(step.get("uses", "")).startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] == "false"
    steps = workflow["jobs"]["migrate"]["steps"]
    ancestry_index = next(
        index
        for index, step in enumerate(steps)
        if "git merge-base --is-ancestor" in step.get("run", "")
    )
    for step in steps[:ancestry_index]:
        assert not _run_invokes_checkout_code(step.get("run", ""))
    ancestry_script = steps[ancestry_index]["run"]
    before_ancestry, _after = ancestry_script.split("git merge-base --is-ancestor", 1)
    assert not _run_invokes_checkout_code(before_ancestry)
    assert ancestry_script.index("git merge-base --is-ancestor") < ancestry_script.index(
        "validate_gate_m_dispatch_inputs.py"
    )
    aws_index = next(
        index
        for index, step in enumerate(steps)
        if "configure-aws-credentials" in step.get("uses", "")
    )
    validator_index = next(
        index
        for index, step in enumerate(steps)
        if "validate_gate_m_dispatch_inputs.py" in step.get("run", "")
    )
    assert ancestry_index < aws_index
    assert validator_index < aws_index


def test_validation_runs_before_aws_and_before_the_environment_api():
    workflow = _workflow()
    approval_steps = workflow["jobs"]["assert-migration-approval"]["steps"]
    approval = approval_steps[1]
    assert approval["run"].index("validate_gate_m_dispatch_inputs.py") < approval["run"].index("curl ")
    migrate_steps = workflow["jobs"]["migrate"]["steps"]
    validate = next(step for step in migrate_steps if step.get("id") == "inputs")
    aws = next(
        step for step in migrate_steps if "configure-aws-credentials" in step.get("uses", "")
    )
    assert migrate_steps.index(validate) < migrate_steps.index(aws)
    assert "validate_gate_m_dispatch_inputs.py" in validate["run"]
    migrate = next(step for step in migrate_steps if step.get("id") == "migrate")
    assert '--expected-start "$EXPECTED_START"' in migrate["run"]
    assert "steps.inputs.outputs.expected_start" not in migrate["run"]
    assert 'name: "EXPECTED_START", value: $expected_start' in migrate["run"]
    for _job_name, step in _run_steps(workflow):
        assert "eval " not in step["run"]


@pytest.mark.parametrize("field", list(FREE_TEXT_ENV))
@pytest.mark.parametrize("payload", INJECTION_PAYLOADS)
def test_free_text_injection_payloads_are_rejected(field, payload):
    with pytest.raises(validator.ContractError, match="invalid format") as raised:
        validator.validate_gate_m_dispatch_inputs(**{field: payload})
    assert str(raised.value) == FREE_TEXT_LABELS[field]
    if payload:
        assert payload not in str(raised.value)


@pytest.mark.parametrize("field", list(FREE_TEXT_ENV))
@pytest.mark.parametrize(
    "payload",
    [payload for payload in INJECTION_PAYLOADS if "\x00" not in payload],
)
def test_cli_rejects_injection_without_echoing_the_payload(field, payload):
    flag = "--" + field.replace("_", "-")
    completed = subprocess.run(
        [sys.executable, str(VALIDATOR_PATH), flag, payload],
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode != 0
    assert completed.stdout == ""
    assert "invalid format" in completed.stderr
    if payload:
        assert payload not in completed.stderr
        assert payload not in completed.stdout


@pytest.mark.parametrize(
    ("field", "value"),
    [
        (field, value)
        for field, values in LEGIT_FREE_TEXT.items()
        for value in values
    ],
)
def test_legitimate_free_text_is_accepted(field, value):
    validator.validate_gate_m_dispatch_inputs(**{field: value})
    validator.validate_gate_m_dispatch_inputs(**_legit(**{field: value}))


def test_boundary_lengths_and_structured_identifiers():
    validator.validate_gate_m_dispatch_inputs(**_legit())
    with pytest.raises(validator.ContractError, match="Migration owner"):
        validator.validate_gate_m_dispatch_inputs(migration_owner="A" * 81)
    with pytest.raises(validator.ContractError, match="Backup/restore evidence reference"):
        validator.validate_gate_m_dispatch_inputs(backup_restore_evidence_ref="A" * 201)
    with pytest.raises(validator.ContractError, match="Maintenance window reference"):
        validator.validate_gate_m_dispatch_inputs(maintenance_window_ref=" https://example.com/window")
    with pytest.raises(validator.ContractError, match="Source SHA"):
        validator.validate_gate_m_dispatch_inputs(source_sha=SOURCE_SHA.upper())
    with pytest.raises(validator.ContractError, match="Source SHA"):
        validator.validate_gate_m_dispatch_inputs(source_sha=SOURCE_SHA + "$(id)")
    with pytest.raises(validator.ContractError, match="Migration runner digest"):
        validator.validate_gate_m_dispatch_inputs(migration_digest="sha256:" + "A" * 64)
    with pytest.raises(validator.ContractError, match="Migration runner digest"):
        validator.validate_gate_m_dispatch_inputs(migration_digest=MIGRATION_DIGEST + "\n")
    with pytest.raises(validator.ContractError, match="Migration image"):
        validator.validate_gate_m_dispatch_inputs(migration_image=MIGRATION_IMAGE + "; rm -rf /")
    with pytest.raises(validator.ContractError, match="Migration task ARN"):
        validator.validate_gate_m_dispatch_inputs(migration_task=TASK_ARN + "`id`")
    with pytest.raises(validator.ContractError, match="Migration status"):
        validator.validate_gate_m_dispatch_inputs(migration_status=validator.VERIFIED_STATUS + "$(id)")
    with pytest.raises(validator.ContractError, match="Confirmation"):
        validator.validate_gate_m_dispatch_inputs(confirmation=CONFIRMATION + "\n")
    validator.validate_gate_m_dispatch_inputs(
        source_sha=SOURCE_SHA,
        migration_digest=MIGRATION_DIGEST,
        migration_image=MIGRATION_IMAGE,
        migration_task=TASK_ARN,
        migration_status=validator.VERIFIED_STATUS,
        confirmation=CONFIRMATION,
    )


@pytest.mark.parametrize("start", sorted(validator.RECOVERY_STARTS))
def test_recovery_starts_are_accepted_and_initial_pairing_is_exact(start):
    validator.validate_gate_m_dispatch_inputs(migration_mode="recovery", expected_start=start)
    with pytest.raises(validator.ContractError, match="not approved"):
        validator.validate_gate_m_dispatch_inputs(migration_mode="initial", expected_start=start)


def test_initial_start_is_rejected_for_recovery_and_unknown_revisions_fail():
    validator.validate_gate_m_dispatch_inputs(
        migration_mode="initial",
        expected_start=validator.INITIAL_START,
    )
    with pytest.raises(validator.ContractError, match="not approved"):
        validator.validate_gate_m_dispatch_inputs(
            migration_mode="recovery",
            expected_start=validator.INITIAL_START,
        )
    with pytest.raises(validator.ContractError, match="invalid format"):
        validator.validate_gate_m_dispatch_inputs(
            migration_mode="initial",
            expected_start=validator.INITIAL_START + "; rm -rf /",
        )
    with pytest.raises(validator.ContractError, match="not approved"):
        validator.validate_gate_m_dispatch_inputs(
            migration_mode="recovery",
            expected_start="a" * 12,
        )
    with pytest.raises(validator.ContractError, match="invalid format"):
        validator.validate_gate_m_dispatch_inputs(migration_mode="initial; rm -rf /")


def test_cli_accepts_a_legitimate_dispatch_set():
    arguments = [
        sys.executable,
        str(VALIDATOR_PATH),
        "--source-sha",
        SOURCE_SHA,
        "--migration-digest",
        MIGRATION_DIGEST,
        "--migration-mode",
        "recovery",
        "--expected-start",
        "c8e1d4a90b27",
        "--migration-owner",
        "Ada Lovelace",
        "--backup-restore-evidence-ref",
        "https://github.com/shnnzdx/Cadensy/actions/runs/45046230145",
        "--maintenance-window-ref",
        "CHG-2026-1130",
        "--confirmation",
        CONFIRMATION,
        "--migration-task",
        TASK_ARN,
        "--migration-status",
        validator.VERIFIED_STATUS,
        "--migration-image",
        MIGRATION_IMAGE,
    ]
    completed = subprocess.run(arguments, text=True, capture_output=True, check=False)
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout == ""
