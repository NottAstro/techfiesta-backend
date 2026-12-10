# 4.4a (docs/phase-4/4.4-LEDGER-CP0-PLAN.md section 4; LG-2 to LG-6, LG-11; SD-14, SD-114): the coin ledger tables.
#
# * The REVOKE of UPDATE, DELETE and TRUNCATE on `ledger_ledgerentry` from the runtime role is inside this
#   migration's own transaction (SD-14, FR-LDG-12), immediately after the table. Self-contained on purpose: a
#   migration must not depend on later application code.
# * No parametrised `db_default`: only `created_at` and `updated_at` use `Now()`; the engine writes every other
#   value explicitly. Every composite foreign key is in `0002` (TD-41 (a)).
# * Every CHECK is written as SQL below. The effects CHECK is generated from `apps/ledger/types.py` (LG-11);
#   tests/ledger/test_ledger_schema.py proves the text here equals the generator's. Every branch tests the
#   nullable columns with IS [NOT] NULL, so no CHECK can evaluate to NULL and let a row through.
# * Triggers (LG-3, LG-6, the NULL-safe balance guard): the ledger entry table refuses UPDATE, DELETE and
#   TRUNCATE for every role; a hold changes once (ACTIVE to SETTLED or RELEASED) and is never deleted; a balance
#   row's `last_seq` only increases and the row is never deleted; TRUNCATE is refused on all three tables.
# * The reverse refuses while any row exists (TD-42): it locks the three tables first, then checks.

from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.db.models.functions.datetime

