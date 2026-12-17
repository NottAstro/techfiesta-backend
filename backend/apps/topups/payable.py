"""`TopupPayable`: the top-up as a payable on the 4.5 seam (TU-2, TU-12, TU-18; S-1 to S-11, word for word).

Imports only `apps.payments.api` and `apps.payments.payables` from payments (contract C-1); nothing imports
`topups`. Lock order (adoption section 2, TU-18): `acquire()` calls `ledger.lock()` exactly once (G1 the payer
and, for an Admin applying a missed capture, the actor; then G3 the balance), then the top-up row
`FOR NO KEY UPDATE` (G12). The core locks the payment, the receipt and writes afterwards. No callback does
network I/O; none locks a row not already held; `on_success` reuses the session `acquire()` kept.

`on_success` is the only caller of `crediting.post_credit`. The top-up's own state is re-checked under G12
(`AWAITING_PAYMENT`); the ledger key and the unique indexes are the later layers (plan section 7).
"""

from __future__ import annotations

import logging
from typing import ClassVar

from django.db.models.functions import Now

from apps.accounts.models import Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.festival import sales_gate
from apps.ledger import engine as ledger
from apps.notifications.models import EmailLog
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from apps.payments import payables
from apps.payments.payables import (
    Applied,
    NotApplied,
    PayableMisuse,
    PayableRefusal,
    PaymentView,
    Purpose,
    Quote,
    TargetLock,
    TargetType,
)

from . import availability, closing, crediting, locking, selectors
from .constants import MAX_PAYMENT_LABEL, TERMS_VERSION, CloseReason, State
from .errors import TopupInvariant
from .models import TopUp, TopUpPayment

logger = logging.getLogger(__name__)

NOT_AWAITING = "TOPUP_NOT_AWAITING"  # defensive: the top-up was resolved before the capture was applied
SPENDING_CLOSED = "COIN_SPENDING_CLOSED"  # ED-C10: the coin expiry passed before the credit
_EXPIRED_PURPOSES = {Purpose.CONFIRM, Purpose.FAIL, Purpose.EXPIRE}


