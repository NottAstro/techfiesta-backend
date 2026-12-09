# 4.7a CP-1 (plan sections 4 and 5; review H-1, L-4): Admin-editable email templates (FR-CNT-15) and the template
# version on each logged email (FR-CNT-14, ET-14).
#
# 1. CreateModel EmailTemplateVersion, its CHECK and UNIQUE constraints in the CREATE TABLE statement;
# 2. H-1 (SD-14): RunPython REVOKE of UPDATE, DELETE and TRUNCATE on the new table from the runtime role, in this
#    migration's own transaction, so the table never commits with those privileges (as festival.0001 does for
#    the settings history). `register_append_only` in NotificationsConfig.ready and the reconciliation after
#    every migrate re-assert it;
# 3. the nullable `emaillog.template_version` column and its two CHECK constraints (catalogue-only change);
# 4. the composite foreign key (template, template_version) -> (template_key, version) by RunSQL (Django has
#    no field for it; TD-41 (a)). It is DEFERRABLE INITIALLY DEFERRED and MATCH SIMPLE, so a NULL version is not
#    checked. It stays in this migration: the target UNIQUE is created inline by CreateModel (no parametrised
#    database default exists on the model, review L-4), so it exists before the statement runs;
# 5. LAST: the reverse guard. Unapplying runs the operations backwards, so the guard runs first and refuses
#    while any version row exists: dropping the table would erase every saved text and its author.
# Additive, so the development worker, which runs pre-4.7a code, keeps working and sends the built-in text.

import django.db.models.deletion
import django.db.models.functions.datetime
import django.db.models.functions.text
import django.db.models.lookups
from django.conf import settings
from django.db import migrations, models

TEMPLATE_VERSION_FK = """
ALTER TABLE notifications_emaillog
  ADD CONSTRAINT notif_email_template_version_fk FOREIGN KEY (template, template_version)
      REFERENCES notifications_emailtemplateversion (template_key, version)
      ON DELETE RESTRICT DEFERRABLE INITIALLY DEFERRED;
"""
TEMPLATE_VERSION_FK_REVERSE = "ALTER TABLE notifications_emaillog DROP CONSTRAINT notif_email_template_version_fk;"

GUARD = """
DO $$
BEGIN
  -- SHARE blocks every concurrent insert until this migration's transaction ends, so no version can commit
  -- between this check and DROP TABLE.
  LOCK TABLE notifications_emailtemplateversion IN SHARE MODE;
  IF EXISTS (SELECT 1 FROM notifications_emailtemplateversion) THEN
    RAISE EXCEPTION 'notifications.0002 cannot be reversed while email template versions exist: dropping them would erase every saved template text and its author.';
  END IF;
END $$;
"""


def revoke_history_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
        table=sql.Identifier("notifications_emailtemplateversion"), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


class Migration(migrations.Migration):

    atomic = True

    dependencies = [
        ("notifications", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="EmailTemplateVersion",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("template_key", models.CharField(max_length=64)),
                ("version", models.IntegerField()),
                ("uses_default", models.BooleanField()),
                ("subject", models.CharField(blank=True, max_length=200, null=True)),
                ("body", models.TextField(blank=True, null=True)),
                ("reason", models.TextField()),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                (
                    "changed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("template_key", "version"), name="notif_tplv_key_version_key"),
                    models.CheckConstraint(condition=models.Q(("version__gte", 1)), name="notif_tplv_version_positive"),
                    models.CheckConstraint(
                        condition=models.Q(("template_key__regex", "^[a-z][a-z0-9_]*$")), name="notif_tplv_key_format"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("reason", ""), _negated=True), name="notif_tplv_reason_not_blank"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("body__isnull", True),
                            django.db.models.lookups.LessThanOrEqual(
                                django.db.models.functions.text.Length("body"), 10000
                            ),
                            _connector="OR",
                        ),
                        name="notif_tplv_body_cap",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("body__isnull", True), ("subject__isnull", True), ("uses_default", True)),
                            models.Q(
                                ("body__isnull", False),
                                ("subject__isnull", False),
                                ("uses_default", False),
                                models.Q(("subject", ""), _negated=True),
                                models.Q(("body", ""), _negated=True),
                            ),
                            _connector="OR",
                        ),
                        name="notif_tplv_text_shape",
                    ),
                ],
            },
        ),
        migrations.RunPython(revoke_history_mutation, migrations.RunPython.noop),
        migrations.AddField(
            model_name="emaillog",
            name="template_version",
            field=models.IntegerField(blank=True, null=True),
        ),
        migrations.AddConstraint(
            model_name="emaillog",
            constraint=models.CheckConstraint(
                condition=models.Q(("template_version__isnull", True), ("template_version__gte", 1), _connector="OR"),
                name="notif_email_template_version_positive",
            ),
        ),
        migrations.AddConstraint(
            model_name="emaillog",
            constraint=models.CheckConstraint(
                condition=models.Q(("template_version__isnull", True), ("attempts__gte", 1), _connector="OR"),
                name="notif_email_version_needs_attempt",
            ),
        ),
        migrations.RunSQL(sql=TEMPLATE_VERSION_FK, reverse_sql=TEMPLATE_VERSION_FK_REVERSE),
        # LAST: nothing on the way forward, the refusal on the way back (as access.0002).
        migrations.RunSQL(sql=migrations.RunSQL.noop, reverse_sql=GUARD),
    ]
