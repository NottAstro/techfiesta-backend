"""Plaintext HTTP is rejected, not redirected (NFR-SEC-5, AT-SEC-01).

Installed first in production settings. A redirect would still have received any request body in plaintext,
so the request is refused outright with the error envelope. Behind the platform load balancer,
`request.is_secure()` relies on SECURE_PROXY_SSL_HEADER (X-Forwarded-Proto).
"""

from __future__ import annotations

from django.http import JsonResponse

from .errors import ErrorCode, error_body


class RejectInsecureRequestMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if not request.is_secure():
            return JsonResponse(error_body(ErrorCode.FORBIDDEN, "HTTPS is required."), status=403)
        return self.get_response(request)
