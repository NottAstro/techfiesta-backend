"""Failure limits are reserved atomically before the attempt (AUD-04; FR-RBAC-15, NFR-SEC-8, NFR-SEC-9,
FR-TEAM-15l).

The defect: a limit was read before an attempt and counted after it, so N concurrent attempts all passed the
check. Now `AttemptLimiter.reserve` / `OtpLockout.reserve` take one unit atomically (an over-limit reservation
undoes itself and is refused), a failure keeps its reservation as the counted failure, and every other outcome
refunds it. The unit tests and the concurrency test use a private in-memory store and need no database; the
service-level tests drive the real endpoints and prove that sequential behaviour did not change.
"""

from __future__ import annotations

import logging
import threading
import uuid
from types import SimpleNamespace

import pytest
from django.core.cache.backends.locmem import LocMemCache
from django.db import DatabaseError
from rest_framework.exceptions import Throttled

from apps.accounts import credentials, throttles
from apps.accounts.models import AccountState, EmailOtp, OtpPurpose, SecurityState
from apps.accounts.services import approval
from apps.accounts.services import password as password_service
from apps.accounts.throttles import (
    LOGIN_FAILURES_PER_ACCOUNT,
    LOGIN_FAILURES_PER_ADDRESS,
    PASSWORD_CHANGE_FAILURES_PER_ACCOUNT,
    AttemptLimiter,
    OtpLockout,
    Reservations,
)
from tests.accounts.auth_api import PASSWORD, Api, account, refused

WINDOW = 15 * 60
T0 = 1_800_000_000.0  # a multiple of every window size
LIMIT = 5


class Clock:
    def __init__(self, now: float = T0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def settings_row(monkeypatch):
    """Limits as the TB-54 defaults, without a database (threads and these tests share no transaction)."""
    row = SimpleNamespace(
        login_failures_per_account=LIMIT,
        login_failures_per_ip=100,
        login_failure_window_minutes=15,
        otp_max_failed_verifications=LIMIT,
        otp_cooldown_minutes=15,
    )
    monkeypatch.setattr(throttles, "current_settings", lambda: row)
    return row


@pytest.fixture
def store():
    return LocMemCache(f"reservation-{uuid.uuid4()}", {})


def _limiter(store, clock=None) -> AttemptLimiter:
    return AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT, cache=store, clock=clock or Clock())


def _key(limiter: AttemptLimiter, identifier: str = "subject") -> str:
    return limiter._window(identifier)[0]


