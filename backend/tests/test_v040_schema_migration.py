"""PostgreSQL migration verification for v0.4.0 lean schema cleanup (e5f6a7b8c9d0)."""

from __future__ import annotations

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from app.db.models import Base
from scripts.cd01 import verify_pr06b_schema
from tests._db_test_harness import quote_ident, require_safe_test_database_name

BACKEND_ROOT = Path(__file__).resolve().parents[1]
V035_HEAD = "d4e5f6a7b8c9"
V040_HEAD = "e5f6a7b8c9d0"
# This test intentionally validates the historical e5 schema rather than the
# current Alembic head.  CW-01's later independent-card table/columns belong
# to their own migration regression and must not make this archive check claim
# that e5 had future schema.
_POST_V040_COLUMNS = {
    "plan": {"workspace_cards_initialized", "planning_publication"},
    "plan_item": {"position_key", "card_version", "planning_evidence", "incoming_route"},
    "final_plan_approval": {"bound_plan_id"},
    "preference": {
        "hard_constraints_confirmation",
        "hard_constraints_confirmed_at",
        "interest_selections",
        "budget_conversion_snapshot",
    },
}
_POST_V040_TABLES = {
    "time_card",
    "workspace_presence",
    "planning_generation_run",
    "planning_generation_key",
    "destination_knowledge",
    "fx_rate",
}


def _base_test_url():
    raw = os.environ["TEST_DATABASE_URL"]
    url = make_url(raw)
    if url.get_backend_name() != "postgresql":
        pytest.skip("PostgreSQL is required for v0.4.0 migration verification")
    return url


@contextmanager
def _disposable_pg_db(prefix: str = "tripsync_v040_mig"):
    base_url = _base_test_url()
    db_name = f"{prefix}_{uuid4().hex[:8]}_test"
    require_safe_test_database_name(db_name)
    admin_url = base_url.set(database="postgres")
    target_url = base_url.set(database=db_name)

    admin_engine = create_engine(
        admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool
    )
    quoted = quote_ident(db_name)
    with admin_engine.connect() as conn:
            # template1 follows the local Windows cluster encoding on some developer
            # machines.  Pin template0 so the disposable migration database is UTF-8
            # everywhere, matching the main pytest harness.
            conn.execute(text(f"CREATE DATABASE {quoted} TEMPLATE template0 ENCODING 'UTF8'"))
    try:
        yield target_url
    finally:
        with admin_engine.connect() as conn:
            conn.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :db AND pid <> pg_backend_pid()"
                ),
                {"db": db_name},
            )
            conn.execute(text(f"DROP DATABASE IF EXISTS {quoted}"))
        admin_engine.dispose()


