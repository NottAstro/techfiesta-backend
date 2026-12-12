# Slice 4.6d1 CP-2 (plan 4.6d section 4; RL-2, RL-7, RL-8, RL-23; FR-REG-35, 36): an Admin cancels a registration.
#
# Registration: cancelled_at, cancelled_by, cancellation_reason, qr_invalidated_at (SRS 16.2 names), two CHECKs
# (every branch NULL-safe, no database default, no composite FK), the void vocabulary gains EVENT_ENDED, the
# order history gains the cause EVENT_CANCELLED, a reservation can be RELEASED with the reason EVENT_CANCELLED
# (a capture that lands after its event's cancellation). The registration guard function is REPLACED: its text
# is in ONE place, `GUARD_WITH_CANCELLATION`, built from `ALLOWED_EDGES`, so merging this text with 4.6c1's and
# 4.6e's edges (H-e) is a union of the two dictionaries. TD-42 reverse guard last (so it runs first in reverse).
#
# Numbered 0009 on this branch; the integrator re-parents it after the other registrations migrations.

from django.conf import settings
from django.db import migrations, models

REGISTRATION = "registrations_registration"
HISTORY = "registrations_orderstatechange"
RESERVATION = "registrations_capacityreservation"

# Every state edge the guard allows (plan section 4: edges to CANCELLED; CANCELLED and VOID are terminal).
# 4.6b1's edges are the first two lines; the rest is this slice.
ALLOWED_EDGES = {
    "PENDING_PAYMENT": ("PENDING_TEAM_CONFIRMATION", "CONFIRMED", "VOID", "CANCELLED"),
    "PENDING_TEAM_CONFIRMATION": ("CONFIRMED", "VOID", "CANCELLED"),
    "CONFIRMED": ("CANCELLED",),
    "CHECKED_IN": ("CANCELLED",),
}


def _edges_sql(edges):
    parts = []
    for old, news in edges.items():
        listed = ", ".join(f"'{state}'" for state in news)
        parts.append(f"(OLD.state = '{old}' AND NEW.state IN ({listed}))")
    return "\n        OR ".join(parts)


GUARD_HEAD = """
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
"""
GUARD_EDGES = """    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           {edges})
    THEN
        RAISE EXCEPTION 'a registration may not move from % to %', OLD.state, NEW.state
            USING ERRCODE = 'restrict_violation';
    END IF;
"""
GUARD_SET_ONCE = """    IF (OLD.is_paid AND NOT NEW.is_paid)
       OR (OLD.paid_at IS NOT NULL AND NEW.paid_at IS DISTINCT FROM OLD.paid_at)
       OR (OLD.confirmed_at IS NOT NULL AND NEW.confirmed_at IS DISTINCT FROM OLD.confirmed_at)
       OR (OLD.qr_token IS NOT NULL AND NEW.qr_token IS DISTINCT FROM OLD.qr_token)
       OR (OLD.base_coins_awarded IS NOT NULL AND NEW.base_coins_awarded IS DISTINCT FROM OLD.base_coins_awarded)
    THEN
        RAISE EXCEPTION 'a registration''s payment, confirmation, coins and QR are set once'
            USING ERRCODE = 'restrict_violation';
    END IF;
"""
GUARD_CANCELLATION_ONCE = """    IF (OLD.cancelled_at IS NOT NULL AND NEW.cancelled_at IS DISTINCT FROM OLD.cancelled_at)
       OR (OLD.cancelled_by_id IS NOT NULL AND NEW.cancelled_by_id IS DISTINCT FROM OLD.cancelled_by_id)
       OR (OLD.cancellation_reason IS NOT NULL AND NEW.cancellation_reason IS DISTINCT FROM OLD.cancellation_reason)
       OR (OLD.qr_invalidated_at IS NOT NULL AND NEW.qr_invalidated_at IS DISTINCT FROM OLD.qr_invalidated_at)
    THEN
        RAISE EXCEPTION 'a registration''s cancellation and QR invalidation are set once'
            USING ERRCODE = 'restrict_violation';
    END IF;
"""
GUARD_TAIL = """    RETURN NEW;
END;
$$
"""

# 4.6b1's text (0004), restored by the reverse.
GUARD_WITH_CANCELLATION = (
    GUARD_HEAD
    + GUARD_EDGES.format(edges=_edges_sql(ALLOWED_EDGES))
    + GUARD_SET_ONCE
    + GUARD_CANCELLATION_ONCE
    + GUARD_TAIL
)
GUARD_4_6B1 = (
    GUARD_HEAD
    + GUARD_EDGES.format(
        edges=_edges_sql(
            {
                "PENDING_PAYMENT": ("PENDING_TEAM_CONFIRMATION", "CONFIRMED", "VOID"),
                "PENDING_TEAM_CONFIRMATION": ("CONFIRMED", "VOID"),
            }
        )
    )
    + GUARD_SET_ONCE
    + GUARD_TAIL
)

HISTORY_SHAPE = """ALTER TABLE {table} DROP CONSTRAINT registrations_history_cause_fits,
  DROP CONSTRAINT registrations_history_shape,
  ADD CONSTRAINT registrations_history_shape CHECK (
    cause IN ('SUBMITTED', 'RESERVATION_LAPSED', 'PAYMENT_SUCCEEDED', 'PAYMENT_FAILED', 'PAYMENT_EXPIRED',
              'ZERO_TOTAL', 'CHILDREN_FINAL'{extra_cause})
    AND actor_type IN ('PARTICIPANT', 'STAFF', 'SYSTEM')
    AND to_state IN ('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED')
    AND (from_state IS NULL OR from_state IN ('AWAITING_PAYMENT', 'PAID', 'EXPIRED', 'FAILED', 'COMPLETED'))),
  ADD CONSTRAINT registrations_history_cause_fits CHECK (
       (to_state = 'AWAITING_PAYMENT' AND cause = 'SUBMITTED')
    OR (to_state = 'PAID' AND cause IN ('PAYMENT_SUCCEEDED', 'ZERO_TOTAL'))
    OR (to_state = 'FAILED' AND cause IN ('PAYMENT_FAILED', 'PAYMENT_EXPIRED'{extra_cause}))
    OR (to_state = 'EXPIRED' AND cause = 'RESERVATION_LAPSED')
    OR (to_state = 'COMPLETED' AND cause = 'CHILDREN_FINAL'))"""

