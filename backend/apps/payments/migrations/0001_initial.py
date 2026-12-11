# 4.5 (docs/phase-4/4.5-PAYMENTS-CP0-PLAN.md section 4, as amended by docs/phase-4/4.5-4.6a-CP0-ADOPTION.md;
# FR-PAY-3, 3e, 8, 9, FR-DATA-3a, FR-DATA-4; SD-14, TD-41 (a), TD-42): the payment tables.
#
# * The REVOKE of UPDATE, DELETE and TRUNCATE on `payments_paymenthistory` from the runtime role is inside this
#   migration's own transaction, immediately after the table (SD-14, the 4.7a H-1 pattern). Self-contained on
#   purpose: a migration must not depend on later application code.
# * No parametrised `db_default`: only `created_at` and `received_at` use `Now()` (statement_timestamp()), and
#   `reason` / `applied_reason` use the empty string. Every composite foreign key is in `0002` (TD-41 (a)).
# * Every CHECK is written as SQL below; the state and flow CHECKs are generated from `apps/payments/types.py`
#   and tests/payments/test_payment_schema.py proves the text here equals the generator's. Every branch tests
#   a nullable column with IS [NOT] NULL, so no CHECK can evaluate to NULL and let a row through.
# * The partial unique indexes (FR-DATA-4, one open and one SUCCESS payment per target) are in the model state.
#   The gateway-id indexes are partial so that setting an id is a NON-key update: every payment update takes
#   only FOR NO KEY UPDATE (4.4b M-1), and a foreign key insert never waits on a payment lock.
# * Triggers (every role): payments are never deleted or truncated; the identity columns are immutable; the
#   gateway ids are set once; the state moves only along the drawn edges and nothing leaves a terminal state; a
#   payment is inserted INITIATED. History is append-only (also by privilege). A receipt decides once, from
#   RECEIVED, and keeps its raw payload unless it ends UNMATCHED or IGNORED (review M-3).
# * The reverse refuses while any row exists (TD-42): it locks the three tables first, then checks.
#
# NOT proven by the database (payments_verify checks them): that `state` equals the last history row, and that
# every payment has its payable's link row.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.db.models.functions.datetime


