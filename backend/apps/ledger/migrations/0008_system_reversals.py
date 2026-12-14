# 4.6d2 (4.6d handover H-c, B-7; 4.6c1 ED-37): allow `ReversalRequest` with a SYSTEM requester
# (`requested_by` NULL, `requested_role = 'SYSTEM'`, `approval_required = false`). `AdjustmentRequest` stays
# staff-only and non-null.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

FORWARD_CHECK = [
    """
    ALTER TABLE ledger_reversalrequest DROP CONSTRAINT ledger_revreq_approval_rule,
      ADD CONSTRAINT ledger_revreq_approval_rule CHECK (
           (requested_role IN ('ADMIN', 'COIN_MANAGER') AND requested_by_id IS NOT NULL
            AND approval_required = (requested_role = 'COIN_MANAGER'))
        OR (requested_role = 'SYSTEM' AND requested_by_id IS NULL AND NOT approval_required)
      )
    """
]

REVERSE_CHECK = [
    """
    ALTER TABLE ledger_reversalrequest DROP CONSTRAINT ledger_revreq_approval_rule,
      ADD CONSTRAINT ledger_revreq_approval_rule CHECK (
        requested_role IN ('ADMIN', 'COIN_MANAGER') AND approval_required = (requested_role = 'COIN_MANAGER')
      )
    """
]


def refuse_reverse_while_system_reversals_exist(apps, schema_editor):
    """TD-42: cannot restore NOT NULL on `requested_by_id` while any SYSTEM reversal request exists."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE ledger_reversalrequest IN SHARE MODE")
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM ledger_reversalrequest "
            "WHERE requested_by_id IS NULL OR requested_role = 'SYSTEM')"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError(
                "Refusing to unapply ledger.0008_system_reversals: SYSTEM reversal requests exist (TD-42)."
            )


class Migration(migrations.Migration):
    dependencies = [
        ("ledger", "0007_shortfall_idx"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AlterField(
            model_name="reversalrequest",
            name="requested_by",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddConstraint(
            model_name="reversalrequest",
            constraint=models.UniqueConstraint(
                condition=models.Q(("requested_by__isnull", True)),
                fields=("request_key",),
                name="ledger_revreq_system_request_key",
            ),
        ),
        migrations.RunSQL(sql=FORWARD_CHECK, reverse_sql=REVERSE_CHECK),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_system_reversals_exist),
    ]
