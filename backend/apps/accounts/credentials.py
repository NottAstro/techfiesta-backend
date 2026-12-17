"""Credentials: email OTPs, setup links, reset tokens and temporary-password records (Phase 2 Task 6).

FR-DATA-25 / FR-DATA-29 (stored only as hashes), FR-DATA-26 / FR-DATA-30 (one live credential; a new one
supersedes), FR-DATA-27 (reset token single-use, short-lived), NFR-SEC-9 / FR-TEAM-15j / FR-TEAM-15k (OTP
single-use, configurable expiry, purposes not interchangeable, cooling-off lock), FR-RBAC-14b / 14c (setup
link single-use, configurable expiry, reissue invalidates), TB-47 (OTPs and setup tokens are minted in the
email worker), TB-54 (sizes).

- **Randomness:** every value comes from `secrets` (FR-RBAC-14e).
- **Storage:** HMAC-SHA256 under `CREDENTIAL_HMAC_KEY`, a secret held only in the environment (NFR-SEC-4). An
  OTP's hash binds the account and the purpose, so a code is meaningless for any other account or purpose;
  token hashes bind their kind. Comparisons use `hmac.compare_digest`.
- **Consumption** of setup and reset tokens happens in `passwords.write_password`, in the transaction that
  writes the password hash (FR-RBAC-14b, FR-DATA-27); this module only finds and locks them.
- **Failures are recorded before the refusal is raised**, outside any rollback, so a wrong OTP always counts.
- **Durable lockout (SD-98):** `EmailOtp.attempt_count` / `last_failed_at` repeat the Redis failure run on the
  row, with the same sliding window; at the maximum inside the cooldown `verify_otp` refuses without comparing
  (`OTP_INVALID`, never 429) and `issue_otp` carries the run to the replacement row.
- **B-01:** a wrong guess matching a live code of another purpose burns it (`OTP_PURPOSE_MISMATCH`).
- **AUD-28:** `issue_reset_token` decides eligibility and the OTP's liveness under the locks.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import Throttled

from apps.core.errors import ApiError, ErrorCode
from apps.festival.service import current_settings
from apps.notifications.models import EmailLog
from apps.notifications.service import CredentialNotCurrent
from apps.notifications.templates import Template

from .models import (
    Account,
    AccountState,
    CredentialKind,
    CredentialSetupToken,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PasswordResetToken,
    PendingProfileChange,
    ProfileField,
    SecurityState,
)
from .throttles import (
    CREDENTIAL_FAILURES_PER_ADDRESS,
    AttemptLimiter,
    OtpLockout,
    RateLimitStoreUnavailable,
)

OTP_DIGITS = 6  # TB-54 code constant
TOKEN_BYTES = 32  # setup and reset tokens (TB-54 code constant)
TEMPORARY_PASSWORD_LENGTH = 16  # TB-54 code constant: 16 x log2(56) ≈ 93 bits
# 56 characters with no look-alikes: no I, O, l, o, 0 or 1.
TEMPORARY_PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789"  # noqa: S105


class CredentialError(ApiError):
    """A refused credential (400, TB-41); the code says which (§15.5)."""

    def __init__(self, code: ErrorCode, message: str, *, field: str | None = None) -> None:
        super().__init__(code, message, status=400, errors={field: message} if field else None)


# --- Hashing -----------------------------------------------------------------------------------------------


def _key() -> bytes:
    key = settings.CREDENTIAL_HMAC_KEY
    if not key:
        raise ImproperlyConfigured(
            "TF_CREDENTIAL_HMAC_KEY is not set: credentials cannot be issued or checked."
        )
    return key.encode()


def _hmac(message: str) -> str:
    return hmac.new(_key(), message.encode(), hashlib.sha256).hexdigest()


def otp_hash(account_id: int, purpose: str, code: str) -> str:
    return _hmac(f"otp:{account_id}:{purpose}:{code}")


def token_hash(kind: str, token: str) -> str:
    return _hmac(f"{kind}:{token}")


def email_fingerprint(address: str) -> str:
    """A keyed hash of an email address for an audit record: a known address can be checked against it, and it
    cannot be read back or guessed without the key."""
    return _hmac(f"audit-email:{address.strip().lower()}")


def _now(now: datetime | None) -> datetime:
    return now or timezone.now()


def reset_eligible(account) -> bool:
    """FR-TEAM-15n refuses resets by account state; IMP-20 (owner decision, Task 9 review) also refuses an
    account still `PENDING_PASSWORD_SETUP`: until its setup link is used it holds that state (FR-RBAC-14d), so
    it must not be able to set a password any other way. The Admin reissues the link instead."""
    return (
        account.state == AccountState.ACTIVE
        and account.security_state != SecurityState.PENDING_PASSWORD_SETUP
        and account.personal_data_purged_at is None  # 4.15b PG-25
        and not temporary_password_lapsed(account)
    )


def temporary_password_lapsed(account, *, now=None) -> bool:
    """N-3 (owner decision of 17 December 2026), FR-RBAC-14g: the account's password is still an issued
    temporary one whose window has ended, so "the account must then require a fresh issuance": neither a
    self-service reset nor a password change clears it. Judged on the newest temporary-password record,
    superseded or not (a suspension revokes it but does not make it any younger)."""
    record = (
        CredentialSetupToken.objects.filter(account_id=account.pk, kind=CredentialKind.TEMPORARY_PASSWORD)
        .order_by("-created_at", "-pk")
        .first()
    )
    if record is None or record.consumed_at is not None or record.expires_at > _now(now):
        return False
    changed_at = account.password_changed_at
    return changed_at is None or changed_at < record.created_at


PROFILE_FIELD_OF_PURPOSE = {
    OtpPurpose.EMAIL_CHANGE: ProfileField.EMAIL,
    OtpPurpose.SAP_CHANGE: ProfileField.SAP,
}


def _profile_otp_current(row, account) -> bool:
    """FR-TEAM-50 (OD-28; Task 12): a profile OTP email is current while the account is `ACTIVE` with
    security state `NONE`, a live `PendingProfileChange` exists for the field, and the email goes where the
    change says: the new address for an email change, the registered address for a SAP ID change. (That it is
    the newest for its purpose is checked by the caller.)"""
    field = PROFILE_FIELD_OF_PURPOSE.get(row.purpose)
    if field is None or account.state != AccountState.ACTIVE or account.security_state != SecurityState.NONE:
        return False
    pending = PendingProfileChange.objects.filter(
        account_id=account.pk, field=field, consumed_at__isnull=True
    ).first()
    if pending is None:
        return False
    expected = pending.new_value if field == ProfileField.EMAIL else account.email
    return row.recipient == expected


def _eligible_for_email(row, account) -> bool:
    template = row.template
    if template == Template.STAFF_SETUP_LINK:
        return (
            account.participant_type == ParticipantType.STAFF
            and account.state == AccountState.ACTIVE
            and account.security_state == SecurityState.PENDING_PASSWORD_SETUP
        )
    if template == Template.RESET_OTP:
        return reset_eligible(account)
    if template == Template.SIGNUP_OTP:
        return account.state == AccountState.PENDING_OTP
    if template == Template.PROFILE_OTP:
        return _profile_otp_current(row, account)
    return False


def ensure_credential_email_current(row, account) -> None:
    """F1 (owner decision 2026-12-08): refuse, with `CredentialNotCurrent`, to mint a credential for an email
    that is no longer the one to send. `account` is the row the worker locked. The email must be the newest
    for its (account, template, purpose), and the account must still qualify for that template. The caller
    must hold the account row lock (`notifications.service.deliver` does), so the check and the mint see one
    consistent account."""
    newer = EmailLog.objects.filter(
        account_id=account.pk, template=row.template, purpose=row.purpose, pk__gt=row.pk
    ).exists()
    if newer or not _eligible_for_email(row, account):
        raise CredentialNotCurrent


# --- Email OTPs (NFR-SEC-9) ---------------------------------------------------------------------------------


def new_otp_code() -> str:
    return f"{secrets.randbelow(10**OTP_DIGITS):0{OTP_DIGITS}d}"


def issue_otp(account, purpose: str, *, source_address: str | None = None, now=None) -> tuple[str, int]:
    """Mint an OTP for (account, purpose), superseding any live one (FR-DATA-26). Returns (code, minutes).

    Precondition: the caller holds the account row lock (the only caller, `mint_otp_for_email` via the
    notifications `deliver`, does). Two concurrent calls without it could drop the carried count."""
    purpose = OtpPurpose(purpose)
    minutes = current_settings().otp_validity_minutes
    now = _now(now)
    cooldown = timedelta(minutes=current_settings().otp_cooldown_minutes)
    code = new_otp_code()
    with transaction.atomic():
        # SD-98: the failure run is carried to the new row, so a resend cannot reset the durable count. The
        # newest row (live or burned/consumed) holds the latest run; it and the live row are locked so a
        # concurrent failed verification that already holds the row is counted in the carry. Accepted
        # residual: a failed verify whose locked SELECT waits behind this DELETE finds no row (READ
        # COMMITTED) and is counted in Redis only, not in the durable run.
        rows = EmailOtp.objects.filter(account_id=account.pk, purpose=purpose)
        newest = rows.select_for_update().order_by("-pk").first()
        rows.filter(consumed_at__isnull=True).select_for_update().first()
        count, failed_at = 0, None
        if (
            newest is not None
            and newest.last_failed_at is not None
            and now - newest.last_failed_at < cooldown
        ):
            count, failed_at = newest.attempt_count, newest.last_failed_at
        EmailOtp.objects.filter(account_id=account.pk, purpose=purpose, consumed_at__isnull=True).delete()
        EmailOtp.objects.create(
            account_id=account.pk,
            purpose=purpose,
            code_hash=otp_hash(account.pk, purpose, code),
            expires_at=now + timedelta(minutes=minutes),
            source_address=source_address,
            attempt_count=count,
            last_failed_at=failed_at,
        )
    return code, minutes


def mint_otp_for_email(row) -> tuple[str, int]:
    """TB-47: called by the email worker while rendering an OTP template; refuses a stale email first (F1)."""
    ensure_credential_email_current(row, row.account)
    return issue_otp(row.account, row.purpose)


def verify_otp(account, purpose: str, code: str, *, consume: bool = True, now=None) -> EmailOtp:
    """Check `code` for (account, purpose); refuse with the §15.5 code, or 429 while locked.

    Must run outside any enclosing transaction that the refusal would roll back, so failures always count.
    """
    purpose = OtpPurpose(purpose)
    now = _now(now)
    settings_row = current_settings()
    cooldown = timedelta(minutes=settings_row.otp_cooldown_minutes)
    max_failed = settings_row.otp_max_failed_verifications
    lockout = OtpLockout(account.pk, purpose)
    reservation = (
        lockout.reserve()
    )  # AUD-04: refuses while locked; otherwise one failure is reserved atomically
    mismatched = fail_attempted = durable_lock = False
    try:
        try:
            code = str(code or "").strip()
            accepted = None
            with transaction.atomic():
                row = (
                    EmailOtp.objects.select_for_update()
                    .filter(account_id=account.pk, purpose=purpose, consumed_at__isnull=True)
                    .first()
                )
                if (
                    row is not None
                    and row.last_failed_at is not None
                    and row.attempt_count >= max_failed
                    and now < row.last_failed_at + cooldown
                ):
                    # SD-98: the durable lock. No comparison, no row write, no cross-purpose check: counted
                    # like an unknown identifier (`fail` below) and answered like any wrong code. The database
                    # never produces a 429; only the Redis lock does.
                    durable_lock = mismatched = True
                    matches = False
                    reservation.settle()
                else:
                    matches = row is not None and hmac.compare_digest(
                        otp_hash(account.pk, purpose, code), row.code_hash
                    )
                    if matches and row.expires_at > now:
                        row.attempt_count, row.last_failed_at = 0, None  # a success ends the run
                        if consume:
                            row.consumed_at = now
                            row.save(update_fields=["consumed_at", "attempt_count", "last_failed_at"])
                        else:
                            row.save(update_fields=["attempt_count", "last_failed_at"])
                        accepted = row
                    elif not matches:
                        mismatched = True
                        reservation.settle()  # SR-4: a failed comparison is counted whatever follows
                        if row is not None:
                            # SD-98 window rule: continue the run if the last failure is under one cooldown
                            # old, otherwise restart at one.
                            continues = row.last_failed_at is not None and now - row.last_failed_at < cooldown
                            row.attempt_count = row.attempt_count + 1 if continues else 1
                            row.last_failed_at = now
                            row.save(update_fields=["attempt_count", "last_failed_at"])
            if accepted is not None:
                lockout.clear_failures(reservation)  # DR-4: after the commit, never under the row lock
                return accepted
            if matches:  # the right code, too late (AT-ACC-03); not a guess, so no failure is counted
                raise CredentialError(
                    ErrorCode.OTP_EXPIRED, "This code has expired. Request a new one.", field="otp"
                )
            fail_attempted = True  # set first: a store error inside `fail` is not retried below
            lockout.fail(reservation)  # the reservation is the counted failure; it may set the lock
        except Exception:
            if mismatched and not fail_attempted:
                # DR-5: the failure is counted (settled), but a database fault (the `attempt_count` write or
                # the commit) came before `fail`; without it a reservation at the maximum sets no lock.
                fail_attempted = True
                with contextlib.suppress(RateLimitStoreUnavailable):
                    lockout.fail(reservation)
            raise
    finally:
        reservation.refund()  # a no-op once settled (success or failure); otherwise gives the unit back
    if not durable_lock and _burn_other_purpose_matches(account.pk, purpose, code, now):
        raise CredentialError(
            ErrorCode.OTP_PURPOSE_MISMATCH,
            "This code was issued for a different purpose. Request a new code.",
            field="otp",
        )
    raise CredentialError(ErrorCode.OTP_INVALID, "The code is incorrect.", field="otp")


def check_otp(
    account, identifier: str, purpose: str, code: str, *, source_address: str | None, consume: bool
):
    """The endpoint-facing OTP check (SD-62): an identifier that names no account behaves exactly like one
    that does: the same refusal, the same cooling-off lock after the same number of failures (keyed by the
    hashed identifier), and the same per-address failure limit (IMP-17, FR-TEAM-15l). Refusals are raised
    after the failure has been counted; 429 while locked or over the address limit.

    AUD-04: the address allowance is reserved atomically before the attempt. A refused code, and any database
    or store fault once the verification has started, keep it (strict); a success and a 429 from the lock or
    a limit refund it."""
    where = source_address or "unknown"
    reservation = AttemptLimiter(CREDENTIAL_FAILURES_PER_ADDRESS).reserve(where)
    try:
        if account is None:
            lockout = OtpLockout(None, OtpPurpose(purpose), identifier=identifier)
            lockout_reservation = lockout.reserve()
            reservation.settle()  # SR-4: a refused code is a counted failure whatever follows
            lockout.fail(lockout_reservation)
            raise CredentialError(ErrorCode.OTP_INVALID, "The code is incorrect.", field="otp")
        try:
            return verify_otp(account, purpose, code, consume=consume)
        except CredentialError:
            reservation.settle()
            raise
        except Throttled:
            raise  # the lock or a limit refused: no guess was made, so the address unit is refunded below
        except Exception:
            # SR-4 / DR-6: any other error after the verification started (a database fault, or a store fault
            # such as one in `fail`) may follow a real wrong guess, so the address unit stays counted. This
            # errs on the strict side for a fault that came before the comparison (fail closed, SD-40).
            reservation.settle()
            raise
    finally:
        reservation.refund()  # a no-op once settled


def _burn_other_purpose_matches(account_id: int, purpose: str, code: str, now) -> bool:
    """FR-TEAM-15j, B-01: a live code of another purpose is never accepted, is named as such, and is burned.

    The caller has already charged the guess to the requested purpose's lock. The other purposes' rows are
    read without a lock and are not charged for the miss (a wrong guess must not lock the other purposes).
    A matching row is consumed in autocommit, outside the verify transaction, by a conditional UPDATE that
    only the winner of a race can satisfy; the refusal is `OTP_PURPOSE_MISMATCH` only if a row was burned
    here, so a code that was consumed or expired meanwhile answers `OTP_INVALID`. Burning removes the oracle
    that let a guess be tested against every purpose's live code at once."""
    others = list(
        EmailOtp.objects.filter(account_id=account_id, consumed_at__isnull=True, expires_at__gt=now).exclude(
            purpose=purpose
        )
    )
    burned = False
    for other in others:
        if hmac.compare_digest(otp_hash(account_id, other.purpose, code), other.code_hash):
            burned |= bool(
                EmailOtp.objects.filter(pk=other.pk, consumed_at__isnull=True, expires_at__gt=now).update(
                    consumed_at=now
                )
            )
    return burned


