"""Durable OTP lockout (SD-98, direction P2) and the cross-purpose burn (B-01).

NFR-SEC-9 / FR-TEAM-5 / FR-TEAM-15k (repeated failed verification locks for a cooling-off period),
FR-TEAM-15j (purposes are not interchangeable). The failure run lives twice: in Redis (`OtpLockout`) and on
the OTP row (`attempt_count`, `last_failed_at`), under ONE sliding-window rule. The database never answers
429.
Each test names the mutation that would make it fail.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.accounts import credentials
from apps.accounts.credentials import CredentialError
from apps.accounts.models import AccountState, EmailOtp, OtpPurpose, PasswordResetToken
from apps.accounts.throttles import CREDENTIAL_FAILURES_PER_ADDRESS, AttemptLimiter, OtpLockout
from tests.accounts.auth_api import Api, account, refused
from tests.accounts.profile_api import VERIFY as PROFILE_VERIFY
from tests.accounts.profile_api import signed_in, student

pytestmark = pytest.mark.django_db
SIGNUP, RESET = OtpPurpose.SIGNUP_VERIFICATION, OtpPurpose.PASSWORD_RESET
EMAIL_CHANGE, SAP_CHANGE = OtpPurpose.EMAIL_CHANGE, OtpPurpose.SAP_CHANGE
SIGNUP_VERIFY, RESET_VERIFY = "/api/auth/otp/verify", "/api/auth/password/reset/verify"
COOLDOWN = timedelta(minutes=15)  # TB-54 default `otp_cooldown_minutes`
CHECK_VIOLATION = "23514"
FLOWS = ["signup", "reset"]


class FakeCache:
    """A cache with a manual clock and per-key lifetimes that records every `touch` (the throttles API only
    needs add / incr / decr / get / set / touch / delete)."""

    def __init__(self) -> None:
        self.now = 1_800_000_001.0
        self.data: dict = {}
        self.touches: list = []

    def clock(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds

    def _item(self, key):
        item = self.data.get(key)
        if item is not None and item[1] is not None and item[1] <= self.now:
            del self.data[key]
            return None
        return item

    def _expiry(self, timeout):
        return None if timeout is None else self.now + timeout

    def add(self, key, value, timeout=None):
        if self._item(key) is not None:
            return False
        self.data[key] = (value, self._expiry(timeout))
        return True

    def incr(self, key, delta=1):
        item = self._item(key)
        if item is None:
            raise ValueError(f"Key '{key}' not found")
        self.data[key] = (item[0] + delta, item[1])
        return item[0] + delta

    def decr(self, key, delta=1):
        return self.incr(key, -delta)

    def get(self, key, default=None):
        item = self._item(key)
        return default if item is None else item[0]

    def set(self, key, value, timeout=None):
        self.data[key] = (value, self._expiry(timeout))

    def touch(self, key, timeout=None):
        self.touches.append((key, timeout))
        item = self._item(key)
        if item is None:
            return False
        self.data[key] = (item[0], self._expiry(timeout))
        return True

    def delete(self, key):
        return self.data.pop(key, None) is not None


@pytest.fixture
def fake_cache() -> FakeCache:
    return FakeCache()


def _wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


def _known(flow: str):
    """An account with a live code for the flow, and that code."""
    if flow == "signup":
        person, purpose = account(state=AccountState.PENDING_OTP), SIGNUP
    else:
        person, purpose = account(), RESET
    return person, purpose, credentials.issue_otp(person, purpose)[0]


def _post(api: Api, flow: str, identifier: str, code: str):
    if flow == "signup":
        return api.post(SIGNUP_VERIFY, {"email": identifier, "otp": code})
    return api.post(RESET_VERIFY, {"id": identifier, "otp": code})


def _fail(person, purpose, code: str, now) -> None:
    with pytest.raises(CredentialError) as refusal:
        credentials.verify_otp(person, purpose, _wrong(code), now=now)
    assert refusal.value.code == "OTP_INVALID"


def _live(person, purpose) -> EmailOtp:
    return EmailOtp.objects.get(account=person, purpose=purpose, consumed_at__isnull=True)


# --- The durable lock -----------------------------------------------------------------------------


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-5", "FR-TEAM-15k")
@pytest.mark.parametrize("flow", FLOWS)
def test_the_lock_survives_the_loss_of_redis_and_looks_exactly_like_an_unknown_identifier(flow):
    """Mutation: drop the durable check in `verify_otp` (the right code would then be ACCEPTED after
    `cache.clear()`), answer it differently from an unknown identifier (bodies differ, or a Retry-After
    appears), or let the database answer 429 (status is not 400), or count a durable refusal differently
    from an unknown identifier (the counts to the Redis limit differ)."""
    person, _, code = _known(flow)
    api = Api()
    for _ in range(5):
        refused(_post(api, flow, person.email, _wrong(code)), 400, "OTP_INVALID")
    refused(_post(api, flow, person.email, code), 429, "RATE_LIMITED")  # the Redis lock
    cache.clear()  # Redis is lost: only the row remembers
    response = _post(api, flow, person.email, code)
    known = refused(response, 400, "OTP_INVALID")  # the RIGHT code, refused
    assert "Retry-After" not in response
    cache.clear()
    response = _post(api, flow, "nobody@example.com", code)
    unknown = refused(response, 400, "OTP_INVALID")
    assert known == unknown and "Retry-After" not in response

    def refusals_before_429(identifier: str) -> int:
        cache.clear()
        for count in range(20):
            reply = _post(api, flow, identifier, code)
            if reply.status_code == 429:
                return count
            refused(reply, 400, "OTP_INVALID")
        raise AssertionError("never limited")

    assert refusals_before_429(person.email) == refusals_before_429("nobody@example.com") == 5
    assert EmailOtp.objects.filter(account=person, consumed_at__isnull=True).count() == 1  # never accepted


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-5", "FR-TEAM-15k")
def test_a_durable_refusal_writes_nothing_to_the_row_and_keeps_the_address_and_redis_units():
    """Mutation: write `attempt_count` / `last_failed_at` on a durable refusal (the row changes), skip `fail`
    (the Redis unit is lost), or refund the address unit (the address count stays 0)."""
    person, _, code = _known("signup")
    now = timezone.now()
    for _ in range(5):
        _fail(person, SIGNUP, code, now)
    before = _live(person, SIGNUP)
    cache.clear()
    where = "203.0.113.9"
    with pytest.raises(CredentialError) as refusal:
        credentials.check_otp(person, person.email, SIGNUP, code, source_address=where, consume=False)
    assert refusal.value.code == "OTP_INVALID"
    after = _live(person, SIGNUP)
    assert (after.pk, after.attempt_count, after.last_failed_at, after.consumed_at) == (
        before.pk,
        5,
        before.last_failed_at,
        None,
    )
    assert AttemptLimiter(CREDENTIAL_FAILURES_PER_ADDRESS).check(where).count == 1
    assert cache.get(OtpLockout(person.pk, SIGNUP)._failures_key) == 1


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
def test_the_durable_lock_lifts_exactly_when_the_cooldown_ends():
    """Mutation: use `<=` instead of `<` (the lock outlives the boundary), compare against the row's creation
    instead of `last_failed_at`, or never lift (the success below is refused)."""
    person, _, code = _known("signup")
    start = timezone.now()
    EmailOtp.objects.update(expires_at=start + timedelta(hours=2))
    for _ in range(5):
        _fail(person, SIGNUP, code, start)
    cache.clear()
    with pytest.raises(CredentialError) as refusal:
        credentials.verify_otp(person, SIGNUP, code, now=start + COOLDOWN - timedelta(seconds=1))
    assert refusal.value.code == "OTP_INVALID"
    cache.clear()
    row = credentials.verify_otp(person, SIGNUP, code, now=start + COOLDOWN)
    assert (row.attempt_count, row.last_failed_at) == (0, None)


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
def test_a_success_clears_the_count_and_the_run_starts_again_from_one():
    """Mutation: leave `attempt_count` / `last_failed_at` on success (the count stays 3, or the CHECK
    constraint is violated by a half-cleared row), or clear them only when `consume=True`."""
    person, _, code = _known("reset")
    now = timezone.now()
    for _ in range(3):
        _fail(person, RESET, code, now)
    assert _live(person, RESET).attempt_count == 3
    credentials.verify_otp(person, RESET, code, consume=False, now=now)  # a success that consumes nothing
    row = _live(person, RESET)
    assert (row.attempt_count, row.last_failed_at) == (0, None)
    _fail(person, RESET, code, now)
    assert _live(person, RESET).attempt_count == 1


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
def test_the_check_constraint_refuses_a_failure_time_without_a_count():
    """Mutation: drop `accounts_emailotp_failed_at_has_count` (the update succeeds)."""
    person, _, _ = _known("signup")
    with pytest.raises(DatabaseError) as refusal, transaction.atomic():
        EmailOtp.objects.filter(account=person).update(last_failed_at=timezone.now(), attempt_count=0)
    assert getattr(refusal.value.__cause__, "sqlstate", None) == CHECK_VIOLATION
    EmailOtp.objects.filter(account=person).update(last_failed_at=timezone.now(), attempt_count=1)  # allowed


# --- The window rule (one rule for both stores) ---------------------------------------------------


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
def test_a_failure_continues_the_run_inside_the_cooldown_and_restarts_it_after():
    """Mutation: a fixed window from the first failure (the 2nd failure below would restart), never restart
    (the third reads 3), or restart without storing the new time (the second reads 2 after the gap)."""
    person, _, code = _known("signup")
    start = timezone.now()
    _fail(person, SIGNUP, code, start)
    _fail(person, SIGNUP, code, start + timedelta(minutes=14))  # inside the cooldown of the last failure
    assert _live(person, SIGNUP).attempt_count == 2
    _fail(person, SIGNUP, code, start + timedelta(minutes=14) + COOLDOWN)  # the gap reaches the cooldown
    row = _live(person, SIGNUP)
    assert (row.attempt_count, row.last_failed_at) == (1, start + timedelta(minutes=14) + COOLDOWN)


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
def test_spaced_failures_lock_a_known_and_an_unknown_identifier_at_the_same_attempt(fake_cache):
    """Mutation: remove the `touch` in `OtpLockout.fail` (the Redis run expires after 15 minutes and the
    unknown identifier never locks), or give the row a fixed window (the known identifier restarts)."""
    spacing = timedelta(minutes=14)
    ghost = OtpLockout(None, SIGNUP, identifier="ghost@example.com", cache=fake_cache, clock=fake_cache.clock)
    for attempt in range(1, 6):
        outcome = ghost.fail(ghost.reserve())
        assert outcome == (COOLDOWN.total_seconds() if attempt == 5 else None)
        fake_cache.advance(spacing.total_seconds())
    person, _, code = _known("signup")
    EmailOtp.objects.update(expires_at=timezone.now() + timedelta(days=2))
    start = timezone.now()
    for attempt in range(5):
        _fail(person, SIGNUP, code, start + attempt * spacing)
    row = _live(person, SIGNUP)
    assert row.attempt_count == 5  # locked at the 5th, like the unknown identifier
    cache.clear()
    with pytest.raises(CredentialError):
        credentials.verify_otp(person, SIGNUP, code, now=start + 4 * spacing + timedelta(minutes=1))
    assert _live(person, SIGNUP).last_failed_at == row.last_failed_at  # refused without a write


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
def test_a_failure_refreshes_the_redis_lifetime_and_a_refund_does_not(fake_cache):
    """Mutation: `fail` stops touching (no refresh on a non-locking failure) or `refund` touches."""
    lock = OtpLockout(7, SIGNUP, cache=fake_cache, clock=fake_cache.clock)
    key = lock._failures_key
    first = lock.reserve()
    seen = len(fake_cache.touches)
    lock.fail(first)
    assert fake_cache.touches[seen:] == [(key, 15 * 60)]  # exactly one refresh, with the cooldown
    second = lock.reserve()
    seen = len(fake_cache.touches)
    second.refund()
    assert len(fake_cache.touches) == seen  # a refund is not a failure
    assert fake_cache.get(key) == 1


# --- Carry-over across a resend -------------------------------------------------------------------


def _failed_twice(purpose=SIGNUP):
    person = account(state=AccountState.PENDING_OTP) if purpose == SIGNUP else account()
    code, _ = credentials.issue_otp(person, purpose)
    start = timezone.now()
    _fail(person, purpose, code, start)
    _fail(person, purpose, code, start)
    return person, start


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-5", "FR-TEAM-15k")
@pytest.mark.parametrize("how", ["live", "burned", "retired_by_a_profile_request"])
def test_a_resend_inside_the_cooldown_carries_the_failures_to_the_new_row(how):
    """Mutation: create the new row with a zero count (a resend would reset the durable count), look only at
    the live row (a burned or consumed row loses its run), or carry without checking the window."""
    person, start = _failed_twice()
    if how == "burned":
        EmailOtp.objects.filter(account=person).update(consumed_at=start)  # as B-01's burn does
    elif how == "retired_by_a_profile_request":
        # What `profile._request_change` does to the earlier code of a purpose.
        EmailOtp.objects.filter(account=person, purpose=SIGNUP, consumed_at__isnull=True).update(
            consumed_at=start
        )
    credentials.issue_otp(person, SIGNUP, now=start + timedelta(minutes=14))
    fresh = _live(person, SIGNUP)
    assert (fresh.attempt_count, fresh.last_failed_at) == (2, start)
    assert EmailOtp.objects.filter(account=person, purpose=SIGNUP, consumed_at__isnull=True).count() == 1


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
@pytest.mark.parametrize("how", ["live", "burned"])
def test_a_resend_after_the_cooldown_starts_clean(how):
    """Mutation: carry regardless of age (a resend after the cooldown would inherit a stale run)."""
    person, start = _failed_twice()
    if how == "burned":
        EmailOtp.objects.filter(account=person).update(consumed_at=start)
    credentials.issue_otp(person, SIGNUP, now=start + COOLDOWN)
    fresh = _live(person, SIGNUP)
    assert (fresh.attempt_count, fresh.last_failed_at) == (0, None)


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15k")
def test_a_resent_code_inherits_a_durable_lock():
    """Mutation: do not carry (a new code would be tried afresh after `cache.clear()`)."""
    person, _, code = _known("signup")
    start = timezone.now()
    for _ in range(5):
        _fail(person, SIGNUP, code, start)
    fresh, _ = credentials.issue_otp(person, SIGNUP, now=start + timedelta(minutes=1))
    cache.clear()
    with pytest.raises(CredentialError) as refusal:
        credentials.verify_otp(person, SIGNUP, fresh, now=start + timedelta(minutes=2))
    assert refusal.value.code == "OTP_INVALID"
    assert _live(person, SIGNUP).consumed_at is None


# --- B-01: a guess is never tested against the other purposes' codes ------------------------------


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15j", "FR-TEAM-15k")
def test_B01_a_reset_code_entered_at_signup_verify_is_a_mismatch_and_is_burned():
    """Mutation: keep the other purpose's code live after the mismatch (the row stays unconsumed and reset
    verify then issues a token), or answer OTP_INVALID instead of OTP_PURPOSE_MISMATCH."""
    person = account()
    code, _ = credentials.issue_otp(person, RESET)
    api = Api()
    body = refused(_post(api, "signup", person.email, code), 400, "OTP_PURPOSE_MISMATCH")
    assert body["field"] == "otp" and "Request a new code" in body["message"]
    assert EmailOtp.objects.get(account=person, purpose=RESET).consumed_at is not None
    refused(_post(api, "reset", person.email, code), 400, "OTP_INVALID")
    assert not PasswordResetToken.objects.filter(account=person).exists()


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15j", "FR-TEAM-15k")
@pytest.mark.parametrize(
    ("issued", "offered"),
    [(RESET, EMAIL_CHANGE), (SIGNUP, SAP_CHANGE), (EMAIL_CHANGE, SAP_CHANGE), (SAP_CHANGE, EMAIL_CHANGE)],
)
def test_B01_a_code_of_another_purpose_at_the_profile_confirmation_is_burned(issued, offered):
    """Mutation: burn only for the signup path (the issued row stays live), or skip the profile path."""
    person = student()
    api = signed_in(person)
    code, _ = credentials.issue_otp(person, issued)
    refused(api.post(PROFILE_VERIFY, {"purpose": offered, "otp": code}), 400, "OTP_PURPOSE_MISMATCH")
    assert EmailOtp.objects.get(account=person, purpose=issued).consumed_at is not None


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15j", "FR-TEAM-15k")
def test_B01_a_miss_at_signup_verify_is_charged_to_signup_only_not_to_the_other_purposes():
    """Mutation: also increment the other purposes' rows or Redis locks for the miss (the reset row would
    show a count, or its Redis counter would exist)."""
    person = account()
    code, _ = credentials.issue_otp(person, RESET)
    for _ in range(3):
        refused(_post(Api(), "signup", person.email, _wrong(code)), 400, "OTP_INVALID")
    reset_row = EmailOtp.objects.get(account=person, purpose=RESET)
    assert (reset_row.attempt_count, reset_row.last_failed_at, reset_row.consumed_at) == (0, None, None)
    assert cache.get(OtpLockout(person.pk, RESET)._failures_key) is None
    assert cache.get(OtpLockout(person.pk, SIGNUP)._failures_key) == 3


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15j")
def test_B01_an_expired_code_of_another_purpose_is_not_burned_and_not_named():
    """Mutation: drop `expires_at > now` from the cross-purpose read (an expired code would be MISMATCH)."""
    person = account()
    code, _ = credentials.issue_otp(person, RESET)
    EmailOtp.objects.filter(account=person).update(expires_at=timezone.now() - timedelta(seconds=1))
    refused(_post(Api(), "signup", person.email, code), 400, "OTP_INVALID")
    assert EmailOtp.objects.get(account=person).consumed_at is None


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-15j", "FR-TEAM-15k")
def test_B01_a_durable_refusal_does_not_look_at_the_other_purposes():
    """Mutation: run the cross-purpose check on a durable refusal (the other code would be burned and the
    answer would be OTP_PURPOSE_MISMATCH, leaking that a live code of another purpose exists)."""
    person = account(state=AccountState.PENDING_OTP)
    signup_code, _ = credentials.issue_otp(person, SIGNUP)
    other, _ = credentials.issue_otp(person, RESET)
    now = timezone.now()
    for _ in range(5):
        _fail(person, SIGNUP, signup_code, now)
    cache.clear()
    refused(_post(Api(), "signup", person.email, other), 400, "OTP_INVALID")
    assert EmailOtp.objects.get(account=person, purpose=RESET).consumed_at is None
