"""CW-01 independent TimeCard and ActivityCard persistence foundation.

Revision ID: aa1c0d1e0001
Revises: e5f6a7b8c9d0
Create Date: 2026-12-14

The data backfill is one-way: existing PlanItem identity and all of its
relations remain in place as ActivityCards; one independent TimeCard is
created for each legacy item in the deterministic legacy display order.  No
TimeCard-to-PlanItem foreign key is created.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op
from fractional_indexing import generate_n_keys_between

from app.db.itinerary_revision_trigger import (
    FUNCTION_CADENSY_PLAN_ITEM_BUMP,
    FUNCTION_CADENSY_TIME_CARD_BUMP,
    FUNCTION_CADENSY_TIME_CARD_LOCK_TRIP,
    TRIGGER_PLAN_ITEM_BUMP,
    TRIGGER_TIME_CARD_BUMP,
    TRIGGER_TIME_CARD_LOCK,
)
from app.realtime.notifications import REALTIME_NOTIFICATION_DDL


revision: str = "aa1c0d1e0001"
down_revision: str | Sequence[str] | None = "e5f6a7b8c9d0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_REALTIME_FUNCTION_CW01 = """
CREATE OR REPLACE FUNCTION cadensy_notify_trip_change()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    trip_id_value text;
    source_id text;
    row_data jsonb;
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_data := to_jsonb(OLD);
    ELSE
        row_data := to_jsonb(NEW);
    END IF;
    CASE TG_TABLE_NAME
        WHEN 'trip' THEN trip_id_value := row_data ->> 'id';
        WHEN 'trip_membership', 'invite_link', 'final_plan_approval',
             'plan', 'mutation_idempotency', 'trip_plan_change_seen', 'update_notice' THEN
            trip_id_value := row_data ->> 'trip_id';
        WHEN 'preference', 'member_constraint' THEN
            source_id := row_data ->> 'trip_membership_id';
            SELECT trip_id INTO trip_id_value FROM trip_membership WHERE id = source_id;
        WHEN 'member_constraint_private' THEN
            source_id := row_data ->> 'constraint_id';
            SELECT membership.trip_id INTO trip_id_value FROM member_constraint constraint_row
            JOIN trip_membership membership ON membership.id = constraint_row.trip_membership_id
            WHERE constraint_row.id = source_id;
        WHEN 'plan_item', 'plan_change', 'time_card' THEN
            source_id := row_data ->> 'plan_id';
            SELECT trip_id INTO trip_id_value FROM plan WHERE id = source_id;
        WHEN 'item_approval', 'plan_item_change_request', 'plan_item_comment' THEN
            source_id := row_data ->> 'plan_item_id';
            SELECT plan.trip_id INTO trip_id_value FROM plan_item item JOIN plan ON plan.id = item.plan_id
            WHERE item.id = source_id;
    END CASE;
    IF trip_id_value IS NOT NULL THEN
        PERFORM pg_notify('cadensy_trip_change',
            json_build_object('trip_id', trip_id_value, 'scopes', json_build_array('trip'))::text);
    END IF;
    RETURN NULL;
END;
$$;
"""


_FUNCTION_PLAN_ITEM_BUMP_CW01 = """
CREATE OR REPLACE FUNCTION cadensy_plan_item_bump_itinerary()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
DECLARE content_changed boolean; v_old text; v_new text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    PERFORM cadensy_bump_one_plan(OLD.plan_id); RETURN OLD;
  ELSIF TG_OP = 'INSERT' THEN
    PERFORM cadensy_bump_one_plan(NEW.plan_id); RETURN NEW;
  ELSIF TG_OP = 'UPDATE' THEN
    content_changed := OLD.day_index IS DISTINCT FROM NEW.day_index
      OR OLD.day_date IS DISTINCT FROM NEW.day_date
      OR OLD.position_key IS DISTINCT FROM NEW.position_key
      OR OLD.start_hour IS DISTINCT FROM NEW.start_hour
      OR OLD.duration_min IS DISTINCT FROM NEW.duration_min
      OR OLD.title IS DISTINCT FROM NEW.title
      OR OLD.local_title IS DISTINCT FROM NEW.local_title
      OR OLD.place IS DISTINCT FROM NEW.place
      OR OLD.price_per_person IS DISTINCT FROM NEW.price_per_person
      OR OLD.tags::jsonb IS DISTINCT FROM NEW.tags::jsonb
      OR OLD.dietary_tags::jsonb IS DISTINCT FROM NEW.dietary_tags::jsonb
      OR OLD.is_meal IS DISTINCT FROM NEW.is_meal
      OR OLD.lat IS DISTINCT FROM NEW.lat OR OLD.lng IS DISTINCT FROM NEW.lng
      OR OLD.photo_url IS DISTINCT FROM NEW.photo_url
      OR (OLD.settledness IS DISTINCT FROM NEW.settledness
          AND (OLD.settledness IN ('booked', 'removed') OR NEW.settledness IN ('booked', 'removed')));
    IF OLD.plan_id IS DISTINCT FROM NEW.plan_id THEN
      PERFORM cadensy_bump_plans(ARRAY[OLD.plan_id, NEW.plan_id]);
    ELSIF content_changed THEN PERFORM cadensy_bump_one_plan(NEW.plan_id); END IF;
    RETURN NEW;
  END IF;
  RETURN NULL;