ENTRY_CHECKS = [
    ("ledger_entry_type_valid", "type IN ('REGISTRATION_REWARD', 'REFERRAL_REWARD', 'QUEST_REWARD', 'CHALLENGE_REWARD', 'WINNER_REWARD', 'LEADERBOARD_REWARD', 'PREDICTION_BONUS', 'TOPUP_CREDIT', 'MANUAL_CREDIT', 'CHALLENGE_ACCEPT_FEE', 'PREDICTION_HOLD', 'REDEMPTION_HOLD', 'PREDICTION_LOSS', 'REDEMPTION_DEBIT', 'PREDICTION_RETURN', 'REDEMPTION_RETURN', 'MANUAL_DEBIT', 'EXPIRY', 'TOPUP_REVERSAL', 'REVERSAL', 'ADJUSTMENT', 'TOPUP_PENDING', 'VENDOR_SETTLEMENT')"),
    ("ledger_entry_direction_valid", "direction IS NULL OR direction IN ('CREDIT', 'DEBIT')"),
    ("ledger_entry_amount_range", "amount BETWEEN 1 AND 1000000000 AND shortfall BETWEEN 0 AND amount"),
    ("ledger_entry_effects", "CASE WHEN type IN ('REGISTRATION_REWARD', 'REFERRAL_REWARD', 'QUEST_REWARD', 'CHALLENGE_REWARD', 'WINNER_REWARD', 'LEADERBOARD_REWARD', 'PREDICTION_BONUS', 'TOPUP_CREDIT', 'MANUAL_CREDIT') THEN direction IS NULL AND shortfall = 0 AND balance_effect = amount AND held_effect = 0 WHEN type IN ('CHALLENGE_ACCEPT_FEE', 'MANUAL_DEBIT', 'EXPIRY') THEN direction IS NULL AND shortfall = 0 AND balance_effect = -amount AND held_effect = 0 WHEN type = 'TOPUP_REVERSAL' THEN direction IS NULL AND balance_effect = shortfall - amount AND held_effect = 0 WHEN type IN ('PREDICTION_HOLD', 'REDEMPTION_HOLD') THEN direction IS NULL AND shortfall = 0 AND balance_effect = 0 AND held_effect = amount WHEN type IN ('PREDICTION_LOSS', 'REDEMPTION_DEBIT') THEN direction IS NULL AND shortfall = 0 AND balance_effect = -amount AND held_effect = -amount WHEN type IN ('PREDICTION_RETURN', 'REDEMPTION_RETURN') THEN direction IS NULL AND shortfall = 0 AND balance_effect = 0 AND held_effect = -amount WHEN type IN ('TOPUP_PENDING', 'VENDOR_SETTLEMENT') THEN direction IS NULL AND shortfall = 0 AND balance_effect = 0 AND held_effect = 0 WHEN type = 'REVERSAL' THEN direction IS NOT NULL AND held_effect = 0 AND ((direction = 'CREDIT' AND shortfall = 0 AND balance_effect = amount) OR (direction = 'DEBIT' AND balance_effect = shortfall - amount)) WHEN type = 'ADJUSTMENT' THEN direction IS NOT NULL AND held_effect = 0 AND shortfall = 0 AND ((direction = 'CREDIT' AND balance_effect = amount) OR (direction = 'DEBIT' AND balance_effect = -amount)) ELSE false END"),
    ("ledger_entry_abs_effect", "abs_effect = abs(balance_effect)"),
    ("ledger_entry_shortfall_exhausts", "shortfall = 0 OR balance_after = held_after"),
    (
        "ledger_entry_chain_shape",
        "(seq = 1 AND prev_seq IS NULL AND prev_balance_after IS NULL AND prev_held_after IS NULL "
        "AND balance_after = balance_effect AND held_after = held_effect) "
        "OR (seq > 1 AND prev_seq IS NOT NULL AND prev_balance_after IS NOT NULL AND prev_held_after IS NOT NULL "
        "AND prev_seq = seq - 1 AND prev_balance_after = balance_after - balance_effect "
        "AND prev_held_after = held_after - held_effect)",
    ),
    (
        "ledger_entry_balance_bounds",
        "balance_after >= 0 AND held_after >= 0 AND held_after <= balance_after",
    ),
    ("ledger_entry_linked_shape", "(type IN ('PREDICTION_LOSS', 'REDEMPTION_DEBIT', 'PREDICTION_RETURN', 'REDEMPTION_RETURN', 'TOPUP_REVERSAL', 'REVERSAL', 'ADJUSTMENT')) = (linked_entry_id IS NOT NULL) AND (linked_entry_id IS NULL OR linked_entry_id <> id)"),
    (
        "ledger_entry_reverses_shape",
        "(type IN ('REVERSAL', 'TOPUP_REVERSAL')) = (reverses_id IS NOT NULL) "
        "AND (reverses_id IS NULL OR reverses_id IS NOT DISTINCT FROM linked_entry_id)",
    ),
    ("ledger_entry_reason_shape", "char_length(reason) <= 2000 AND (btrim(reason) <> '' OR type NOT IN ('MANUAL_CREDIT', 'MANUAL_DEBIT', 'TOPUP_REVERSAL', 'REVERSAL', 'ADJUSTMENT'))"),
    (
        "ledger_entry_actor_shape",
        "actor_type IN ('PARTICIPANT', 'STAFF', 'SYSTEM') AND (actor_type = 'SYSTEM') = (actor_id IS NULL)",
    ),
    (
        "ledger_entry_key_format",
        "idempotency_key ~ '^[A-Z_]{3,24}:[a-z_]{1,32}:[A-Za-z0-9_-]{1,64}:[0-9]{1,19}$'",
    ),
    ("ledger_entry_ref_format", "ref ~ '^TX-[0-9A-HJKMNP-TV-Z]{8}$'"),
    (
        "ledger_entry_source_format",
        "source_type ~ '^[a-z_]{1,32}$' AND source_id ~ '^[A-Za-z0-9_-]{1,64}$'",
    ),
]
HOLD_CHECKS = [
    ("ledger_hold_kind_valid", "kind IN ('PREDICTION', 'REDEMPTION')"),
    ("ledger_hold_state_valid", "state IN ('ACTIVE', 'SETTLED', 'RELEASED')"),
    ("ledger_hold_amount_range", "amount BETWEEN 1 AND 1000000000"),
    (
        "ledger_hold_expiry_by_kind",
        "(kind = 'PREDICTION' AND expires_at IS NULL) "
        "OR (kind = 'REDEMPTION' AND expires_at IS NOT NULL AND expires_at > created_at)",
    ),
    (
        "ledger_hold_resolution_shape",
        "(state = 'ACTIVE' AND resolution_entry_id IS NULL AND resolved_at IS NULL) "
        "OR (state IN ('SETTLED', 'RELEASED') AND resolution_entry_id IS NOT NULL AND resolved_at IS NOT NULL)",
    ),
    ("ledger_hold_ref_format", "ref ~ '^HD-[0-9A-HJKMNP-TV-Z]{8}$'"),
    (
        "ledger_hold_source_format",
        "source_type ~ '^[a-z_]{1,32}$' AND source_id ~ '^[A-Za-z0-9_-]{1,64}$'",
    ),
]
BALANCE_CHECKS = [
    ("ledger_balance_bounds", "balance >= 0 AND held >= 0 AND held <= balance"),
    (
        "ledger_balance_empty_shape",
        "(last_seq IS NULL AND balance = 0 AND held = 0) OR (last_seq IS NOT NULL AND last_seq >= 1)",
    ),
]


def _add_checks(table, checks):
    clauses = ",\n    ".join(f"ADD CONSTRAINT {name} CHECK ({expression})" for name, expression in checks)
    return f"ALTER TABLE {table}\n    {clauses}"


