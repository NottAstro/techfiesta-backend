"""The only code that writes a password or changes `security_state` (Phase 2 Task 6).

FR-RBAC-14s / AT-ACC-51: a restriction clears only together with a new password hash, in one transaction.
`write_password` is the single path that clears `security_state`; `set_security_state` is the single path that
sets a restriction; `issue_temporary_password` writes the one-time password and sets `MUST_CHANGE_PASSWORD`. A
test walks the source tree to prove no other module assigns `security_state` or calls `set_password`.

`write_password`, in one transaction (FR-RBAC-14b, FR-DATA-27, FR-RBAC-14t, NFR-SEC-2, TB-45, FR-TEAM-15h):
1. locks the account and writes the Argon2 hash (NFR-SEC-1) and `password_changed_at`;
2. clears `security_state` to `NONE`;
3. consumes the credentials the caller passed (a setup token, or a reset token and its OTP); a credential that
   was consumed meanwhile makes the whole write fail, so a token works exactly once;
4. retires every other outstanding credential of the account (live setup links and temporary passwords are
   superseded, live reset tokens and reset OTPs consumed), so nothing issued before the change still works;
5. deletes **all** of the account's sessions, the current one included (TB-45);
6. audits the change (and the cleared state) and queues the password-changed email.

Leaving `PENDING_PASSWORD_SETUP` (FR-RBAC-14d): `write_password` releases it only with `Mechanism.SETUP` and
raises for any other mechanism; `set_security_state` never moves an account out of it;
`issue_temporary_password` (reached only through `staff_credentials.issue_credentials`, under the active-Admin
advisory lock) may replace a pending setup link with a temporary password (FR-RBAC-14a, 14e; Task 9
behaviour). That last reading is pending explicit owner confirmation. Pending setup-link and reset-OTP emails
are cancelled wherever a password or state is written (F1).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from enum import StrEnum

from django.contrib.auth.hashers import check_password, make_password
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.notifications.service import cancel_pending_credential_emails, queue_email
from apps.notifications.templates import Template

from . import credentials
from .integrity import is_setup_token_hash_collision
from .models import (
    Account,
    CredentialKind,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PasswordResetToken,
    Role,
    SecurityState,
)
from .sessions import invalidate_account_sessions

MIN_PASSWORD_LENGTH = 8  # FR-TEAM-3, FR-TEAM-15e; no other complexity rule (I-9)
RESTRICTIONS = frozenset(
    {
        SecurityState.PENDING_PASSWORD_SETUP,
        SecurityState.MUST_CHANGE_PASSWORD,
        SecurityState.FORCE_PASSWORD_RESET,
    }
)
# A hash of a throwaway password, checked when there is no real hash to check, so a refusal costs the same
# hashing work as a real attempt (login and reapplication enumeration timing).
DUMMY_PASSWORD_HASH = make_password("techfiesta-dummy-password-for-equal-timing")
NEW_EQUALS_TEMPORARY = "Choose a password different from your temporary password."
# Pending emails that a new password or a new security state makes pointless (F1, R4).
_PENDING_EMAILS_ENDED = (Template.STAFF_SETUP_LINK, Template.RESET_OTP)


class Mechanism(StrEnum):
    CHANGE = "change"  # signed in, with the current password
    RESET = "reset"  # emailed OTP + reset token (FR-TEAM-15)
    SETUP = "setup"  # staff setup link (FR-RBAC-14b)


class CredentialAlreadyUsed(ApiError):
    def __init__(self) -> None:
        super().__init__(ErrorCode.VALIDATION_FAILED, "This link or code has already been used.", status=400)


def destroy_password(account_id: int) -> None:
    """4.15b: leave an unpurged account with no usable password, for the purge (the only writer of a hash)."""
    Account.objects.filter(pk=account_id, personal_data_purged_at__isnull=True).update(
        password=make_password(None)
    )


def participant_of(account: Account) -> Account | None:
    """The audit `participant` column names participant accounts only; staff are referenced by `target`."""
    return account if account.role == Role.PARTICIPANT else None


def password_problems(raw: object) -> list[str]:
    if not isinstance(raw, str) or len(raw) < MIN_PASSWORD_LENGTH:
        return [f"Use at least {MIN_PASSWORD_LENGTH} characters."]
    return []


def write_password(
    account: Account,
    raw: str,
    *,
    mechanism: Mechanism,
    actor,
    correlation_id: uuid.UUID,
    consume: Sequence[CredentialSetupToken | PasswordResetToken | EmailOtp] = (),
    source_address: str | None = None,
    password_field: str = "password",  # noqa: S107  (the name of a request field)
) -> Account:
    """Write a new password and clear any restriction, consuming `consume` in the same transaction.

    AUD-29 (FR-RBAC-14i): while the account is `MUST_CHANGE_PASSWORD`, a new password equal to the current
    (temporary) one is refused 400 `VALIDATION_FAILED` on `password_field` (the caller's name for the field),
    before anything is written, so the transaction rolls back and a reset token or OTP stays usable. The
    comparison is a hash check against the stored hash, without rehashing."""
    problems = password_problems(raw)
    if problems:
        raise ApiError(ErrorCode.VALIDATION_FAILED, problems[0], status=400, errors={"password": problems[0]})
    mechanism = Mechanism(mechanism)
    now = timezone.now()
    with transaction.atomic():
        locked = Account.objects.select_for_update().get(pk=account.pk)
        previous_state = locked.security_state
        if previous_state == SecurityState.PENDING_PASSWORD_SETUP and mechanism != Mechanism.SETUP:
            raise ValueError("An account awaiting password setup is released only by its setup link (14d).")
        if previous_state == SecurityState.MUST_CHANGE_PASSWORD and check_password(raw, locked.password):
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                NEW_EQUALS_TEMPORARY,
                status=400,
                errors={password_field: NEW_EQUALS_TEMPORARY},
            )
        cancel_pending_credential_emails(locked, templates=_PENDING_EMAILS_ENDED)
        locked.set_password(raw)
        locked.password_changed_at = now
        locked.security_state = SecurityState.NONE
        if previous_state != SecurityState.NONE:
            locked.security_state_set_at = now
            locked.security_state_set_by = actor if isinstance(actor, Account) else None
        locked.save(
            update_fields=[
                "password",
                "password_changed_at",
                "security_state",
                "security_state_set_at",
                "security_state_set_by",
                "updated_at",
            ]
        )
        for credential in consume:
            if (
                type(credential)
                .objects.filter(pk=credential.pk, consumed_at__isnull=True)
                .update(consumed_at=now)
                != 1
            ):
                raise CredentialAlreadyUsed
        CredentialSetupToken.objects.filter(
            account_id=locked.pk, consumed_at__isnull=True, superseded_at__isnull=True
        ).update(superseded_at=now)
        PasswordResetToken.objects.filter(account_id=locked.pk, consumed_at__isnull=True).update(
            consumed_at=now
        )
        EmailOtp.objects.filter(
            account_id=locked.pk, purpose=OtpPurpose.PASSWORD_RESET, consumed_at__isnull=True
        ).update(consumed_at=now)
        invalidate_account_sessions(locked)  # every session, the current one included (TB-45)

        audit.record(
            AuditAction.PASSWORD_CHANGED,
            actor=actor,
            correlation_id=correlation_id,
            participant=participant_of(locked),
            target=("account", str(locked.pk)),
            source_address=source_address,
            metadata={"mechanism": str(mechanism)},
        )
        if previous_state != SecurityState.NONE:
            audit.record(
                AuditAction.SECURITY_STATE_CLEARED,
                actor=actor,
                correlation_id=correlation_id,
                participant=participant_of(locked),
                target=("account", str(locked.pk)),
                previous_status=previous_state,
                new_status=SecurityState.NONE,
                source_address=source_address,
            )
        queue_email(
            Template.PASSWORD_CHANGED,
            account=locked,
            trigger=f"password.{mechanism}",
            correlation_id=correlation_id,
        )
    return locked


def revoke_issued_credentials(account: Account, *, now=None) -> list[str]:
    """D-11 (Task 10): in the suspension transaction, revoke every credential **issued** to the account.

    Supersedes live setup links and temporary-password records; consumes live reset tokens and every live OTP.
    When a live temporary password existed, the account's password **is** that temporary password, so retiring
    its record is not enough (login would then find no record and skip the expiry check): the password itself
    is made unusable here, in the only module that writes passwords (FR-RBAC-14s). A password the user chose
    is not an issued credential and is kept. The security state is not touched: suspension is an account-state
    change, and a restriction clears only with a new password. Returns the kinds revoked (never a value), for
    the audit record. Every pending credential email of the account is cancelled, whatever was live (F1). The
    caller holds the account row lock.
    """
    now = now or timezone.now()
    cancel_pending_credential_emails(account)
    live_setup = CredentialSetupToken.objects.filter(
        account_id=account.pk, consumed_at__isnull=True, superseded_at__isnull=True
    )
    kinds = set(live_setup.values_list("kind", flat=True))
    revoked: list[str] = []
    if kinds:
        live_setup.update(superseded_at=now)
    if CredentialKind.SETUP_LINK in kinds:
        revoked.append("setup_link")
    if CredentialKind.TEMPORARY_PASSWORD in kinds:
        account.set_unusable_password()
        account.save(update_fields=["password", "updated_at"])
        revoked.append("temporary_password")
    if PasswordResetToken.objects.filter(account_id=account.pk, consumed_at__isnull=True).update(
        consumed_at=now
    ):
        revoked.append("reset_token")
    if EmailOtp.objects.filter(account_id=account.pk, consumed_at__isnull=True).update(consumed_at=now):
        revoked.append("otp")
    return revoked


def discard_password(account: Account) -> None:
    """An unusable password: N-5 (an expired signup) and ED-C4 (a recovered account, whose previous holder may
    know it). The caller holds the account row lock."""
    account.set_unusable_password()
    account.save(update_fields=["password", "updated_at"])


def set_security_state(
    account: Account,
    state: SecurityState,
    *,
    actor,
    reason: str,
    correlation_id: uuid.UUID,
    action: AuditAction = AuditAction.SECURITY_STATE_SET,
    source_address: str | None = None,
    metadata: dict | None = None,
) -> Account:
    """Set a restriction and end every session. Never `NONE`, which clears only with a password (14s)."""
    state = SecurityState(state)
    if state not in RESTRICTIONS:
        raise ValueError("A security state is cleared only by writing a new password (FR-RBAC-14s).")
    with transaction.atomic():
        locked = Account.objects.select_for_update().get(pk=account.pk)
        previous = locked.security_state
        if previous == SecurityState.PENDING_PASSWORD_SETUP and state != previous:
            raise ValueError(
                "An account awaiting password setup keeps that state until its setup link is used."
            )
        cancel_pending_credential_emails(locked, templates=_PENDING_EMAILS_ENDED)
        locked.security_state = state
        locked.security_state_set_at = timezone.now()
        locked.security_state_set_by = actor if isinstance(actor, Account) else None
        locked.save(
            update_fields=["security_state", "security_state_set_at", "security_state_set_by", "updated_at"]
        )
        invalidate_account_sessions(locked)  # FR-RBAC-14t: the next request of any session is refused
        audit.record(
            action,
            actor=actor,
            correlation_id=correlation_id,
            participant=participant_of(locked),
            target=("account", str(locked.pk)),
            reason=reason,
            previous_status=previous,
            new_status=state,
            source_address=source_address,
            metadata=metadata,
        )
    return locked


def issue_temporary_password(
    account: Account, *, issued_by: Account, correlation_id: uuid.UUID, source_address: str | None = None
) -> tuple[str, CredentialSetupToken]:
    """Issue a system-generated temporary password to a staff account (FR-RBAC-14e–14i; I-6).

    Returns the value **once**: it is never stored, logged or audited (FR-RBAC-14h). The account must change
    it (`MUST_CHANGE_PASSWORD`, FR-RBAC-14i), and every existing session ends (FR-RBAC-14t).
    """
    if account.participant_type != ParticipantType.STAFF:
        raise ValueError("Temporary passwords are issued to staff accounts only (I-6).")
    for _ in range(3):  # a repeated value violates the UNIQUE hash: draw again (FR-RBAC-14f)
        password = credentials.new_temporary_password()
        try:
            with transaction.atomic():
                locked = Account.objects.select_for_update().get(pk=account.pk)
                cancel_pending_credential_emails(locked, templates=_PENDING_EMAILS_ENDED)
                record = credentials.record_temporary_password(locked, password, issued_by=issued_by)
                previous = locked.security_state
                locked.set_password(password)
                locked.security_state = SecurityState.MUST_CHANGE_PASSWORD
                locked.security_state_set_at = timezone.now()
                locked.security_state_set_by = issued_by
                locked.save(
                    update_fields=[
                        "password",
                        "security_state",
                        "security_state_set_at",
                        "security_state_set_by",
                        "updated_at",
                    ]
                )
                invalidate_account_sessions(locked)
                audit.record(
                    AuditAction.TEMPORARY_PASSWORD_ISSUED,
                    actor=issued_by,
                    correlation_id=correlation_id,
                    participant=participant_of(locked),
                    target=("account", str(locked.pk)),
                    previous_status=previous,
                    new_status=SecurityState.MUST_CHANGE_PASSWORD,
                    source_address=source_address,
                    metadata={"expires_at": record.expires_at.isoformat()},
                )
                return password, record
        except IntegrityError as exc:
            if not is_setup_token_hash_collision(exc):
                raise
            continue
    raise RuntimeError("Could not draw a unique temporary password.")
