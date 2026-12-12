# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""`registrations.0009_cancellation` (slice 4.6d1 CP-2; plan 4.6d section 4): the cancellation columns, the CHECKs
with their NULL variants, the void vocabulary, the history cause, the reservation release reason, the indexes
and the guard. THE EXACT SET OF ALLOWED STATE EDGES IS PINNED HERE (H-e): whoever merges 4.6c1's and 4.6e's
edges into the guard function changes `EXPECTED_EDGES` on purpose, in this one place."""

from __future__ import annotations

import re
import uuid

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction

from apps.registrations.models import CapacityReservation, OrderStateChange
from tests.registrations.helpers import make_event, make_participant, set_confirmed

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]

CHECK_VIOLATION = "23514"
RESTRICT_VIOLATION = "23001"

# Every state edge `registrations_registration_guard` allows. 4.6b1: the first two rows. 4.6d1: the CANCELLED
# edges. CANCELLED and VOID have no edge out; PENDING_PAYMENT has no edge to CHECKED_IN.
EXPECTED_EDGES = {
    "PENDING_PAYMENT": {"PENDING_TEAM_CONFIRMATION", "CONFIRMED", "VOID", "CANCELLED"},
    "PENDING_TEAM_CONFIRMATION": {"CONFIRMED", "VOID", "CANCELLED"},
    "CONFIRMED": {"CANCELLED"},
    "CHECKED_IN": {"CANCELLED"},
}


def _try(statement: str, params=()) -> tuple[str | None, str | None]:
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        cause = exc.__cause__
        return getattr(cause, "sqlstate", None), getattr(
            getattr(cause, "diag", None), "constraint_name", None
        )
    return None, None


def _row():
    return set_confirmed(make_participant(), make_event(fee=10000))


def _update(row, assignments: str, params=()):
    return _try(f"UPDATE registrations_registration SET {assignments} WHERE id = %s", [*params, row.pk])


def _admin_id() -> int:
    from apps.accounts.models import Role
    from tests.festival.fest_helpers import make_account

    return make_account(Role.ADMIN).pk


def _guard_source() -> str:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_get_functiondef('registrations_registration_guard'::regproc)")
        return cursor.fetchone()[0]


def test_the_guard_allows_exactly_the_pinned_edges():
    source = _guard_source()
    found = {
        old: set(re.findall(r"'([A-Z_]+)'", news))
        for old, news in re.findall(r"OLD\.state = '([A-Z_]+)' AND NEW\.state IN \(([^)]*)\)", source)
    }
    assert found == EXPECTED_EDGES


def test_the_migrations_guard_text_is_built_from_one_edge_table():
    import importlib

    module = importlib.import_module("apps.registrations.migrations.0009_cancellation")
    assert {k: set(v) for k, v in module.ALLOWED_EDGES.items()} == EXPECTED_EDGES
    assert "CREATE OR REPLACE FUNCTION" in module.GUARD_WITH_CANCELLATION  # one constant, the whole text
    assert "OLD.state = 'CANCELLED'" not in module.GUARD_WITH_CANCELLATION  # terminal: no edge out
    assert "OLD.state = 'VOID'" not in module.GUARD_WITH_CANCELLATION


def test_a_cancelled_row_has_no_way_out():
    row = _row()
    admin = _admin_id()
    sets = (
        "state = 'CANCELLED', cancelled_at = now(), cancelled_by_id = %s, cancellation_reason = 'Reason', "
        "qr_invalidated_at = now(), updated_at = now()"
    )
    assert _update(row, sets, [admin]) == (None, None)
    for target in ("CONFIRMED", "CHECKED_IN", "PENDING_PAYMENT", "PENDING_TEAM_CONFIRMATION", "VOID"):
        sqlstate, _ = _update(row, "state = %s", [target])
        assert sqlstate in (RESTRICT_VIOLATION, CHECK_VIOLATION), target
    assert _update(row, "state = 'CANCELLED'") == (None, None)  # a no-op write is not an edge


def test_the_cancellation_columns_are_set_once_and_never_change():
    row = _row()
    admin = _admin_id()
    other = _admin_id()
    _update(
        row,
        "state = 'CANCELLED', cancelled_at = now(), cancelled_by_id = %s, cancellation_reason = 'One', qr_invalidated_at = now()",
        [admin],
    )
    for assignments, params in (
        ("cancellation_reason = 'Two'", []),
        ("cancelled_by_id = %s", [other]),
        ("cancelled_at = cancelled_at + interval '1 minute'", []),
        ("qr_invalidated_at = qr_invalidated_at + interval '1 minute'", []),
    ):
        assert _update(row, assignments, params)[0] in (RESTRICT_VIOLATION, CHECK_VIOLATION), assignments


@pytest.mark.parametrize(
    "assignments",
    [
        "state = 'CANCELLED'",  # no columns at all
        "state = 'CANCELLED', cancelled_at = now(), cancelled_by_id = {admin}",  # no reason
        "state = 'CANCELLED', cancelled_at = now(), cancellation_reason = 'R'",  # no admin
        "state = 'CANCELLED', cancelled_by_id = {admin}, cancellation_reason = 'R'",  # no instant
        "state = 'CANCELLED', cancelled_at = now(), cancelled_by_id = {admin}, cancellation_reason = ''",
        "cancelled_at = now()",  # the columns on a row that is not CANCELLED
        "cancellation_reason = 'R'",
        "cancelled_by_id = {admin}",
    ],
)
def test_cancel_shape_needs_all_three_exactly_when_the_row_is_cancelled(assignments):
    row = _row()
    sqlstate, name = _update(row, assignments.format(admin=_admin_id()))
    assert (sqlstate, name) == (CHECK_VIOLATION, "registrations_registration_cancel_shape")


def test_a_501_character_reason_is_refused_and_500_is_accepted():
    admin = _admin_id()
    sets = "state = 'CANCELLED', cancelled_at = now(), cancelled_by_id = %s, cancellation_reason = %s"
    assert _update(_row(), sets, [admin, "x" * 501]) == (
        CHECK_VIOLATION,
        "registrations_registration_cancel_shape",
    )
    assert _update(_row(), sets, [admin, "x" * 500]) == (None, None)


def test_qr_invalidation_needs_a_token():
    from tests.registrations.cancel_world import unpaid

    _, _, ref = unpaid(make_event(fee=10000))
    from apps.registrations.models import Registration

    row = Registration.objects.get(order__ref=ref)  # PENDING_PAYMENT: no token
    assert _update(row, "qr_invalidated_at = now()") == (
        CHECK_VIOLATION,
        "registrations_registration_qr_dead_shape",
    )
    confirmed = _row()
    assert _update(confirmed, "qr_invalidated_at = now()") == (
        None,
        None,
    )  # a token exists: allowed on its own


def test_the_void_vocabulary_gains_event_ended_and_nothing_else():
    from apps.registrations.models import Registration
    from tests.registrations.cancel_world import unpaid

    results = {}
    for reason in ("EVENT_ENDED", "ROSTER_LOCK", "ORDER_EXPIRED", "ORDER_FAILED", "BOGUS", "MEMBER_REMOVED"):
        _, _, ref = unpaid(make_event(fee=10000))
        row = Registration.objects.get(order__ref=ref)
        results[reason] = _update(row, "state = 'VOID', voided_at = now(), void_reason = %s", [reason])
    assert {r for r, v in results.items() if v == (None, None)} == {
        "EVENT_ENDED",
        "ROSTER_LOCK",
        "ORDER_EXPIRED",
        "ORDER_FAILED",
    }
    assert results["BOGUS"] == (CHECK_VIOLATION, "registrations_registration_void_shape")


def test_the_history_gains_the_cause_event_cancelled_only_for_a_failed_order():
    from apps.registrations.models import RegistrationOrder
    from tests.registrations.cancel_world import unpaid

    _, _, ref = unpaid(make_event(fee=10000))
    order = RegistrationOrder.objects.get(ref=ref)
    OrderStateChange.objects.create(
        order=order,
        from_state="AWAITING_PAYMENT",
        to_state="FAILED",
        cause="EVENT_CANCELLED",
        actor_type="STAFF",
        correlation_id=uuid.uuid4(),
    )
    _, _, other_ref = unpaid(make_event(fee=10000))
    other = RegistrationOrder.objects.get(ref=other_ref)
    with pytest.raises(IntegrityError) as refused, transaction.atomic():
        OrderStateChange.objects.create(
            order=other,
            from_state="AWAITING_PAYMENT",
            to_state="PAID",
            cause="EVENT_CANCELLED",
            actor_type="STAFF",
            correlation_id=uuid.uuid4(),
        )
    assert "registrations_history_cause_fits" in str(refused.value)


def test_a_reservation_can_be_released_with_the_reason_event_cancelled():
    from tests.registrations.cancel_world import unpaid

    sql = "UPDATE registrations_capacityreservation SET state = 'RELEASED', resolved_at = now(), release_reason = %s WHERE id = %s"
    _, _, ref = unpaid(make_event(fee=10000))
    reservation = CapacityReservation.objects.get(order__ref=ref)
    assert _try(sql, ["EVENT_CANCELLED", reservation.pk]) == (None, None)
    _, _, ref2 = unpaid(make_event(fee=10000))
    other = CapacityReservation.objects.get(order__ref=ref2)
    assert _try(sql, ["BOGUS", other.pk]) == (CHECK_VIOLATION, "registrations_reservation_shape")


def test_the_indexes_exist_with_their_predicates():
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE indexname IN "
            "('registrations_reg_cancel_idx', 'registrations_lineitem_ev_idx')"
        )
        found = dict(cursor.fetchall())
    assert (
        "WHERE" in found["registrations_reg_cancel_idx"]
        and "CANCELLED" in found["registrations_reg_cancel_idx"]
    )
    assert "(event_id, order_id)" in found["registrations_lineitem_ev_idx"]
