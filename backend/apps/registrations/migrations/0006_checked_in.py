# 4.6e (plan 4.6e CI-11; 4.6b CF-16): the registration edge `CONFIRMED -> CHECKED_IN`.
#
# `registrations_registration_guard` is replaced with the text in force after `0004` plus that one edge. The
# deferred constraint trigger that a `CHECKED_IN` row has its attendance record is `attendance.0001`'s (it
# needs the table). The reverse restores `0004`'s text exactly (TD-42). The reverse guard runs first in
# reverse: it locks the table and refuses while any registration is `CHECKED_IN`.
#
# 4.6c and 4.6d replace the same function: the integrator orders the migrations and re-applies each slice's
# edges on top of the text in force (plan 4.6e K-2); `tests/registrations/test_edge_trigger.py` lists every edge.

from django.db import migrations

GUARD_IN_FORCE = """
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

GUARD_WITH_CHECKED_IN = """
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
        OR (OLD.state = 'PENDING_TEAM_CONFIRMATION' AND NEW.state IN ('CONFIRMED', 'VOID'))
        OR (OLD.state = 'CONFIRMED' AND NEW.state = 'CHECKED_IN'))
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


def refuse_reverse_while_checked_in(apps, schema_editor):
    """TD-42: the edge is never removed while a registration is `CHECKED_IN`; the table is locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute("LOCK TABLE registrations_registration IN SHARE MODE")
        cursor.execute("SELECT EXISTS (SELECT 1 FROM registrations_registration WHERE state = 'CHECKED_IN')")
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply registrations.0006: a registration is CHECKED_IN (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0005_attendee_key"),
    ]

    operations = [
        migrations.RunSQL(sql=GUARD_WITH_CHECKED_IN, reverse_sql=GUARD_IN_FORCE),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_checked_in),
    ]
