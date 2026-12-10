"""API authentication: the account-bound session, with CSRF enforced on every unsafe request (TB-51).

The only DRF authentication class (`DEFAULT_AUTHENTICATION_CLASSES`), so it applies to every API view that
does not opt out; an opt-out with an unsafe handler is caught by the CSRF walk test (AT-SEC-05).

- NFR-SEC-7 / I-3: CSRF is enforced on every unsafe method *before* the user is considered, so anonymous
  state-changing requests (signup, login, OTP, password reset) need a token too. DRF's own
  `SessionAuthentication` checks CSRF only for authenticated users, which would leave login open to CSRF.
  Safe methods (GET, HEAD, OPTIONS, TRACE) pass the check, as in Django's CSRF middleware.
- The account comes from Django's `AuthenticationMiddleware`, which loads it fresh on every request; the
  session holds no role, permission or state (FR-RBAC-16, FR-DATA-28).
- TB-41: `authenticate_header()` lets DRF answer an unauthenticated request with 401
  `AUTHENTICATION_REQUIRED` (with a `WWW-Authenticate` header) instead of 403.
"""

from __future__ import annotations

from rest_framework import exceptions
from rest_framework.authentication import CSRFCheck, SessionAuthentication

CSRF_FAILED = "CSRF verification failed."  # the same message as Django's CSRF failure view


class CsrfEnforcingSessionAuthentication(SessionAuthentication):
    def authenticate(self, request):
        self.enforce_csrf(request)  # first, for every request, anonymous included (I-3)
        user = getattr(request._request, "user", None)
        if user is None or not user.is_authenticated or not user.is_active:
            return None
        return (user, None)

    def enforce_csrf(self, request):
        check = CSRFCheck(lambda _request: None)
        check.process_request(request)  # reads the CSRF cookie into request.META
        if check.process_view(request, None, (), {}):
            raise exceptions.PermissionDenied(CSRF_FAILED)

    def authenticate_header(self, request):
        return "Session"