STATES = "'INITIATED', 'PENDING', 'SUCCESS', 'FAILED', 'CANCELLED', 'EXPIRED'"
GATEWAY_ID = "'^[A-Za-z0-9_-]{1,64}$'"
PAYMENT_CHECKS = [
    (
        "pay_flow_target",
        "(flow, target_type) IN (('REGISTRATION', 'REGISTRATION_ORDER'), ('TOPUP', 'TOPUP'), "
        "('ACCOMMODATION', 'ACCOMMODATION_APPLICATION'))",
    ),
    ("pay_amount", "amount_paise BETWEEN 1 AND 1000000000 AND currency = 'INR' AND target_id > 0"),
    (
        "pay_state_shape",
        "(state = 'INITIATED' AND gateway_payment_id IS NULL AND terminal_reason IS NULL "
        "AND applied_outcome IS NULL) "
        "OR (state = 'PENDING' AND gateway_order_id IS NOT NULL AND gateway_payment_id IS NULL "
        "AND terminal_reason IS NULL AND applied_outcome IS NULL) "
        "OR (state = 'SUCCESS' AND gateway_order_id IS NOT NULL AND gateway_payment_id IS NOT NULL "
        "AND decided_by_receipt_id IS NOT NULL AND terminal_reason IS NULL AND applied_outcome IS NOT NULL "
        "AND applied_outcome IN ('APPLIED', 'NOT_APPLIED')) "
        "OR (state IN ('FAILED', 'CANCELLED', 'EXPIRED') AND gateway_payment_id IS NULL "
        "AND terminal_reason IS NOT NULL AND applied_outcome IS NULL)",
    ),
    (
        "pay_reason_by_state",
        "terminal_reason IS NULL "
        "OR (state = 'EXPIRED' AND terminal_reason IN ('TIMEOUT', 'TARGET_DEADLINE', 'TARGET_EXPIRED')) "
        "OR (state = 'CANCELLED' AND terminal_reason IN ('TARGET_CLOSED', 'GATEWAY_CANCELLED', 'SUPERSEDED')) "
        "OR (state = 'FAILED' AND terminal_reason = 'GATEWAY_FAILED')",
    ),
    (
        "pay_applied_shape",
        "(applied_outcome IS NULL AND applied_reason = '') "
        "OR (applied_outcome IS NOT NULL AND applied_outcome = 'APPLIED' AND applied_reason = '') "
        "OR (applied_outcome IS NOT NULL AND applied_outcome = 'NOT_APPLIED' "
        "AND applied_reason ~ '^[A-Z_]{3,64}$')",
    ),
    ("pay_lease_shape", "order_lease_until IS NULL OR state = 'INITIATED'"),
    ("pay_deadline_source", "deadline_source IN ('SETTING', 'TARGET')"),
    ("pay_ref_format", "ref ~ '^PY-[0-9A-HJKMNP-TV-Z]{8}$'"),
    (
        "pay_gateway_format",
        "provider ~ '^[a-z]{2,16}$' "
        f"AND (gateway_order_id IS NULL OR gateway_order_id ~ {GATEWAY_ID}) "
        f"AND (gateway_payment_id IS NULL OR gateway_payment_id ~ {GATEWAY_ID}) "
        "AND (gateway_signature IS NULL OR (char_length(gateway_signature) BETWEEN 1 AND 512 AND gateway_signature ~ '^[ -~]+$'))",
    ),
]
RECEIPT_CHECKS = [
    (
        "rcpt_vocab",
        "event_kind IN ('CAPTURED', 'ATTEMPT_FAILED', 'ORDER_FAILED', 'CANCELLED', 'REFUNDED', 'DISPUTED', 'OTHER') "
        "AND source IN ('WEBHOOK', 'RECONCILIATION') "
        "AND outcome IN ('RECEIVED', 'APPLIED', 'DUPLICATE', 'ATTEMPT_FAILED', 'LATE_CAPTURE', "
        "'DUPLICATE_CAPTURE', 'ORDER_MISMATCH', 'AMOUNT_MISMATCH', 'REFUNDED', 'DISPUTED', 'UNMATCHED', 'IGNORED')",
    ),
    (
        "rcpt_format",
        "provider ~ '^[a-z]{2,16}$' AND event_key ~ '^[A-Za-z0-9_.:-]{1,128}$' "
        f"AND (gateway_order_id IS NULL OR gateway_order_id ~ {GATEWAY_ID}) "
        f"AND (gateway_payment_id IS NULL OR gateway_payment_id ~ {GATEWAY_ID}) "
        "AND (payment_ref IS NULL OR payment_ref ~ '^PY-[0-9A-HJKMNP-TV-Z]{8}$') "
        "AND (signature IS NULL OR (char_length(signature) BETWEEN 1 AND 512 AND signature ~ '^[ -~]+$')) "
        "AND (currency IS NULL OR currency = 'INR') "
        "AND (amount_paise IS NULL OR amount_paise BETWEEN 1 AND 1000000000)",
    ),
    (
        "rcpt_body",
        "body_sha256 ~ '^[0-9a-f]{64}$' AND body_bytes BETWEEN 1 AND 65536 "
        "AND ((raw_body IS NULL AND outcome IN ('UNMATCHED', 'IGNORED')) "
        "OR (raw_body IS NOT NULL AND octet_length(raw_body) BETWEEN 1 AND 65536 "
        "AND octet_length(raw_body) = body_bytes))",
    ),
    ("rcpt_source_shape", "(source = 'WEBHOOK') = (signature IS NOT NULL)"),
    (
        "rcpt_outcome_shape",
        "((outcome = 'RECEIVED') = (processed_at IS NULL)) AND ((outcome = 'UNMATCHED') = (payment_id IS NULL))",
    ),
]
HISTORY_CHECKS = [
    (
        "hist_vocab",
        f"to_state IN ({STATES}) AND (from_state IS NULL OR from_state IN ({STATES})) "
        "AND source IN ('INITIATE', 'GATEWAY_ORDER', 'WEBHOOK', 'RECONCILIATION', 'EXPIRY_JOB', 'TARGET_CLOSE') "
        "AND reason ~ '^[A-Z_]{0,64}$'",
    ),
    (
        "hist_edge",
        "(from_state IS NULL AND to_state = 'INITIATED') OR (from_state IS NOT NULL AND (from_state, to_state) IN "
        "(('INITIATED', 'PENDING'), ('INITIATED', 'EXPIRED'), ('INITIATED', 'CANCELLED'), ('PENDING', 'SUCCESS'), "
        "('PENDING', 'FAILED'), ('PENDING', 'CANCELLED'), ('PENDING', 'EXPIRED')))",
    ),
    (
        "hist_chain_shape",
        "(seq = 1 AND prev_seq IS NULL AND from_state IS NULL) "
        "OR (seq > 1 AND prev_seq IS NOT NULL AND prev_seq = seq - 1 AND from_state IS NOT NULL)",
    ),
]


