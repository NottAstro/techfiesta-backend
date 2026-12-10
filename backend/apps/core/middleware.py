"""Plaintext HTTP is rejected, not redirected (NFR-SEC-5, AT-SEC-01).

Installed first in production settings. A redirect would still have received any request body in plaintext,
so the request is refused outright with the error envelope. Behind the platform load balancer,
`request.is_secure()` relies on SECURE_PROXY_SSL_HEADER (X-Forwarded-Proto).
"""

from __future__ import annotations

from django.http import JsonResponse
from django.utils.cache import cc_delim_re

from .errors import ErrorCode, error_body


class RejectInsecureRequestMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.is_secure():
            return JsonResponse(error_body(ErrorCode.FORBIDDEN, "HTTPS is required."), status=403)
        return self.get_response(request)


class PrivateCookieResponseMiddleware:
    """A response that sets a cookie is never publicly cacheable (4.2a review M-2, K-8).

    Installed ABOVE `SessionMiddleware`, so it sees the final response: after the session middleware has
    dropped the cookie of an idle session that the view never saw, and after the CSRF middleware has minted a
    new token for a malformed `csrftoken` cookie. When a response sets any cookie (a deletion counts) and its
    `Cache-Control` names neither `private` nor `no-store`, it becomes `private, no-store`, so a shared cache
    can never store a `Set-Cookie` response and hand the cookie to someone else."""

    SAFE = frozenset({"private", "no-store"})

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if response.cookies:
            directives = {
                part.split("=", 1)[0].strip().lower()
                for part in cc_delim_re.split(response.get("Cache-Control", ""))
                if part.strip()
            }
            if not directives & self.SAFE:
                response["Cache-Control"] = "private, no-store"
        return response
