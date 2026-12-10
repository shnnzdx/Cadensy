"""v0.4.0 lean schema cleanup: retire legacy decision tables and columns.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-12-10

Removes the retired v0.3.5 legacy decision tables (vote, proposal_decision,
decision_round, change_proposal) and their five obsolete columns
(plan_item.settled_at, plan_item.settled_by_round_id,
plan_change.source_round_id, plan_change.source_proposal_id,
update_notice.can_object), while preserving:

- Option C itinerary_revision trigger semantics (updated without settled_at);
- Realtime NOTIFY triggers for all 16 surviving trip-scoped tables;
- Trip.preferences_deadline and historical ActivationEvent CHECK constraints;
- All V2 item approvals, consensus_protected_at timestamps, conversations,
  memberships, final-plan approvals, and idempotency ledger rows.

Fail-closed data-disposition preflight:
- Always refuses if any unresolved decision_round (status='open') or
  change_proposal (status IN ('waiting_affected_members', 'escalated')) exists.
- Refuses if any historical rows exist in the 4 legacy tables or any plan_item
  has settledness='settled' / settled_at / settled_by_round_id unless
  CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL=1 is explicitly set after Owner
  review of production row counts.
"""

from __future__ import annotations

import os
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "e5f6a7b8c9d0"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_DISPOSAL_OPT_IN_ENV = "CADENSY_V040_ALLOW_LEGACY_DATA_DISPOSAL"
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})

_REALTIME_FUNCTION_V040 = """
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
        WHEN 'trip' THEN
            trip_id_value := row_data ->> 'id';
        WHEN 'trip_membership', 'invite_link', 'final_plan_approval',
             'plan', 'mutation_idempotency', 'trip_plan_change_seen', 'update_notice' THEN
            trip_id_value := row_data ->> 'trip_id';
        WHEN 'preference', 'member_constraint' THEN
            source_id := row_data ->> 'trip_membership_id';
            SELECT trip_id INTO trip_id_value FROM trip_membership WHERE id = source_id;
        WHEN 'member_constraint_private' THEN
            source_id := row_data ->> 'constraint_id';
            SELECT membership.trip_id INTO trip_id_value
            FROM member_constraint constraint_row
            JOIN trip_membership membership ON membership.id = constraint_row.trip_membership_id
            WHERE constraint_row.id = source_id;
        WHEN 'plan_item', 'plan_change' THEN
            source_id := row_data ->> 'plan_id';
            SELECT trip_id INTO trip_id_value FROM plan WHERE id = source_id;
        WHEN 'item_approval', 'plan_item_change_request', 'plan_item_comment' THEN
            source_id := row_data ->> 'plan_item_id';
            SELECT plan.trip_id INTO trip_id_value
            FROM plan_item item JOIN plan ON plan.id = item.plan_id
            WHERE item.id = source_id;
    END CASE;

    IF trip_id_value IS NOT NULL THEN
        PERFORM pg_notify('cadensy_trip_change',
            json_build_object('trip_id', trip_id_value, 'scopes', json_build_array('trip'))::text
        );
    END IF;
    RETURN NULL;
END;
$$;
"""

_FUNCTION_CADENSY_PLAN_ITEM_BUMP_V040 = """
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
                OLD.settledness IN ('booked', 'removed')
                OR NEW.settledness IN ('booked', 'removed')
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
"""

_TRIGGER_PLAN_ITEM_BUMP_V040 = """
CREATE TRIGGER cadensy_plan_item_bump_trg
AFTER INSERT OR DELETE OR UPDATE OF plan_id, day_index, day_date, start_hour,
  duration_min, title, local_title, place, price_per_person, tags, dietary_tags,
  is_meal, lat, lng, photo_url, settledness
ON plan_item
FOR EACH ROW
EXECUTE PROCEDURE cadensy_plan_item_bump_itinerary()
"""