def _add_checks(table, checks):
    clauses = ",\n    ".join(f"ADD CONSTRAINT {name} CHECK ({expression})" for name, expression in checks)
    return f"ALTER TABLE {table}\n    {clauses}"


CREATE_REFUSE_FUNCTION = """
CREATE FUNCTION payments_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'payment history is append-only and payment tables are never truncated: % refused', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

CREATE_PAYMENT_GUARD = """
CREATE FUNCTION payments_payment_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'payments are never deleted (FR-PAY-9)' USING ERRCODE = 'restrict_violation';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'INITIATED' THEN
            RAISE EXCEPTION 'a payment is created INITIATED (FR-PAY-8)' USING ERRCODE = 'restrict_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.state = 'SUCCESS' THEN
        -- The payable's callback decides `applied_outcome` after the state change (H-4), so a SUCCESS payment
        -- may change that one thing, once: APPLIED to NOT_APPLIED with a reason. Nothing else ever changes.
        IF NEW.state = 'SUCCESS' AND OLD.applied_outcome = 'APPLIED' AND NEW.applied_outcome = 'NOT_APPLIED'
           AND ROW(NEW.id, NEW.ref, NEW.flow, NEW.target_type, NEW.target_id, NEW.payer_id, NEW.amount_paise,
                   NEW.currency, NEW.state, NEW.provider, NEW.gateway_order_id, NEW.gateway_payment_id,
                   NEW.gateway_signature, NEW.decided_by_receipt_id, NEW.expires_at, NEW.deadline_source,
                   NEW.settings_version, NEW.terminal_reason, NEW.order_lease_until, NEW.correlation_id,
                   NEW.created_at, NEW.state_changed_at)
              IS NOT DISTINCT FROM
              ROW(OLD.id, OLD.ref, OLD.flow, OLD.target_type, OLD.target_id, OLD.payer_id, OLD.amount_paise,
                  OLD.currency, OLD.state, OLD.provider, OLD.gateway_order_id, OLD.gateway_payment_id,
                  OLD.gateway_signature, OLD.decided_by_receipt_id, OLD.expires_at, OLD.deadline_source,
                  OLD.settings_version, OLD.terminal_reason, OLD.order_lease_until, OLD.correlation_id,
                  OLD.created_at, OLD.state_changed_at)
        THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION 'a SUCCESS payment never changes, except APPLIED to NOT_APPLIED once (FR-PAY-8)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state IN ('FAILED', 'CANCELLED', 'EXPIRED') THEN
        RAISE EXCEPTION 'a payment in a terminal state never changes (FR-PAY-8)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.flow, NEW.target_type, NEW.target_id, NEW.payer_id, NEW.amount_paise,
           NEW.currency, NEW.provider, NEW.expires_at, NEW.deadline_source, NEW.settings_version,
           NEW.correlation_id, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.flow, OLD.target_type, OLD.target_id, OLD.payer_id, OLD.amount_paise,
           OLD.currency, OLD.provider, OLD.expires_at, OLD.deadline_source, OLD.settings_version,
           OLD.correlation_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a payment identity column never changes (FR-PAY-3e, FR-PAY-9)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.gateway_order_id IS NOT NULL AND NEW.gateway_order_id IS DISTINCT FROM OLD.gateway_order_id THEN
        RAISE EXCEPTION 'a gateway order id is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state <> OLD.state AND (OLD.state, NEW.state) NOT IN (
        ('INITIATED', 'PENDING'), ('INITIATED', 'EXPIRED'), ('INITIATED', 'CANCELLED'), ('PENDING', 'SUCCESS'),
        ('PENDING', 'FAILED'), ('PENDING', 'CANCELLED'), ('PENDING', 'EXPIRED'))
    THEN
        RAISE EXCEPTION 'a payment state moves only along the drawn edges (FR-PAY-8)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_RECEIPT_GUARD = """