# --- Reserve and refund, without a database -----------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_a_reservation_beyond_the_limit_undoes_its_increment_and_is_refused_with_retry_after(
    settings_row, store
):
    limiter = _limiter(store, Clock(T0 + 300))
    for _ in range(LIMIT):
        limiter.reserve("subject")
    for _ in range(3):  # repeated refusals never inflate the counter
        with pytest.raises(Throttled) as refused_attempt:
            limiter.reserve("subject")
        assert refused_attempt.value.wait == 600  # the seconds left in the window, as `check().enforce()`
    assert store.get(_key(limiter)) == LIMIT


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_refund_gives_the_unit_back_once_and_never_goes_below_zero(settings_row, store):
    limiter = _limiter(store)
    key = _key(limiter)
    reservation = limiter.reserve("subject")
    assert store.get(key) == 1
    reservation.refund()
    reservation.refund()  # idempotent
    assert store.get(key) == 0
    held = limiter.reserve("subject")
    store.delete(key)
    store.add(key, 0)  # the counter was re-created at zero meanwhile
    held.refund()
    assert store.get(key) == 0  # put back, never -1


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_refund_after_the_window_rolled_over_touches_only_its_own_window_and_an_expired_one_not_at_all(
    settings_row, store
):
    clock = Clock(T0 + WINDOW - 1)
    limiter = _limiter(store, clock)
    first_key = _key(limiter)
    first = limiter.reserve("subject")
    clock.now = T0 + WINDOW  # a new window
    second_key = _key(limiter)
    assert second_key != first_key
    limiter.reserve("subject")
    first.refund()
    assert (store.get(first_key), store.get(second_key)) == (0, 1)
    expired = limiter.reserve("subject")  # window 2, count 2
    store.delete(second_key)  # the window's counter has expired
    expired.refund()
    assert store.get(second_key) is None  # nothing re-created, nothing raised


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_failure_keeps_its_reservation_and_the_next_attempt_over_the_limit_is_refused(settings_row, store):
    limiter = _limiter(store)
    held = Reservations()
    for _ in range(LIMIT):  # attempts 1..5 are allowed and each failure is counted once
        held.reserve(limiter, "subject")
    held.keep()
    held.refund()  # kept reservations are not refunded
    assert store.get(_key(limiter)) == LIMIT
    with pytest.raises(Throttled):  # attempt 6, the same attempt number as the check-then-hit sequence
        limiter.reserve("subject")


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_successes_refund_so_any_number_of_them_never_lock(settings_row, store):
    limiter = _limiter(store)
    for _ in range(LIMIT * 3):
        limiter.reserve("subject").refund()
    assert store.get(_key(limiter)) == 0
    for _ in range(LIMIT):
        limiter.reserve("subject")  # the full allowance is still there


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_reservations_refund_the_ones_taken_when_a_later_limit_refuses(settings_row, store):
    address, per_account = _limiter(store), _limiter(store)
    for _ in range(LIMIT):
        per_account.reserve("account:1")
    held = Reservations()
    held.reserve(address, "10.0.0.1")
    with pytest.raises(Throttled):
        held.reserve(per_account, "account:1")
    held.refund()
    assert store.get(_key(address, "10.0.0.1")) == 0  # the address was not charged for the account's refusal


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_an_unavailable_store_still_fails_closed_on_reserve(settings_row):
    from apps.core.cache import UnavailableCache

    limiter = AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT, cache=UnavailableCache("", {}), clock=Clock())
    with pytest.raises(throttles.RateLimitStoreUnavailable):
        limiter.reserve("subject")


# --- The lockout ------------------------------------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_the_lockout_locks_on_the_same_failure_as_before_and_refuses_the_next_attempt(settings_row, store):
    clock = Clock()
    lockout = OtpLockout(7, "PASSWORD_RESET", cache=store, clock=clock)
    for _ in range(LIMIT - 1):
        assert lockout.fail(lockout.reserve()) is None
    assert lockout.fail(lockout.reserve()) == WINDOW  # the fifth failure sets the lock
    with pytest.raises(Throttled) as locked:
        lockout.reserve()
    assert locked.value.wait == WINDOW


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_a_refunded_or_successful_verification_is_not_a_failure(settings_row, store):
    lockout = OtpLockout(7, "PASSWORD_RESET", cache=store, clock=Clock())
    for _ in range(LIMIT - 1):
        lockout.fail(lockout.reserve())
    lockout.reserve().refund()  # an expired code: not counted
    assert store.get(lockout._failures_key) == LIMIT - 1  # the refund itself, before any clear can mask it
    lockout.clear_failures(lockout.reserve())  # a success: the count starts again
    assert store.get(lockout._failures_key) is None
    for _ in range(LIMIT - 1):
        assert lockout.fail(lockout.reserve()) is None  # still no lock


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_a_lockout_reservation_over_the_maximum_undoes_itself(settings_row, store):
    lockout = OtpLockout(7, "PASSWORD_RESET", cache=store, clock=Clock())
    reservations = [lockout.reserve() for _ in range(LIMIT)]  # five in flight, no failure decided yet
    with pytest.raises(Throttled):
        lockout.reserve()
    assert store.get(lockout._failures_key) == LIMIT
    for reservation in reservations:
        reservation.refund()
    assert store.get(lockout._failures_key) == 0


# --- Concurrency ------------------------------------------------------------------------------------------


