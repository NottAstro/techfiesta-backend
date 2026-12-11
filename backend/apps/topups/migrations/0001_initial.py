# 4.11a (docs/phase-4/4.11a-TOPUPS-CP0-PLAN.md section 4; TU-3; SD-14): the top-up record and its payment link.
#
# * The REVOKE of UPDATE, DELETE and TRUNCATE on `topups_topuppayment` from the runtime role is inside this
#   migration's own transaction (SD-14), immediately after the table. Self-contained on purpose: a migration
#   must not depend on later application code (the 4.7a H-1 finding class).
# * No parametrised `db_default`: only the link's `created_at` uses `Now()`; the service sets the top-up's
#   `created_at` (the posting instant, TU-11). Every composite foreign key is in `0002` (TD-41 (a)). The plain
#   foreign keys are DEFERRABLE INITIALLY DEFERRED (Django's default).
# * Every CHECK is written as SQL below and tests every nullable column with IS [NOT] NULL, so no CHECK can
#   evaluate to NULL and let a row through. The columns set at resolution (`credit_entry_id`,
#   `confirmation_email_id`) have PARTIAL unique indexes (declared below), so the resolution UPDATE is not a
#   key update (4.4b M-1); `ref` and `pending_entry_id` are never updated.
# * The target type of the link is the literal 'TOPUP' of `payments.types.TargetType.TOPUP`; a schema test
#   compares the literal with the constant (adoption M-1).
# * Triggers (every role): a top-up is never deleted or truncated and changes once, from AWAITING_PAYMENT to
#   CREDITED or UNFULFILLED, touching only the resolution columns; the link is append-only.
# * The reverse refuses while any row exists (TD-42): it locks both tables first, then checks.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

CHECKS = [
    (
        "topups_topup",
        "topups_ref_format",
        "ref ~ '^TU-[0-9A-HJKMNP-TV-Z]{8}$'",
    ),
    (
        "topups_topup",
        "topups_amounts",
        # FR-TOP-11: the stored computation, proved. Whole rupees (B-2); at most 10^9 coins (ledger MAX_AMOUNT).
        "amount_paise BETWEEN 100 AND 1000000000 AND amount_paise % 100 = 0 "
        "AND rate_coins_per_rupee BETWEEN 1 AND 10000 AND coins BETWEEN 1 AND 1000000000 "
        "AND coins = (amount_paise / 100) * rate_coins_per_rupee",
    ),
    ("topups_topup", "topups_terms", "terms_version >= 1"),
    (
        "topups_topup",
        "topups_window",
        # B-3: the window is clamped by the coin expiry the participant was shown.
        "expires_at > created_at AND (disclosed_expiry_at IS NULL OR expires_at <= disclosed_expiry_at)",
    ),
    (
        "topups_topup",
        "topups_state_shape",
        # One branch per state; an unknown state matches none. Every nullable column is tested with IS [NOT] NULL.
        "(state = 'AWAITING_PAYMENT' AND close_reason IS NULL AND credit_entry_id IS NULL "
        "AND confirmation_email_id IS NULL AND resolved_at IS NULL) "
        "OR (state = 'CREDITED' AND close_reason IS NULL AND credit_entry_id IS NOT NULL "
        "AND confirmation_email_id IS NOT NULL AND resolved_at IS NOT NULL) "
        "OR (state = 'UNFULFILLED' AND close_reason IS NOT NULL "
        "AND close_reason IN ('PAYMENT_FAILED', 'PAYMENT_CANCELLED', 'EXPIRED', 'SPENDING_CLOSED') "
        "AND credit_entry_id IS NULL AND confirmation_email_id IS NULL AND resolved_at IS NOT NULL)",
    ),
    # Generated from payments.types.TargetType.TOPUP; the schema test compares the two.
    ("topups_topuppayment", "topups_topuppayment_type", "target_type = 'TOPUP'"),
]

TABLES = ("topups_topup", "topups_topuppayment")

CREATE_REFUSE_FUNCTION = """
CREATE FUNCTION topups_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'topups: % on % refused (append-only or never deleted or truncated; SD-14)',
        TG_OP, TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END;
$$
"""