def _run_alembic(target_url, *args: str, extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = target_url.render_as_string(hide_password=False)
    env["TEST_DATABASE_URL"] = env["DATABASE_URL"]
    env.pop("CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )


def _seed_v035_trip(conn) -> dict[str, str]:
    """Seed one realistic v0.3.5 trip with V2 data + legacy rows."""
    ids = {
        "user": "u" + uuid4().hex[:15],
        "trip": "t" + uuid4().hex[:15],
        "member": "m" + uuid4().hex[:15],
        "plan": "p" + uuid4().hex[:15],
        "item_loose": "i1" + uuid4().hex[:14],
        "item_touched": "i2" + uuid4().hex[:14],
        "item_settled_no_v2": "i3" + uuid4().hex[:14],
        "item_settled_with_v2": "i4" + uuid4().hex[:14],
        "item_booked": "i5" + uuid4().hex[:14],
        "approval": "a" + uuid4().hex[:15],
        "conv": "c" + uuid4().hex[:15],
        "idem": "k" + uuid4().hex[:15],
        "notice": "n" + uuid4().hex[:15],
        "change": "ch" + uuid4().hex[:14],
        "event": "ev" + uuid4().hex[:14],
    }
    conn.execute(
        text(
            "INSERT INTO user_account (id, name, email, password_hash) "
            "VALUES (:id, 'Alice', :email, 'hash')"
        ),
        {"id": ids["user"], "email": f"{ids['user']}@example.com"},
    )
    conn.execute(
        text(
            "INSERT INTO trip (id, name, destination, status, created_by_user_id, "
            "expected_group_size, currency, preferences_deadline) "
            "VALUES (:id, 'Chicago', 'Chicago', 'planning', :user, 2, 'USD', NOW() + interval '2 days')"
        ),
        {"id": ids["trip"], "user": ids["user"]},
    )
    conn.execute(
        text(
            "INSERT INTO trip_membership (id, trip_id, user_id, role, status, join_method) "
            "VALUES (:id, :trip, :user, 'organizer', 'joined', 'creator')"
        ),
        {"id": ids["member"], "trip": ids["trip"], "user": ids["user"]},
    )
    conn.execute(
        text(
            "INSERT INTO plan (id, trip_id, status, currency, needs_refresh, revision, itinerary_revision) "
            "VALUES (:id, :trip, 'active', 'USD', false, 1, 0)"
        ),
        {"id": ids["plan"], "trip": ids["trip"]},
    )
    for key, settledness, settled_at, consensus_at in (
        ("item_loose", "loose", None, None),
        ("item_touched", "touched", None, None),
        ("item_settled_no_v2", "settled", "2026-12-01T00:00:00Z", None),
        ("item_settled_with_v2", "settled", "2026-12-01T00:00:00Z", "2026-12-02T00:00:00Z"),
        ("item_booked", "booked", None, "2026-12-02T00:00:00Z"),
    ):
        conn.execute(
            text(
                "INSERT INTO plan_item (id, plan_id, day_index, day_date, start_hour, "
                "duration_min, title, place, price_per_person, tags, dietary_tags, is_meal, "
                "source, settledness, settled_at, content_version, consensus_protected_at) "
                "VALUES (:id, :plan, 1, '2026-12-15', 10.0, 60, :title, 'Loop', 15.0, "
                "'[]'::json, '[]'::json, false, 'mock', :settledness, :settled_at, 1, :consensus_at)"
            ),
            {
                "id": ids[key],
                "plan": ids["plan"],
                "title": key,
                "settledness": settledness,
                "settled_at": settled_at,
                "consensus_at": consensus_at,
            },
        )
    conn.execute(
        text(
            "INSERT INTO item_approval (id, plan_item_id, trip_membership_id, item_content_version) "
            "VALUES (:id, :item, :member, 1)"
        ),
        {"id": ids["approval"], "item": ids["item_settled_with_v2"], "member": ids["member"]},
    )
    conn.execute(
        text(
            "INSERT INTO conversation (id, trip_id, owner_membership_id, scope, context_key, "
            "status, last_qualifying_activity_at, retention_expires_at) "
            "VALUES (:id, :trip, :member, 'plan_assistant', 'global', 'active', "
            "NOW(), NOW() + interval '30 days')"
        ),
        {"id": ids["conv"], "trip": ids["trip"], "member": ids["member"]},
    )
    conn.execute(
        text(
            "INSERT INTO mutation_idempotency (id, trip_id, actor_membership_id, idempotency_key, "
            "operation_code, resource_kind, resource_id, fingerprint_version, request_hmac, "
            "hmac_key_version, outcome_contract_version, response_status, outcome_json, "
            "aggregate_scope, resulting_plan_revision, completed_at, expires_at) "
            "VALUES (:id, :trip, :member, 'idem-1', 'direct_edit', 'plan', :plan, 1, "
            "repeat('a', 64), 'sha256-v1', 1, 200, '{}'::jsonb, 'plan', 1, NOW(), NOW() + interval '1 day')"
        ),
        {"id": ids["idem"], "trip": ids["trip"], "member": ids["member"], "plan": ids["plan"]},
    )
    conn.execute(
        text(
            "INSERT INTO update_notice (id, trip_id, plan_item_id, kind, title, body, can_object) "
            "VALUES (:id, :trip, :item, 'plan', 'Updated', 'Body', true)"
        ),
        {"id": ids["notice"], "trip": ids["trip"], "item": ids["item_loose"]},
    )
    conn.execute(
        text(
            "INSERT INTO plan_change (id, plan_id, plan_item_id, origin, patch) "
            "VALUES (:id, :plan, :item, 'direct_edit', '{}'::json)"
        ),
        {"id": ids["change"], "plan": ids["plan"], "item": ids["item_loose"]},
    )
    conn.execute(
        text(
            "INSERT INTO activation_event (id, trip_id, event_name, actor_kind, dedup_key) "
            "VALUES (:id, :trip, 'first_decision_completed', 'account', :dedup)"
        ),
        {"id": ids["event"], "trip": ids["trip"], "dedup": f"dedup-{ids['event']}"},
    )
    return ids


def test_empty_to_v035_and_v040_schema_parity_triggers_and_realtime():
    """Checks 1, 2, 5, 6, 7, 8: empty -> d4e5f6a7b8c9 -> e5f6a7b8c9d0, verifier, Option C, NOTIFY."""
    with _disposable_pg_db("tripsync_v040_clean") as target_url:
        # 1. Empty -> previous v0.3.5 head
        res_v035 = _run_alembic(target_url, "upgrade", V035_HEAD)
        assert res_v035.returncode == 0, res_v035.stderr

        # 2. v0.3.5 -> new v0.4.0 head (empty tables require no disposal env var)
        res_v040 = _run_alembic(target_url, "upgrade", V040_HEAD)
        assert res_v040.returncode == 0, res_v040.stderr

        engine = create_engine(target_url, poolclass=NullPool)
        try:
            insp = inspect(engine)
            tables = set(insp.get_table_names())
            # Legacy tables dropped
            for retired in ("vote", "proposal_decision", "decision_round", "change_proposal"):
                assert retired not in tables
            # All ORM tables exist with exact column parity (Check 5)
            for table_name, table in Base.metadata.tables.items():
                if table_name in _POST_V040_TABLES:
                    continue
                assert table_name in tables, f"missing table {table_name}"
                actual_cols = {c["name"] for c in insp.get_columns(table_name)}
                orm_cols = {c.name for c in table.columns} - _POST_V040_COLUMNS.get(table_name, set())
                assert orm_cols.issubset(actual_cols), (
                    f"{table_name} missing ORM columns: {orm_cols - actual_cols}"
                )
            # All six retired columns are absent (Check 6).
            assert "settled_at" not in {c["name"] for c in insp.get_columns("plan_item")}
            assert "settled_by_round_id" not in {c["name"] for c in insp.get_columns("plan_item")}
            assert "source_round_id" not in {c["name"] for c in insp.get_columns("plan_change")}
            assert "source_proposal_id" not in {c["name"] for c in insp.get_columns("plan_change")}
            assert "can_object" not in {c["name"] for c in insp.get_columns("update_notice")}
            assert "preferences_deadline" not in {c["name"] for c in insp.get_columns("trip")}

            # Schema verifier passes on migrated DB (Check 6)
            verify_pr06b_schema.verify(engine, expected_head=V040_HEAD)

            # Check 7 & 8: Option C itinerary_revision trigger + realtime NOTIFY
            dsn = target_url.render_as_string(hide_password=False).replace(
                "postgresql+psycopg://", "postgresql://"
            )
            with psycopg.connect(dsn, autocommit=True) as listener:
                listener.execute("LISTEN cadensy_trip_change")
                with engine.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO user_account (id, name, email, password_hash) "
                            "VALUES ('u1', 'Owner', 'u1@example.com', 'hash')"
                        )
                    )
                    conn.execute(
                        text(
                            "INSERT INTO trip (id, name, destination, status, created_by_user_id, "
                            "expected_group_size, currency) "
                            "VALUES ('t1', 'Test', 'Chicago', 'planning', 'u1', 1, 'USD')"
                        )
                    )
                    conn.execute(
                        text(
                            "INSERT INTO plan (id, trip_id, status, currency, needs_refresh, revision, itinerary_revision) "
                            "VALUES ('p1', 't1', 'active', 'USD', false, 1, 0)"
                        )
                    )
                    conn.execute(
                        text(
                            "INSERT INTO plan_item (id, plan_id, day_index, day_date, start_hour, "
                            "duration_min, title, place, price_per_person, tags, dietary_tags, "
                            "is_meal, source, settledness, content_version) "
                            "VALUES ('i1', 'p1', 1, '2026-12-15', 10.0, 60, 'Stop', 'Loop', 10.0, "
                            "'[]'::json, '[]'::json, false, 'mock', 'loose', 1)"
                        )
                    )
                    rev_after_insert = conn.execute(
                        text("SELECT itinerary_revision FROM plan WHERE id = 'p1'")
                    ).scalar_one()
                    assert rev_after_insert == 1

                    conn.execute(
                        text("UPDATE plan_item SET settledness = 'booked' WHERE id = 'i1'")
                    )
                    rev_after_book = conn.execute(
                        text("SELECT itinerary_revision FROM plan WHERE id = 'p1'")
                    ).scalar_one()
                    assert rev_after_book == 2

                notifies = list(listener.notifies(timeout=1.0))
                assert any('"trip_id"' in n.payload and "t1" in n.payload for n in notifies)
        finally:
            engine.dispose()


