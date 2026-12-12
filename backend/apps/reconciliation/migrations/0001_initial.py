# 4.14b1 (docs/phase-4/4.14-ANALYTICS-CLOSEOUT-CP0-PLAN.md, section 4.14b, B.2; RC-3, RC-11): the reconciliation
# records, their CHECKs and their guard triggers.
#
# * The REVOKE of UPDATE, DELETE and TRUNCATE on the three append-only tables (`reconciliation_item`,
#   `reconciliation_acknowledgement`, `reconciliation_closeoutevent`) from the runtime role is inside this
#   migration's own transaction (SD-14). Self-contained on purpose: a migration must not depend on later
#   application code.
# * Every CHECK is SQL below and tests every nullable column with IS [NOT] NULL, so no CHECK can evaluate to
#   NULL and let a row through.
# * Triggers (every role, `restrict_violation`):
#     - the three tables above are append-only; no table here is ever deleted from or truncated;
#     - a run changes only along QUEUED -> RUNNING -> DONE or FAILED, never after it ends;
#     - the close-out event is inserted only in sequence and only in the state that allows it, and the
#       database records the transaction that wrote it (`txid`, set by the trigger, never by the caller);
#     - `reconciliation_closeoutstate_guard` (RC-11): the state row can say CLOSED only through the highest
#       `seq` event, a CLOSED one, written in THIS transaction; it can go back to OPEN only through a REOPENED
#       event written in this transaction, and never once any personal data has been purged.
# * Why `txid`, not `xmin` (the plan's first wording): a row written inside a savepoint carries the
#   sub-transaction's id in `xmin`, and Django's nested `atomic()` blocks are savepoints, so `xmin` would
#   refuse a legitimate close. `pg_current_xact_id()` names the top-level transaction from anywhere inside it.
# * The purge test is the SQL function `reconciliation_purge_begun()`. It reads `accounts_account.
#   personal_data_purged_at` and `privacy_purgerun` through a catalogue check (`to_regclass`, `pg_attribute`,
#   then EXECUTE), so it works whichever of this migration and 4.15b's is applied first: until the column
#   exists nothing can have been purged and nothing is blocked. 4.15b changes nothing here.
# * The reverse refuses while any row exists (TD-42): it locks the tables first, then checks.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models

APPEND_ONLY = ("reconciliation_item", "reconciliation_acknowledgement", "reconciliation_closeoutevent")
TABLES = (
    "reconciliation_run",
    "reconciliation_item",
    "reconciliation_acknowledgement",
    "reconciliation_closeoutevent",
    "reconciliation_closeoutstate",
)
GUARDED_ROWS = TABLES[:4]  # the singleton state row is seeded by this migration and is not "data"

PAYMENT_CLASSES = (
    "SYSTEM_ONLY",
    "GATEWAY_ONLY",
    "AMOUNT_MISMATCH",
    "STUCK_PENDING",
    "DUPLICATE_CAPTURE",
    "UNPROCESSED_RECEIPT",
    "LATE_CAPTURE",
    "ORDER_MISMATCH",
    "SUCCESS_NOT_APPLIED",
    "REFUNDED",
    "DISPUTED",
)
_CLASS_LIST = ", ".join(f"'{c}'" for c in PAYMENT_CLASSES)

