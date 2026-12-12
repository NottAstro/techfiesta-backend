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


def _body(sql_text: str) -> str:
    """The function body between the `$$` delimiters, whitespace-normalised."""
    return " ".join(sql_text.split("$$")[1].split())


def _installed_body(schema_editor) -> str | None:
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = 'registrations_registration_guard'")
        row = cursor.fetchone()
    return None if row is None else " ".join(row[0].split())


def refuse_unless_predecessor(apps, schema_editor):
    """Review M1: 4.6c and 4.6d replace this function too. Never overwrite text this migration did not expect:
    refuse unless the installed body is exactly `0004`'s (the integrator then re-bases the edges, K-2)."""
    if schema_editor.connection.vendor == "postgresql" and _installed_body(schema_editor) != _body(GUARD_IN_FORCE):
        raise RuntimeError(
            "Refusing registrations.0006: registrations_registration_guard is not the text 0004 installed; "
            "re-base this migration's edge onto the text in force."
        )


def refuse_unless_successor(apps, schema_editor):
    """The reverse restores `0004`'s text only over this migration's own text (M1)."""
    if schema_editor.connection.vendor == "postgresql" and _installed_body(schema_editor) != _body(GUARD_WITH_CHECKED_IN):
        raise RuntimeError(
            "Refusing to unapply registrations.0006: the guard function was changed after it; "
            "re-base before reversing."
        )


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
        migrations.RunPython(refuse_unless_predecessor, migrations.RunPython.noop),
        migrations.RunSQL(sql=GUARD_WITH_CHECKED_IN, reverse_sql=GUARD_IN_FORCE),
        migrations.RunPython(migrations.RunPython.noop, refuse_unless_successor),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_checked_in),
    ]