def _race(reserve, threads: int) -> tuple[int, int, list[BaseException]]:
    barrier = threading.Barrier(threads, timeout=30)
    results: list[str] = []
    errors: list[BaseException] = []

    def work():
        try:
            barrier.wait()
            try:
                reserve()
                results.append("allowed")
            except Throttled:
                results.append("refused")
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    workers = [threading.Thread(target=work) for _ in range(threads)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(60)
    assert not any(worker.is_alive() for worker in workers)
    return results.count("allowed"), results.count("refused"), errors


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_concurrent_reservations_let_exactly_the_limit_through(settings_row, store):
    limiter = _limiter(store)
    allowed, refused_count, errors = _race(lambda: limiter.reserve("subject"), threads=40)
    assert not errors
    assert (allowed, refused_count) == (LIMIT, 40 - LIMIT)
    assert store.get(_key(limiter)) == LIMIT  # refusals undid their own increments


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_concurrent_lockout_reservations_let_exactly_the_maximum_through(settings_row, store):
    lockout = OtpLockout(7, "PASSWORD_RESET", cache=store, clock=Clock())
    allowed, refused_count, errors = _race(lockout.reserve, threads=40)
    assert not errors
    assert (allowed, refused_count) == (LIMIT, 40 - LIMIT)
    assert store.get(lockout._failures_key) == LIMIT


# --- Services: sequential behaviour is unchanged ------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_successful_logins_are_refunded_so_five_of_them_never_lock_and_never_count():
    person = account()
    api = Api()
    for _ in range(LIMIT + 2):
        assert api.login(person.email).status_code == 200
    assert AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT).check(f"account:{person.pk}").count == 0
    assert AttemptLimiter(LOGIN_FAILURES_PER_ADDRESS).check("127.0.0.1").count == 0
    for _ in range(LIMIT):  # the whole allowance is still there
        refused(api.login(person.email, "wrong password"), 401, "INVALID_CREDENTIALS")
    refused(api.login(person.email), 429, "RATE_LIMITED")


@pytest.mark.django_db
@pytest.mark.srs("FR-RBAC-15", "AT-RBAC-17", scope="infrastructure")
def test_a_success_between_failures_does_not_count_and_the_limit_trips_on_the_same_attempt_as_before():
    person = account()
    api = Api()
    for _ in range(LIMIT - 1):
        refused(api.login(person.email, "wrong password"), 401, "INVALID_CREDENTIALS")
    assert api.login(person.email).status_code == 200  # attempt 5 is allowed, succeeds, and is refunded
    refused(api.login(person.email, "wrong password"), 401, "INVALID_CREDENTIALS")  # the fifth failure
    refused(api.login(person.email), 429, "RATE_LIMITED")  # attempt 6 over the limit, the right password too
    assert AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT).check(f"account:{person.pk}").count == LIMIT


@pytest.mark.django_db
@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_refusal_by_the_account_limit_does_not_charge_the_address():
    person = account()
    api = Api()
    for _ in range(LIMIT):
        refused(api.login(person.email, "wrong password"), 401, "INVALID_CREDENTIALS")
    refused(api.login(person.email, "wrong password"), 429, "RATE_LIMITED")
    refused(api.login(person.email, "wrong password"), 429, "RATE_LIMITED")
    assert AttemptLimiter(LOGIN_FAILURES_PER_ADDRESS).check("127.0.0.1").count == LIMIT  # not LIMIT + 2


@pytest.mark.django_db
@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_successful_password_change_is_refunded_and_a_wrong_current_stays_counted():
    person = account()
    api = Api()
    assert api.login(person.email).status_code == 200
    change = "/api/auth/password/change"
    new = "a brand new horse battery staple"
    key = f"account:{person.pk}"
    refused(api.post(change, {"current": "wrong", "next": new}), 401, "INVALID_CREDENTIALS")
    assert AttemptLimiter(PASSWORD_CHANGE_FAILURES_PER_ACCOUNT).check(key).count == 1
    assert api.post(change, {"current": PASSWORD, "next": new}).status_code == 200
    assert (
        AttemptLimiter(PASSWORD_CHANGE_FAILURES_PER_ACCOUNT).check(key).count == 1
    )  # the success added none


