"""Frozen notification DDL for CW-06 and its Alembic upgrade.

Future schema changes must add a new versioned DDL constant and migration;
do not rewrite this contract after it has shipped.
"""

CW06_NOTIFICATION_DDL = """
CREATE OR REPLACE FUNCTION cadensy_notify_trip_change()
RETURNS trigger
LANGUAGE plpgsql
AS $$
DECLARE
    trip_id_value text;
    source_id text;
    row_data jsonb;
    scope_values text[] := ARRAY[]::text[];
BEGIN
    IF TG_OP = 'DELETE' THEN
        row_data := to_jsonb(OLD);
    ELSE
        row_data := to_jsonb(NEW);
    END IF;

    CASE TG_TABLE_NAME
        WHEN 'trip' THEN
            trip_id_value := row_data ->> 'id';
            scope_values := ARRAY['trip'];
        WHEN 'trip_membership', 'invite_link', 'preference', 'member_constraint' THEN
            IF TG_TABLE_NAME IN ('preference', 'member_constraint') THEN
                source_id := row_data ->> 'trip_membership_id';
                SELECT trip_id INTO trip_id_value
                FROM trip_membership WHERE id = source_id;
            ELSE
                trip_id_value := row_data ->> 'trip_id';
            END IF;
            scope_values := ARRAY['members'];
        WHEN 'member_constraint_private' THEN
            source_id := row_data ->> 'constraint_id';
            SELECT membership.trip_id INTO trip_id_value
            FROM member_constraint constraint_row
            JOIN trip_membership membership ON membership.id = constraint_row.trip_membership_id
            WHERE constraint_row.id = source_id;
            scope_values := ARRAY['members'];
        WHEN 'plan', 'plan_item', 'time_card' THEN
            IF TG_TABLE_NAME = 'plan' THEN
                trip_id_value := row_data ->> 'trip_id';
            ELSE
                source_id := row_data ->> 'plan_id';
                SELECT trip_id INTO trip_id_value FROM plan WHERE id = source_id;
            END IF;
            scope_values := ARRAY['workspace'];
        WHEN 'final_plan_approval', 'item_approval' THEN
            IF TG_TABLE_NAME = 'final_plan_approval' THEN
                trip_id_value := row_data ->> 'trip_id';
            ELSE
                source_id := row_data ->> 'plan_item_id';
                SELECT plan.trip_id INTO trip_id_value
                FROM plan_item item JOIN plan ON plan.id = item.plan_id
                WHERE item.id = source_id;
            END IF;
            scope_values := ARRAY['approvals'];
        WHEN 'plan_item_comment' THEN
            source_id := row_data ->> 'plan_item_id';
            SELECT plan.trip_id INTO trip_id_value
            FROM plan_item item JOIN plan ON plan.id = item.plan_id
            WHERE item.id = source_id;
            scope_values := ARRAY['comments'];
        WHEN 'plan_item_change_request' THEN
            source_id := row_data ->> 'plan_item_id';
            SELECT plan.trip_id INTO trip_id_value
            FROM plan_item item JOIN plan ON plan.id = item.plan_id
            WHERE item.id = source_id;
            scope_values := ARRAY['change_requests'];
        WHEN 'plan_change' THEN
            source_id := row_data ->> 'plan_id';
            SELECT trip_id INTO trip_id_value FROM plan WHERE id = source_id;
            scope_values := ARRAY['changes'];
        WHEN 'trip_plan_change_seen' THEN
            trip_id_value := row_data ->> 'trip_id';
            scope_values := ARRAY['changes'];
        WHEN 'update_notice' THEN
            trip_id_value := row_data ->> 'trip_id';
            scope_values := ARRAY['updates'];
        WHEN 'workspace_presence' THEN
            trip_id_value := row_data ->> 'trip_id';
            scope_values := ARRAY['presence'];
        ELSE
            -- Unknown writers with an explicit Trip foreign key invalidate
            -- broadly; a partial scope must never be interpreted as clean.
            trip_id_value := row_data ->> 'trip_id';
            scope_values := ARRAY['trip'];
    END CASE;

    IF trip_id_value IS NOT NULL AND cardinality(scope_values) > 0 THEN
        PERFORM pg_notify('cadensy_trip_change',
            json_build_object(
                'trip_id', trip_id_value,
                'scopes', scope_values
            )::text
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
DROP TRIGGER IF EXISTS cadensy_realtime_time_card ON time_card;
DROP TRIGGER IF EXISTS cadensy_realtime_item_approval ON item_approval;
DROP TRIGGER IF EXISTS cadensy_realtime_change_request ON plan_item_change_request;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_change_seen ON trip_plan_change_seen;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_item_comment ON plan_item_comment;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_change ON plan_change;
DROP TRIGGER IF EXISTS cadensy_realtime_update_notice ON update_notice;
DROP TRIGGER IF EXISTS cadensy_realtime_presence ON workspace_presence;

CREATE TRIGGER cadensy_realtime_trip AFTER INSERT OR UPDATE OR DELETE ON trip FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_trip_membership AFTER INSERT OR UPDATE OR DELETE ON trip_membership FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_invite_link AFTER INSERT OR UPDATE OR DELETE ON invite_link FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_final_plan_approval AFTER INSERT OR UPDATE OR DELETE ON final_plan_approval FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_preference AFTER INSERT OR UPDATE OR DELETE ON preference FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_member_constraint AFTER INSERT OR UPDATE OR DELETE ON member_constraint FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_member_constraint_private AFTER INSERT OR UPDATE OR DELETE ON member_constraint_private FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan AFTER INSERT OR UPDATE OR DELETE ON plan FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_item AFTER INSERT OR UPDATE OR DELETE ON plan_item FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_time_card AFTER INSERT OR UPDATE OR DELETE ON time_card FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_item_approval AFTER INSERT OR UPDATE OR DELETE ON item_approval FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_change_request AFTER INSERT OR UPDATE OR DELETE ON plan_item_change_request FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_change_seen AFTER INSERT OR UPDATE OR DELETE ON trip_plan_change_seen FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_item_comment AFTER INSERT OR UPDATE OR DELETE ON plan_item_comment FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_change AFTER INSERT OR UPDATE OR DELETE ON plan_change FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_update_notice AFTER INSERT OR UPDATE OR DELETE ON update_notice FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_presence AFTER INSERT OR UPDATE OR DELETE ON workspace_presence FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
"""


