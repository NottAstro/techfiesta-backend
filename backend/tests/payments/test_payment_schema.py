# ruff: noqa: E501, S608  (long fixed SQL text and statements)
"""The payment tables as the database enforces them (4.5 plan section 4; FR-PAY-3, 3e, 8, 9, FR-DATA-3a,
FR-DATA-4; TD-41 (a)): every CHECK, unique index, composite key and guard trigger is exercised with a refused
row, and the CHECK text in `payments.0001` equals what `types.py` generates."""

from __future__ import annotations

import importlib
import uuid

import pytest
from django.db import connection

from apps.core.db import privileges
from apps.payments import types
from tests.ledger.helpers import all_immediate, sqlstate
from tests.payments.helpers import payer as make_payer
from tests.payments.schema_helpers import insert_history, insert_payment, insert_receipt, plant_success

pytestmark = pytest.mark.django_db
CHECK_VIOLATION, UNIQUE_VIOLATION, FK_VIOLATION, RESTRICT = "23514", "23505", "23503", "23001"
# the three tables reference one another, so a TRUNCATE must name them all to reach the refusing trigger
# Deliberate change (4.6a1 Phase 2): `registrations_orderpayment` references `payments_payment` too, so it is named as well; so is 4.13a's `accommodation_applicationpayment`; so is 4.11a's `topups_topuppayment`.
TRUNCATE_ALL = (
    "TRUNCATE payments_payment, payments_webhookreceipt, payments_paymenthistory, registrations_orderpayment,"
    " accommodation_applicationpayment, topups_topuppayment,"
    # Deliberate change (4.9b, 4.9c): an assignment references the payment, and evidence the assignment.
    " challenges_challengeassignment, challenges_challengeevidence"
)
migration = importlib.import_module("apps.payments.migrations.0001_initial")


def check_name(statement: str, params=()) -> str | None:
    """The name of the constraint a refused statement violated, or the SQLSTATE if it is not a constraint."""
    from django.db import DatabaseError, transaction

    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        cause = exc.__cause__
        diag = getattr(cause, "diag", None)
        return getattr(diag, "constraint_name", None) or getattr(cause, "sqlstate", None)
    return None


@pytest.mark.srs("FR-PAY-3", "FR-PAY-9", "infrastructure", scope="infrastructure")
def test_the_migration_check_text_equals_what_the_types_module_generates():
    checks = dict(migration.PAYMENT_CHECKS)
    assert checks["pay_flow_target"] == types.flow_target_check_sql()
    assert dict(migration.HISTORY_CHECKS)["hist_edge"] == types.edge_check_sql()
    # every vocabulary in the migration is the types module's
    assert types.sql_list(types.State) in migration.STATES
    for member in (*types.Reason, *types.ReceiptOutcome, *types.EventKind, *types.Source):
        assert f"'{member}'" in "".join(
            sql
            for _, sql in (*migration.PAYMENT_CHECKS, *migration.RECEIPT_CHECKS, *migration.HISTORY_CHECKS)
        )


@pytest.mark.srs("FR-PAY-2", "FR-PAY-3")
@pytest.mark.srs("AT-PAY-06", "FR-PAY-2", "FR-PAY-3", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    ("flow", "target_type"),
    [
        ("TOPUP", "REGISTRATION_ORDER"),
        ("REGISTRATION", "TOPUP"),
        ("REGISTRATION", "REGISTRATION"),  # never an individual registration (FR-PAY-3e, FR-DATA-3a)
        ("ACCOMMODATION", "TOPUP"),
    ],
)
def test_a_payment_must_pair_its_flow_with_its_own_target_type(flow, target_type):
    owner = make_payer()
    assert check_name_of_insert(owner, flow=flow, target_type=target_type) == "pay_flow_target"


