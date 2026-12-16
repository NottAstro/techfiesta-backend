"""External signup, reapplication and the Admin decision (FR-TEAM-8–14; OD-12; I-1, I-12; Phase 2 Task 8).

- **Signup** stores the ID document privately (FR-SEC-1) and creates a `PENDING_OTP` external participant
  (FR-TEAM-8a, I-1) with an emailed signup OTP. Verifying it (shared with the NMIMS path) moves the account to
  `PENDING_APPROVAL`, which is what puts it in the Admin queue (FR-TEAM-8b).
- **Reapplication** (OD-12 b): a `REJECTED` applicant who resubmits with the same email and the account's
  current password returns to `PENDING_APPROVAL` with the new details and ID document; the email is already
  verified (FR-TEAM-8a). Earlier ID documents are kept, not deleted (IMP-08).
- **Decision** (FR-TEAM-11–14): an Admin approves or rejects, always with a reason (I-12). The account row is
  locked and must still be `PENDING_APPROVAL`, so concurrent decisions cannot both apply. Approval issues the
  Unique User ID and activates; rejection sets `REJECTED`. Each is audited with the acting Admin, decision,
  reason and time (FR-TEAM-14), and the applicant is emailed (FR-TEAM-12, FR-TEAM-13).
  AUD-30: the actor and target rows are locked in ascending primary-key order (actor FOR SHARE), then the
  acting Admin is re-read: one demoted, suspended or restricted while the request queued is refused 403, and
  the audit record carries the re-read role.
- **Sessions on activation** (OD-41): approval deletes every session of the applicant, so no session opened
  while the account was pending (a restricted session) survives into the active account; the applicant signs
  in again.
"""

from __future__ import annotations

from django.contrib.auth.hashers import check_password
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from .. import purge_hooks, storage, throttles
from ..identifiers import issue_unique_user_id
from ..integrity import violated_fields
from ..models import Account, AccountState, ParticipantType, Role
from ..passwords import DUMMY_PASSWORD_HASH, participant_of
from ..sessions import invalidate_account_sessions
from .actors import current_actor, lock_actor_and_target
from .signup import CONSENT_NOTICE_VERSION, otp_request_key, queue_signup_otp, taken_error


def _store_document(upload) -> str:
    extension = storage.validate_id_document(upload)
    return storage.store_id_document(upload, extension)


class ReapplicationRefused(Exception):  # deliberately not a ValueError: an AuditError must never read as this
    """The email is taken and the signup gets the ordinary email-taken refusal."""


def reapplication_candidate(email: str, password: str, *, source_address: str | None) -> Account | None:
    """The `REJECTED` external account this signup may take back (OD-12 b), or None for a new email.

    Raises `ReapplicationRefused` when the email is taken and the signup must get the ordinary
    email-taken refusal.
    The password check is a login-style guess, so (C-12 / OD-40, FR-RBAC-15) it is limited with the login
    keys (`account:{pk}`, per address) before checking; a refusal is counted on both and audited as
    `identity.login_failed` with `channel="reapplication"`. Every taken-email branch does one hash check
    (a dummy one when the account cannot reapply) and is counted alike, so neither timing nor the limit
    reveals who is `REJECTED`. An unavailable store fails closed (503), as at login.
    """
    address = source_address or "unknown"
    existing = Account.objects.filter(email__iexact=email).first()
    if existing is None:
        return None  # a brand-new email is never blocked by login failures from the same address (NAT)
    # AUD-04: both allowances are reserved atomically before the password check. A refusal keeps them (the
    # counted failure, C-12a: every taken-email branch alike); a valid password or an error refunds them.
    held = throttles.Reservations()
    try:
        held.reserve(throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ADDRESS), address)
        key = f"account:{existing.pk}"  # the key login uses (services/login.py)
        held.reserve(throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ACCOUNT), key)
        can_reapply = (
            existing.participant_type == ParticipantType.EXTERNAL and existing.state == AccountState.REJECTED
        )
        if can_reapply:
            valid = existing.check_password(password)
        else:
            check_password(
                password, DUMMY_PASSWORD_HASH
            )  # equal hashing work; the answer is the same refusal
            valid = False
        if valid:
            return existing
        held.keep()
    finally:
        held.refund()  # a no-op once kept
    audit.record(
        AuditAction.LOGIN_FAILED,
        actor=audit.ANONYMOUS,
        correlation_id=audit.new_correlation_id(),
        participant=participant_of(existing),
        target=("account", str(existing.pk)),
        source_address=source_address,
        metadata={
            "channel": "reapplication",
            "identifier_kind": "email",
            "outcome": "invalid_credentials" if can_reapply else "email_taken",
        },
    )
    raise ReapplicationRefused("email taken")


def signup_external(data: dict, *, source_address: str | None) -> Account:
    """Create the applicant (or take back a rejected one) with its stored ID document."""
    reference = _store_document(data["id_document"])
    try:
        with transaction.atomic():
            existing = data.get("reapplying")
            if existing is not None:
                return _reapply(existing, data, reference, source_address=source_address)
            return _create(data, reference, source_address=source_address)
    except IntegrityError as exc:  # a concurrent signup took the email after validation (same error as NMIMS)
        storage.delete_quietly(reference)
        fields = violated_fields(exc)
        if not fields:
            raise
        raise taken_error(fields) from exc
    except BaseException:
        storage.delete_quietly(reference)  # nothing committed refers to it
        raise