CHECKS = [
    ("reconciliation_run", "recon_run_ref_format", "ref ~ '^RR-[0-9A-HJKMNP-TV-Z]{8}$'"),
    ("reconciliation_run", "recon_run_flow", "flow IN ('REGISTRATION', 'TOPUP', 'ACCOMMODATION')"),
    ("reconciliation_run", "recon_run_scope", "scope IN ('FULL', 'WINDOW')"),
    ("reconciliation_run", "recon_run_counts", "jsonb_typeof(counts) = 'object'"),
    (
        "reconciliation_run",
        "recon_run_state_shape",
        # One branch per state; an unknown state matches none. Every nullable column is tested.
        "(state = 'QUEUED' AND since IS NULL AND until IS NULL AND started_at IS NULL "
        "AND finished_at IS NULL AND error_code IS NULL) "
        "OR (state = 'RUNNING' AND since IS NOT NULL AND until IS NOT NULL AND started_at IS NOT NULL "
        "AND finished_at IS NULL AND error_code IS NULL) "
        "OR (state = 'DONE' AND since IS NOT NULL AND until IS NOT NULL AND started_at IS NOT NULL "
        "AND finished_at IS NOT NULL AND error_code IS NULL) "
        "OR (state = 'FAILED' AND finished_at IS NOT NULL AND error_code IS NOT NULL "
        "AND error_code IN ('GATEWAY_ERROR', 'STALE', 'TOO_MANY_ITEMS', 'INTERNAL'))",
    ),
    ("reconciliation_item", "recon_item_class", f"klass IN ({_CLASS_LIST})"),
    (
        "reconciliation_item",
        "recon_item_amounts",
        "(system_amount_paise IS NULL OR system_amount_paise >= 0) "
        "AND (gateway_amount_paise IS NULL OR gateway_amount_paise >= 0)",
    ),
    ("reconciliation_item", "recon_item_subject", "subject_key LIKE 'PAYMENT:%'"),
    (
        "reconciliation_acknowledgement",
        "recon_ack_kind",
        "kind IN ('PAYMENT', 'ORDER', 'SHORTFALL', 'VENDOR', 'OTHER')",
    ),
    (
        "reconciliation_acknowledgement",
        "recon_ack_disposition",
        "disposition IN ('RESOLVED_OUTSIDE', 'REFUND_OUTSIDE_SYSTEM', 'ACCEPTED_LOSS', 'EXPLAINED')",
    ),
    (
        "reconciliation_acknowledgement",
        "recon_ack_reason",
        "char_length(reason) BETWEEN 10 AND 500",
    ),
    (
        "reconciliation_acknowledgement",
        "recon_ack_subject",
        # RC-3a: a base key, or a superseding `#n` (n >= 2); the prefix is the kind.
        "subject_key ~ '^(PAYMENT|ORDER|SHORTFALL|VENDOR|OTHER):[^#[:space:]]+(#([2-9]|[1-9][0-9]+))?$' "
        "AND split_part(subject_key, ':', 1) = kind",
    ),
    ("reconciliation_closeoutevent", "recon_event_seq", "seq >= 1"),
    ("reconciliation_closeoutevent", "recon_event_kind", "kind IN ('CLOSED', 'REOPENED')"),
    (
        "reconciliation_closeoutevent",
        "recon_event_shape",
        "(kind = 'CLOSED' AND report IS NOT NULL AND jsonb_typeof(report) = 'object' "
        "AND report_sha256 IS NOT NULL AND report_sha256 ~ '^[0-9a-f]{64}$') "
        "OR (kind = 'REOPENED' AND report IS NULL AND report_sha256 IS NULL)",
    ),
    ("reconciliation_closeoutevent", "recon_event_reason", "char_length(btrim(reason)) >= 1"),
    ("reconciliation_closeoutstate", "recon_state_singleton", "id = 1"),
    (
        "reconciliation_closeoutstate",
        "recon_state_shape",
        "(state = 'OPEN' AND current_event_id IS NULL) OR (state = 'CLOSED' AND current_event_id IS NOT NULL)",
    ),
    ("reconciliation_closeoutstate", "recon_state_version", "version >= 0"),
]

CREATE_REFUSE_FUNCTION = """
CREATE FUNCTION reconciliation_refuse_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    RAISE EXCEPTION 'reconciliation: % on % refused (append-only, or never deleted or truncated)',
        TG_OP, TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
END;
$$
"""

CREATE_RUN_GUARD = """
CREATE FUNCTION reconciliation_run_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF OLD.state IN ('DONE', 'FAILED') THEN
        RAISE EXCEPTION 'a finished reconciliation run never changes' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.flow, NEW.scope, NEW.requested_by_id, NEW.requested_at, NEW.correlation_id)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.flow, OLD.scope, OLD.requested_by_id, OLD.requested_at, OLD.correlation_id)
    THEN
        RAISE EXCEPTION 'a reconciliation run keeps its identity columns' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NOT ((OLD.state = 'QUEUED' AND NEW.state IN ('RUNNING', 'FAILED'))
            OR (OLD.state = 'RUNNING' AND NEW.state IN ('DONE', 'FAILED'))) THEN
        RAISE EXCEPTION 'a reconciliation run moves QUEUED, RUNNING, then DONE or FAILED'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_PURGE_FUNCTION = """
