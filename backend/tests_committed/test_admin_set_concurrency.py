# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""The active-Admin invariant under concurrency (Task 10, T10-B; plan §9.4; D-1, D-2, D-7, TB-69).

Two worker threads run on their own database connections, each in its own transaction, and both commit. The
first pauses right after taking the shared advisory lock; the observer checks that the second is waiting on
that **same** lock; the first then commits and the second must see the committed result. Afterwards the
active-Admin set is never empty and the audit trail holds exactly the winner's records.

AUD-24 (SD-104): nobody may suspend their own account or change their own role (403, before the lock).
AUD-30 (TD-10): the staff services re-read the actor under the lock and refuse one that is no longer an
active, unrestricted Admin (403). An actor that passes both is itself an active Admin other than the target,
so the last-Admin guard can no longer refuse a suspension or a demotion reached through the services; it
stays as the backstop behind them. The races first written on a self-suspension now run in one of two ways,
named in each test's docstring:

- **A, reachable:** two active Admins act on each other through the services. The second operation is seen
  waiting on the advisory lock (so it is not a pre-lock AUD-24 refusal), then re-reads its actor and is
  refused 403 because the first operation's committed change took that actor out of the set.
- **B, guarded removal under the lock:** where only the target itself could have asked for its suspension,
  the suspension is `_guarded_suspension`: the service's guarded path minus its actor checks (the lock, the
  target row, the same `guard_last_active_admin` call, the state update), racing a real service operation.
