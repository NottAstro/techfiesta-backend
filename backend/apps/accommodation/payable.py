"""The ACCOMMODATION_APPLICATION payable: the accommodation side of a payment (4.13a plan sections 2 and 5.4;
4.5-4.6a-CP0-ADOPTION.md S-1 to S-11; 4.13a-CP0-ADOPTION.md H-2, M-1 to M-7, L-5, L-7).

Imports only `apps.payments.api` and `apps.payments.payables` (M-5); the payments core imports nothing from
here. Every method is keyword-only. No network I/O happens in any of them.

* PENDING_PAYMENT is not a stored state (M-1): `on_initiated` writes the link row (and an audit row) and
  nothing else; "awaiting payment" is derived from `api.open_payment`.
* CONFIRMED only on a verified payment (FR-ACM-15): `on_success` is the only code that writes PAID.
* `on_expired` ALWAYS expires an unpaid application (H-2). A gateway-definitive FAILED or CANCELLED leaves the
  application SUBMITTED, so the applicant may start another payment until the original hold lapses (B-3).
* `on_success` returns `NotApplied` only for an application that is no longer unpaid (already EXPIRED or
  REJECTED): it never strands a SUBMITTED one (M-2); the money is then listed by reconciliation (SD-120 B3).
* Callbacks use the payment's own `correlation_id` (M-4), never a new one.
* `quote` refuses with RESERVATION_EXPIRED when the hold has lapsed or less than 3 minutes of it remain (M-7).
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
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
    target_locked,
)

from . import clock, expiry, locks
from .models import Application, ApplicationPayment, Occupant, Settings
from .types import REF_PATTERN, ApplicationState

logger = logging.getLogger(__name__)
MIN_HOLD_LEFT = timedelta(
    minutes=3
)  # M-7: a team control, so a payment cannot start with a hold about to lapse


class AccommodationPayable:
    target_type = TargetType.ACCOMMODATION_APPLICATION.value

    # S-2
    def resolve(self, *, ref: str, payer_id: int) -> int | None:
        if not isinstance(ref, str) or not REF_PATTERN.fullmatch(ref):
            return None
        return Application.objects.filter(ref=ref, applicant_id=payer_id).values_list("pk", flat=True).first()

    # S-3: G1 every account on the application (the email rows reference them), then G12 the application
    def acquire(
        self, *, target_id: int, purpose: Purpose, actor_id: int | None, skip_locked: bool
    ) -> TargetLock | None:
        applicant_id = Application.objects.filter(pk=target_id).values_list("applicant_id", flat=True).first()
        if applicant_id is None:
            return None
        people = Occupant.objects.filter(application_id=target_id).values_list("account_id", flat=True)
        if not locks.lock_accounts([applicant_id, *people], actor_id=actor_id, skip_locked=skip_locked):
            return None
        if not locks.lock_application(target_id, skip_locked=skip_locked):
            return None
        return target_locked(
            target_type=self.target_type, target_id=target_id, payer_id=applicant_id, purpose=purpose
        )

    # S-4
    def quote(self, *, lock: TargetLock) -> Quote:
        application = Application.objects.get(pk=lock.target_id)
        if application.state in ("PAID", "CONFIRMED", "COMPLETED", "REJECTED"):
            raise PayableRefusal("ORDER_ALREADY_PAID", "target", "This application is already paid.")
        if application.state != ApplicationState.SUBMITTED or (
            application.hold_expires_at - clock.instant() < MIN_HOLD_LEFT
        ):
            raise PayableRefusal(
                "RESERVATION_EXPIRED",
                "target",
                "This application's hold has lapsed; submit a new application.",
            )
        return Quote(
            amount_paise=application.total_paise,
            not_after=application.hold_expires_at,
            label=f"Techfiesta accommodation: {application.occupant_count} people",
        )

    # S-5: the link row only (M-1)
    def on_initiated(self, *, lock: TargetLock, payment: PaymentView) -> None:
        application = Application.objects.get(pk=lock.target_id)
        ApplicationPayment.objects.create(
            application=application, payment_id=payment.id, target_type=self.target_type
        )
        audit.record(
            AuditAction.ACCOMMODATION_PAYMENT_STARTED,
            actor=audit.SYSTEM,
            correlation_id=payment.correlation_id,
            participant=application.applicant,
            target=("accommodation_application", application.ref),
            metadata={"payment": payment.ref},
        )

    # S-6
    def on_success(self, *, lock: TargetLock, payment: PaymentView) -> Applied | NotApplied:
        application = Application.objects.select_related("applicant").get(pk=lock.target_id)
        if (
            payment.payer_id != application.applicant_id
            or payment.amount_paise != application.total_paise
            or payment.target_id != application.pk
        ):
            raise PayableMisuse("The payment does not match the application it targets.")
        if application.state != ApplicationState.SUBMITTED:
            # Already EXPIRED or REJECTED: nothing to strand. Reconciliation lists the money (SD-120 B3).
            logger.error(
                "Accommodation %s was not awaiting payment when %s was captured.",
                application.ref,
                payment.ref,
            )
            return NotApplied("APPLICATION_NOT_AWAITING")
        review = Settings.objects.values_list("review_required", flat=True).get(pk=1)
        Application.objects.filter(pk=application.pk, state=ApplicationState.SUBMITTED).update(
            state=ApplicationState.PAID, paid_at=Now()
        )
        audit.record(
            AuditAction.ACCOMMODATION_PAID,
            actor=audit.SYSTEM,
            correlation_id=payment.correlation_id,
            participant=application.applicant,
            target=("accommodation_application", application.ref),
            metadata={"payment": payment.ref, "review": review},
        )
        if review:
            queue_email(
                Template.ACCOMMODATION_PAID,
                account=application.applicant,
                trigger="accommodation_paid",
                correlation_id=payment.correlation_id,
                purpose=application.ref,
            )
            return Applied()
        confirm_locked(
            application, actor=None, correlation_id=payment.correlation_id, payment_ref=payment.ref
        )
        return Applied()

    # S-7: a gateway-definitive failure leaves the application SUBMITTED (B-3); the hold is not extended
    def on_failure(self, *, lock: TargetLock, payment: PaymentView) -> None:
        application = Application.objects.select_related("applicant").get(pk=lock.target_id)
        audit.record(
            AuditAction.ACCOMMODATION_PAYMENT_RETURNED,
            actor=audit.SYSTEM,
            correlation_id=payment.correlation_id,
            participant=application.applicant,
            target=("accommodation_application", application.ref),
            metadata={"payment": payment.ref, "cause": payment.state},
        )

    # S-8: ALWAYS expires an unpaid application (H-2), whatever `deadline_source` is; never calls `close_open`
    def on_expired(self, *, lock: TargetLock, payment: PaymentView) -> None:
        application = Application.objects.get(pk=lock.target_id)
        expiry.expire_locked(
            application,
            source="PAYMENT_EXPIRY",
            correlation_id=payment.correlation_id,
            payments_closed=(payment.ref,),
        )

    # S-9
    def public_ref(self, *, target_id: int) -> str:
        return Application.objects.filter(pk=target_id).values_list("ref", flat=True).get()


def confirm_locked(
    application: Application, *, actor: Account | None, correlation_id, payment_ref: str | None
) -> None:
    """PAID -> CONFIRMED and the confirmation email to every occupant (FR-ACM-15, FR-ACM-17). The caller holds
    G1 on every occupant and the application lock. `actor` None is the system (review not required)."""
    Application.objects.filter(pk=application.pk, state=ApplicationState.PAID).update(
        state=ApplicationState.CONFIRMED, confirmed_at=Now(), confirmed_by=actor
    )
    emails = 0
    for occupant in (
        Occupant.objects.filter(application=application).select_related("account").order_by("position")
    ):
        queue_email(
            Template.ACCOMMODATION_CONFIRMED,
            account=occupant.account,
            trigger="accommodation_confirmed",
            correlation_id=correlation_id,
            purpose=application.ref,
        )
        emails += 1
    audit.record(
        AuditAction.ACCOMMODATION_CONFIRMED,
        actor=actor if actor is not None else audit.SYSTEM,
        correlation_id=correlation_id,
        participant=application.applicant,
        target=("accommodation_application", application.ref),
        metadata={"payment": payment_ref, "review": actor is not None, "emails": emails},
    )
