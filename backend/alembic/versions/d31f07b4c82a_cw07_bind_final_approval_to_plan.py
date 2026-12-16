"""Bind final-plan approvals to the Plan whose revision they approved.

Revision ID: d31f07b4c82a
Revises: b6c06f4e1a20
Create Date: 2026-12-16

Historical approvals remain unbound. Their Plan identity cannot be inferred
from itinerary_revision because different Plans may share the same revision.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "d31f07b4c82a"
down_revision: str | Sequence[str] | None = "b6c06f4e1a20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "final_plan_approval",
        sa.Column("bound_plan_id", sa.String(length=32), nullable=True),
    )
    op.create_foreign_key(
        "fk_final_plan_approval_bound_plan_trip",
        "final_plan_approval",
        "plan",
        ["bound_plan_id", "trip_id"],
        ["id", "trip_id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_final_plan_approval_bound_plan_trip",
        "final_plan_approval",
        type_="foreignkey",
    )
    op.drop_column("final_plan_approval", "bound_plan_id")
