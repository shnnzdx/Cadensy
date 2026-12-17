"""Add durable initial planning runs and request aliases."""
from alembic import op
import sqlalchemy as sa

revision = 'c04c20261218'
down_revision = 'e04b20261217'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('planning_generation_run',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('trip_id', sa.String(32), sa.ForeignKey('trip.id', ondelete='CASCADE'), nullable=False),
        sa.Column('actor_id', sa.String(32), sa.ForeignKey('trip_membership.id'), nullable=False),
        sa.Column('retry_of_id', sa.String(32)),
        sa.Column('attempt_number', sa.Integer(), nullable=False),
        sa.Column('runtime', sa.String(16), nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False),
        sa.Column('plan_id', sa.String(32)),
        sa.Column('facts_revision', sa.BigInteger(), nullable=False),
        sa.Column('state', sa.String(16), nullable=False),
        sa.Column('phase', sa.String(24), nullable=False),
        sa.Column('version', sa.BigInteger(), nullable=False),
        sa.Column('fence', sa.BigInteger(), nullable=False),
        sa.Column('owner', sa.String(32)),
        sa.Column('lease_until', sa.DateTime(timezone=True)),
        sa.Column('cancel_requested', sa.Boolean(), nullable=False),
        sa.Column('queue_deadline', sa.DateTime(timezone=True), nullable=False),
        sa.Column('execution_deadline', sa.DateTime(timezone=True)),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('finished_at', sa.DateTime(timezone=True)),
        sa.Column('reason', sa.String(40)),
        sa.Column('published_plan_id', sa.String(32), sa.ForeignKey('plan.id')),
        sa.Column('disclosures', sa.JSON()),
        sa.Column('metrics', sa.JSON()),
        sa.CheckConstraint("state IN ('queued','running','publishing','succeeded','blocked','cancelled','failed','interrupted','timed_out')", name='ck_generation_state'))
    op.create_index('uq_generation_active_trip', 'planning_generation_run', ['trip_id'], unique=True,
                    postgresql_where=sa.text("state IN ('queued','running','publishing')"))
    op.create_index('ix_generation_claim', 'planning_generation_run', ['state', 'created_at'])
    op.create_table('planning_generation_key',
        sa.Column('id', sa.String(32), primary_key=True),
        sa.Column('trip_id', sa.String(32), sa.ForeignKey('trip.id', ondelete='CASCADE'), nullable=False),
        sa.Column('actor_id', sa.String(32), sa.ForeignKey('trip_membership.id'), nullable=False),
        sa.Column('key', sa.String(128), nullable=False),
        sa.Column('operation', sa.String(40), nullable=False),
        sa.Column('run_id', sa.String(32), sa.ForeignKey('planning_generation_run.id', ondelete='CASCADE'), nullable=False),
        sa.UniqueConstraint('trip_id', 'actor_id', 'key', name='uq_generation_request_key'))
    # NOTIFY is delivered by PostgreSQL only after the transaction commits.
    op.execute("""CREATE FUNCTION cadensy_notify_generation() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
      PERFORM pg_notify('cadensy_trip_change',
        json_build_object('trip_id', NEW.trip_id, 'scopes', json_build_array('generation'))::text);
      RETURN NULL;
    END; $$""")
    op.execute("""CREATE TRIGGER cadensy_realtime_generation_insert AFTER INSERT ON planning_generation_run
      FOR EACH ROW EXECUTE FUNCTION cadensy_notify_generation()""")
    op.execute("""CREATE TRIGGER cadensy_realtime_generation_update AFTER UPDATE ON planning_generation_run
      FOR EACH ROW WHEN (OLD.version IS DISTINCT FROM NEW.version) EXECUTE FUNCTION cadensy_notify_generation()""")


def downgrade():
    op.execute('DROP TRIGGER cadensy_realtime_generation_update ON planning_generation_run')
    op.execute('DROP TRIGGER cadensy_realtime_generation_insert ON planning_generation_run')
    op.execute('DROP FUNCTION cadensy_notify_generation()')
    op.drop_table('planning_generation_key')
    op.drop_table('planning_generation_run')
