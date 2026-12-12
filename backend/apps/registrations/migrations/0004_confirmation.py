# 4.6b1a (plan 4.6b section 4; CF-2, CF-15, CF-16; adoption 4.6b-4.11a): payment confirmation.
#
# Registration: confirmed_at, base_coins_awarded, qr_token (a PARTIAL unique index, so setting it is a non-key
# update, 4.4b M-1) and their CHECKs (every branch NULL-safe, no database default, no composite FK).
# History: cause ZERO_TOTAL, actor STAFF, and a CHECK tying each to_state to its causes.
# Guards: the registration edge trigger (CF-16) and the set-once rules; the order guard of 0001 already makes
# every stamped time set-once. TD-42 reverse guard last (so it runs first in reverse).

from django.db import migrations, models

REGISTRATION = "registrations_registration"
HISTORY = "registrations_orderstatechange"

ADD_CHECKS = [
    f"""ALTER TABLE {REGISTRATION}
  ADD CONSTRAINT registrations_registration_confirm_shape CHECK (
       (confirmed_at IS NULL AND base_coins_awarded IS NULL AND qr_token IS NULL)
    OR (confirmed_at IS NOT NULL AND base_coins_awarded IS NOT NULL AND qr_token IS NOT NULL
        AND is_paid AND paid_at IS NOT NULL AND confirmed_at >= paid_at)),
  ADD CONSTRAINT registrations_registration_confirm_state CHECK (
       (state IN ('CONFIRMED', 'CHECKED_IN') AND confirmed_at IS NOT NULL)
    OR (state IN ('PENDING_PAYMENT', 'PENDING_TEAM_CONFIRMATION', 'VOID') AND confirmed_at IS NULL)
    OR state = 'CANCELLED'),
  ADD CONSTRAINT registrations_registration_coins_range CHECK (
       base_coins_awarded IS NULL OR base_coins_awarded BETWEEN 0 AND 1000000000),
  ADD CONSTRAINT registrations_registration_qr_format CHECK (
       qr_token IS NULL OR qr_token ~ '^[0-9A-HJKMNP-TV-Z]{{26}}$')""",
    f"""ALTER TABLE {HISTORY} DROP CONSTRAINT registrations_history_shape,
  ADD CONSTRAINT registrations_history_shape CHECK (
    cause IN ('SUBMITTED', 'RESERVATION_LAPSED', 'PAYMENT_SUCCEEDED', 'PAYMENT_FAILED', 'PAYMENT_EXPIRED',
              'ZERO_TOTAL', 'CHILDREN_FINAL')
    AND actor_type IN ('PARTICIPANT', 'STAFF', 'SYSTEM')
    AND to_state IN ('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED')
    AND (from_state IS NULL OR from_state IN ('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED'))),
  ADD CONSTRAINT registrations_history_cause_fits CHECK (
       (to_state = 'AWAITING_PAYMENT' AND cause = 'SUBMITTED')
    OR (to_state = 'PAID' AND cause IN ('PAYMENT_SUCCEEDED', 'ZERO_TOTAL'))
    OR (to_state = 'FAILED' AND cause IN ('PAYMENT_FAILED', 'PAYMENT_EXPIRED'))
    OR (to_state = 'EXPIRED' AND cause = 'RESERVATION_LAPSED')
    OR (to_state = 'COMPLETED' AND cause = 'CHILDREN_FINAL'))""",
]
DROP_CHECKS = [
    f"""ALTER TABLE {HISTORY} DROP CONSTRAINT registrations_history_cause_fits,
  DROP CONSTRAINT registrations_history_shape,
  ADD CONSTRAINT registrations_history_shape CHECK (
    cause IN ('SUBMITTED', 'RESERVATION_LAPSED', 'PAYMENT_SUCCEEDED', 'PAYMENT_FAILED', 'PAYMENT_EXPIRED',
              'CHILDREN_FINAL') AND actor_type IN ('PARTICIPANT', 'SYSTEM')
    AND to_state IN ('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED')
    AND (from_state IS NULL OR from_state IN ('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED')))""",
    f"""ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_qr_format,
  DROP CONSTRAINT registrations_registration_coins_range,
  DROP CONSTRAINT registrations_registration_confirm_state,
  DROP CONSTRAINT registrations_registration_confirm_shape""",
]

GUARD_NEW = """
CREATE OR REPLACE FUNCTION registrations_registration_guard() RETURNS trigger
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
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           (OLD.state = 'PENDING_PAYMENT' AND NEW.state IN ('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'VOID'))
        OR (OLD.state = 'PENDING_TEAM_CONFIRMATION' AND NEW.state IN ('CONFIRMED', 'VOID')))
    THEN
        RAISE EXCEPTION 'a registration may not move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.is_paid AND NOT NEW.is_paid)
       OR (OLD.paid_at IS NOT NULL AND NEW.paid_at IS DISTINCT FROM OLD.paid_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
       OR (OLD.qr_token IS NOT NULL AND NEW.qr_token IS DISTINCT FROM OLD.qr_token)
       OR (OLD.base_coins_awarded IS NOT NULL AND NEW.base_coins_awarded IS DISTINCT FROM OLD.base_coins_awarded)
    THEN
        RAISE EXCEPTION 'a registration''s payment, confirmation, coins and QR are set once'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$
"""
# The reverse restores 0001's exact text (identity only; the state edges belong to 4.6b).
GUARD_OLD = """
CREATE OR REPLACE FUNCTION registrations_registration_guard() RETURNS trigger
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


def refuse_reverse_while_confirmed(apps, schema_editor):
    """TD-42: never unapply while confirmation data exists; the tables are locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(
            "LOCK TABLE registrations_registrationorder, registrations_registration, "
            "registrations_orderstatechange IN SHARE MODE"
        )
        cursor.execute(
            "SELECT EXISTS (SELECT 1 FROM registrations_registration WHERE confirmed_at IS NOT NULL) "
            "OR EXISTS (SELECT 1 FROM registrations_registrationorder WHERE state IN ('PAID', 'FAILED')) "
            "OR EXISTS (SELECT 1 FROM registrations_orderstatechange "
            "WHERE cause = 'ZERO_TOTAL' OR actor_type = 'STAFF')"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply registrations.0004: confirmation data exists (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0003_order_payment_link"),
    ]

    operations = [
        migrations.AddField(
            model_name="registration",
            name="confirmed_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name="registration",
            name="base_coins_awarded",
            field=models.IntegerField(null=True),
        ),
        migrations.AddField(
            model_name="registration",
            name="qr_token",
            field=models.CharField(max_length=26, null=True),
        ),
        migrations.AddConstraint(
            model_name="registration",
            constraint=models.UniqueConstraint(
                condition=models.Q(("qr_token__isnull", False)),
                fields=("qr_token",),
                name="registrations_registration_qr_key",
            ),
        ),
        migrations.RunSQL(sql=ADD_CHECKS, reverse_sql=DROP_CHECKS),
        migrations.RunSQL(sql=GUARD_NEW, reverse_sql=GUARD_OLD),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_confirmed),
    ]
