# 4.9c: the outbox of confirmed registrations (plan section 4). A branch of its own from 4.9a's 0002, beside
# 4.9b's migrations, joined to them by a merge migration. It needs the registration table only (0001), so
# reversing a later registrations migration never meets this guard.
# LAST operation, so it runs first in reverse (TD-42): the reverse refuses while any signal exists.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.db import migrations, models

REVERSE_GUARD = """
DO $$
BEGIN
    LOCK TABLE challenges_challengeconditionsignal IN ACCESS EXCLUSIVE MODE;
    IF EXISTS (SELECT 1 FROM challenges_challengeconditionsignal) THEN
        RAISE EXCEPTION 'refusing to unapply: challenge condition signals exist';
    END IF;
END;
$$
"""


class Migration(migrations.Migration):
    dependencies = [
        ("challenges", "0002_guards"),
        ("registrations", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="ChallengeConditionSignal",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("participant_id", models.BigIntegerField()),
                ("event_id", models.BigIntegerField()),
                ("registration_confirmed_at", models.DateTimeField()),
                (
                    "cause",
                    models.CharField(
                        choices=[
                            ("PAYMENT", "Payment"),
                            ("ZERO_TOTAL", "Zero total"),
                            ("TEAM", "Team"),
                            ("REINSTATEMENT", "Reinstatement"),
                        ],
                        max_length=13,
                    ),
                ),
                (
                    "state",
                    models.CharField(
                        choices=[
                            ("PENDING", "Pending"),
                            ("PROCESSED", "Processed"),
                            ("IGNORED", "Ignored"),
                        ],
                        db_default="PENDING",
                        default="PENDING",
                        max_length=9,
                    ),
                ),
                ("processed_at", models.DateTimeField(null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                (
                    "registration",
                    models.ForeignKey(
                        db_index=False,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="+",
                        to="registrations.registration",
                    ),
                ),
            ],
            options={
                "ordering": ["pk"],
                "indexes": [
                    models.Index(
                        condition=models.Q(("state", "PENDING")),
                        fields=["id"],
                        name="challenges_signal_pending_idx",
                    )
                ],
                "constraints": [
                    models.UniqueConstraint(
                        fields=("registration",), name="challenges_signal_registration"
                    ),
                    models.CheckConstraint(
                        condition=models.Q(("state__in", ["PENDING", "PROCESSED", "IGNORED"])),
                        name="challenges_signal_state",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("cause__in", ["PAYMENT", "ZERO_TOTAL", "TEAM", "REINSTATEMENT"])
                        ),
                        name="challenges_signal_cause",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            models.Q(("processed_at__isnull", True), ("state", "PENDING")),
                            models.Q(
                                models.Q(("state", "PENDING"), _negated=True),
                                ("processed_at__isnull", False),
                            ),
                            _connector="OR",
                        ),
                        name="challenges_signal_processed",
                    ),
                ],
            },
        ),
        migrations.RunSQL(migrations.RunSQL.noop, reverse_sql=REVERSE_GUARD),
    ]