class TopupPayable:
    target_type: ClassVar[str] = TargetType.TOPUP.value

    # S-2: a plain read of immutable columns; a malformed, unknown, foreign or other kind's ref is None.
    def resolve(self, *, ref: str, payer_id: int) -> int | None:
        from .refs import valid_ref

        if not valid_ref(ref):
            return None
        return TopUp.objects.filter(ref=ref, payer_id=payer_id).values_list("pk", flat=True).first()

    # S-3: the block's first lock. `ledger.lock()` (G1, G3) once, then the top-up row (G12).
    def acquire(
        self, *, target_id: int, purpose: Purpose, actor_id: int | None, skip_locked: bool
    ) -> TargetLock | None:
        payer_id = TopUp.objects.filter(pk=target_id).values_list("payer_id", flat=True).first()  # immutable
        if payer_id is None:
            return None
        if actor_id is None:
            actor = ledger.Actor.system()
        else:
            actor = ledger.Actor.staff(actor_id, roles={Role.ADMIN})
        session = ledger.lock(participants=[payer_id], actor=actor, skip_locked=skip_locked)
        if session is None:
            return None
        row = (
            TopUp.objects.select_for_update(no_key=True, skip_locked=skip_locked).filter(pk=target_id).first()
        )
        if row is None:
            return None
        lock = payables.target_locked(
            target_type=self.target_type, target_id=target_id, payer_id=payer_id, purpose=purpose
        )
        locking.keep(lock, session)
        return lock

    # S-4: read-only. A closed, lapsed or changed-terms top-up cannot be paid; a credited one is paid.
    def quote(self, *, lock: TargetLock) -> Quote:
        topup = TopUp.objects.get(pk=lock.target_id)
        if topup.state == State.CREDITED:
            raise PayableRefusal("ORDER_ALREADY_PAID", "target", "This top-up is already paid.")
        instant = locking.session_for(lock).instant
        sales_gate.hold_for_sale()  # FR-TOP-6c: no payment starts once a close has committed
        stamp = selectors.settings_stamp()
        if (
            topup.state != State.AWAITING_PAYMENT
            or instant >= topup.expires_at
            or self._terms_changed(topup, stamp, instant)
        ):
            raise PayableRefusal(
                "RESERVATION_EXPIRED", "target", "This top-up can no longer be paid; start a new one."
            )
        return Quote(
            amount_paise=topup.amount_paise,
            not_after=topup.expires_at,
            label=f"Techfiesta coins: {topup.coins} coins"[:MAX_PAYMENT_LABEL],
        )

    # The core's optional hook (4.11b2): a payment left without an order is a new attempt when resumed.
    def recheck_new_order(self, *, lock: TargetLock) -> None:
        self.quote(lock=lock)

    @staticmethod
    def _terms_changed(topup: TopUp, stamp: selectors.SettingsStamp, instant) -> bool:
        """Adoption M-4: refuse when the coin expiry is set and the participant was shown none, or a later
        one; when the terms were re-versioned; or when top-ups are closed now (rate
        unset, cut-off passed, closed by an Admin). The stock guard (FR-TOP-6b) is deliberately not
        judged: a top-up already started is honoured."""
        expiry = stamp.coin_expiry_at
        if expiry is not None and (
            topup.disclosed_expiry_at is None or expiry < topup.disclosed_expiry_at or instant >= expiry
        ):
            return True
        if topup.terms_version != TERMS_VERSION:
            return True
        return not availability.check(
            rate=stamp.rate,
            coin_expiry_at=expiry,
            closed_by_admin=stamp.closed_by_admin,
            stock_guard=None,
            instant=instant,
        ).open

    # S-5: the link row only.
    def on_initiated(self, *, lock: TargetLock, payment: PaymentView) -> None:
        require_purpose(lock, {Purpose.INITIATE})
        TopUpPayment.objects.create(
            topup_id=lock.target_id, payment_id=payment.id, target_type=payment.target_type
        )

    # S-6: at most once per payment (H-5). Credits exactly the stored coins (FR-TOP-11).
    def on_success(self, *, lock: TargetLock, payment: PaymentView) -> Applied | NotApplied:
        require_purpose(lock, {Purpose.CONFIRM})
        session = locking.session_for(lock)
        topup = TopUp.objects.get(pk=lock.target_id)  # re-read under G12, in a new statement
        if topup.state != State.AWAITING_PAYMENT:
            logger.error("Top-up %s is %s but payment %s was captured.", topup.ref, topup.state, payment.ref)
            tell_not_credited(session=session, topup=topup)
            return NotApplied(NOT_AWAITING)
        if (
            payment.target_id != topup.pk
            or payment.payer_id != topup.payer_id
            or payment.amount_paise != topup.amount_paise
        ):
            raise PayableMisuse("The payment does not match the top-up it was captured for.")
        stamp = selectors.settings_stamp()
        if stamp.coin_expiry_at is not None and session.instant >= stamp.coin_expiry_at:
            # ED-C10: coins that can never be spent are not credited; the payment is SUCCESS and NOT_APPLIED,
            # which reconciliation lists for a refund outside the system, and the participant is told.
            closing.close_unfulfilled(
                topup=topup,
                reason=CloseReason.SPENDING_CLOSED,
                payment_ref=payment.ref,
                correlation_id=payment.correlation_id,
            )
            tell_not_credited(session=session, topup=topup)
            return NotApplied(SPENDING_CLOSED)
        entry = crediting.post_credit(session=session, topup=topup, correlation_id=payment.correlation_id)
        payer = session.accounts[topup.payer_id]
        email = queue_email(
            Template.TOPUP_CONFIRMED,
            account=payer,
            trigger="topup_credited",
            correlation_id=payment.correlation_id,
        )
        changed = TopUp.objects.filter(pk=topup.pk, state=State.AWAITING_PAYMENT.value).update(
            state=State.CREDITED.value,
            credit_entry_id=entry.id,
            confirmation_email_id=email.pk,
            resolved_at=Now(),
        )
        if changed != 1:
            raise TopupInvariant(f"Top-up {topup.ref} could not be marked credited.")
        audit.record(
            AuditAction.TOPUPS_CREDITED,
            actor=session.actor_account or audit.SYSTEM,
            correlation_id=payment.correlation_id,
            participant=payer,
            target=("topup", topup.ref),
            previous_status=State.AWAITING_PAYMENT.value,
            new_status=State.CREDITED.value,
            metadata={
                "topup": topup.ref,
                "payment": payment.ref,
                "transaction_id": entry.ref,
                "amount_paise": topup.amount_paise,
                "coins": topup.coins,
                "rate_coins_per_rupee": topup.rate_coins_per_rupee,
            },
        )
        return Applied()

    # S-7: FAILED or CANCELLED by the gateway. Never credits (H-6).
    def on_failure(self, *, lock: TargetLock, payment: PaymentView) -> None:
        require_purpose(lock, {Purpose.FAIL})
        reason = CloseReason.PAYMENT_CANCELLED if payment.state == "CANCELLED" else CloseReason.PAYMENT_FAILED
        topup = TopUp.objects.get(pk=lock.target_id)
        closing.close_unfulfilled(
            topup=topup, reason=reason, payment_ref=payment.ref, correlation_id=payment.correlation_id
        )

    # S-8: EXPIRED, by either deadline source. Never credits (H-6).
    def on_expired(self, *, lock: TargetLock, payment: PaymentView) -> None:
        require_purpose(lock, _EXPIRED_PURPOSES)
        topup = TopUp.objects.get(pk=lock.target_id)
        closing.close_unfulfilled(
            topup=topup,
            reason=CloseReason.EXPIRED,
            payment_ref=payment.ref,
            correlation_id=payment.correlation_id,
        )

    # The core's optional hook: captured after the payment ended, so never applied or credited.
    def on_late_capture(self, *, lock: TargetLock, payment: PaymentView) -> None:
        require_purpose(lock, {Purpose.CONFIRM})
        topup = TopUp.objects.get(pk=lock.target_id)
        tell_not_credited(session=locking.session_for(lock), topup=topup)

    # S-9
    def public_ref(self, *, target_id: int) -> str:
        ref = TopUp.objects.filter(pk=target_id).values_list("ref", flat=True).first()
        if ref is None:
            raise PayableMisuse("There is no such top-up.")
        return ref


def tell_not_credited(*, session, topup: TopUp) -> None:
    """Queue "top-up not credited" once per top-up, in the caller's transaction. The caller holds the top-up's
    lock, which serialises every path here. A CREDITED top-up sends nothing: a further capture against it is a
    second charge, which reconciliation lists, not an uncredited top-up."""
    if topup.state == State.CREDITED:
        return
    payer = session.accounts[topup.payer_id]
    if EmailLog.objects.filter(
        account_id=payer.pk, template=Template.TOPUP_NOT_CREDITED, correlation_id=topup.correlation_id
    ).exists():
        return
    queue_email(
        Template.TOPUP_NOT_CREDITED,
        account=payer,
        trigger="topup_not_credited",
        correlation_id=topup.correlation_id,  # the email's provider finds the top-up by it
    )


def require_purpose(lock: TargetLock, allowed: set[Purpose]) -> None:
    if lock.purpose not in allowed:
        wanted = ", ".join(sorted(p.value for p in allowed))
        raise PayableMisuse(f"The target lock was taken for {lock.purpose}, not {wanted}.")