# --- Setup links and temporary-password records (FR-RBAC-14a–14i) -------------------------------------------


def _supersede_live_setup_credentials(account_id: int, now) -> None:
    """FR-RBAC-14c / FR-DATA-30: any unconsumed setup link or temporary password stops working."""
    CredentialSetupToken.objects.filter(
        account_id=account_id, consumed_at__isnull=True, superseded_at__isnull=True
    ).update(superseded_at=now)


def retire_setup_credentials(account_id: int, *, now=None) -> None:
    """Make every live setup link and temporary password of the account stop working now (FR-RBAC-14c)."""
    _supersede_live_setup_credentials(account_id, _now(now))


def setup_token_account_id(token: str) -> int | None:
    """The account a setup token belongs to, read without a lock, so callers can lock the account row first
    and the token row second: the same order as `write_password`, so concurrent writers cannot deadlock."""
    return (
        CredentialSetupToken.objects.filter(token_hash=token_hash("setup", str(token or "")))
        .values_list("account_id", flat=True)
        .first()
    )


def reset_token_account_id(token: str) -> int | None:
    return (
        PasswordResetToken.objects.filter(token_hash=token_hash("reset", str(token or "")))
        .values_list("account_id", flat=True)
        .first()
    )


def issue_setup_token(account, *, issued_by=None, now=None) -> tuple[str, int]:
    """Mint a setup link token, superseding the previous one. Returns (token, validity in hours)."""
    hours = current_settings().setup_link_validity_hours
    now = _now(now)
    token = secrets.token_urlsafe(TOKEN_BYTES)
    with transaction.atomic():
        _supersede_live_setup_credentials(account.pk, now)
        CredentialSetupToken.objects.create(
            account_id=account.pk,
            kind=CredentialKind.SETUP_LINK,
            token_hash=token_hash("setup", token),
            issued_by=issued_by,
            expires_at=now + timedelta(hours=hours),
        )
    return token, hours


