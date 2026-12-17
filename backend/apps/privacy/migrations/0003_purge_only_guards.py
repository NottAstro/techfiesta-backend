# 4.15b, the owner's decisions of 17 December 2026 (30 to 33 and 35).
#
# The purge-only guard. Five tables refuse changes by trigger. Each UPDATE trigger now runs `WHEN NOT
# privacy_purge_<x>(OLD, NEW)`: the guard function itself is unchanged and still refuses every other path. A
# predicate is true only for the exact clearing (every other column identical), only inside the transaction of
# a PURGING run (`techfiesta.purge_run` names it), and only about a purged participant. No privilege is
# granted on a table: `sidequest_resultfile` keeps its REVOKE, and its one permitted change is made by an
# owner-executed function.
#
# `files_storedfile` gains a restriction: a raw result file is marked deleted only by the purge.
# `privacy_purgerun` enters COOLING_OFF or PURGING only when the latest word on the institution's approval for
# that run is an approval by an Admin other than the starter.
#
# The reverse refuses while any purge run exists (TD-42).

from django.conf import settings as dj_settings
from django.db import migrations
from psycopg import sql

PATH = "SET search_path = pg_catalog, public, pg_temp"


def _function(signature: str, body: str, *, returns: str = "boolean", options: str = "STABLE") -> str:
    return f"CREATE FUNCTION {signature} RETURNS {returns}\nLANGUAGE sql {options} {PATH} AS $$\n{body}\n$$"


HELPERS = [
    _function(
        "privacy_purge_active()",
        "SELECT EXISTS (SELECT 1 FROM privacy_purgerun WHERE state = 'PURGING' "
        "AND ref = current_setting('techfiesta.purge_run', true))",
    ),
    _function(
        "privacy_account_purged(account bigint)",
        "SELECT EXISTS (SELECT 1 FROM accounts_account WHERE id = account "
        "AND personal_data_purged_at IS NOT NULL)",
    ),
    # A raw result file covers a session: no row of it may name a participant who is not purged.
    _function(
        "privacy_result_file_clear(stored bigint)",
        "SELECT NOT EXISTS (SELECT 1 FROM sidequest_resultfile f "
        "JOIN sidequest_resultrow r ON r.result_file_id = f.id "
        "JOIN sidequest_attempt a ON a.id = r.attempt_id "
        "WHERE f.stored_file_id = stored AND NOT privacy_account_purged(a.participant_id))",
    ),
]

PREDICATES = [
    _function(
        "privacy_purge_attempt(o jsonb, n jsonb)",
        "SELECT privacy_purge_active() AND (o - 'external_handle') = (n - 'external_handle') "
        "AND n->>'external_handle' = '' AND privacy_account_purged((o->>'participant_id')::bigint)",
    ),
    _function(
        "privacy_purge_resultrow(o jsonb, n jsonb)",
        "SELECT privacy_purge_active() "
        "AND (o - 'unique_user_id' - 'sap_id' - 'handle') = (n - 'unique_user_id' - 'sap_id' - 'handle') "
        "AND n->>'unique_user_id' IN ('', o->>'unique_user_id') "
        "AND n->>'sap_id' IN ('', o->>'sap_id') AND n->>'handle' IN ('', o->>'handle') "
        "AND NOT EXISTS (SELECT 1 FROM sidequest_attempt a WHERE a.id = (o->>'attempt_id')::bigint "
        "AND NOT privacy_account_purged(a.participant_id))",
    ),
    _function(
        "privacy_purge_resultfile(o jsonb, n jsonb)",
        "SELECT privacy_purge_active() "
        "AND (o - 'original_filename_display' - 'raw_retained') "
        "= (n - 'original_filename_display' - 'raw_retained') "
        "AND n->>'original_filename_display' = '' AND n->>'raw_retained' = 'false' "
        "AND privacy_result_file_clear((o->>'stored_file_id')::bigint)",
    ),
    _function(
        "privacy_purge_team(o jsonb, n jsonb)",
        "SELECT privacy_purge_active() AND (o - 'name') = (n - 'name') "
        "AND n->>'name' = 'Team ' || (o->>'ref') AND privacy_account_purged((o->>'leader_id')::bigint)",
    ),
    _function(
        "privacy_purge_assignment(o jsonb, n jsonb)",
        "SELECT privacy_purge_active() AND (o - 'verification_reason') = (n - 'verification_reason') "
        "AND n->>'verification_reason' = '' AND privacy_account_purged((o->>'participant_id')::bigint)",
    ),
]

PURGE_RESULT_FILE = _function(
    "privacy_purge_result_file(file bigint)",
    "UPDATE sidequest_resultfile SET original_filename_display = '', raw_retained = false WHERE id = file",
    returns="void",
    options="VOLATILE SECURITY DEFINER",
)

STORED_RESULT_GUARD = f"""
CREATE FUNCTION privacy_result_file_delete_guard() RETURNS trigger
LANGUAGE plpgsql {PATH} AS $$
BEGIN
    IF privacy_purge_active() AND privacy_result_file_clear(OLD.id) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'a raw result file is deleted only by the personal-data purge'
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

APPROVAL_GUARD = f"""
CREATE FUNCTION privacy_purgerun_approval_guard() RETURNS trigger
LANGUAGE plpgsql {PATH} AS $$
DECLARE
    word record;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.state = OLD.state AND NEW.ref = OLD.ref
       AND NEW.started_by_id IS NOT DISTINCT FROM OLD.started_by_id THEN
        RETURN NEW;
    END IF;
    SELECT kind, actor_id INTO word FROM privacy_attestation
     WHERE (kind = 'INSTITUTIONAL_PURGE_APPROVAL' AND run_ref = NEW.ref)
        OR (kind = 'REVOCATION' AND revokes = 'INSTITUTIONAL_PURGE_APPROVAL' AND run_ref IN ('', NEW.ref))
     ORDER BY id DESC LIMIT 1;
    IF word.kind IS DISTINCT FROM 'INSTITUTIONAL_PURGE_APPROVAL' OR word.actor_id = NEW.started_by_id THEN
        RAISE EXCEPTION 'the institution''s approval must be recorded by an Admin other than the starter'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'privacy_run_other_admin_approval';
    END IF;
    RETURN NEW;
