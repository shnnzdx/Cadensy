"""Read-only catalog verification for the reviewed PR-06B database shape."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool


PR06B_HEAD = "e5f6a7b8c9d0"
CW07_HEAD = "d31f07b4c82a"
PHASE_B_HEAD = "d4e5f6a7b8c9"
REV1_REVISION = "c0a1e8d4b5f2"
PRIOR_REVISION = "c8e1d4a90b27"
OPTION_C_HEAD = "c0b2f9e5a6d3"
A2_HEAD = "a2c1e7d9f204"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
REQUIRED_TABLES = (
    "conversation",
    "conversation_message",
    "conversation_message_option",
    "conversation_submission",
    "conversation_submission_recovery",
    "activation_event",
    "final_plan_approval",
    "cadensy_invite_cleanup_marker",
    "item_approval",
    "plan_item_change_request",
    "trip_plan_change_seen",
)
RETIRED_TABLES = ("vote", "proposal_decision", "decision_round", "change_proposal")
RETIRED_COLUMNS = (
    ("plan_item", "settled_at"),
    ("plan_item", "settled_by_round_id"),
    ("plan_change", "source_round_id"),
    ("plan_change", "source_proposal_id"),
    ("update_notice", "can_object"),
    ("trip", "preferences_deadline"),
)
# Columns created by Rev 1. Length is None unless the column is varchar.
# (table, column, data_type, character_maximum_length, is_nullable, column_default)
REQUIRED_COLUMNS = (
    ("trip", "first_invite_created_at", "timestamp with time zone", None, "YES", None),
    ("trip", "invite_window_ends_at", "timestamp with time zone", None, "YES", None),
    ("trip", "final_plan_approved_at", "timestamp with time zone", None, "YES", None),
    ("invite_link", "token_scheme", "character varying", 20, "YES", None),
    ("invite_link", "key_id", "bigint", None, "YES", None),
    ("invite_link", "creation_idempotency_key", "character varying", 128, "YES", None),
    ("plan", "itinerary_revision", "bigint", None, "NO", "0"),
    ("final_plan_approval", "id", "character varying", 32, "NO", None),
    ("final_plan_approval", "trip_id", "character varying", 32, "NO", None),
    ("final_plan_approval", "membership_id", "character varying", 32, "NO", None),
    ("final_plan_approval", "approved_at", "timestamp with time zone", None, "NO", None),
    ("final_plan_approval", "bound_itinerary_revision", "bigint", None, "NO", None),
    ("cadensy_invite_cleanup_marker", "name", "text", None, "NO", None),
    ("cadensy_invite_cleanup_marker", "completed_at", "timestamp with time zone", None, "NO", None),
    ("plan_item", "content_version", "bigint", None, "NO", "1"),
    ("plan_item", "consensus_protected_at", "timestamp with time zone", None, "YES", None),
)
# Definitions are pg_get_constraintdef on PostgreSQL 16.
REQUIRED_CONSTRAINTS = (
    (
        "invite_link",
        "ck_invite_link_token_scheme",
        "CHECK (((token_scheme IS NULL) OR ((token_scheme)::text = ANY ((ARRAY['hmac_v1'::character varying, 'legacy_random'::character varying])::text[]))))",
    ),
    (
        "invite_link",
        "ck_invite_link_key_id_range",
        "CHECK (((key_id IS NULL) OR ((key_id >= 1) AND (key_id <= '4294967295'::bigint))))",
    ),
    (
        "invite_link",
        "ck_invite_link_hmac_key_id",
        "CHECK ((((token_scheme)::text IS DISTINCT FROM 'hmac_v1'::text) OR (key_id IS NOT NULL)))",
    ),
    ("plan", "ck_plan_itinerary_revision_nonnegative", "CHECK ((itinerary_revision >= 0))"),
    ("final_plan_approval", "final_plan_approval_pkey", "PRIMARY KEY (id)"),
    (
        "final_plan_approval",
        "fk_final_plan_approval_trip",
        "FOREIGN KEY (trip_id) REFERENCES trip(id) ON DELETE CASCADE",
    ),
    (
        "final_plan_approval",
        "fk_final_plan_approval_membership_same_trip",
        "FOREIGN KEY (membership_id, trip_id) REFERENCES trip_membership(id, trip_id) ON DELETE CASCADE",
    ),
    (
        "final_plan_approval",
        "uq_final_plan_approval_trip_membership",
        "UNIQUE (trip_id, membership_id)",
    ),
    ("cadensy_invite_cleanup_marker", "cadensy_invite_cleanup_marker_pkey", "PRIMARY KEY (name)"),
)
# (index, table, columns, predicate) for the two new unique partial indexes.
REQUIRED_PARTIAL_INDEXES = (
    (
        "ux_invite_link_replace_idempotency",
        "invite_link",
        ("trip_id", "creation_idempotency_key"),
        "(creation_idempotency_key IS NOT NULL)",
    ),
    (
        "ux_invite_link_one_unrevoked_per_trip",
        "invite_link",
        ("trip_id",),
        "(revoked_at IS NULL)",
    ),
)
# (name, identity arguments, result type) for the six Rev 1 functions.
REQUIRED_FUNCTIONS = (
    ("cadensy_lock_trip_for_plan", "p text", "void"),
    ("cadensy_plan_item_lock_trip", "", "trigger"),
    ("cadensy_plan_change_lock_trip", "", "trigger"),
    ("cadensy_bump_one_plan", "p text", "void"),
    ("cadensy_bump_plans", "plan_ids text[]", "void"),
    ("cadensy_plan_item_bump_itinerary", "", "trigger"),
    ("cadensy_notify_trip_change", "", "trigger"),
)
# pg_get_triggerdef with the schema qualifier removed. PostgreSQL 16 rewrites
# EXECUTE PROCEDURE to EXECUTE FUNCTION.
REQUIRED_TRIGGERS = (
    (
        "cadensy_plan_item_lock_trip_trg",
        "plan_item",
        "CREATE TRIGGER cadensy_plan_item_lock_trip_trg BEFORE INSERT OR UPDATE OF plan_id ON plan_item FOR EACH ROW EXECUTE FUNCTION cadensy_plan_item_lock_trip()",
    ),
    (
        "cadensy_plan_item_bump_trg",
        "plan_item",
        "CREATE TRIGGER cadensy_plan_item_bump_trg AFTER INSERT OR DELETE OR UPDATE OF plan_id, day_index, day_date, start_hour, duration_min, title, local_title, place, price_per_person, tags, dietary_tags, is_meal, lat, lng, photo_url, settledness ON plan_item FOR EACH ROW EXECUTE FUNCTION cadensy_plan_item_bump_itinerary()",
    ),
    (
        "cadensy_plan_change_lock_trip_trg",
        "plan_change",
        "CREATE TRIGGER cadensy_plan_change_lock_trip_trg BEFORE INSERT ON plan_change FOR EACH ROW EXECUTE FUNCTION cadensy_plan_change_lock_trip()",
    ),
)
CW07_REQUIRED_TRIGGERS = (
    REQUIRED_TRIGGERS[0],
    (
        "cadensy_plan_item_bump_trg",
        "plan_item",
        "CREATE TRIGGER cadensy_plan_item_bump_trg AFTER INSERT OR DELETE OR UPDATE OF plan_id, day_index, day_date, position_key, start_hour, duration_min, title, local_title, place, price_per_person, tags, dietary_tags, is_meal, lat, lng, photo_url, settledness ON plan_item FOR EACH ROW EXECUTE FUNCTION cadensy_plan_item_bump_itinerary()",
    ),
    REQUIRED_TRIGGERS[2],
    (
        "cadensy_time_card_lock_trip_trg",
        "time_card",
        "CREATE TRIGGER cadensy_time_card_lock_trip_trg BEFORE INSERT OR UPDATE OF plan_id ON time_card FOR EACH ROW EXECUTE FUNCTION cadensy_time_card_lock_trip()",
    ),
    (
        "cadensy_time_card_bump_trg",
        "time_card",
        "CREATE TRIGGER cadensy_time_card_bump_trg AFTER INSERT OR DELETE OR UPDATE OF plan_id, day_index, day_date, time_value, position_key ON time_card FOR EACH ROW EXECUTE FUNCTION cadensy_time_card_bump_itinerary()",
    ),
)
ACTIVE_ACCOUNT_INDEX = "ux_trip_membership_active_account"
ACTIVATION_DEDUP_INDEX = "uq_activation_event_dedup_key"
REALTIME_TRIGGER_TABLES = (
    ("cadensy_realtime_trip", "trip"),
    ("cadensy_realtime_trip_membership", "trip_membership"),
    ("cadensy_realtime_invite_link", "invite_link"),
    ("cadensy_realtime_final_plan_approval", "final_plan_approval"),
    ("cadensy_realtime_preference", "preference"),
    ("cadensy_realtime_member_constraint", "member_constraint"),
    ("cadensy_realtime_member_constraint_private", "member_constraint_private"),
    ("cadensy_realtime_plan", "plan"),
    ("cadensy_realtime_mutation_idempotency", "mutation_idempotency"),
    ("cadensy_realtime_plan_item", "plan_item"),
    ("cadensy_realtime_item_approval", "item_approval"),
    ("cadensy_realtime_change_request", "plan_item_change_request"),
    ("cadensy_realtime_plan_change_seen", "trip_plan_change_seen"),
    ("cadensy_realtime_plan_item_comment", "plan_item_comment"),
    ("cadensy_realtime_plan_change", "plan_change"),
    ("cadensy_realtime_update_notice", "update_notice"),
)


class SchemaVerificationError(RuntimeError):
    """The database is not the reviewed, promotion-compatible PR-06B shape."""


def _database_url() -> str:
    value = os.getenv("DATABASE_URL", "").strip()
    if not value:
        raise SchemaVerificationError("DATABASE_URL is required by the schema verifier")
    return value


def _normalize(value: str) -> str:
    return "".join(value.split())


def _assert_v2_revision_chain() -> None:
    """The release target must retain the reviewed Option C → A2 → B chain."""

    versions = BACKEND_ROOT / "alembic" / "versions"
    rev1 = (versions / "c0a1e8d4b5f2_option_c_invite_schema.py").read_text(encoding="utf-8")
    rev2 = (versions / "c0b2f9e5a6d3_option_c_invite_cleanup.py").read_text(encoding="utf-8")
    a2 = (versions / "a2c1e7d9f204_item_approval_collaboration.py").read_text(encoding="utf-8")
    phase_b = (versions / "d4e5f6a7b8c9_phase_b_realtime_collaboration.py").read_text(encoding="utf-8")
    v040 = (versions / "e5f6a7b8c9d0_v040_lean_schema_cleanup.py").read_text(encoding="utf-8")
    cw07 = (versions / "d31f07b4c82a_cw07_bind_final_approval_to_plan.py").read_text(encoding="utf-8")
    if (
        'revision: str = "c0a1e8d4b5f2"' not in rev1
        or 'down_revision: str | Sequence[str] | None = "c8e1d4a90b27"' not in rev1
    ):
        raise SchemaVerificationError(
            f"Rev 1 down_revision is not {PRIOR_REVISION}"
        )
    if (
        f'revision: str = "{OPTION_C_HEAD}"' not in rev2
        or 'down_revision: str | Sequence[str] | None = "c0a1e8d4b5f2"' not in rev2
    ):
        raise SchemaVerificationError(
            f"head migration down_revision is not {REV1_REVISION}"
        )
    if (
        f'revision: str = "{A2_HEAD}"' not in a2
        or f'down_revision: str | Sequence[str] | None = "{OPTION_C_HEAD}"' not in a2
        or f'revision: str = "{PHASE_B_HEAD}"' not in phase_b
        or f'down_revision: str | Sequence[str] | None = "{A2_HEAD}"' not in phase_b
        or f'revision: str = "{PR06B_HEAD}"' not in v040
        or f'down_revision: str | Sequence[str] | None = "{PHASE_B_HEAD}"' not in v040
        or f'revision: str = "{CW07_HEAD}"' not in cw07
        or f'down_revision: str | Sequence[str] | None = "b6c06f4e1a20"' not in cw07
    ):
        raise SchemaVerificationError("A2, Phase B, and v0.4.0 migrations do not form the reviewed chain")


def _require_column(connection, table: str, column: str, data_type: str, length: int | None, nullable: str, default: str | None) -> None:  # type: ignore[no-untyped-def]
    row = connection.execute(
        text(
            """
            SELECT data_type, character_maximum_length, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_schema = current_schema()
              AND table_name = :table_name
              AND column_name = :column_name
            """
        ),
        {"table_name": table, "column_name": column},
    ).mappings().one_or_none()
    if (
        row is None
        or row["data_type"] != data_type
        or row["character_maximum_length"] != length
        or row["is_nullable"] != nullable
        or row["column_default"] != default
    ):
        raise SchemaVerificationError(f"{table}.{column} is not the reviewed column")


def _require_constraint(connection, table: str, name: str, definition: str) -> None:  # type: ignore[no-untyped-def]
    found = connection.execute(
        text(
            """
            SELECT pg_get_constraintdef(con.oid) AS definition
            FROM pg_constraint AS con
            JOIN pg_class AS relation ON relation.oid = con.conrelid
            JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
            WHERE namespace.nspname = current_schema()
              AND relation.relname = :table_name
              AND con.conname = :constraint_name
            """
        ),
        {"table_name": table, "constraint_name": name},
    ).scalar_one_or_none()
    if found is None or _normalize(found) != _normalize(definition):
        raise SchemaVerificationError(f"{name} is not the reviewed constraint")


def _require_partial_index(connection, index_name: str, table: str, columns: tuple[str, ...], predicate: str) -> None:  # type: ignore[no-untyped-def]
    index = connection.execute(
        text(
            """
            SELECT index_data.indisunique, index_data.indisvalid, index_data.indisready,
                   index_data.indnkeyatts,
                   coalesce(pg_get_expr(index_data.indpred, index_data.indrelid), '') AS predicate,
                   array_agg(attribute.attname ORDER BY index_key.ordinality)
                       FILTER (WHERE index_key.ordinality <= index_data.indnkeyatts) AS columns,
                   bool_or(index_key.ordinality <= index_data.indnkeyatts AND index_key.attnum = 0)
                       AS has_expression_key
            FROM pg_index AS index_data
            JOIN pg_class AS index_class ON index_class.oid = index_data.indexrelid
            JOIN pg_namespace AS index_namespace ON index_namespace.oid = index_class.relnamespace
            LEFT JOIN unnest(index_data.indkey) WITH ORDINALITY AS index_key(attnum, ordinality) ON TRUE
            LEFT JOIN pg_attribute AS attribute
              ON attribute.attrelid = index_data.indrelid AND attribute.attnum = index_key.attnum
            WHERE index_namespace.nspname = current_schema()
              AND index_class.relname = :index_name
              AND index_data.indrelid = to_regclass(:table_name)
            GROUP BY index_data.indisunique, index_data.indisvalid, index_data.indisready,
                     index_data.indnkeyatts, index_data.indpred, index_data.indrelid
            """
        ),
        {"index_name": index_name, "table_name": table},
    ).mappings().one_or_none()
    if (
        index is None
        or not index["indisunique"]
        or not index["indisvalid"]
        or not index["indisready"]
        or index["indnkeyatts"] != len(columns)
        or tuple(index["columns"] or ()) != columns
        or index["has_expression_key"]
        or _normalize(index["predicate"]) != _normalize(predicate)
    ):
        raise SchemaVerificationError(f"{index_name} is not the reviewed unique partial index")


def _require_function(connection, name: str, arguments: str, result: str) -> None:  # type: ignore[no-untyped-def]
    rows = connection.execute(
        text(
            """
            SELECT pg_get_function_identity_arguments(proc.oid) AS arguments,
                   pg_get_function_result(proc.oid) AS result
            FROM pg_proc AS proc
            JOIN pg_namespace AS namespace ON namespace.oid = proc.pronamespace
            WHERE namespace.nspname = current_schema()
              AND proc.proname = :function_name
            """
        ),
        {"function_name": name},
    ).mappings().all()
    if len(rows) != 1 or rows[0]["arguments"] != arguments or rows[0]["result"] != result:
        raise SchemaVerificationError(f"{name} is not the reviewed function")


def _require_trigger(connection, name: str, table: str, definition: str) -> None:  # type: ignore[no-untyped-def]
    row = connection.execute(
        text(
            """
            SELECT namespace.nspname AS schema_name, pg_get_triggerdef(tg.oid) AS definition
            FROM pg_trigger AS tg
            JOIN pg_class AS relation ON relation.oid = tg.tgrelid
            JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
            WHERE namespace.nspname = current_schema()
              AND relation.relname = :table_name
              AND tg.tgname = :trigger_name
              AND NOT tg.tgisinternal
            """
        ),
        {"table_name": table, "trigger_name": name},
    ).mappings().one_or_none()
    found = None
    if row is not None:
        found = row["definition"].replace(f" ON {row['schema_name']}.", " ON ")
    if found is None or _normalize(found) != _normalize(definition):
        raise SchemaVerificationError(f"{name} is not the reviewed trigger")


def _require_realtime_trigger(connection, name: str, table: str) -> None:  # type: ignore[no-untyped-def]
    row = connection.execute(
        text(
            """
            SELECT proc.proname
            FROM pg_trigger AS trigger_row
            JOIN pg_class AS relation ON relation.oid = trigger_row.tgrelid
            JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
            JOIN pg_proc AS proc ON proc.oid = trigger_row.tgfoid
            WHERE namespace.nspname = current_schema()
              AND relation.relname = :table_name
              AND trigger_row.tgname = :trigger_name
              AND NOT trigger_row.tgisinternal
            """
        ),
        {"table_name": table, "trigger_name": name},
    ).scalar_one_or_none()
    if row != "cadensy_notify_trip_change":
        raise SchemaVerificationError(f"{name} is not the reviewed realtime trigger")


def _verify_v2_catalog(connection, *, cw07: bool = False) -> None:  # type: ignore[no-untyped-def]
    for table, column, data_type, length, nullable, default in REQUIRED_COLUMNS:
        _require_column(connection, table, column, data_type, length, nullable, default)
    for table, name, definition in REQUIRED_CONSTRAINTS:
        _require_constraint(connection, table, name, definition)
    for index_name, table, columns, predicate in REQUIRED_PARTIAL_INDEXES:
        _require_partial_index(connection, index_name, table, columns, predicate)
    for name, arguments, result in REQUIRED_FUNCTIONS:
        _require_function(connection, name, arguments, result)
    for name, table, definition in (CW07_REQUIRED_TRIGGERS if cw07 else REQUIRED_TRIGGERS):
        _require_trigger(connection, name, table, definition)
    realtime_triggers = (
        row for row in REALTIME_TRIGGER_TABLES
        if not (cw07 and row[1] == "mutation_idempotency")
    )
    for name, table in realtime_triggers:
        _require_realtime_trigger(connection, name, table)


def verify(engine, *, expected_head: str = PR06B_HEAD) -> None:  # type: ignore[no-untyped-def]
    """Verify revision and catalog facts whose absence would make release unsafe."""

    _assert_v2_revision_chain()
    with engine.connect() as connection:
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
        if revision != expected_head:
            raise SchemaVerificationError(
                f"expected Alembic revision {expected_head}, found {revision or 'none'}"
            )
        missing = [
            table
            for table in REQUIRED_TABLES
            if connection.execute(text("SELECT to_regclass(:table_name)"), {"table_name": table}).scalar_one() is None
        ]
        if missing:
            raise SchemaVerificationError(f"missing required PR-06B tables: {', '.join(missing)}")
        retired_tables = [
            table
            for table in RETIRED_TABLES
            if connection.execute(text("SELECT to_regclass(:table_name)"), {"table_name": table}).scalar_one()
            is not None
        ]
        if retired_tables:
            raise SchemaVerificationError(
                f"retired v0.4.0 tables remain: {', '.join(retired_tables)}"
            )
        retired_columns = [
            f"{table}.{column}"
            for table, column in RETIRED_COLUMNS
            if connection.execute(
                text(
                    "SELECT 1 FROM information_schema.columns "
                    "WHERE table_schema = current_schema() "
                    "AND table_name = :table_name AND column_name = :column_name"
                ),
                {"table_name": table, "column_name": column},
            ).scalar_one_or_none()
            is not None
        ]
        if retired_columns:
            raise SchemaVerificationError(
                f"retired v0.4.0 columns remain: {', '.join(retired_columns)}"
            )
        index = connection.execute(
            text(
                """
                SELECT index_data.indisunique, index_data.indisvalid, index_data.indisready,
                       index_data.indnkeyatts,
                       coalesce(pg_get_expr(index_data.indpred, index_data.indrelid), '') AS predicate,
                       array_agg(attribute.attname ORDER BY index_key.ordinality)
                           FILTER (WHERE index_key.ordinality <= index_data.indnkeyatts) AS columns,
                       bool_or(index_key.ordinality <= index_data.indnkeyatts AND index_key.attnum = 0)
                           AS has_expression_key
                FROM pg_index AS index_data
                JOIN pg_class AS index_class ON index_class.oid = index_data.indexrelid
                JOIN pg_namespace AS index_namespace ON index_namespace.oid = index_class.relnamespace
                LEFT JOIN unnest(index_data.indkey) WITH ORDINALITY AS index_key(attnum, ordinality) ON TRUE
                LEFT JOIN pg_attribute AS attribute
                  ON attribute.attrelid = index_data.indrelid AND attribute.attnum = index_key.attnum
                WHERE index_namespace.nspname = current_schema()
                  AND index_class.relname = :index_name
                  AND index_data.indrelid = 'trip_membership'::regclass
                GROUP BY index_data.indisunique, index_data.indisvalid, index_data.indisready,
                         index_data.indnkeyatts, index_data.indpred, index_data.indrelid
                """
            ),
            {"index_name": ACTIVE_ACCOUNT_INDEX},
        ).mappings().one_or_none()
        expected_predicate = "((user_id IS NOT NULL) AND ((status)::text <> 'removed'::text))"
        if (
            index is None
            or not index["indisunique"]
            or not index["indisvalid"]
            or not index["indisready"]
            or index["indnkeyatts"] != 2
            or tuple(index["columns"] or ()) != ("trip_id", "user_id")
            or index["has_expression_key"]
            or _normalize(index["predicate"]) != _normalize(expected_predicate)
        ):
            raise SchemaVerificationError("active-account index is not the reviewed valid PR-06B definition")
        dedup_index = connection.execute(
            text(
                """
                SELECT index_data.indisunique, index_data.indisvalid, index_data.indisready,
                       index_data.indnkeyatts,
                       coalesce(pg_get_expr(index_data.indpred, index_data.indrelid), '') AS predicate,
                       array_agg(attribute.attname ORDER BY index_key.ordinality)
                           FILTER (WHERE index_key.ordinality <= index_data.indnkeyatts) AS columns,
                       bool_or(index_key.ordinality <= index_data.indnkeyatts AND index_key.attnum = 0)
                           AS has_expression_key
                FROM pg_index AS index_data
                JOIN pg_class AS index_class ON index_class.oid = index_data.indexrelid
                JOIN pg_namespace AS index_namespace ON index_namespace.oid = index_class.relnamespace
                LEFT JOIN unnest(index_data.indkey) WITH ORDINALITY AS index_key(attnum, ordinality) ON TRUE
                LEFT JOIN pg_attribute AS attribute
                  ON attribute.attrelid = index_data.indrelid AND attribute.attnum = index_key.attnum
                WHERE index_namespace.nspname = current_schema()
                  AND index_class.relname = :index_name
                  AND index_data.indrelid = 'activation_event'::regclass
                GROUP BY index_data.indisunique, index_data.indisvalid, index_data.indisready,
                         index_data.indnkeyatts, index_data.indpred, index_data.indrelid
                """
            ),
            {"index_name": ACTIVATION_DEDUP_INDEX},
        ).mappings().one_or_none()
        if (
            dedup_index is None
            or not dedup_index["indisunique"]
            or not dedup_index["indisvalid"]
            or not dedup_index["indisready"]
            or dedup_index["indnkeyatts"] != 1
            or tuple(dedup_index["columns"] or ()) != ("dedup_key",)
            or dedup_index["has_expression_key"]
            or _normalize(dedup_index["predicate"]) != ""
        ):
            raise SchemaVerificationError(
                "activation_event dedup_key unique index is not the reviewed definition"
            )
        _verify_v2_catalog(connection, cw07=expected_head == CW07_HEAD)
        if expected_head == CW07_HEAD:
            _require_column(
                connection,
                "final_plan_approval",
                "bound_plan_id",
                "character varying",
                32,
                "YES",
                None,
            )
            _require_constraint(
                connection,
                "final_plan_approval",
                "fk_final_plan_approval_bound_plan_trip",
                "FOREIGN KEY (bound_plan_id, trip_id) REFERENCES plan(id, trip_id) ON DELETE CASCADE",
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-head", default=PR06B_HEAD)
    args = parser.parse_args()
    if args.expected_head not in {PR06B_HEAD, CW07_HEAD}:
        raise SystemExit("schema verifier only accepts reviewed V040 or CW-07 heads")
    engine = create_engine(_database_url(), poolclass=NullPool)
    try:
        verify(engine, expected_head=args.expected_head)
    except SchemaVerificationError as error:
        raise SystemExit(f"PR-06B schema verification failed: {error}") from error
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
