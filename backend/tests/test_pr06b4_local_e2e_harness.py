"""Offline safety contracts for the disposable Chromium acceptance harness."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
RUNNER = REPOSITORY_ROOT / "backend" / "scripts" / "run_pr06b4_local_e2e.ps1"
FIXTURE = REPOSITORY_ROOT / "backend" / "scripts" / "pr06b4_e2e_fixture.py"
BROWSER = REPOSITORY_ROOT / "frontend" / "tests" / "pr06b4-local-browser-e2e.mjs"


def test_browser_runner_never_overwrites_an_existing_database_and_cleans_only_its_own():
    source = RUNNER.read_text(encoding="utf-8")

    assert "DROP DATABASE IF EXISTS" not in source
    assert "SELECT 1 FROM pg_database WHERE datname = %s" in source
    assert "Disposable database already exists" in source
    assert "$databaseCreated = $true" in source
    assert "if ($databaseCreated)" in source


def test_browser_runner_uses_per_run_temporary_fixture_and_control_files():
    source = RUNNER.read_text(encoding="utf-8")

    assert "[System.IO.Path]::GetTempPath()" in source
    assert "[guid]::NewGuid()" in source
    assert "Remove-Item -LiteralPath $runRoot -Recurse -Force" in source
    assert "$previousEnvironment = @{}" in source
    assert "$previousEnvironment.ContainsKey($name)" in source
    assert "$cleanupFailures" in source
    assert "Disposable database cleanup failed." in source


@pytest.mark.skipif(sys.platform != "win32", reason="The browser runtime driver is PowerShell-specific.")
def test_database_helper_program_reaches_python_through_standard_input_without_losing_sql_quotes():
    source = RUNNER.read_text(encoding="utf-8")
    program = """import json
statement = 'SELECT 1 FROM pg_database WHERE datname = %s'
print(json.dumps({'statement': statement}))
"""
    command = """$program = @'
{program}'@
$program | & $env:PR06B4_TEST_PYTHON -
exit $LASTEXITCODE
""".format(program=program)
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-Command", command],
        check=False,
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "PR06B4_TEST_PYTHON": sys.executable},
    )

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == {"statement": "SELECT 1 FROM pg_database WHERE datname = %s"}
    assert "& $python -c $createDatabase" not in source
    assert "& $python -c $dropDatabase" not in source
    assert "$createDatabase | & $python -" in source
    assert "$dropDatabase | & $python -" in source


def test_fixture_seed_stdout_is_credential_free():
    source = FIXTURE.read_text(encoding="utf-8")

    assert "print(json.dumps(payload))" not in source
    assert 'print(json.dumps({"seeded": True' in source
    assert ".order_by(PlanItem.day_index, PlanItem.start_hour, PlanItem.id)" in source


def test_runtime_driver_supplies_and_restores_a_synthetic_invite_keyring():
    source = RUNNER.read_text(encoding="utf-8")

    assert "'CADENSY_INVITE_HMAC_KEY'" in source
    assert '$env:CADENSY_INVITE_HMAC_KEY = ' in source
    assert 'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA' in source


def test_browser_acceptance_uses_direct_candidate_and_checks_current_then_stale_resolution():
    source = BROWSER.read_text(encoding="utf-8")

    assert "redactEvidenceRoute" in source
    assert "[redacted-invite-token]" in source
    assert "[E2E-DIRECT-CANDIDATE]" in source
    assert "currentResolutionBody.ready, true" in source
    assert "submissionsAfterRelogin, submissionsBeforeRecovery" in source
    assert "ownerFresh = await login" in source
    assert "J08-CURRENT" in source
    assert "J08-STALE" in source
    assert 'async function reloadWorkspace(session)' in source
    assert "await session.page.reload({ waitUntil: 'domcontentloaded' });" in source
    assert "page.reload({ waitUntil: 'networkidle' })" not in source