def check_name_of_insert(owner, **overrides) -> str | None:
    from django.db import DatabaseError, transaction

    try:
        with transaction.atomic():
            insert_payment(owner.pk, **overrides)
    except DatabaseError as exc:
        cause = exc.__cause__
        return getattr(getattr(cause, "diag", None), "constraint_name", None) or getattr(
            cause, "sqlstate", None
        )
    return None


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"amount": 0}, "pay_amount"),
        ({"amount": 1_000_000_001}, "pay_amount"),
        ({"currency": "USD"}, "pay_amount"),
        ({"target_id": 0}, "pay_amount"),
        ({"ref": "py-00000000"}, "pay_ref_format"),
        ({"ref": "PY-ILOU0000"}, "pay_ref_format"),
        ({"provider": "Fake1"}, "pay_gateway_format"),
        ({"gateway_order_id": "has space"}, "pay_gateway_format"),
        ({"deadline_source": "OTHER"}, "pay_deadline_source"),
        ({"state": "UNKNOWN"}, "pay_state_shape"),  # an unknown state matches no branch
        ({"state": "PENDING"}, "pay_state_shape"),  # PENDING needs a gateway order
        ({"gateway_payment_id": "pay_x"}, "pay_state_shape"),  # INITIATED has no gateway payment id
        ({"terminal_reason": "TIMEOUT"}, "pay_reason_by_state"),
        ({"applied_outcome": "APPLIED"}, "pay_state_shape"),
        ({"applied_reason": "SOMETHING"}, "pay_applied_shape"),
        ({"gateway_signature": "bad\x01char"}, "pay_gateway_format"),
    ],
)
def test_every_payment_check_refuses_its_bad_row(overrides, constraint):
    """Mutation (expected, not yet run): dropping any one CHECK lets its row through."""
    owner = make_payer()
    name = check_name_of_insert(owner, **overrides)
    # an INITIATED-only insert guard may fire first for a non-INITIATED state; both are refusals
    assert name in (constraint, "23001"), name


@pytest.mark.parametrize(
    ("state", "reason", "constraint"),
    [
        ("FAILED", None, "pay_state_shape"),  # a terminal state needs its reason
        ("EXPIRED", "GATEWAY_FAILED", "pay_reason_by_state"),
        ("CANCELLED", "TIMEOUT", "pay_reason_by_state"),
        ("FAILED", "TIMEOUT", "pay_reason_by_state"),
    ],
)
def test_terminal_payments_need_a_reason_that_belongs_to_the_state(state, reason, constraint):
    owner = make_payer()
    pid = _payment_in(owner, types.State.PENDING)
    statement = "UPDATE payments_payment SET state = %s, terminal_reason = %s WHERE id = %s"
    assert check_name(statement, [state, reason, pid]) == constraint


@pytest.mark.srs("FR-PAY-3e", "infrastructure", scope="infrastructure")
def test_a_payment_has_exactly_one_target_and_one_open_and_one_success_per_target():
    owner = make_payer()
    first = insert_payment(owner.pk, target_id=77)
    assert check_name_of_insert(owner, target_id=77) == "pay_one_open"
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payments_payment SET state = 'EXPIRED', terminal_reason = 'TIMEOUT' WHERE id = %s",
            [first],
        )
    insert_payment(owner.pk, target_id=77)  # a new open payment once the first ended
    plant_success(owner.pk, target_id=78)
    second = insert_payment(owner.pk, target_id=78)  # open beside a SUCCESS is allowed by the index...
    assert second  # ...the core refuses it under the target lock (initiation), not the index


