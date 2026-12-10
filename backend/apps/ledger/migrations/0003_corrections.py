# 4.4b (docs/phase-4/4.4b-ADJUSTMENTS-CP0-PLAN.md section 4; AJ-2 to AJ-5, AJ-11, AJ-12; TB-15; review M-1):
# the two request tables of the manual-correction workflow, `ledger_adjustmentrequest` and
# `ledger_reversalrequest`.
#
# * They are NOT append-only. Like `ledger_hold` they keep DML for the runtime role (privilege_problems()), and the
#   guard trigger `ledger_request_guard` protects them for EVERY role: a row changes once, from PENDING_APPROVAL to
#   a terminal state, and only the decision columns change; it is never deleted and the tables are never truncated.
# * Only `created_at` uses `Now()`; there is no parametrised default (4.7a L-4). Every unique rule is a named
#   constraint. `ledger_adjreq_applied_key` and `ledger_revreq_applied_key` are PARTIAL (WHERE applied_entry_id IS
#   NOT NULL, review M-1), so setting the column on approval is a non-key update (`FOR NO KEY UPDATE`).
#   `ledger_revreq_one_open` is the AJ-11 rule: at most one open or applied reversal request per target entry.
# * Every CHECK is SQL below and every branch tests the nullable columns with IS [NOT] NULL, so no CHECK can
#   evaluate to NULL and let a row through (4.4a lesson). The composite foreign keys are in `0004` (TD-41 (a)).
# * `ledger.0003` does not depend on `festival.0005` (review nit): it needs only the settings history table, which
#   `ledger.0001` already depends on through `festival.0004`.
# * The reverse refuses while any request row exists (TD-42): it locks both tables first, then checks.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.db.models.functions.datetime

AMOUNT_MAX = 1_000_000_000
STATE_COLUMNS = "'{state,decided_by_id,decided_at,decision_reason,applied_entry_id}'::text[]"


def _checks(prefix: str, *, adjustment: bool) -> list[tuple[str, str]]:
    """The CHECK constraints of one request table, as (name, expression). `prefix` is `adjreq` or `revreq`."""
    ref_prefix = "AJ" if adjustment else "RV"
    if adjustment:
        approval_rule = (
            "requested_role IN ('ADMIN', 'COIN_MANAGER') "
            f"AND (threshold_seen IS NULL OR threshold_seen BETWEEN 0 AND {AMOUNT_MAX}) "
            "AND approval_required = (requested_role = 'COIN_MANAGER' "
            "AND (threshold_seen IS NULL OR amount > threshold_seen))"
        )
    else:
        approval_rule = (
            "requested_role IN ('ADMIN', 'COIN_MANAGER') AND approval_required = (requested_role = 'COIN_MANAGER')"
        )
    checks = [
        (f"ledger_{prefix}_amount_range", f"amount BETWEEN 1 AND {AMOUNT_MAX}"),
        (
            f"ledger_{prefix}_text_shape",
            "btrim(reason) <> '' AND char_length(reason) <= 2000 AND char_length(decision_reason) <= 2000",
        ),
        (f"ledger_{prefix}_approval_rule", approval_rule),
        (
            f"ledger_{prefix}_state_shape",
            "(state = 'PENDING_APPROVAL' AND approval_required AND decided_by_id IS NULL "
            "AND decided_at IS NULL AND applied_entry_id IS NULL AND decision_reason = '') "
            "OR (state = 'APPLIED' AND applied_entry_id IS NOT NULL AND decided_at IS NOT NULL AND ("
            "(approval_required AND decided_by_id IS NOT NULL AND decided_by_id <> requested_by_id) "
            "OR (NOT approval_required AND decided_by_id IS NULL AND decision_reason = ''))) "
            "OR (state IN ('REJECTED', 'CANCELLED') AND approval_required AND decided_by_id IS NOT NULL "
            "AND decided_at IS NOT NULL AND applied_entry_id IS NULL AND btrim(decision_reason) <> '' "
            "AND (state = 'REJECTED') = (decided_by_id <> requested_by_id))",
        ),
        (f"ledger_{prefix}_ref_format", f"ref ~ '^{ref_prefix}-[0-9A-HJKMNP-TV-Z]{{8}}$'"),
        (
            f"ledger_{prefix}_key_format",
            "request_key ~ '^[A-Za-z0-9_-]{8,64}$' AND request_hash ~ '^[0-9a-f]{64}$'",
        ),
    ]
    if adjustment:
        checks.insert(
            0,
            (
                "ledger_adjreq_kind_shape",
                "(kind IN ('MANUAL_CREDIT', 'MANUAL_DEBIT') AND direction IS NULL AND linked_entry_id IS NULL) "
                "OR (kind = 'ADJUSTMENT' AND direction IS NOT NULL AND direction IN ('CREDIT', 'DEBIT') "
                "AND linked_entry_id IS NOT NULL)",
            ),
        )
    return checks


def _add_checks(table: str, checks: list[tuple[str, str]]) -> str:
    clauses = ",\n    ".join(f"ADD CONSTRAINT {name} CHECK ({expression})" for name, expression in checks)
    return f"ALTER TABLE {table}\n    {clauses}"


CREATE_REQUEST_GUARD = """
CREATE FUNCTION ledger_request_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'ledger requests are never deleted or truncated (FR-LDG-16): % refused', TG_OP
            USING ERRCODE = 'restrict_violation';
    END IF;
    -- A request changes once: from PENDING_APPROVAL to another state, and only the decision columns move.
    IF OLD.state <> 'PENDING_APPROVAL' OR NEW.state = 'PENDING_APPROVAL'
       OR (to_jsonb(NEW) - @COLUMNS@) IS DISTINCT FROM (to_jsonb(OLD) - @COLUMNS@)
    THEN
        RAISE EXCEPTION 'a ledger request changes once, from PENDING_APPROVAL to a final state (FR-LDG-16)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
""".replace("@COLUMNS@", STATE_COLUMNS)