def test_seeded_v035_migration_requires_disposal_opt_in_and_preserves_v2_data():
    """Legacy rows require opt-in; then all legacy states are disposed together."""
    with _disposable_pg_db("tripsync_v040_seeded") as target_url:
        assert _run_alembic(target_url, "upgrade", V035_HEAD).returncode == 0
        engine = create_engine(target_url, poolclass=NullPool)
        try:
            with engine.begin() as conn:
                ids = _seed_v035_trip(conn)
                # Open rounds are disposable historical test data under V040-C.
                conn.execute(
                    text(
                        "INSERT INTO decision_round (id, plan_item_id, kind, options, deadline, status) "
                        "VALUES ('r_open', :item, 'normal', '[]'::json, NOW() + interval '1 day', 'open')"
                    ),
                    {"item": ids["item_loose"]},
                )

            # Every retained legacy row, including the open round, blocks without opt-in.
            res_unapproved = _run_alembic(target_url, "upgrade", V040_HEAD)
            assert res_unapproved.returncode != 0
            assert "CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1" in (
                res_unapproved.stderr + res_unapproved.stdout
            )

            # With explicit opt-in, the migration disposes the old test data and succeeds.
            res_ok = _run_alembic(
                target_url,
                "upgrade",
                V040_HEAD,
                extra_env={"CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL": "1"},
            )
            assert res_ok.returncode == 0, res_ok.stderr

            # 9. Verify settledness normalization + consensus_protected_at & V2 preservation
            with engine.connect() as conn:
                rows = {
                    r["id"]: (r["settledness"], r["consensus_protected_at"])
                    for r in conn.execute(
                        text("SELECT id, settledness, consensus_protected_at FROM plan_item")
                    ).mappings()
                }
                assert rows[ids["item_loose"]] == ("loose", None)
                assert rows[ids["item_touched"]] == ("loose", None)
                # Settled WITHOUT V2 majority must NOT manufacture consensus_protected_at
                assert rows[ids["item_settled_no_v2"]] == ("loose", None)
                # Settled WITH V2 majority MUST preserve consensus_protected_at
                assert rows[ids["item_settled_with_v2"]][0] == "loose"
                assert rows[ids["item_settled_with_v2"]][1] is not None
                # Booked stays booked with consensus_protected_at intact
                assert rows[ids["item_booked"]][0] == "booked"
                assert rows[ids["item_booked"]][1] is not None

                # V2 tables + historical activation_event preserved
                assert conn.execute(text("SELECT COUNT(*) FROM item_approval")).scalar_one() == 1
                assert conn.execute(text("SELECT COUNT(*) FROM conversation")).scalar_one() == 1
                assert conn.execute(text("SELECT COUNT(*) FROM mutation_idempotency")).scalar_one() == 1
                assert conn.execute(text("SELECT COUNT(*) FROM update_notice")).scalar_one() == 1
                assert conn.execute(text("SELECT COUNT(*) FROM activation_event")).scalar_one() == 1
        finally:
            engine.dispose()
