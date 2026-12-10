"""Phase B PostgreSQL realtime invalidation triggers.

Revision ID: d4e5f6a7b8c9
Revises: a2c1e7d9f204
Create Date: 2026-12-09 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

from app.realtime.notifications import REALTIME_NOTIFICATION_DDL


revision: str = "d4e5f6a7b8c9"
down_revision: str | Sequence[str] | None = "a2c1e7d9f204"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(REALTIME_NOTIFICATION_DDL)


def downgrade() -> None:
    for table, trigger in (
        ("update_notice", "cadensy_realtime_update_notice"),
        ("proposal_decision", "cadensy_realtime_proposal_decision"),
        ("change_proposal", "cadensy_realtime_change_proposal"),
        ("vote", "cadensy_realtime_vote"),
        ("decision_round", "cadensy_realtime_decision_round"),
        ("plan_change", "cadensy_realtime_plan_change"),
        ("plan_item_comment", "cadensy_realtime_plan_item_comment"),
        ("trip_plan_change_seen", "cadensy_realtime_plan_change_seen"),
        ("plan_item_change_request", "cadensy_realtime_change_request"),
        ("item_approval", "cadensy_realtime_item_approval"),
        ("plan_item", "cadensy_realtime_plan_item"),
        ("mutation_idempotency", "cadensy_realtime_mutation_idempotency"),
        ("plan", "cadensy_realtime_plan"),
        ("member_constraint_private", "cadensy_realtime_member_constraint_private"),
        ("member_constraint", "cadensy_realtime_member_constraint"),
        ("preference", "cadensy_realtime_preference"),
        ("final_plan_approval", "cadensy_realtime_final_plan_approval"),
        ("invite_link", "cadensy_realtime_invite_link"),
        ("trip_membership", "cadensy_realtime_trip_membership"),
        ("trip", "cadensy_realtime_trip"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS cadensy_notify_trip_change()")