# --- DR-1: the lock set between the lock check and the increment -------------------------------------------


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_a_lock_set_between_the_lock_check_and_the_increment_refuses_and_leaves_no_count(settings_row, store):
    clock = Clock()
    lockout = OtpLockout(7, "PASSWORD_RESET", cache=store, clock=clock)
    rival = OtpLockout(7, "PASSWORD_RESET", cache=store, clock=clock)
    for _ in range(LIMIT - 1):
        rival.fail(rival.reserve())
    enforce = lockout.enforce

    def enforce_then_the_rival_fails_and_locks():
        enforce()  # passes: no lock yet
        assert rival.fail(rival.reserve()) == WINDOW  # the fifth failure sets the lock, deletes the counter

    lockout.enforce = enforce_then_the_rival_fails_and_locks
    with pytest.raises(Throttled) as locked:
        lockout.reserve()  # increments the deleted counter back to one, then must see the lock
    assert locked.value.wait == WINDOW
    assert not store.get(lockout._failures_key)  # None or 0: the reservation was undone


# --- DR-3: a re-created counter keeps a lifetime; RV-5: an expected miss is not an error -----------


class TouchRecordingCache(LocMemCache):
    """Records `touch` calls; `lose_first_incr` makes the first `incr` find the key gone (expired between
    EXISTS and INCRBY on Redis)."""

    def __init__(self, name, params):
        super().__init__(name, params)
        self.touched: list[tuple[str, int]] = []
        self.lose_first_incr = False

    def incr(self, key, delta=1, version=None):
        if self.lose_first_incr:
            self.lose_first_incr = False
            self.delete(key)
            raise ValueError(f"Key '{key}' not found")
        return super().incr(key, delta, version)

    def touch(self, key, timeout=0, version=None):
        self.touched.append((key, timeout))
        return super().touch(key, timeout, version)


@pytest.fixture
def touching_store():
    return TouchRecordingCache(f"touch-{uuid.uuid4()}", {})


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-9", scope="infrastructure")
def test_a_fresh_counter_is_given_its_lifetime_and_later_increments_do_not_touch_it(
    settings_row, touching_store
):
    limiter = _limiter(touching_store, Clock(T0 + 300))
    key = _key(limiter)
    limiter.reserve("subject")
    limiter.reserve("subject")
    assert touching_store.touched == [(key, 600 + 60)]  # once, at the fresh counter, with its full lifetime
    lockout = OtpLockout(7, "PASSWORD_RESET", cache=touching_store, clock=Clock())
    lockout.reserve()
    assert touching_store.touched[-1] == (lockout._failures_key, WINDOW)


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_a_counter_that_expired_between_add_and_incr_is_re_created_with_a_lifetime(
    settings_row, touching_store
):
    limiter = _limiter(touching_store)
    key = _key(limiter)
    touching_store.lose_first_incr = True
    assert limiter.reserve("subject").count == 1
    assert touching_store.touched == [(key, WINDOW + 60)]
    assert touching_store.get(key) == 1


@pytest.mark.srs("FR-RBAC-15", scope="infrastructure")
def test_refunding_a_counter_that_has_gone_is_not_logged_as_an_error(settings_row, store, caplog):
    limiter = _limiter(store)
    reservation = limiter.reserve("subject")
    store.delete(reservation.key)
    with caplog.at_level(logging.DEBUG, logger="apps.accounts.throttles"):
        reservation.refund()
    assert not [record for record in caplog.records if record.levelno >= logging.WARNING]
    assert store.get(reservation.key) is None


class UnreadableStore(LocMemCache):
    """A store whose reads fail with ValueError (as unreadable pickled data would)."""

    def get(self, key, default=None, version=None):
        raise ValueError("unsupported pickle protocol")


class VanishingStore(LocMemCache):
    """A store whose counters are always gone by the time they are incremented."""

    def incr(self, key, delta=1, version=None):
        raise ValueError(f"Key '{key}' not found")


def test_a_value_error_from_a_read_is_a_store_fault_logged_as_an_error(caplog):
    """N-1: only a missing key on incr/decr is an expected miss; a ValueError from `get` is a real fault."""
    lockout = OtpLockout(1, OtpPurpose.SIGNUP_VERIFICATION, cache=UnreadableStore(f"bad-{uuid.uuid4()}", {}))
    with caplog.at_level(logging.DEBUG, logger="apps.accounts.throttles"):
        with pytest.raises(throttles.RateLimitStoreUnavailable):
            lockout.locked_for()
    assert [record for record in caplog.records if record.levelno >= logging.ERROR]