@pytest.mark.srs("FR-DATA-4", "infrastructure", scope="infrastructure")
def test_gateway_ids_are_unique_by_partial_index_and_the_predicates_are_in_the_catalogue():
    owner = make_payer()
    a = insert_payment(owner.pk)
    b = insert_payment(owner.pk)
    for pid, order in ((a, "order_1"), (b, "order_2")):
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE payments_payment SET state = 'PENDING', gateway_order_id = %s WHERE id = %s",
                [order, pid],
            )
    # an order id is set once (the guard trigger) and one order belongs to one payment (the partial unique index)
    assert sqlstate("UPDATE payments_payment SET gateway_order_id = 'order_1' WHERE id = %s", [b]) == RESTRICT
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexname, indexdef FROM pg_indexes WHERE tablename = 'payments_payment' "
            "AND indexname IN ('pay_gateway_payment_key', 'pay_gateway_order_key', 'pay_one_open', 'pay_one_success', 'pay_due_idx')"
        )
        defs = dict(cursor.fetchall())
    assert "WHERE (gateway_payment_id IS NOT NULL)" in defs["pay_gateway_payment_key"]
    assert "WHERE (gateway_order_id IS NOT NULL)" in defs["pay_gateway_order_key"]
    assert "UNIQUE" in defs["pay_gateway_payment_key"]
    assert "INITIATED" in defs["pay_one_open"] and "PENDING" in defs["pay_one_open"]
    assert "'SUCCESS'" in defs["pay_one_success"]
    assert "WHERE" in defs["pay_due_idx"]


@pytest.mark.srs("FR-DATA-4")
def test_a_second_claim_on_one_gateway_payment_id_is_a_unique_violation():
    owner = make_payer()
    plant_success(owner.pk, target_id=501, gateway_payment_id="pay_abc")
    other = insert_payment(owner.pk, target_id=502)
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payments_payment SET state = 'PENDING', gateway_order_id = 'order_zzz' WHERE id = %s",
            [other],
        )
    receipt = insert_receipt(
        other, outcome="APPLIED", gateway_order_id="order_zzz", gateway_payment_id="pay_abc2"
    )
    # the same gateway payment id as the planted SUCCESS ('pay_abc')
    update = (
        "UPDATE payments_payment SET state = 'SUCCESS', gateway_payment_id = 'pay_abc', "
        "decided_by_receipt_id = %s, applied_outcome = 'APPLIED' WHERE id = %s"
    )
    assert check_name(update, [receipt, other]) == "pay_gateway_payment_key"


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("ref", "PY-00000000"),
        ("flow", "REGISTRATION"),
        ("target_type", "REGISTRATION_ORDER"),
        ("target_id", 5),
        ("amount_paise", 1),
        ("provider", "other"),
        ("expires_at", "2000-01-01T00:00:00+00:00"),
        ("deadline_source", "TARGET"),
        ("created_at", "2000-01-01T00:00:00+00:00"),
    ],
)
def test_the_identity_columns_never_change(column, value):
    """Mutation (expected, not yet run): dropping the guard trigger lets any of these be edited."""
    owner = make_payer()
    pid = insert_payment(owner.pk)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {column} FROM payments_payment WHERE id = %s", [pid])
        same = cursor.fetchone()[0]
    if str(same) == str(value):
        pytest.skip("the value is unchanged")
    assert sqlstate(f"UPDATE payments_payment SET {column} = %s WHERE id = %s", [value, pid]) in (
        RESTRICT,
        CHECK_VIOLATION,
    )


@pytest.mark.srs("FR-PAY-8")
def test_every_drawn_edge_is_allowed_and_every_other_move_is_refused_by_the_trigger():
    owner = make_payer()
    edges = set(types.EDGES)
    states = list(types.State)
    for source in states:
        for target in states:
            if source is target:
                continue
            pid = _payment_in(owner, source)
            fields = {"state": str(target)}
            if target is types.State.PENDING:
                fields["gateway_order_id"] = "order_edge"
            if target in (types.State.FAILED, types.State.CANCELLED, types.State.EXPIRED):
                fields["terminal_reason"] = {
                    "FAILED": "GATEWAY_FAILED",
                    "CANCELLED": "TARGET_CLOSED",
                    "EXPIRED": "TIMEOUT",
                }[str(target)]
            if target is types.State.SUCCESS:
                continue  # the SUCCESS edge needs a receipt and is proven by plant_success()
            sets = ", ".join(f"{column} = %s" for column in fields)
            result = sqlstate(f"UPDATE payments_payment SET {sets} WHERE id = %s", [*fields.values(), pid])
            if (source, target) in edges:
                assert result is None, (source, target, result)
            else:
                assert result in (RESTRICT, CHECK_VIOLATION), (source, target, result)


