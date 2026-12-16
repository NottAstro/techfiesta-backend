# 4.15b review: statements tied to a run and revocable (H-1), the export halt causes (M-2), the failure
# counter (M-3). The append-only trigger of 0001 covers the new columns.

from django.db import migrations, models

KINDS = ["SD92_NO_INSTITUTIONAL_HOLD", "INSTITUTIONAL_PURGE_APPROVAL", "REVOCATION"]
CAUSES = [
    "ADMIN",
    "GATE",
    "BLOCKERS",
    "RETENTION_CHANGED",
    "STARTER_INACTIVE",
    "INCOMPLETE_SCOPE",
    "NO_EXPORT",
    "BATCH_ERRORS",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """Reversing drops which run a statement named and which statement it withdrew (TD-42)."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in ("privacy_purgerun", "privacy_attestation"):
            cursor.execute(f"LOCK TABLE {table} IN SHARE MODE")  # noqa: S608
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")  # noqa: S608
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply privacy.0002: {table} holds rows.")


def labelled(values):
    return [(value, value.replace("_", " ").title()) for value in values]


class Migration(migrations.Migration):
    dependencies = [("privacy", "0001_initial")]

    operations = [
        migrations.RemoveConstraint(model_name="attestation", name="privacy_attestation_kind"),
        migrations.AddField(
            model_name="attestation",
            name="run_ref",
            field=models.CharField(blank=True, db_default="", default="", max_length=11),
        ),
        migrations.AddField(
            model_name="attestation",
            name="revokes",
            field=models.CharField(blank=True, db_default="", default="", max_length=40),
        ),
        migrations.AlterField(
            model_name="attestation",
            name="kind",
            field=models.CharField(choices=labelled(KINDS), max_length=40),
        ),
        migrations.AddConstraint(
            model_name="attestation",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", KINDS)), name="privacy_attestation_kind"
            ),
        ),
        migrations.AddConstraint(
            model_name="attestation",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind", "REVOCATION"), ("revokes__in", KINDS[:2]))
                | (~models.Q(("kind", "REVOCATION")) & models.Q(("revokes", ""))),
                name="privacy_attestation_revokes",
            ),
        ),
        migrations.AlterField(
            model_name="purgerun",
            name="halt_cause",
            field=models.CharField(blank=True, choices=labelled(CAUSES), default="", max_length=20),
        ),
        migrations.AddField(
            model_name="purgerun",
            name="error_count",
            field=models.IntegerField(db_default=0, default=0),
        ),
        # LAST, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
