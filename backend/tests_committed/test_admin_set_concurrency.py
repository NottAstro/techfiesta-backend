# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""The active-Admin invariant under concurrency (Task 10, T10-B; plan §9.4; D-1, D-2, D-7, TB-69).

Two worker threads run **real service operations**, each on its own database connection and in its
own transaction, and both commit. The first pauses right after taking the shared advisory lock; the observer
checks that the second is waiting on that **same** lock; the first then commits and the second must see the
committed result. Afterwards the active-Admin set is never empty and the audit trail holds
exactly the winner's records.
Run as its own session: `pytest tests_committed` (see conftest.py).
"""

from __future__ import annotations

import uuid

import pytest
from django.db import connection

from apps.accounts import admin_set, credentials
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.accounts.services import password as password_service
from apps.accounts.services import staff_accounts, staff_credentials
from apps.audit.actions import AuditAction
from tests_committed.race import active_admin, audit_actions, committed, new_staff, race, suspend

pytestmark = pytest.mark.django_db
NEW = "a brand new password"


def _account(pk: int) -> Account:
    return Account.objects.get(pk=pk)


def test_two_admins_suspending_each_other_leave_one_active_admin(monkeypatch, observer):
    a, b = active_admin(), active_admin()
    results = race(monkeypatch, observer, suspend(b, a), suspend(a, b))
    assert results["first"] == ("ok", b)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")  # it saw B's committed suspension
    assert admin_set.count_active_admins() == 1 and _account(a).state == AccountState.ACTIVE
    assert audit_actions(b) == [AuditAction.ACCOUNT_SUSPENDED] and audit_actions(a) == []


def test_a_demotion_and_a_suspension_cannot_together_remove_both_admins(monkeypatch, observer):
    a, b = active_admin(), active_admin()

    def demote_a():
        return staff_accounts.change_role(
            a, role=Role.COIN_MANAGER, reason="race", actor=Account.objects.get(pk=b), source_address=None
        ).pk

    results = race(monkeypatch, observer, demote_a, suspend(b, b))
    assert results["first"] == ("ok", a)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert admin_set.count_active_admins() == 1 and _account(b).state == AccountState.ACTIVE
    assert audit_actions(a) == [AuditAction.ROLE_ASSIGNED] and audit_actions(b) == []


def _pending_admin_with_token() -> tuple[int, str]:
    def make():
        account = Account.objects.create_staff_account(
            f"race-{uuid.uuid4().hex[:10]}@example.com", full_name="Race", role=Role.ADMIN
        )
        token, _ = credentials.issue_setup_token(account)
        return account.pk, token

    return committed(make)


def test_a_suspension_waiting_for_a_setup_completion_sees_the_new_active_admin(monkeypatch, observer):
    a = active_admin()
    b, token = _pending_admin_with_token()

    def complete_setup():
        return password_service.complete_setup(token, NEW, NEW, source_address=None).pk

    results = race(monkeypatch, observer, complete_setup, suspend(a, a))
    assert results["first"] == ("ok", b)
    assert results["second"] == ("ok", a)  # B became active first, so A was no longer the last
    assert admin_set.count_active_admins() == 1 and _account(b).security_state == SecurityState.NONE
    assert AuditAction.ACCOUNT_SUSPENDED in audit_actions(a)


def test_a_suspension_holding_the_lock_is_refused_while_the_other_admin_is_still_pending(
    monkeypatch, observer
):
    a = active_admin()
    b, token = _pending_admin_with_token()

    def complete_setup():
        return password_service.complete_setup(token, NEW, NEW, source_address=None).pk

    results = race(monkeypatch, observer, suspend(a, a), complete_setup)
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED")  # B had not completed setup yet
    assert results["second"] == ("ok", b)
    assert admin_set.count_active_admins() == 2 and audit_actions(a) == []


def test_a_setup_link_to_one_admin_and_the_suspension_of_the_other_cannot_both_succeed(monkeypatch, observer):
    a, b = active_admin(), active_admin()

    def setup_link_to_b():
        return staff_credentials.issue_credentials(
            b, "SETUP_LINK", actor=Account.objects.get(pk=a), source_address=None
        )["mechanism"]

    results = race(monkeypatch, observer, setup_link_to_b, suspend(a, a))
    assert results["first"] == ("ok", "SETUP_LINK")
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")  # B is pending setup now: A is the last
    assert admin_set.count_active_admins() == 1 and _account(a).state == AccountState.ACTIVE
    assert _account(b).security_state == SecurityState.PENDING_PASSWORD_SETUP and audit_actions(a) == []


def test_two_role_changes_on_one_account_serialise_and_the_second_sees_the_first(monkeypatch, observer):
    admin = active_admin()
    volunteer = new_staff(Role.VOLUNTEER, security_state=SecurityState.NONE)

    def to_coin_manager():
        return staff_accounts.change_role(
            volunteer,
            role=Role.COIN_MANAGER,
            reason="race",
            actor=Account.objects.get(pk=admin),
            source_address=None,
        ).role

    results = race(monkeypatch, observer, to_coin_manager, to_coin_manager)
    assert results["first"] == ("ok", Role.COIN_MANAGER)
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")  # same role now (D-8)
    assert audit_actions(volunteer) == [AuditAction.ROLE_ASSIGNED]
    assert connection.vendor == "postgresql"


# --- the last-Admin invariant under the remaining paths (Milestone A, regression 8) -----------------------


def _temporary_password_for(target_pk: int, actor_pk: int):
    return lambda: staff_credentials.issue_credentials(
        target_pk, "TEMPORARY_PASSWORD", actor=Account.objects.get(pk=actor_pk), source_address=None
    )["mechanism"]


def _reinstate(target_pk: int, actor_pk: int):
    return lambda: (
        staff_accounts.reinstate(
            target_pk, reason="race", actor=Account.objects.get(pk=actor_pk), source_address=None
        ).state
    )


def _promote(target_pk: int, actor_pk: int):
    return lambda: (
        staff_accounts.change_role(
            target_pk,
            role=Role.ADMIN,
            reason="race",
            actor=Account.objects.get(pk=actor_pk),
            source_address=None,
        ).role
    )


def _active_admin_and_pending_admin() -> tuple[int, int]:
    return active_admin(), new_staff(Role.ADMIN)  # B is created pending password setup: not yet counted


def test_a_temporary_password_for_the_pending_admin_first_lets_the_active_admin_be_suspended(
    monkeypatch, observer
):
    a, b = _active_admin_and_pending_admin()
    assert admin_set.count_active_admins() == 1
    results = race(monkeypatch, observer, _temporary_password_for(b, a), suspend(a, a))
    assert results["first"] == ("ok", "TEMPORARY_PASSWORD")
    assert results["second"] == ("ok", a)  # B counted as active (MUST_CHANGE_PASSWORD, D-1) when A went
    assert admin_set.count_active_admins() == 1
    assert (_account(b).state, _account(b).security_state) == (
        AccountState.ACTIVE,
        SecurityState.MUST_CHANGE_PASSWORD,
    )
    assert _account(a).state == AccountState.SUSPENDED
    assert audit_actions(a) == [AuditAction.ACCOUNT_SUSPENDED]
    assert audit_actions(b) == [AuditAction.TEMPORARY_PASSWORD_ISSUED]  # B was created directly, not audited


def test_a_suspension_first_refuses_while_the_other_admin_is_pending_and_the_temporary_password_follows(
    monkeypatch, observer
):
    a, b = _active_admin_and_pending_admin()
    results = race(monkeypatch, observer, suspend(a, a), _temporary_password_for(b, a))
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED")  # B was still pending: A is the last
    assert results["first_errors"] == {"account": admin_set.LAST_ADMIN_MESSAGE}
    assert results["second"] == ("ok", "TEMPORARY_PASSWORD")
    assert admin_set.count_active_admins() == 2
    assert _account(a).state == AccountState.ACTIVE and audit_actions(a) == []
    assert _account(b).security_state == SecurityState.MUST_CHANGE_PASSWORD


def _active_admin_and_suspended_admin() -> tuple[int, int]:
    return active_admin(), new_staff(
        Role.ADMIN, security_state=SecurityState.NONE, state=AccountState.SUSPENDED
    )


def test_a_reinstatement_first_lets_the_active_admin_be_suspended(monkeypatch, observer):
    a, c = _active_admin_and_suspended_admin()
    assert admin_set.count_active_admins() == 1
    results = race(monkeypatch, observer, _reinstate(c, a), suspend(a, a))
    assert results["first"] == ("ok", AccountState.ACTIVE)
    assert results["second"] == ("ok", a)  # C was active again, so A was no longer the last
    assert admin_set.count_active_admins() == 1
    assert (_account(a).state, _account(c).state) == (AccountState.SUSPENDED, AccountState.ACTIVE)
    assert audit_actions(c) == [AuditAction.ACCOUNT_REINSTATED] and audit_actions(a) == [
        AuditAction.ACCOUNT_SUSPENDED
    ]


def test_a_suspension_first_refuses_while_the_other_admin_is_suspended_and_the_reinstatement_follows(
    monkeypatch, observer
):
    a, c = _active_admin_and_suspended_admin()
    results = race(monkeypatch, observer, suspend(a, a), _reinstate(c, a))
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED")
    assert results["second"] == ("ok", AccountState.ACTIVE)
    assert admin_set.count_active_admins() == 2 and audit_actions(a) == []
    assert audit_actions(c) == [AuditAction.ACCOUNT_REINSTATED]


def test_a_promotion_first_lets_the_active_admin_be_suspended(monkeypatch, observer):
    a = active_admin()
    volunteer = new_staff(Role.VOLUNTEER, security_state=SecurityState.NONE)
    results = race(monkeypatch, observer, _promote(volunteer, a), suspend(a, a))
    assert results["first"] == ("ok", Role.ADMIN)
    assert results["second"] == ("ok", a)  # the promoted Volunteer is an active Admin, so A was not the last
    assert admin_set.count_active_admins() == 1
    assert (_account(volunteer).role, _account(a).state) == (Role.ADMIN, AccountState.SUSPENDED)
    assert audit_actions(volunteer) == [AuditAction.ROLE_ASSIGNED]


def test_a_suspension_first_refuses_and_the_promotion_follows(monkeypatch, observer):
    a = active_admin()
    volunteer = new_staff(Role.VOLUNTEER, security_state=SecurityState.NONE)
    results = race(monkeypatch, observer, suspend(a, a), _promote(volunteer, a))
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED")
    assert results["second"] == ("ok", Role.ADMIN)
    assert admin_set.count_active_admins() == 2 and _account(a).state == AccountState.ACTIVE
    assert audit_actions(a) == [] and audit_actions(volunteer) == [AuditAction.ROLE_ASSIGNED]


def _demote(target_pk: int, actor_pk: int):
    return lambda: (
        staff_accounts.change_role(
            target_pk,
            role=Role.COIN_MANAGER,
            reason="race",
            actor=Account.objects.get(pk=actor_pk),
            source_address=None,
        ).role
    )


def test_two_admins_demoting_each_other_leave_one_active_admin(monkeypatch, observer):
    a, b = active_admin(), active_admin()
    results = race(monkeypatch, observer, _demote(b, a), _demote(a, b))
    assert results["first"] == ("ok", Role.COIN_MANAGER)
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")  # it saw B's committed demotion
    assert admin_set.count_active_admins() == 1 and _account(a).role == Role.ADMIN
    assert audit_actions(b) == [AuditAction.ROLE_ASSIGNED] and audit_actions(a) == []
