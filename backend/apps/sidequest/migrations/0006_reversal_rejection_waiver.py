# 4.14c, owner decision 13 of 17 December 2026: an Admin's waiver of a reversal that was filed and rejected. A new
# append-only table; `sidequest_reversaldue` and its guard are unchanged.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

TABLE = "sidequest_reversalrejectionwaiver"

FUNCTIONS = [
    """
CREATE FUNCTION sidequest_revwaiver_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION '% is append-only: % refused (TB-49)', TG_TABLE_NAME, TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM sidequest_reversaldue d JOIN ledger_reversalrequest r ON r.ref = d.reversal_request_ref
        WHERE d.id = NEW.due_id AND d.reversal_request_ref = NEW.request_ref AND r.state = 'REJECTED'
    ) THEN
        RAISE EXCEPTION 'only a reversal that was filed and rejected can be waived'
            USING ERRCODE = 'check_violation', CONSTRAINT = 'sidequest_revwaiver_rejected';
    END IF;
    RETURN NEW;
END;
$$
""",
    f"CREATE TRIGGER {TABLE}_guard BEFORE INSERT OR UPDATE OR DELETE ON {TABLE} "
    "FOR EACH ROW EXECUTE FUNCTION sidequest_revwaiver_guard()",
    f"CREATE TRIGGER {TABLE}_no_truncate BEFORE TRUNCATE ON {TABLE} "
    "FOR EACH STATEMENT EXECUTE FUNCTION sidequest_revwaiver_guard()",
]
FUNCTIONS_REVERSE = [
    f"DROP TRIGGER {TABLE}_no_truncate ON {TABLE}",
    f"DROP TRIGGER {TABLE}_guard ON {TABLE}",
    "DROP FUNCTION sidequest_revwaiver_guard()",
]


def revoke_runtime_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        stmt = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
            table=sql.Identifier(TABLE), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
        )
        cursor.execute(stmt.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {TABLE} IN SHARE MODE")
        cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {TABLE})")
        if cursor.fetchone()[0]:
            raise RuntimeError(f"Refusing to unapply sidequest.0006: {TABLE} holds rows.")


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0008_system_reversals"),
        ("sidequest", "0005_mystery"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="ReversalRejectionWaiver",
            fields=[
                (
                    "id",
                    models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID"),
                ),
                ("request_ref", models.CharField(max_length=16)),
                ("waived_at", models.DateTimeField()),
                ("reason", models.TextField()),
                (
                    "due",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="rejection_waiver",
                        to="sidequest.reversaldue",
                    ),
                ),
                (
                    "waived_by",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(models.Q(("reason", ""), _negated=True), models.Q(("request_ref", ""), _negated=True)),
                        name="sidequest_revwaiver_filled",
                    )
                ],
            },
        ),
        migrations.RunSQL(FUNCTIONS, FUNCTIONS_REVERSE),
        migrations.RunPython(revoke_runtime_mutation, migrations.RunPython.noop),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
