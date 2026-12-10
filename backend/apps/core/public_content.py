"""The two entry points of every anonymous public-content route (4.2a CS-7, CS-9, M-6; FR-API-10, NFR-SEC-8).

`public_json(request, build)` and `public_bytes(request, build)` are the only ways a view named in
`apps.accounts.middleware.PUBLIC_CONTENT_VIEWS` may answer (a registry test fails for a public view that
bypasses them). Each one:

1. checks the per-address read limit (NFR-SEC-8; two scopes: JSON reads and images), **fail-open behind a
  circuit breaker** (SD-112, H-2) - the one place SD-40's fail-closed rule does not apply, because these reads
  carry no credential and change nothing; every other limit stays fail-closed;
2. builds the body in one `read_snapshot()` (TD-36), so it is one committed state;
3. sets a strong ETag from the body, answers 304 on a matching `If-None-Match` (`*` and weak validators too)
  and sets the cache policy: `no-cache` for JSON, `public, max-age=3600` for images, `private` when the
  request carried a session cookie (CS-7). A response that sets a cookie anyway is made `private, no-store` by
  `apps.core.middleware.PrivateCookieResponseMiddleware` (M-2).

No server-side payload cache exists in 4.2a: this module is the one seam where a fail-open cache would go if
the Phase 6 load test needs one."""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from django.http import HttpResponse
from django.utils.http import parse_etags
from rest_framework.exceptions import APIException
from rest_framework.response import Response

from apps.accounts import throttles
from apps.audit.service import client_address
from apps.core.db.snapshot import read_snapshot
from apps.core.errors import ApiError, ErrorCode
from apps.core.exception_handler import handle_exception
from apps.core.pagination import EnvelopePageNumberPagination
from apps.core.responses import ok

logger = logging.getLogger("apps.core.public_content")

BREAKER_OPEN_SECONDS = 30.0
JSON_CACHE_CONTROL = "no-cache"
IMAGE_CACHE_CONTROL = "public, max-age=3600"  # CS-4; K-6: a taken-down image may stay cached for an hour


class CircuitBreaker:
    """A per-process breaker for the fail-open public scopes (H-2, H L5).

    The first store failure or timeout opens it for `seconds`. While it is open the limit check is skipped
    entirely (no store call, no wait), and the read is served. One WARNING is logged per opening; a failure
    that arrives while it is already open neither extends it nor logs again.

    When the open period ends the breaker is half-open: exactly ONE request is let through to probe the store
    (`is_open()` returns False for it); every other request keeps skipping the store until the probe reports
    back. `success()` closes the breaker; a failure (`trip`) opens it again, with one more warning. A probe
    that never reports (it died on something else) is replaced after another `seconds`."""

    def __init__(self, seconds: float = BREAKER_OPEN_SECONDS) -> None:
        self.seconds = seconds
        self.clock: Callable[[], float] = time.monotonic  # looked up per call, so a test can replace it
        self._opened_until = 0.0  # 0 = closed (never opened, or closed by a successful probe)
        self._probe_started: float | None = None
        self._lock = threading.Lock()

    def is_open(self) -> bool:
        """True when this request must skip the store. In the half-open state the first caller gets False and
        becomes the probe."""
        with self._lock:
            if not self._opened_until:
                return False
            now = self.clock()
            if now < self._opened_until:
                return True
            if self._probe_started is not None and now < self._probe_started + self.seconds:
                return True  # a probe is in flight
            self._probe_started = now
            return False

    def success(self) -> None:
        """The store answered: close the breaker (a no-op when it is closed)."""
        with self._lock:
            if self._opened_until:
                self._opened_until = 0.0
                self._probe_started = None

    def trip(self, reason: str) -> None:
        with self._lock:
            now = self.clock()
            if self._opened_until > now:
                return  # already open: one warning per opening
            self._opened_until = now + self.seconds
            self._probe_started = None
        logger.warning(
            "The public-content rate-limit store is unavailable (%s): public reads are served without a "
            "limit for %d seconds.",
            reason,
            int(self.seconds),
        )

    def reset(self) -> None:
        with self._lock:
            self._opened_until = 0.0
            self._probe_started = None


breaker = CircuitBreaker()


def address_key(address: str | None) -> str:
    """The identifier a public scope counts by (M-4): an IPv4 address as it is; an IPv6 address by its /64, so
    a caller who rotates addresses inside one allocation cannot mint a new counter for every request."""
    if not address:
        return "unknown"
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address[:64]
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return str(ip.ipv4_mapped)
        return str(ipaddress.ip_network(f"{ip}/64", strict=False))
    return str(ip)


