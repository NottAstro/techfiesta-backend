# 4.6a1 (docs/phase-4/4.6a-CHECKOUT-CP0-PLAN.md section 4; CK-3, CK-5, CK-7; SD-14, SD-88): orders, capacity
# reservations, registrations, line items and the order history.
#
# * The REVOKE of UPDATE, DELETE and TRUNCATE on the two append-only tables (line items, history) from the
#   runtime role is inside this migration's own transaction (SD-14; the 4.7a H-1 finding). Self-contained on
#   purpose: a migration must not depend on later application code.
# * Only `created_at` and `updated_at` of registrations and line items default to `statement_timestamp()`.
#   There is no parametrised `db_default` and no composite foreign key here: every composite key is `0002`
#   (TD-41 (a)). Every unique rule is a named constraint or index.
# * Every CHECK is SQL below; every branch tests the nullable columns with IS [NOT] NULL, so none can evaluate
#   to NULL and let a row through. The two "[SRS]" CHECKs forbid PAID or CONVERTED at or after `expires_at`
#   (FR-REG-13, FR-PAY-3): a lapsed hold can never convert and an order can never be paid after it.
# * Triggers: one guard function per table (order, reservation, registration), the append-only refusal for
#   line items and history, a statement-level no-truncate on all five tables, and two DEFERRED constraint
#   triggers (they fire at commit): `registrations_order_consistency` (an order has line items, its total is
#   their sum, one reservation per line item) and `registrations_reserved_bound` (the event's
#   `places_reserved` is never below its live reservations: the no-oversell backstop for any writer that
#   skipped the event lock, CK-7 (c)).
# * The reverse refuses while any row exists (TD-42): it locks the five tables first, then checks.

import django.db.models.deletion
import django.db.models.functions.datetime
from django.conf import settings
from django.db import migrations, models


TABLES = (
    "registrations_registrationorder",
    "registrations_capacityreservation",
    "registrations_registration",
    "registrations_orderlineitem",
    "registrations_orderstatechange",
)
APPEND_ONLY = ("registrations_orderlineitem", "registrations_orderstatechange")

ORDER_STATES = "'AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED'"
CHECKS = {
    "registrations_registrationorder": [
        (
            "registrations_order_state_shape",
            "(state = 'AWAITING_PAYMENT' AND paid_at IS NULL AND expired_at IS NULL AND failed_at IS NULL "
            "AND completed_at IS NULL) "
            "OR (state = 'EXPIRED' AND expired_at IS NOT NULL AND paid_at IS NULL AND failed_at IS NULL "
            "AND completed_at IS NULL) "
            "OR (state = 'FAILED' AND failed_at IS NOT NULL AND paid_at IS NULL AND expired_at IS NULL "
            "AND completed_at IS NULL) "
            "OR (state IN ('PAID', 'COMPLETED') AND paid_at IS NOT NULL AND paid_at < reservation_expires_at "  # [SRS]
            "AND expired_at IS NULL AND failed_at IS NULL AND ((state = 'COMPLETED') = (completed_at IS NOT NULL)))",
        ),
        ("registrations_order_amounts", "total_amount >= 0 AND reservation_expires_at > created_at"),
        ("registrations_order_ref_format", "ref ~ '^OR-[0-9A-HJKMNP-TV-Z]{8}$'"),
        (
            "registrations_order_key_format",
            "request_key ~ '^[A-Za-z0-9_-]{8,64}$' AND request_hash ~ '^[0-9a-f]{64}$'",
        ),
    ],
    "registrations_capacityreservation": [
        (
            "registrations_reservation_shape",
            "places = 1 AND expires_at > created_at AND ("
            "(state = 'ACTIVE' AND resolved_at IS NULL AND release_reason IS NULL) "
            "OR (state = 'CONVERTED' AND resolved_at IS NOT NULL AND resolved_at < expires_at "  # [SRS]
            "AND release_reason IS NULL) "
            "OR (state = 'RELEASED' AND resolved_at IS NOT NULL AND release_reason IS NOT NULL "
            "AND release_reason IN ('ORDER_EXPIRED', 'ORDER_FAILED')))",
        ),
    ],
    "registrations_registration": [
        (
            "registrations_registration_state_valid",
            "state IN ('PENDING_PAYMENT', 'PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN', "
            "'CANCELLED', 'VOID')",
        ),
        ("registrations_registration_paid_shape", "is_paid = (paid_at IS NOT NULL)"),
        (
            "registrations_registration_void_shape",
            "(state = 'VOID' AND voided_at IS NOT NULL AND void_reason IS NOT NULL "
            "AND void_reason IN ('ORDER_EXPIRED', 'ORDER_FAILED', 'ROSTER_LOCK')) "
            "OR (state <> 'VOID' AND voided_at IS NULL AND void_reason IS NULL)",
        ),
        ("registrations_registration_ref_format", "ref ~ '^RG-[0-9A-HJKMNP-TV-Z]{8}$'"),
    ],
    "registrations_orderlineitem": [
        (
            "registrations_lineitem_shape",
            "position BETWEEN 0 AND 19 AND fee_amount BETWEEN 0 AND 2147483647 "
            "AND participation_mode IN ('SOLO', 'TEAM')",
        ),
    ],
    "registrations_orderstatechange": [
        (
            "registrations_history_shape",
            "cause IN ('SUBMITTED', 'RESERVATION_LAPSED', 'PAYMENT_SUCCEEDED', 'PAYMENT_FAILED', "
            "'PAYMENT_EXPIRED', 'CHILDREN_FINAL') AND actor_type IN ('PARTICIPANT', 'SYSTEM') "
            f"AND to_state IN ({ORDER_STATES}) AND (from_state IS NULL OR from_state IN ({ORDER_STATES}))",
        ),
    ],
}