END;
$$
"""

# (trigger, table, events of the original trigger, guard function, predicate, other events)
GUARDED = [
    ("sidequest_attempt_guard", "sidequest_attempt", "sidequest_attempt_guard", "attempt", "INSERT"),
    ("sidequest_resultrow_guard", "sidequest_resultrow", "sidequest_resultrow_guard", "resultrow", "DELETE"),
    (
        "sidequest_resultfile_append_only",
        "sidequest_resultfile",
        "sidequest_resultfile_refuse_change",
        "resultfile",
        "DELETE",
    ),
    ("registrations_team_guard", "registrations_team", "registrations_team_guard", "team", "DELETE"),
    (
        "challenges_assignment_evidence_guard",
        "challenges_challengeassignment",
        "challenges_assignment_evidence_guard",
        "assignment",
        None,
    ),
]


def _split() -> list[str]:
    statements = []
    for trigger, table, function, predicate, other in GUARDED:
        statements += [
            f"DROP TRIGGER {trigger} ON {table}",
            f"CREATE TRIGGER {trigger} BEFORE UPDATE ON {table} FOR EACH ROW "
            f"WHEN (NOT privacy_purge_{predicate}(to_jsonb(OLD), to_jsonb(NEW))) "
            f"EXECUTE FUNCTION {function}()",
        ]
        if other:
            statements.append(
                f"CREATE TRIGGER {trigger}_{other.lower()} BEFORE {other} ON {table} "
                f"FOR EACH ROW EXECUTE FUNCTION {function}()"
            )
    return statements


def _restore() -> list[str]:
    statements = []
    for trigger, table, function, _, other in GUARDED:
        events = "UPDATE"
        if other:
            statements.append(f"DROP TRIGGER {trigger}_{other.lower()} ON {table}")
            events = "INSERT OR UPDATE" if other == "INSERT" else "UPDATE OR DELETE"
        statements += [
            f"DROP TRIGGER {trigger} ON {table}",
            f"CREATE TRIGGER {trigger} BEFORE {events} ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {function}()",
        ]
    return statements


FORWARD = [
    *HELPERS,
    *PREDICATES,
    PURGE_RESULT_FILE,
    "REVOKE ALL ON FUNCTION privacy_purge_result_file(bigint) FROM PUBLIC",
    *_split(),
    STORED_RESULT_GUARD,
    "CREATE TRIGGER privacy_result_file_delete BEFORE UPDATE ON files_storedfile FOR EACH ROW "
    "WHEN (OLD.purpose = 'SQ_RESULT' AND NEW.deleted_at IS DISTINCT FROM OLD.deleted_at) "
    "EXECUTE FUNCTION privacy_result_file_delete_guard()",
    APPROVAL_GUARD,
    "CREATE TRIGGER privacy_purgerun_approval BEFORE INSERT OR UPDATE ON privacy_purgerun FOR EACH ROW "
    "WHEN (NEW.state IN ('COOLING_OFF', 'PURGING')) "
    "EXECUTE FUNCTION privacy_purgerun_approval_guard()",
]

REVERSE = [
    "DROP TRIGGER privacy_purgerun_approval ON privacy_purgerun",
    "DROP FUNCTION privacy_purgerun_approval_guard()",
    "DROP TRIGGER privacy_result_file_delete ON files_storedfile",
    "DROP FUNCTION privacy_result_file_delete_guard()",
    *_restore(),
    "DROP FUNCTION privacy_purge_result_file(bigint)",
    "DROP FUNCTION privacy_purge_assignment(jsonb, jsonb)",
    "DROP FUNCTION privacy_purge_team(jsonb, jsonb)",
    "DROP FUNCTION privacy_purge_resultfile(jsonb, jsonb)",
    "DROP FUNCTION privacy_purge_resultrow(jsonb, jsonb)",
    "DROP FUNCTION privacy_purge_attempt(jsonb, jsonb)",
    "DROP FUNCTION privacy_result_file_clear(bigint)",
    "DROP FUNCTION privacy_account_purged(bigint)",
    "DROP FUNCTION privacy_purge_active()",
]


def grant_execute(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        statement = sql.SQL("GRANT EXECUTE ON FUNCTION privacy_purge_result_file(bigint) TO {app}").format(
            app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE privacy_purgerun IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM privacy_purgerun)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply privacy.0003: privacy_purgerun holds rows.")


class Migration(migrations.Migration):
    dependencies = [
        ("privacy", "0002_review_fixes"),
        ("accounts", "0006_personal_data_purged"),
        ("challenges", "0007_evidence_and_reward_guards"),
        ("files", "0002_mystery_and_challenge_purposes"),
        ("registrations", "0011_review_flags"),
        ("sidequest", "0005_mystery"),
    ]

    operations = [
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        migrations.RunPython(grant_execute, migrations.RunPython.noop),
        # LAST, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