TRIGGERS = [
    CREATE_REQUEST_GUARD,
    "CREATE TRIGGER ledger_request_guard BEFORE UPDATE OR DELETE ON ledger_adjustmentrequest "
    "FOR EACH ROW EXECUTE FUNCTION ledger_request_guard()",
    "CREATE TRIGGER ledger_request_no_truncate BEFORE TRUNCATE ON ledger_adjustmentrequest "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_request_guard()",
    "CREATE TRIGGER ledger_request_guard BEFORE UPDATE OR DELETE ON ledger_reversalrequest "
    "FOR EACH ROW EXECUTE FUNCTION ledger_request_guard()",
    "CREATE TRIGGER ledger_request_no_truncate BEFORE TRUNCATE ON ledger_reversalrequest "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_request_guard()",
]
DROP_TRIGGERS = [
    "DROP TRIGGER ledger_request_no_truncate ON ledger_reversalrequest",
    "DROP TRIGGER ledger_request_guard ON ledger_reversalrequest",
    "DROP TRIGGER ledger_request_no_truncate ON ledger_adjustmentrequest",
    "DROP TRIGGER ledger_request_guard ON ledger_adjustmentrequest",
    "DROP FUNCTION ledger_request_guard()",
]


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the request tables: never while one holds a row (TD-42). Both are locked first, so no
    request can slip in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    tables = ("ledger_adjustmentrequest", "ledger_reversalrequest")
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")
        for table in tables:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply ledger.0003: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ('ledger', '0002_composite_keys'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AdjustmentRequest',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('amount', models.BigIntegerField()),
                ('reason', models.TextField()),
                ('state', models.CharField(max_length=16)),
                ('approval_required', models.BooleanField()),
                ('requested_role', models.CharField(max_length=16)),
                ('request_key', models.CharField(max_length=64)),
                ('request_hash', models.CharField(max_length=64)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('decided_at', models.DateTimeField(null=True)),
                ('decision_reason', models.TextField()),
                ('kind', models.CharField(max_length=13)),
                ('direction', models.CharField(max_length=6, null=True)),
                ('threshold_seen', models.BigIntegerField(null=True)),
                ('applied_entry', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
                ('decided_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('linked_entry', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
                ('participant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('requested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('settings_version', models.ForeignKey(db_column='settings_version', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.platformsettingshistory', to_field='version')),
            ],
            options={
                'indexes': [models.Index(condition=models.Q(('state', 'PENDING_APPROVAL')), fields=['created_at', 'id'], name='ledger_adjreq_pending_idx'), models.Index(fields=['requested_by', 'created_at', 'id'], name='ledger_adjreq_requester_idx'), models.Index(fields=['participant', 'created_at'], name='ledger_adjreq_participant_idx')],
                'constraints': [models.UniqueConstraint(fields=('ref',), name='ledger_adjreq_ref_key'), models.UniqueConstraint(fields=('requested_by', 'request_key'), name='ledger_adjreq_request_key'), models.UniqueConstraint(condition=models.Q(('applied_entry__isnull', False)), fields=('applied_entry',), name='ledger_adjreq_applied_key')],
            },
        ),
        migrations.CreateModel(
            name='ReversalRequest',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('amount', models.BigIntegerField()),
                ('reason', models.TextField()),
                ('state', models.CharField(max_length=16)),
                ('approval_required', models.BooleanField()),
                ('requested_role', models.CharField(max_length=16)),
                ('request_key', models.CharField(max_length=64)),
                ('request_hash', models.CharField(max_length=64)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('decided_at', models.DateTimeField(null=True)),
                ('decision_reason', models.TextField()),
                ('applied_entry', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
                ('decided_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('participant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('requested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('settings_version', models.ForeignKey(db_column='settings_version', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.platformsettingshistory', to_field='version')),
                ('target_entry', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.ledgerentry')),
            ],
            options={
                'indexes': [models.Index(condition=models.Q(('state', 'PENDING_APPROVAL')), fields=['created_at', 'id'], name='ledger_revreq_pending_idx'), models.Index(fields=['requested_by', 'created_at', 'id'], name='ledger_revreq_requester_idx'), models.Index(fields=['participant', 'created_at'], name='ledger_revreq_participant_idx')],
                'constraints': [models.UniqueConstraint(fields=('ref',), name='ledger_revreq_ref_key'), models.UniqueConstraint(fields=('requested_by', 'request_key'), name='ledger_revreq_request_key'), models.UniqueConstraint(condition=models.Q(('applied_entry__isnull', False)), fields=('applied_entry',), name='ledger_revreq_applied_key'), models.UniqueConstraint(condition=models.Q(('state__in', ['APPLIED', 'PENDING_APPROVAL'])), fields=('target_entry',), name='ledger_revreq_one_open')],
            },
        ),
        migrations.RunSQL(
            sql=[
                _add_checks("ledger_adjustmentrequest", _checks("adjreq", adjustment=True)),
                _add_checks("ledger_reversalrequest", _checks("revreq", adjustment=False)),
            ],
            reverse_sql=migrations.RunSQL.noop,  # the tables are dropped by the reverse of CreateModel
        ),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42): no row may exist when the request tables are unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