CREATE FUNCTION payments_receipt_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'webhook receipts are never deleted (FR-PAY-9)' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.outcome <> 'RECEIVED' OR NEW.outcome = 'RECEIVED' THEN
        RAISE EXCEPTION 'a webhook receipt is decided once, from RECEIVED' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.provider, NEW.event_key, NEW.event_kind, NEW.gateway_order_id, NEW.gateway_payment_id,
           NEW.payment_ref, NEW.amount_paise, NEW.currency, NEW.payment_id, NEW.body_sha256, NEW.body_bytes,
           NEW.signature, NEW.signed_at, NEW.source, NEW.received_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.provider, OLD.event_key, OLD.event_kind, OLD.gateway_order_id, OLD.gateway_payment_id,
           OLD.payment_ref, OLD.amount_paise, OLD.currency, OLD.payment_id, OLD.body_sha256, OLD.body_bytes,
           OLD.signature, OLD.signed_at, OLD.source, OLD.received_at)
       OR (NEW.raw_body IS NOT NULL AND NEW.raw_body IS DISTINCT FROM OLD.raw_body)
    THEN
        RAISE EXCEPTION 'a webhook receipt keeps its verified fields; only its raw payload may be dropped'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TRIGGERS = [
    CREATE_REFUSE_FUNCTION,
    CREATE_PAYMENT_GUARD,
    CREATE_RECEIPT_GUARD,
    "CREATE TRIGGER payments_history_append_only BEFORE UPDATE OR DELETE ON payments_paymenthistory "
    "FOR EACH ROW EXECUTE FUNCTION payments_refuse_change()",
    "CREATE TRIGGER payments_history_no_truncate BEFORE TRUNCATE ON payments_paymenthistory "
    "FOR EACH STATEMENT EXECUTE FUNCTION payments_refuse_change()",
    "CREATE TRIGGER payments_payment_guard BEFORE INSERT OR UPDATE OR DELETE ON payments_payment "
    "FOR EACH ROW EXECUTE FUNCTION payments_payment_guard()",
    "CREATE TRIGGER payments_payment_no_truncate BEFORE TRUNCATE ON payments_payment "
    "FOR EACH STATEMENT EXECUTE FUNCTION payments_refuse_change()",
    "CREATE TRIGGER payments_receipt_guard BEFORE UPDATE OR DELETE ON payments_webhookreceipt "
    "FOR EACH ROW EXECUTE FUNCTION payments_receipt_guard()",
    "CREATE TRIGGER payments_receipt_no_truncate BEFORE TRUNCATE ON payments_webhookreceipt "
    "FOR EACH STATEMENT EXECUTE FUNCTION payments_refuse_change()",
]
DROP_TRIGGERS = [
    "DROP TRIGGER payments_receipt_no_truncate ON payments_webhookreceipt",
    "DROP TRIGGER payments_receipt_guard ON payments_webhookreceipt",
    "DROP TRIGGER payments_payment_no_truncate ON payments_payment",
    "DROP TRIGGER payments_payment_guard ON payments_payment",
    "DROP TRIGGER payments_history_no_truncate ON payments_paymenthistory",
    "DROP TRIGGER payments_history_append_only ON payments_paymenthistory",
    "DROP FUNCTION payments_receipt_guard()",
    "DROP FUNCTION payments_payment_guard()",
    "DROP FUNCTION payments_refuse_change()",
]


def revoke_history_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
        table=sql.Identifier("payments_paymenthistory"), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the payment tables: never while one holds a row (TD-42, FR-PAY-9). The three tables
    are locked first, so no payment slips in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    tables = ("payments_payment", "payments_webhookreceipt", "payments_paymenthistory")
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")
        for table in tables:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply payments.0001: {table} holds rows (TD-42, FR-PAY-9).")