CREATE_REFUSE_FUNCTION = """
CREATE FUNCTION ledger_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'ledger entries are append-only: % refused (FR-LDG-12)', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

CREATE_HOLD_GUARD = """
CREATE FUNCTION ledger_hold_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'ledger holds are never deleted (FR-LDG-12)' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state <> 'ACTIVE' OR NEW.state = 'ACTIVE'
       OR ROW(NEW.id, NEW.ref, NEW.participant_id, NEW.kind, NEW.amount, NEW.hold_entry_id, NEW.source_type,
              NEW.source_id, NEW.expires_at, NEW.created_at)
          IS DISTINCT FROM
          ROW(OLD.id, OLD.ref, OLD.participant_id, OLD.kind, OLD.amount, OLD.hold_entry_id, OLD.source_type,
              OLD.source_id, OLD.expires_at, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a ledger hold changes once, from ACTIVE to SETTLED or RELEASED (FR-LDG-19)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_BALANCE_GUARD = """
CREATE FUNCTION ledger_balance_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'ledger balances are never deleted (FR-LDG-12)' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.participant_id <> OLD.participant_id THEN
        RAISE EXCEPTION 'a ledger balance never changes participant' USING ERRCODE = 'restrict_violation';
    END IF;
    -- NULL-safe: a change to NULL, and an unchanged or lower last_seq, are refused explicitly.
    IF NEW.last_seq IS NULL OR (OLD.last_seq IS NOT NULL AND NEW.last_seq <= OLD.last_seq) THEN
        RAISE EXCEPTION 'a ledger balance may only move forward to a higher last_seq'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TRIGGERS = [
    CREATE_REFUSE_FUNCTION,
    CREATE_HOLD_GUARD,
    CREATE_BALANCE_GUARD,
    "CREATE TRIGGER ledger_entry_append_only BEFORE UPDATE OR DELETE ON ledger_ledgerentry "
    "FOR EACH ROW EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_entry_no_truncate BEFORE TRUNCATE ON ledger_ledgerentry "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_hold_guard BEFORE UPDATE OR DELETE ON ledger_hold "
    "FOR EACH ROW EXECUTE FUNCTION ledger_hold_guard()",
    "CREATE TRIGGER ledger_hold_no_truncate BEFORE TRUNCATE ON ledger_hold "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_refuse_change()",
    "CREATE TRIGGER ledger_balance_guard BEFORE UPDATE OR DELETE ON ledger_balance "
    "FOR EACH ROW EXECUTE FUNCTION ledger_balance_guard()",
    "CREATE TRIGGER ledger_balance_no_truncate BEFORE TRUNCATE ON ledger_balance "
    "FOR EACH STATEMENT EXECUTE FUNCTION ledger_refuse_change()",
]
DROP_TRIGGERS = [
    "DROP TRIGGER ledger_balance_no_truncate ON ledger_balance",
    "DROP TRIGGER ledger_balance_guard ON ledger_balance",
    "DROP TRIGGER ledger_hold_no_truncate ON ledger_hold",
    "DROP TRIGGER ledger_hold_guard ON ledger_hold",
    "DROP TRIGGER ledger_entry_no_truncate ON ledger_ledgerentry",
    "DROP TRIGGER ledger_entry_append_only ON ledger_ledgerentry",
    "DROP FUNCTION ledger_balance_guard()",
    "DROP FUNCTION ledger_hold_guard()",
    "DROP FUNCTION ledger_refuse_change()",
]


def revoke_ledger_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
        table=sql.Identifier("ledger_ledgerentry"), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the ledger: never while it holds a row (TD-42). The three tables are locked first, so
    no posting can slip in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    tables = ("ledger_ledgerentry", "ledger_hold", "ledger_balance")
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(tables) + " IN SHARE MODE")
        for table in tables:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply ledger.0001: {table} holds rows (TD-42, FR-LDG-12).")


class Migration(migrations.Migration):

    atomic = True  # the tables, the REVOKE, the checks and the triggers commit together or not at all
    initial = True

    dependencies = [
        ("accounts", "0004_emailotp_last_failed_at"),
        ("festival", "0004_coin_settings"),
    ]

    operations = [
        migrations.CreateModel(
            name="LedgerEntry",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                ("seq", models.IntegerField()),
                ("prev_seq", models.IntegerField(null=True)),
                ("type", models.CharField(max_length=24)),
                ("direction", models.CharField(max_length=6, null=True)),
                ("amount", models.BigIntegerField()),
                ("shortfall", models.BigIntegerField()),
                ("balance_effect", models.BigIntegerField()),
                ("held_effect", models.BigIntegerField()),
                ("abs_effect", models.BigIntegerField()),
                ("balance_after", models.BigIntegerField()),
                ("held_after", models.BigIntegerField()),
                ("prev_balance_after", models.BigIntegerField(null=True)),
                ("prev_held_after", models.BigIntegerField(null=True)),
                ("idempotency_key", models.CharField(max_length=200)),
                ("correlation_id", models.UUIDField()),
                ("source_type", models.CharField(max_length=32)),
                ("source_id", models.CharField(max_length=64)),
                ("actor_type", models.CharField(max_length=11)),
                ("reason", models.TextField()),
                ("reverses_id", models.BigIntegerField(null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("actor", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("linked_entry", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="ledger.ledgerentry")),
                ("participant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("settings_version", models.ForeignKey(db_column="settings_version", on_delete=django.db.models.deletion.PROTECT, related_name="+", to="festival.platformsettingshistory", to_field="version")),
            ],
        ),
        # SD-14: the REVOKE inside this migration's transaction, immediately after the table (LG-3).
        migrations.RunPython(revoke_ledger_mutation, migrations.RunPython.noop),
        migrations.CreateModel(
            name="Hold",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("ref", models.CharField(max_length=11)),
                ("kind", models.CharField(max_length=10)),
                ("amount", models.BigIntegerField()),
                ("state", models.CharField(max_length=8)),
                ("source_type", models.CharField(max_length=32)),
                ("source_id", models.CharField(max_length=64)),
                ("expires_at", models.DateTimeField(null=True)),
                ("created_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ("resolved_at", models.DateTimeField(null=True)),
                ("hold_entry", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="ledger.ledgerentry")),
                ("participant", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to=settings.AUTH_USER_MODEL)),
                ("resolution_entry", models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="ledger.ledgerentry")),
            ],
        ),
        migrations.CreateModel(
            name="Balance",
            fields=[
                ("participant", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, primary_key=True, related_name="+", serialize=False, to=settings.AUTH_USER_MODEL)),
                ("balance", models.BigIntegerField()),
                ("held", models.BigIntegerField()),
                ("last_seq", models.IntegerField(null=True)),
                ("updated_at", models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
            ],
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("ref",), name="ledger_entry_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("idempotency_key",), name="ledger_entry_idempotency_key"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("participant", "seq"), name="ledger_entry_seq_key"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("participant", "seq", "balance_after", "held_after"), name="ledger_entry_chain_key"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("id", "participant"), name="ledger_entry_owner_key"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("id", "participant", "amount"), name="ledger_entry_owner_amount_key"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(fields=("id", "abs_effect"), name="ledger_entry_abs_key"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(condition=models.Q(("type__in", ["PREDICTION_LOSS", "PREDICTION_RETURN", "REDEMPTION_DEBIT", "REDEMPTION_RETURN"])), fields=("linked_entry",), name="ledger_entry_one_resolution"),
        ),
        migrations.AddConstraint(
            model_name="ledgerentry",
            constraint=models.UniqueConstraint(condition=models.Q(("type__in", ["REVERSAL", "TOPUP_REVERSAL"])), fields=("linked_entry",), name="ledger_entry_one_reversal"),
        ),
        migrations.AddIndex(
            model_name="ledgerentry",
            index=models.Index(fields=["correlation_id"], name="ledger_entry_correlation_idx"),
        ),
        migrations.AddIndex(
            model_name="ledgerentry",
            index=models.Index(fields=["type", "created_at"], name="ledger_entry_type_created_idx"),
        ),
        migrations.AddIndex(
            model_name="ledgerentry",
            index=models.Index(fields=["source_type", "source_id"], name="ledger_entry_source_idx"),
        ),
        migrations.AddConstraint(
            model_name="hold",
            constraint=models.UniqueConstraint(fields=("ref",), name="ledger_hold_ref_key"),
        ),
        migrations.AddConstraint(
            model_name="hold",
            constraint=models.UniqueConstraint(fields=("hold_entry",), name="ledger_hold_entry_key"),
        ),
        migrations.AddConstraint(
            model_name="hold",
            constraint=models.UniqueConstraint(fields=("resolution_entry",), name="ledger_hold_resolution_key"),
        ),
        migrations.AddConstraint(
            model_name="hold",
            constraint=models.UniqueConstraint(fields=("source_type", "source_id"), name="ledger_hold_source_key"),
        ),
        migrations.AddIndex(
            model_name="hold",
            index=models.Index(condition=models.Q(("state", "ACTIVE")), fields=["participant"], name="ledger_hold_active_idx"),
        ),
        migrations.AddIndex(
            model_name="hold",
            index=models.Index(condition=models.Q(("kind", "REDEMPTION"), ("state", "ACTIVE")), fields=["expires_at", "id"], name="ledger_hold_due_idx"),
        ),
        migrations.RunSQL(
            sql=[
                _add_checks("ledger_ledgerentry", ENTRY_CHECKS),
                _add_checks("ledger_hold", HOLD_CHECKS),
                _add_checks("ledger_balance", BALANCE_CHECKS),
            ],
            reverse_sql=migrations.RunSQL.noop,  # the tables are dropped by the reverse of CreateModel
        ),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42): no row may exist when the ledger is unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
