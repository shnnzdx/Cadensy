"""A2 item approvals and lightweight collaboration state.

Revision ID: a2c1e7d9f204
Revises: c0b2f9e5a6d3
Create Date: 2026-12-09 00:00:00.000000
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "a2c1e7d9f204"
down_revision: str | Sequence[str] | None = "c0b2f9e5a6d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "plan_item",
        sa.Column("content_version", sa.BigInteger(), nullable=False, server_default=sa.text("1")),
    )
    op.add_column("plan_item", sa.Column("consensus_protected_at", sa.DateTime(timezone=True)))
    op.create_table(
        "item_approval",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("plan_item_id", sa.String(length=32), nullable=False),
        sa.Column("trip_membership_id", sa.String(length=32), nullable=False),
        sa.Column("item_content_version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["plan_item_id"], ["plan_item.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trip_membership_id"], ["trip_membership.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("plan_item_id", "trip_membership_id", name="uq_item_approval_item_member"),
    )
    op.create_index("ix_item_approval_item_version", "item_approval", ["plan_item_id", "item_content_version"])
    op.create_table(
        "plan_item_change_request",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("plan_item_id", sa.String(length=32), nullable=False),
        sa.Column("requested_by_membership_id", sa.String(length=32), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default=sa.text("'open'")),
        sa.Column("handled_by_membership_id", sa.String(length=32)),
        sa.Column("handled_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["plan_item_id"], ["plan_item.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["requested_by_membership_id"], ["trip_membership.id"]),
        sa.ForeignKeyConstraint(["handled_by_membership_id"], ["trip_membership.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "trip_plan_change_seen",
        sa.Column("id", sa.String(length=32), nullable=False),
        sa.Column("trip_id", sa.String(length=32), nullable=False),
        sa.Column("trip_membership_id", sa.String(length=32), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["trip_id"], ["trip.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trip_membership_id"], ["trip_membership.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("trip_id", "trip_membership_id", name="uq_trip_plan_change_seen_member"),
    )


def downgrade() -> None:
    op.drop_table("trip_plan_change_seen")
    op.drop_table("plan_item_change_request")
    op.drop_index("ix_item_approval_item_version", table_name="item_approval")
    op.drop_table("item_approval")
    op.drop_column("plan_item", "consensus_protected_at")
    op.drop_column("plan_item", "content_version")
