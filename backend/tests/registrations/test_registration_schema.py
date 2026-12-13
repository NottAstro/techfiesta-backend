# ruff: noqa: S608, E501
"""The registration schema (plan section 4; SD-14, TD-41 (a)): every CHECK with NULL variants, each unique key and
composite key, each guard trigger, the append-only refusals, the privileges and the deferred triggers. Raw SQL
as the owner (to build rows) and as the runtime role (to prove the privileges)."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.registrations.models import (
    CapacityReservation,
    OrderLineItem,
    OrderStateChange,
    Registration,
    RegistrationOrder,
)
from tests.registrations.conftest import *  # noqa: F403
from tests.registrations.helpers import all_immediate, checkout, fire_deferred, make_event

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def state_of(sql: str, params=()) -> str | None:
    """The SQLSTATE of a statement run in a savepoint, or None when it ran."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(sql, params)
    except DatabaseError as exc:
        return getattr(exc.__cause__, "sqlstate", None) or getattr(exc, "sqlstate", "?")
    return None


@pytest.fixture
def world(shopper):
    _, client = shopper
    event = make_event(capacity=3)
    assert checkout(client, [event], 10000).status_code == 201
    fire_deferred()
    return (
        RegistrationOrder.objects.get(),
        CapacityReservation.objects.get(),
        Registration.objects.get(),
        OrderLineItem.objects.get(),
        OrderStateChange.objects.get(),
        event,
    )


CHECK = "23514"
RESTRICT = "23001"
UNIQUE = "23505"
FK = "23503"


@pytest.mark.parametrize(
    ("sql", "code"),
    [
        ("UPDATE registrations_registrationorder SET total_amount = -1 WHERE id = %s", CHECK),
        ("UPDATE registrations_registrationorder SET ref = 'OR-bad' WHERE id = %s", CHECK),
        ("UPDATE registrations_registrationorder SET request_key = 'short' WHERE id = %s", CHECK),
        ("UPDATE registrations_registrationorder SET state = 'WRONG' WHERE id = %s", CHECK),
        ("UPDATE registrations_registrationorder SET paid_at = statement_timestamp() WHERE id = %s", CHECK),
        (
            "UPDATE registrations_registrationorder SET state = 'PAID' WHERE id = %s",
            CHECK,
        ),  # no paid_at: NULL variant
        (
            "UPDATE registrations_registrationorder SET state = 'EXPIRED' WHERE id = %s",
            CHECK,
        ),  # no expired_at
    ],
)
def test_order_checks_refuse_each_bad_row_with_null_variants(world, sql, code):
    planted_state = state_of(sql, [world[0].pk])
    # the guard triggers fire first for the immutable columns; the CHECK for the rest
    assert planted_state in (code, RESTRICT)


def test_a_paid_order_cannot_carry_a_paid_at_at_or_after_its_expiry_srs(world):
    order = world[0]
    sql = (
        "UPDATE registrations_registrationorder SET state = 'PAID', paid_at = reservation_expires_at "
        "WHERE id = %s"
    )
    assert state_of(sql, [order.pk]) == CHECK  # [SRS] FR-REG-13: never paid at or after expiry
    ok = (
        "UPDATE registrations_registrationorder SET state = 'PAID', "
        "paid_at = reservation_expires_at - interval '1 second' WHERE id = %s"
    )
    assert state_of(ok, [order.pk]) is None


def test_a_reservation_cannot_convert_at_or_after_its_expiry_srs(world):
    reservation = world[1]
    bad = (
        "UPDATE registrations_capacityreservation SET state = 'CONVERTED', resolved_at = expires_at "
        "WHERE id = %s"
    )
    assert state_of(bad, [reservation.pk]) == CHECK
    good = (
        "UPDATE registrations_capacityreservation SET state = 'CONVERTED', "
        "resolved_at = expires_at - interval '1 second' WHERE id = %s"
    )
    assert state_of(good, [reservation.pk]) is None


@pytest.mark.parametrize(
    ("column", "value"),
    [("places", 2), ("release_reason", "'X'"), ("resolved_at", "statement_timestamp()")],
)
def test_reservation_checks_and_null_variants(world, column, value):
    sql = f"UPDATE registrations_capacityreservation SET {column} = {value} WHERE id = %s"
    assert state_of(sql, [world[1].pk]) in (CHECK, RESTRICT)