CREATE FUNCTION reconciliation_purge_begun() RETURNS boolean
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    found boolean := false;
BEGIN
    IF to_regclass('public.accounts_account') IS NOT NULL AND EXISTS (
        SELECT 1 FROM pg_attribute
        WHERE attrelid = to_regclass('public.accounts_account')
          AND attname = 'personal_data_purged_at' AND NOT attisdropped) THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.accounts_account WHERE personal_data_purged_at IS NOT NULL)'
            INTO found;
        IF found THEN
            RETURN true;
        END IF;
    END IF;
    IF to_regclass('public.privacy_purgerun') IS NOT NULL AND EXISTS (
        SELECT 1 FROM pg_attribute
        WHERE attrelid = to_regclass('public.privacy_purgerun')
          AND attname = 'state' AND NOT attisdropped) THEN
        EXECUTE 'SELECT EXISTS (SELECT 1 FROM public.privacy_purgerun WHERE state IN '
                '(''COOLING_OFF'', ''PURGING'', ''HALTED'', ''COMPLETED'', ''CLOSED_INCOMPLETE''))'
            INTO found;
    END IF;
    RETURN found;
END;
$$
"""

CREATE_EVENT_GUARD = """
CREATE FUNCTION reconciliation_closeoutevent_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    last_seq integer;
    last_kind text;
    current_state text;