END;
$fn$;
"""


_FUNCTION_TIME_CARD_BUMP = """
CREATE OR REPLACE FUNCTION cadensy_time_card_bump_itinerary()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN PERFORM cadensy_bump_one_plan(OLD.plan_id); RETURN OLD; END IF;
  IF TG_OP = 'INSERT' THEN PERFORM cadensy_bump_one_plan(NEW.plan_id); RETURN NEW; END IF;
  IF OLD.plan_id IS DISTINCT FROM NEW.plan_id THEN
    PERFORM cadensy_bump_plans(ARRAY[OLD.plan_id, NEW.plan_id]);
  ELSIF OLD.day_index IS DISTINCT FROM NEW.day_index
     OR OLD.day_date IS DISTINCT FROM NEW.day_date
     OR OLD.time_value IS DISTINCT FROM NEW.time_value
     OR OLD.position_key IS DISTINCT FROM NEW.position_key THEN
    PERFORM cadensy_bump_one_plan(NEW.plan_id);
  END IF;
  RETURN NEW;
END;
$fn$;
"""


def upgrade() -> None:
    op.add_column(
        "plan",
        sa.Column(
            "workspace_cards_initialized",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column("plan_item", sa.Column("position_key", sa.String(255, collation="C"), nullable=True))
    op.add_column("plan_item", sa.Column("card_version", sa.BigInteger(), nullable=False, server_default=sa.text("1")))
    op.create_table(
        "time_card",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("plan_id", sa.String(32), sa.ForeignKey("plan.id", ondelete="CASCADE"), nullable=False),
        sa.Column("day_index", sa.Integer(), nullable=False),
        sa.Column("day_date", sa.Date(), nullable=False),
        sa.Column("time_value", sa.Float(), nullable=False),
        sa.Column("position_key", sa.String(255, collation="C"), nullable=False),
        sa.Column("card_version", sa.BigInteger(), nullable=False, server_default=sa.text("1")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("plan_id", "day_date", "position_key", name="uq_time_card_plan_day_position"),
    )
    op.create_index("ix_time_card_plan_day_position", "time_card", ["plan_id", "day_date", "position_key"])

    conn = op.get_bind()
    rows = conn.execute(sa.text("""
        SELECT id, plan_id, day_index, day_date, start_hour, settledness
        FROM plan_item
        ORDER BY plan_id, day_date, day_index, start_hour, id
    """)).mappings().all()
    by_day: dict[tuple[str, object, int], list[dict]] = defaultdict(list)
    for row in rows:
        by_day[(row["plan_id"], row["day_date"], row["day_index"])].append(dict(row))
    now = datetime.now(timezone.utc)
    for day_rows in by_day.values():
        for row, key in zip(day_rows, generate_n_keys_between(None, None, len(day_rows)), strict=True):
            conn.execute(sa.text("UPDATE plan_item SET position_key = :key WHERE id = :id"), {"key": key, "id": row["id"]})
            if row["settledness"] == "removed":
                continue
            conn.execute(sa.text("""
                INSERT INTO time_card (id, plan_id, day_index, day_date, time_value, position_key, card_version, created_at)
                VALUES (:id, :plan_id, :day_index, :day_date, :time_value, :position_key, 1, :created_at)
            """), {"id": uuid.uuid4().hex, "plan_id": row["plan_id"], "day_index": row["day_index"], "day_date": row["day_date"], "time_value": row["start_hour"], "position_key": key, "created_at": now})
    # Existing plans have been considered exactly once, including valid
    # zero-card plans.  Later writers publish only their explicit new cards.
    conn.execute(sa.text("UPDATE plan SET workspace_cards_initialized = true"))
    op.alter_column("plan_item", "position_key", nullable=False)
    op.create_index("ux_plan_item_activity_position", "plan_item", ["plan_id", "day_date", "position_key"], unique=True)

    op.execute("DROP TRIGGER IF EXISTS cadensy_plan_item_bump_trg ON plan_item")
    op.execute(FUNCTION_CADENSY_PLAN_ITEM_BUMP)
    op.execute(TRIGGER_PLAN_ITEM_BUMP)
    op.execute(FUNCTION_CADENSY_TIME_CARD_LOCK_TRIP)
    op.execute(FUNCTION_CADENSY_TIME_CARD_BUMP)
    op.execute(TRIGGER_TIME_CARD_LOCK)
    op.execute(TRIGGER_TIME_CARD_BUMP)
    op.execute(REALTIME_NOTIFICATION_DDL)


def downgrade() -> None:
    raise NotImplementedError(
        "CW-01 is intentionally forward-only: dropping independent cards or "
        "restoring the historical trigger/realtime definitions would lose data."
    )
