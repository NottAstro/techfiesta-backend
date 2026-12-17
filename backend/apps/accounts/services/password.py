"""Password change, reset and setup (SRS §6.2.3, §2.5.1; Phase 2 Task 9).

Every password is written by `passwords.write_password` (FR-RBAC-14s), which consumes the credentials passed
to it in the transaction that writes the hash, clears any security state, retires every other outstanding
credential, ends **all** sessions (TB-45), audits and queues the password-changed email (FR-TEAM-15h).

- **Change** (signed in; `current` + `next`, I-10). `FORCE_PASSWORD_RESET` is refused
  `PASSWORD_CHANGE_REQUIRED`: that state clears only through the emailed reset (OD-30 b). A wrong `current`
  is `INVALID_CREDENTIALS` on `field: "current"`, audited and limited per account (IMP-21).
- **Reset request** answers identically for every identifier, never faster than 500 ms (FR-TEAM-15i, TB-46),
  sends the OTP only to the registered email of an `ACTIVE` account whose temporary password has not lapsed
  (FR-TEAM-15c, 15n, I-2; FR-RBAC-14g, N-3: that needs a fresh issuance), is limited per
  account and per address (FR-TEAM-15l) and is audited with its outcome (FR-TEAM-15m).
- **Reset verify** returns a short-lived reset token without consuming the OTP (OD-32 a); unknown identifiers
  are counted and locked like accounts (SD-62).
- **Reset complete / setup**: a confirmation mismatch is `PASSWORD_MISMATCH` and consumes nothing
  (FR-TEAM-15d, IMP-25); a setup link works only while the account is `PENDING_PASSWORD_SETUP` (14d);
  success writes the password and does not sign in (FR-TEAM-15g, I-11). Rows are
  locked account first, token second, the same order as `write_password`.
"""

from __future__ import annotations

from django.db import transaction
from rest_framework.exceptions import Throttled

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from .. import credentials, throttles
from ..admin_set import lock_admin_set
from ..credentials import CredentialError, reset_eligible
from ..identifiers import kind_of, resolve
from ..models import Account, AccountState, OtpPurpose, SecurityState
from ..passwords import Mechanism, participant_of, password_problems, write_password

RESET = OtpPurpose.PASSWORD_RESET
RESET_REQUEST_MIN_SECONDS = 0.5  # TB-46: the floor on every reset-request response
RESET_REQUEST_MESSAGE = "If an account matches, a code has been sent to its registered email address."
WRONG_CURRENT = "That isn't your current password."
MISMATCH = "The passwords do not match."


def _account_key(account: Account | None, identifier: str) -> str:
    return f"account:{account.pk}" if account is not None else f"id:{throttles.normalise(identifier)}"


def _subject(account: Account | None) -> dict:
    if account is None:
        return {}
    return {"participant": participant_of(account), "target": ("account", str(account.pk))}


# --- Change (signed in) -------------------------------------------------------------------------------------


def change_password(account: Account, current: str, new: str, *, source_address: str | None) -> Account:
    """Change a signed-in account's password. The account row is locked first and the state and `current` are
    checked under that lock, so a concurrent reset or change that commits first is seen: a change checked
    against a password that has since been replaced is refused and overwrites nothing (Task 9 review)."""
    key = f"account:{account.pk}"
    # AUD-04: the allowance is reserved atomically before the check; a wrong `current` keeps it (the counted
    # failure), every other outcome (success, state refusals, errors) refunds it.
    reservation = throttles.AttemptLimiter(throttles.PASSWORD_CHANGE_FAILURES_PER_ACCOUNT).reserve(key)
    try:
        with transaction.atomic():
            locked = Account.objects.select_for_update().get(pk=account.pk)
            if locked.security_state == SecurityState.PENDING_PASSWORD_SETUP:  # 14d: only the setup link
                raise ApiError(
                    ErrorCode.PASSWORD_SETUP_PENDING, "Set up your password to sign in.", status=401
                )
            if locked.state == AccountState.SUSPENDED:
                raise ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "This account is not active.", status=403)
            if locked.security_state == SecurityState.FORCE_PASSWORD_RESET:  # OD-30 b
                raise ApiError(
                    ErrorCode.PASSWORD_CHANGE_REQUIRED,
                    "An Admin has required a password reset. Use the emailed reset to set a new password.",
                    status=403,
                )
            if credentials.temporary_password_lapsed(locked):  # N-3: only a fresh issuance clears it
                raise ApiError(
                    ErrorCode.TEMPORARY_PASSWORD_EXPIRED,
                    "This temporary password has expired. Ask an Admin to issue a new one.",
                    status=401,
                )
            if locked.check_password(current):
                # FR-RBAC-14i: a new password equal to the temporary one is refused inside `write_password`
                # (AUD-29), on the field named here.
                return write_password(
                    locked,
                    new,
                    mechanism=Mechanism.CHANGE,
                    actor=locked,
                    correlation_id=audit.new_correlation_id(),
                    source_address=source_address,
                    password_field="next",  # noqa: S106
                )
            reservation.settle()  # SR-4: a wrong `current` is a counted failure whatever happens next
    finally:
        reservation.refund()  # a no-op once settled
    # A wrong `current`: audited outside the lock's transaction, so the record always commits.
    audit.record(
        AuditAction.LOGIN_FAILED,
        actor=account,
        correlation_id=audit.new_correlation_id(),
        source_address=source_address,
        metadata={"outcome": "wrong_current_password"},
        **_subject(account),
    )
    raise ApiError(
        ErrorCode.INVALID_CREDENTIALS, WRONG_CURRENT, status=401, errors={"current": WRONG_CURRENT}
    )