def test_giving_up_on_a_counter_that_keeps_vanishing_is_logged_as_an_error(caplog):
    """N-1: the two expected misses are DEBUG, but giving up after them is a fault and says so."""
    store = VanishingStore(f"vanishing-{uuid.uuid4()}", {})
    with caplog.at_level(logging.DEBUG, logger="apps.accounts.throttles"):
        with pytest.raises(throttles.RateLimitStoreUnavailable):
            throttles._increment_counter(store, "counter", timeout=60)
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert [record.getMessage() for record in errors] == ["Rate-limit counter could not be created"]


# --- TQ-1: a deterministic race proof ---------------------------------------------------------------------


class InterleavingCache(LocMemCache):
    """A LocMem store whose `get` and `add` make every racing thread wait for all the others (`gate`) before
    any goes on, so the threads are forced to interleave between a check and the write that follows it. Plain
    LocMem serialises each call and lets a race slip through by luck; this store makes the interleaving
    certain. Set `gate = None` before reading the result."""

    def __init__(self, name, params):
        super().__init__(name, params)
        self.gate: threading.Barrier | None = None

    def _rendezvous(self):
        gate = self.gate
        if gate is not None:
            gate.wait()

    def get(self, *args, **kwargs):
        self._rendezvous()
        return super().get(*args, **kwargs)

    def add(self, *args, **kwargs):
        self._rendezvous()
        return super().add(*args, **kwargs)


RACERS = 10


@pytest.fixture
def interleaving_store():
    return InterleavingCache(f"interleave-{uuid.uuid4()}", {})


def _interleaved(store: InterleavingCache, attempt) -> tuple[int, int, list[BaseException]]:
    store.gate = threading.Barrier(RACERS, timeout=30)
    try:
        return _race(attempt, RACERS)
    finally:
        store.gate = None


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_the_old_check_then_hit_pattern_lets_more_than_the_limit_through_under_forced_interleaving(
    settings_row, interleaving_store
):
    """The harness proves it can see the defect: with every thread forced to read the counter before any
    writes, the old pattern (`check()` before the attempt, `hit()` after it) admits all of them."""
    limiter = _limiter(interleaving_store)

    def old_pattern():
        limiter.check("subject").enforce()
        limiter.hit("subject")

    allowed, _, errors = _interleaved(interleaving_store, old_pattern)
    assert not errors
    assert allowed > LIMIT


@pytest.mark.srs("FR-RBAC-15", "NFR-SEC-8", scope="infrastructure")
def test_reserve_admits_exactly_the_limit_under_the_same_forced_interleaving(
    settings_row, interleaving_store
):
    limiter = _limiter(interleaving_store)
    allowed, refused_count, errors = _interleaved(interleaving_store, lambda: limiter.reserve("subject"))
    assert not errors
    assert (allowed, refused_count) == (LIMIT, RACERS - LIMIT)
    assert interleaving_store.get(_key(limiter)) == LIMIT


@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_the_lockout_reserve_admits_exactly_the_maximum_under_forced_interleaving(
    settings_row, interleaving_store
):
    lockout = OtpLockout(7, "PASSWORD_RESET", cache=interleaving_store, clock=Clock())
    allowed, refused_count, errors = _interleaved(interleaving_store, lockout.reserve)
    assert not errors
    assert (allowed, refused_count) == (LIMIT, RACERS - LIMIT)
    assert interleaving_store.get(lockout._failures_key) == LIMIT


# --- TQ-4: success refunds and failure keeps, through each service ------------------------------

ADDRESS = "127.0.0.1"


def _address_count(scope=throttles.CREDENTIAL_FAILURES_PER_ADDRESS) -> int:
    return AttemptLimiter(scope).check(ADDRESS).count


