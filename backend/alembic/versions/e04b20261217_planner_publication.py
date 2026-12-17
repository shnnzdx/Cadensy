"""Add optional Planner publication evidence to existing plans and activities."""
from alembic import op
import sqlalchemy as sa

revision = 'e04b20261217'
down_revision = 'd31f07b4c82a'
branch_labels = None
depends_on = None


def upgrade():
    op.add_column('plan', sa.Column('planning_publication', sa.JSON(), nullable=True))
    op.add_column('plan_item', sa.Column('planning_evidence', sa.JSON(), nullable=True))
    op.add_column('plan_item', sa.Column('incoming_route', sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError('Planner evidence migration is forward-only')