def enforce_public_limit(request, scope: throttles.Scope) -> None:
    """Count this read against its address; 429 `RATE_LIMITED` once over the limit; never refuse because the
    store is down (fail-open, behind the breaker, H-2). The breaker is checked before anything else, so an
    open breaker costs no store call and no settings read."""
    if breaker.is_open():
        return
    identifier = address_key(client_address(request))
    try:
        with throttles.quiet_store_failures():
            decision = throttles.AttemptLimiter(scope).consume(identifier)
    except throttles.RateLimitStoreUnavailable as unavailable:
        breaker.trip(type(unavailable.__cause__).__name__)
        return
    breaker.success()
    decision.enforce()


def etag_for(body: Mapping[str, Any]) -> str:
    """A strong ETag, quoted: the first 128 bits of the SHA-256 of the canonical JSON of the body."""
    canonical = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f'"{hashlib.sha256(canonical.encode()).hexdigest()[:32]}"'


def matches(request, etag: str) -> bool:
    """Whether `If-None-Match` names `etag` (weak validators compare equal here; `*` matches any)."""
    offered = request.META.get("HTTP_IF_NONE_MATCH", "")
    weak_stripped = {tag.removeprefix("W/") for tag in parse_etags(offered)}
    return offered.strip() == "*" or etag in weak_stripped


def cache_control(request, policy: str) -> str:
    """`policy`, made `private` when the caller holds a live session (CS-7): a shared cache must not store a
    response made for a signed-in caller. Judged at response time on the session itself, not on the cookie the
    request carried: an idle session that the middleware just ended is no longer one, and its response (which
    deletes the cookie) is then made `private, no-store` by `PrivateCookieResponseMiddleware`."""
    if getattr(getattr(request, "session", None), "session_key", None):
        return f"private, {policy.removeprefix('public, ')}"
    return policy


def _guarded(request, produce: Callable[[], Any]):
    """Run `produce`; any refusal (429, 404, 400) leaves as the usual envelope with `Cache-Control: no-store`,
    so a shared cache never keeps an error for a URL that later works (review B, informational)."""
    try:
        return produce()
    except (ApiError, APIException) as refusal:
        response = handle_exception(refusal, {"request": request})
        response["Cache-Control"] = "no-store"
        return response


def public_json(request, build: Callable[[], dict[str, Any]]) -> Response:
    """Answer a public JSON read: `build()` returns the body after `{"ok": true, ...}`."""
    return _guarded(request, lambda: _json_response(request, build))


def _json_response(request, build: Callable[[], dict[str, Any]]) -> Response:
    enforce_public_limit(request, throttles.PUBLIC_JSON_READS)
    with read_snapshot():
        body = build()
    etag = etag_for(body)
    response = Response(status=304) if matches(request, etag) else ok(body)
    response["ETag"] = etag
    response["Cache-Control"] = cache_control(request, JSON_CACHE_CONTROL)
    return response


@dataclass(frozen=True)
class PublicFile:
    """What `public_bytes` serves: the type and validator are read first, `load` only when the body is sent,
    so a 304 never reads the bytes."""

    content_type: str
    etag: str  # the unquoted validator (a hash of the content)
    load: Callable[[], bytes]
    headers: Mapping[str, str] = field(default_factory=dict)


def public_bytes(request, build: Callable[[], PublicFile | None]) -> HttpResponse:
    """Answer a public binary read (images). `build()` returns None for "not served": 404 `NOT_FOUND`."""
    return _guarded(request, lambda: _bytes_response(request, build))


def _bytes_response(request, build: Callable[[], PublicFile | None]) -> HttpResponse:
    enforce_public_limit(request, throttles.PUBLIC_IMAGE_READS)
    with read_snapshot():
        found = build()
        if found is None:
            raise ApiError(ErrorCode.NOT_FOUND, "There is no such file.", status=404)
        etag = f'"{found.etag}"'
        if matches(request, etag):
            response = HttpResponse(status=304, content_type=found.content_type)
        else:
            response = HttpResponse(found.load(), content_type=found.content_type)
    for name, value in found.headers.items():
        response[name] = value
    response["ETag"] = etag
    response["Cache-Control"] = cache_control(request, IMAGE_CACHE_CONTROL)
    return response


class PublicPagination(EnvelopePageNumberPagination):
    """The public lists (CS-6): a default and a maximum page size of 500, so one page normally holds all."""

    page_size = 500
    max_page_size = 500

    def body(self, data: list[Any]) -> dict[str, Any]:
        """The envelope fields after `ok`, as a dict, so the page can be hashed and answered by
        `public_json`."""
        return {
            "count": self.page.paginator.count,
            "next": self.get_next_link(),
            "previous": self.get_previous_link(),
            "results": data,
        }