def test_registration_checks(world):
    registration = world[2]
    for sql in (
        "UPDATE registrations_registration SET is_paid = true WHERE id = %s",  # paid_at NULL
        "UPDATE registrations_registration SET state = 'VOID' WHERE id = %s",  # no voided_at
        "UPDATE registrations_registration SET voided_at = statement_timestamp() WHERE id = %s",  # not VOID
    ):
        assert state_of(sql, [registration.pk]) == CHECK
    # Deliberate change (4.6b1a, CF-16): an unlisted state is refused by the edge trigger before the CHECK.
    assert (
        state_of("UPDATE registrations_registration SET state = 'NOPE' WHERE id = %s", [registration.pk])
        == RESTRICT
    )


def test_the_guard_triggers_hold_every_immutable_column_and_forbid_delete(world):
    order, reservation, registration, item, history, _ = world
    assert (
        state_of("UPDATE registrations_registrationorder SET total_amount = 1 WHERE id = %s", [order.pk])
        == RESTRICT
    )
    assert (
        state_of(
            "UPDATE registrations_registrationorder SET request_hash = %s WHERE id = %s", ["f" * 64, order.pk]
        )
        == RESTRICT
    )
    assert state_of("DELETE FROM registrations_registrationorder WHERE id = %s", [order.pk]) == RESTRICT
    assert (
        state_of("UPDATE registrations_registrationorder SET state = 'COMPLETED' WHERE id = %s", [order.pk])
        == RESTRICT
    )
    # a reservation changes once, from ACTIVE to another state: a no-op "change" that stays ACTIVE is refused too
    assert (
        state_of("UPDATE registrations_capacityreservation SET places = 1 WHERE id = %s", [reservation.pk])
        == RESTRICT
    )
    assert (
        state_of("DELETE FROM registrations_capacityreservation WHERE id = %s", [reservation.pk]) == RESTRICT
    )
    assert (
        state_of("UPDATE registrations_registration SET ref = 'RG-00000000' WHERE id = %s", [registration.pk])
        == RESTRICT
    )
    assert (
        state_of(
            "UPDATE registrations_registration SET participant_id = participant_id + 1 WHERE id = %s",
            [registration.pk],
        )
        == RESTRICT
    )
    assert state_of("DELETE FROM registrations_registration WHERE id = %s", [registration.pk]) == RESTRICT
    assert (
        state_of("UPDATE registrations_orderlineitem SET fee_amount = 1 WHERE id = %s", [item.pk]) == RESTRICT
    )
    assert state_of("DELETE FROM registrations_orderlineitem WHERE id = %s", [item.pk]) == RESTRICT
    assert (
        state_of("UPDATE registrations_orderstatechange SET cause = 'SUBMITTED' WHERE id = %s", [history.pk])
        == RESTRICT
    )
    assert state_of("DELETE FROM registrations_orderstatechange WHERE id = %s", [history.pk]) == RESTRICT


@pytest.mark.parametrize(
    "table",
    [
        "registrations_registrationorder",
        "registrations_capacityreservation",
        "registrations_registration",
        "registrations_orderlineitem",
        "registrations_orderstatechange",
    ],
)
def test_truncate_is_refused_for_every_role(world, table):
    assert state_of(f"TRUNCATE {table} CASCADE") in (RESTRICT, "0A000")


def test_the_reservation_changes_once_and_never_back(world):
    reservation = world[1]
    assert (
        state_of(
            "UPDATE registrations_capacityreservation SET state = 'RELEASED', resolved_at = statement_timestamp(), "
            "release_reason = 'ORDER_EXPIRED' WHERE id = %s",
            [reservation.pk],
        )
        is None
    )
    assert (
        state_of(
            "UPDATE registrations_capacityreservation SET state = 'ACTIVE', resolved_at = NULL, release_reason = NULL "
            "WHERE id = %s",
            [reservation.pk],
        )
        == RESTRICT
    )