def _add_checks():
    return [
        f"ALTER TABLE {table} "
        + ", ".join(f"ADD CONSTRAINT {name} CHECK ({expression})" for name, expression in checks)
        for table, checks in CHECKS.items()
    ]


REFUSE = """
CREATE FUNCTION registrations_refuse_change() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'registration history is append-only: % refused (SD-14)', TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$
"""

ORDER_GUARD = """
CREATE FUNCTION registrations_order_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'registration orders are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.payer_id, NEW.total_amount, NEW.reservation_expires_at, NEW.created_at,
           NEW.settings_version, NEW.request_key, NEW.request_hash, NEW.correlation_id)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.payer_id, OLD.total_amount, OLD.reservation_expires_at, OLD.created_at,
           OLD.settings_version, OLD.request_key, OLD.request_hash, OLD.correlation_id)
    THEN
        RAISE EXCEPTION 'an order''s identity, payer, total, expiry and request never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           (OLD.state = 'AWAITING_PAYMENT' AND NEW.state IN ('PAID', 'EXPIRED', 'FAILED'))
        OR (OLD.state = 'PAID' AND NEW.state = 'COMPLETED'))
    THEN
        RAISE EXCEPTION 'an order may not move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.paid_at IS NOT NULL AND NEW.paid_at IS DISTINCT FROM OLD.paid_at)
       OR (OLD.expired_at IS NOT NULL AND NEW.expired_at IS DISTINCT FROM OLD.expired_at)
       OR (OLD.failed_at IS NOT NULL AND NEW.failed_at IS DISTINCT FROM OLD.failed_at)
       OR (OLD.completed_at IS NOT NULL AND NEW.completed_at IS DISTINCT FROM OLD.completed_at)
    THEN
        RAISE EXCEPTION 'an order''s stamped times never change' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

RESERVATION_GUARD = """
CREATE FUNCTION registrations_reservation_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'capacity reservations are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.state <> 'ACTIVE' OR NEW.state = 'ACTIVE'
       OR ROW(NEW.id, NEW.event_id, NEW.order_id, NEW.places, NEW.expires_at, NEW.created_at)
          IS DISTINCT FROM
          ROW(OLD.id, OLD.event_id, OLD.order_id, OLD.places, OLD.expires_at, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a reservation changes once, from ACTIVE to CONVERTED or RELEASED'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

REGISTRATION_GUARD = """
CREATE FUNCTION registrations_registration_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'registrations are never deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF ROW(NEW.id, NEW.ref, NEW.event_id, NEW.participant_id, NEW.order_id, NEW.capacity_reservation_id,
           NEW.option_id, NEW.event_config_version, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.ref, OLD.event_id, OLD.participant_id, OLD.order_id, OLD.capacity_reservation_id,
           OLD.option_id, OLD.event_config_version, OLD.created_at)
    THEN
        RAISE EXCEPTION 'a registration''s identity, event, participant, order and option never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""

ORDER_CONSISTENCY = """
CREATE FUNCTION registrations_check_order() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    items integer;
    fees bigint;
    reservations integer;
BEGIN
    SELECT count(*), COALESCE(sum(fee_amount), 0) INTO items, fees
      FROM registrations_orderlineitem WHERE order_id = NEW.id;
    SELECT count(*) INTO reservations FROM registrations_capacityreservation WHERE order_id = NEW.id;
    IF items < 1 OR fees <> NEW.total_amount OR reservations <> items THEN
        RAISE EXCEPTION 'order % must have line items summing to its total, one reservation each', NEW.ref
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$
"""

RESERVED_BOUND = """
CREATE FUNCTION registrations_check_reserved() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    reserved integer;
    live integer;
BEGIN
    SELECT places_reserved INTO reserved FROM events_registerableevent WHERE id = NEW.event_id;
    SELECT count(*) INTO live FROM registrations_capacityreservation
      WHERE event_id = NEW.event_id AND state = 'ACTIVE' AND expires_at > statement_timestamp();
    IF reserved < live THEN
        RAISE EXCEPTION 'event % has % live reservations but counts % (no oversell, CK-7)', NEW.event_id, live, reserved
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$
"""

TRIGGERS = [
    REFUSE,
    ORDER_GUARD,
    RESERVATION_GUARD,
    REGISTRATION_GUARD,
    ORDER_CONSISTENCY,
    RESERVED_BOUND,
    "CREATE TRIGGER registrations_order_guard BEFORE UPDATE OR DELETE ON registrations_registrationorder "
    "FOR EACH ROW EXECUTE FUNCTION registrations_order_guard()",
    "CREATE TRIGGER registrations_reservation_guard BEFORE UPDATE OR DELETE ON registrations_capacityreservation "
    "FOR EACH ROW EXECUTE FUNCTION registrations_reservation_guard()",
    "CREATE TRIGGER registrations_registration_guard BEFORE UPDATE OR DELETE ON registrations_registration "
    "FOR EACH ROW EXECUTE FUNCTION registrations_registration_guard()",
    "CREATE TRIGGER registrations_lineitem_append_only BEFORE UPDATE OR DELETE ON registrations_orderlineitem "
    "FOR EACH ROW EXECUTE FUNCTION registrations_refuse_change()",
    "CREATE TRIGGER registrations_history_append_only BEFORE UPDATE OR DELETE ON registrations_orderstatechange "
    "FOR EACH ROW EXECUTE FUNCTION registrations_refuse_change()",
    *[
        f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
        "FOR EACH STATEMENT EXECUTE FUNCTION registrations_refuse_change()"
        for table in TABLES
    ],
    "CREATE CONSTRAINT TRIGGER registrations_order_consistency AFTER INSERT ON registrations_registrationorder "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION registrations_check_order()",
    "CREATE CONSTRAINT TRIGGER registrations_reserved_bound AFTER INSERT ON registrations_capacityreservation "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION registrations_check_reserved()",
]
DROP_TRIGGERS = [
    "DROP TRIGGER registrations_reserved_bound ON registrations_capacityreservation",
    "DROP TRIGGER registrations_order_consistency ON registrations_registrationorder",
    *[f"DROP TRIGGER {table}_no_truncate ON {table}" for table in reversed(TABLES)],
    "DROP TRIGGER registrations_history_append_only ON registrations_orderstatechange",
    "DROP TRIGGER registrations_lineitem_append_only ON registrations_orderlineitem",
    "DROP TRIGGER registrations_registration_guard ON registrations_registration",
    "DROP TRIGGER registrations_reservation_guard ON registrations_capacityreservation",
    "DROP TRIGGER registrations_order_guard ON registrations_registrationorder",
    "DROP FUNCTION registrations_check_reserved()",
    "DROP FUNCTION registrations_check_order()",
    "DROP FUNCTION registrations_registration_guard()",
    "DROP FUNCTION registrations_reservation_guard()",
    "DROP FUNCTION registrations_order_guard()",
    "DROP FUNCTION registrations_refuse_change()",
]


def revoke_history_mutation(apps, schema_editor):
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
    """TD-42: never unapply while any row exists. The five tables are locked first, so nothing slips in
    between the check and the drop."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE " + ", ".join(TABLES) + " IN SHARE MODE")
        for table in TABLES:
            cursor.execute(f"SELECT EXISTS (SELECT 1 FROM {table})")
            if cursor.fetchone()[0]:
                raise RuntimeError(f"Refusing to unapply registrations.0001: {table} holds rows (TD-42).")


