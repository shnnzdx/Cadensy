"""Database DDL shared by the Phase B migration and disposable PostgreSQL tests."""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine


REALTIME_CHANNEL = "cadensy_trip_change"

# The payload is intentionally limited to a Trip identifier and a coarse scope.
# Consumers always re-read the existing authorized REST resources; no private
# constraints, comments, actor identities, or itinerary contents cross NOTIFY.
REALTIME_NOTIFICATION_DDL = f"""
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
        WHEN 'item_approval', 'plan_item_change_request', 'plan_item_comment',
             'decision_round', 'change_proposal' THEN
            source_id := row_data ->> 'plan_item_id';
            SELECT plan.trip_id INTO trip_id_value
            FROM plan_item item JOIN plan ON plan.id = item.plan_id
            WHERE item.id = source_id;
        WHEN 'vote' THEN
            source_id := row_data ->> 'round_id';
            SELECT plan.trip_id INTO trip_id_value
            FROM decision_round round_row
            JOIN plan_item item ON item.id = round_row.plan_item_id
            JOIN plan ON plan.id = item.plan_id
            WHERE round_row.id = source_id;
        WHEN 'proposal_decision' THEN
            source_id := row_data ->> 'proposal_id';
            SELECT plan.trip_id INTO trip_id_value
            FROM change_proposal proposal
            JOIN plan_item item ON item.id = proposal.plan_item_id
            JOIN plan ON plan.id = item.plan_id
            WHERE proposal.id = source_id;
    END CASE;

    IF trip_id_value IS NOT NULL THEN
        PERFORM pg_notify('{REALTIME_CHANNEL}',
            json_build_object('trip_id', trip_id_value, 'scopes', json_build_array('trip'))::text
        );
    END IF;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS cadensy_realtime_trip ON trip;
DROP TRIGGER IF EXISTS cadensy_realtime_trip_membership ON trip_membership;
DROP TRIGGER IF EXISTS cadensy_realtime_invite_link ON invite_link;
DROP TRIGGER IF EXISTS cadensy_realtime_final_plan_approval ON final_plan_approval;
DROP TRIGGER IF EXISTS cadensy_realtime_preference ON preference;
DROP TRIGGER IF EXISTS cadensy_realtime_member_constraint ON member_constraint;
DROP TRIGGER IF EXISTS cadensy_realtime_member_constraint_private ON member_constraint_private;
DROP TRIGGER IF EXISTS cadensy_realtime_plan ON plan;
DROP TRIGGER IF EXISTS cadensy_realtime_mutation_idempotency ON mutation_idempotency;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_item ON plan_item;
DROP TRIGGER IF EXISTS cadensy_realtime_item_approval ON item_approval;
DROP TRIGGER IF EXISTS cadensy_realtime_change_request ON plan_item_change_request;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_change_seen ON trip_plan_change_seen;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_item_comment ON plan_item_comment;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_change ON plan_change;
DROP TRIGGER IF EXISTS cadensy_realtime_decision_round ON decision_round;
DROP TRIGGER IF EXISTS cadensy_realtime_vote ON vote;
DROP TRIGGER IF EXISTS cadensy_realtime_change_proposal ON change_proposal;
DROP TRIGGER IF EXISTS cadensy_realtime_proposal_decision ON proposal_decision;
DROP TRIGGER IF EXISTS cadensy_realtime_update_notice ON update_notice;

CREATE TRIGGER cadensy_realtime_trip AFTER INSERT OR UPDATE OR DELETE ON trip FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_trip_membership AFTER INSERT OR UPDATE OR DELETE ON trip_membership FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_invite_link AFTER INSERT OR UPDATE OR DELETE ON invite_link FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_final_plan_approval AFTER INSERT OR UPDATE OR DELETE ON final_plan_approval FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_preference AFTER INSERT OR UPDATE OR DELETE ON preference FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_member_constraint AFTER INSERT OR UPDATE OR DELETE ON member_constraint FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_member_constraint_private AFTER INSERT OR UPDATE OR DELETE ON member_constraint_private FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan AFTER INSERT OR UPDATE OR DELETE ON plan FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_mutation_idempotency AFTER INSERT OR UPDATE OR DELETE ON mutation_idempotency FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_item AFTER INSERT OR UPDATE OR DELETE ON plan_item FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_item_approval AFTER INSERT OR UPDATE OR DELETE ON item_approval FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_change_request AFTER INSERT OR UPDATE OR DELETE ON plan_item_change_request FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_change_seen AFTER INSERT OR UPDATE OR DELETE ON trip_plan_change_seen FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_item_comment AFTER INSERT OR UPDATE OR DELETE ON plan_item_comment FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_change AFTER INSERT OR UPDATE OR DELETE ON plan_change FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_decision_round AFTER INSERT OR UPDATE OR DELETE ON decision_round FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_vote AFTER INSERT OR UPDATE OR DELETE ON vote FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_change_proposal AFTER INSERT OR UPDATE OR DELETE ON change_proposal FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_proposal_decision AFTER INSERT OR UPDATE OR DELETE ON proposal_decision FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_update_notice AFTER INSERT OR UPDATE OR DELETE ON update_notice FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
"""


def install_realtime_notification_ddl(engine: Engine) -> None:
    """Install the same idempotent DDL used by the migration on a test database."""
    with engine.begin() as connection:
        connection.execute(text(REALTIME_NOTIFICATION_DDL))