BEGIN
    NEW.txid := pg_current_xact_id()::text::bigint;
    NEW.created_at := statement_timestamp();  -- never a caller's past time: closed_at() reads it (review H-1)
    SELECT coalesce(max(seq), 0) INTO last_seq FROM reconciliation_closeoutevent;
    IF NEW.seq <> last_seq + 1 THEN
        RAISE EXCEPTION 'a close-out event takes the next sequence number' USING ERRCODE = 'restrict_violation';
    END IF;
    -- strict alternation: the first event is a CLOSED one and no kind follows itself, so no stray event is logged
    SELECT kind INTO last_kind FROM reconciliation_closeoutevent ORDER BY seq DESC LIMIT 1;
    IF (last_kind IS NULL AND NEW.kind <> 'CLOSED') OR last_kind = NEW.kind THEN
        RAISE EXCEPTION 'close-out events alternate, starting with CLOSED' USING ERRCODE = 'restrict_violation';
    END IF;
    SELECT state INTO current_state FROM reconciliation_closeoutstate WHERE id = 1;
    IF (NEW.kind = 'CLOSED' AND current_state IS DISTINCT FROM 'OPEN')
       OR (NEW.kind = 'REOPENED' AND current_state IS DISTINCT FROM 'CLOSED') THEN
        RAISE EXCEPTION 'a % event is not allowed while reconciliation is %', NEW.kind, current_state
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_STATE_GUARD = """
CREATE FUNCTION reconciliation_closeoutstate_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    last_event record;
BEGIN
    IF NEW.id <> OLD.id OR NEW.version <> OLD.version + 1 THEN
        RAISE EXCEPTION 'the close-out state keeps its id and moves its version by exactly one'
            USING ERRCODE = 'restrict_violation';
    END IF;
    SELECT id, kind, txid INTO last_event FROM reconciliation_closeoutevent ORDER BY seq DESC LIMIT 1;
    IF OLD.state = 'OPEN' AND NEW.state = 'CLOSED' THEN
        -- RC-11: only the highest-seq event, a CLOSED one, written in this very transaction.
        IF NOT FOUND OR last_event.kind <> 'CLOSED' OR NEW.current_event_id IS DISTINCT FROM last_event.id
           OR last_event.txid <> pg_current_xact_id()::text::bigint THEN
            RAISE EXCEPTION 'reconciliation can be CLOSED only by the CLOSED event written in this transaction'
                USING ERRCODE = 'restrict_violation';
        END IF;
    ELSIF OLD.state = 'CLOSED' AND NEW.state = 'OPEN' THEN
        IF NEW.current_event_id IS NOT NULL OR NOT FOUND OR last_event.kind <> 'REOPENED'
           OR last_event.txid <> pg_current_xact_id()::text::bigint THEN
            RAISE EXCEPTION 'reconciliation can be reopened only by the REOPENED event written in this transaction'
                USING ERRCODE = 'restrict_violation';
        END IF;
        -- RC-9, RC-11: the personal data cannot come back, so a close-out cannot be redone after a purge.
        IF reconciliation_purge_begun() THEN
            RAISE EXCEPTION 'reconciliation cannot be reopened after a personal-data purge has begun'
                USING ERRCODE = 'restrict_violation';
        END IF;
    ELSE
        RAISE EXCEPTION 'the close-out state changes only OPEN to CLOSED or CLOSED to OPEN'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

CREATE_EVENT_SETTLED = """
CREATE FUNCTION reconciliation_closeoutevent_settled() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    s record;
BEGIN
    -- review L-2: at commit, an event that is still the latest must agree with the state row, so a REOPENED (or
    -- CLOSED) event cannot be written without moving the state row with it.
    IF NEW.seq <> (SELECT max(seq) FROM reconciliation_closeoutevent) THEN
        RETURN NULL;
    END IF;
    SELECT state, current_event_id INTO s FROM reconciliation_closeoutstate WHERE id = 1;
    IF (NEW.kind = 'CLOSED' AND (s.state <> 'CLOSED' OR s.current_event_id IS DISTINCT FROM NEW.id))
       OR (NEW.kind = 'REOPENED' AND s.state <> 'OPEN') THEN
        RAISE EXCEPTION 'a % event must move the close-out state with it', NEW.kind
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NULL;
END;
$$
"""

TRIGGERS = [
    CREATE_REFUSE_FUNCTION,
    CREATE_EVENT_SETTLED,
    CREATE_RUN_GUARD,
    CREATE_PURGE_FUNCTION,
    CREATE_EVENT_GUARD,
    CREATE_STATE_GUARD,
    "CREATE TRIGGER reconciliation_run_guard BEFORE UPDATE ON reconciliation_run "
    "FOR EACH ROW EXECUTE FUNCTION reconciliation_run_guard()",
    "CREATE TRIGGER reconciliation_run_no_delete BEFORE DELETE ON reconciliation_run "
    "FOR EACH ROW EXECUTE FUNCTION reconciliation_refuse_change()",
    "CREATE TRIGGER reconciliation_closeoutevent_guard BEFORE INSERT ON reconciliation_closeoutevent "
    "FOR EACH ROW EXECUTE FUNCTION reconciliation_closeoutevent_guard()",
    "CREATE CONSTRAINT TRIGGER reconciliation_closeoutevent_settled AFTER INSERT ON reconciliation_closeoutevent "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION reconciliation_closeoutevent_settled()",
    "CREATE TRIGGER reconciliation_closeoutstate_guard BEFORE UPDATE ON reconciliation_closeoutstate "
    "FOR EACH ROW EXECUTE FUNCTION reconciliation_closeoutstate_guard()",
    "CREATE TRIGGER reconciliation_closeoutstate_no_delete BEFORE DELETE ON reconciliation_closeoutstate "
    "FOR EACH ROW EXECUTE FUNCTION reconciliation_refuse_change()",
] + [
    f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
    "FOR EACH ROW EXECUTE FUNCTION reconciliation_refuse_change()"
    for table in APPEND_ONLY
] + [
    f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
    "FOR EACH STATEMENT EXECUTE FUNCTION reconciliation_refuse_change()"
    for table in TABLES
]
DROP_TRIGGERS = (
    [f"DROP TRIGGER {table}_no_truncate ON {table}" for table in reversed(TABLES)]
    + [f"DROP TRIGGER {table}_append_only ON {table}" for table in reversed(APPEND_ONLY)]
    + [
        "DROP TRIGGER reconciliation_closeoutevent_settled ON reconciliation_closeoutevent",
        "DROP FUNCTION reconciliation_closeoutevent_settled()",
        "DROP TRIGGER reconciliation_closeoutstate_no_delete ON reconciliation_closeoutstate",
        "DROP TRIGGER reconciliation_closeoutstate_guard ON reconciliation_closeoutstate",
        "DROP TRIGGER reconciliation_closeoutevent_guard ON reconciliation_closeoutevent",
        "DROP TRIGGER reconciliation_run_no_delete ON reconciliation_run",
        "DROP TRIGGER reconciliation_run_guard ON reconciliation_run",
        "DROP FUNCTION reconciliation_closeoutstate_guard()",
        "DROP FUNCTION reconciliation_closeoutevent_guard()",
        "DROP FUNCTION reconciliation_purge_begun()",
        "DROP FUNCTION reconciliation_run_guard()",
        "DROP FUNCTION reconciliation_refuse_change()",
    ]
)

SEED = "INSERT INTO reconciliation_closeoutstate (id, state, current_event_id, version) VALUES (1, 'OPEN', NULL, 0)"


def revoke_append_only(apps, schema_editor):
    from psycopg import sql

    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        for table in APPEND_ONLY:
            statement = sql.SQL("REVOKE UPDATE, DELETE, TRUNCATE ON {table} FROM {app}").format(
                table=sql.Identifier(table), app=sql.Identifier(settings.DB_RUNTIME_ROLE)
            )
            cursor.execute(statement.as_string(connection.connection))


def refuse_reverse_while_rows_exist(apps, schema_editor):
    """The reverse drops the tables: never while any holds a row (TD-42). All are locked first, so nothing can
    slip in between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(GUARDED_ROWS) + " IN SHARE MODE")
        for table in GUARDED_ROWS:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")  # noqa: S608
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply reconciliation.0001: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    atomic = True  # the tables, the REVOKE, the checks, the triggers and the seed commit together or not at all
    initial = True

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CloseoutEvent',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('seq', models.IntegerField()),
                ('kind', models.CharField(max_length=8)),
                ('reason', models.TextField()),
                ('report', models.JSONField(null=True)),
                ('report_sha256', models.CharField(max_length=64, null=True)),
                ('txid', models.BigIntegerField(db_default=0)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('correlation_id', models.UUIDField()),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'reconciliation_closeoutevent',
            },
        ),
        migrations.CreateModel(
            name='CloseoutState',
            fields=[
                ('id', models.SmallIntegerField(primary_key=True, serialize=False)),
                ('state', models.CharField(max_length=6)),
                ('version', models.IntegerField()),
                ('current_event', models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='reconciliation.closeoutevent')),
            ],
            options={
                'db_table': 'reconciliation_closeoutstate',
            },
        ),
        migrations.CreateModel(
            name='Run',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('flow', models.CharField(max_length=13)),
                ('scope', models.CharField(max_length=6)),
                ('state', models.CharField(max_length=7)),
                ('since', models.DateTimeField(null=True)),
                ('until', models.DateTimeField(null=True)),
                ('counts', models.JSONField(default=dict)),
                ('error_code', models.CharField(max_length=16, null=True)),
                ('requested_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('started_at', models.DateTimeField(null=True)),
                ('finished_at', models.DateTimeField(null=True)),
                ('flow_watermark', models.DateTimeField(null=True)),
                ('correlation_id', models.UUIDField()),
                ('requested_by', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'reconciliation_run',
            },
        ),
        migrations.CreateModel(
            name='Item',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('klass', models.CharField(max_length=20)),
                ('payment_ref', models.CharField(max_length=11, null=True)),
                ('gateway_order_id', models.CharField(max_length=64, null=True)),
                ('gateway_payment_id', models.CharField(max_length=64, null=True)),
                ('system_amount_paise', models.BigIntegerField(null=True)),
                ('gateway_amount_paise', models.BigIntegerField(null=True)),
                ('subject_key', models.CharField(max_length=160)),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('run', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='items', to='reconciliation.run')),
            ],
            options={
                'db_table': 'reconciliation_item',
            },
        ),
        migrations.CreateModel(
            name='Acknowledgement',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('subject_key', models.CharField(max_length=160)),
                ('kind', models.CharField(max_length=9)),
                ('disposition', models.CharField(max_length=21)),
                ('reason', models.TextField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('correlation_id', models.UUIDField()),
                ('actor', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'db_table': 'reconciliation_acknowledgement',
                'constraints': [models.UniqueConstraint(fields=('subject_key',), name='recon_ack_key')],
            },
        ),
        migrations.AddConstraint(
            model_name='closeoutevent',
            constraint=models.UniqueConstraint(fields=('seq',), name='recon_event_seq_key'),
        ),
        migrations.AddIndex(
            model_name='run',
            index=models.Index(fields=['flow', '-id'], name='recon_run_flow_idx'),
        ),
        migrations.AddConstraint(
            model_name='run',
            constraint=models.UniqueConstraint(fields=('ref',), name='recon_run_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='run',
            constraint=models.UniqueConstraint(condition=models.Q(('state__in', ['QUEUED', 'RUNNING'])), fields=('flow',), name='recon_run_one_active'),
        ),
        migrations.AddIndex(
            model_name='item',
            index=models.Index(fields=['run', 'klass', 'id'], name='recon_item_run_idx'),
        ),
        migrations.AddIndex(
            model_name='item',
            index=models.Index(fields=['subject_key'], name='recon_item_subject_idx'),
        ),
            # SD-14: the REVOKE inside this migration's transaction, immediately after the tables.
        migrations.RunPython(revoke_append_only, migrations.RunPython.noop),
        migrations.RunSQL(
            sql=[
                f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({expression})"
                for table, name, expression in CHECKS
            ],
            reverse_sql=migrations.RunSQL.noop,  # the tables are dropped by the reverse of CreateModel
        ),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        migrations.RunSQL(sql=SEED, reverse_sql=migrations.RunSQL.noop),
        # Last, so it runs first in reverse (TD-42): no row may exist when the tables are unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