Run as its own session: `pytest tests_committed` (see conftest.py).
"""

from __future__ import annotations

import uuid

import pytest
from django.db import connection, transaction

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


def _guarded_suspension(target_pk: int):
    """Approach B: a callable suspending `target_pk` through `staff_accounts.suspend`'s guarded path minus its
    actor checks; it returns the suspended account's id, as `race.suspend` does.

    When these races start the target is the only active Admin, so only the target could have asked for its
    own suspension, and AUD-24 refuses that before the lock: the race cannot be reached through the service.
    This runs what `suspend` runs once its actor is settled, in the same order: `lock_admin_set()` first (so
    `race()` pauses or observes it exactly as it did the service), the target row `FOR UPDATE`, the same
    `guard_last_active_admin(target)` call, then the state update. It revokes no credential, ends no session
    and records no audit (the service's work, not the guard's), so no suspension record is expected."""

    def run():
        with transaction.atomic():
            admin_set.lock_admin_set()
            target = Account.objects.select_for_update().get(pk=target_pk)
            assert target.state == AccountState.ACTIVE  # a precondition here; `suspend` refuses 400 otherwise
            admin_set.guard_last_active_admin(target)  # TB-69: the call `staff_accounts.suspend` makes
            target.state = AccountState.SUSPENDED
            target.save(update_fields=["state", "updated_at"])
            return target.pk

    return run


def test_two_admins_suspending_each_other_leave_one_active_admin(monkeypatch, observer):
    a, b = active_admin(), active_admin()
    results = race(monkeypatch, observer, suspend(b, a), suspend(a, b))
    assert results["first"] == ("ok", b)
    # AUD-30: the actor is re-read under the lock; B, suspended by A's committed operation, may no longer act
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert admin_set.count_active_admins() == 1 and _account(a).state == AccountState.ACTIVE
    assert audit_actions(b) == [AuditAction.ACCOUNT_SUSPENDED] and audit_actions(a) == []


def test_a_demotion_and_a_suspension_cannot_together_remove_both_admins(monkeypatch, observer):
    """Approach A. B demotes A; A, still an Admin when its request began, suspends B and waits on the lock.

    Written first as B demoting A and then suspending itself (refused 409 by the guard); AUD-24 now refuses a
    self-suspension before the lock. Here the suspension waits on the advisory lock, then re-reads its actor
    (AUD-30): A is a Coin Manager now, so it is refused 403 before the guard, and B stays the active Admin."""
    a, b = active_admin(), active_admin()

    def demote_a():
        return staff_accounts.change_role(
            a, role=Role.COIN_MANAGER, reason="race", actor=Account.objects.get(pk=b), source_address=None
        ).pk

    results = race(monkeypatch, observer, demote_a, suspend(b, a))
    assert results["first"] == ("ok", a)
    assert results["second"] == ("refused", 403, "FORBIDDEN")  # AUD-30: A no longer holds a managing role
    assert admin_set.count_active_admins() == 1
    assert (_account(b).role, _account(b).state) == (Role.ADMIN, AccountState.ACTIVE)
    assert _account(a).role == Role.COIN_MANAGER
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
    """Approach B (AUD-24): A is the only active Admin when the race starts. The guarded suspension of A waits
    on the lock while B completes setup, then counts B as active, so A is not the last and is suspended."""
    a = active_admin()
    b, token = _pending_admin_with_token()

    def complete_setup():
        return password_service.complete_setup(token, NEW, NEW, source_address=None).pk

    results = race(monkeypatch, observer, complete_setup, _guarded_suspension(a))
    assert results["first"] == ("ok", b)
    assert results["second"] == ("ok", a)  # B became active first, so A was no longer the last
    assert admin_set.count_active_admins() == 1 and _account(b).security_state == SecurityState.NONE
    assert _account(a).state == AccountState.SUSPENDED
    assert audit_actions(a) == []  # the guarded path records nothing, and nothing else targeted A


def test_a_suspension_holding_the_lock_is_refused_while_the_other_admin_is_still_pending(
    monkeypatch, observer
):
    """Approach B (AUD-24): the guarded suspension of A, the only active Admin, holds the lock while B's setup
    completion waits on it; B is still pending, so the guard refuses 409 and B then completes setup."""
    a = active_admin()
    b, token = _pending_admin_with_token()

    def complete_setup():
        return password_service.complete_setup(token, NEW, NEW, source_address=None).pk

    results = race(monkeypatch, observer, _guarded_suspension(a), complete_setup)
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED")  # B had not completed setup yet
    assert results["first_errors"] == {"account": admin_set.LAST_ADMIN_MESSAGE}
    assert results["second"] == ("ok", b)
    assert admin_set.count_active_admins() == 2 and audit_actions(a) == []
    assert _account(a).state == AccountState.ACTIVE


def test_a_setup_link_to_one_admin_and_the_suspension_of_the_other_cannot_both_succeed(monkeypatch, observer):
    """Approach A. A issues B a setup link; B, an active Admin when its request began, suspends A and waits.

    Written first as A suspending itself after the setup link (refused 409: B pending left A the last); AUD-24
    now refuses a self-suspension before the lock. Here B's suspension of A waits on the advisory lock, then
    re-reads its actor (AUD-30): B is `PENDING_PASSWORD_SETUP` now, no longer an active Admin, so it is
    refused 403 before the guard, and A stays the one active Admin."""
    a, b = active_admin(), active_admin()

    def setup_link_to_b():
        return staff_credentials.issue_credentials(
            b, "SETUP_LINK", actor=Account.objects.get(pk=a), source_address=None
        )["mechanism"]

    results = race(monkeypatch, observer, setup_link_to_b, suspend(a, b))
    assert results["first"] == ("ok", "SETUP_LINK")
    assert results["second"] == ("refused", 403, "FORBIDDEN")  # AUD-30: B is pending setup now
    assert admin_set.count_active_admins() == 1 and _account(a).state == AccountState.ACTIVE
    assert _account(b).security_state == SecurityState.PENDING_PASSWORD_SETUP
    assert audit_actions(a) == [] and audit_actions(b) == [AuditAction.SETUP_LINK_ISSUED]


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
# A is the only active Admin when each race starts, so its suspension is `_guarded_suspension` (approach B).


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
    """Approach B (AUD-24): A issues the pending B a temporary password while A's guarded suspension waits on
    the lock; B then counts as active (MUST_CHANGE_PASSWORD, D-1), so A is not the last and is suspended."""
    a, b = _active_admin_and_pending_admin()
    assert admin_set.count_active_admins() == 1
    results = race(monkeypatch, observer, _temporary_password_for(b, a), _guarded_suspension(a))
    assert results["first"] == ("ok", "TEMPORARY_PASSWORD")
    assert results["second"] == ("ok", a)  # B counted as active (MUST_CHANGE_PASSWORD, D-1) when A went
    assert admin_set.count_active_admins() == 1
    assert (_account(b).state, _account(b).security_state) == (
        AccountState.ACTIVE,
        SecurityState.MUST_CHANGE_PASSWORD,
    )
    assert _account(a).state == AccountState.SUSPENDED
    assert audit_actions(a) == []  # the guarded path records nothing, and nothing else targeted A
    assert audit_actions(b) == [AuditAction.TEMPORARY_PASSWORD_ISSUED]  # B was created directly, not audited


def test_a_suspension_first_refuses_while_the_other_admin_is_pending_and_the_temporary_password_follows(
    monkeypatch, observer
):
    """Approach B (AUD-24): A's guarded suspension holds the lock while A's temporary password for the pending
    B waits on it; B is still pending, so the guard refuses 409, and the temporary password then follows."""
    a, b = _active_admin_and_pending_admin()
    results = race(monkeypatch, observer, _guarded_suspension(a), _temporary_password_for(b, a))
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
    """Approach B (AUD-24): A reinstates C while A's guarded suspension waits on the lock; C then counts as
    active, so A is not the last and is suspended."""
    a, c = _active_admin_and_suspended_admin()
    assert admin_set.count_active_admins() == 1
    results = race(monkeypatch, observer, _reinstate(c, a), _guarded_suspension(a))
    assert results["first"] == ("ok", AccountState.ACTIVE)
    assert results["second"] == ("ok", a)  # C was active again, so A was no longer the last
    assert admin_set.count_active_admins() == 1
    assert (_account(a).state, _account(c).state) == (AccountState.SUSPENDED, AccountState.ACTIVE)
    assert audit_actions(c) == [AuditAction.ACCOUNT_REINSTATED]
    assert audit_actions(a) == []  # the guarded path records nothing, and nothing else targeted A


def test_a_suspension_first_refuses_while_the_other_admin_is_suspended_and_the_reinstatement_follows(
    monkeypatch, observer
):
    """Approach B (AUD-24): A's guarded suspension holds the lock while A's reinstatement of C waits on it; C
    is still suspended, so the guard refuses 409, and the reinstatement then follows."""
    a, c = _active_admin_and_suspended_admin()
    results = race(monkeypatch, observer, _guarded_suspension(a), _reinstate(c, a))
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED")
    assert results["first_errors"] == {"account": admin_set.LAST_ADMIN_MESSAGE}
    assert results["second"] == ("ok", AccountState.ACTIVE)
    assert admin_set.count_active_admins() == 2 and audit_actions(a) == []
    assert audit_actions(c) == [AuditAction.ACCOUNT_REINSTATED]


def test_a_promotion_first_lets_the_active_admin_be_suspended(monkeypatch, observer):
    """Approach B (AUD-24): A promotes a Volunteer while A's guarded suspension waits on the lock; the new
    Admin then counts as active, so A is not the last and is suspended."""
    a = active_admin()
    volunteer = new_staff(Role.VOLUNTEER, security_state=SecurityState.NONE)
    results = race(monkeypatch, observer, _promote(volunteer, a), _guarded_suspension(a))
    assert results["first"] == ("ok", Role.ADMIN)
    assert results["second"] == ("ok", a)  # the promoted Volunteer is an active Admin, so A was not the last
    assert admin_set.count_active_admins() == 1
    assert (_account(volunteer).role, _account(a).state) == (Role.ADMIN, AccountState.SUSPENDED)
    assert audit_actions(volunteer) == [AuditAction.ROLE_ASSIGNED]
    assert audit_actions(a) == []  # the guarded path records nothing, and nothing else targeted A


def test_a_suspension_first_refuses_and_the_promotion_follows(monkeypatch, observer):
    """Approach B (AUD-24): A's guarded suspension holds the lock while A's promotion of a Volunteer waits on
    it; no other active Admin exists yet, so the guard refuses 409, and the promotion then follows."""
    a = active_admin()
    volunteer = new_staff(Role.VOLUNTEER, security_state=SecurityState.NONE)
    results = race(monkeypatch, observer, _guarded_suspension(a), _promote(volunteer, a))
    assert results["first"] == ("refused", 409, "VALIDATION_FAILED")
    assert results["first_errors"] == {"account": admin_set.LAST_ADMIN_MESSAGE}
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
    # AUD-30: B, demoted by A's committed operation, is re-read as a non-Admin and may no longer act
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert admin_set.count_active_admins() == 1 and _account(a).role == Role.ADMIN
    assert audit_actions(b) == [AuditAction.ROLE_ASSIGNED] and audit_actions(a) == []
