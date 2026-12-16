# 4.8e / 4.9 (plan §5.5; IC-10): widen `files.StoredFile.purpose` for `MYSTERY_PHOTO` and
# `CHALLENGE_EVIDENCE`, keeping a TD-42 reverse guard.

from django.db import migrations, models


def refuse_reverse_while_rows_exist(apps, schema_editor):
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE files_storedfile IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM files_storedfile WHERE purpose IN ('MYSTERY_PHOTO', 'CHALLENGE_EVIDENCE'))"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply files.0002_mystery_and_challenge_purposes: "
                "MYSTERY_PHOTO or CHALLENGE_EVIDENCE rows exist (TD-42)."
            )


class Migration(migrations.Migration):
    dependencies = [
        ("files", "0001_initial"),
    ]

    operations = [
        migrations.RemoveConstraint(
            model_name="storedfile",
            name="files_storedfile_purpose",
        ),
        migrations.AlterField(
            model_name="storedfile",
            name="purpose",
            field=models.CharField(
                choices=[
                    ("SQ_RESULT", "SideQuest result file"),
                    ("SQ_EVIDENCE", "SideQuest evidence"),
                    ("MYSTERY_PHOTO", "Mystery Quest photo"),
                    ("CHALLENGE_EVIDENCE", "Challenge evidence"),
                ],
                max_length=24,
            ),
        ),
        migrations.AddConstraint(
            model_name="storedfile",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    purpose__in=[
                        "SQ_RESULT",
                        "SQ_EVIDENCE",
                        "MYSTERY_PHOTO",
                        "CHALLENGE_EVIDENCE",
                    ]
                ),
                name="files_storedfile_purpose",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
