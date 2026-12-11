# 4.12a (docs/phase-4/4.12-REDEMPTION-CP0-PLAN.md section 4; RD-2 to RD-8; SD-14): the redemption, inventory and
# vendor tables.
#
# * The REVOKE of UPDATE, DELETE and TRUNCATE on `redemption_stockmovement` from the runtime role is inside this
#   migration's own transaction (SD-14, FR-RDM-22), immediately after the table. Self-contained on purpose: a
#   migration must not depend on later application code (the 4.7a H-1 finding class).
# * No parametrised `db_default`: only `created_at` and `updated_at` use `Now()`; the services write every other
#   value. Every composite foreign key is in `0002` (TD-41 (a)). The plain foreign keys are DEFERRABLE
#   INITIALLY DEFERRED (Django's default).
# * Every CHECK is written as SQL below and tests every nullable column with IS [NOT] NULL, so no CHECK can
#   evaluate to NULL and let a row through. The columns set at resolution of a redemption have PARTIAL unique
#   indexes (declared below), so the confirm and cancel UPDATE is not a key update (4.4b M-1).
# * Triggers (every role): the stock movement table refuses UPDATE, DELETE and TRUNCATE; a redemption changes
#   once, from PENDING to CONFIRMED, CANCELLED or EXPIRED, touching only the resolution columns, and is never
#   deleted; vendor, item and allocation rows keep their identity columns and are never deleted (FR-DATA-21:
#   an item is archived); an item's `stock_scope` changes only while it has no stock movement, and an
#   allocation's `item_scope` only while its counters are zero; TRUNCATE is refused on all five tables.
# * The reverse refuses while any row exists (TD-42): it locks the five tables first, then checks.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

_REF = "'^{prefix}-[0-9A-HJKMNP-TV-Z]{{8}}$'"
_KEY = "'^[A-Za-z0-9_-]{8,64}$'"

