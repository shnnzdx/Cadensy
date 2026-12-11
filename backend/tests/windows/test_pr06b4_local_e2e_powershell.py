"""Windows-native regression for the disposable browser-runtime driver."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

from sqlalchemy.engine import make_url


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
RUNNER = REPOSITORY_ROOT / "backend" / "scripts" / "run_pr06b4_local_e2e.ps1"


def _extract_here_string(source: str, variable_name: str) -> str:
    pattern = rf"\${re.escape(variable_name)}\s*=\s*@'\r?\n(.*?)\r?\n'@"
    match = re.search(pattern, source, flags=re.DOTALL)
    assert match is not None, f"Could not extract ${variable_name} from {RUNNER}"
    return match.group(1) + "\n"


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
    assert "$buildDatabaseUrl | & $python -" in source
    assert "$createDatabase | & $python -" in source
    assert "$dropDatabase | & $python -" in source


def test_database_url_and_admin_helpers_encode_special_chars_and_share_connection_config(tmp_path: Path):
    source = RUNNER.read_text(encoding="utf-8")
    build_url_program = _extract_here_string(source, "buildDatabaseUrl")
    create_db_program = _extract_here_string(source, "createDatabase")
    drop_db_program = _extract_here_string(source, "dropDatabase")

    synthetic_user = "syn+user@local"
    synthetic_password = "syn}((p@ss:/?#%+&123"
    synthetic_host = "127.0.0.1"
    synthetic_port = "55432"
    synthetic_db = "cadensy_pr06b4_e2e_synthetic01_test"

    base_env = {
        **os.environ,
        "CADENSY_E2E_DB_USER": synthetic_user,
        "PGPASSWORD": synthetic_password,
        "CADENSY_E2E_DB_HOST": synthetic_host,
        "CADENSY_E2E_DB_PORT": synthetic_port,
        "CADENSY_E2E_DATABASE_NAME": synthetic_db,
    }

    built = subprocess.run(
        [sys.executable, "-"],
        input=build_url_program,
        check=False,
        capture_output=True,
        text=True,
        env=base_env,
    )
    assert built.returncode == 0, built.stderr
    parsed = make_url(built.stdout)
    assert parsed.drivername == "postgresql+psycopg"
    assert parsed.username == synthetic_user
    assert parsed.password == synthetic_password
    assert parsed.host == synthetic_host
    assert parsed.port == int(synthetic_port)
    assert parsed.database == synthetic_db
    # Ensure special characters were actually percent-encoded in the rendered URL.
    assert synthetic_password not in built.stdout

    # Verify createDatabase and dropDatabase connect with the identical host/port/user/password
    # and refuse to overwrite an existing database.
    fake_pkg = tmp_path / "psycopg"
    fake_pkg.mkdir()
    records_file = tmp_path / "records.jsonl"
    (fake_pkg / "sql.py").write_text(
        "class Identifier:\n"
        "    def __init__(self, name): self.name = name\n"
        "class SQL:\n"
        "    def __init__(self, text): self.text = text\n"
        "    def format(self, ident): return self.text.format(ident.name)\n",
        encoding="utf-8",
    )
    (fake_pkg / "__init__.py").write_text(
        "import json, os\n"
        "from . import sql\n"
        "class _Cursor:\n"
        "    def __init__(self, row): self._row = row\n"
        "    def fetchone(self): return self._row\n"
        "class _Conn:\n"
        "    def __init__(self, kwargs):\n"
        "        self.kwargs = kwargs\n"
        "        self.statements = []\n"
        "    def __enter__(self): return self\n"
        "    def __exit__(self, *exc):\n"
        "        with open(os.environ['FAKE_PSYCOPG_LOG'], 'a', encoding='utf-8') as f:\n"
        "            f.write(json.dumps({'kwargs': self.kwargs, 'statements': self.statements}) + '\\n')\n"
        "    def execute(self, stmt, params=None):\n"
        "        self.statements.append(str(stmt))\n"
        "        if 'SELECT 1 FROM pg_database' in str(stmt):\n"
        "            return _Cursor((1,) if os.environ.get('FAKE_DB_EXISTS') == '1' else None)\n"
        "        return _Cursor(None)\n"
        "def connect(**kwargs): return _Conn(kwargs)\n",
        encoding="utf-8",
    )

    fake_env = {
        **base_env,
        "PYTHONPATH": str(tmp_path),
        "FAKE_PSYCOPG_LOG": str(records_file),
    }

    # 1. Existing database must be refused without executing CREATE DATABASE.
    existing = subprocess.run(
        [sys.executable, "-"],
        input=create_db_program,
        check=False,
        capture_output=True,
        text=True,
        env={**fake_env, "FAKE_DB_EXISTS": "1"},
    )
    assert existing.returncode != 0
    assert "Disposable database already exists; refusing to overwrite it." in existing.stderr
    assert synthetic_password not in existing.stdout
    assert synthetic_password not in existing.stderr

    # 2. Fresh create + drop must use identical connection parameters and never print secrets.
    records_file.unlink(missing_ok=True)
    created = subprocess.run(
        [sys.executable, "-"],
        input=create_db_program,
        check=False,
        capture_output=True,
        text=True,
        env={**fake_env, "FAKE_DB_EXISTS": "0"},
    )
    assert created.returncode == 0, created.stderr
    assert synthetic_password not in created.stdout
    assert synthetic_password not in created.stderr

    dropped = subprocess.run(
        [sys.executable, "-"],
        input=drop_db_program,
        check=False,
        capture_output=True,
        text=True,
        env=fake_env,
    )
    assert dropped.returncode == 0, dropped.stderr
    assert synthetic_password not in dropped.stdout
    assert synthetic_password not in dropped.stderr

    records = [json.loads(line) for line in records_file.read_text(encoding="utf-8").splitlines()]
    assert len(records) == 2
    expected_conn = {
        "host": synthetic_host,
        "port": int(synthetic_port),
        "user": synthetic_user,
        "password": synthetic_password,
        "dbname": "postgres",
        "autocommit": True,
        "connect_timeout": 5,
    }
    assert records[0]["kwargs"] == expected_conn
    assert records[1]["kwargs"] == expected_conn
    assert any(f"CREATE DATABASE {synthetic_db}" in s for s in records[0]["statements"])
    assert any(f"DROP DATABASE {synthetic_db} WITH (FORCE)" in s for s in records[1]["statements"])


def test_runner_refuses_non_local_host_from_parameter_or_pghost_without_leaking_secrets():
    synthetic_password = "syn}((p@ss:/?#%+&123"
    cases = [
        ("param", f"& '{RUNNER}' -DatabaseHost '10.0.0.1'", "Refusing database setup: host must be local"),
        ("pghost", f"$env:PGHOST = 'prod-rds.example.com'; & '{RUNNER}'", "Refusing database setup: host must be local"),
        ("pghostaddr", f"$env:PGHOSTADDR = '203.0.113.10'; & '{RUNNER}'", "Refusing database setup: PGHOSTADDR must be empty or a local loopback address"),
        ("pgservice", f"$env:PGSERVICE = 'prod-rds'; & '{RUNNER}'", "Refusing database setup: PGSERVICE and PGSERVICEFILE are not allowed"),
        ("pgservicefile", f"$env:PGSERVICEFILE = 'C:\\fake\\pg_service.conf'; & '{RUNNER}'", "Refusing database setup: PGSERVICE and PGSERVICEFILE are not allowed"),
    ]
    for label, ps_script, expected_error in cases:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
            check=False,
            capture_output=True,
            text=True,
            env={**os.environ, "PGPASSWORD": synthetic_password},
        )
        assert completed.returncode != 0, f"{label} should have been refused"
        combined = completed.stdout + completed.stderr
        assert expected_error in combined, f"{label}: {combined}"
        assert synthetic_password not in combined
        assert "postgresql+psycopg://" not in combined


def test_runner_preserves_and_restores_pgpassword_and_redacts_logs_on_failure():
    synthetic_password = "syn}((p@ss:/?#%+&123"
    sentinel_command = f"""