def _details(data: dict) -> dict:
    return {
        "full_name": data["name"],
        "mobile": data["phone"],
        "institution_name": data["institution"],
        "city": data["city"],
        "year_of_study": data["year"],
        "programme": data.get("program", ""),
        "consent_at": timezone.now(),
        "consent_version": CONSENT_NOTICE_VERSION,
    }


def _create(data: dict, reference: str, *, source_address) -> Account:
    correlation_id = audit.new_correlation_id()
    account = Account.objects.create_account(
        data["email"],
        password=data["password"],
        role=Role.PARTICIPANT,
        participant_type=ParticipantType.EXTERNAL,
        state=AccountState.PENDING_OTP,
        id_document_ref=reference,
        **_details(data),
    )
    audit.record(
        AuditAction.SIGNUP,
        actor=account,
        correlation_id=correlation_id,
        participant=account,
        target=("account", str(account.pk)),
        new_status=AccountState.PENDING_OTP,
        source_address=source_address,
        metadata={"participant_type": ParticipantType.EXTERNAL},
    )
    throttles.AttemptLimiter(throttles.OTP_REQUESTS_PER_ACCOUNT).consume(otp_request_key(account))
    queue_signup_otp(
        account, trigger="signup.external", correlation_id=correlation_id, source_address=source_address
    )
    return account


def _reapply(existing: Account, data: dict, reference: str, *, source_address) -> Account:
    locked = Account.objects.select_for_update().get(pk=existing.pk)
    purge_hooks.refuse_if_purged(locked)  # 4.15b PG-25
    if locked.state != AccountState.REJECTED:  # decided or reapplied meanwhile
        raise ApiError(
            ErrorCode.VALIDATION_FAILED,
            "The request is invalid.",
            status=400,
            errors={"email": "An account with this email already exists."},
        )
    previous_document = locked.id_document_ref
    for field, value in _details(data).items():
        setattr(locked, field, value)
    locked.id_document_ref = reference
    locked.state = AccountState.PENDING_APPROVAL
    locked.approved_by = None
    locked.approved_at = None
    locked.approval_reason = ""
    locked.save()
    audit.record(
        AuditAction.APPROVAL_REQUESTED,
        actor=locked,
        correlation_id=audit.new_correlation_id(),
        participant=locked,
        target=("account", str(locked.pk)),
        previous_status=AccountState.REJECTED,
        new_status=AccountState.PENDING_APPROVAL,
        source_address=source_address,
        metadata={"reapplication": True, "previous_document": previous_document},
    )
    return locked


def decide(
    account_id: int, *, approve: bool, reason: str, admin: Account, source_address: str | None
) -> Account:
    """Approve or reject a `PENDING_APPROVAL` external applicant (FR-TEAM-11–14)."""
    correlation_id = audit.new_correlation_id()
    with transaction.atomic():
        lock_actor_and_target(admin.pk, account_id)  # AUD-30: ascending pk order, actor FOR SHARE
        admin = current_actor(admin.pk, roles=frozenset({Role.ADMIN}))
        account = Account.objects.select_for_update().filter(pk=account_id).first()
        if account is None or account.participant_type != ParticipantType.EXTERNAL:
            raise ApiError(ErrorCode.NOT_FOUND, "There is no such external application.", status=404)
        purge_hooks.refuse_if_purged(account)  # 4.15b PG-25 (R-14)
        if account.state != AccountState.PENDING_APPROVAL:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                "This application is not awaiting a decision.",
                status=400,
                errors={"decision": f"The account is {account.state}."},
            )
        if approve:
            issue_unique_user_id(account)  # FR-TEAM-12, before the state that requires it (SD-17)
            account.state = AccountState.ACTIVE
            account.approved_by = admin
            account.approved_at = timezone.now()
            invalidate_account_sessions(account)  # OD-41: no pending-state session survives activation
            action, template = AuditAction.APPROVED, Template.EXTERNAL_APPROVED
        else:
            account.state = AccountState.REJECTED
            action, template = AuditAction.REJECTED, Template.EXTERNAL_REJECTED
        account.approval_reason = reason
        account.save(update_fields=["state", "approved_by", "approved_at", "approval_reason", "updated_at"])
        audit.record(
            action,
            actor=admin,
            correlation_id=correlation_id,
            participant=account,
            target=("account", str(account.pk)),
            reason=reason,
            previous_status=AccountState.PENDING_APPROVAL,
            new_status=account.state,
            source_address=source_address,
        )
        queue_email(
            template,
            account=account,
            trigger=f"approval.{action.split('.')[-1]}",
            correlation_id=correlation_id,
        )
    return account


def record_id_document_view(account: Account, *, admin: Account, source_address: str | None) -> None:
    """Audit an Admin's download of an applicant's ID document (audit finding 8): the acting Admin, the
    applicant and the time, by ids only (never the file name, its content or a link). Called in the download
    request, after the file is found and before it is returned; a failure here fails the request."""
    with transaction.atomic():
        audit.record(
            AuditAction.ID_DOCUMENT_VIEWED,
            actor=admin,
            correlation_id=audit.new_correlation_id(),
            participant=account,
            target=("account", str(account.pk)),
            source_address=source_address,
        )
