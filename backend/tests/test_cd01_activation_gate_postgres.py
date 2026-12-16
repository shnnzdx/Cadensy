"""Synthetic PostgreSQL proof that the Option C baseline reaches the V2 head."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from tests._db_test_harness import quote_ident, require_safe_test_database_name


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PARENT_REVISION = "c0b2f9e5a6d3"
APPROVED_HEAD = "d31f07b4c82a"
RUNNER_PATH = BACKEND_ROOT / "scripts" / "cd01" / "run_pr06b_schema_migration.py"
VERIFIER_PATH = BACKEND_ROOT / "scripts" / "cd01" / "verify_pr06b_schema.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _database_url() -> URL:
    source_url = make_url(os.environ["TEST_DATABASE_URL"])
    if source_url.get_backend_name() != "postgresql" or not source_url.database:
        raise RuntimeError("Activation gate tests require TEST_DATABASE_URL")
    database = f"{source_url.database}_activation_gate_test"
    require_safe_test_database_name(database)
    return source_url.set(database=database)


def _recreate_database(url: URL) -> None:
    admin = create_engine(url.set(database="postgres"), future=True, isolation_level="AUTOCOMMIT")
    database = quote_ident(url.database or "")
    try:
        with admin.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :database AND pid <> pg_backend_pid()"
                ),
                {"database": url.database},
            )
            connection.execute(text(f"DROP DATABASE IF EXISTS {database}"))
            connection.execute(
                text(f"CREATE DATABASE {database} TEMPLATE template0 ENCODING 'UTF8'")
            )
    finally:
        admin.dispose()


def _drop_database(url: URL) -> None:
    admin = create_engine(url.set(database="postgres"), future=True, isolation_level="AUTOCOMMIT")
    database = quote_ident(url.database or "")
    try:
        with admin.connect() as connection:
            connection.execute(text(f"DROP DATABASE IF EXISTS {database}"))
    finally:
        admin.dispose()


def _alembic(url: URL, *arguments: str) -> None:
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=BACKEND_ROOT,
        env=_child_env(url),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, f"{completed.stdout}\n{completed.stderr}"


def _child_env(url: URL) -> dict[str, str]:
    environment = os.environ.copy()
    environment["DATABASE_URL"] = url.render_as_string(hide_password=False)
    environment["DISABLE_SCHEDULER"] = "1"
    return environment


def _revision(url: URL) -> str:
    engine = create_engine(url, future=True)
    try:
        with engine.connect() as connection:
            revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    finally:
        engine.dispose()
    assert isinstance(revision, str)
    return revision


def _run_runner(url: URL, *arguments: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(RUNNER_PATH), *arguments],
        cwd=BACKEND_ROOT,
        env=_child_env(url),
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def test_option_c_start_reaches_v2_head_and_preserves_historical_plan_rows():
    url = _database_url()
    _recreate_database(url)
    engine = create_engine(url, future=True)
    verifier = _load(VERIFIER_PATH, "cd01_verify_pr06b_schema_activation_gate")
    try:
        _alembic(url, "upgrade", PARENT_REVISION)
        assert _revision(url) == PARENT_REVISION
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO user_account (id, name, email) "
                    "VALUES ('phase-c-owner', 'Phase C Owner', 'phase-c-owner@example.test')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO trip (id, name, destination, expected_group_size, currency, status, created_by_user_id) "
                    "VALUES ('phase-c-trip', 'Historical Trip', 'Chicago', 2, 'USD', 'draft', 'phase-c-owner')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO plan (id, trip_id, status, currency, needs_refresh) "
                    "VALUES ('phase-c-plan', 'phase-c-trip', 'draft', 'USD', false)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO plan_item "
                    "(id, plan_id, day_index, day_date, start_hour, duration_min, title, place, price_per_person, "
                    "tags, dietary_tags, is_meal, source, settledness) "
                    "VALUES ('phase-c-item', 'phase-c-plan', 0, DATE '2026-12-10', 9.0, 60, "
                    "'Historical breakfast', 'Cafe', 18.5, CAST('[\"food\"]' AS json), CAST('[]' AS json), "
                    "true, 'manual', 'active')"
                )
            )

        mismatched = _run_runner(
            url,
            "--expected-start",
            "c2a4b6d8e0f1",
            "--target",
            APPROVED_HEAD,
            "--allow-legacy-data-disposal",
            "--timeout-seconds",
            "120",
        )
        assert mismatched.returncode != 0
        assert f"refusing migration: expected start c2a4b6d8e0f1, found {PARENT_REVISION}" in (
            mismatched.stderr + mismatched.stdout
        )
        assert _revision(url) == PARENT_REVISION

        migrated = _run_runner(
            url,
            "--expected-start",
            PARENT_REVISION,
            "--target",
            APPROVED_HEAD,
            "--allow-legacy-data-disposal",
            "--timeout-seconds",
            "120",
        )
        assert migrated.returncode == 0, f"{migrated.stdout}\n{migrated.stderr}"
        assert _revision(url) == APPROVED_HEAD
        verifier.verify(engine, expected_head=APPROVED_HEAD)

        with engine.connect() as connection:
            historical = connection.execute(
                text(
                    "SELECT trip.name AS trip_name, plan.status AS plan_status, item.title, "
                    "item.place, item.content_version, item.consensus_protected_at "
                    "FROM trip "
                    "JOIN plan ON plan.trip_id = trip.id "
                    "JOIN plan_item AS item ON item.plan_id = plan.id "
                    "WHERE trip.id = 'phase-c-trip'"
                )
            ).mappings().one()
        assert dict(historical) == {
            "trip_name": "Historical Trip",
            "plan_status": "draft",
            "title": "Historical breakfast",
            "place": "Cafe",
            "content_version": 1,
            "consensus_protected_at": None,
        }

        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE activation_event DROP CONSTRAINT uq_activation_event_dedup_key"))
        with pytest.raises(verifier.SchemaVerificationError, match="dedup_key unique index"):
            verifier.verify(engine, expected_head=APPROVED_HEAD)

        with engine.begin() as connection:
            connection.execute(text("DROP TABLE activation_event"))
        with pytest.raises(verifier.SchemaVerificationError, match="activation_event"):
            verifier.verify(engine, expected_head=APPROVED_HEAD)
    finally:
        engine.dispose()
        _drop_database(url)