CREATE_TOPUP_GUARD = """
CREATE FUNCTION topups_topup_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a top-up is never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state <> 'AWAITING_PAYMENT' OR NEW.state = 'AWAITING_PAYMENT'
       OR ROW(NEW.id, NEW.ref, NEW.payer_id, NEW.amount_paise, NEW.rate_coins_per_rupee, NEW.coins,
              NEW.settings_version, NEW.terms_version, NEW.disclosed_expiry_at, NEW.expires_at,
              NEW.pending_entry_id, NEW.correlation_id, NEW.created_at)
          IS DISTINCT FROM
          ROW(OLD.id, OLD.ref, OLD.payer_id, OLD.amount_paise, OLD.rate_coins_per_rupee, OLD.coins,
              OLD.settings_version, OLD.terms_version, OLD.disclosed_expiry_at, OLD.expires_at,
              OLD.pending_entry_id, OLD.correlation_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a top-up changes once, from AWAITING_PAYMENT to a resolved state, and only its resolution columns'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TRIGGERS = [
    CREATE_REFUSE_FUNCTION,
    CREATE_TOPUP_GUARD,
    "CREATE TRIGGER topups_topup_guard BEFORE UPDATE OR DELETE ON topups_topup "
    "FOR EACH ROW EXECUTE FUNCTION topups_topup_guard()",
    "CREATE TRIGGER topups_topuppayment_append_only BEFORE UPDATE OR DELETE ON topups_topuppayment "
    "FOR EACH ROW EXECUTE FUNCTION topups_refuse_change()",
] + [
    f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
    "FOR EACH STATEMENT EXECUTE FUNCTION topups_refuse_change()"
    for table in TABLES
]
DROP_TRIGGERS = (
    [f"DROP TRIGGER {table}_no_truncate ON {table}" for table in reversed(TABLES)]
    + [
        "DROP TRIGGER topups_topuppayment_append_only ON topups_topuppayment",
        "DROP TRIGGER topups_topup_guard ON topups_topup",
        "DROP FUNCTION topups_topup_guard()",
        "DROP FUNCTION topups_refuse_change()",
    ]
)


def revoke_link_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
        table=sql.Identifier("topups_topuppayment"), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the top-up tables: never while either holds a row (TD-42). Both are locked first, so
    nothing can slip in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE MODE")
        for table in TABLES:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")  # noqa: S608
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply topups.0001: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    atomic = True  # the tables, the REVOKE, the checks and the triggers commit together or not at all
    initial = True

    dependencies = [
        ('festival', '0008_topup_settings'),  # renumbered at integration (CADO-02: festival 0010)
        ('ledger', '0005_prediction_bonus_link'),
        ('notifications', '0002_email_templates'),
        ('payments', '0002_composite_keys'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='TopUp',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('amount_paise', models.BigIntegerField()),
                ('rate_coins_per_rupee', models.IntegerField()),
                ('coins', models.BigIntegerField()),
                ('terms_version', models.SmallIntegerField()),
                ('disclosed_expiry_at', models.DateTimeField(null=True)),
                ('state', models.CharField(max_length=16)),
                ('close_reason', models.CharField(max_length=17, null=True)),
                ('expires_at', models.DateTimeField()),
                ('pending_entry_id', models.BigIntegerField()),
                ('credit_entry_id', models.BigIntegerField(null=True)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField()),
                ('resolved_at', models.DateTimeField(null=True)),
                ('confirmation_email', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='notifications.emaillog')),
                ('payer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('settings_version', models.ForeignKey(db_column='settings_version', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.platformsettingshistory', to_field='version')),
            ],
        ),
        migrations.CreateModel(
            name='TopUpPayment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('payment_id', models.BigIntegerField()),
                ('target_type', models.CharField(max_length=25)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('topup', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='topups.topup')),
            ],
        ),
        # SD-14: the REVOKE inside this migration's transaction, immediately after the link table.
        migrations.RunPython(revoke_link_mutation, migrations.RunPython.noop),
        migrations.AddIndex(
            model_name='topup',
            index=models.Index(fields=['payer', 'state', 'expires_at'], name='topups_payer_idx'),
        ),
        migrations.AddIndex(
            model_name='topup',
            index=models.Index(condition=models.Q(('state', 'AWAITING_PAYMENT')), fields=['expires_at', 'id'], name='topups_due_idx'),
        ),
        migrations.AddConstraint(
            model_name='topup',
            constraint=models.UniqueConstraint(fields=('ref',), name='topups_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='topup',
            constraint=models.UniqueConstraint(fields=('pending_entry_id',), name='topups_pending_entry_key'),
        ),
        migrations.AddConstraint(
            model_name='topup',
            constraint=models.UniqueConstraint(condition=models.Q(('credit_entry_id__isnull', False)), fields=('credit_entry_id',), name='topups_credit_entry_key'),
        ),
        migrations.AddConstraint(
            model_name='topup',
            constraint=models.UniqueConstraint(condition=models.Q(('confirmation_email__isnull', False)), fields=('confirmation_email',), name='topups_email_key'),
        ),
        migrations.AddIndex(
            model_name='topuppayment',
            index=models.Index(fields=['topup', 'id'], name='topups_topuppayment_topup_idx'),
        ),
        migrations.AddConstraint(
            model_name='topuppayment',
            constraint=models.UniqueConstraint(fields=('payment_id',), name='topups_topuppayment_payment_key'),
        ),
        migrations.RunSQL(
            sql=[
                f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expression})"
                for table, name, expression in CHECKS
            ],
            reverse_sql=migrations.RunSQL.noop,  # the tables are dropped by the reverse of CreateModel
        ),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42): no row may exist when the tables are unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