def _preflight_legacy_data_disposition(conn: sa.Connection) -> None:
    """Fail closed on unresolved legacy decisions or unapproved legacy data."""

    open_rounds = int(
        conn.execute(
            sa.text("SELECT COUNT(*) FROM decision_round WHERE status = 'open'")
        ).scalar_one()
    )
    pending_proposals = int(
        conn.execute(
            sa.text(
                "SELECT COUNT(*) FROM change_proposal "
                "WHERE status IN ('waiting_affected_members', 'escalated')"
            )
        ).scalar_one()
    )
    if open_rounds > 0 or pending_proposals > 0:
        raise RuntimeError(
            "v0.4.0 migration blocked (fail-closed): unresolved legacy decisions exist "
            f"(open decision_round={open_rounds}, pending/escalated change_proposal={pending_proposals}). "
            "Resolve or close them before running this migration."
        )

    legacy_counts = {
        "vote": int(conn.execute(sa.text("SELECT COUNT(*) FROM vote")).scalar_one()),
        "proposal_decision": int(
            conn.execute(sa.text("SELECT COUNT(*) FROM proposal_decision")).scalar_one()
        ),
        "decision_round": int(
            conn.execute(sa.text("SELECT COUNT(*) FROM decision_round")).scalar_one()
        ),
        "change_proposal": int(
            conn.execute(sa.text("SELECT COUNT(*) FROM change_proposal")).scalar_one()
        ),
        "plan_item_settled": int(
            conn.execute(
                sa.text(
                    "SELECT COUNT(*) FROM plan_item "
                    "WHERE settledness = 'settled' "
                    "OR settled_at IS NOT NULL "
                    "OR settled_by_round_id IS NOT NULL"
                )
            ).scalar_one()
        ),
    }
    non_zero = {k: v for k, v in legacy_counts.items() if v > 0}
    if non_zero:
        allowed = os.getenv(_DISPOSAL_OPT_IN_ENV, "").strip().lower() in _TRUE_VALUES
        if not allowed:
            summary = ", ".join(f"{k}={v}" for k, v in sorted(non_zero.items()))
            raise RuntimeError(
                "v0.4.0 migration blocked (fail-closed): historical legacy rows/states exist "
                f"({summary}). Verify production row counts and set "
                f"{_DISPOSAL_OPT_IN_ENV}=1 only with explicit Owner authorization."
            )


def upgrade() -> None:
    conn = op.get_bind()
    _preflight_legacy_data_disposition(conn)

    # 1. Remove legacy realtime triggers and update cadensy_notify_trip_change().
    op.execute("DROP TRIGGER IF EXISTS cadensy_realtime_decision_round ON decision_round")
    op.execute("DROP TRIGGER IF EXISTS cadensy_realtime_vote ON vote")
    op.execute("DROP TRIGGER IF EXISTS cadensy_realtime_change_proposal ON change_proposal")
    op.execute("DROP TRIGGER IF EXISTS cadensy_realtime_proposal_decision ON proposal_decision")
    op.execute(_REALTIME_FUNCTION_V040)

    # 2. Update Option C trigger before dropping plan_item.settled_at.
    op.execute("DROP TRIGGER IF EXISTS cadensy_plan_item_bump_trg ON plan_item")
    op.execute(_FUNCTION_CADENSY_PLAN_ITEM_BUMP_V040)
    op.execute(_TRIGGER_PLAN_ITEM_BUMP_V040)

    # 3. Normalize legacy plan_item.settledness ('touched'/'settled' -> 'loose').
    #    Never clear an existing consensus_protected_at and never manufacture
    #    consensus_protected_at from historical 'settled' status.
    op.execute(
        "UPDATE plan_item SET settledness = 'loose' "
        "WHERE settledness IN ('touched', 'settled')"
    )

    # 4. Drop legacy decision_round immutability trigger/function.
    op.execute(
        "DROP TRIGGER IF EXISTS trg_pr06b1a_decision_round_electorate_count_immutable "
        "ON decision_round"
    )
    op.execute("DROP FUNCTION IF EXISTS pr06b1a_preserve_decision_round_electorate_count()")

    # 5. Drop the 4 legacy decision tables in FK-safe order (no CASCADE).
    op.drop_table("vote")
    op.drop_table("proposal_decision")
    op.drop_table("decision_round")
    op.drop_table("change_proposal")

    # 6. Drop the 5 legacy columns.
    op.drop_column("plan_item", "settled_at")
    op.drop_column("plan_item", "settled_by_round_id")
    op.drop_column("plan_change", "source_round_id")
    op.drop_column("plan_change", "source_proposal_id")
    op.drop_column("update_notice", "can_object")


def downgrade() -> None:
    raise NotImplementedError(
        "v0.4.0 schema cleanup migration e5f6a7b8c9d0 is intentionally one-way; "
        "restore from the pre-migration PostgreSQL snapshot to roll back."
    )
