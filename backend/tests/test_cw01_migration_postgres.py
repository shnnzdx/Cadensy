"""Real PostgreSQL migration coverage for CW-01's one-way card conversion."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from tests._db_test_harness import quote_ident, require_safe_test_database_name


BACKEND_ROOT = Path(__file__).resolve().parents[1]
PRE_CW01 = "e5f6a7b8c9d0"


@contextmanager
def _database():
    base = make_url(os.environ["TEST_DATABASE_URL"])
    if base.get_backend_name() != "postgresql":
        pytest.skip("CW-01 migration verification requires PostgreSQL")
    name = f"cw01_cards_{uuid4().hex[:12]}_test"
    require_safe_test_database_name(name)
    target = base.set(database=name)
    admin = create_engine(base.set(database="postgres"), isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {quote_ident(name)} TEMPLATE template0 ENCODING 'UTF8'"))
    try:
        yield target
    finally:
        with admin.connect() as conn:
            conn.execute(text("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = :name AND pid <> pg_backend_pid()"), {"name": name})
            conn.execute(text(f"DROP DATABASE IF EXISTS {quote_ident(name)}"))
        admin.dispose()


def _alembic(url, revision: str) -> None:
    env = os.environ.copy()
    env.update({"DATABASE_URL": url.render_as_string(hide_password=False), "DISABLE_SCHEDULER": "1"})
    result = subprocess.run([sys.executable, "-m", "alembic", "upgrade", revision], cwd=BACKEND_ROOT, env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


def test_cw01_backfill_excludes_removed_and_preserves_all_legacy_activities():
    with _database() as url:
        _alembic(url, PRE_CW01)
        engine = create_engine(url, poolclass=NullPool)
        try:
            with engine.begin() as conn:
                conn.execute(text("INSERT INTO user_account (id, name, email, password_hash) VALUES ('u', 'Owner', 'cw01-owner@example.test', 'hash')"))
                conn.execute(text("INSERT INTO trip (id, name, destination, status, created_by_user_id, expected_group_size, currency) VALUES ('t', 'Cards', 'Chicago', 'planning', 'u', 1, 'USD')"))
                conn.execute(text("INSERT INTO plan (id, trip_id, status, currency, needs_refresh, revision, itinerary_revision) VALUES ('p1', 't', 'active', 'USD', false, 0, 0), ('p2', 't', 'active', 'USD', false, 0, 0)"))
                rows = [
                    ('a1', 'p1', 1, '2026-12-20', 9.0, 'loose'),
                    ('a2', 'p1', 1, '2026-12-20', 9.0, 'booked'),  # duplicate time stays independent
                    ('a3', 'p1', 1, '2026-12-20', 10.0, 'removed'),
                    ('a4', 'p1', 2, '2026-12-21', 11.0, 'loose'),
                    ('b1', 'p2', 1, '2026-12-20', 8.0, 'loose'),
                ]
                for item_id, plan_id, day, when, hour, state in rows:
                    conn.execute(text("INSERT INTO plan_item (id, plan_id, day_index, day_date, start_hour, duration_min, title, place, price_per_person, tags, dietary_tags, is_meal, source, settledness, content_version) VALUES (:id, :plan, :day, :when, :hour, 60, :id, 'Loop', 1, '[]'::json, '[]'::json, false, 'mock', :state, 1)"), {"id": item_id, "plan": plan_id, "day": day, "when": when, "hour": hour, "state": state})
            _alembic(url, "head")
            with engine.connect() as conn:
                assert conn.execute(text("SELECT count(*) FROM plan_item")).scalar_one() == 5
                assert conn.execute(text("SELECT count(*) FROM time_card")).scalar_one() == 4
                assert conn.execute(text("SELECT count(*) FROM time_card WHERE plan_id = 'p1' AND day_date = '2026-12-20' AND time_value = 9")).scalar_one() == 2
                assert conn.execute(text("SELECT count(*) FROM time_card WHERE plan_id = 'p2'")).scalar_one() == 1
                assert conn.execute(text("SELECT count(*) FROM plan_item WHERE settledness = 'removed' AND position_key IS NOT NULL")).scalar_one() == 1
                assert conn.execute(text("SELECT count(*) FROM plan WHERE workspace_cards_initialized")).scalar_one() == 2
        finally:
            engine.dispose()
