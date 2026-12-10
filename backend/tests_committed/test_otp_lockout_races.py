# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""SD-98 / B-01: the durable OTP failure run and the cross-purpose burn under concurrency.

Real service code on two connections (see `race.py`). The Redis counter is cleared at the start of each test
(`conftest._empty_cache`), so the row is the only thing that can coordinate the two sides.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts import credentials
from apps.accounts.identifiers import new_unique_user_id
from apps.accounts.models import (
    Account,
    AccountState,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PendingProfileChange,
    ProfileField,
    Role,
)
from apps.accounts.services import profile
from tests_committed.race import committed, pause_race

pytestmark = pytest.mark.django_db
PASSWORD = "correct horse battery staple"
SIGNUP, EMAIL_CHANGE = OtpPurpose.SIGNUP_VERIFICATION, OtpPurpose.EMAIL_CHANGE


def _pending_signup() -> tuple[int, str]:
    """A committed PENDING_OTP account with a live signup code; (pk, code)."""

    def make():
        person = Account.objects.create_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com",
            password=PASSWORD,
            full_name="Race Signup",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.EXTERNAL,
            state=AccountState.PENDING_OTP,
        )
        return person.pk, credentials.issue_otp(person, SIGNUP)[0]

    return committed(make)


def _wrong(code: str) -> str:
    return "000000" if code != "000000" else "111111"


def _verify(pk: int, code: str):
    return lambda: credentials.verify_otp(Account.objects.get(pk=pk), SIGNUP, code)


def test_two_wrong_guesses_with_the_cache_cleared_are_both_counted_on_the_row(monkeypatch, observer):
    """Mutation: read-modify-write the count without `select_for_update` (the second guess would not block
    and both would store 1) or write `attempt_count = 1` blindly."""
    pk, code = _pending_signup()
    results = pause_race(
        monkeypatch,
        observer,
        _verify(pk, _wrong(code)),
        _verify(pk, _wrong(code)),
        owner=credentials,
        name="otp_hash",  # `first` has locked the row and not yet written its failure
    )
    assert results["first"] == ("refused", 400, "OTP_INVALID")
    assert results["second"] == ("refused", 400, "OTP_INVALID")
    row = EmailOtp.objects.get(account_id=pk, purpose=SIGNUP)
    assert row.attempt_count == 2 and row.last_failed_at is not None


def test_a_failed_verify_under_the_row_lock_is_in_the_count_the_resend_carries(monkeypatch, observer):
    """Mutation: `issue_otp` reads the previous row without locking it (the carry would be 0 and the failure
    would be lost with the old row), or does not carry at all."""
    pk, code = _pending_signup()
    results = pause_race(
        monkeypatch,
        observer,
        _verify(pk, _wrong(code)),
        lambda: credentials.issue_otp(Account.objects.get(pk=pk), SIGNUP),  # the worker's resend
        owner=credentials,
        name="otp_hash",
    )
    assert results["first"] == ("refused", 400, "OTP_INVALID")
    assert results["second"][0] == "ok"
    fresh = EmailOtp.objects.get(account_id=pk, purpose=SIGNUP, consumed_at__isnull=True)
    assert fresh.attempt_count == 1 and fresh.last_failed_at is not None
    assert EmailOtp.objects.filter(account_id=pk, purpose=SIGNUP).count() == 1  # the old row is gone


def _participant_with_pending_email(value: str) -> tuple[int, str]:
    """A committed ACTIVE participant with a pending email change and a live code minted after it."""

    def make():
        person = Account.objects.create_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com",
            password=PASSWORD,
            full_name="Race Student",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.NMIMS,
            state=AccountState.ACTIVE,
            unique_user_id=new_unique_user_id(),
            sap_id=f"7{secrets.randbelow(10**9):09d}",
        )
        PendingProfileChange.objects.create(account_id=person.pk, field=ProfileField.EMAIL, new_value=value)
        PendingProfileChange.objects.filter(account_id=person.pk).update(
            created_at=timezone.now() - timedelta(minutes=1)
        )
        return person.pk, credentials.issue_otp(person, EMAIL_CHANGE)[0]

    return committed(make)


def test_a_burn_waiting_on_a_confirmation_that_spends_the_code_answers_otp_invalid(monkeypatch, observer):
    """Mutation: burn without the `consumed_at IS NULL AND expires_at > now` condition, or answer MISMATCH
    whenever the code merely matched when read (the waiting burn updated no row, yet would claim one)."""
    wanted = f"burn-{uuid.uuid4().hex[:8]}@example.com"
    pk, code = _participant_with_pending_email(wanted)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: (
            profile.confirm_change(Account.objects.get(pk=pk), EMAIL_CHANGE, code, source_address=None).email
        ),
        _verify(pk, code),  # the same code, offered at signup verification: a guess against another purpose
        owner=profile,
        name="_is_taken",  # `first` has spent the code (uncommitted) and holds its row
    )
    assert results["first"] == ("ok", wanted)
    assert results["second"] == ("refused", 400, "OTP_INVALID")  # the burn found nothing left to burn
    assert EmailOtp.objects.get(account_id=pk, purpose=EMAIL_CHANGE).consumed_at is not None
    assert Account.objects.get(pk=pk).email == wanted
