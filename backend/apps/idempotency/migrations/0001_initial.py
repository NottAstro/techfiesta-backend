# 4.5 PY-13 (docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md section 4; TB-17, FR-API-6): the idempotency record.
#
# * `idem_key_format`: the key, the request hash and the scope are format-checked, so no free text is stored.
# * `idem_state_shape`: IN_PROGRESS means the status, the response and `completed_at` are all NULL; COMPLETED
#   means all three are set (a 2xx status). Every branch tests the nullable columns with IS [NOT] NULL, so the
#   CHECK can never evaluate to NULL and let a row through.
# * `idem_account_scope_key`: one row per (account, scope, key).
# * The guard trigger keeps the identity columns immutable and allows IN_PROGRESS -> COMPLETED once, for every
#   role. DELETE stays allowed (a later retention job); TRUNCATE is refused.
# * The reverse refuses while any row exists (TD-42), after locking the table.
#
# No dependency on any payments migration: the record names its resource by a public ref only.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.db.models.functions.datetime

CHECKS = """
ALTER TABLE idempotency_idempotencyrecord
    ADD CONSTRAINT idem_key_format CHECK (
        key ~ '^[A-Za-z0-9_-]{8,64}$' AND request_hash ~ '^[0-9a-f]{64}$'
        AND scope ~ '^[a-z][a-z0-9-]{1,47}$' AND resource_ref ~ '^[A-Za-z0-9_-]{3,32}$'),
    ADD CONSTRAINT idem_state_shape CHECK (
        (state = 'IN_PROGRESS' AND status_code IS NULL AND response IS NULL AND completed_at IS NULL)
        OR (state = 'COMPLETED' AND status_code IS NOT NULL AND status_code BETWEEN 200 AND 299
            AND response IS NOT NULL AND completed_at IS NOT NULL))
"""

GUARD = """
CREATE FUNCTION idempotency_record_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        RAISE EXCEPTION 'idempotency records are never truncated' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.account_id, NEW.scope, NEW.key, NEW.request_hash, NEW.resource_ref, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.account_id, OLD.scope, OLD.key, OLD.request_hash, OLD.resource_ref, OLD.created_at)
       OR OLD.state <> 'IN_PROGRESS' OR NEW.state <> 'COMPLETED'
    THEN
        RAISE EXCEPTION 'an idempotency record changes once, from IN_PROGRESS to COMPLETED'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
TRIGGERS = [
    GUARD,
    "CREATE TRIGGER idempotency_record_guard BEFORE UPDATE ON idempotency_idempotencyrecord "
    "FOR EACH ROW EXECUTE FUNCTION idempotency_record_guard()",
    "CREATE TRIGGER idempotency_record_no_truncate BEFORE TRUNCATE ON idempotency_idempotencyrecord "
    "FOR EACH STATEMENT EXECUTE FUNCTION idempotency_record_guard()",
]
DROP_TRIGGERS = [
    "DROP TRIGGER idempotency_record_no_truncate ON idempotency_idempotencyrecord",
    "DROP TRIGGER idempotency_record_guard ON idempotency_idempotencyrecord",
    "DROP FUNCTION idempotency_record_guard()",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the table: never while it holds a row (TD-42). It is locked first, so no request
    slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE idempotency_idempotencyrecord IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM idempotency_idempotencyrecord)")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply idempotency.0001: the table holds rows (TD-42).")


class Migration(migrations.Migration):

    atomic = True
    initial = True

    dependencies = [
        ("accounts", "0004_emailotp_last_failed_at"),
    ]

    operations = [
        migrations.CreateModel(
            name="IdempotencyRecord",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("scope", models.CharField(max_length=48)),
                ("key", models.CharField(max_length=64)),
                ("request_hash", models.CharField(max_length=64)),
                ("state", models.CharField(max_length=11)),
                ("resource_ref", models.CharField(max_length=32)),
                ("status_code", models.SmallIntegerField(null=True)),
                ("response", models.JSONField(null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("completed_at", models.DateTimeField(null=True)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.AddConstraint(
            model_name="idempotencyrecord",
            constraint=models.UniqueConstraint(fields=("account", "scope", "key"), name="idem_account_scope_key"),
        ),
        migrations.RunSQL(sql=CHECKS, reverse_sql=migrations.RunSQL.noop),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
