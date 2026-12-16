# 4.9b database guards (FR-CHL-27, FR-CHL-4, FR-DATA-11, ED-14): what was assigned cannot be changed
# underneath the participant, even by a write that bypasses the service.
# - a trigger row starts PENDING and is decided once;
# - an assignment starts ASSIGNED and moves only along SRS §8.6 (ED-13 adds the withdraw edges); REWARDED,
#   REJECTED, EXPIRED and FAILED are terminal;
# - its owner, terms, draw and deadlines are immutable; accepted_at and the fee entry are written only by the
#   move out of ASSIGNED, and the reward entry once;
# - neither table loses a row (trigger and REVOKE).
# LAST, so it runs first in reverse (TD-42): the reverse refuses while any trigger or assignment exists.

from django.conf import settings as dj_settings
from django.db import migrations
from psycopg import sql

TABLES = ("challenges_challengetrigger", "challenges_challengeassignment")
TERMINAL = "('REWARDED', 'REJECTED', 'EXPIRED', 'FAILED')"

TRIGGER_FN = """
CREATE FUNCTION challenges_trigger_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'PENDING' THEN
            RAISE EXCEPTION 'a challenge trigger starts pending'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_trigger_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.state <> 'PENDING'
       OR (NEW.participant_id, NEW.festival_day, NEW.seq, NEW.attempt_id)
          IS DISTINCT FROM (OLD.participant_id, OLD.festival_day, OLD.seq, OLD.attempt_id) THEN
        RAISE EXCEPTION 'a challenge trigger is decided once and keeps its key'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_trigger_transition';
    END IF;
    RETURN NEW;
END;
$$
"""

ASSIGNMENT_FN = f"""
CREATE FUNCTION challenges_assignment_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'ASSIGNED' THEN
            RAISE EXCEPTION 'a challenge assignment starts as ASSIGNED'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_assignment_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF (NEW.ref, NEW.participant_id, NEW.definition_id, NEW.pool_version_id, NEW.definition_version,
        NEW.trigger_id, NEW.festival_day, NEW.terms_snapshot, NEW.candidate_ids, NEW.assigned_at,
        NEW.acceptance_deadline, NEW.completion_deadline)
       IS DISTINCT FROM
       (OLD.ref, OLD.participant_id, OLD.definition_id, OLD.pool_version_id, OLD.definition_version,
        OLD.trigger_id, OLD.festival_day, OLD.terms_snapshot, OLD.candidate_ids, OLD.assigned_at,
        OLD.acceptance_deadline, OLD.completion_deadline)
       OR (OLD.state <> 'ASSIGNED'
           AND (NEW.accepted_at, NEW.acceptance_fee_entry_id)
               IS DISTINCT FROM (OLD.accepted_at, OLD.acceptance_fee_entry_id))
       OR (OLD.state = 'REJECTED' AND NEW.rejected_after_accept IS DISTINCT FROM OLD.rejected_after_accept)
       OR (OLD.reward_entry_id IS NOT NULL AND NEW.reward_entry_id IS DISTINCT FROM OLD.reward_entry_id) THEN
        RAISE EXCEPTION 'the terms and deadlines of an assignment are frozen (FR-DATA-11, ED-14)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_assignment_terms_frozen';
    END IF;
    IF OLD.state IN {TERMINAL} AND (
        (NEW.state, NEW.accepted_at, NEW.acceptance_fee_entry_id, NEW.reward_entry_id, NEW.payment_id,
         NEW.payment_confirmed_at, NEW.registration_id, NEW.evidence_submitted_at, NEW.completed_at)
        IS DISTINCT FROM
        (OLD.state, OLD.accepted_at, OLD.acceptance_fee_entry_id, OLD.reward_entry_id, OLD.payment_id,
         OLD.payment_confirmed_at, OLD.registration_id, OLD.evidence_submitted_at, OLD.completed_at)
    ) THEN
        RAISE EXCEPTION 'a % assignment is final (FR-CHL-27)', OLD.state
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_assignment_terminal';
    END IF;
    IF NEW.state <> OLD.state AND NOT (
           (OLD.state = 'ASSIGNED'
                AND NEW.state IN ('PAYMENT_PENDING', 'COMPLETION_PENDING', 'REJECTED', 'EXPIRED'))
        OR (OLD.state = 'PAYMENT_PENDING' AND NEW.state IN ('COMPLETION_PENDING', 'REJECTED', 'FAILED'))
        OR (OLD.state = 'COMPLETION_PENDING'
                AND NEW.state IN ('UNDER_REVIEW', 'COMPLETED', 'REJECTED', 'FAILED'))
        OR (OLD.state = 'UNDER_REVIEW' AND NEW.state IN ('COMPLETED', 'FAILED'))
        OR (OLD.state = 'COMPLETED' AND NEW.state = 'REWARDED')
    ) THEN
        RAISE EXCEPTION 'a challenge assignment cannot move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_assignment_transition';
    END IF;
    RETURN NEW;
END;
$$
"""

NO_DELETE_FN = """
CREATE FUNCTION challenges_no_delete() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION '% keeps every row: % refused', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

FORWARD = [
    TRIGGER_FN,
    "CREATE TRIGGER challenges_trigger_guard BEFORE INSERT OR UPDATE ON challenges_challengetrigger "
    "FOR EACH ROW EXECUTE FUNCTION challenges_trigger_guard()",
    ASSIGNMENT_FN,
    "CREATE TRIGGER challenges_assignment_guard BEFORE INSERT OR UPDATE ON challenges_challengeassignment "
    "FOR EACH ROW EXECUTE FUNCTION challenges_assignment_guard()",
    NO_DELETE_FN,
    *(
        statement
        for table in TABLES
        for statement in (
            f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION challenges_no_delete()",
            f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
            "FOR EACH STATEMENT EXECUTE FUNCTION challenges_no_delete()",
        )
    ),
]

REVERSE = [
    *(
        statement
        for table in TABLES
        for statement in (
            f"DROP TRIGGER {table}_no_truncate ON {table}",
            f"DROP TRIGGER {table}_no_delete ON {table}",
        )
    ),
    "DROP FUNCTION challenges_no_delete()",
    "DROP TRIGGER challenges_assignment_guard ON challenges_challengeassignment",
    "DROP FUNCTION challenges_assignment_guard()",
    "DROP TRIGGER challenges_trigger_guard ON challenges_challengetrigger",
    "DROP FUNCTION challenges_trigger_guard()",
]


def revoke_runtime_delete(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in TABLES:
            stmt = sql.SQL("REVOKE DELETE, TRUNCATE ON {table} FROM {app}").format(
                table=sql.Identifier(table), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
            )
            cursor.execute(stmt.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in TABLES:
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")  # noqa: S608
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply challenges.0004: rows exist in {table}.")


class Migration(migrations.Migration):

    dependencies = [("challenges", "0003_assignments")]

    operations = [
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        migrations.RunPython(revoke_runtime_delete, migrations.RunPython.noop),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
