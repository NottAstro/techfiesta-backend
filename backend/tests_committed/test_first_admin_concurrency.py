# ruff: noqa: S101  (test assertions, as for tests/** in pyproject.toml)
"""`create_first_admin` under concurrency (Task 10, T10-D; TB-52, D-2, D-6).

Real competing operations on two connections, both committing (see `race.py`): two simultaneous first-Admin
creations, and a setup-link reissue racing a promotion or a suspension. The second operation always waits on
the shared advisory lock and then sees what the first committed. Run as its own session:
`pytest tests_committed`.
"""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction

from apps.accounts import admin_set
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests_committed.race import command, committed, race

pytestmark = pytest.mark.django_db


def _email() -> str:
    return f"first-{uuid.uuid4().hex[:10]}@example.com"


def _admins() -> list[Account]:
    return list(Account.objects.filter(role=Role.ADMIN))


def _created(pk: int) -> int:
    return AuditLog.objects.filter(
        target_type="account", target_id=str(pk), action=AuditAction.ACCOUNT_CREATED
    ).count()


def test_two_simultaneous_first_admin_creations_create_exactly_one_admin(monkeypatch, observer):
    one, two = _email(), _email()
    results = race(
        monkeypatch, observer, command(email=one, name="First Admin"), command(email=two, name="Rival Admin")
    )
    assert results["first"][0] == "ok" and results["first"][1].endswith(
        "a setup link has been queued for its email address."
    )
    assert results["second"] == ("refused", "An Admin account already exists; nothing was changed.")
    admins = _admins()
    assert [a.email for a in admins] == [one] and _created(admins[0].pk) == 1
    assert not Account.objects.filter(email=two).exists()


def _pending_first_admin() -> Account:
    email = _email()
    committed(command(email=email, name="First Admin"))
    return Account.objects.get(email=email)


def _volunteer() -> int:
    return committed(
        lambda: Account.objects.create_staff_account(_email(), full_name="Volunteer", role=Role.VOLUNTEER).pk
    )


def _membership_change(pk: int, **fields):
    """A membership change made under the active-Admin lock, the way every membership operation takes it.

    While the only Admin is still awaiting password setup, no account can act through the API: a
    `PENDING_PASSWORD_SETUP` account cannot hold a session, and since AUD-30 the staff services also refuse
    such an actor after re-reading it (`services/actors.py`). The race these tests guard, that a setup-link
    reissue waits on the lock and re-checks "exactly one Admin" afterwards, is therefore exercised with the
    change applied directly under the same lock rather than through a service call by the pending Admin."""

    def change():
        with transaction.atomic():
            admin_set.lock_admin_set()
            Account.objects.filter(pk=pk).update(**fields)
            return Account.objects.get(pk=pk)

    return change


def test_a_reissue_waiting_for_a_promotion_is_refused_because_two_admins_now_exist(monkeypatch, observer):
    admin = _pending_first_admin()
    volunteer = _volunteer()
    change = _membership_change(volunteer, role=Role.ADMIN)

    def promote():
        return change().role

    results = race(monkeypatch, observer, promote, command(email=admin.email, reissue_setup_link=True))
    assert results["first"] == ("ok", Role.ADMIN)
    assert results["second"] == ("refused", "A reissue needs exactly one Admin account; nothing was changed.")
    reissues = AuditLog.objects.filter(
        target_id=str(admin.pk), action=AuditAction.SETUP_LINK_ISSUED, metadata__reissue=True
    )
    assert not reissues.exists() and len(_admins()) == 2


def test_a_promotion_waiting_for_a_reissue_proceeds_after_it(monkeypatch, observer):
    admin = _pending_first_admin()
    volunteer = _volunteer()
    change = _membership_change(volunteer, role=Role.ADMIN)

    def promote():
        return change().role

    results = race(monkeypatch, observer, command(email=admin.email, reissue_setup_link=True), promote)
    assert results["first"][0] == "ok" and "A new setup link has been queued" in results["first"][1]
    assert results["second"] == ("ok", Role.ADMIN)
    reissues = AuditLog.objects.filter(
        target_id=str(admin.pk), action=AuditAction.SETUP_LINK_ISSUED, metadata__reissue=True
    )
    assert reissues.count() == 1


def test_a_reissue_waiting_for_a_suspension_sees_the_suspended_admin_and_refuses(monkeypatch, observer):
    admin = _pending_first_admin()

    change = _membership_change(admin.pk, state=AccountState.SUSPENDED)

    def suspend():
        return change().state

    results = race(monkeypatch, observer, suspend, command(email=admin.email, reissue_setup_link=True))
    assert results["first"] == ("ok", AccountState.SUSPENDED)
    assert results["second"] == (
        "refused",
        "The Admin account is not an active staff account; nothing was changed.",
    )
    stored = Account.objects.get(pk=admin.pk)
    assert (stored.role, stored.state, stored.security_state) == (
        Role.ADMIN,
        AccountState.SUSPENDED,
        SecurityState.PENDING_PASSWORD_SETUP,
    )  # noqa: E501