def _payment_in(owner, state: types.State) -> int:
    """A payment brought to `state` along drawn edges (a different target each call)."""
    pid = insert_payment(owner.pk)
    if state is types.State.INITIATED:
        return pid
    if state is types.State.SUCCESS:
        return plant_success(owner.pk)
    with connection.cursor() as cursor:
        if state is types.State.PENDING:
            cursor.execute(
                "UPDATE payments_payment SET state = 'PENDING', gateway_order_id = %s WHERE id = %s",
                [f"order_{uuid.uuid4().hex[:12]}", pid],
            )
        else:
            reason = {"FAILED": "GATEWAY_FAILED", "CANCELLED": "TARGET_CLOSED", "EXPIRED": "TIMEOUT"}[
                str(state)
            ]
            if state is types.State.FAILED:
                cursor.execute(
                    "UPDATE payments_payment SET state = 'PENDING', gateway_order_id = %s WHERE id = %s",
                    [f"order_{uuid.uuid4().hex[:12]}", pid],
                )
            cursor.execute(
                "UPDATE payments_payment SET state = %s, terminal_reason = %s WHERE id = %s",
                [str(state), reason, pid],
            )
    return pid


@pytest.mark.srs("FR-PAY-8", "infrastructure", scope="infrastructure")
def test_nothing_changes_in_a_terminal_state_and_a_success_changes_one_thing_once():
    owner = make_payer()
    pid = plant_success(owner.pk)
    assert sqlstate("UPDATE payments_payment SET state_changed_at = now() WHERE id = %s", [pid]) == RESTRICT
    assert sqlstate("UPDATE payments_payment SET state = 'FAILED' WHERE id = %s", [pid]) in (
        RESTRICT,
        CHECK_VIOLATION,
    )
    # the one allowed change: the callback's NotApplied, once
    assert (
        sqlstate(
            "UPDATE payments_payment SET applied_outcome = 'NOT_APPLIED', applied_reason = 'TARGET_GONE' WHERE id = %s",
            [pid],
        )
        is None
    )
    assert (
        sqlstate(
            "UPDATE payments_payment SET applied_outcome = 'APPLIED', applied_reason = '' WHERE id = %s",
            [pid],
        )
        == RESTRICT
    )
    expired = _payment_in(owner, types.State.EXPIRED)
    assert (
        sqlstate("UPDATE payments_payment SET state_changed_at = now() WHERE id = %s", [expired]) == RESTRICT
    )


def test_a_payment_is_created_initiated_and_never_deleted_or_truncated():
    owner = make_payer()
    assert check_name_of_insert(owner, state="EXPIRED", terminal_reason="TIMEOUT") == RESTRICT
    pid = insert_payment(owner.pk)
    assert sqlstate("DELETE FROM payments_payment WHERE id = %s", [pid]) == RESTRICT
    all_immediate()  # TRUNCATE refuses while a deferred foreign-key check is pending
    assert sqlstate(TRUNCATE_ALL) == RESTRICT


@pytest.mark.srs("FR-PAY-8", "FR-PAY-9", "infrastructure", scope="infrastructure")
def test_the_history_is_an_append_only_chain_the_database_proves():
    owner = make_payer()
    pid = insert_payment(owner.pk)
    first = insert_history(pid, 1, None, "INITIATED")
    assert first
    # an illegal edge, a gap, a fork, a wrong predecessor state, a repeat of a state
    assert check_name_of_hist(pid, 2, "INITIATED", "SUCCESS") == "hist_edge"
    assert check_name_of_hist(pid, 3, "INITIATED", "PENDING", prev_seq=2) in (
        "hist_chain_shape",
        "hist_chain_fk",
    )
    assert (
        check_name_of_hist(pid, 2, "PENDING", "SUCCESS") == "hist_chain_fk"
    )  # predecessor ended in INITIATED
    insert_history(pid, 2, "INITIATED", "PENDING")
    assert check_name_of_hist(pid, 2, "INITIATED", "EXPIRED") == "hist_seq_key"
    assert check_name_of_hist(pid, 1, None, "INITIATED") == "hist_seq_key"
    assert check_name_of_hist(pid, 3, "PENDING", "PENDING") in ("hist_edge",)
    # append-only for every role, and by privilege for the runtime role
    assert sqlstate("UPDATE payments_paymenthistory SET reason = 'X' WHERE id = %s", [first]) == RESTRICT
    assert sqlstate("DELETE FROM payments_paymenthistory WHERE id = %s", [first]) == RESTRICT
    all_immediate()
    assert sqlstate(TRUNCATE_ALL) == RESTRICT


