"""The `REGISTRATION_ORDER` payable (adoption section 2, S-1 to S-9; plan CK-16, L2).

Registered from `RegistrationsConfig.ready` through `apps.payments.api.register`. This module imports only
`apps.payments.api` and `apps.payments.payables` from the payments app (checked by the contract suite C-1 and
by an AST guard in each direction), and writes only the registrations tables and its own audit rows.

* S-2 `resolve`: the payer's own `OR-` ref, else None (an `RG-` ref, another payer's or a malformed one).
* S-3 `acquire`: G1 the payer `FOR KEY SHARE` (a staff actor `FOR SHARE`), ascending, then G12 the order
  `FOR NO KEY UPDATE`; nothing else is locked first. CONFIRM (4.6b1): `ledger.lock()` (G1 + G3), then G8 the
  order's events ascending, then G12 (`locks.acquire_confirm`).
* S-4 `quote`: the order's total, until `reservation_expires_at`; RESERVATION_EXPIRED for an EXPIRED or FAILED
  order or once `statement_timestamp()` reaches the expiry; ORDER_ALREADY_PAID for PAID or COMPLETED.
* S-5 `on_initiated`: one `registrations_orderpayment` row (append-only), nothing else.
* S-6 and S-7 (`on_success`, `on_failure`) and the SETTING branch of S-8 are slice 4.6b1's `transitions.py`,
  installed from `RegistrationsConfig.ready` through `register_transition` (tests may register probes;
  registering None restores the real callback). Without any callback they would raise `PayableNotReady`.
* S-8 `on_expired` with `deadline_source = TARGET`: the payment's deadline was the order's own, so the order
  expires through `expiry.expire_locked` (a no-op if it is not AWAITING_PAYMENT). The payments core has
  already moved the payment, so no `close_open` is made.
* S-9 `public_ref`: the `OR-` ref.

Every callback reuses `payment.correlation_id` for the rows it writes (FR-AUD-2).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import ClassVar

from django.db import connection

from apps.payments import api
from apps.payments.payables import (
    Applied,
    NotApplied,
    PayableNotReady,
    PayableRefusal,
    PaymentView,
    Purpose,
    Quote,
    TargetLock,
    TargetType,
    target_locked,
)

from . import expiry, locks, refs
from .models import OrderLineItem, OrderPayment, RegistrationOrder
from .types import OrderState

# 4.6b registers its transitions here; each takes `(lock=, payment=)`. Tests register probes.
# kinds: "success" -> Applied | NotApplied; "failure" -> None; "expired_setting" -> None
TRANSITIONS: dict[str, Callable[..., object]] = {}
DEFAULTS: dict[str, Callable[..., object]] = {}  # the real callbacks, set by `transitions.install()` (4.6b1)
TRANSITION_KINDS = frozenset({"success", "failure", "expired_setting"})


def register_transition(kind: str, fn: Callable[..., object] | None) -> None:
    """Install one of 4.6b's callbacks. With None the real callback is restored (tests register probes)."""
    if kind not in TRANSITION_KINDS:
        raise ValueError(f"Unknown transition {kind!r}.")
    if fn is None:
        if kind in DEFAULTS:
            TRANSITIONS[kind] = DEFAULTS[kind]
        else:
            TRANSITIONS.pop(kind, None)
    else:
        TRANSITIONS[kind] = fn


ENDED_EVENT_STATES = ("RESULTS_PENDING", "ADMIN_FINALIZED", "SETTLED")


def _refuse_when_an_event_has_ended(order_id: int) -> None:
    """4.6f RF-21 (the `events.blockers` provider contract): a payment initiation on an AWAITING order is what
    creates the `results.open_orders` blocker, so it takes each event's gate `FOR SHARE` first (ascending) and
    refuses once an event of the order has reached RESULTS_PENDING. The result submission holds the gate
    `FOR NO KEY UPDATE`, so exactly one of the two wins (committed race R-11). Nothing is refused before then:
    an order reserved while registration was open may still be paid after it closes."""
    from apps.events.blockers import lock_gate_for_creation

    for event_id in sorted(
        OrderLineItem.objects.filter(order_id=order_id).values_list("event_id", flat=True)
    ):
        if lock_gate_for_creation(event_id) in ENDED_EVENT_STATES:
            raise PayableRefusal(
                "RESERVATION_EXPIRED",
                "target_id",
                "This event has ended, so this order can no longer be paid.",
            )