@pytest.mark.django_db
@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15l", scope="infrastructure")
def test_check_otp_refunds_on_success_and_keeps_the_count_on_a_wrong_code():
    person = account()
    code, _ = credentials.issue_otp(person, OtpPurpose.PASSWORD_RESET)
    wrong = "000000" if code != "000000" else "111111"
    failures_key = OtpLockout(person.pk, OtpPurpose.PASSWORD_RESET)._failures_key
    from django.core.cache import cache

    with pytest.raises(credentials.CredentialError):
        credentials.check_otp(
            person, person.email, OtpPurpose.PASSWORD_RESET, wrong, source_address=ADDRESS, consume=False
        )
    assert (_address_count(), cache.get(failures_key)) == (1, 1)  # a failure is counted on both
    credentials.check_otp(
        person, person.email, OtpPurpose.PASSWORD_RESET, code, source_address=ADDRESS, consume=False
    )
    assert _address_count() == 1  # the success took a unit and gave it back
    assert cache.get(failures_key) is None  # and cleared the OTP count, as before


@pytest.mark.srs("FR-TEAM-15l", "NFR-SEC-8", scope="infrastructure")
def test_counted_reset_and_setup_steps_refund_a_success_and_an_error_and_keep_a_refused_token(settings_row):
    from apps.core.errors import ApiError, ErrorCode

    refused_token = credentials.CredentialError(
        ErrorCode.RESET_TOKEN_INVALID, "not valid", field="reset_token"
    )

    def refuse():
        raise refused_token

    def fault():
        raise ApiError(ErrorCode.SERVER_ERROR, "fault", status=500)

    assert password_service._counted(ADDRESS, lambda: "done") == "done"
    assert _address_count() == 0
    with pytest.raises(ApiError):
        password_service._counted(ADDRESS, fault)
    assert _address_count() == 0  # not a refused token
    with pytest.raises(credentials.CredentialError):
        password_service._counted(ADDRESS, refuse)
    assert _address_count() == 1


@pytest.mark.django_db
@pytest.mark.srs("FR-TEAM-15l", "NFR-SEC-8", scope="infrastructure")
def test_complete_reset_with_an_unknown_token_is_counted_once():
    new = "a brand new horse battery staple"
    with pytest.raises(credentials.CredentialError):
        password_service.complete_reset("not-a-token", new, new, source_address=ADDRESS)
    assert _address_count() == 1


@pytest.mark.django_db
@pytest.mark.srs("FR-RBAC-15", "FR-TEAM-50", scope="infrastructure")
def test_a_profile_request_refunds_a_correct_current_password_and_keeps_a_wrong_one():
    from tests.accounts.profile_api import patch, signed_in, student

    person = student()
    api = signed_in(person)
    key = f"account:{person.pk}"

    def counts():
        return (
            AttemptLimiter(PASSWORD_CHANGE_FAILURES_PER_ACCOUNT).check(key).count,
            _address_count(),
        )

    assert patch(api, {"current": "not the password", "sap": "70099998888"}).status_code == 401
    assert counts() == (1, 1)
    assert patch(api, {"current": PASSWORD, "sap": "70099998888"}).status_code == 200
    assert counts() == (1, 1)  # the success took a unit on each and gave both back


@pytest.mark.django_db
@pytest.mark.srs("FR-RBAC-15", "FR-TEAM-12", scope="infrastructure")
def test_reapplication_refunds_a_valid_password_and_keeps_every_refusal():
    rejected = account(state=AccountState.REJECTED)
    active = account()
    key = f"account:{rejected.pk}"

    def counts():
        return AttemptLimiter(LOGIN_FAILURES_PER_ACCOUNT).check(key).count, _address_count(
            LOGIN_FAILURES_PER_ADDRESS
        )

    assert approval.reapplication_candidate(rejected.email, PASSWORD, source_address=ADDRESS) == rejected
    assert counts() == (0, 0)  # a success counts nothing
    with pytest.raises(approval.ReapplicationRefused):
        approval.reapplication_candidate(rejected.email, "wrong password", source_address=ADDRESS)
    assert counts() == (1, 1)
    with pytest.raises(approval.ReapplicationRefused):  # C-12a: a taken email of an active account counts too
        approval.reapplication_candidate(active.email, PASSWORD, source_address=ADDRESS)
    assert _address_count(LOGIN_FAILURES_PER_ADDRESS) == 2
    assert approval.reapplication_candidate("nobody@example.com", PASSWORD, source_address=ADDRESS) is None
    assert _address_count(LOGIN_FAILURES_PER_ADDRESS) == 2  # a new email takes no reservation at all


