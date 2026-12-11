"""Windows-native regression for the disposable browser-runtime driver."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
RUNNER = REPOSITORY_ROOT / "backend" / "scripts" / "run_pr06b4_local_e2e.ps1"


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
        env={**os.environ, "PR06B4_TEST_PYTHON": sys.executable},
    )

    assert completed.returncode == 0, completed.stderr
    assert json.loads(completed.stdout) == {"statement": "SELECT 1 FROM pg_database WHERE datname = %s"}
    assert "& $python -c $createDatabase" not in source
    assert "& $python -c $dropDatabase" not in source
    assert "$createDatabase | & $python -" in source
    assert "$dropDatabase | & $python -" in source
