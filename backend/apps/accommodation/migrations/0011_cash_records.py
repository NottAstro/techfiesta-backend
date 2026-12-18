# 4.13e (docs/phase-4/4.13e-CASH-RECORD.md; owner decisions of 18 December 2026, ED-C49 and ED-C51):
#
# * `accommodation_cashentry` and `accommodation_cashevent` hold the cash an external participant pays the
#   hostel warden, recorded by an Admin on the warden's behalf, and any cash refund. The portal takes no
#   payment and computes no amount: the amount is the one the warden confirmed.
# * Both tables are append-only: a trigger refuses UPDATE and DELETE (and TRUNCATE) and the runtime role loses
#   UPDATE, DELETE and TRUNCATE. A wrong entry is cancelled by a CANCELLED event with a reason, then a
#   corrected entry is made.
# * No data is changed, no existing table is altered.
# * The reverse refuses while either table holds a row (TD-42).

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

TABLES = ("accommodation_cashentry", "accommodation_cashevent")

TRIGGERS = []
for _table, _name in (("accommodation_cashentry", "cashentry"), ("accommodation_cashevent", "cashevent")):
    TRIGGERS.append(
        f"CREATE TRIGGER accommodation_{_name}_append_only BEFORE UPDATE OR DELETE ON {_table} "
        "FOR EACH ROW EXECUTE FUNCTION accommodation_refuse_change()"
    )
    TRIGGERS.append(
        f"CREATE TRIGGER accommodation_{_name}_no_truncate BEFORE TRUNCATE ON {_table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION accommodation_refuse_change()"
    )
DROP_TRIGGERS = [
    f"DROP TRIGGER accommodation_{n}_{kind} ON {t}"
    for t, n in (("accommodation_cashevent", "cashevent"), ("accommodation_cashentry", "cashentry"))
    for kind in ("append_only", "no_truncate")
]


def revoke_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in TABLES:
            statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
                table=sql.Identifier(table), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
            )
            cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE MODE")
        for table in TABLES:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply accommodation.0011: {table} holds rows (TD-42).")


class Migration(migrations.Migration):
    dependencies = [
        ("accommodation", "0010_free_accommodation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CashEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                ("kind", models.CharField(max_length=10)),
                ("amount_paise", models.BigIntegerField()),
                ("status", models.CharField(max_length=13)),
                ("collection_date", models.DateField(null=True)),
                ("warden_name", models.CharField(max_length=120)),
                ("responsible_name", models.CharField(blank=True, default="", max_length=120)),
                ("reason", models.CharField(blank=True, default="", max_length=500)),
                ("recorded_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("correlation_id", models.UUIDField()),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("application", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="accommodation.application")),
                ("corrects", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="accommodation.cashentry")),
                ("recorded_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "accommodation_cashentry"},
        ),
        migrations.CreateModel(
            name="CashEvent",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("event", models.CharField(max_length=9)),
                ("collection_date", models.DateField(null=True)),
                ("reason", models.CharField(blank=True, default="", max_length=500)),
                ("at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("correlation_id", models.UUIDField()),
                ("by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("entry", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="events", to="accommodation.cashentry")),
            ],
            options={"db_table": "accommodation_cashevent"},
        ),
        migrations.AddConstraint(
            model_name="cashentry",
            constraint=models.UniqueConstraint(fields=("ref",), name="accommodation_cash_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="cashentry",
            constraint=models.CheckConstraint(condition=models.Q(("amount_paise__gt", 0)), name="accommodation_cash_amount_ck"),
        ),
        migrations.AddConstraint(
            model_name="cashentry",
            constraint=models.CheckConstraint(
                condition=models.Q(models.Q(("kind", "COLLECTION"), ("status__in", ["NOT_COLLECTED", "COLLECTED"])), models.Q(("kind", "REFUND"), ("status", "RECORDED")), _connector="OR"),
                name="accommodation_cash_status_ck",
            ),
        ),
        migrations.AddConstraint(
            model_name="cashentry",
            constraint=models.CheckConstraint(
                condition=models.Q(("collection_date__isnull", False), ("status", "NOT_COLLECTED"), _connector="OR"),
                name="accommodation_cash_date_ck",
            ),
        ),
        migrations.AddConstraint(
            model_name="cashentry",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind", "COLLECTION"), models.Q(models.Q(("reason", ""), _negated=True), models.Q(("responsible_name", ""), _negated=True)), _connector="OR"),
                name="accommodation_cash_refund_ck",
            ),
        ),
        migrations.AddIndex(
            model_name="cashentry",
            index=models.Index(fields=["application", "account", "id"], name="accom_cash_person_idx"),
        ),
        migrations.AddIndex(
            model_name="cashentry",
            index=models.Index(fields=["-id"], name="accom_cash_recent_idx"),
        ),
        migrations.AddConstraint(
            model_name="cashevent",
            constraint=models.UniqueConstraint(fields=("entry", "event"), name="accommodation_cashevent_once_key"),
        ),
        migrations.AddConstraint(
            model_name="cashevent",
            constraint=models.CheckConstraint(
                condition=models.Q(models.Q(("collection_date__isnull", False), ("event", "COLLECTED")), models.Q(("collection_date__isnull", True), ("event", "CANCELLED"), ("reason__gt", "")), _connector="OR"),
                name="accommodation_cashevent_ck",
            ),
        ),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        migrations.RunPython(revoke_mutation, migrations.RunPython.noop),
        # Last, so that the reverse runs it first: it refuses while a row exists, before anything is dropped.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