# --- Reset (FR-TEAM-15) -------------------------------------------------------------------------------------


def _audit_request(
    account: Account | None, identifier: str, outcome: str, source_address, correlation_id=None
):
    audit.record(
        AuditAction.RESET_REQUESTED,
        actor=audit.ANONYMOUS,
        correlation_id=correlation_id or audit.new_correlation_id(),
        source_address=source_address,
        metadata={"identifier_kind": kind_of(identifier), "outcome": outcome},
        **_subject(account),
    )


def request_reset(identifier: str, *, source_address: str | None) -> None:
    """Begin a reset. Returns normally for every identifier (the caller answers identically); 429 alike."""
    identifier = str(identifier or "").strip()
    account = resolve(identifier)
    try:
        throttles.AttemptLimiter(throttles.RESET_REQUESTS_PER_ADDRESS).consume(
            source_address or "unknown"
        ).enforce()
        throttles.AttemptLimiter(throttles.RESET_REQUESTS_PER_ACCOUNT).consume(
            _account_key(account, identifier)
        ).enforce()
    except Throttled:
        _audit_request(account, identifier, "rate_limited", source_address)
        raise
    if account is None:
        _audit_request(None, identifier, "no_account", source_address)
        return
    if not reset_eligible(account):  # FR-TEAM-15n, IMP-20; refused internally, same response (I-2)
        _audit_request(account, identifier, "not_eligible", source_address)
        return
    otp_requests = throttles.AttemptLimiter(throttles.OTP_REQUESTS_PER_ACCOUNT)
    if not otp_requests.consume(f"account:{account.pk}").allowed:  # IMP-19: silently, same response
        _audit_request(account, identifier, "otp_limit", source_address)
        return
    correlation_id = audit.new_correlation_id()
    with transaction.atomic():
        # C-10 / OD-36: lock the account (no advisory lock: a reset cannot change Admin membership) and
        # re-check eligibility, so a suspension committed since the unlocked read queues nothing.
        locked = Account.objects.select_for_update().get(pk=account.pk)
        if not reset_eligible(locked):
            _audit_request(account, identifier, "not_eligible", source_address, correlation_id)
            return
        queue_email(  # to the REGISTERED address only (FR-TEAM-15c); minted by the worker (TB-47)
            Template.RESET_OTP,
            account=locked,
            trigger="reset.request",
            purpose=RESET,
            correlation_id=correlation_id,
        )
        _audit_request(account, identifier, "otp_sent", source_address, correlation_id)
        audit.record(
            AuditAction.OTP_ISSUED,
            actor=audit.ANONYMOUS,
            correlation_id=correlation_id,
            source_address=source_address,
            metadata={"purpose": str(RESET)},
            **_subject(account),
        )


