# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""A forced reset against the suspension of the acting Admin, in both orders (AUD-32, AUD-30).

AUD-32: `force_reset` audits with the acting Admin as actor, and that insert takes KEY SHARE on the
Admin's row; a suspension of that Admin locks the row FOR UPDATE after the active-Admin advisory lock.
Without the advisory lock, a forced reset locking a staff row and a membership operation locking the
acting Admin row in the other order is a deadlock. `force_reset` now takes the advisory lock first,
so the operations serialise and the second one is refused by the AUD-30 actor re-read instead.

Mutation these tests catch: removing `lock_admin_set()` from `staff_credentials.force_reset` (the helper
`race()` then never sees `first` pause on the lock, or never sees `second` waiting on it, and fails).
Both threads run the real services on their own connections and both commit. Run as its own session:
`pytest tests_committed`.
"""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, AccountState, SecurityState
from apps.accounts.services import staff_credentials
from apps.audit.actions import AuditAction
from tests_committed.race import active_admin, audit_actions, race, suspend

pytestmark = pytest.mark.django_db
NONE_, FORCE = SecurityState.NONE, SecurityState.FORCE_PASSWORD_RESET


def _force(target: int, actor: int):
    return lambda: (
        staff_credentials.force_reset(
            target, reason="race", admin=Account.objects.get(pk=actor), source_address=None
        ).pk
    )


def _account(pk: int) -> Account:
    return Account.objects.get(pk=pk)


def test_a_forced_reset_first_makes_the_waiting_suspension_by_the_reset_admin_refuse_without_deadlock(
    monkeypatch, observer
):
    a, b = active_admin(), active_admin()
    # A force-resets B while B suspends A: the reset holds the lock first, so B is already restricted.
    results = race(monkeypatch, observer, _force(b, a), suspend(a, b))
    assert results["first"] == ("ok", b)
    assert results["second"] == ("refused", 403, "FORBIDDEN")  # B is FORCE_PASSWORD_RESET: no authority now
    assert (_account(b).state, _account(b).security_state) == (AccountState.ACTIVE, FORCE)
    assert _account(a).state == AccountState.ACTIVE
    assert audit_actions(b) == [AuditAction.FORCED_RESET] and audit_actions(a) == []


def test_a_suspension_first_makes_the_waiting_forced_reset_by_the_suspended_admin_refuse_without_deadlock(
    monkeypatch, observer
):
    a, b = active_admin(), active_admin()
    # B suspends A while A force-resets B: the suspension holds the lock first, so A is already suspended.
    results = race(monkeypatch, observer, suspend(a, b), _force(b, a))
    assert results["first"] == ("ok", a)
    assert results["second"] == ("refused", 403, "FORBIDDEN")  # A is SUSPENDED: it may no longer reset
    assert _account(a).state == AccountState.SUSPENDED
    assert (_account(b).state, _account(b).security_state) == (AccountState.ACTIVE, NONE_)
    assert audit_actions(a) == [AuditAction.ACCOUNT_SUSPENDED] and audit_actions(b) == []