CHECKS = [
    (
        "redemption_vendor",
        "redemption_vendor_shape",
        "state IN ('ACTIVE', 'SUSPENDED') AND ref ~ " + _REF.format(prefix="VN")
        + " AND qr_token ~ '^[0-9A-HJKMNP-TV-Z]{26}$' AND btrim(stall_name) <> '' AND version >= 1",
    ),
    (
        "redemption_inventoryitem",
        "redemption_item_shape",
        "category IN ('MERCHANDISE', 'SWAG', 'FOOD_COUPON', 'OTHER') AND stock_scope IN ('PLATFORM', 'PER_VENDOR') "
        "AND ref ~ " + _REF.format(prefix="IT")
        + " AND price_coins BETWEEN 1 AND 1000000 AND low_stock_threshold BETWEEN 0 AND 100000 "
        "AND char_length(description) <= 2000 AND btrim(name) <> '' AND version >= 1",
    ),
    (
        "redemption_inventoryitem",
        "redemption_item_stock_identity",
        "stock_remaining >= 0 AND reserved >= 0 AND dispensed >= 0 AND stock_total <= 1000000 "
        "AND stock_total = stock_remaining + reserved + dispensed",
    ),
    (
        "redemption_allocation",
        "redemption_allocation_stock_identity",
        "stock_remaining >= 0 AND reserved >= 0 AND dispensed >= 0 AND stock_total <= 1000000 "
        "AND stock_total = stock_remaining + reserved + dispensed",
    ),
    (
        "redemption_allocation",
        "redemption_allocation_shared_empty",
        "item_scope IN ('PLATFORM', 'PER_VENDOR') AND (item_scope = 'PER_VENDOR' "
        "OR (stock_total = 0 AND stock_remaining = 0 AND reserved = 0 AND dispensed = 0))",
    ),
    (
        "redemption_redemption",
        "redemption_state_shape",
        # One branch per state; every test of a nullable column is IS [NOT] NULL (or guarded by it).
        "(state = 'PENDING' AND debit_entry_id IS NULL AND settlement_entry_id IS NULL AND return_entry_id IS NULL "
        "AND confirmed_by_id IS NULL AND confirm_method IS NULL AND confirm_key IS NULL AND confirmed_at IS NULL "
        "AND cancelled_at IS NULL AND expired_at IS NULL) "
        "OR (state = 'CONFIRMED' AND debit_entry_id IS NOT NULL AND settlement_entry_id IS NOT NULL "
        "AND return_entry_id IS NULL AND confirmed_by_id IS NOT NULL AND confirm_method IS NOT NULL "
        "AND confirm_method IN ('CODE', 'SELECTION') AND confirm_key IS NOT NULL AND confirmed_at IS NOT NULL "
        "AND cancelled_at IS NULL AND expired_at IS NULL) "
        "OR (state = 'CANCELLED' AND debit_entry_id IS NULL AND settlement_entry_id IS NULL "
        "AND return_entry_id IS NOT NULL AND confirmed_by_id IS NULL AND confirm_method IS NULL "
        "AND confirm_key IS NULL AND confirmed_at IS NULL AND cancelled_at IS NOT NULL AND expired_at IS NULL) "
        "OR (state = 'EXPIRED' AND debit_entry_id IS NULL AND settlement_entry_id IS NULL "
        "AND return_entry_id IS NOT NULL AND confirmed_by_id IS NULL AND confirm_method IS NULL "
        "AND confirm_key IS NULL AND confirmed_at IS NULL AND cancelled_at IS NULL AND expired_at IS NOT NULL)",
    ),
    (
        "redemption_redemption",
        "redemption_formats",
        "(operator_account_id IS NULL OR state = 'CONFIRMED') AND ref ~ " + _REF.format(prefix="RD")
        + " AND code ~ '^[0-9A-HJKMNP-TV-Z]{6}$' AND start_key ~ " + _KEY
        + " AND start_hash ~ '^[0-9a-f]{64}$' AND (confirm_key IS NULL OR confirm_key ~ " + _KEY
        + ") AND price_coins BETWEEN 1 AND 1000000",
    ),
    (
        "redemption_stockmovement",
        "redemption_movement_effects",
        "CASE kind "
        "WHEN 'RESTOCK' THEN direction IS NULL AND d_total = quantity AND d_remaining = quantity "
        "AND d_reserved = 0 AND d_dispensed = 0 "
        "WHEN 'WRITE_OFF' THEN direction IS NULL AND d_total = -quantity AND d_remaining = -quantity "
        "AND d_reserved = 0 AND d_dispensed = 0 "
        "WHEN 'CORRECTION' THEN direction IS NOT NULL AND d_reserved = 0 AND d_dispensed = 0 "
        "AND ((direction = 'UP' AND d_total = quantity AND d_remaining = quantity) "
        "OR (direction = 'DOWN' AND d_total = -quantity AND d_remaining = -quantity)) "
        "WHEN 'RESERVE' THEN direction IS NULL AND quantity = 1 AND d_total = 0 AND d_remaining = -1 "
        "AND d_reserved = 1 AND d_dispensed = 0 "
        "WHEN 'RETURN' THEN direction IS NULL AND quantity = 1 AND d_total = 0 AND d_remaining = 1 "
        "AND d_reserved = -1 AND d_dispensed = 0 "
        "WHEN 'DISPENSE' THEN direction IS NULL AND quantity = 1 AND d_total = 0 AND d_remaining = 0 "
        "AND d_reserved = -1 AND d_dispensed = 1 "
        "ELSE false END",
    ),
    (
        "redemption_stockmovement",
        "redemption_movement_shape",
        "(kind IN ('RESERVE', 'RETURN', 'DISPENSE')) = (redemption_id IS NOT NULL) "
        "AND (redemption_id IS NOT NULL OR (btrim(reason) <> '' AND actor_type = 'STAFF' "
        "AND request_key IS NOT NULL AND request_hash IS NOT NULL)) "
        "AND item_scope IN ('PLATFORM', 'PER_VENDOR') "
        "AND (item_scope = 'PER_VENDOR') = (allocation_id IS NOT NULL) "
        "AND (allocation_id IS NULL OR vendor_id IS NOT NULL) "
        "AND (redemption_id IS NULL OR vendor_id IS NOT NULL) "
        "AND actor_type IN ('PARTICIPANT', 'STAFF', 'SYSTEM') AND (actor_type = 'SYSTEM') = (actor_id IS NULL) "
        "AND ref ~ " + _REF.format(prefix="MV")
        + " AND (request_key IS NULL OR request_key ~ " + _KEY
        + ") AND (request_hash IS NULL OR request_hash ~ '^[0-9a-f]{64}$') "
        "AND quantity BETWEEN 1 AND 100000 AND char_length(reason) <= 2000",
    ),
]