$env:PGPASSWORD = '{synthetic_password}'
$env:PGPORT = '59999'
$failed = $false
try {{
  & '{RUNNER}' -ProductWideAcceptance
}} catch {{
  $failed = $true
  Write-Output ("ERR:" + $_.Exception.Message)
}}
Write-Output ("FAILED:" + $failed)
Write-Output ("RESTORED_MATCH:" + ($env:PGPASSWORD -eq '{synthetic_password}'))
Write-Output ("TEMP_HOST_CLEARED:" + ($null -eq $env:CADENSY_E2E_DB_HOST))
Write-Output ("TEMP_URL_CLEARED:" + ($null -eq $env:DATABASE_URL))
"""
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", sentinel_command],
        check=False,
        capture_output=True,
        text=True,
        env={k: v for k, v in os.environ.items() if k not in {"PGPASSWORD", "PGPORT", "DATABASE_URL", "CADENSY_E2E_DB_HOST"}},
    )
    combined = completed.stdout + completed.stderr
    assert "FAILED:True" in completed.stdout, combined
    assert "ERR:Local PostgreSQL is not reachable at 127.0.0.1:59999" in completed.stdout, combined
    assert "RESTORED_MATCH:True" in completed.stdout, combined
    assert "TEMP_HOST_CLEARED:True" in completed.stdout, combined
    assert "TEMP_URL_CLEARED:True" in completed.stdout, combined
    assert synthetic_password not in combined
    assert "postgresql+psycopg://" not in combined
