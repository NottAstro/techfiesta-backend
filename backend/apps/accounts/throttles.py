"""Rate limiting and the OTP cooling-off lock (Phase 2 Task 4, checkpoint T4-C).

FR-RBAC-15 / AT-RBAC-17 (failed authentication limited per account and per source address), NFR-SEC-8 (rate
limits on authentication and OTP endpoints), NFR-SEC-9 (OTP request frequency limited; repeated failed
verification locks for a cooling-off period), FR-TEAM-15l (reset requests limited per account and address).
The consuming endpoints are Tasks 6, 7 and 9; this module is their shared mechanism.

- **Limits are read from `PlatformSettings` on every check** (TB-54, decision 1.12), so an Admin's change
  applies to the very next request.
- **Fixed windows aligned to the clock** (SD-39): a window of W minutes starts at a multiple of W since the
  epoch; its counter lives under a key that names the window, so a new window starts from zero without any
  reset step. `Retry-After` is the number of seconds left in the current window.
- **Atomic increments**: `cache.add` creates the counter once, `cache.incr` increments it (Redis `INCR`).
- **No raw identifiers in the store** (SD-41): emails, SAP IDs, Unique User IDs, account ids and addresses are
  normalised and hashed with `salted_hmac` (keyed by the project secret) before they become part of a key.
- **Fail closed** (SD-40): if the store cannot be reached, the request is refused with 503 `SERVER_ERROR`.
  There is no fallback to a per-process memory cache outside tests. The one exception is the anonymous
  public-content read (4.2a, SD-112): `apps.core.public_content` catches `RateLimitStoreUnavailable` for its
  two scopes only, behind a circuit breaker; every other caller of this module still fails closed.
- **The OTP lock is independent of OTP rows** (NFR-SEC-9): it is keyed by (account, purpose), so requesting a
  new OTP cannot reset the failure count or lift a lock.
- **OTP failure window (SD-98, B-01):** the OTP failure counter is a *sliding* window, not a fixed one. A
  failure continues the run if the previous failure was less than `otp_cooldown_minutes` ago, otherwise the
  run restarts at one. In this store that is `touch(failure key, cooldown)` on every failure that does not set
  the lock (`OtpLockout.fail`); refunds never touch. The same rule is applied to the durable copy kept on the
  OTP row (`EmailOtp.attempt_count` / `last_failed_at`, see `credentials.verify_otp`), which survives the loss
  of this store and answers `OTP_INVALID`, never 429: only this store produces a 429. Both stores must agree
  on the attempt at which they lock, for known and unknown identifiers alike (SD-62). AUD-28 and B-01 are
  handled in `credentials.py`.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from django.core.cache import cache as default_cache
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import Throttled

from apps.core.errors import ApiError, ErrorCode
from apps.festival.service import current_settings

logger = logging.getLogger("apps.accounts.throttles")

RATE_LIMITED_MESSAGE = "Too many attempts. Try again later."
STORE_UNAVAILABLE_MESSAGE = "This service is temporarily unavailable. Try again shortly."


@dataclass(frozen=True)
class Scope:
    """One limited action: its name in keys and the two `PlatformSettings` fields that size it."""

    name: str
    limit_setting: str
    window_setting: str  # minutes
    multiplier: int = 1  # 4.5 (review M-2): a global cap is a multiple of a per-address setting
    # 4.6e CI-14: a scope sized by code constants instead of settings (no festival migration). When `limit`
    # is set, `limit_setting` and `window_setting` are unused and `window_minutes` is the window.
    limit: int | None = None
    window_minutes: int | None = None


LOGIN_FAILURES_PER_ACCOUNT = Scope(
    "login-account", "login_failures_per_account", "login_failure_window_minutes"
)
LOGIN_FAILURES_PER_ADDRESS = Scope("login-address", "login_failures_per_ip", "login_failure_window_minutes")
RESET_REQUESTS_PER_ACCOUNT = Scope(
    "reset-account", "reset_requests_per_account", "reset_request_window_minutes"
)
RESET_REQUESTS_PER_ADDRESS = Scope("reset-address", "reset_requests_per_ip", "reset_request_window_minutes")
SIGNUPS_PER_ADDRESS = Scope("signup-address", "signups_per_ip", "signup_window_minutes")
OTP_REQUESTS_PER_ACCOUNT = Scope("otp-requests", "otp_requests_per_window", "otp_request_window_minutes")
# Task 9 (SD-62, IMP-17): failed credential verifications (OTPs, reset and setup tokens) per source address,
# and wrong current passwords per account (IMP-21). Sized by the login-failure settings: no new setting, no
# migration.
CREDENTIAL_FAILURES_PER_ADDRESS = Scope(
    "credential-address", "login_failures_per_ip", "login_failure_window_minutes"
)
PASSWORD_CHANGE_FAILURES_PER_ACCOUNT = Scope(
    "change-account", "login_failures_per_account", "login_failure_window_minutes"
)
# 4.2a (SD-112, H-2): the anonymous public-content scopes, one per address (a campus NAT address, an IPv6
# /64). Their limits are Admin-editable like every other (TB-54); the window setting is shared.
PUBLIC_JSON_READS = Scope("public-json", "public_reads_per_ip", "public_read_window_minutes")
PUBLIC_IMAGE_READS = Scope("public-image", "public_image_reads_per_ip", "public_read_window_minutes")
# 4.6a1 ED-05 (A-M6): created checkout orders per account, which bounds hoarding by repeated resubmission
# after
# an unpaid expiry (no cooldown, a team control). Sized by the login-failure per-account settings, so there is
# no new setting (the Task 9 precedent); fails closed like every scope here (SD-40).
CHECKOUT_SUBMISSIONS_PER_ACCOUNT = Scope(
    "checkout-account", "login_failures_per_account", "login_failure_window_minutes"
)

# 4.12a (RD-15, NFR-SEC-8, SD-40): the redemption scopes, Admin-editable and fail-closed like the others.
# Scans
# and starts are counted per participant, code misses per stall; one window setting is shared.
REDEMPTION_SCANS = Scope("redeem-scan", "redemption_scans_per_participant", "redemption_limit_window_minutes")
REDEMPTION_STARTS = Scope(
    "redeem-start", "redemption_starts_per_participant", "redemption_limit_window_minutes"
)
REDEMPTION_CODE_MISSES = Scope(
    "redeem-code-miss", "redemption_code_misses_per_stall", "redemption_limit_window_minutes"
)

# 4.5 (reviews M-2, H-3; plan PY-17): payment webhooks that fail verification are counted per address (an IPv6
# address by its /64, `public_content.address_key`) and in total, so forged traffic cannot grow the audit log
# without bound; beyond either limit a rejection is logged, answered 429 and not audited. Sized by the
# login-failure settings: no new setting. A verified webhook never consults the store.
WEBHOOK_REJECTIONS_PER_ADDRESS = Scope(
    "webhook-address", "login_failures_per_ip", "login_failure_window_minutes"
)
WEBHOOK_REJECTIONS_GLOBAL = Scope(
    "webhook-global", "login_failures_per_ip", "login_failure_window_minutes", multiplier=10
)
# 4.5 (review H-3): gateway order creations per payer. Each one is a call to the payment gateway, so a payer
# who loops cannot run up gateway traffic; counted only when a gateway call is about to be made, and the
# check fails closed (store unavailable: 503).
PAYMENT_ORDERS_PER_ACCOUNT = Scope(
    "payment-account", "login_failures_per_account", "login_failure_window_minutes"
)
# 4.11a (TU-15, NFR-SEC-8 "top-up initiation", SD-40): top-up initiations per participant. Admin-editable and
# fail-closed like the others.
TOPUP_INITIATIONS = Scope(
    "topup-initiations", "topup_initiations_per_participant", "topup_initiation_window_minutes"
)

# 4.13a (AC-16, NFR-SEC-8, SD-40): accommodation submissions per account; Admin-editable, fail-closed.
ACCOMMODATION_SUBMISSIONS = Scope(
    "accommodation-submit", "accommodation_submissions_per_account", "accommodation_submission_window_minutes"
)

# 4.6c1 TM-9 (NFR-SEC-10, SD-40; review M-1): the team-member key lookups of one account. Charged once per
# DISTINCT key per window (`DistinctKeyLimiter`), Admin-editable, fail-closed.
TEAM_LOOKUPS_PER_ACCOUNT = Scope("team-lookup", "team_lookups_per_account", "team_lookup_window_minutes")
# 4.6e (CI-14, NFR-SEC-8, SD-40): check-in scans per staff account per minute, and key lookups (the
# enumeration surface) per staff account per five minutes. Code constants, fail-closed like every scope here.
CHECKIN_SCANS = Scope("checkin-scan", "", "", limit=240, window_minutes=1)
CHECKIN_LOOKUPS = Scope("checkin-lookup", "", "", limit=30, window_minutes=5)
# 4.8b (ED-43, NFR-SEC-8 "result upload", SD-40): result-file uploads per staff account. A code constant,
# fail-closed; no SRS or owner number exists.
RESULT_UPLOADS = Scope("result-upload", "", "", limit=30, window_minutes=10)
# ED-C4 (NFR-SEC-8, SD-40): account recoveries per Admin, refused attempts included. A code constant,
# fail-closed; no SRS or owner number exists.
ACCOUNT_RECOVERIES = Scope("account-recovery", "", "", limit=10, window_minutes=60)


class RateLimitStoreUnavailable(ApiError):
    """The rate-limit store cannot be used; the request is refused, never allowed (SD-40)."""

    def __init__(self) -> None:
        super().__init__(ErrorCode.SERVER_ERROR, STORE_UNAVAILABLE_MESSAGE, status=503)


def normalise(identifier: object) -> str:
    return str(identifier).strip().casefold()


def hashed(kind: str, identifier: object) -> str:
    """A keyed hash of a normalised identifier (SD-41); useless without the project secret."""
    return salted_hmac(f"techfiesta.throttle.{kind}", normalise(identifier), algorithm="sha256").hexdigest()


# Operations whose ValueError means "the key is missing" (an expired counter), which callers retry or skip.
_MISSING_KEY_OPERATIONS = frozenset({"incr", "decr"})

# 4.2a (H-2): the public-content check fails open behind a circuit breaker that logs ONE warning per opening.
# Inside this context a store failure is raised but not logged at ERROR, so a stalled store does not also
# write an error line for every request that reaches it before the breaker opens.
_quiet_failures: ContextVar[bool] = ContextVar("tf_throttle_quiet_failures", default=False)


@contextmanager
def quiet_store_failures() -> Iterator[None]:
    token = _quiet_failures.set(True)
    try:
        yield
    finally:
        _quiet_failures.reset(token)


def _store(operation: Callable, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except Exception as exc:  # any store failure, whatever the backend raises
        # N-1: only a missing key on incr/decr is expected. A ValueError from any other operation (for example
        # unreadable data on `get`) is a real store fault and is logged as one.
        if isinstance(exc, ValueError) and getattr(operation, "__name__", "") in _MISSING_KEY_OPERATIONS:
            logger.debug("Rate-limit counter not found")
        elif _quiet_failures.get():
            logger.debug("Rate-limit store unavailable: %s", type(exc).__name__)
        else:
            logger.error("Rate-limit store unavailable: %s", type(exc).__name__)
        raise RateLimitStoreUnavailable from exc


@dataclass(frozen=True)
class Decision:
    allowed: bool
    count: int
    limit: int
    retry_after: int  # seconds left in the current window

    def enforce(self) -> None:
        """Refuse with 429 `RATE_LIMITED` and `Retry-After` when not allowed (TB-41)."""
        if not self.allowed:
            raise Throttled(wait=self.retry_after, detail=RATE_LIMITED_MESSAGE)


def _now() -> float:
    """The default clock, looked up when a limiter is built (not bound at import), so tests can pin it."""
    return time.time()


def _increment_counter(cache, key: str, *, timeout: int) -> int:
    """Atomically count one on `key`, creating it with a lifetime of `timeout` seconds.

    Django's Redis backend runs `incr` as EXISTS then INCRBY, so a key that expires in between is re-created
    by INCRBY without any expiry. Whenever the counter starts from one (fresh or re-created) its lifetime is
    therefore set again with `touch` (DR-3)."""
    for attempt in range(2):  # the counter could expire between add and incr; create it again once
        _store(cache.add, key, 0, timeout=timeout)
        try:
            value = _store(cache.incr, key)
        except RateLimitStoreUnavailable as exc:
            if not isinstance(exc.__cause__, ValueError):
                raise
            continue
        if value == 1 or attempt:
            _store(cache.touch, key, timeout)
        return value
    if _quiet_failures.get():
        logger.debug("Rate-limit counter could not be created")
    else:
        logger.error("Rate-limit counter could not be created")  # N-1: the give-up is a fault, not a miss
    raise RateLimitStoreUnavailable


def _decrement_counter(cache, key: str) -> None:
    """Undo one increment of `key`: never below zero, and a no-op when the key has expired (AUD-04)."""
    try:
        value = _store(cache.decr, key)
    except RateLimitStoreUnavailable as exc:
        if isinstance(exc.__cause__, ValueError):  # the window's counter has expired: nothing to undo
            return
        raise
    if value < 0:  # a counter re-created at zero meanwhile: put it back
        try:
            _store(cache.incr, key)
        except RateLimitStoreUnavailable as exc:
            if not isinstance(exc.__cause__, ValueError):
                raise


class Reservation:
    """One unit reserved on a failure counter before an attempt (AUD-04).

    The reservation *is* the counted failure: keep it when the attempt fails; `refund()` it when the attempt
    succeeds or ends in anything that is not a counted failure. It remembers the window key it incremented,
    so a refund after the window rolled over touches the old window only (or nothing, once that has expired).
    The `otp-fail` key has no window in its name: `fail()` and `clear_failures()` delete it, so a refund made
    after it was deleted or re-created can lower the next round's count by at most the number of requests in
    flight. This is an accepted residual (DR-2).
    """

    def __init__(self, cache, key: str, count: int) -> None:
        self.cache = cache
        self.key = key
        self.count = count  # the counter's value right after this reservation
        self._settled = False

    def settle(self) -> None:
        """The reservation stays counted (a failure); a later `refund()` does nothing."""
        self._settled = True

    def refund(self) -> None:
        """Give the unit back, once. A store fault here is logged, not raised: the request already has its
        outcome, and an uncorrected count only makes the limit stricter (fail safe)."""
        if self._settled:
            return
        self._settled = True
        try:
            _decrement_counter(self.cache, self.key)
        except RateLimitStoreUnavailable:
            logger.warning("Rate-limit refund skipped: store unavailable")


class Reservations:
    """The reservations one request holds (for example address and account); refunded together."""

    def __init__(self) -> None:
        self._held: list[Reservation] = []

    def reserve(self, limiter: AttemptLimiter, identifier: object) -> Reservation:
        reservation = limiter.reserve(identifier)
        self._held.append(reservation)
        return reservation

    def keep(self) -> None:
        """The attempt failed: every reservation held stays counted, and a later `refund()` skips them."""
        for reservation in self._held:
            reservation.settle()

    def refund(self) -> None:
        """Refund every reservation not kept (idempotent)."""
        for reservation in reversed(self._held):
            reservation.refund()


class AttemptLimiter:
    """Counts attempts per (scope, identifier) in fixed, clock-aligned windows.

    Two uses:
    - **failures** (login): `reserve()` before trying, then keep the reservation for a failure or `refund()`
      it otherwise (AUD-04: the check and the count are one atomic step, so concurrent attempts cannot all
      pass the check). Attempt number n is allowed while n <= limit, so the limit-th failure is the last one
      allowed. `check()` and `hit()` remain for callers that count after the fact.
    - **requests** (reset, signup, OTP requests): `consume()` counts the request and refuses it once the count
      exceeds the limit.
    """

    def __init__(self, scope: Scope, *, cache=None, clock: Callable[[], float] | None = None) -> None:
        self.scope = scope
        self.cache = cache if cache is not None else default_cache
        self.clock = clock if clock is not None else _now

    def _window(self, identifier: object) -> tuple[str, int, int, int]:
        if self.scope.limit is not None and self.scope.window_minutes is not None:
            limit = self.scope.limit * self.scope.multiplier
            seconds = self.scope.window_minutes * 60
        else:
            row = current_settings()
            limit = getattr(row, self.scope.limit_setting) * self.scope.multiplier
            seconds = getattr(row, self.scope.window_setting) * 60
        now = self.clock()
        start = int(now // seconds) * seconds
        retry_after = max(1, math.ceil(start + seconds - now))
        key = f"rl:{self.scope.name}:{seconds}:{start}:{hashed(self.scope.name, identifier)}"
        return key, limit, seconds, retry_after

    def check(self, identifier: object) -> Decision:
        key, limit, _, retry_after = self._window(identifier)
        count = _store(self.cache.get, key, 0)
        return Decision(count < limit, count, limit, retry_after)

    def hit(self, identifier: object) -> Decision:
        key, limit, seconds, retry_after = self._window(identifier)
        count = self._increment(key, timeout=retry_after + 60)
        return Decision(count < limit, count, limit, retry_after)

    def consume(self, identifier: object) -> Decision:
        key, limit, seconds, retry_after = self._window(identifier)
        count = self._increment(key, timeout=retry_after + 60)
        return Decision(count <= limit, count, limit, retry_after)

    def reserve(self, identifier: object) -> Reservation:
        """Atomically take one unit of the window's failure allowance, or refuse (429, same Retry-After as
        `check().enforce()`): an over-limit reservation undoes its own increment before refusing."""
        key, limit, _, retry_after = self._window(identifier)
        count = self._increment(key, timeout=retry_after + 60)
        reservation = Reservation(self.cache, key, count)
        if count > limit:
            reservation.refund()
            raise Throttled(wait=retry_after, detail=RATE_LIMITED_MESSAGE)
        return reservation

    def _increment(self, key: str, *, timeout: int) -> int:
        return _increment_counter(self.cache, key, timeout=timeout)


class DistinctKeyLimiter:
    """A per-identifier budget that counts DISTINCT subjects per window (4.6c1 review M-1; NFR-SEC-10).

    Enumeration resistance is about how many different keys one account can try, so a key already charged to
    this identifier in the current window is free: a leader of a large team who validates, then submits, pays
    once per member. Each charged subject leaves a marker (`cache.add`, the atomic "first time" test) next to
    the window's counter; both keys carry only keyed hashes (SD-41). A charge that would pass the limit
    undoes its own markers and counts, then refuses with 429; a store fault is a 503 (SD-40). Nothing else is
    ever refunded."""

    def __init__(self, scope: Scope, *, cache=None, clock: Callable[[], float] | None = None) -> None:
        self.limiter = AttemptLimiter(scope, cache=cache, clock=clock)

    def charge(self, identifier: object, subjects: Iterable[object]) -> int:
        """Charge the subjects not yet charged this window; returns how many were new."""
        limiter = self.limiter
        key, limit, _, retry_after = limiter._window(identifier)
        timeout = retry_after + 60
        fresh: list[str] = []
        for subject in sorted({normalise(item) for item in subjects}):
            marker = f"{key}:k:{hashed(limiter.scope.name + '-key', subject)}"
            if _store(limiter.cache.add, marker, 1, timeout=timeout):
                fresh.append(marker)
        counted = 0
        exceeded = False
        try:
            for _ in fresh:
                value = _increment_counter(limiter.cache, key, timeout=timeout)
                counted += 1
                if value > limit:
                    exceeded = True
                    break
        except BaseException:
            self._undo(key, fresh, counted)
            raise
        if exceeded:
            self._undo(key, fresh, counted)
            raise Throttled(wait=retry_after, detail=RATE_LIMITED_MESSAGE)
        return len(fresh)

    def _undo(self, key: str, markers: list[str], counted: int) -> None:
        cache = self.limiter.cache
        for marker in markers:
            try:
                _store(cache.delete, marker)
            except RateLimitStoreUnavailable:
                logger.warning("Team lookup marker undo skipped: store unavailable")
        for _ in range(counted):
            try:
                _decrement_counter(cache, key)
            except RateLimitStoreUnavailable:
                logger.warning("Team lookup refund skipped: store unavailable")
                break


class OtpLockout:
    """The NFR-SEC-9 cooling-off lock for one (account, purpose).

    `account_id` names the account; `account_id=None` with `identifier=` locks an identifier that names no
    account, so a lock never reveals whether an account exists (SD-62).

    `otp_max_failed_verifications` failures within one cooling-off period lock verification for
    `otp_cooldown_minutes`. The state lives in the store, keyed by the hashed account id and purpose, never
    on an OTP row, so a resend (a new OTP row) neither clears the failures nor lifts the lock.
    """

    def __init__(
        self,
        account_id: int | None,
        purpose: str,
        *,
        identifier: object = None,
        cache=None,
        clock: Callable[[], float] | None = None,
    ):
        self.cache = cache if cache is not None else default_cache
        self.clock = clock if clock is not None else _now
        if account_id is not None:
            subject = hashed("otp", f"{account_id}:{purpose}")
        else:  # SD-62: an identifier that names no account is locked the same way, under its own hashed key
            subject = hashed("otp", f"id:{normalise(identifier)}:{purpose}")
        self._failures_key = f"otp-fail:{subject}"
        self._lock_key = f"otp-lock:{subject}"

    def locked_for(self) -> int | None:
        """Seconds until the lock lifts, or None when verification may be attempted."""
        until = _store(self.cache.get, self._lock_key)
        if until is None:
            return None
        remaining = math.ceil(until - self.clock())
        return remaining if remaining > 0 else None

    def enforce(self) -> None:
        remaining = self.locked_for()
        if remaining is not None:
            raise Throttled(wait=remaining, detail=RATE_LIMITED_MESSAGE)

    def reserve(self) -> Reservation:
        """Refuse while locked, then atomically reserve one failure in the cooling-off period (AUD-04).

        Keep the reservation for a failed verification (`fail()`), `refund()` it for any outcome that is not
        a counted failure, pass it to `clear_failures()` on success. A reservation beyond the allowed number
        undoes itself and is refused like a locked verification."""
        self.enforce()
        row = current_settings()
        cooldown = row.otp_cooldown_minutes * 60
        count = _increment_counter(self.cache, self._failures_key, timeout=cooldown)
        reservation = Reservation(self.cache, self._failures_key, count)
        # DR-1: `fail()` sets the lock and then deletes the counter. A request that passed `enforce()` just
        # before the lock was set would re-create the counter at one and get a guess during the lock, so the
        # lock is read again after the increment: if it is set now, this reservation is undone and refused.
        remaining = self.locked_for()
        if remaining is not None:
            reservation.refund()
            raise Throttled(wait=remaining, detail=RATE_LIMITED_MESSAGE)
        # Only concurrent attempts get here: the lock is set at the maximum.
        if count > row.otp_max_failed_verifications:
            reservation.refund()
            raise Throttled(wait=cooldown, detail=RATE_LIMITED_MESSAGE)
        return reservation

    def fail(self, reservation: Reservation) -> int | None:
        """The reserved attempt failed: its reservation stays counted; returns the lock's length in seconds
        if this failure reached the limit and set the lock."""
        reservation.settle()
        row = current_settings()
        cooldown = row.otp_cooldown_minutes * 60
        if reservation.count < row.otp_max_failed_verifications:
            # SD-98 sliding window: every failure that does not set the lock renews the counter's lifetime, so
            # the run continues while failures arrive less than one cooldown apart, exactly as the durable
            # `EmailOtp.last_failed_at` rule does. A refund never touches (it is not a failure).
            _store(self.cache.touch, self._failures_key, cooldown)
            return None
        # The lock is set BEFORE the counter is deleted: a reservation that increments in between must find
        # the lock when it re-reads it (`reserve`, DR-1). The reverse order would leave a window with neither.
        _store(self.cache.set, self._lock_key, self.clock() + cooldown, timeout=cooldown)
        _store(self.cache.delete, self._failures_key)
        return cooldown

    def clear_failures(self, reservation: Reservation | None = None) -> None:
        """After a successful verification the failure count starts again; an active lock is not lifted.
        The success's own reservation (if any) is spent with that count, never refunded after."""
        if reservation is not None:
            reservation.settle()
        _store(self.cache.delete, self._failures_key)
