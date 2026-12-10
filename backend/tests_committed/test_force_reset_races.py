# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""A forced reset against setup-link issue and setup completion, on two connections (Milestone A, F2).

`force_reset` refuses an account still `PENDING_PASSWORD_SETUP` (400, `errors.account`). It takes the
active-Admin advisory lock first (AUD-32: it locks a staff row that membership operations lock, and its audit
insert takes KEY SHARE on the acting Admin), so it is serialised against `issue_credentials(SETUP_LINK)` and
`complete_setup` by that lock and the account row lock, whichever commits first. Each test runs both real
services on their own connections, both committing, pauses `first` while it holds the account row, and
asserts the exact end state in both orders, including the active-Admin count (a forced reset never moves an
account into or out of the active set). Audit queries are scoped by `target_type` and `target_id`. Run as its
own session: `pytest tests_committed`.
"""

from __future__ import annotations

import pytest
from django.db import transaction

from apps.accounts import admin_set, credentials, passwords
from apps.accounts.models import Account, AccountState, CredentialSetupToken, Role, SecurityState
from apps.accounts.services import password as password_service
from apps.accounts.services import staff_credentials
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests_committed.race import active_admin, audit_actions, committed, new_staff, pause_race

pytestmark = pytest.mark.django_db
NEW = "a brand new password"
PENDING_MESSAGE = "This account has not set up its password yet. Reissue its setup link instead."
NONE_, PENDING, FORCE = (
    SecurityState.NONE,
    SecurityState.PENDING_PASSWORD_SETUP,
    SecurityState.FORCE_PASSWORD_RESET,
)


def _force(target: int, actor: int):
    return lambda: staff_credentials.force_reset(
        target, reason="race", admin=Account.objects.get(pk=actor), source_address=None
    )


def _setup_link(target: int, actor: int):
    return lambda: staff_credentials.issue_credentials(
        target, staff_credentials.SETUP_LINK, actor=Account.objects.get(pk=actor), source_address=None
    )


def _complete_setup(token: str):
    return lambda: password_service.complete_setup(token, NEW, NEW, source_address=None)


def _setup_token(target: int) -> str:
    def make():
        with transaction.atomic():
            return credentials.issue_setup_token(Account.objects.get(pk=target))[0]

    return committed(make)


def _state(pk: int) -> tuple[str, str]:
    account = Account.objects.get(pk=pk)
    return account.state, account.security_state


def _forced_resets(pk: int) -> int:
    return AuditLog.objects.filter(
        target_type="account", target_id=str(pk), action=AuditAction.FORCED_RESET
    ).count()


def _admins() -> tuple[int, int, int]:
    """(an active other Admin, the Admin under test (active, nothing pending), the count before the race)."""
    other = active_admin()
    target = new_staff(Role.ADMIN, security_state=NONE_)
    assert admin_set.count_active_admins() == 2
    return other, target, admin_set.count_active_admins()


# --- force_reset against issue_credentials(SETUP_LINK) ------------------------------------------------------


def test_a_setup_link_issued_first_makes_the_waiting_forced_reset_refuse_and_the_admin_count_drops_once(
    monkeypatch, observer
):
    other, target, _ = _admins()
    results = pause_race(
        monkeypatch,
        observer,
        _setup_link(target, other),
        _force(target, other),
        owner=passwords,
        name="set_security_state",  # `first` holds the row (and the advisory lock), state already PENDING
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"account": PENDING_MESSAGE}
    assert _state(target) == (AccountState.ACTIVE, PENDING)
    assert _forced_resets(target) == 0  # refused: nothing written, nothing audited
    assert audit_actions(target) == [AuditAction.SETUP_LINK_ISSUED]
    assert (
        admin_set.count_active_admins() == 1
    )  # the pending Admin left the set exactly once; the other stays


def test_a_forced_reset_first_lets_the_waiting_setup_link_issue_from_the_forced_state(monkeypatch, observer):
    other, target, _ = _admins()
    results = pause_race(
        monkeypatch,
        observer,
        _force(target, other),
        _setup_link(target, other),
        owner=passwords,
        name="set_security_state",  # `first` holds the row; the setup link waits for it
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert _state(target) == (AccountState.ACTIVE, PENDING)  # the link, issued second, wins
    assert audit_actions(target) == [AuditAction.FORCED_RESET, AuditAction.SETUP_LINK_ISSUED]
    forced = AuditLog.objects.get(
        target_type="account", target_id=str(target), action=AuditAction.FORCED_RESET
    )
    assert forced.new_status == FORCE
    link = AuditLog.objects.get(
        target_type="account", target_id=str(target), action=AuditAction.SETUP_LINK_ISSUED
    )
    assert link.new_status == PENDING
    assert admin_set.count_active_admins() == 1  # a forced reset counts as active, the pending link does not


# --- force_reset against complete_setup ---------------------------------------------------------------------


def test_a_completed_setup_first_lets_the_waiting_forced_reset_apply_to_the_now_active_admin(
    monkeypatch, observer
):
    other = active_admin()
    target = new_staff(Role.ADMIN)  # pending password setup
    token = _setup_token(target)
    assert admin_set.count_active_admins() == 1
    results = pause_race(
        monkeypatch,
        observer,
        _complete_setup(token),
        _force(target, other),
        owner=password_service,  # imported by name there
        name="write_password",  # `first` holds the row and has written the password
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert _state(target) == (AccountState.ACTIVE, FORCE)  # the reset applied after setup, on top of it
    account = Account.objects.get(pk=target)
    assert account.check_password(NEW) and account.password_changed_at is not None
    actions = audit_actions(target)
    assert actions[0] == AuditAction.SETUP_LINK_CONSUMED and actions[-1] == AuditAction.FORCED_RESET
    assert _forced_resets(target) == 1
    assert admin_set.count_active_admins() == 2  # setup completion joined the set; FORCE keeps it counted
    assert not CredentialSetupToken.objects.filter(account_id=target, consumed_at__isnull=True).exists()


def test_a_forced_reset_holding_the_row_is_refused_and_the_waiting_setup_completes_unharmed(
    monkeypatch, observer
):
    other = active_admin()
    target = new_staff(Role.ADMIN)
    token = _setup_token(target)
    results = pause_race(
        monkeypatch,
        observer,
        _force(target, other),
        _complete_setup(token),
        owner=staff_credentials,
        name="_staff_target",  # `first` holds the row and has not yet judged the state
    )
    assert results["first"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["first_errors"] == {"account": PENDING_MESSAGE}
    assert results["second"][0] == "ok"  # the refusal rolled back; the setup went on
    assert _state(target) == (AccountState.ACTIVE, NONE_)
    assert Account.objects.get(pk=target).check_password(NEW)
    assert _forced_resets(target) == 0
    assert AuditAction.SETUP_LINK_CONSUMED in audit_actions(target)
    assert admin_set.count_active_admins() == 2