def mint_setup_link_for_email(row) -> tuple[str, int]:
    """TB-47: the worker mints the link; the issuing Admin is on the audit record with the same correlation id
    (IMP-06: worker-minted tokens carry no `issued_by`). A stale email is refused first (F1)."""
    ensure_credential_email_current(row, row.account)
    token, hours = issue_setup_token(row.account)
    return f"{settings.SETUP_LINK_BASE_URL}?token={token}", hours


def find_setup_token(token: str, *, now=None) -> CredentialSetupToken:
    """Lock and return the live setup token, or refuse SETUP_TOKEN_INVALID or SETUP_TOKEN_EXPIRED."""
    now = _now(now)
    row = (
        CredentialSetupToken.objects.select_for_update()
        .filter(token_hash=token_hash("setup", str(token or "")), kind=CredentialKind.SETUP_LINK)
        .first()
    )
    if row is None or row.consumed_at is not None or row.superseded_at is not None:
        raise CredentialError(
            ErrorCode.SETUP_TOKEN_INVALID, "This setup link is not valid.", field="setup_token"
        )
    if row.expires_at <= now:
        raise CredentialError(
            ErrorCode.SETUP_TOKEN_EXPIRED, "This setup link has expired.", field="setup_token"
        )
    return row


def new_temporary_password() -> str:
    return "".join(secrets.choice(TEMPORARY_PASSWORD_ALPHABET) for _ in range(TEMPORARY_PASSWORD_LENGTH))


