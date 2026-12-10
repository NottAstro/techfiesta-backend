# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""AUD-28: `verify_reset` decides eligibility and the OTP's liveness under the account and OTP locks.

Real service code on two connections (see `race.py`). Before the fix `verify_reset` checked `reset_eligible`
on an unlocked account object and `issue_reset_token` inserted a token even though the verified OTP had been
consumed meanwhile, leaving a live reset token that no completed reset had issued.
"""

from __future__ import annotations

import secrets
import uuid

import pytest

from apps.accounts import credentials
from apps.accounts.identifiers import new_unique_user_id
from apps.accounts.models import (
    Account,
    AccountState,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PasswordResetToken,
    Role,
)
from apps.accounts.services import password as password_service
from tests_committed.race import committed, pause_race

pytestmark = pytest.mark.django_db
PASSWORD = "correct horse battery staple"
NEW = "a brand new password"
RESET = OtpPurpose.PASSWORD_RESET


def _participant() -> int:
    def make():
        return Account.objects.create_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com",
            password=PASSWORD,
            full_name="Race Student",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.NMIMS,
            state=AccountState.ACTIVE,
            unique_user_id=new_unique_user_id(),
            sap_id=f"7{secrets.randbelow(10**9):09d}",
        ).pk

    return committed(make)


def _with_reset_code() -> tuple[int, str, str]:
    """A committed account with a live reset code; (pk, email, code)."""
    pk = _participant()
    code = committed(lambda: credentials.issue_otp(Account.objects.get(pk=pk), RESET)[0])
    return pk, Account.objects.get(pk=pk).email, code


def _verify(email: str, code: str):
    return lambda: password_service.verify_reset(email, code, source_address=None)


def _live_tokens(pk: int) -> int:
    return PasswordResetToken.objects.filter(account_id=pk, consumed_at__isnull=True).count()


def test_a_verify_paused_after_the_otp_check_while_the_reset_completes_issues_no_token(monkeypatch, observer):
    """Mutation: issue the token without locking and re-checking the OTP (the paused verify would insert a
    live token after the reset consumed the code), or re-check only the unlocked account."""
    pk, email, code = _with_reset_code()
    token, _ = committed(lambda: credentials.issue_reset_token(pk))  # a token for the completing reset
    results = pause_race(
        monkeypatch,
        observer,
        _verify(email, code),
        lambda: password_service.complete_reset(token, NEW, NEW, source_address=None),
        owner=credentials,
        name="check_otp",  # `first` has verified the code and holds no lock
        second_blocks=False,
    )
    assert results["second"][0] == "ok"  # the reset completed, consuming the code and its token
    assert results["first"] == ("refused", 400, "OTP_INVALID")
    assert _live_tokens(pk) == 0
    assert not EmailOtp.objects.filter(account_id=pk, purpose=RESET, consumed_at__isnull=True).exists()


def test_two_verifies_with_the_same_code_leave_exactly_one_live_token(monkeypatch, observer):
    """Mutation: skip the account / OTP locks (both would delete-then-insert concurrently: a unique violation
    or two live tokens), or lock the token rows before the account row (a deadlock)."""
    pk, email, code = _with_reset_code()
    committed(lambda: credentials.issue_reset_token(pk))  # a live token to replace, so its rows are locked
    results = pause_race(
        monkeypatch,
        observer,
        _verify(email, code),
        _verify(email, code),
        owner=credentials,
        name="token_hash",  # inside `issue_reset_token`: locks held, the new token not yet inserted
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert _live_tokens(pk) == 1
    live = PasswordResetToken.objects.get(account_id=pk, consumed_at__isnull=True)
    assert live.token_hash == credentials.token_hash("reset", results["second"][1][0])  # the later one wins


def test_a_reset_holding_the_account_makes_a_waiting_verify_refuse_without_a_deadlock(monkeypatch, observer):
    """Mutation: take the OTP lock before the account lock in `issue_reset_token` (deadlock with the
    completing reset), or skip the OTP liveness check (the waiting verify would issue a token after the
    reset consumed the code)."""
    pk, email, code = _with_reset_code()
    token, _ = committed(lambda: credentials.issue_reset_token(pk))
    results = pause_race(
        monkeypatch,
        observer,
        lambda: password_service.complete_reset(token, NEW, NEW, source_address=None),
        _verify(email, code),
        owner=credentials,
        name="find_reset_token",  # `first` holds the account and the token row; the verify waits
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "OTP_INVALID")
    assert _live_tokens(pk) == 0
