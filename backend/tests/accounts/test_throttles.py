"""Rate limiting and the OTP cooling-off lock (Phase 2 Task 4, checkpoint T4-C).

FR-RBAC-15 / NFR-SEC-8 / FR-TEAM-15l (limits per identifier and per address), NFR-SEC-9 (OTP request frequency
and the cooling-off lock), SD-39 (clock-aligned windows, Retry-After), SD-40 (fail closed), SD-41 (hashed
keys), SD-42 (Redis database 1; in-memory only in tests). The endpoints that use the limiter are Tasks 6, 7
and 9, so these tests drive the mechanism directly; one integration test runs against the local Redis.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import uuid

import pytest
from django.conf import settings
from django.core.cache import cache
from django.core.cache.backends.locmem import LocMemCache
from django.core.cache.backends.redis import RedisCache
from rest_framework.exceptions import Throttled

from apps.accounts import throttles
from apps.accounts.throttles import (
    LOGIN_FAILURES_PER_ACCOUNT,
    LOGIN_FAILURES_PER_ADDRESS,
    OTP_REQUESTS_PER_ACCOUNT,
    RESET_REQUESTS_PER_ACCOUNT,
    SIGNUPS_PER_ADDRESS,
    AttemptLimiter,
    OtpLockout,
    RateLimitStoreUnavailable,
)
from apps.core.cache import UnavailableCache
from apps.core.exception_handler import handle_exception
from apps.festival.models import PlatformSettings

pytestmark = pytest.mark.django_db

WINDOW_15 = 15 * 60
T0 = 1_800_000_000.0  # a multiple of 15 minutes, 30 minutes and 1 hour since the epoch
assert T0 % 3600 == 0


class Clock:
    def __init__(self, now: float = T0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def _limiter(scope, clock=None, store=None) -> AttemptLimiter:
    return AttemptLimiter(scope, cache=store or cache, clock=clock or Clock())


def _handled(exc: Exception):
    return handle_exception(exc, {})


# --- Limits trip at the configured count --------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_failures_are_allowed_up_to_the_limit_and_refused_after_it():
    limiter = _limiter(LOGIN_FAILURES_PER_ACCOUNT)  # 5 per account per 15 minutes (TB-54)
    for _ in range(5):
        assert limiter.check("student@example.com").allowed
        limiter.hit("student@example.com")
    decision = limiter.check("student@example.com")
    assert (decision.allowed, decision.count, decision.limit) == (False, 5, 5)


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_failures_are_limited_per_address_independently_of_the_account():
    limiter = _limiter(LOGIN_FAILURES_PER_ADDRESS)  # 100 per address
    for _ in range(100):
        limiter.hit("10.0.0.7")
    assert not limiter.check("10.0.0.7").allowed
    assert limiter.check("10.0.0.8").allowed
    assert _limiter(LOGIN_FAILURES_PER_ACCOUNT).check("10.0.0.7").allowed  # another scope, another count


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15l", "NFR-SEC-8", scope="infrastructure")
@pytest.mark.parametrize(
    ("scope", "limit"),
    [(OTP_REQUESTS_PER_ACCOUNT, 3), (RESET_REQUESTS_PER_ACCOUNT, 3), (SIGNUPS_PER_ADDRESS, 50)],
)
def test_requests_are_counted_and_the_one_over_the_limit_is_refused(scope, limit):
    limiter = _limiter(scope)
    assert all(limiter.consume("subject").allowed for _ in range(limit))
    refused = limiter.consume("subject")
    assert (refused.allowed, refused.count) == (False, limit + 1)


def test_identifiers_are_normalised_so_case_and_spaces_share_one_count():
    limiter = _limiter(LOGIN_FAILURES_PER_ACCOUNT)
    for identifier in [
        "Student@Example.com",
        " student@example.com",
        "STUDENT@EXAMPLE.COM ",
        "student@example.com",
    ]:
        limiter.hit(identifier)
    limiter.hit("other@example.com")
    assert limiter.check("student@example.com").count == 4
    assert limiter.check("other@example.com").count == 1


# --- Windows (SD-39) ----------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_new_window_starts_from_zero_at_the_clock_aligned_boundary():
    clock = Clock(T0 + WINDOW_15 - 1)  # the last second of a window
    limiter = _limiter(LOGIN_FAILURES_PER_ACCOUNT, clock)
    for _ in range(5):
        limiter.hit("a@example.com")
    assert not limiter.check("a@example.com").allowed
    clock.now = T0 + WINDOW_15  # the boundary: a new window
    assert limiter.check("a@example.com").count == 0


@pytest.mark.parametrize(
    ("offset", "expected"), [(0, 900), (100, 800), (899.2, 1), (899.999, 1), (450.5, 450)]
)
def test_retry_after_is_the_seconds_left_in_the_window(offset, expected):
    decision = _limiter(LOGIN_FAILURES_PER_ACCOUNT, Clock(T0 + offset)).check("a@example.com")
    assert decision.retry_after == expected


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_a_refusal_is_429_rate_limited_with_retry_after():
    limiter = _limiter(OTP_REQUESTS_PER_ACCOUNT, Clock(T0 + 300))
    for _ in range(4):
        decision = limiter.consume("acct-1")
    with pytest.raises(Throttled) as refused:
        decision.enforce()
    response = _handled(refused.value)
    assert response.status_code == 429
    assert response["Retry-After"] == "600"
    assert response.data["ok"] is False and response.data["code"] == "RATE_LIMITED"


def test_an_allowed_decision_enforces_nothing():
    _limiter(OTP_REQUESTS_PER_ACCOUNT).consume("acct-1").enforce()


# --- Settings apply immediately (TB-54, decision 1.12) ------------------------------------------------------


def test_a_lowered_limit_applies_to_the_very_next_check():
    limiter = _limiter(LOGIN_FAILURES_PER_ACCOUNT)
    limiter.hit("a@example.com")
    limiter.hit("a@example.com")
    assert limiter.check("a@example.com").allowed
    PlatformSettings.objects.filter(pk=1).update(login_failures_per_account=2)
    assert not limiter.check("a@example.com").allowed


def test_a_changed_window_length_applies_to_the_very_next_check():
    clock = Clock(T0 + 20 * 60)  # 20 minutes into a 30-minute window, 5 into a 15-minute one
    limiter = _limiter(LOGIN_FAILURES_PER_ACCOUNT, clock)
    assert limiter.check("a@example.com").retry_after == 10 * 60
    PlatformSettings.objects.filter(pk=1).update(login_failure_window_minutes=30)
    assert limiter.check("a@example.com").retry_after == 10 * 60
    PlatformSettings.objects.filter(pk=1).update(login_failure_window_minutes=60)
    assert limiter.check("a@example.com").retry_after == 40 * 60


# --- Keys hold no raw identifier (SD-41) --------------------------------------------------------------------


def test_keys_hold_only_hashes_of_identifiers_and_addresses():
    store = LocMemCache(f"keys-{uuid.uuid4()}", {})
    raw = ["Student.Name@Example.com", "70012345678", "TF26-7K3M9QX2", "203.0.113.9"]
    for identifier in raw:
        _limiter(LOGIN_FAILURES_PER_ACCOUNT, store=store).hit(identifier)
    _fail(OtpLockout(4242, "PASSWORD_RESET", cache=store))
    keys = " ".join(store._cache)
    for identifier in [*raw, "4242", "student.name"]:
        assert identifier.casefold() not in keys.casefold()
    assert throttles.hashed("login-account", "student.name@example.com") in keys


def test_the_hash_is_keyed_by_the_project_secret():
    first = throttles.hashed("login-account", "a@example.com")
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "SECRET_KEY", "another-secret-key-for-this-test-only-0123456789")
        assert throttles.hashed("login-account", "a@example.com") != first


# --- Atomic increments --------------------------------------------------------------------------------------


def _hammer(limiter: AttemptLimiter, identifier: str, threads: int, each: int) -> None:
    errors: list[BaseException] = []

    def work():
        try:
            for _ in range(each):
                limiter.consume(identifier)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    workers = [threading.Thread(target=work) for _ in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
    assert not errors and not any(worker.is_alive() for worker in workers)


def test_concurrent_increments_are_counted_exactly(monkeypatch):
    row = PlatformSettings.objects.get()
    monkeypatch.setattr(throttles, "current_settings", lambda: row)  # threads share no test transaction
    limiter = _limiter(SIGNUPS_PER_ADDRESS)
    _hammer(limiter, "198.51.100.1", threads=8, each=50)
    assert limiter.check("198.51.100.1").count == 400


def _local_redis(prefix: str) -> RedisCache:
    url = os.environ["TF_REDIS_URL"].rsplit("/", 1)[0] + "/1"  # the cache database (SD-42)
    return RedisCache(
        url, {"KEY_PREFIX": prefix, "OPTIONS": {"socket_connect_timeout": 2, "socket_timeout": 2}}
    )


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_integration_with_the_local_redis_counts_atomically_and_expires_its_keys(monkeypatch):
    row = PlatformSettings.objects.get()
    monkeypatch.setattr(throttles, "current_settings", lambda: row)
    store = _local_redis(f"tf-test-{uuid.uuid4().hex}")
    limiter = _limiter(SIGNUPS_PER_ADDRESS, store=store)
    key = limiter._window("198.51.100.2")[0]
    try:
        _hammer(limiter, "198.51.100.2", threads=8, each=25)
        decision = limiter.check("198.51.100.2")
        assert (decision.count, decision.allowed) == (200, False)
        client = store._cache.get_client(store.make_and_validate_key(key))
        assert 0 < client.ttl(store.make_and_validate_key(key)) <= decision.retry_after + 60
    finally:
        store.delete(key)
    assert store.get(key) is None


# --- Fail closed (SD-40) ------------------------------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
@pytest.mark.parametrize("operation", ["check", "hit", "consume"])
def test_an_unconfigured_store_refuses_with_503_rather_than_allowing(operation):
    limiter = _limiter(LOGIN_FAILURES_PER_ACCOUNT, store=UnavailableCache("", {}))
    with pytest.raises(RateLimitStoreUnavailable) as refused:
        getattr(limiter, operation)("a@example.com")
    response = _handled(refused.value)
    assert response.status_code == 503
    assert response.data == {
        "ok": False,
        "message": "This service is temporarily unavailable. Try again shortly.",
        "code": "SERVER_ERROR",
        "errors": {},
    }


def test_an_unreachable_redis_refuses_with_503_and_fails_fast():
    store = RedisCache(
        "redis://127.0.0.1:1/1", {"OPTIONS": {"socket_connect_timeout": 1, "socket_timeout": 1}}
    )
    with pytest.raises(RateLimitStoreUnavailable):
        _limiter(OTP_REQUESTS_PER_ACCOUNT, store=store).consume("acct-1")
    with pytest.raises(RateLimitStoreUnavailable):
        OtpLockout(1, "SIGNUP_VERIFICATION", cache=store).locked_for()


def test_without_tf_cache_url_the_default_store_refuses_everything():
    assert (
        settings.CACHES["default"]["BACKEND"] == "django.core.cache.backends.locmem.LocMemCache"
    )  # tests only
    from config.settings import base

    if base.CACHE_URL:
        assert base.CACHES["default"]["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
    store = UnavailableCache("", {})
    for call in (lambda: store.get("k"), lambda: store.add("k", 0), lambda: store.incr("k")):
        with pytest.raises(Exception, match="TF_CACHE_URL"):
            call()


def test_production_settings_refuse_to_start_without_tf_cache_url():
    env = {k: v for k, v in os.environ.items() if k != "TF_CACHE_URL"}
    env["DJANGO_SETTINGS_MODULE"] = "config.settings.prod"
    result = subprocess.run(
        [sys.executable, "-c", "import django; django.setup()"],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode != 0
    assert "TF_CACHE_URL" in result.stderr


def _fail(lockout: OtpLockout) -> int | None:
    """One counted failed verification, as production does it: reserve, then fail."""
    return lockout.fail(lockout.reserve())


# --- The OTP cooling-off lock (NFR-SEC-9) -------------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_repeated_failed_verifications_lock_for_the_cooling_off_period():
    clock = Clock()
    lockout = OtpLockout(7, "SIGNUP_VERIFICATION", clock=clock)
    for _ in range(4):
        assert _fail(lockout) is None
        assert lockout.locked_for() is None
    assert _fail(lockout) == 15 * 60  # the fifth failure (TB-54)
    assert lockout.locked_for() == 15 * 60
    with pytest.raises(Throttled) as refused:
        lockout.enforce()
    assert _handled(refused.value)["Retry-After"] == "900"
    clock.now += 15 * 60 - 1
    assert lockout.locked_for() == 1
    clock.now += 1
    assert lockout.locked_for() is None
    lockout.enforce()


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_requesting_a_new_otp_neither_clears_failures_nor_lifts_the_lock():
    clock = Clock()
    lockout = OtpLockout(7, "PASSWORD_RESET", clock=clock)
    requests = _limiter(OTP_REQUESTS_PER_ACCOUNT, clock)
    for _ in range(4):
        _fail(lockout)
    requests.consume(7)  # a resend: counted against request frequency, nothing else
    assert _fail(OtpLockout(7, "PASSWORD_RESET", clock=clock)) == 900  # still the fifth failure
    requests.consume(7)
    assert OtpLockout(7, "PASSWORD_RESET", clock=clock).locked_for() == 900


def test_locks_are_per_account_and_per_purpose():
    clock = Clock()
    for _ in range(5):
        _fail(OtpLockout(7, "PASSWORD_RESET", clock=clock))
    assert OtpLockout(7, "PASSWORD_RESET", clock=clock).locked_for() == 900
    assert OtpLockout(7, "SIGNUP_VERIFICATION", clock=clock).locked_for() is None
    assert OtpLockout(8, "PASSWORD_RESET", clock=clock).locked_for() is None


def test_a_success_restarts_the_failure_count():
    lockout = OtpLockout(7, "EMAIL_CHANGE", clock=Clock())
    for _ in range(4):
        _fail(lockout)
    lockout.clear_failures()
    for _ in range(4):
        assert _fail(lockout) is None


def test_the_lockout_reads_its_limits_from_the_current_settings():
    PlatformSettings.objects.filter(pk=1).update(otp_max_failed_verifications=2, otp_cooldown_minutes=1)
    lockout = OtpLockout(7, "SAP_CHANGE", clock=Clock())
    assert _fail(lockout) is None
    assert _fail(lockout) == 60


# --- The default clock (Milestone A: controlled time for rate-limit tests) ---------------------------------


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_the_default_clock_is_resolved_at_construction_and_follows_the_pin(
    _pinned_throttle_clock, monkeypatch
):
    pinned = _pinned_throttle_clock.now
    assert pinned % 3600 == 1 and pinned % WINDOW_15 == 1  # one second into every window size
    limiter, lockout = AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT), OtpLockout(7, "PASSWORD_RESET")
    assert limiter.clock() == pinned and lockout.clock() == pinned
    monkeypatch.setattr(throttles, "_now", lambda: pinned + 999)  # a later pin changes later limiters only
    assert (AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT).clock(), limiter.clock()) == (pinned + 999, pinned)
    assert OtpLockout(7, "PASSWORD_RESET").clock() == pinned + 999 and lockout.clock() == pinned


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_a_counter_never_rolls_into_a_new_window_while_the_clock_is_pinned():
    limiter = AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT)
    for _ in range(5):
        limiter.hit("pinned@example.com")
    assert not AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT).check("pinned@example.com").allowed


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_unpinned_the_production_default_reads_the_wall_clock(_pinned_throttle_clock, monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(throttles, "_now", _pinned_throttle_clock.original)  # what production runs
    monkeypatch.setattr(throttles, "time", SimpleNamespace(time=lambda: 1234.5))
    assert AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT).clock() == 1234.5
    assert OtpLockout(7, "PASSWORD_RESET").clock() == 1234.5
