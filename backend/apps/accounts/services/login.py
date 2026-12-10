"""Sign-in and sign-out (FR-RBAC-14, 14d, 14g, 15; FR-TEAM-16; OD-12; TB-67; I-5; SD-31; Phase 2 Task 7).

Order of checks for `POST /api/auth/login`:
1. the per-address and per-account failure limits (FR-RBAC-15); over either → 429 `RATE_LIMITED`;
2. the identifier is resolved: college email, SAP ID or Unique User ID (FR-RBAC-14, FR-TEAM-16);
3. an account still `PENDING_PASSWORD_SETUP` is refused `PASSWORD_SETUP_PENDING` before any password check
   (I-5, AT-ACC-37), and the refusal counts as a failure;
4. the password is checked; an unknown identifier runs the same hasher work, and both get the one answer
   `INVALID_CREDENTIALS` on `field: "password"` (TB-67), counted and audited (FR-RBAC-15, AT-RBAC-17);
5. `SUSPENDED` is refused `ACCOUNT_NOT_ACTIVE` (OD-12); an expired temporary password
   `TEMPORARY_PASSWORD_EXPIRED` (FR-RBAC-14g), whatever the account's security state (F3), also
   when the temporary password was superseded;
6. otherwise the session starts under a new key (SD-31: rotated at every login, the same account's re-login
   included) and the sign-in is audited. Pending and rejected accounts sign in; the gate then limits them to
   their allowlist (OD-12, SD-26).
Failed sign-ins have no business transaction, so their audit records commit on their own.
"""

from __future__ import annotations

from django.contrib.auth import login as django_login
from django.contrib.auth.hashers import check_password

from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError, ErrorCode

from .. import credentials, throttles
from ..identifiers import kind_of, resolve
from ..models import Account, AccountState, SecurityState
from ..passwords import DUMMY_PASSWORD_HASH, participant_of
from ..sessions import end_current_session

INVALID_MESSAGE = "That email, SAP ID, Unique User ID or password isn't right."


def _failure_keys(account: Account | None, identifier: str) -> str:
    return f"account:{account.pk}" if account is not None else f"id:{throttles.normalise(identifier)}"


def _refused_attempt(
    request, held: throttles.Reservations, account: Account | None, identifier: str, reason: str
) -> None:
    """Audit a refused sign-in (AT-RBAC-17). Its failure is already counted per address and per account
    (FR-RBAC-15): `sign_in` keeps the reservations it took before the attempt (AUD-04)."""
    held.keep()  # the reservations are the counted failure
    audit.record(
        AuditAction.LOGIN_FAILED,
        actor=audit.ANONYMOUS,
        correlation_id=audit.new_correlation_id(),
        participant=participant_of(account) if account is not None else None,
        target=("account", str(account.pk)) if account is not None else None,
        source_address=audit.client_address(request),
        metadata={"identifier_kind": kind_of(identifier), "outcome": reason},
    )


def sign_in(request, identifier: str, password: str) -> Account:
    """AUD-04: the per-address and per-account failure allowances are reserved atomically before the attempt.
    A refused attempt keeps its reservations (that is the counted failure); a successful sign-in, a 429 on
    the second limit and any unexpected error refund them."""
    held = throttles.Reservations()
    try:
        return _sign_in(request, identifier, password, held)
    finally:
        held.refund()


def _sign_in(request, identifier: str, password: str, held: throttles.Reservations) -> Account:
    address = audit.client_address(request) or "unknown"
    held.reserve(throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ADDRESS), address)
    account = resolve(identifier)
    held.reserve(
        throttles.AttemptLimiter(throttles.LOGIN_FAILURES_PER_ACCOUNT), _failure_keys(account, identifier)
    )

    if account is not None and account.security_state == SecurityState.PENDING_PASSWORD_SETUP:
        _refused_attempt(request, held, account, identifier, "password_setup_pending")
        raise ApiError(ErrorCode.PASSWORD_SETUP_PENDING, "Set up your password to sign in.", status=401)

    if account is None:
        check_password(password, DUMMY_PASSWORD_HASH)  # the same work as a real check (enumeration timing)
        valid = False
    else:
        valid = account.check_password(password)
    if not valid:
        _refused_attempt(request, held, account, identifier, "invalid_credentials")
        raise ApiError(
            ErrorCode.INVALID_CREDENTIALS, INVALID_MESSAGE, status=401, errors={"password": INVALID_MESSAGE}
        )

    if account.state == AccountState.SUSPENDED:
        _refused_attempt(request, held, account, identifier, "suspended")
        raise ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "This account is not active.", status=403)
    if credentials.temporary_password_refused(account, password):  # F3: whatever the security state
        _refused_attempt(request, held, account, identifier, "temporary_password_expired")
        raise ApiError(
            ErrorCode.TEMPORARY_PASSWORD_EXPIRED,
            "This temporary password has expired. Ask an Admin to issue a new one.",
            status=401,
        )

    previous_key = request.session.session_key
    django_login(request, account)
    if request.session.session_key == previous_key and previous_key is not None:
        request.session.cycle_key()  # SD-31: Django keeps the key when the same account signs in again
    audit.record(
        AuditAction.LOGIN,
        actor=account,
        correlation_id=audit.new_correlation_id(),
        participant=participant_of(account),
        target=("account", str(account.pk)),
        source_address=audit.client_address(request),
    )
    return account


def sign_out(request) -> None:
    account = request.user
    end_current_session(request)  # the current session only; others stay (logout, §5.3)
    audit.record(
        AuditAction.LOGOUT,
        actor=account,
        correlation_id=audit.new_correlation_id(),
        participant=participant_of(account),
        target=("account", str(account.pk)),
        source_address=audit.client_address(request),
    )
