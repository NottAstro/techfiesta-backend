"""Signup and email verification (FR-TEAM-2–7, FR-TEAM-8a, FR-TEAM-17; NFR-SEC-9; TB-64; Phase 2 Task 7).

- NMIMS signup creates a `PENDING_OTP` participant and emails a signup OTP to the college address (FR-TEAM-4).
  Consent is recorded with its time and notice version (NFR-PRIV-2, TB-64).
- Verification checks the OTP (purpose `SIGNUP_VERIFICATION` only, FR-TEAM-15j) and activates: an NMIMS
  account becomes `ACTIVE` with its Unique User ID (FR-TEAM-4, FR-TEAM-17); an external account moves to
  `PENDING_APPROVAL` and joins the Admin queue (FR-TEAM-8a, Task 8).
- **Sessions on activation** (OD-41): activating an NMIMS account deletes every session of the account, so no
  session opened while it was pending (a restricted session) survives; the user signs in again.
- A resend answers identically whether or not the email belongs to an account awaiting verification, and is
  limited per account (NFR-SEC-9, FR-TEAM-6).
"""

from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from .. import credentials, hooks, throttles
from ..identifiers import issue_unique_user_id
from ..integrity import violated_fields
from ..models import Account, AccountState, EmailOtp, OtpPurpose, ParticipantType, Role
from ..retention import EXPIRED_SIGNUP_DOMAIN
from ..serializers import EMAIL_TAKEN, SAP_TAKEN
from ..sessions import invalidate_account_sessions

# The version of the data-collection notice the applicant consented to (TB-64). Raise it whenever the notice
# shown by the signup form changes, so each account records which text it agreed to.
CONSENT_NOTICE_VERSION = "2026-12-v1"
SIGNUP = OtpPurpose.SIGNUP_VERIFICATION


def otp_request_key(account: Account | None, email: str = "") -> str:
    """One OTP-request counter per account; an unknown email gets a counter of its own (identical
    behaviour)."""
    return f"account:{account.pk}" if account is not None else f"email:{throttles.normalise(email)}"


def queue_signup_otp(
    account: Account, *, trigger: str, correlation_id: uuid.UUID, source_address=None
) -> None:
    queue_email(
        Template.SIGNUP_OTP, account=account, trigger=trigger, purpose=SIGNUP, correlation_id=correlation_id
    )
    audit.record(
        AuditAction.OTP_ISSUED,
        actor=account,
        correlation_id=correlation_id,
        participant=account,
        target=("account", str(account.pk)),
        source_address=source_address,
        metadata={"purpose": str(SIGNUP)},
    )


def signup_nmims(data: dict, *, source_address: str | None) -> Account:
    """Create the NMIMS applicant in `PENDING_OTP` and queue the OTP email, in one transaction (FR-TEAM-4)."""
    correlation_id = audit.new_correlation_id()
    try:
        with transaction.atomic():
            account = Account.objects.create_account(
                data["email"],
                password=data["password"],
                role=Role.PARTICIPANT,
                participant_type=ParticipantType.NMIMS,
                state=AccountState.PENDING_OTP,
                full_name=data["name"],
                sap_id=data["sap"],
                mobile=data["phone"],
                campus=data["campus"],
                campus_other=data.get("campus_other", ""),  # OD-14: "Other" with a typed name
                programme=data.get("program", ""),
                year_of_study=data["year"],
                consent_at=timezone.now(),
                consent_version=CONSENT_NOTICE_VERSION,
            )
            audit.record(
                AuditAction.SIGNUP,
                actor=account,
                correlation_id=correlation_id,
                participant=account,
                target=("account", str(account.pk)),
                new_status=AccountState.PENDING_OTP,
                source_address=source_address,
                metadata={"participant_type": ParticipantType.NMIMS},
            )
            throttles.AttemptLimiter(throttles.OTP_REQUESTS_PER_ACCOUNT).consume(otp_request_key(account))
            queue_signup_otp(
                account, trigger="signup.nmims", correlation_id=correlation_id, source_address=source_address
            )
    except IntegrityError as exc:  # a concurrent signup took the email or SAP ID after validation
        fields = violated_fields(exc)
        if not fields:
            raise  # not a taken email or SAP ID: an unrelated fault is not reported as one (R7)
        raise taken_error(fields) from exc
    return account


