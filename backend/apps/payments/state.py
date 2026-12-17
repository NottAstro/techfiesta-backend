"""The one writer of payment state, history and the audit row for a change (PY-4; FR-PAY-8, FR-PAY-9).

Callers hold the target lock (through `acquire()`) and the payment row `FOR NO KEY UPDATE`. `move()` writes
the payment's new state and its history row (seq, prev_seq, from and to state) in the caller's transaction;
`audit_change()` records `payments.state_changed`. They are separate so the SUCCESS path can audit after the
payable's callback has decided `applied_outcome`.

This module names no state of its own accord: the destination is a parameter, so it is not a SUCCESS writer
(PY-14: `processing.py` is the only one, and an AST guard proves it).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from .models import Payment, PaymentHistory
from .payables import PaymentView
from .types import EDGES, State


class IllegalEdge(Exception):
    """A programming error: a caller asked for a transition the state machine does not draw."""


def payment_view(
    payment: Payment, *, correlation_id: uuid.UUID | None = None, notice_received_at: datetime | None = None
) -> PaymentView:
    """A frozen read. `correlation_id` is the correlation id of the transaction that produced the view (Tx1,
    Tx-P, a job, `apply_missed`), so a callback reuses it for its own rows and one capture is one FR-AUD-2
    group; a plain read (S-11) carries the payment's own (the initiating transaction's)."""
    return PaymentView(
        id=payment.pk,
        ref=payment.ref,
        target_type=payment.target_type,
        target_id=payment.target_id,
        payer_id=payment.payer_id,
        amount_paise=payment.amount_paise,
        currency=payment.currency,
        state=payment.state,
        gateway_order_id=payment.gateway_order_id,
        gateway_payment_id=payment.gateway_payment_id,
        expires_at=payment.expires_at,
        deadline_source=payment.deadline_source,
        terminal_reason=payment.terminal_reason,
        applied_outcome=payment.applied_outcome,
        created_at=payment.created_at,
        state_changed_at=payment.state_changed_at,
        correlation_id=correlation_id or payment.correlation_id,
        notice_received_at=notice_received_at,
    )


def next_history(payment_id: int) -> tuple[int, int | None, str | None]:
    """(seq, prev_seq, from_state) for the next history row of a payment, read under its row lock."""
    last = (
        PaymentHistory.objects.filter(payment_id=payment_id)
        .order_by("-seq")
        .values_list("seq", "to_state")
        .first()
    )
    if last is None:
        return 1, None, None
    return last[0] + 1, last[0], last[1]


def write_history(
    payment: Payment,
    to_state: str,
    *,
    source: str,
    reason: str,
    receipt_id: int | None,
    actor_id: int | None,
    correlation_id: uuid.UUID,
) -> PaymentHistory:
    seq, prev_seq, from_state = next_history(payment.pk)
    return PaymentHistory.objects.create(
        payment_id=payment.pk,
        seq=seq,
        prev_seq=prev_seq,
        from_state=from_state,
        to_state=to_state,
        source=source,
        reason=reason,
        receipt_id=receipt_id,
        actor_id=actor_id,
        correlation_id=correlation_id,
    )


def move(
    payment: Payment,
    to_state: State,
    *,
    source: str,
    reason: str = "",
    receipt_id: int | None = None,
    actor_id: int | None = None,
    correlation_id: uuid.UUID,
    fields: dict[str, Any] | None = None,
) -> Payment:
    """Move a locked payment along a drawn edge: update the row, append the history row. Returns the payment
    as stored now."""
    if (State(payment.state), State(to_state)) not in EDGES:
        raise IllegalEdge(f"{payment.state} to {to_state} is not an edge of the payment state machine.")
    changes = dict(fields or {})
    changes.update(state=str(to_state), state_changed_at=Now())
    if State(payment.state) is State.INITIATED:
        changes.setdefault(
            "order_lease_until", None
        )  # CHECK pay_lease_shape: a lease lives only while INITIATED
    Payment.objects.filter(pk=payment.pk).update(**changes)
    write_history(
        payment,
        str(to_state),
        source=str(source),
        reason=reason,
        receipt_id=receipt_id,
        actor_id=actor_id,
        correlation_id=correlation_id,
    )
    return Payment.objects.get(pk=payment.pk)


def audit_change(
    payment: Payment,
    *,
    from_state: str,
    source: str,
    reason: str,
    actor: Account | None,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> None:
    """`payments.state_changed`: ids, states and the source only; no personal data, payload or signature."""
    audit.record(
        AuditAction.PAYMENT_STATE_CHANGED,
        actor=actor if actor is not None else audit.SYSTEM,
        correlation_id=correlation_id,
        participant=payment.payer,
        target=("payment", payment.ref),
        previous_status=from_state,
        new_status=payment.state,
        source_address=source_address,
        metadata={
            "payment": payment.ref,
            "source": str(source),
            "reason": reason,
            "gateway_order_id": payment.gateway_order_id,
            "gateway_payment_id": payment.gateway_payment_id,
            "applied_outcome": payment.applied_outcome,
        },
    )