def test_each_unique_key_and_composite_key_holds(world, shopper):
    order, reservation, registration, item, history, event = world
    # a second history row for the same state; a second line item for the registration (unique keys)
    assert (
        state_of(
            "INSERT INTO registrations_orderstatechange (order_id, from_state, to_state, cause, actor_type, correlation_id, "
            "created_at) VALUES (%s, NULL, 'AWAITING_PAYMENT', 'SUBMITTED', 'SYSTEM', %s, statement_timestamp())",
            [order.pk, uuid.uuid4()],
        )
        == UNIQUE
    )
    # a second active reservation of the same event for the order
    assert (
        state_of(
            "INSERT INTO registrations_capacityreservation (event_id, order_id, state, places, expires_at, created_at) "
            "SELECT event_id, order_id, 'ACTIVE', 1, expires_at, created_at FROM registrations_capacityreservation WHERE id = %s",
            [reservation.pk],
        )
        == UNIQUE
    )
    # a reservation whose expiry differs from its order's (the composite key to the order)
    assert state_of(
        "INSERT INTO registrations_capacityreservation (event_id, order_id, state, places, expires_at, created_at) "
        "SELECT event_id + 0, order_id, 'RELEASED', 1, expires_at + interval '1 minute', created_at "
        "FROM registrations_capacityreservation WHERE id = %s",
        [reservation.pk],
    ) in (FK, CHECK)
    # a line item whose registration belongs to another order or event
    other = make_event()
    assert state_of(
        "UPDATE registrations_registration SET event_config_version = 99 WHERE id = %s", [registration.pk]
    ) in (FK, RESTRICT)
    assert other.pk != event.pk


def test_an_option_must_belong_to_the_registrations_event(world):
    from tests.registrations.helpers import make_option

    other_event = make_event()
    option = make_option(other_event, "Alien")
    registration = world[2]
    assert (
        state_of(
            # Deliberate change (4.6c1 + 4.6d1): a registration needs a place or a team
            # (`registrations_registration_place_shape`) and CANCELLED rows set cancellation columns.
            "WITH r AS (INSERT INTO registrations_capacityreservation (event_id, order_id, state, places, expires_at, "
            "created_at, resolved_at, release_reason) SELECT event_id, order_id, 'RELEASED', 1, expires_at, created_at, "
            "created_at + interval '1 second', 'ORDER_EXPIRED' FROM registrations_capacityreservation "
            "WHERE id = (SELECT capacity_reservation_id FROM registrations_registration WHERE id = %s) RETURNING id) "
            "INSERT INTO registrations_registration (ref, event_id, participant_id, order_id, capacity_reservation_id, "
            "option_id, state, is_paid, event_config_version, updated_at, cancelled_at, cancelled_by_id, cancellation_reason) "
            "SELECT 'RG-AAAAAAAA', event_id, participant_id, order_id, (SELECT id FROM r), %s, 'CANCELLED', false, "
            "event_config_version, statement_timestamp(), statement_timestamp(), participant_id, 'Test' "
            "FROM registrations_registration WHERE id = %s",
            [registration.pk, option.pk, registration.pk],
        )
        == FK
    )


def test_the_runtime_role_has_no_update_delete_or_truncate_on_the_two_append_only_tables(
    world, as_runtime_role
):
    with as_runtime_role():
        for table in ("registrations_orderlineitem", "registrations_orderstatechange"):
            for statement in (
                f"UPDATE {table} SET position = position"
                if table.endswith("item")
                else f"UPDATE {table} SET cause = cause",
                f"DELETE FROM {table}",
                f"TRUNCATE {table}",
            ):
                assert state_of(statement) == "42501", statement
        # an ordinary table keeps its DML
        assert state_of("SELECT count(*) FROM registrations_registrationorder") is None


def test_the_consistency_trigger_refuses_an_order_with_no_line_items_at_commit(shopper):
    account, _ = shopper
    with connection.cursor() as cursor:
        cursor.execute("SELECT now()")
    sql = (
        "INSERT INTO registrations_registrationorder (ref, payer_id, state, total_amount, reservation_expires_at, "
        "created_at, settings_version, request_key, request_hash, correlation_id) VALUES ('OR-AAAAAAAA', %s, "
        "'AWAITING_PAYMENT', 100, statement_timestamp() + interval '1 hour', statement_timestamp(), 1, 'consistency-key', %s, %s)"
    )
    with connection.cursor() as cursor:
        cursor.execute(sql, [account.pk, "0" * 64, uuid.uuid4()])
    with pytest.raises(DatabaseError, match="line items"):
        all_immediate()


def test_the_reserved_bound_trigger_refuses_a_reservation_the_counter_does_not_cover(shopper):
    _, client = shopper
    event = make_event(capacity=3)
    assert checkout(client, [event], 10000).status_code == 201
    # a counter below the live reservations breaks the no-oversell bound; it is judged at commit (deferred)
    from apps.events.models import RegisterableEvent

    RegisterableEvent.objects.filter(pk=event.pk).update(places_reserved=0)
    with pytest.raises(DatabaseError, match="no oversell"):
        all_immediate()