def taken_error(fields: set[str]) -> ApiError:
    """The 400 field error for a concurrent duplicate (`violated_fields` names the fields)."""
    errors = {}
    if "email" in fields:
        errors["email"] = EMAIL_TAKEN
    if "sap" in fields:
        errors["sap"] = SAP_TAKEN
    return ApiError(ErrorCode.VALIDATION_FAILED, "The request is invalid.", status=400, errors=errors)


def verify_signup_otp(email: str, code: str, *, source_address: str | None) -> Account:
    """Check a signup OTP and activate the account. Wrong, expired or mismatched codes are refused (§15.5)."""
    email = str(email).strip()
    account = Account.objects.filter(email__iexact=email).first()
    # SD-62: an unknown email is counted and locked exactly like a known one; failures commit before refusal.
    otp = credentials.check_otp(account, email, SIGNUP, code, source_address=source_address, consume=False)
    correlation_id = audit.new_correlation_id()
    with transaction.atomic():
        locked = Account.objects.select_for_update().get(pk=account.pk)
        if not EmailOtp.objects.filter(pk=otp.pk, consumed_at__isnull=True).update(
            consumed_at=timezone.now()
        ):
            raise credentials.CredentialError(ErrorCode.OTP_INVALID, "The code is incorrect.", field="otp")
        if locked.state != AccountState.PENDING_OTP:  # cannot normally happen: a live signup OTP implies it
            raise credentials.CredentialError(ErrorCode.OTP_INVALID, "The code is incorrect.", field="otp")
        if locked.participant_type == ParticipantType.EXTERNAL:
            new_state = AccountState.PENDING_APPROVAL  # FR-TEAM-8a: both gates; approval next (Task 8)
        else:
            issue_unique_user_id(locked)  # FR-TEAM-17, before the state that requires it (SD-17)
            new_state = AccountState.ACTIVE
            invalidate_account_sessions(locked)  # OD-41: pending-state sessions end at activation
        locked.state = new_state
        locked.save(update_fields=["state", "updated_at"])
        audit.record(
            AuditAction.OTP_VERIFIED,
            actor=locked,
            correlation_id=correlation_id,
            participant=locked,
            target=("account", str(locked.pk)),
            previous_status=AccountState.PENDING_OTP,
            new_status=new_state,
            source_address=source_address,
            metadata={"purpose": str(SIGNUP)},
        )
        if new_state == AccountState.ACTIVE:
            # 4.6c1 TM-17 (ED-07): a team slot holding this SAP ID is bound in this transaction.
            hooks.run_sap_acquired(account=locked, correlation_id=correlation_id, cause=hooks.ACTIVATION)
        if new_state == AccountState.PENDING_APPROVAL:
            audit.record(
                AuditAction.APPROVAL_REQUESTED,
                actor=locked,
                correlation_id=correlation_id,
                participant=locked,
                target=("account", str(locked.pk)),
                source_address=source_address,
            )
    return locked


def resend_signup_otp(email: str, *, source_address: str | None) -> None:
    """FR-TEAM-6: a fresh OTP for a `PENDING_OTP` account; the same answer for any other email."""
    email = str(email).strip()
    account = (
        Account.objects.filter(email__iexact=email, state=AccountState.PENDING_OTP)
        .exclude(email__endswith=EXPIRED_SIGNUP_DOMAIN)  # N-5: an expired signup is nobody's any more
        .first()
    )
    limiter = throttles.AttemptLimiter(throttles.OTP_REQUESTS_PER_ACCOUNT)
    # The visible limit is counted by normalised email for every caller, so the 429 arrives on the same
    # attempt whether or not the email has an account (no PENDING_OTP oracle).
    limiter.consume(f"resend:{throttles.normalise(email)}").enforce()
    if account is None:
        return
    # The per-account OTP budget (which the signup's own issue already used) applies silently: over budget,
    # no email is queued but the answer is the usual one (IMP-19, as the reset request).
    if not limiter.consume(otp_request_key(account)).allowed:
        return
    with transaction.atomic():
        queue_signup_otp(
            account,
            trigger="signup.resend",
            correlation_id=audit.new_correlation_id(),
            source_address=source_address,
        )