TABLES = (
    "redemption_vendor",
    "redemption_inventoryitem",
    "redemption_allocation",
    "redemption_redemption",
    "redemption_stockmovement",
)

CREATE_REFUSE_FUNCTION = """
CREATE FUNCTION redemption_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'redemption: % on % refused (append-only, never deleted or truncated; FR-RDM-22)',
        TG_OP, TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END;
$$
"""

CREATE_VENDOR_GUARD = """
CREATE FUNCTION redemption_vendor_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a vendor is never deleted (RD-2)' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.account_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.ref, OLD.account_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a vendor keeps its ref and its account' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_ITEM_GUARD = """
CREATE FUNCTION redemption_item_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'an inventory item is archived, never deleted (FR-DATA-21)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.created_by_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.ref, OLD.created_by_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'an inventory item keeps its ref and its creator' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.stock_scope <> OLD.stock_scope
       AND EXISTS (SELECT 1 FROM redemption_stockmovement WHERE item_id = OLD.id)
    THEN
        RAISE EXCEPTION 'the stock scope changes only before the first stock movement (RD-4)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_ALLOCATION_GUARD = """
CREATE FUNCTION redemption_allocation_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'an allocation is deactivated, never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.item_id, NEW.vendor_id, NEW.created_at)
       IS DISTINCT FROM ROW(OLD.id, OLD.item_id, OLD.vendor_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'an allocation keeps its item and its stall' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.item_scope <> OLD.item_scope
       AND (OLD.stock_total <> 0 OR OLD.stock_remaining <> 0 OR OLD.reserved <> 0 OR OLD.dispensed <> 0
            OR NEW.stock_total <> 0 OR NEW.stock_remaining <> 0 OR NEW.reserved <> 0 OR NEW.dispensed <> 0)
    THEN
        RAISE EXCEPTION 'an allocation changes scope only while its counters are zero (RD-4)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_REDEMPTION_GUARD = """
CREATE FUNCTION redemption_redemption_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'a redemption is never deleted (FR-RDM-16)' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state <> 'PENDING' OR NEW.state = 'PENDING'
       OR ROW(NEW.id, NEW.ref, NEW.participant_id, NEW.vendor_id, NEW.item_id, NEW.allocation_id,
              NEW.price_coins, NEW.code, NEW.hold_id, NEW.hold_entry_id, NEW.start_key, NEW.start_hash,
              NEW.correlation_id, NEW.created_at)
          IS DISTINCT FROM
          ROW(OLD.id, OLD.ref, OLD.participant_id, OLD.vendor_id, OLD.item_id, OLD.allocation_id,
              OLD.price_coins, OLD.code, OLD.hold_id, OLD.hold_entry_id, OLD.start_key, OLD.start_hash,
              OLD.correlation_id, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a redemption changes once, from PENDING to a resolved state (FR-RDM-16)'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

TRIGGERS = [
    CREATE_REFUSE_FUNCTION,
    CREATE_VENDOR_GUARD,
    CREATE_ITEM_GUARD,
    CREATE_ALLOCATION_GUARD,
    CREATE_REDEMPTION_GUARD,
    "CREATE TRIGGER redemption_movement_append_only BEFORE UPDATE OR DELETE ON redemption_stockmovement "
    "FOR EACH ROW EXECUTE FUNCTION redemption_refuse_change()",
    "CREATE TRIGGER redemption_vendor_guard BEFORE UPDATE OR DELETE ON redemption_vendor "
    "FOR EACH ROW EXECUTE FUNCTION redemption_vendor_guard()",
    "CREATE TRIGGER redemption_item_guard BEFORE UPDATE OR DELETE ON redemption_inventoryitem "
    "FOR EACH ROW EXECUTE FUNCTION redemption_item_guard()",
    "CREATE TRIGGER redemption_allocation_guard BEFORE UPDATE OR DELETE ON redemption_allocation "
    "FOR EACH ROW EXECUTE FUNCTION redemption_allocation_guard()",
    "CREATE TRIGGER redemption_redemption_guard BEFORE UPDATE OR DELETE ON redemption_redemption "
    "FOR EACH ROW EXECUTE FUNCTION redemption_redemption_guard()",
] + [
    f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
    "FOR EACH STATEMENT EXECUTE FUNCTION redemption_refuse_change()"
    for table in TABLES
]
DROP_TRIGGERS = (
    [f"DROP TRIGGER {table}_no_truncate ON {table}" for table in reversed(TABLES)]
    + [
        "DROP TRIGGER redemption_redemption_guard ON redemption_redemption",
        "DROP TRIGGER redemption_allocation_guard ON redemption_allocation",
        "DROP TRIGGER redemption_item_guard ON redemption_inventoryitem",
        "DROP TRIGGER redemption_vendor_guard ON redemption_vendor",
        "DROP TRIGGER redemption_movement_append_only ON redemption_stockmovement",
        "DROP FUNCTION redemption_redemption_guard()",
        "DROP FUNCTION redemption_allocation_guard()",
        "DROP FUNCTION redemption_item_guard()",
        "DROP FUNCTION redemption_vendor_guard()",
        "DROP FUNCTION redemption_refuse_change()",
    ]
)


def revoke_movement_mutation(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
        table=sql.Identifier("redemption_stockmovement"), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
    )
    with connection.cursor() as cursor:
        cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the redemption tables: never while any holds a row (TD-42). The five tables are locked
    first, so nothing can slip in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE MODE")
        for table in TABLES:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply redemption.0001: {table} holds rows (TD-42, RD-5).")


class Migration(migrations.Migration):

    atomic = True  # the tables, the REVOKE, the checks and the triggers commit together or not at all
    initial = True

    dependencies = [
        ('ledger', '0004_correction_keys'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='InventoryItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('name', models.CharField(max_length=120)),
                ('description', models.TextField()),
                ('category', models.CharField(max_length=11)),
                ('price_coins', models.BigIntegerField()),
                ('stock_scope', models.CharField(max_length=10)),
                ('low_stock_threshold', models.IntegerField()),
                ('stock_total', models.IntegerField()),
                ('stock_remaining', models.IntegerField()),
                ('reserved', models.IntegerField()),
                ('dispensed', models.IntegerField()),
                ('archived_at', models.DateTimeField(null=True)),
                ('version', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('created_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='Allocation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('item_scope', models.CharField(max_length=10)),
                ('active', models.BooleanField()),
                ('stock_total', models.IntegerField()),
                ('stock_remaining', models.IntegerField()),
                ('reserved', models.IntegerField()),
                ('dispensed', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.inventoryitem')),
            ],
        ),
        migrations.CreateModel(
            name='Redemption',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('price_coins', models.BigIntegerField()),
                ('code', models.CharField(max_length=6)),
                ('state', models.CharField(max_length=9)),
                ('hold_entry_id', models.BigIntegerField()),
                ('debit_entry_id', models.BigIntegerField(null=True)),
                ('settlement_entry_id', models.BigIntegerField(null=True)),
                ('return_entry_id', models.BigIntegerField(null=True)),
                ('confirm_method', models.CharField(max_length=9, null=True)),
                ('start_key', models.CharField(max_length=64)),
                ('start_hash', models.CharField(max_length=64)),
                ('confirm_key', models.CharField(max_length=64, null=True)),
                ('correlation_id', models.UUIDField()),
                ('confirmed_at', models.DateTimeField(null=True)),
                ('cancelled_at', models.DateTimeField(null=True)),
                ('expired_at', models.DateTimeField(null=True)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('allocation', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.allocation')),
                ('confirmed_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('hold', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='ledger.hold')),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.inventoryitem')),
                ('operator_account', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('participant', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='Vendor',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('stall_name', models.CharField(max_length=120)),
                ('location', models.CharField(max_length=200)),
                ('operating_hours', models.CharField(max_length=200)),
                ('state', models.CharField(max_length=9)),
                ('qr_token', models.CharField(max_length=26)),
                ('qr_rotated_at', models.DateTimeField()),
                ('version', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('account', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
        ),
        migrations.CreateModel(
            name='StockMovement',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('item_scope', models.CharField(max_length=10)),
                ('kind', models.CharField(max_length=10)),
                ('direction', models.CharField(max_length=4, null=True)),
                ('quantity', models.IntegerField()),
                ('d_total', models.IntegerField()),
                ('d_remaining', models.IntegerField()),
                ('d_reserved', models.IntegerField()),
                ('d_dispensed', models.IntegerField()),
                ('reason', models.TextField()),
                ('actor_type', models.CharField(max_length=11)),
                ('request_key', models.CharField(max_length=64, null=True)),
                ('request_hash', models.CharField(max_length=64, null=True)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('actor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('allocation', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.allocation')),
                ('item', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.inventoryitem')),
                ('redemption', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.redemption')),
                ('vendor', models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.vendor')),
            ],
        ),
        # SD-14: the REVOKE inside this migration's transaction, immediately after the table (RD-5).
        migrations.RunPython(revoke_movement_mutation, migrations.RunPython.noop),
        migrations.AddField(
            model_name='redemption',
            name='vendor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.vendor'),
        ),
        migrations.AddField(
            model_name='allocation',
            name='vendor',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to='redemption.vendor'),
        ),
        migrations.AddConstraint(
            model_name='inventoryitem',
            constraint=models.UniqueConstraint(fields=('ref',), name='redemption_item_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='inventoryitem',
            constraint=models.UniqueConstraint(fields=('id', 'stock_scope'), name='redemption_item_scope_key'),
        ),
        migrations.AddConstraint(
            model_name='vendor',
            constraint=models.UniqueConstraint(fields=('ref',), name='redemption_vendor_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='vendor',
            constraint=models.UniqueConstraint(fields=('account',), name='redemption_vendor_account_key'),
        ),
        migrations.AddConstraint(
            model_name='vendor',
            constraint=models.UniqueConstraint(fields=('qr_token',), name='redemption_vendor_qr_key'),
        ),
        migrations.AddIndex(
            model_name='stockmovement',
            index=models.Index(fields=['vendor', 'kind', 'created_at'], name='redemption_movement_vendor_idx'),
        ),
        migrations.AddIndex(
            model_name='stockmovement',
            index=models.Index(fields=['item', 'created_at'], name='redemption_movement_item_idx'),
        ),
        migrations.AddConstraint(
            model_name='stockmovement',
            constraint=models.UniqueConstraint(fields=('ref',), name='redemption_movement_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='stockmovement',
            constraint=models.UniqueConstraint(condition=models.Q(('kind', 'RESERVE')), fields=('redemption',), name='redemption_movement_one_reserve'),
        ),
        migrations.AddConstraint(
            model_name='stockmovement',
            constraint=models.UniqueConstraint(condition=models.Q(('kind__in', ['RETURN', 'DISPENSE'])), fields=('redemption',), name='redemption_movement_one_resolution'),
        ),
        migrations.AddConstraint(
            model_name='stockmovement',
            constraint=models.UniqueConstraint(condition=models.Q(('request_key__isnull', False)), fields=('actor', 'request_key'), name='redemption_movement_request'),
        ),
        migrations.AddIndex(
            model_name='redemption',
            index=models.Index(condition=models.Q(('state', 'PENDING')), fields=['vendor', 'created_at'], name='redemption_pending_by_vendor'),
        ),
        migrations.AddIndex(
            model_name='redemption',
            index=models.Index(condition=models.Q(('state', 'PENDING')), fields=['participant'], name='redemption_pending_by_user'),
        ),
        migrations.AddIndex(
            model_name='redemption',
            index=models.Index(fields=['participant', '-created_at'], name='redemption_by_participant_idx'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(fields=('ref',), name='redemption_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(fields=('code',), name='redemption_code_key'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(fields=('hold',), name='redemption_hold_key'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(fields=('hold_entry_id',), name='redemption_hold_entry_key'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(fields=('participant', 'start_key'), name='redemption_start_key'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(fields=('id', 'item'), name='redemption_item_key'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(condition=models.Q(('debit_entry_id__isnull', False)), fields=('debit_entry_id',), name='redemption_debit_once'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(condition=models.Q(('settlement_entry_id__isnull', False)), fields=('settlement_entry_id',), name='redemption_settlement_once'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(condition=models.Q(('return_entry_id__isnull', False)), fields=('return_entry_id',), name='redemption_return_once'),
        ),
        migrations.AddConstraint(
            model_name='redemption',
            constraint=models.UniqueConstraint(condition=models.Q(('confirm_key__isnull', False)), fields=('vendor', 'confirm_key'), name='redemption_confirm_key'),
        ),
        migrations.AddConstraint(
            model_name='allocation',
            constraint=models.UniqueConstraint(fields=('item', 'vendor'), name='redemption_allocation_pair_key'),
        ),
        migrations.AddConstraint(
            model_name='allocation',
            constraint=models.UniqueConstraint(fields=('id', 'item', 'vendor'), name='redemption_allocation_owner_key'),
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
