# 4.9a database guards (FR-CHL-3, FR-CHL-4, FR-DATA-11d, FR-CHL-7f): what Admin approved cannot be changed
# underneath the approval, even by a write that bypasses the service.
# - a pool moves only along the approval chain, its version never goes down, and its name, day and version are
#   frozen while it stays APPROVED or ACTIVE;
# - a pool cannot be APPROVED or ACTIVE while an active definition of it breaks the `is_free` invariant, or
#   (checked at commit) without the `ChallengePoolVersion` of its version;
# - no definition of an APPROVED, ACTIVE or RETIRED pool is added, changed or removed, and none ever moves to
#   another pool: a change first takes the pool out of approval;
# - `ChallengePoolVersion` is append-only (triggers and REVOKE).
# LAST, so it runs first in reverse (TD-42): the reverse refuses while any pool exists.

from django.conf import settings as dj_settings
from django.db import migrations
from psycopg import sql

VERSIONS = "challenges_challengepoolversion"

# `true` for a definition that may not be part of an approved pool. NULL-safe by construction.
INVALID_FEE = (
    "({row}.is_free IS NULL OR {row}.acceptance_fee IS NULL "
    "OR ({row}.is_free AND {row}.acceptance_fee <> 0) "
    "OR (NOT {row}.is_free AND {row}.acceptance_fee <= 0))"
)

POOL_GUARD_FN = f"""
CREATE FUNCTION challenges_pool_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'DRAFT' THEN
            RAISE EXCEPTION 'a challenge pool starts as a draft'
                USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_pool_transition';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.state = 'RETIRED' OR (NEW.state <> OLD.state AND NOT (
           NEW.state = 'RETIRED'
        OR (OLD.state = 'DRAFT' AND NEW.state = 'PENDING_APPROVAL')
        OR (OLD.state = 'PENDING_APPROVAL' AND NEW.state IN ('DRAFT', 'APPROVED'))
        OR (OLD.state = 'APPROVED' AND NEW.state IN ('ACTIVE', 'PENDING_APPROVAL'))
        OR (OLD.state = 'ACTIVE' AND NEW.state = 'PENDING_APPROVAL')
    )) THEN
        RAISE EXCEPTION 'a challenge pool cannot move from % to % (FR-CHL-3)', OLD.state, NEW.state
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_pool_transition';
    END IF;
    IF NEW.version < OLD.version OR (
        NEW.state IN ('APPROVED', 'ACTIVE')
        AND (NEW.version, NEW.name, NEW.festival_day) IS DISTINCT FROM (OLD.version, OLD.name, OLD.festival_day)
    ) THEN
        RAISE EXCEPTION 'the terms of an approved pool are frozen (FR-CHL-4)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_pool_terms_frozen';
    END IF;
    IF NEW.state IN ('APPROVED', 'ACTIVE') AND EXISTS (
        SELECT 1 FROM challenges_challengedefinition d
         WHERE d.pool_id = NEW.id AND d.active AND {INVALID_FEE.format(row="d")}
    ) THEN
        RAISE EXCEPTION 'a pool with a challenge lacking a valid fee cannot be approved (FR-CHL-7f)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_pool_fees_valid';
    END IF;
    RETURN NEW;
END;
$$
"""

# Checked at commit: approval writes the pool and then its snapshot in one transaction.
SNAPSHOT_GUARD_FN = """
CREATE FUNCTION challenges_pool_snapshot_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM challenges_challengepool p
         WHERE p.id = NEW.id AND p.state IN ('APPROVED', 'ACTIVE')
           AND NOT EXISTS (SELECT 1 FROM challenges_challengepoolversion s
                            WHERE s.pool_id = p.id AND s.version = p.version)
    ) THEN
        RAISE EXCEPTION 'an approved pool needs the snapshot of what was approved (FR-CHL-4)'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_pool_snapshot_required';
    END IF;
    RETURN NULL;
END;
$$
"""

DEFINITION_GUARD_FN = """
CREATE FUNCTION challenges_definition_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    pool_state text;
    pool bigint;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.pool_id <> OLD.pool_id THEN
        RAISE EXCEPTION 'a challenge definition never moves to another pool'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_def_pool_frozen';
    END IF;
    IF TG_OP = 'DELETE' THEN
        pool := OLD.pool_id;
    ELSE
        pool := NEW.pool_id;
    END IF;
    SELECT p.state INTO pool_state FROM challenges_challengepool p WHERE p.id = pool FOR SHARE;
    IF pool_state IN ('APPROVED', 'ACTIVE', 'RETIRED') THEN
        RAISE EXCEPTION 'the challenges of a % pool cannot be changed (FR-CHL-4)', pool_state
            USING ERRCODE = 'check_violation', CONSTRAINT = 'challenges_def_pool_approved';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    RETURN NEW;
END;
$$
"""

APPEND_ONLY_FN = """
CREATE FUNCTION challenges_pool_version_append_only() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION '% is append-only: % refused (TB-49)', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

FORWARD = [
    POOL_GUARD_FN,
    "CREATE TRIGGER challenges_pool_guard BEFORE INSERT OR UPDATE ON challenges_challengepool "
    "FOR EACH ROW EXECUTE FUNCTION challenges_pool_guard()",
    SNAPSHOT_GUARD_FN,
    "CREATE CONSTRAINT TRIGGER challenges_pool_snapshot_guard AFTER INSERT OR UPDATE "
    "ON challenges_challengepool DEFERRABLE INITIALLY DEFERRED "
    "FOR EACH ROW EXECUTE FUNCTION challenges_pool_snapshot_guard()",
    DEFINITION_GUARD_FN,
    "CREATE TRIGGER challenges_definition_guard BEFORE INSERT OR UPDATE OR DELETE "
    "ON challenges_challengedefinition FOR EACH ROW EXECUTE FUNCTION challenges_definition_guard()",
    APPEND_ONLY_FN,
    f"CREATE TRIGGER {VERSIONS}_append_only BEFORE UPDATE OR DELETE ON {VERSIONS} "
    "FOR EACH ROW EXECUTE FUNCTION challenges_pool_version_append_only()",
    f"CREATE TRIGGER {VERSIONS}_no_truncate BEFORE TRUNCATE ON {VERSIONS} "
    "FOR EACH STATEMENT EXECUTE FUNCTION challenges_pool_version_append_only()",
]

REVERSE = [
    f"DROP TRIGGER {VERSIONS}_no_truncate ON {VERSIONS}",
    f"DROP TRIGGER {VERSIONS}_append_only ON {VERSIONS}",
    "DROP FUNCTION challenges_pool_version_append_only()",
    "DROP TRIGGER challenges_definition_guard ON challenges_challengedefinition",
    "DROP FUNCTION challenges_definition_guard()",
    "DROP TRIGGER challenges_pool_snapshot_guard ON challenges_challengepool",
    "DROP FUNCTION challenges_pool_snapshot_guard()",
    "DROP TRIGGER challenges_pool_guard ON challenges_challengepool",
    "DROP FUNCTION challenges_pool_guard()",
]


def revoke_runtime_mutation(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        stmt = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
            table=sql.Identifier(VERSIONS), app=sql.Identifier(dj_settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(stmt.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE challenges_challengepool IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM challenges_challengepool)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply challenges.0002: challenge pools exist.")


class Migration(migrations.Migration):

    dependencies = [("challenges", "0001_initial")]

    operations = [
        migrations.RunSQL(FORWARD, reverse_sql=REVERSE),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
