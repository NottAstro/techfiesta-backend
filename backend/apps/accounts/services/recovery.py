"""Restoring a taken-over participant account (ED-C4; owner decision of 17 December 2026).

The person proves who they are in person (an NMIMS student with the college ID card, an external one
with a government photo ID matched to the registration), then **one** Admin restores the account with a
written reason. Only the *type* of document is recorded, never its number or an image. Record:
`docs/phase-4/4.4R-ACCOUNT-RECOVERY-RECORD.md`.

One transaction: the active-Admin lock, the acting Admin re-read (AUD-30), the target row `FOR UPDATE` (the
lock `update_profile`, `confirm_change`, the password change and the reset take, so each sees the other's
result). Then every credential issued to the account is revoked (codes, reset tokens, queued credential
emails), pending email and SAP ID changes are retired, the password is made unusable, the new address is set,
`FORCE_PASSWORD_RESET` is set (which ends every session and writes the one audit row, carrying keyed
hashes of the old and new addresses, never the addresses), a reset code is queued
to the new address and a notice to the old one. The Admin sees no password, code or token.

Targets are `ACTIVE` participants only: staff recovery is out of scope (and covers self-use, refused first),
and a suspended account must not be recoverable (FR-TEAM-15n), so it is reinstated first. A purged or expired
account (a `.invalid` placeholder address) has nobody to restore it to.
"""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from .. import credentials, passwords, throttles
from ..admin_set import lock_admin_set
from ..email_domain import college_email_required, is_college_email
from ..integrity import violated_fields
from ..models import (
    Account,
    AccountState,
    OtpPurpose,
    ParticipantType,
    PendingProfileChange,
    Role,
    SecurityState,
)
from ..serializers import EMAIL_TAKEN
from .actors import current_actor

NMIMS_ID_CARD = "NMIMS_ID_CARD"
GOVERNMENT_PHOTO_ID = "GOVERNMENT_PHOTO_ID"
IDENTITY_DOCUMENTS = (NMIMS_ID_CARD, GOVERNMENT_PHOTO_ID)
DOCUMENT_FOR = {ParticipantType.NMIMS: NMIMS_ID_CARD, ParticipantType.EXTERNAL: GOVERNMENT_PHOTO_ID}
UNDELIVERABLE = ".invalid"  # RFC 2606: the placeholder of a purged or expired account

SELF_MESSAGE = "You cannot restore your own account."
NOT_PARTICIPANT = "Only a participant account can be restored here."
NOT_ACTIVE = "Only an active account can be restored. Reinstate a suspended account first."
NOTHING_TO_RESTORE = "This account's personal data has been removed, so it cannot be restored."
WRONG_DOCUMENT = {
    NMIMS_ID_CARD: "An NMIMS participant is checked against the college ID card.",
    GOVERNMENT_PHOTO_ID: "An external participant is checked against a government photo ID.",
}
SAME_EMAIL = "That is already the account's email address."
BAD_EMAIL = "That email address cannot be used."


def _refuse(field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors={field: message})


def _check_target(target: Account, email: str, identity_document: str) -> None:
    if target.role != Role.PARTICIPANT or target.participant_type == ParticipantType.STAFF:
        raise _refuse("account", NOT_PARTICIPANT)
    if target.email.endswith(UNDELIVERABLE):
        raise _refuse("account", NOTHING_TO_RESTORE)
    if target.state != AccountState.ACTIVE:
        raise _refuse("account", NOT_ACTIVE)
    required = DOCUMENT_FOR[target.participant_type]
    if identity_document != required:
        raise _refuse("identity_document", WRONG_DOCUMENT[required])
    if email.casefold() == target.email.casefold():
        raise _refuse("email", SAME_EMAIL)
    if target.participant_type == ParticipantType.NMIMS and not is_college_email(email):
        raise _refuse("email", college_email_required())  # D1: judged before the uniqueness check
    if email.endswith(UNDELIVERABLE):
        raise _refuse("email", BAD_EMAIL)


def restore(
    account_id: int,
    *,
    email: str,
    identity_document: str,
    reason: str,
    actor: Account,
    source_address: str | None,
) -> Account:
    """Give the account back to the person at `email`. The caller has been authorised as an Admin."""
    if account_id == actor.pk:
        raise ApiError(ErrorCode.FORBIDDEN, SELF_MESSAGE, status=403)
    email = email.strip().lower()
    with transaction.atomic():
        lock_admin_set()
        admin = current_actor(actor.pk, roles=frozenset({Role.ADMIN}))
        target = Account.objects.select_for_update().filter(pk=account_id).first()
        if target is None:
            raise ApiError(ErrorCode.NOT_FOUND, "There is no such account.", status=404)
        _check_target(target, email, identity_document)
        if Account.objects.exclude(pk=target.pk).filter(email__iexact=email).exists():
            raise _refuse("email", EMAIL_TAKEN)
        now = timezone.now()
        old_email = target.email
        correlation_id = audit.new_correlation_id()

        revoked = passwords.revoke_issued_credentials(target, now=now)
        retired = list(
            PendingProfileChange.objects.filter(account_id=target.pk, consumed_at__isnull=True).values_list(
                "pk", flat=True
            )
        )
        PendingProfileChange.objects.filter(pk__in=retired).update(consumed_at=now)
        passwords.discard_password(target)  # also invalidates a session written by a sign-in still in flight
        try:
            with transaction.atomic():  # a lost race for the address leaves the outer transaction usable
                target.email = email
                target.save(update_fields=["email", "updated_at"])
        except IntegrityError as exc:
            if "email" not in violated_fields(exc):
                raise
            raise _refuse("email", EMAIL_TAKEN) from None
        restored = passwords.set_security_state(  # ends every session and writes the audit row
            target,
            SecurityState.FORCE_PASSWORD_RESET,
            actor=admin,
            reason=reason,
            correlation_id=correlation_id,
            action=AuditAction.ACCOUNT_RECOVERED,
            source_address=source_address,
            metadata={
                "identity_document": identity_document,
                "old_email_hmac": credentials.email_fingerprint(old_email),
                "new_email_hmac": credentials.email_fingerprint(email),
                "revoked": revoked,
                "retired_pending_change_ids": retired,
            },
        )
        # After the two calls above, which cancel pending credential emails.
        queue_email(
            Template.RESET_OTP,
            account=restored,
            trigger="account.recovered",
            purpose=OtpPurpose.PASSWORD_RESET,
            correlation_id=correlation_id,
        )
        queue_email(
            Template.EMAIL_CHANGED,
            account=restored,
            recipient=old_email,
            trigger="account.recovered",
            correlation_id=correlation_id,
        )
    return restored


def consume_allowance(actor: Account) -> None:
    """Every attempt counts, refused ones included, which also bounds probing for taken addresses."""
    throttles.AttemptLimiter(throttles.ACCOUNT_RECOVERIES).consume(f"account:{actor.pk}").enforce()
