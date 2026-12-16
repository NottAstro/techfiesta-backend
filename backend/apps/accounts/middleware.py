"""Session inactivity and the security-state gate (Phase 2 Task 3).

`SessionActivityMiddleware` (NFR-SEC-2, NFR-SEC-3; SD-23, SD-32; I-14) is installed directly after Django's
AuthenticationMiddleware, and `SecurityStateGateMiddleware` (below; FR-RBAC-14o–14r, FR-DATA-28, OD-12)
directly after it. Inactivity, on every request that carries a session cookie:

- the request's arrival time is taken once, on the server, and is the only instant used: the session is
  loaded as of that instant and its activity is recorded at that instant;
- the timeout is read fresh from `PlatformSettings` for the session's kind (STAFF or PARTICIPANT), so an
  Admin's change applies on the very next request; nothing is cached across requests;
- one conditional UPDATE records the activity and decides liveness at once (`record_activity`): a session
  idle for its kind's full timeout or longer, or already deleted, is not updated, its row is deleted, and the
  request continues as anonymous;
- a session whose recorded expiry has passed (so it does not load) has its row deleted on that same request,
  so expiry is destructive rather than merely hidden.

Activity is recorded on every request from a signed-in session (SD-32): there is no write throttle, so the
configured timeout is exact. Neither expiry nor activity writes an audit record (SD-27).
"""

from __future__ import annotations

from django.contrib.auth import SESSION_KEY
from django.contrib.auth.models import AnonymousUser
from django.http import JsonResponse
from django.utils import timezone

from apps.core.errors import ErrorCode, error_body, with_auth_shape

from .models import AccountSession, AccountState, SecurityState
from .session_store import inactivity_timeout
from .sessions import record_activity

# FR-RBAC-14p (I-4): the only routes a restricted security state can reach. Exact URL names, never prefixes.
SECURITY_STATE_ALLOWED_VIEWS = frozenset(
    {
        "auth-me",
        "auth-password-change",
        "auth-password-reset-request",
        "auth-password-reset-verify",
        "auth-password-reset-complete",
        "auth-logout",
    }
)
# OD-12 / SD-26: the only routes a PENDING_OTP, PENDING_APPROVAL or REJECTED account can reach.
ACCOUNT_STATE_ALLOWED_VIEWS = frozenset(
    {
        "auth-me",
        "auth-logout",
        "auth-password-change",
        "auth-password-reset-request",
        "auth-password-reset-verify",
        "auth-password-reset-complete",
        "auth-password-setup",
        "auth-profile",
    }
)
# OD-37 / ED-01: per-state extras, checked at the account-state step only (the SD-26 set above keeps its eight
# names). A signed-in PENDING_OTP account may finish its own verification (verify, resend); a REJECTED one may
# reapply (external signup). `auth-login` is on no list. PENDING_APPROVAL gets nothing. The views bind the
# request to the caller's own email (`views._bind_to_own_email`).
ACCOUNT_STATE_EXTRA_VIEWS = {
    AccountState.PENDING_OTP: frozenset({"auth-otp-verify", "auth-otp-resend"}),
    AccountState.REJECTED: frozenset({"auth-signup-external"}),
}
# SD-103 O-1 (4.1 S-8): public content routes are answered for a PENDING_OTP, PENDING_APPROVAL or REJECTED
# session exactly as for an anonymous caller. Checked ONLY at the account-state step: the security-state
# allowlist above (I-4) is unchanged, so a restricted security state still reaches only its six routes and the
# SD-26 set keeps exactly its eight names. 4.2a (CS-8) added the three content lists and the image route;
# 4.2b (EF-1) added the three event routes; 4.7b adds its public routes here.
PUBLIC_CONTENT_VIEWS = frozenset(
    {
        "public-fest",
        "public-sponsors",
        "public-speakers",
        "public-faq",
        "public-content-image",
        "public-events",  # 4.2b EF-1
        "public-event",
        "public-schedule",
        "public-announcements",  # 4.7b1 (FR-CNT-8)
    }
)
# Only reads pass: any other method on a public-content route keeps the account-state refusal (deny by
# default; 4.1 verification, TD-38). The routes define only `get`, so this changes the answer, not what runs.
PUBLIC_CONTENT_METHODS = frozenset({"GET", "HEAD"})
RESTRICTED_SECURITY_STATES = frozenset(
    {SecurityState.MUST_CHANGE_PASSWORD, SecurityState.FORCE_PASSWORD_RESET}
)
ACCOUNT_STATE_REFUSALS = {
    AccountState.PENDING_OTP: (ErrorCode.ACCOUNT_NOT_ACTIVE, "This account is not active yet."),
    AccountState.PENDING_APPROVAL: (ErrorCode.APPROVAL_PENDING, "This account is awaiting approval."),
    AccountState.REJECTED: (ErrorCode.APPROVAL_REJECTED, "This account's application was not approved."),
}


class SessionActivityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        self._enforce_inactivity(request)
        return self.get_response(request)

    @staticmethod
    def _enforce_inactivity(request) -> None:
        session = request.session
        key = session.session_key
        if key is None:
            return  # anonymous: no cookie, no session, no query, no write
        arrived = timezone.now()  # the one trusted instant for this request
        session.reference_time = arrived
        session.get(SESSION_KEY)  # load it as of `arrived` (one query); Django forgets a missing/expired key
        row = getattr(session, "loaded_row", None)
        if row is None:
            # Not loaded: gone already, or past its recorded expiry. Delete an expired row now (I-14).
            AccountSession.objects.filter(session_key=key, expire_date__lte=arrived).delete()
            return
        if record_activity(key, now=arrived, timeout=inactivity_timeout(row.kind)):
            return  # live: activity recorded at `arrived`
        # Idle for the full timeout at `arrived`, or deleted meanwhile: end it destructively.
        session.flush()
        request.user = AnonymousUser()


class SecurityStateGateMiddleware:
    """The single, deny-by-default gate (FR-RBAC-14o, 14q, 14r; FR-DATA-28; OD-12; SD-25, SD-26; I-4, I-5).

    Installed after AuthenticationMiddleware and SessionActivityMiddleware, so it sees the account that was
    loaded fresh from the database for this request (nothing is cached across requests). It runs in
    `process_view`, once the route is resolved and before any view, for every route and every method: an
    endpoint is protected by being routed, with no annotation to forget. Routes are matched by their exact
    `view_name`, so a prefix, an alias under another name, or the same name in a namespace never matches.

    1. `PENDING_PASSWORD_SETUP` cannot authenticate at all (FR-RBAC-14d): the session is deleted; 401.
    2. A `SUSPENDED` account holds no session (OD-12, NFR-SEC-2): any session found is deleted.
    3. `MUST_CHANGE_PASSWORD` / `FORCE_PASSWORD_RESET` reach only the six FR-RBAC-14p routes; anything
       else, public routes included (I-4), is refused `PASSWORD_CHANGE_REQUIRED`. Security state comes first
       (SD-25).
    4. A suspended account is then refused `ACCOUNT_NOT_ACTIVE`.
    5. `PENDING_OTP`, `PENDING_APPROVAL` and `REJECTED` reach only the eight SD-26 routes, the public
       content routes (SD-103 O-1) and their state's extras (OD-37); anything else is refused with the
       state's code (OD-12).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        account = request.user
        if not account.is_authenticated:
            return None  # anonymous: the view's own permissions apply
        match = request.resolver_match
        view_name = match.view_name if match is not None else None
        security, state = account.security_state, account.state

        if account.personal_data_purged_at is not None:  # 4.15b PG-16: no session survives a purge
            self._end_session(request)
            return _refuse(request, ErrorCode.AUTHENTICATION_REQUIRED, "Sign in to continue.", 401)
        if security == SecurityState.PENDING_PASSWORD_SETUP:
            self._end_session(request)
            return _refuse(request, ErrorCode.PASSWORD_SETUP_PENDING, "Set up your password to sign in.", 401)
        suspended = state == AccountState.SUSPENDED
        if suspended:
            self._end_session(request)
        if security in RESTRICTED_SECURITY_STATES and view_name not in SECURITY_STATE_ALLOWED_VIEWS:
            return _refuse(
                request, ErrorCode.PASSWORD_CHANGE_REQUIRED, "Change your password to continue.", 403
            )
        if suspended:
            return _refuse(request, ErrorCode.ACCOUNT_NOT_ACTIVE, "This account is not active.", 403)
        refusal = ACCOUNT_STATE_REFUSALS.get(state)
        if (
            refusal is not None
            and view_name not in ACCOUNT_STATE_ALLOWED_VIEWS
            and view_name not in ACCOUNT_STATE_EXTRA_VIEWS.get(state, frozenset())
            and not (view_name in PUBLIC_CONTENT_VIEWS and request.method in PUBLIC_CONTENT_METHODS)
        ):
            return _refuse(request, *refusal, 403)
        return None

    @staticmethod
    def _end_session(request) -> None:
        request.session.flush()  # destructive: the row is deleted and the cookie dropped
        request.user = AnonymousUser()


def _refuse(request, code: ErrorCode, message: str, status: int) -> JsonResponse:
    return JsonResponse(with_auth_shape(error_body(code, message), request.path), status=status)
