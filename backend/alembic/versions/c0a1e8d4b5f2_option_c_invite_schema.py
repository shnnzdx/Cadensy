"""Option C invite schema, final-plan approval, and itinerary triggers.

Revision ID: c0a1e8d4b5f2
Revises: c8e1d4a90b27
Create Date: 2026-11-24 00:00:00.000000

Rev 1 requires the maintenance window. Scale the application to zero or
stop writes before this upgrade. The first statements are hard-coded
``SET LOCAL lock_timeout = '2s'`` and ``SET LOCAL statement_timeout = '60s'``.
It then locks, in this order, and holds the locks until commit:

1. ``LOCK TABLE trip IN ACCESS EXCLUSIVE MODE``
2. ``LOCK TABLE invite_link IN ACCESS EXCLUSIVE MODE``
3. ``LOCK TABLE plan IN ACCESS EXCLUSIVE MODE``

A concurrent old-app ``plan_item`` INSERT conflicts with these locks and can
deadlock with Rev 1. The 2 second ``lock_timeout`` aborts Rev 1; the
transaction rolls back cleanly. Do not run Rev 1 while the old application
is still writing.

Rev 1 does not revoke invites and does not create the one-active-invite index.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# Frozen v0.3.5 Option C itinerary_revision trigger DDL (decoupled from live app code).
_FUNCTION_STATEMENTS: tuple[str, ...] = (
    """
CREATE OR REPLACE FUNCTION cadensy_lock_trip_for_plan(p text)
RETURNS void
LANGUAGE plpgsql
AS $fn$
DECLARE
  v_trip text;
BEGIN
  SELECT trip_id INTO v_trip FROM plan WHERE id = p;
  IF v_trip IS NOT NULL THEN
    PERFORM 1 FROM trip WHERE id = v_trip FOR KEY SHARE;
  END IF;
END;
$fn$
""",
    """
CREATE OR REPLACE FUNCTION cadensy_plan_item_lock_trip()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
DECLARE
  v_old_trip text;
  v_new_trip text;
  v_first text;
  v_second text;
BEGIN
  IF TG_OP = 'INSERT' THEN
    PERFORM cadensy_lock_trip_for_plan(NEW.plan_id);
    RETURN NEW;
  END IF;
  IF TG_OP = 'UPDATE' THEN
    IF OLD.plan_id IS DISTINCT FROM NEW.plan_id THEN
      SELECT trip_id INTO v_old_trip FROM plan WHERE id = OLD.plan_id;
      SELECT trip_id INTO v_new_trip FROM plan WHERE id = NEW.plan_id;
      IF v_old_trip IS NOT NULL AND v_new_trip IS NOT NULL
         AND v_old_trip IS DISTINCT FROM v_new_trip THEN
        IF v_old_trip < v_new_trip THEN
          v_first := v_old_trip;
          v_second := v_new_trip;
        ELSE
          v_first := v_new_trip;
          v_second := v_old_trip;
        END IF;
        PERFORM 1 FROM trip WHERE id = v_first FOR KEY SHARE;
        PERFORM 1 FROM trip WHERE id = v_second FOR KEY SHARE;
      ELSIF v_new_trip IS NOT NULL THEN
        PERFORM 1 FROM trip WHERE id = v_new_trip FOR KEY SHARE;
      ELSIF v_old_trip IS NOT NULL THEN
        PERFORM 1 FROM trip WHERE id = v_old_trip FOR KEY SHARE;
      END IF;
    ELSE
      PERFORM cadensy_lock_trip_for_plan(NEW.plan_id);
    END IF;
    RETURN NEW;
  END IF;
  RETURN NEW;
END;
$fn$
""",
    """
CREATE OR REPLACE FUNCTION cadensy_plan_change_lock_trip()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
BEGIN
  PERFORM cadensy_lock_trip_for_plan(NEW.plan_id);
  RETURN NEW;
END;
$fn$
""",
    """
CREATE OR REPLACE FUNCTION cadensy_bump_one_plan(p text)
RETURNS void
LANGUAGE plpgsql
AS $fn$
BEGIN
  PERFORM 1 FROM trip WHERE id = (SELECT trip_id FROM plan WHERE id = p) FOR KEY SHARE;
  UPDATE plan SET itinerary_revision = itinerary_revision + 1 WHERE id = p;
END;
$fn$
""",
    """
CREATE OR REPLACE FUNCTION cadensy_bump_plans(plan_ids text[])
RETURNS void
LANGUAGE plpgsql
AS $fn$
DECLARE
  rec record;
BEGIN
  FOR rec IN
    SELECT DISTINCT pl.trip_id AS trip_id
    FROM plan AS pl
    WHERE pl.id = ANY(plan_ids)
      AND pl.trip_id IS NOT NULL
    ORDER BY pl.trip_id
  LOOP
    PERFORM 1 FROM trip WHERE id = rec.trip_id FOR KEY SHARE;
  END LOOP;
  FOR rec IN
    SELECT DISTINCT pl.id AS plan_id
    FROM plan AS pl
    WHERE pl.id = ANY(plan_ids)
    ORDER BY pl.id
  LOOP
    UPDATE plan SET itinerary_revision = itinerary_revision + 1 WHERE id = rec.plan_id;
  END LOOP;