class RegistrationOrderPayable:
    target_type: ClassVar[str] = TargetType.REGISTRATION_ORDER.value

    # S-2
    def resolve(self, *, ref: str, payer_id: int) -> int | None:
        if not isinstance(ref, str) or not refs.ORDER_PATTERN.fullmatch(ref):
            return None
        return (
            RegistrationOrder.objects.filter(ref=ref, payer_id=payer_id).values_list("pk", flat=True).first()
        )

    # S-3
    def acquire(
        self, *, target_id: int, purpose: Purpose, actor_id: int | None, skip_locked: bool
    ) -> TargetLock | None:
        if purpose is Purpose.CONFIRM:  # 4.6b CF-3: ledger.lock() (G1, G3), G8 the events, G12
            order = locks.acquire_confirm(target_id, actor_id=actor_id, skip_locked=skip_locked)
        else:
            order = locks.acquire_target(target_id, actor_id=actor_id, skip_locked=skip_locked)
        if order is None:
            return None
        return target_locked(
            target_type=self.target_type, target_id=order.pk, payer_id=order.payer_id, purpose=purpose
        )

    # S-4
    def quote(self, *, lock: TargetLock) -> Quote:
        _refuse_when_an_event_has_ended(lock.target_id)  # 4.6f RF-21: a creator of an open-orders blocker
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT ref, state, total_amount, reservation_expires_at, "
                "statement_timestamp() >= reservation_expires_at "
                "FROM registrations_registrationorder WHERE id = %s",
                [lock.target_id],
            )
            ref, state, total, expires_at, lapsed = cursor.fetchone()
        if state in (OrderState.PAID.value, OrderState.COMPLETED.value):
            raise PayableRefusal("ORDER_ALREADY_PAID", "target_id", "This order is already paid.")
        if state != OrderState.AWAITING_PAYMENT.value or lapsed:
            raise PayableRefusal("RESERVATION_EXPIRED", "target_id", "This reservation has expired.")
        return Quote(amount_paise=total, not_after=expires_at, label=f"Registration {ref}")

    # S-5
    def on_initiated(self, *, lock: TargetLock, payment: PaymentView) -> None:
        OrderPayment.objects.create(
            order_id=lock.target_id, payment_id=payment.id, target_type=payment.target_type
        )

    # S-6
    def on_success(self, *, lock: TargetLock, payment: PaymentView) -> Applied | NotApplied:
        transition = TRANSITIONS.get("success")
        if transition is None:
            raise PayableNotReady("Confirming a registration order arrives with slice 4.6b.")
        return transition(lock=lock, payment=payment)

    # S-7
    def on_failure(self, *, lock: TargetLock, payment: PaymentView) -> None:
        transition = TRANSITIONS.get("failure")
        if transition is None:
            raise PayableNotReady("Failing a registration order arrives with slice 4.6b.")
        transition(lock=lock, payment=payment)

    # S-8
    def on_expired(self, *, lock: TargetLock, payment: PaymentView) -> None:
        if payment.deadline_source == "TARGET":
            order = RegistrationOrder.objects.get(pk=lock.target_id)
            expiry.expire_locked(
                order, correlation_id=payment.correlation_id, payment_closed=0, require_lapsed=False
            )
            return
        transition = TRANSITIONS.get("expired_setting")
        if transition is None:
            raise PayableNotReady("A payment timeout on a registration order is decided by slice 4.6b.")
        transition(lock=lock, payment=payment)

    # S-9
    def public_ref(self, *, target_id: int) -> str:
        return RegistrationOrder.objects.filter(pk=target_id).values_list("ref", flat=True).get()


def register() -> None:
    """S-1: called from `RegistrationsConfig.ready`."""
    api.register(RegistrationOrderPayable())


def open_payment(order: RegistrationOrder) -> PaymentView | None:
    """The payment to show for an order: the SUCCESS one, else the open one, else None (S-11; also None for an
    order that never started a payment)."""
    kind = TargetType.REGISTRATION_ORDER.value
    return api.succeeded_payment(target_type=kind, target_id=order.pk) or api.open_payment(
        target_type=kind, target_id=order.pk
    )
