"""SD-62 (milestone finding D-1): OTP verification must not reveal whether an email is registered.

Before the fix, failures for an unknown email were not counted, so only a registered email ever reached the
cooling-off lock (429). Now an unknown identifier is counted and locked exactly like an account (IMP-18), and
every credential verification is limited per source address (IMP-17). Through the real endpoint.
"""

from __future__ import annotations

import pytest
from django.core.cache import caches

from apps.accounts import credentials, throttles
from apps.accounts.models import AccountState, OtpPurpose
from apps.core.cache import UnavailableCache
from apps.festival.models import PlatformSettings
from tests.accounts.auth_api import Api, account, refused

pytestmark = pytest.mark.django_db
VERIFY_URL = "/api/auth/otp/verify"


def _wrong(code: str = "123456") -> str:
    return "000000" if code != "000000" else "111111"


def _attempts(email: str, otp: str, count: int, **extra) -> list:
    api = Api()
    out = []
    for _ in range(count):
        response = api.post(VERIFY_URL, {"email": email, "otp": otp}, **extra)
        out.append((response.status_code, response.json(), response.get("Retry-After")))
    return out


def _subjects() -> dict:
    pending = account(state=AccountState.PENDING_OTP)
    code, _ = credentials.issue_otp(pending, OtpPurpose.SIGNUP_VERIFICATION)
    return {
        "unknown email": ("nobody.registered@nmims.test", _wrong()),
        "pending account, wrong code": (pending.email, _wrong(code)),
        "active account (no signup code)": (account().email, _wrong()),
    }


@pytest.mark.srs("NFR-SEC-9", "FR-TEAM-5", scope="infrastructure")
def test_known_and_unknown_emails_get_identical_refusals_and_the_same_lock():
    sequences = {label: _attempts(email, otp, 6) for label, (email, otp) in _subjects().items()}
    first = next(iter(sequences.values()))
    assert [status for status, _, _ in first] == [400] * 5 + [429]
    assert (
        all(body["code"] == "OTP_INVALID" for _, body, _ in first[:5])
        and first[5][1]["code"] == "RATE_LIMITED"
    )
    for label, sequence in sequences.items():
        assert sequence == first, label  # status, body and Retry-After, attempt by attempt


def test_a_locked_unknown_email_stays_locked_and_other_emails_are_unaffected():
    _attempts("nobody@nmims.test", "000000", 5)
    refused(Api().post(VERIFY_URL, {"email": "NOBODY@nmims.test ", "otp": "000000"}), 429, "RATE_LIMITED")
    refused(
        Api().post(VERIFY_URL, {"email": "somebody.else@nmims.test", "otp": "000000"}), 400, "OTP_INVALID"
    )


def test_the_lock_on_a_known_account_still_refuses_the_right_code():
    pending = account(state=AccountState.PENDING_OTP)
    code, _ = credentials.issue_otp(pending, OtpPurpose.SIGNUP_VERIFICATION)
    _attempts(pending.email, _wrong(code), 5)
    refused(Api().post(VERIFY_URL, {"email": pending.email, "otp": code}), 429, "RATE_LIMITED")


@pytest.mark.srs("NFR-SEC-8", "FR-TEAM-15l", scope="infrastructure")
def test_verification_failures_are_limited_per_source_address_for_known_and_unknown_emails():
    PlatformSettings.objects.filter(pk=1).update(login_failures_per_ip=3)
    subjects = _subjects()
    api = Api()
    for email, otp in subjects.values():  # three failures from one address, mixed known and unknown
        refused(api.post(VERIFY_URL, {"email": email, "otp": otp}), 400, "OTP_INVALID")
    pending = account(state=AccountState.PENDING_OTP)
    code, _ = credentials.issue_otp(pending, OtpPurpose.SIGNUP_VERIFICATION)
    refused(api.post(VERIFY_URL, {"email": pending.email, "otp": code}), 429, "RATE_LIMITED")  # even right
    other = Api()
    assert (
        other.post(VERIFY_URL, {"email": pending.email, "otp": code}, REMOTE_ADDR="198.51.100.7").status_code
        == 200
    )


def test_no_raw_email_reaches_the_rate_limit_store():
    _attempts("Private.Person@nmims.test", "000000", 2)
    keys = " ".join(caches["default"]._cache).casefold()
    assert "private.person" not in keys and "nmims.test" not in keys
    assert throttles.hashed("otp", f"id:private.person@nmims.test:{OtpPurpose.SIGNUP_VERIFICATION}") in keys


def test_an_unavailable_store_refuses_known_and_unknown_emails_alike(monkeypatch):
    monkeypatch.setattr(throttles, "default_cache", UnavailableCache("", {}))
    answers = [
        _attempts(email, otp, 1)[0]
        for email, otp in [("nobody@nmims.test", "000000"), (account().email, "000000")]
    ]
    assert answers[0] == answers[1] and answers[0][0] == 503 and answers[0][1]["code"] == "SERVER_ERROR"
