"""Controlled forward-schema decision for the protected daily release entry point.

The current CW-07 head is verified read-only. Recognized V040/CW-01/CW-06 heads
can advance to that target under the advisory-lock runner. The legacy v0.3.5
head is a separate one-way data-disposal transition and still requires explicit
authorization plus ``--apply``. Every unknown or ahead catalog fails closed.
The script never stamps or downgrades.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool


V035_HEAD = "d4e5f6a7b8c9"
V040_HEAD = "e5f6a7b8c9d0"
CW01_HEAD = "aa1c0d1e0001"
CW06_HEAD = "b6c06f4e1a20"
CURRENT_HEAD = "d31f07b4c82a"
FORWARD_COMPATIBLE_STARTS = frozenset({V040_HEAD, CW01_HEAD, CW06_HEAD})
DISPOSAL_ENV = "CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL"
DEFAULT_TIMEOUT_SECONDS = 900


class ReleaseSchemaError(RuntimeError):
    """The connected catalog is not safe for the requested forward release action."""


def _load_locked_runner():
    runner_path = Path(__file__).with_name("run_pr06b_schema_migration.py")
    spec = importlib.util.spec_from_file_location("cd01_locked_migration_runner", runner_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def decide_action(current_revision: str | None, *, destructive_opt_in: bool) -> str:
    if current_revision == CURRENT_HEAD:
        return "verify-only"
    if current_revision in FORWARD_COMPATIBLE_STARTS:
        return "migrate-cw07-forward"
    if current_revision == V035_HEAD:
        if not destructive_opt_in:
            raise ReleaseSchemaError(
            f"{V035_HEAD} requires explicit {DISPOSAL_ENV}=1 for the one-way V040 migration"
            )
        return "migrate-v035-to-v040"
    raise ReleaseSchemaError(
        "unrecognized or ahead Alembic revision "
        f"{current_revision or 'none'}; refuse to stamp, downgrade, or deploy"
    )


def verify_database_identity(
    database_url: str,
    *,
    expected_db_name: str | None = None,
    expected_db_host: str | None = None,
) -> tuple[str, str]:
    """Confirm URL host/database match approved targets without exposing credentials."""
    parsed = make_url(database_url)
    url_host = (parsed.host or "").strip().lower()
    url_db = (parsed.database or "").strip()
    if not url_db:
        raise ReleaseSchemaError("DATABASE_URL does not identify a database name")
    if expected_db_host and url_host != expected_db_host.strip().lower():
        raise ReleaseSchemaError(
            "DATABASE_URL hostname does not match the approved active RDS endpoint"
        )
    if expected_db_name and url_db != expected_db_name:
        raise ReleaseSchemaError(
            f"DATABASE_URL targets {url_db!r}, not expected database {expected_db_name!r}"
        )
    return url_host, url_db


def verify_connected_database_name(database_url: str, *, expected_db_name: str | None = None) -> str:
    """Query PostgreSQL current_database() to prove the actual connected catalog."""
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            actual = connection.execute(text("SELECT current_database()")).scalar_one()
    finally:
        engine.dispose()
    if expected_db_name and actual != expected_db_name:
        raise ReleaseSchemaError(
            f"Connected database is {actual!r}, not expected database {expected_db_name!r}"
        )
    return str(actual)


def current_revision(database_url: str) -> str | None:
    engine = create_engine(database_url, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            return connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
    finally:
        engine.dispose()


def run_schema_decision(
    *,
    database_url: str,
    apply: bool,
    destructive_opt_in: bool,
    expected_db_name: str | None = None,
    expected_db_host: str | None = None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    locked_runner=None,
) -> str:
    """Execute read-only verification or advisory-locked forward migration."""
    verify_database_identity(
        database_url,
        expected_db_name=expected_db_name,
        expected_db_host=expected_db_host,
    )
    if expected_db_name:
        verify_connected_database_name(database_url, expected_db_name=expected_db_name)
    before = current_revision(database_url)
    action = decide_action(before, destructive_opt_in=destructive_opt_in)
    if action == "verify-only":
        return "verify-only"
    if not apply:
        raise ReleaseSchemaError(
            "migration required; rerun with --apply only inside an approved maintenance window"
        )
    if timeout_seconds < 1 or timeout_seconds > 1800:
        raise ReleaseSchemaError("migration timeout must be between 1 and 1800 seconds")

    runner = locked_runner or _load_locked_runner()
    previous_env = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = database_url
    try:
        runner.run(
            expected_start=before or "",
            target=CURRENT_HEAD,
            timeout_seconds=timeout_seconds,
        )
    except Exception as exc:
        raise ReleaseSchemaError(str(exc)) from exc
    finally:
        if previous_env is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous_env

    after = current_revision(database_url)
    if after != CURRENT_HEAD:
        raise ReleaseSchemaError(
            f"CW-07 schema migration did not reach {CURRENT_HEAD}; found {after or 'none'}"
        )
    return "migrated-cw07-forward" if before != V035_HEAD else "migrated-v035-to-cw07"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=os.getenv("DATABASE_URL", ""))
    parser.add_argument(
        "--expected-db-name",
        default=os.getenv("EXPECTED_DATABASE_NAME", "").strip() or None,
    )
    parser.add_argument(
        "--expected-db-host",
        default=os.getenv("EXPECTED_DATABASE_HOST", "").strip() or None,
    )
    parser.add_argument("--timeout-seconds", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="perform the authorized forward migration under PostgreSQL advisory lock",
    )
    args = parser.parse_args()
    if not args.database_url:
        raise SystemExit("DATABASE_URL is required")

    allowed = os.getenv(DISPOSAL_ENV, "").strip().lower() in {"1", "true", "yes", "on"}
    try:
        outcome = run_schema_decision(
            database_url=args.database_url,
            apply=args.apply,
            destructive_opt_in=allowed,
            expected_db_name=args.expected_db_name,
            expected_db_host=args.expected_db_host,
            timeout_seconds=args.timeout_seconds,
        )
    except ReleaseSchemaError as exc:
        raise SystemExit(f"V040 schema contract failed: {exc}") from exc

    if outcome == "verify-only":
        print(f"CW-07 schema action: verify-only ({CURRENT_HEAD})")
    else:
        print(f"CW-07 schema action: forward migration completed (advisory-locked, {CURRENT_HEAD})")


if __name__ == "__main__":
    main()