VOID_SHAPE = """ALTER TABLE {table} DROP CONSTRAINT registrations_registration_void_shape,
  ADD CONSTRAINT registrations_registration_void_shape CHECK (
    (state = 'VOID' AND voided_at IS NOT NULL AND void_reason IS NOT NULL
     AND void_reason IN ('ORDER_EXPIRED', 'ORDER_FAILED', 'ROSTER_LOCK'{extra}))
    OR (state <> 'VOID' AND voided_at IS NULL AND void_reason IS NULL))"""

RESERVATION_SHAPE = """ALTER TABLE {table} DROP CONSTRAINT registrations_reservation_shape,
  ADD CONSTRAINT registrations_reservation_shape CHECK (
    places = 1 AND expires_at > created_at AND (
    (state = 'ACTIVE' AND resolved_at IS NULL AND release_reason IS NULL)
    OR (state = 'CONVERTED' AND resolved_at IS NOT NULL AND resolved_at < expires_at AND release_reason IS NULL)
    OR (state = 'RELEASED' AND resolved_at IS NOT NULL AND release_reason IS NOT NULL
        AND release_reason IN ('ORDER_EXPIRED', 'ORDER_FAILED'{extra}))))"""

ADD_CHECKS = [
    f"""ALTER TABLE {REGISTRATION}
  ADD CONSTRAINT registrations_registration_cancel_shape CHECK (
       (state = 'CANCELLED' AND cancelled_at IS NOT NULL AND cancelled_by_id IS NOT NULL
        AND cancellation_reason IS NOT NULL AND char_length(cancellation_reason) BETWEEN 1 AND 500)
    OR (state <> 'CANCELLED' AND cancelled_at IS NULL AND cancelled_by_id IS NULL
        AND cancellation_reason IS NULL)),
  ADD CONSTRAINT registrations_registration_qr_dead_shape CHECK (
       qr_invalidated_at IS NULL OR qr_token IS NOT NULL)""",
    VOID_SHAPE.format(table=REGISTRATION, extra=", 'EVENT_ENDED'"),
    HISTORY_SHAPE.format(table=HISTORY, extra_cause=", 'EVENT_CANCELLED'"),
    RESERVATION_SHAPE.format(table=RESERVATION, extra=", 'EVENT_CANCELLED'"),
]
DROP_CHECKS = [
    RESERVATION_SHAPE.format(table=RESERVATION, extra=""),
    HISTORY_SHAPE.format(table=HISTORY, extra_cause=""),
    VOID_SHAPE.format(table=REGISTRATION, extra=""),
    f"""ALTER TABLE {REGISTRATION} DROP CONSTRAINT registrations_registration_qr_dead_shape,
  DROP CONSTRAINT registrations_registration_cancel_shape""",
]


def refuse_reverse_while_cancelled(apps, schema_editor):
    """TD-42: never unapply while cancellation data exists; the tables are locked first."""
    connection = schema_editor.connection
    if connection.vendor != "postgresql":
        return
    with connection.cursor() as cursor:
        cursor.execute(f"LOCK TABLE {REGISTRATION}, {HISTORY}, {RESERVATION} IN SHARE MODE")
        cursor.execute(
            f"SELECT EXISTS (SELECT 1 FROM {REGISTRATION} WHERE state = 'CANCELLED' "
            "OR qr_invalidated_at IS NOT NULL OR void_reason = 'EVENT_ENDED') "
            f"OR EXISTS (SELECT 1 FROM {HISTORY} WHERE cause = 'EVENT_CANCELLED') "
            f"OR EXISTS (SELECT 1 FROM {RESERVATION} WHERE release_reason = 'EVENT_CANCELLED')"
        )
        if cursor.fetchone()[0]:
            raise RuntimeError("Refusing to unapply registrations.0009: cancellation data exists (TD-42).")


class Migration(migrations.Migration):

    dependencies = [
        ("registrations", "0004_confirmation"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="registration",
            name="cancelled_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddField(
            model_name="registration",
            name="cancelled_by",
            field=models.ForeignKey(
                db_index=False,
                null=True,
                on_delete=models.deletion.PROTECT,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(
            model_name="registration",
            name="cancellation_reason",
            field=models.TextField(null=True),
        ),
        migrations.AddField(
            model_name="registration",
            name="qr_invalidated_at",
            field=models.DateTimeField(null=True),
        ),
        migrations.AddIndex(
            model_name="orderlineitem",
            index=models.Index(fields=["event", "order"], name="registrations_lineitem_ev_idx"),
        ),
        migrations.AddIndex(
            model_name="registration",
            index=models.Index(
                condition=models.Q(("state", "CANCELLED")),
                fields=["event", "cancelled_at"],
                name="registrations_reg_cancel_idx",
            ),
        ),
        migrations.RunSQL(sql=ADD_CHECKS, reverse_sql=DROP_CHECKS),
        migrations.RunSQL(sql=GUARD_WITH_CANCELLATION, reverse_sql=GUARD_4_6B1),
        # Last, so it runs first in reverse (TD-42).
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_while_cancelled),
    ]