def check_name_of_hist(payment_id, seq, from_state, to_state, **overrides):
    from django.db import DatabaseError, transaction

    try:
        with transaction.atomic():
            insert_history(payment_id, seq, from_state, to_state, **overrides)
    except DatabaseError as exc:
        cause = exc.__cause__
        return getattr(getattr(cause, "diag", None), "constraint_name", None) or getattr(
            cause, "sqlstate", None
        )
    return None


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_a_receipt_decides_once_keeps_its_verified_fields_and_drops_its_body_only_when_unmatched_or_ignored():
    owner = make_payer()
    pid = insert_payment(owner.pk)
    rid = insert_receipt(pid)
    assert (
        sqlstate("UPDATE payments_webhookreceipt SET event_key = 'evt:other' WHERE id = %s", [rid])
        == RESTRICT
    )
    assert sqlstate("UPDATE payments_webhookreceipt SET amount_paise = 1 WHERE id = %s", [rid]) == RESTRICT
    assert (
        sqlstate(
            "UPDATE payments_webhookreceipt SET raw_body = '\\x7b7d'::bytea, outcome = 'DUPLICATE', processed_at = now() WHERE id = %s",
            [rid],
        )
        == RESTRICT
    )
    # a decided outcome that keeps a body, then never again
    assert (
        sqlstate(
            "UPDATE payments_webhookreceipt SET outcome = 'LATE_CAPTURE', processed_at = now() WHERE id = %s",
            [rid],
        )
        is None
    )
    assert (
        sqlstate("UPDATE payments_webhookreceipt SET outcome = 'DUPLICATE' WHERE id = %s", [rid]) == RESTRICT
    )
    assert sqlstate("DELETE FROM payments_webhookreceipt WHERE id = %s", [rid]) == RESTRICT
    all_immediate()
    assert sqlstate(TRUNCATE_ALL) == RESTRICT
    # a body may be dropped only with IGNORED or UNMATCHED
    second = insert_receipt(pid)
    assert (
        sqlstate(
            "UPDATE payments_webhookreceipt SET raw_body = NULL, outcome = 'LATE_CAPTURE', processed_at = now() WHERE id = %s",
            [second],
        )
        == CHECK_VIOLATION
    )
    assert (
        sqlstate(
            "UPDATE payments_webhookreceipt SET raw_body = NULL, outcome = 'IGNORED', processed_at = now() WHERE id = %s",
            [second],
        )
        is None
    )


@pytest.mark.parametrize(
    ("overrides", "constraint"),
    [
        ({"event_kind": "NOPE"}, "rcpt_vocab"),
        ({"outcome": "NOPE"}, "rcpt_vocab"),
        ({"event_key": "bad key"}, "rcpt_format"),
        ({"currency": "USD"}, "rcpt_format"),
        ({"amount_paise": 0}, "rcpt_format"),
        ({"body_sha256": "xyz"}, "rcpt_body"),
        ({"raw_body": b""}, "rcpt_body"),
        ({"raw_body": b"x" * 65_537, "body_bytes": 65_537}, "rcpt_body"),
        ({"raw_body": None}, "rcpt_body"),  # RECEIVED keeps its body
        ({"signature": None}, "rcpt_source_shape"),  # WEBHOOK is signed
        ({"source": "RECONCILIATION"}, "rcpt_source_shape"),  # RECONCILIATION is not
        ({"processed_at": "2099-01-01T00:00:00+00:00"}, "rcpt_outcome_shape"),
    ],
)
def test_every_receipt_check_refuses_its_bad_row(overrides, constraint):
    owner = make_payer()
    pid = insert_payment(owner.pk)
    from django.db import DatabaseError, transaction

    with pytest.raises(DatabaseError) as raised:
        with transaction.atomic():
            insert_receipt(pid, **overrides)
    assert raised.value.__cause__.diag.constraint_name == constraint


