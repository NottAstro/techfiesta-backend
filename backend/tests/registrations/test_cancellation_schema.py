# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""`registrations.0009_cancellation` (slice 4.6d1 CP-2; plan 4.6d section 4): the cancellation columns, the CHECKs
with their NULL variants, the void vocabulary, the history cause, the reservation release reason, the indexes
and the guard. THE EXACT SET OF ALLOWED STATE EDGES IS PINNED HERE (H-e): whoever merges 4.6c1's and 4.6e's
edges into the guard function changes `EXPECTED_EDGES` on purpose, in this one place."""

from __future__ import annotations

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

# Every state edge `registrations_registration_guard` allows on the integrated chain (4.6e -> 4.6c1 -> 4.6d1):
# 4.6b1's two rows, 4.6e's CONFIRMED -> CHECKED_IN (`0006_checked_in`), 4.6c1's CONFIRMED -> PENDING_TEAM_CONFIRMATION
# and CONFIRMED -> VOID (`0007_teams`), and 4.6d1's CANCELLED edges (`0009_cancellation`). CANCELLED and VOID have
# no edge out.
EXPECTED_EDGES = {
    "PENDING_PAYMENT": {"PENDING_TEAM_CONFIRMATION", "CONFIRMED", "VOID", "CANCELLED"},
    "PENDING_TEAM_CONFIRMATION": {"CONFIRMED", "VOID", "CANCELLED"},
    "CONFIRMED": {"CHECKED_IN", "PENDING_TEAM_CONFIRMATION", "VOID", "CANCELLED"},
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
    found = {k: set(v) for k, v in _migration().parse_edges(source).items()}  # the `=` and `IN` forms
    assert found == EXPECTED_EDGES


# --- The guard is edited, never overwritten (review H1) ------------------------------------------------------------

BODY_4_6E = """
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
        RAISE EXCEPTION 'identity' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.state IS DISTINCT FROM OLD.state AND NOT (
           (OLD.state = 'PENDING_PAYMENT' AND NEW.state IN ('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'VOID'))
        OR (OLD.state = 'PENDING_TEAM_CONFIRMATION' AND NEW.state IN ('CONFIRMED', 'VOID'))
        OR (OLD.state = 'CONFIRMED' AND NEW.state = 'CHECKED_IN'))
    THEN
        RAISE EXCEPTION 'edge' USING ERRCODE = 'restrict_violation';
    END IF;
    IF (OLD.is_paid AND NOT NEW.is_paid) THEN
        RAISE EXCEPTION 'set once' USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
"""
# 4.6c1 on top of 4.6e (what the integrator's chain installs before this migration): `team_id` is frozen and the
# two ED-C19 edges join the clause.
BODY_4_6C1 = (
    BODY_4_6E.replace(
        "NEW.option_id, NEW.event_config_version, NEW.created_at)",
        "NEW.option_id, NEW.event_config_version, NEW.created_at, NEW.team_id)",
    )
    .replace(
        "OLD.option_id, OLD.event_config_version, OLD.created_at)",
        "OLD.option_id, OLD.event_config_version, OLD.created_at, OLD.team_id)",
    )
    .replace(
        "OR (OLD.state = 'CONFIRMED' AND NEW.state = 'CHECKED_IN'))",
        "OR (OLD.state = 'CONFIRMED' AND NEW.state IN ('CHECKED_IN', 'PENDING_TEAM_CONFIRMATION', 'VOID')))",
    )
)


def _migration():
    import importlib

    return importlib.import_module("apps.registrations.migrations.0009_cancellation")


def _edges_of(body: str) -> dict[str, set[str]]:
    module = _migration()
    start, end = module._edge_clause_bounds(body)
    return {k: set(v) for k, v in module.parse_edges(body[start:end]).items()}


@pytest.mark.parametrize("body", [BODY_4_6E, BODY_4_6C1], ids=["on-4.6e", "on-4.6c1-and-4.6e"])
def test_the_edit_adds_the_cancelled_edges_and_the_rule_and_keeps_everything_else(body):
    module = _migration()
    assert module.predecessor_problem(body) is None
    edited = module.add_cancellation(body)
    before = _edges_of(body)
    after = _edges_of(edited)
    assert after == {**{k: v | {"CANCELLED"} for k, v in before.items()}, "CHECKED_IN": {"CANCELLED"}}
    assert module.parse_identity(edited) == module.parse_identity(body)  # the identity row is carried over
    assert "OLD.cancelled_at IS NOT NULL" in edited and edited.count("RETURN NEW;") == 1
    assert edited.rindex("OLD.cancelled_at") < edited.rindex("RETURN NEW;")
    for kept in ("'identity'", "'set once'", "TG_OP = 'DELETE'"):
        assert kept in edited
    assert module.add_cancellation(edited) == edited  # idempotent: edges not repeated, the rule not doubled


def test_team_id_stays_in_the_frozen_identity_row_on_both_sides():
    module = _migration()
    edited = module.add_cancellation(BODY_4_6C1)
    assert module.parse_identity(edited)[-1] == "team_id"
    assert "NEW.team_id" in edited and "OLD.team_id" in edited
    assert edited.count("team_id") == 2


def test_every_edge_of_4_6e_and_4_6c1_survives_the_edit():
    module = _migration()
    edges = _edges_of(module.add_cancellation(BODY_4_6C1))
    assert {"CHECKED_IN", "PENDING_TEAM_CONFIRMATION", "VOID", "CANCELLED"} <= edges["CONFIRMED"]


@pytest.mark.parametrize(
    "body, fragment",
    [
        (BODY_4_6E.replace("'CONFIRMED', 'VOID'))", "'CONFIRMED', 'VOID', 'SOMETHING'))"), "edge"),
        (
            BODY_4_6E.replace("NEW.created_at)\n       IS", "NEW.created_at, NEW.mystery_id)\n       IS"),
            "identity",
        ),
        (BODY_4_6E.replace("RETURN NEW;", "RETURN NEW; -- cancelled_at"), "cancellation"),
        (
            BODY_4_6E.replace("NEW.state = 'CHECKED_IN')", "NEW.state = 'CHECKED_IN' AND NEW.is_paid)"),
            "cannot reproduce",
        ),
        (
            BODY_4_6E.replace("IF NEW.state IS DISTINCT FROM OLD.state AND NOT (", "IF 1 = 1 AND NOT ("),
            "not found",
        ),
    ],
    ids=["unknown-edge", "unknown-identity-column", "already-edited", "conditional-edge", "no-edge-clause"],
)
def test_a_guard_the_migration_does_not_know_is_refused_not_overwritten(body, fragment):
    problem = _migration().predecessor_problem(body)
    assert problem is not None and fragment in problem


def test_the_installed_guard_is_an_edited_predecessor_and_the_comment_keeps_the_exact_predecessor_text():
    import json

    module = _migration()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT prosrc, obj_description(oid, 'pg_proc') FROM pg_proc WHERE proname = %s",
            [module.FUNCTION],
        )
        installed, comment = cursor.fetchone()
    stored = json.loads(comment)
    assert " ".join(stored["successor"].split()) == " ".join(installed.split())
    assert module.add_cancellation(stored["predecessor"]).split() == stored["successor"].split()
    assert module.predecessor_problem(stored["predecessor"]) is None
    assert "cancelled_at" not in stored["predecessor"]


def test_the_vocabularies_are_data_that_carry_the_predecessors_values():
    module = _migration()
    assert "MEMBER_REMOVED" in module.VOID_UNIVERSE and "EVENT_ENDED" in module.MY_VOID
    sql = module.void_shape_sql(
        ["ORDER_EXPIRED", "ORDER_FAILED", "ROSTER_LOCK", "MEMBER_REMOVED", "EVENT_ENDED"]
    )
    assert "'MEMBER_REMOVED', 'EVENT_ENDED'" in sql
    assert "'EVENT_CANCELLED'" in module.history_sql(["SUBMITTED", "EVENT_CANCELLED"])
    assert "'EVENT_CANCELLED'" in module.reservation_sql(["ORDER_EXPIRED", "EVENT_CANCELLED"])


def test_a_column_team_id_when_present_is_frozen_by_the_installed_guard():
    """On the integrated chain (4.6c1 applied) the installed identity row names `team_id`; on this branch the
    column does not exist yet and the identity row is 4.6b1's nine columns."""
    module = _migration()
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT count(*) FROM information_schema.columns WHERE table_name = 'registrations_registration' "
            "AND column_name = 'team_id'"
        )
        has_team = cursor.fetchone()[0] == 1
        cursor.execute("SELECT prosrc FROM pg_proc WHERE proname = %s", [module.FUNCTION])
        columns = module.parse_identity(cursor.fetchone()[0])
    assert ("team_id" in columns) == has_team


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
        "MEMBER_REMOVED",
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


def test_the_reverse_refuses_when_the_stored_predecessor_is_not_a_sound_text():
    """Review F6a: before restoring, the stored predecessor is checked like any predecessor."""
    import json

    from django.db import connection as conn

    module = _migration()

    class Editor:
        connection = conn

    with conn.cursor() as cursor:
        cursor.execute(
            "SELECT obj_description(oid, 'pg_proc') FROM pg_proc WHERE proname = %s", [module.FUNCTION]
        )
        stored = json.loads(cursor.fetchone()[0])
    module.refuse_unless_successor(None, Editor)  # the sound state: allowed
    stored["predecessor"] = stored["predecessor"].replace("'CONFIRMED', 'VOID'", "'CONFIRMED', 'VOID', 'ODD'")
    with conn.cursor() as cursor:
        cursor.execute(
            f"COMMENT ON FUNCTION {module.FUNCTION}() IS %s" % "'"
            + json.dumps(stored).replace("'", "''")
            + "'"
        )
    with pytest.raises(RuntimeError, match="stored predecessor is bad"):
        module.refuse_unless_successor(None, Editor)