def record_temporary_password(account, password: str, *, issued_by, now=None) -> CredentialSetupToken:
    """Supersede live setup credentials and store the temporary password's hash. Its UNIQUE hash column
    makes a repeated value impossible (FR-RBAC-14f); the caller retries with a fresh value on a collision."""
    hours = current_settings().temporary_password_validity_hours
    now = _now(now)
    _supersede_live_setup_credentials(account.pk, now)
    return CredentialSetupToken.objects.create(
        account_id=account.pk,
        kind=CredentialKind.TEMPORARY_PASSWORD,
        token_hash=token_hash("temporary", password),
        issued_by=issued_by,
        expires_at=now + timedelta(hours=hours),
    )


def live_temporary_password(account) -> CredentialSetupToken | None:
    return CredentialSetupToken.objects.filter(
        account_id=account.pk,
        kind=CredentialKind.TEMPORARY_PASSWORD,
        consumed_at__isnull=True,
        superseded_at__isnull=True,
    ).first()


def temporary_password_expired(account, *, now=None) -> bool:
    """FR-RBAC-14g: an unused temporary password stops working after its window (login refuses it)."""
    row = live_temporary_password(account)
    return row is not None and row.expires_at <= _now(now)


def temporary_password_refused(account, raw: str, *, now=None) -> bool:
    """F3 (owner decision 2026-12-08), FR-RBAC-14g: `raw` is a temporary password issued to this account whose
    window has ended or which was superseded, whatever the account's security state. It is refused only while
    the account's password is still that issued one: a password written after the record was created
    (`password_changed_at`, set by `write_password`; issuing a temporary password does not set it) is the
    user's own, even if it equals an old temporary value. A password the user chose matches no record."""
    now = _now(now)
    records = CredentialSetupToken.objects.filter(
        account_id=account.pk,
        kind=CredentialKind.TEMPORARY_PASSWORD,
        token_hash=token_hash("temporary", raw),
        consumed_at__isnull=True,
    ).filter(Q(expires_at__lte=now) | Q(superseded_at__isnull=False))
    changed_at = account.password_changed_at
    return any(changed_at is None or changed_at < record.created_at for record in records)