class Migration(migrations.Migration):
    atomic = True  # the tables, the REVOKE, the checks and the triggers commit together or not at all

    initial = True

    dependencies = [
        ('festival', '0006_payment_settings'),
        ('accounts', '0004_emailotp_last_failed_at'),
    ]

    operations = [
        migrations.CreateModel(
            name='Payment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('flow', models.CharField(max_length=13)),
                ('target_type', models.CharField(max_length=25)),
                ('target_id', models.BigIntegerField()),
                ('amount_paise', models.BigIntegerField()),
                ('currency', models.CharField(max_length=3)),
                ('state', models.CharField(max_length=9)),
                ('provider', models.CharField(max_length=16)),
                ('gateway_order_id', models.CharField(max_length=64, null=True)),
                ('gateway_payment_id', models.CharField(max_length=64, null=True)),
                ('gateway_signature', models.CharField(max_length=512, null=True)),
                ('decided_by_receipt_id', models.BigIntegerField(null=True)),
                ('expires_at', models.DateTimeField()),
                ('deadline_source', models.CharField(max_length=7)),
                ('terminal_reason', models.CharField(max_length=20, null=True)),
                ('applied_outcome', models.CharField(max_length=11, null=True)),
                ('applied_reason', models.CharField(db_default='', default='', max_length=64)),
                ('order_lease_until', models.DateTimeField(null=True)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('state_changed_at', models.DateTimeField()),
                ('payer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('settings_version', models.ForeignKey(db_column='settings_version', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.platformsettingshistory', to_field='version')),
            ],
        ),
        migrations.CreateModel(
            name='PaymentHistory',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('seq', models.IntegerField()),
                ('prev_seq', models.IntegerField(null=True)),
                ('from_state', models.CharField(max_length=9, null=True)),
                ('to_state', models.CharField(max_length=9)),
                ('source', models.CharField(max_length=14)),
                ('reason', models.CharField(db_default='', default='', max_length=64)),
                ('receipt_id', models.BigIntegerField(null=True)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('payment', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='history', to='payments.payment')),
            ],
        ),
        # SD-14: the REVOKE inside this migration's transaction, immediately after the history table.
        migrations.RunPython(revoke_history_mutation, migrations.RunPython.noop),
        migrations.CreateModel(
            name='WebhookReceipt',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('provider', models.CharField(max_length=16)),
                ('event_key', models.CharField(max_length=128)),
                ('event_kind', models.CharField(max_length=14)),
                ('gateway_order_id', models.CharField(max_length=64, null=True)),
                ('gateway_payment_id', models.CharField(max_length=64, null=True)),
                ('payment_ref', models.CharField(max_length=11, null=True)),
                ('amount_paise', models.BigIntegerField(null=True)),
                ('currency', models.CharField(max_length=3, null=True)),
                ('raw_body', models.BinaryField(null=True)),
                ('body_sha256', models.CharField(max_length=64)),
                ('body_bytes', models.IntegerField()),
                ('signature', models.CharField(max_length=512, null=True)),
                ('signed_at', models.DateTimeField(null=True)),
                ('source', models.CharField(max_length=14)),
                ('outcome', models.CharField(max_length=17)),
                ('received_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('processed_at', models.DateTimeField(null=True)),
                ('payment', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='receipts', to='payments.payment')),
            ],
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(condition=models.Q(('state__in', ['INITIATED', 'PENDING'])), fields=['expires_at', 'id'], name='pay_due_idx'),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['payer', 'created_at'], name='pay_payer_idx'),
        ),
        migrations.AddIndex(
            model_name='payment',
            index=models.Index(fields=['flow', 'created_at'], name='pay_flow_created_idx'),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.UniqueConstraint(fields=('ref',), name='pay_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.UniqueConstraint(fields=('id', 'target_type', 'target_id'), name='pay_target_key'),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.UniqueConstraint(condition=models.Q(('gateway_payment_id__isnull', False)), fields=('gateway_payment_id',), name='pay_gateway_payment_key'),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.UniqueConstraint(condition=models.Q(('gateway_order_id__isnull', False)), fields=('provider', 'gateway_order_id'), name='pay_gateway_order_key'),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.UniqueConstraint(condition=models.Q(('state__in', ['INITIATED', 'PENDING'])), fields=('target_type', 'target_id'), name='pay_one_open'),
        ),
        migrations.AddConstraint(
            model_name='payment',
            constraint=models.UniqueConstraint(condition=models.Q(('state', 'SUCCESS')), fields=('target_type', 'target_id'), name='pay_one_success'),
        ),
        migrations.AddConstraint(
            model_name='paymenthistory',
            constraint=models.UniqueConstraint(fields=('payment', 'seq'), name='hist_seq_key'),
        ),
        migrations.AddConstraint(
            model_name='paymenthistory',
            constraint=models.UniqueConstraint(fields=('payment', 'to_state'), name='hist_state_once'),
        ),
        migrations.AddConstraint(
            model_name='paymenthistory',
            constraint=models.UniqueConstraint(fields=('payment', 'seq', 'to_state'), name='hist_chain_target'),
        ),
        migrations.AddIndex(
            model_name='webhookreceipt',
            index=models.Index(fields=['payment', 'id'], name='rcpt_payment_idx'),
        ),
        migrations.AddIndex(
            model_name='webhookreceipt',
            index=models.Index(condition=models.Q(('outcome', 'RECEIVED')), fields=['received_at', 'id'], name='rcpt_received_idx'),
        ),
        migrations.AddConstraint(
            model_name='webhookreceipt',
            constraint=models.UniqueConstraint(fields=('provider', 'event_key'), name='rcpt_event_key'),
        ),
        migrations.AddConstraint(
            model_name='webhookreceipt',
            constraint=models.UniqueConstraint(fields=('id', 'payment'), name='rcpt_owner_key'),
        ),
        migrations.RunSQL(
            sql=[
                _add_checks("payments_payment", PAYMENT_CHECKS),
                _add_checks("payments_webhookreceipt", RECEIPT_CHECKS),
                _add_checks("payments_paymenthistory", HISTORY_CHECKS),
            ],
            reverse_sql=migrations.RunSQL.noop,  # the tables are dropped by the reverse of CreateModel
        ),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42): no row may exist when the payment tables are unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
