"""Scoped PostgreSQL invalidations and short-lived workspace presence.

Revision ID: b6c06f4e1a20
Revises: aa1c0d1e0001
Create Date: 2026-12-15 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.realtime.notifications_ddl import (
    CW06_DOWNGRADE_NOTIFICATION_DDL,
    CW06_NOTIFICATION_DDL,
)


revision: str = "b6c06f4e1a20"
down_revision: str | Sequence[str] | None = "aa1c0d1e0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_unique_constraint("uq_plan_id_trip", "plan", ["id", "trip_id"])
    op.create_table(
        "workspace_presence",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("trip_id", sa.String(length=32), nullable=False),
        sa.Column("membership_id", sa.String(length=32), nullable=False),
        sa.Column("plan_id", sa.String(length=32), nullable=False),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column("card_type", sa.String(length=16), nullable=False),
        sa.Column("card_id", sa.String(length=32), nullable=False),
        sa.Column("activity_kind", sa.String(length=16), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "card_type IN ('time', 'activity')",
            name="ck_workspace_presence_card_type",
        ),
        sa.CheckConstraint(
            "activity_kind IN ('editing', 'moving')",
            name="ck_workspace_presence_activity_kind",
        ),
        sa.ForeignKeyConstraint(
            ["membership_id", "trip_id"],
            ["trip_membership.id", "trip_membership.trip_id"],
            name="fk_workspace_presence_membership_trip",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id", "trip_id"],
            ["plan.id", "plan.trip_id"],
            name="fk_workspace_presence_plan_trip",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["trip_id"], ["trip.id"], name="fk_workspace_presence_trip", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_workspace_presence"),
        sa.UniqueConstraint(
            "trip_id",
            "membership_id",
            "session_id",
            name="uq_workspace_presence_session",
        ),
    )
    op.create_index(
        "ix_workspace_presence_trip_expiry",
        "workspace_presence",
        ["trip_id", "expires_at"],
    )
    op.create_index(
        "ix_workspace_presence_card_expiry",
        "workspace_presence",
        ["trip_id", "plan_id", "card_type", "card_id", "expires_at"],
    )
    op.execute(CW06_NOTIFICATION_DDL)


def downgrade() -> None:
    # Restore the pre-CW-06 broad-notification behavior before removing the
    # table whose trigger the scoped version installed.
    op.execute(CW06_DOWNGRADE_NOTIFICATION_DDL)
    op.drop_index("ix_workspace_presence_card_expiry", table_name="workspace_presence")
    op.drop_index("ix_workspace_presence_trip_expiry", table_name="workspace_presence")
    op.drop_table("workspace_presence")
    op.drop_constraint("uq_plan_id_trip", "plan", type_="unique")