def test_unmatched_and_ignored_receipts_keep_no_body_and_the_event_key_is_unique():
    owner = make_payer()
    pid = insert_payment(owner.pk)
    insert_receipt(None, outcome="UNMATCHED", raw_body=None)
    insert_receipt(pid, outcome="IGNORED", raw_body=None)
    from django.db import DatabaseError, transaction

    with pytest.raises(DatabaseError) as raised:
        with transaction.atomic():
            insert_receipt(None, outcome="UNMATCHED", raw_body=None, event_key="evt:same")
            insert_receipt(None, outcome="UNMATCHED", raw_body=None, event_key="evt:same")
    assert raised.value.__cause__.diag.constraint_name == "rcpt_event_key"
    with pytest.raises(DatabaseError) as raised:
        with transaction.atomic():
            insert_receipt(pid, outcome="UNMATCHED", raw_body=None)  # UNMATCHED has no payment
    assert raised.value.__cause__.diag.constraint_name == "rcpt_outcome_shape"


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_the_composite_keys_tie_a_receipt_and_a_history_row_to_their_own_payment():
    owner = make_payer()
    mine, theirs = insert_payment(owner.pk), insert_payment(owner.pk)
    foreign_receipt = insert_receipt(theirs, outcome="APPLIED")
    insert_history(mine, 1, None, "INITIATED")
    assert (
        check_name_of_hist(mine, 2, "INITIATED", "PENDING", receipt_id=foreign_receipt) == "hist_receipt_fk"
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payments_payment SET state = 'PENDING', gateway_order_id = 'order_q' WHERE id = %s",
            [mine],
        )
    update = (
        "UPDATE payments_payment SET state = 'SUCCESS', gateway_payment_id = 'pay_q', decided_by_receipt_id = %s, "
        "applied_outcome = 'APPLIED' WHERE id = %s"
    )
    assert check_name(update, [foreign_receipt, mine]) == "pay_decided_receipt_fk"
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname, condeferrable, confmatchtype FROM pg_constraint WHERE conname IN "
            "('pay_decided_receipt_fk', 'hist_chain_fk', 'hist_receipt_fk')"
        )
        rows = cursor.fetchall()
    assert {r[0] for r in rows} == {"pay_decided_receipt_fk", "hist_chain_fk", "hist_receipt_fk"}
    assert all(
        not deferrable and match == "s" for _, deferrable, match in rows
    )  # NOT DEFERRABLE, MATCH SIMPLE


@pytest.mark.srs("FR-PAY-9", "infrastructure", scope="infrastructure")
def test_the_runtime_role_cannot_update_delete_or_truncate_history_but_keeps_dml_elsewhere(as_runtime_role):
    owner = make_payer()
    pid = insert_payment(owner.pk)
    hid = insert_history(pid, 1, None, "INITIATED")
    with as_runtime_role():
        assert sqlstate("UPDATE payments_paymenthistory SET reason = 'X' WHERE id = %s", [hid]) == "42501"
        assert sqlstate("DELETE FROM payments_paymenthistory WHERE id = %s", [hid]) == "42501"
        assert sqlstate(TRUNCATE_ALL) == "42501"
        assert sqlstate("UPDATE payments_payment SET order_lease_until = NULL WHERE id = %s", [pid]) is None
    assert privileges.privilege_problems() == []
    assert "payments_paymenthistory" in privileges.APPEND_ONLY_TABLES
    assert "payments_payment" not in privileges.APPEND_ONLY_TABLES
