# ruff: noqa: E501, S608  (long fixed SQL text and statements)
"""TEST-ONLY: raw payment rows for the schema, trigger and verify tests. Rows are inserted as the owner role,
exactly as the payments code does (the guard triggers apply to every role)."""

from __future__ import annotations

import itertools
import uuid

from django.db import connection

from apps.payments import refs

_n = itertools.count(1)


def insert_payment(
    payer_id: int,
    *,
    target_id: int | None = None,
    target_type: str = "TOPUP",
    flow: str = "TOPUP",
    state: str = "INITIATED",
    amount: int = 5000,
    **overrides,
) -> int:
    """INSERT one payment and return its id. Any column can be overridden (a test of a CHECK passes a bad one)."""
    columns = {
        "ref": refs.new_ref(),
        "flow": flow,
        "target_type": target_type,
        "target_id": target_id if target_id is not None else 900_000 + next(_n),
        "payer_id": payer_id,
        "amount_paise": amount,
        "currency": "INR",
        "state": state,
        "provider": "fake",
        "expires_at": "2099-01-01T00:00:00+00:00",
        "deadline_source": "SETTING",
        "settings_version": 1,
        "applied_reason": "",
        "correlation_id": str(uuid.uuid4()),
        "state_changed_at": "2099-01-01T00:00:00+00:00",
    }
    columns.update(overrides)
    names = ", ".join(columns)
    marks = ", ".join(["%s"] * len(columns))
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO payments_payment ({names}) VALUES ({marks}) RETURNING id", list(columns.values())
        )  # noqa: S608
        return cursor.fetchone()[0]


def insert_history(payment_id: int, seq: int, from_state: str | None, to_state: str, **overrides) -> int:
    columns = {
        "payment_id": payment_id,
        "seq": seq,
        "prev_seq": None if seq == 1 else seq - 1,
        "from_state": from_state,
        "to_state": to_state,
        "source": "INITIATE",
        "reason": "",
        "correlation_id": str(uuid.uuid4()),
    }
    columns.update(overrides)
    names = ", ".join(columns)
    marks = ", ".join(["%s"] * len(columns))
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO payments_paymenthistory ({names}) VALUES ({marks}) RETURNING id",
            list(columns.values()),  # noqa: S608
        )
        return cursor.fetchone()[0]


def insert_receipt(payment_id: int | None, *, outcome: str = "RECEIVED", **overrides) -> int:
    body = b'{"id":"evt_1"}'
    columns = {
        "provider": "fake",
        "event_key": f"evt:{uuid.uuid4().hex[:20]}",
        "event_kind": "CAPTURED",
        "gateway_order_id": "order_abc",
        "gateway_payment_id": "pay_abc",
        "payment_ref": None,
        "amount_paise": 5000,
        "currency": "INR",
        "payment_id": payment_id,
        "raw_body": body,
        "body_sha256": "a" * 64,
        "body_bytes": len(body),
        "signature": "t=1,v1=" + "0" * 64,
        "signed_at": None,
        "source": "WEBHOOK",
        "outcome": outcome,
        "processed_at": None if outcome == "RECEIVED" else "2099-01-01T00:00:00+00:00",
    }
    columns.update(overrides)
    names = ", ".join(columns)
    marks = ", ".join(["%s"] * len(columns))
    with connection.cursor() as cursor:
        cursor.execute(
            f"INSERT INTO payments_webhookreceipt ({names}) VALUES ({marks}) RETURNING id",
            list(columns.values()),
        )  # noqa: S608
        return cursor.fetchone()[0]


def plant_success(
    payer_id: int,
    *,
    target_type: str = "TOPUP",
    flow: str = "TOPUP",
    target_id: int | None = None,
    gateway_payment_id: str | None = None,
    receipt_amount: int | None = None,
) -> int:
    """A payment taken INITIATED -> PENDING -> SUCCESS through the guard trigger's own edges, with its receipt
    and history. Returns its id."""
    from apps.payments.models import Payment

    pid = insert_payment(payer_id, target_type=target_type, flow=flow, target_id=target_id)
    insert_history(pid, 1, None, "INITIATED")
    order = f"order_{uuid.uuid4().hex[:12]}"
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payments_payment SET state = 'PENDING', gateway_order_id = %s WHERE id = %s", [order, pid]
        )
    insert_history(pid, 2, "INITIATED", "PENDING", source="GATEWAY_ORDER")
    gateway_payment = gateway_payment_id or f"pay_{uuid.uuid4().hex[:12]}"
    receipt = insert_receipt(
        pid,
        outcome="APPLIED",
        gateway_order_id=order,
        gateway_payment_id=gateway_payment,
        **({} if receipt_amount is None else {"amount_paise": receipt_amount}),
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE payments_payment SET state = 'SUCCESS', gateway_payment_id = %s, "
            "decided_by_receipt_id = %s, applied_outcome = 'APPLIED' WHERE id = %s",
            [gateway_payment, receipt, pid],
        )
    insert_history(pid, 3, "PENDING", "SUCCESS", source="WEBHOOK", receipt_id=receipt)
    assert Payment.objects.get(pk=pid).state == "SUCCESS"
    return pid
