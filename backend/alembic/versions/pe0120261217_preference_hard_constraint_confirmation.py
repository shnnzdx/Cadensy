"""Add explicit hard-constraint confirmation columns to preference.

Historical rows remain NULL (unconfirmed/unknown) and are never backfilled as
'none'. Legacy visibility='organizer' rows remain untouched in the database for
auditability and are conservatively normalized to 'planning_only' on read paths.
"""

from alembic import op
import sqlalchemy as sa

revision = "pe0120261217"
down_revision = "c04c20261218"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "preference",
        sa.Column("hard_constraints_confirmation", sa.String(20), nullable=True),
    )
    op.add_column(
        "preference",
        sa.Column("hard_constraints_confirmed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_preference_hard_constraints_confirmation",
        "preference",
        "hard_constraints_confirmation IS NULL OR "
        "hard_constraints_confirmation IN ('none', 'specific')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_preference_hard_constraints_confirmation",
        "preference",
        type_="check",
    )
    op.drop_column("preference", "hard_constraints_confirmed_at")
    op.drop_column("preference", "hard_constraints_confirmation")