END;
$fn$
""",
    """
CREATE OR REPLACE FUNCTION cadensy_plan_item_bump_itinerary()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
DECLARE
  content_changed boolean;
  v_old text;
  v_new text;
BEGIN
  IF TG_OP = 'DELETE' THEN
    v_old := OLD.plan_id;
    PERFORM cadensy_bump_one_plan(v_old);
    RETURN OLD;
  ELSIF TG_OP = 'INSERT' THEN
    v_new := NEW.plan_id;
    PERFORM cadensy_bump_one_plan(v_new);
    RETURN NEW;
  ELSIF TG_OP = 'UPDATE' THEN
    content_changed :=
         OLD.day_index IS DISTINCT FROM NEW.day_index
      OR OLD.day_date IS DISTINCT FROM NEW.day_date
      OR OLD.start_hour IS DISTINCT FROM NEW.start_hour
      OR OLD.duration_min IS DISTINCT FROM NEW.duration_min
      OR OLD.title IS DISTINCT FROM NEW.title
      OR OLD.local_title IS DISTINCT FROM NEW.local_title
      OR OLD.place IS DISTINCT FROM NEW.place
      OR OLD.price_per_person IS DISTINCT FROM NEW.price_per_person
      OR OLD.tags::jsonb IS DISTINCT FROM NEW.tags::jsonb
      OR OLD.dietary_tags::jsonb IS DISTINCT FROM NEW.dietary_tags::jsonb
      OR OLD.is_meal IS DISTINCT FROM NEW.is_meal
      OR OLD.lat IS DISTINCT FROM NEW.lat
      OR OLD.lng IS DISTINCT FROM NEW.lng
      OR OLD.photo_url IS DISTINCT FROM NEW.photo_url
      OR (
           OLD.settledness IS DISTINCT FROM NEW.settledness
           AND (
                OLD.settledness IN ('settled', 'booked', 'removed')
                OR NEW.settledness IN ('settled', 'booked', 'removed')
           )
         );
    IF OLD.plan_id IS DISTINCT FROM NEW.plan_id THEN
      PERFORM cadensy_bump_plans(ARRAY[OLD.plan_id, NEW.plan_id]);
    ELSIF content_changed THEN
      PERFORM cadensy_bump_one_plan(NEW.plan_id);
    END IF;
    RETURN NEW;
  END IF;
  RETURN NULL;
END;
$fn$
""",
)

_DROP_TRIGGER_PLAN_ITEM_LOCK = "DROP TRIGGER IF EXISTS cadensy_plan_item_lock_trip_trg ON plan_item"
_TRIGGER_PLAN_ITEM_LOCK = """
CREATE TRIGGER cadensy_plan_item_lock_trip_trg
BEFORE INSERT OR UPDATE OF plan_id ON plan_item
FOR EACH ROW
EXECUTE PROCEDURE cadensy_plan_item_lock_trip()
"""
_DROP_TRIGGER_PLAN_ITEM_BUMP = "DROP TRIGGER IF EXISTS cadensy_plan_item_bump_trg ON plan_item"
_TRIGGER_PLAN_ITEM_BUMP = """
CREATE TRIGGER cadensy_plan_item_bump_trg
AFTER INSERT OR DELETE OR UPDATE OF plan_id, day_index, day_date, start_hour,
  duration_min, title, local_title, place, price_per_person, tags, dietary_tags,
  is_meal, lat, lng, photo_url, settledness, settled_at