def verify_reset(identifier: str, code: str, *, source_address: str | None):
    """Check the reset OTP (not consumed, OD-32 a) and issue a reset token. Every attempt is audited."""
    identifier = str(identifier or "").strip()
    account = resolve(identifier)

    def attempt(outcome: str) -> None:
        audit.record(
            AuditAction.RESET_VERIFY_ATTEMPT,
            actor=audit.ANONYMOUS,
            correlation_id=audit.new_correlation_id(),
            source_address=source_address,
            metadata={"identifier_kind": kind_of(identifier), "outcome": outcome},
            **_subject(account),
        )

    try:
        otp = credentials.check_otp(
            account, identifier, RESET, code, source_address=source_address, consume=False
        )
    except CredentialError as refused:
        attempt(str(refused.code))
        raise
    except Throttled:
        attempt("rate_limited")
        raise
    try:
        # AUD-28: eligibility (e.g. a reset OTP issued before the Admin issued a setup link, IMP-20) and the
        # OTP's liveness are decided under the account and OTP locks, in the same transaction as the token.
        token, expires_at = credentials.issue_reset_token(account.pk, otp.pk)
    except credentials.ResetNotIssued as refused:
        attempt(refused.reason)
        raise CredentialError(ErrorCode.OTP_INVALID, "The code is incorrect.", field="otp") from None
    attempt("success")
    return token, expires_at


def _check_new_password(new: str, confirm: str) -> None:
    """FR-TEAM-15d / 15e, checked before any token is touched (IMP-25)."""
    if new != confirm:
        raise ApiError(
            ErrorCode.PASSWORD_MISMATCH, MISMATCH, status=400, errors={"new_password_confirm": MISMATCH}
        )
    problems = password_problems(new)
    if problems:
        raise ApiError(
            ErrorCode.VALIDATION_FAILED, problems[0], status=400, errors={"new_password": problems[0]}
        )


def _counted(source_address: str | None, fn):
    """Run a token-consuming step; a refused token counts against the per-address limit (IMP-17). The count is
    reserved before the step (AUD-04) and refunded unless the token was refused."""
    where = source_address or "unknown"
    reservation = throttles.AttemptLimiter(throttles.CREDENTIAL_FAILURES_PER_ADDRESS).reserve(where)
    try:
        return fn()
    except CredentialError:
        reservation.settle()
        raise
    finally:
        reservation.refund()  # a no-op once settled


def complete_reset(token: str, new: str, confirm: str, *, source_address: str | None) -> Account:
    _check_new_password(new, confirm)

    def consume() -> Account:
        invalid = CredentialError(
            ErrorCode.RESET_TOKEN_INVALID, "This reset link is not valid.", field="reset_token"
        )
        account_id = credentials.reset_token_account_id(token)
        if account_id is None:
            raise invalid
        with transaction.atomic():
            account = Account.objects.select_for_update().get(pk=account_id)  # account first, token second
            row = credentials.find_reset_token(token)
            if not reset_eligible(
                account
            ):  # IMP-26 (suspended meanwhile); IMP-20 (setup link issued meanwhile)
                raise invalid
            return write_password(
                account,
                new,
                mechanism=Mechanism.RESET,
                actor=account,
                consume=[row],  # with it, the live reset OTP is consumed (OD-32 a)
                correlation_id=audit.new_correlation_id(),
                source_address=source_address,
                password_field="new_password",  # noqa: S106
            )

    return _counted(source_address, consume)


# --- Setup link (FR-RBAC-14a–14d) ---------------------------------------------------------------------------


def complete_setup(token: str, new: str, confirm: str, *, source_address: str | None) -> Account:
    _check_new_password(new, confirm)

    def consume() -> Account:
        invalid = CredentialError(
            ErrorCode.SETUP_TOKEN_INVALID, "This setup link is not valid.", field="setup_token"
        )
        account_id = credentials.setup_token_account_id(token)
        if account_id is None:
            raise invalid
        correlation_id = audit.new_correlation_id()
        with transaction.atomic():
            lock_admin_set()  # Task 10 D-2: a pending Admin becomes an active one; first lock, before rows
            account = Account.objects.select_for_update().get(pk=account_id)
            row = credentials.find_setup_token(token)
            if (
                account.state != AccountState.ACTIVE  # IMP-26
                or account.security_state != SecurityState.PENDING_PASSWORD_SETUP  # FR-RBAC-14d
            ):
                raise invalid
            audit.record(
                AuditAction.SETUP_LINK_CONSUMED,
                actor=account,
                correlation_id=correlation_id,
                source_address=source_address,
                **_subject(account),
            )
            return write_password(
                account,
                new,
                mechanism=Mechanism.SETUP,
                actor=account,
                consume=[row],
                correlation_id=correlation_id,
                source_address=source_address,
            )

    return _counted(source_address, consume)
