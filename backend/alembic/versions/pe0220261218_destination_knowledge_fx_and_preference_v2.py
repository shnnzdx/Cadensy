"""Add destination_knowledge, fx_rate, and Preference Slice 2 columns.

Linear migration from pe0120261217. Existing Preference decimal budget columns
(ideal_budget, maximum_budget) are preserved untouched without precision loss.
Historical preference rows keep interest_selections and
budget_conversion_snapshot as NULL.
"""

from alembic import op
import sqlalchemy as sa

revision = "pe0220261218"
down_revision = "pe0120261217"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "destination_knowledge",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("destination_key", sa.String(64), nullable=False, unique=True),
        sa.Column("canonical_name", sa.String(120), nullable=False),
        sa.Column("country_code", sa.String(8), nullable=False),
        sa.Column("catalog_version", sa.String(40), nullable=False),
        sa.Column("experience_catalog", sa.JSON(), nullable=False),
        sa.Column("budget_guide", sa.JSON(), nullable=True),
        sa.Column("as_of_date", sa.Date(), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_table(
        "fx_rate",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("base_currency", sa.String(8), nullable=False),
        sa.Column("quote_currency", sa.String(8), nullable=False),
        sa.Column("rate", sa.Numeric(18, 8), nullable=False),
        sa.Column("source_name", sa.String(120), nullable=False),
        sa.Column("source_url", sa.String(500), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("base_currency", "quote_currency", name="uq_fx_rate_pair"),
        sa.CheckConstraint("rate > 0", name="ck_fx_rate_positive"),
    )
    op.add_column(
        "preference",
        sa.Column("interest_selections", sa.JSON(), nullable=True),
    )
    op.add_column(
        "preference",
        sa.Column("budget_conversion_snapshot", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("preference", "budget_conversion_snapshot")
    op.drop_column("preference", "interest_selections")
    op.drop_table("fx_rate")
    op.drop_table("destination_knowledge")
