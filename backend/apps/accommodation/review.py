"""An Admin's decisions on an application (plan section 5.6; FR-ACM-16, FR-ACM-19, FR-ACM-19a; 4.13d).

An application awaits a decision when it is SUBMITTED with no amount (every one since 17 December 2026) or,
for a historic row, PAID.

* `confirm`: awaiting -> CONFIRMED. A double click answers `replayed`.
* `reject`: awaiting or CONFIRMED -> REJECTED with a mandatory reason (refund wording refused,
  `validation`). The
  places and the people are released, the applicant is emailed (no refund is promised), and NOTHING is written
  in payments: the payment stays SUCCESS, and no refund path exists anywhere (FR-ACM-18, FR-ACM-19a).

Locks (plan 6.1): G1 the Admin `FOR SHARE` and every person on the application `FOR KEY SHARE` (the email rows
reference them), ascending; then the application row; then the occupants.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import transaction
from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import locks
from .errors import conflict, not_found
from .expiry import release_occupants
from .models import Application, Occupant
from .payable import confirm_locked
from .types import ApplicationState


@dataclass(frozen=True)
class Decided:
    ref: str
    replayed: bool = False


def _lock(ref: str, actor: Account) -> Application:
    application = Application.objects.filter(ref=ref).first()
    if application is None:
        raise not_found()
    people = Occupant.objects.filter(application=application).values_list("account_id", flat=True)
    locks.lock_accounts([application.applicant_id, *people], actor_id=actor.pk)  # G1
    locks.lock_application(application.pk)  # G12
    return Application.objects.select_related("applicant").get(pk=application.pk)


def _awaiting(application: Application) -> bool:
    return application.state == ApplicationState.PAID or (
        application.state == ApplicationState.SUBMITTED and application.total_paise is None
    )


def confirm(*, actor: Account, ref: str, correlation_id: uuid.UUID) -> Decided:
    def attempt() -> Decided:
        with transaction.atomic():
            application = _lock(ref, actor)
            if application.state in (ApplicationState.CONFIRMED, ApplicationState.COMPLETED):
                return Decided(ref, replayed=True)
            if not _awaiting(application):
                raise conflict("state", "Only an application awaiting review can be confirmed.")
            confirm_locked(application, actor=actor, correlation_id=correlation_id, payment_ref=None)
            return Decided(ref)

    return retry_on_conflict(attempt)


def reject(*, actor: Account, ref: str, reason: str, correlation_id: uuid.UUID) -> Decided:
    def attempt() -> Decided:
        with transaction.atomic():
            application = _lock(ref, actor)
            if application.state == ApplicationState.REJECTED:
                return Decided(ref, replayed=True)
            if not (_awaiting(application) or application.state == ApplicationState.CONFIRMED):
                raise conflict("state", "Only an application awaiting review or confirmed can be rejected.")
            previous = application.state
            released = release_occupants(application.pk)
            Application.objects.filter(pk=application.pk, state=previous).update(
                state=ApplicationState.REJECTED, rejected_at=Now(), rejected_by=actor, rejection_reason=reason
            )
            queue_email(
                Template.ACCOMMODATION_REJECTED,
                account=application.applicant,
                trigger="accommodation_rejected",
                correlation_id=correlation_id,
                purpose=application.ref,
            )
            audit.record(
                AuditAction.ACCOMMODATION_REJECTED,
                actor=actor,
                correlation_id=correlation_id,
                participant=application.applicant,
                target=("accommodation_application", application.ref),
                reason=reason,
                previous_status=previous,
                new_status=ApplicationState.REJECTED.value,
                metadata={"released": released},
            )
            return Decided(ref)

    return retry_on_conflict(attempt)