class Migration(migrations.Migration):

    atomic = True  # tables, REVOKE, CHECKs and triggers commit together or not at all
    initial = True

    dependencies = [
        ('events', '0003_option_owner_key'),
        ('festival', '0005_adjustment_threshold'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='CapacityReservation',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('state', models.CharField(max_length=9)),
                ('places', models.SmallIntegerField()),
                ('expires_at', models.DateTimeField()),
                ('created_at', models.DateTimeField()),
                ('resolved_at', models.DateTimeField(null=True)),
                ('release_reason', models.CharField(max_length=16, null=True)),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
            ],
        ),
        migrations.CreateModel(
            name='RegistrationOrder',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('state', models.CharField(max_length=16)),
                ('total_amount', models.BigIntegerField()),
                ('reservation_expires_at', models.DateTimeField()),
                ('created_at', models.DateTimeField()),
                ('paid_at', models.DateTimeField(null=True)),
                ('expired_at', models.DateTimeField(null=True)),
                ('failed_at', models.DateTimeField(null=True)),
                ('completed_at', models.DateTimeField(null=True)),
                ('request_key', models.CharField(max_length=64)),
                ('request_hash', models.CharField(max_length=64)),
                ('correlation_id', models.UUIDField()),
                ('payer', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('settings_version', models.ForeignKey(db_column='settings_version', on_delete=django.db.models.deletion.PROTECT, related_name='+', to='festival.platformsettingshistory', to_field='version')),
            ],
        ),
        migrations.CreateModel(
            name='Registration',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('ref', models.CharField(max_length=11)),
                ('state', models.CharField(max_length=25)),
                ('is_paid', models.BooleanField()),
                ('paid_at', models.DateTimeField(null=True)),
                ('voided_at', models.DateTimeField(null=True)),
                ('void_reason', models.CharField(max_length=16, null=True)),
                ('event_config_version', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('updated_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('capacity_reservation', models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.capacityreservation')),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
                ('option', models.ForeignKey(db_index=False, null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.eventoption')),
                ('participant', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('order', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registrationorder')),
            ],
        ),
        migrations.CreateModel(
            name='OrderStateChange',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('from_state', models.CharField(max_length=16, null=True)),
                ('to_state', models.CharField(max_length=16)),
                ('cause', models.CharField(max_length=20)),
                ('actor_type', models.CharField(max_length=11)),
                ('correlation_id', models.UUIDField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('order', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registrationorder')),
            ],
        ),
        migrations.CreateModel(
            name='OrderLineItem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('position', models.SmallIntegerField()),
                ('fee_amount', models.BigIntegerField()),
                ('participation_mode', models.CharField(max_length=4)),
                ('event_config_version', models.IntegerField()),
                ('created_at', models.DateTimeField(db_default=django.db.models.functions.datetime.Now())),
                ('event', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='events.registerableevent')),
                ('registration', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registration')),
                ('order', models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registrationorder')),
            ],
        ),
        migrations.AddField(
            model_name='capacityreservation',
            name='order',
            field=models.ForeignKey(db_index=False, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='registrations.registrationorder'),
        ),
        migrations.AddIndex(
            model_name='registrationorder',
            index=models.Index(condition=models.Q(('state', 'AWAITING_PAYMENT')), fields=['reservation_expires_at', 'id'], name='registrations_order_due_idx'),
        ),
        migrations.AddIndex(
            model_name='registrationorder',
            index=models.Index(fields=['payer', 'created_at', 'id'], name='registrations_order_payer_idx'),
        ),
        migrations.AddConstraint(
            model_name='registrationorder',
            constraint=models.UniqueConstraint(fields=('ref',), name='registrations_order_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='registrationorder',
            constraint=models.UniqueConstraint(fields=('payer', 'request_key'), name='registrations_order_request_key'),
        ),
        migrations.AddConstraint(
            model_name='registrationorder',
            constraint=models.UniqueConstraint(fields=('id', 'reservation_expires_at'), name='registrations_order_expiry_key'),
        ),
        migrations.AddIndex(
            model_name='registration',
            index=models.Index(fields=['participant', 'created_at', 'id'], name='registrations_reg_partic_idx'),
        ),
        migrations.AddIndex(
            model_name='registration',
            index=models.Index(fields=['order'], name='registrations_reg_order_idx'),
        ),
        migrations.AddIndex(
            model_name='registration',
            index=models.Index(fields=['event', 'state'], name='registrations_reg_event_idx'),
        ),
        migrations.AddConstraint(
            model_name='registration',
            constraint=models.UniqueConstraint(fields=('ref',), name='registrations_registration_ref_key'),
        ),
        migrations.AddConstraint(
            model_name='registration',
            constraint=models.UniqueConstraint(fields=('capacity_reservation',), name='registrations_registration_reservation_key'),
        ),
        migrations.AddConstraint(
            model_name='registration',
            constraint=models.UniqueConstraint(fields=('id', 'order', 'event'), name='registrations_registration_owner_key'),
        ),
        migrations.AddConstraint(
            model_name='registration',
            constraint=models.UniqueConstraint(condition=models.Q(('state__in', ['CANCELLED', 'VOID']), _negated=True), fields=('participant', 'event'), name='registrations_registration_one_active'),
        ),
        migrations.AddConstraint(
            model_name='orderstatechange',
            constraint=models.UniqueConstraint(fields=('order', 'to_state'), name='registrations_history_once'),
        ),
        migrations.AddConstraint(
            model_name='orderlineitem',
            constraint=models.UniqueConstraint(fields=('order', 'event'), name='registrations_lineitem_order_event_key'),
        ),
        migrations.AddConstraint(
            model_name='orderlineitem',
            constraint=models.UniqueConstraint(fields=('registration',), name='registrations_lineitem_registration_key'),
        ),
        migrations.AddConstraint(
            model_name='orderlineitem',
            constraint=models.UniqueConstraint(fields=('order', 'position'), name='registrations_lineitem_position_key'),
        ),
        migrations.AddIndex(
            model_name='capacityreservation',
            index=models.Index(condition=models.Q(('state', 'ACTIVE')), fields=['event', 'expires_at'], name='registrations_resv_live_idx'),
        ),
        migrations.AddIndex(
            model_name='capacityreservation',
            index=models.Index(fields=['order'], name='registrations_resv_order_idx'),
        ),
        migrations.AddConstraint(
            model_name='capacityreservation',
            constraint=models.UniqueConstraint(fields=('id', 'order', 'event'), name='registrations_reservation_owner_key'),
        ),
        migrations.AddConstraint(
            model_name='capacityreservation',
            constraint=models.UniqueConstraint(condition=models.Q(('state', 'ACTIVE')), fields=('order', 'event'), name='registrations_reservation_one_active'),
        ),
        migrations.RunSQL(sql=_add_checks(), reverse_sql=migrations.RunSQL.noop),  # dropped with the tables
        # SD-14: the REVOKE inside this migration's transaction.
        migrations.RunPython(revoke_history_mutation, migrations.RunPython.noop),
        migrations.RunSQL(sql=TRIGGERS, reverse_sql=DROP_TRIGGERS),
        # Last, so it runs first in reverse (TD-42): no row may exist when this is unapplied.
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_rows_exist),
    ]