ON plan_item
FOR EACH ROW
EXECUTE PROCEDURE cadensy_plan_item_bump_itinerary()
"""
DROP_PLAN_CHANGE_TRIGGER = "DROP TRIGGER IF EXISTS cadensy_plan_change_lock_trip_trg ON plan_change"
_TRIGGER_PLAN_CHANGE_LOCK = """
CREATE TRIGGER cadensy_plan_change_lock_trip_trg
BEFORE INSERT ON plan_change
FOR EACH ROW
EXECUTE PROCEDURE cadensy_plan_change_lock_trip()
"""
DROP_PLAN_ITEM_TRIGGERS = (_DROP_TRIGGER_PLAN_ITEM_BUMP, _DROP_TRIGGER_PLAN_ITEM_LOCK)
DROP_FUNCTIONS = (
    "DROP FUNCTION IF EXISTS cadensy_plan_item_bump_itinerary()",
    "DROP FUNCTION IF EXISTS cadensy_bump_plans(text[])",
    "DROP FUNCTION IF EXISTS cadensy_bump_one_plan(text)",
    "DROP FUNCTION IF EXISTS cadensy_plan_change_lock_trip()",
    "DROP FUNCTION IF EXISTS cadensy_plan_item_lock_trip()",
    "DROP FUNCTION IF EXISTS cadensy_lock_trip_for_plan(text)",
)
INSTALL_STATEMENTS: tuple[str, ...] = (
    _FUNCTION_STATEMENTS
    + (
        _DROP_TRIGGER_PLAN_ITEM_LOCK,
        _TRIGGER_PLAN_ITEM_LOCK,
        _DROP_TRIGGER_PLAN_ITEM_BUMP,
        _TRIGGER_PLAN_ITEM_BUMP,
        DROP_PLAN_CHANGE_TRIGGER,
        _TRIGGER_PLAN_CHANGE_LOCK,
    )
)

revision: str = "c0a1e8d4b5f2"
down_revision: str | Sequence[str] | None = "c8e1d4a90b27"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _timeouts_and_locks() -> None:
    op.execute("SET LOCAL lock_timeout = '2s'")
    op.execute("SET LOCAL statement_timeout = '60s'")
    op.execute("LOCK TABLE trip IN ACCESS EXCLUSIVE MODE")
    op.execute("LOCK TABLE invite_link IN ACCESS EXCLUSIVE MODE")
    op.execute("LOCK TABLE plan IN ACCESS EXCLUSIVE MODE")


def upgrade() -> None:
    _timeouts_and_locks()
    op.add_column(
        "trip",
        sa.Column("first_invite_created_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "trip",
        sa.Column("invite_window_ends_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "trip",
        sa.Column("final_plan_approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("invite_link", sa.Column("token_scheme", sa.String(length=20), nullable=True))
    op.add_column("invite_link", sa.Column("key_id", sa.BigInteger(), nullable=True))
    op.add_column(
        "invite_link",
        sa.Column("creation_idempotency_key", sa.String(length=128), nullable=True),
    )
    op.create_check_constraint(
        "ck_invite_link_token_scheme",
        "invite_link",
        "token_scheme IS NULL OR token_scheme IN ('hmac_v1', 'legacy_random')",
    )
    op.create_check_constraint(
        "ck_invite_link_key_id_range",
        "invite_link",
        "key_id IS NULL OR (key_id >= 1 AND key_id <= 4294967295)",
    )
    op.create_check_constraint(
        "ck_invite_link_hmac_key_id",
        "invite_link",
        "token_scheme IS DISTINCT FROM 'hmac_v1' OR key_id IS NOT NULL",
    )
    op.create_index(
        "ux_invite_link_replace_idempotency",
        "invite_link",
        ["trip_id", "creation_idempotency_key"],
        unique=True,
        postgresql_where=sa.text("creation_idempotency_key IS NOT NULL"),
    )
    op.add_column(
        "plan",
        sa.Column(
            "itinerary_revision",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.create_check_constraint(
        "ck_plan_itinerary_revision_nonnegative",
        "plan",
        "itinerary_revision >= 0",
    )
    op.create_table(
        "final_plan_approval",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("trip_id", sa.String(length=32), nullable=False),
        sa.Column("membership_id", sa.String(length=32), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bound_itinerary_revision", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(["trip_id"], ["trip.id"], name="fk_final_plan_approval_trip", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["membership_id", "trip_id"],
            ["trip_membership.id", "trip_membership.trip_id"],
            name="fk_final_plan_approval_membership_same_trip",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "trip_id", "membership_id", name="uq_final_plan_approval_trip_membership"
        ),
    )
    op.create_table(
        "cadensy_invite_cleanup_marker",
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("completed_at", postgresql.TIMESTAMP(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("name"),
    )
    for statement in INSTALL_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    bind = op.get_bind()
    hmac_rows = bind.execute(
        sa.text("SELECT count(*) FROM invite_link WHERE token_scheme = 'hmac_v1'")
    ).scalar_one()
    approval_rows = bind.execute(
        sa.text("SELECT count(*) FROM final_plan_approval")
    ).scalar_one()
    if hmac_rows or approval_rows:
        reasons: list[str] = []
        if hmac_rows:
            reasons.append("hmac_v1 invite rows exist")
        if approval_rows:
            reasons.append("final_plan_approval rows exist")
        raise RuntimeError("Refusing Rev 1 downgrade: " + "; ".join(reasons))

    op.execute(DROP_PLAN_CHANGE_TRIGGER)
    for statement in DROP_PLAN_ITEM_TRIGGERS:
        op.execute(statement)
    for statement in DROP_FUNCTIONS:
        op.execute(statement)
    op.drop_table("cadensy_invite_cleanup_marker")
    op.drop_table("final_plan_approval")
    op.drop_constraint("ck_plan_itinerary_revision_nonnegative", "plan", type_="check")
    op.drop_column("plan", "itinerary_revision")
    op.drop_index("ux_invite_link_replace_idempotency", table_name="invite_link")
    op.drop_constraint("ck_invite_link_hmac_key_id", "invite_link", type_="check")
    op.drop_constraint("ck_invite_link_key_id_range", "invite_link", type_="check")
    op.drop_constraint("ck_invite_link_token_scheme", "invite_link", type_="check")
    op.drop_column("invite_link", "creation_idempotency_key")
    op.drop_column("invite_link", "key_id")
    op.drop_column("invite_link", "token_scheme")
    op.drop_column("trip", "final_plan_approved_at")
    op.drop_column("trip", "invite_window_ends_at")
    op.drop_column("trip", "first_invite_created_at")