# --- Password reset tokens (FR-DATA-27; OD-32) --------------------------------------------------------------


class ResetNotIssued(Exception):  # noqa: N818  (a refusal signal, not an error condition)
    """AUD-28: no reset token was issued because, under the locks, the account is not eligible or the verified
    OTP is no longer live. `reason` is the audit outcome."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def issue_reset_token(account, otp_id: int | None = None, *, now=None) -> tuple[str, datetime]:
    """Issue (or replace) the account's reset token. The reset OTP is not consumed here (OD-32).

    AUD-28: with `otp_id` (the OTP `verify_reset` just verified), everything is decided in ONE transaction
    under the locks `complete_reset` takes, in the same order: the account row, then that OTP row, then the
    token rows. (`write_password` takes account, token, OTP instead; the two cannot deadlock because every
    path takes the account row first and that lock serialises them.) A reset that completed, a suspension,
    a setup link or a burn that committed meanwhile is seen here, and `ResetNotIssued` is raised with no
    token left behind. `account` may be the account or its id.

    Without `otp_id` there is no OTP to lock and no eligibility check: that form is for tests and fixtures
    that need a token directly; the service never uses it."""
    account_id = getattr(account, "pk", account)
    minutes = current_settings().reset_token_validity_minutes
    now = _now(now)
    token = secrets.token_urlsafe(TOKEN_BYTES)
    expires_at = now + timedelta(minutes=minutes)
    with transaction.atomic():
        if otp_id is not None:
            locked = Account.objects.select_for_update().get(pk=account_id)
            if not reset_eligible(locked):
                raise ResetNotIssued("not_eligible")
            live_otp = (
                EmailOtp.objects.select_for_update()
                .filter(
                    pk=otp_id,
                    account_id=account_id,
                    purpose=OtpPurpose.PASSWORD_RESET,
                    consumed_at__isnull=True,
                    expires_at__gt=now,
                )
                .first()
            )
            if live_otp is None:
                raise ResetNotIssued(str(ErrorCode.OTP_INVALID))
        PasswordResetToken.objects.filter(account_id=account_id, consumed_at__isnull=True).delete()
        PasswordResetToken.objects.create(
            account_id=account_id, token_hash=token_hash("reset", token), expires_at=expires_at
        )
    return token, expires_at


def find_reset_token(token: str, *, now=None) -> PasswordResetToken:
    """Lock and return the live reset token, or refuse RESET_TOKEN_INVALID / RESET_TOKEN_EXPIRED."""
    now = _now(now)
    row = (
        PasswordResetToken.objects.select_for_update()
        .filter(token_hash=token_hash("reset", str(token or "")))
        .first()
    )
    if row is None or row.consumed_at is not None:
        raise CredentialError(
            ErrorCode.RESET_TOKEN_INVALID, "This reset link is not valid.", field="reset_token"
        )
    if row.expires_at <= now:
        raise CredentialError(
            ErrorCode.RESET_TOKEN_EXPIRED, "This reset link has expired.", field="reset_token"
        )
    return row