CW06_DOWNGRADE_NOTIFICATION_DDL = """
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
        WHEN 'plan_item', 'plan_change', 'time_card' THEN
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
DROP TRIGGER IF EXISTS cadensy_realtime_time_card ON time_card;
DROP TRIGGER IF EXISTS cadensy_realtime_item_approval ON item_approval;
DROP TRIGGER IF EXISTS cadensy_realtime_change_request ON plan_item_change_request;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_change_seen ON trip_plan_change_seen;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_item_comment ON plan_item_comment;
DROP TRIGGER IF EXISTS cadensy_realtime_plan_change ON plan_change;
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
CREATE TRIGGER cadensy_realtime_time_card AFTER INSERT OR UPDATE OR DELETE ON time_card FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_item_approval AFTER INSERT OR UPDATE OR DELETE ON item_approval FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_change_request AFTER INSERT OR UPDATE OR DELETE ON plan_item_change_request FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_change_seen AFTER INSERT OR UPDATE OR DELETE ON trip_plan_change_seen FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_item_comment AFTER INSERT OR UPDATE OR DELETE ON plan_item_comment FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_plan_change AFTER INSERT OR UPDATE OR DELETE ON plan_change FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
CREATE TRIGGER cadensy_realtime_update_notice AFTER INSERT OR UPDATE OR DELETE ON update_notice FOR EACH ROW EXECUTE FUNCTION cadensy_notify_trip_change();
"""
