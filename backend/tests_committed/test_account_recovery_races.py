# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""An Admin's account recovery (ED-C4) against whoever holds the account, on two connections.

The holder's own email change (`update_profile`, `confirm_change`) and the recovery lock the same account row,
so each waits for the other and re-checks what it finds. A sign-in takes no row lock: one that checked the old
password before the recovery committed still writes a session afterwards, and that session must be refused.
Both orders are asserted by the exact end state. Run as its own session: `pytest tests_committed`.
"""

from __future__ import annotations

import itertools

import pytest
from django.db import transaction

from apps.accounts import passwords
from apps.accounts.models import (
    Account,
    EmailOtp,
    OtpPurpose,
    ParticipantType,
    PendingProfileChange,
    ProfileField,
    Role,
    SecurityState,
)
from apps.accounts.services import login as login_service
from apps.accounts.services import profile as profile_service
from apps.accounts.services import recovery
from apps.audit.actions import AuditAction
from tests.accounts.auth_api import PASSWORD, Api
from tests_committed.race import active_admin, audit_actions, committed, pause_race

pytestmark = pytest.mark.django_db
# Committed rows stay for the whole session, so every test has its own identifiers and addresses.
_n = itertools.count(1)


def _restored(target: int) -> str:
    return f"restored.race{target}@nmims.in"


def _attacker(target: int) -> str:
    return f"attacker.race{target}@nmims.in"


def _holder() -> Account:
    n = next(_n)

    def make():
        return Account.objects.create_account(
            f"victim.race{n}@nmims.in",
            password=PASSWORD,
            full_name="Race",
            role=Role.PARTICIPANT,
            participant_type=ParticipantType.NMIMS,
            state="ACTIVE",
            sap_id=f"700555{n:05d}",
            unique_user_id=f"TF26-RC{n:06d}",
        )

    return committed(make)


def _recover(target: int, admin: int):
    return lambda: (
        recovery.restore(
            target,
            email=_restored(target),
            identity_document="NMIMS_ID_CARD",
            reason="race",
            actor=Account.objects.get(pk=admin),
            source_address=None,
        ).pk
    )


def _ask_change(target: int):
    return lambda: (
        profile_service.update_profile(
            Account.objects.get(pk=target),
            {"current": PASSWORD, "email": _attacker(target)},
            source_address=None,
        ).pk
    )


def _confirm(target: int, code: str):
    return lambda: (
        profile_service.confirm_change(
            Account.objects.get(pk=target), OtpPurpose.EMAIL_CHANGE, code, source_address=None
        ).pk
    )


def _pending_code(target: int) -> str:
    """A pending email change to the attacker's address with a live code, committed."""
    from apps.accounts import credentials

    def make():
        with transaction.atomic():
            person = Account.objects.select_for_update().get(pk=target)
            PendingProfileChange.objects.create(
                account=person, field=ProfileField.EMAIL, new_value=_attacker(target)
            )
        with transaction.atomic():
            person = Account.objects.select_for_update().get(pk=target)
            return credentials.issue_otp(person, OtpPurpose.EMAIL_CHANGE)[0]

    return committed(make)


def _end_state(target: int) -> None:
    person = Account.objects.get(pk=target)
    assert person.email == _restored(target) and not person.has_usable_password()
    assert person.security_state == SecurityState.FORCE_PASSWORD_RESET
    assert not PendingProfileChange.objects.filter(account_id=target, consumed_at__isnull=True).exists()
    live = EmailOtp.objects.filter(account_id=target, consumed_at__isnull=True)
    assert not live.filter(purpose=OtpPurpose.EMAIL_CHANGE).exists()


def test_a_recovery_first_refuses_the_waiting_confirmation_of_the_holders_email_change(monkeypatch, observer):
    target, admin = _holder().pk, active_admin()
    code = _pending_code(target)
    results = pause_race(
        monkeypatch,
        observer,
        _recover(target, admin),
        _confirm(target, code),
        owner=passwords,
        name="set_security_state",
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "OTP_INVALID")
    _end_state(target)


def test_a_confirmation_first_is_overridden_by_the_waiting_recovery(monkeypatch, observer):
    target, admin = _holder().pk, active_admin()
    code = _pending_code(target)
    results = pause_race(
        monkeypatch,
        observer,
        _confirm(target, code),
        _recover(target, admin),
        owner=profile_service,
        name="_retire_what_names_the_old_address",  # `first` holds the row, the email already changed
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    _end_state(target)
    assert audit_actions(target)[-1] == AuditAction.ACCOUNT_RECOVERED


def test_a_recovery_first_refuses_the_waiting_email_change_request(monkeypatch, observer):
    target, admin = _holder().pk, active_admin()
    results = pause_race(
        monkeypatch,
        observer,
        _recover(target, admin),
        _ask_change(target),
        owner=passwords,
        name="set_security_state",
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 403, "PASSWORD_CHANGE_REQUIRED")
    _end_state(target)


def test_a_change_request_first_is_retired_by_the_waiting_recovery(monkeypatch, observer):
    target, admin = _holder().pk, active_admin()
    results = pause_race(
        monkeypatch,
        observer,
        _ask_change(target),
        _recover(target, admin),
        owner=profile_service,
        name="_request_change",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    _end_state(target)


def test_a_sign_in_that_checked_the_old_password_before_the_recovery_gets_a_dead_session(
    monkeypatch, observer
):
    person, admin = _holder(), active_admin()
    target, holder = person.pk, Api()

    results = pause_race(
        monkeypatch,
        observer,
        lambda: holder.login(person.email).status_code,
        _recover(target, admin),
        owner=login_service,
        name="django_login",  # paused after the old password was accepted, before the session is written
        before=True,
        second_blocks=False,
    )
    assert results["second"][0] == "ok" and results["first"] == ("ok", 200)
    assert holder.get("/api/auth/me").status_code == 401
    _end_state(target)
