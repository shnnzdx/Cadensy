"""Fail closed on Gate M workflow_dispatch inputs before any AWS call.

The workflow passes values only through ``env:`` and quoted shell variables.
This checker is the allowlist those variables must satisfy. It never prints
the rejected value: workflow_dispatch text is untrusted and may itself be a
log-injection payload.
"""

from __future__ import annotations

import argparse
import re
import sys


SHA_RE = re.compile(r"^[0-9a-f]{40}$")
DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
REVISION_RE = re.compile(r"^[0-9a-f]{12}$")
MODE_RE = re.compile(r"^(?:initial|recovery)$")
# Named operator. ASCII letters, digits, and a short interior punctuation set.
# Quotes, shell metacharacters, and non-ASCII homoglyphs are rejected.
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,78}[A-Za-z0-9])?$")
# Evidence and maintenance references are attestation ids or URLs, not shell.
EVIDENCE_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,199}$")
TASK_ARN_RE = re.compile(
    r"^arn:aws:ecs:us-east-1:448678332746:task/tripsync-cluster/[0-9a-f]{32}$"
)
IMAGE_RE = re.compile(
    r"^448678332746\.dkr\.ecr\.us-east-1\.amazonaws\.com/"
    r"tripsync-backend@sha256:[0-9a-f]{64}$"
)
CONFIRMATION_VALUE = "EXECUTE_PR06B_SCHEMA_MIGRATION"
VERIFIED_STATUS = "verified-pr06b-head"
INITIAL_START = "c2a4b6d8e0f1"
RECOVERY_STARTS = frozenset(
    {
        "9db6f1a1041b",
        "7a6c8e1d5f04",
        "b7d3a1e9c642",
        "c8e1d4a90b27",
        "c0a1e8d4b5f2",
        "c0b2f9e5a6d3",
    }
)
APPROVED_STARTS = frozenset({INITIAL_START, *RECOVERY_STARTS})
# Longer than every accepted field (evidence refs cap at 200). Reject first
# so an overlong payload cannot reach a looser pattern.
MAX_INPUT_LENGTH = 300


class ContractError(ValueError):
    """A Gate M dispatch value is missing or outside its allowlist."""


def _fail(label: str) -> None:
    raise ContractError(f"{label} has an invalid format.")


def _require(pattern: re.Pattern[str], value: str, label: str) -> None:
    if not isinstance(value, str) or len(value) > MAX_INPUT_LENGTH or not value.isascii():
        _fail(label)
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        _fail(label)
    if pattern.fullmatch(value) is None:
        _fail(label)


def _require_start_for_mode(migration_mode: str, expected_start: str) -> None:
    _require(MODE_RE, migration_mode, "Migration mode")
    _require(REVISION_RE, expected_start, "Expected start revision")
    if migration_mode == "initial":
        approved = expected_start == INITIAL_START
    else:
        approved = expected_start in RECOVERY_STARTS
    if not approved:
        raise ContractError(
            "Expected start revision is not approved for this migration mode."
        )


def validate_gate_m_dispatch_inputs(
    *,
    source_sha: str | None = None,
    migration_digest: str | None = None,
    migration_mode: str | None = None,
    expected_start: str | None = None,
    migration_owner: str | None = None,
    backup_restore_evidence_ref: str | None = None,
    maintenance_window_ref: str | None = None,
    confirmation: str | None = None,
    migration_task: str | None = None,
    migration_status: str | None = None,
    migration_image: str | None = None,
) -> None:
    """Validate whichever Gate M fields the caller supplies.

    ``None`` means the caller is not checking that field. A supplied string,
    including the empty string, is fail-closed against that field's allowlist.
    """

    if source_sha is not None:
        _require(SHA_RE, source_sha, "Source SHA")
    if migration_digest is not None:
        _require(DIGEST_RE, migration_digest, "Migration runner digest")
    if migration_mode is not None and expected_start is not None:
        _require_start_for_mode(migration_mode, expected_start)
    else:
        if migration_mode is not None:
            _require(MODE_RE, migration_mode, "Migration mode")
        if expected_start is not None:
            _require(REVISION_RE, expected_start, "Expected start revision")
            if expected_start not in APPROVED_STARTS:
                raise ContractError(
                    "Expected start revision is not approved for this migration mode."
                )
    if migration_owner is not None:
        _require(OWNER_RE, migration_owner, "Migration owner")
    if backup_restore_evidence_ref is not None:
        _require(EVIDENCE_REF_RE, backup_restore_evidence_ref, "Backup/restore evidence reference")
    if maintenance_window_ref is not None:
        _require(EVIDENCE_REF_RE, maintenance_window_ref, "Maintenance window reference")
    if confirmation is not None:
        _require(
            re.compile(r"^[A-Z0-9_]{1,80}$"),
            confirmation,
            "Confirmation",
        )
        if confirmation != CONFIRMATION_VALUE:
            _fail("Confirmation")
    if migration_task is not None:
        _require(TASK_ARN_RE, migration_task, "Migration task ARN")
    if migration_status is not None:
        _require(
            re.compile(r"^[a-z0-9-]{1,80}$"),
            migration_status,
            "Migration status",
        )
        if migration_status != VERIFIED_STATUS:
            _fail("Migration status")
    if migration_image is not None:
        _require(IMAGE_RE, migration_image, "Migration image")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-sha")
    parser.add_argument("--migration-digest")
    parser.add_argument("--migration-mode")
    parser.add_argument("--expected-start")
    parser.add_argument("--migration-owner")
    parser.add_argument("--backup-restore-evidence-ref")
    parser.add_argument("--maintenance-window-ref")
    parser.add_argument("--confirmation")
    parser.add_argument("--migration-task")
    parser.add_argument("--migration-status")
    parser.add_argument("--migration-image")
    args = parser.parse_args(argv)
    try:
        validate_gate_m_dispatch_inputs(
            source_sha=args.source_sha,
            migration_digest=args.migration_digest,
            migration_mode=args.migration_mode,
            expected_start=args.expected_start,
            migration_owner=args.migration_owner,
            backup_restore_evidence_ref=args.backup_restore_evidence_ref,
            maintenance_window_ref=args.maintenance_window_ref,
            confirmation=args.confirmation,
            migration_task=args.migration_task,
            migration_status=args.migration_status,
            migration_image=args.migration_image,
        )
    except ContractError as exc:
        raise SystemExit(f"Gate M dispatch input rejected: {exc}") from exc


if __name__ == "__main__":
    main(sys.argv[1:])