@pytest.mark.django_db
@pytest.mark.srs("FR-RBAC-14i", "FR-RBAC-15", scope="infrastructure")
def test_a_must_change_password_refused_for_equalling_the_current_one_is_refunded():
    from apps.core.errors import ApiError

    person = account(security=SecurityState.MUST_CHANGE_PASSWORD)
    with pytest.raises(ApiError) as refusal:
        password_service.change_password(person, PASSWORD, PASSWORD, source_address=ADDRESS)
    assert refusal.value.status == 400
    key = f"account:{person.pk}"
    assert AttemptLimiter(PASSWORD_CHANGE_FAILURES_PER_ACCOUNT).check(key).count == 0  # not a failure
    with pytest.raises(ApiError) as wrong:
        password_service.change_password(person, "wrong", "another new horse battery", source_address=ADDRESS)
    assert wrong.value.status == 401
    assert AttemptLimiter(PASSWORD_CHANGE_FAILURES_PER_ACCOUNT).check(key).count == 1


@pytest.mark.django_db
@pytest.mark.srs("NFR-SEC-9", scope="infrastructure")
def test_a_database_fault_after_a_wrong_code_still_sets_the_lock_at_the_maximum_and_keeps_the_count(
    monkeypatch,
):
    """DR-5: the failed comparison is settled before the `attempt_count` write; if that write fails, the
    failure must still be counted and, being the maximum-th, must still lock verification."""
    from apps.festival.service import current_settings

    person = account()
    code, _ = credentials.issue_otp(person, OtpPurpose.PASSWORD_RESET)
    wrong = "000000" if code != "000000" else "111111"
    lockout = OtpLockout(person.pk, OtpPurpose.PASSWORD_RESET)
    for _ in range(current_settings().otp_max_failed_verifications - 1):
        lockout.fail(lockout.reserve())

    def failing_save(self, *args, **kwargs):
        raise DatabaseError("simulated fault")

    monkeypatch.setattr(EmailOtp, "save", failing_save)  # after the OTP was issued
    with pytest.raises(DatabaseError):
        credentials.verify_otp(person, OtpPurpose.PASSWORD_RESET, wrong)
    assert lockout.locked_for() is not None  # the lock was set although the write failed
    from django.core.cache import cache

    assert cache.get(lockout._failures_key) is None  # reset by the lock, not refunded below zero or left at 4


@pytest.mark.django_db
@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15l", scope="infrastructure")
def test_a_database_fault_after_a_wrong_code_keeps_the_address_unit_counted_in_check_otp(monkeypatch):
    """SR-4: the guess was made, so the per-address unit is not refunded when the failure path then errors."""
    person = account()
    code, _ = credentials.issue_otp(person, OtpPurpose.PASSWORD_RESET)
    wrong = "000000" if code != "000000" else "111111"

    def failing_save(self, *args, **kwargs):
        raise DatabaseError("simulated fault")

    monkeypatch.setattr(EmailOtp, "save", failing_save)
    with pytest.raises(DatabaseError):
        credentials.check_otp(
            person, person.email, OtpPurpose.PASSWORD_RESET, wrong, source_address=ADDRESS, consume=False
        )
    assert _address_count() == 1  # not 0


@pytest.mark.django_db
@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15l", scope="infrastructure")
def test_a_store_fault_after_a_wrong_code_keeps_the_address_unit_counted_in_check_otp(monkeypatch):
    """DR-6: a store fault while the failure is being recorded follows a real guess, so the per-address unit
    is kept, exactly as for a database fault (and as for an identifier that names no account)."""
    person = account()
    code, _ = credentials.issue_otp(person, OtpPurpose.PASSWORD_RESET)
    wrong = "000000" if code != "000000" else "111111"

    def store_down(self, reservation):
        raise throttles.RateLimitStoreUnavailable

    monkeypatch.setattr(OtpLockout, "fail", store_down)
    with pytest.raises(throttles.RateLimitStoreUnavailable):
        credentials.check_otp(
            person, person.email, OtpPurpose.PASSWORD_RESET, wrong, source_address=ADDRESS, consume=False
        )
    assert _address_count() == 1  # not 0
