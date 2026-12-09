# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""Permission grants under concurrency, on two connections (Phase 2 Task 11, C-5; plan T11-C).

Real services on real worker connections, both committing. `first` pauses while it holds its row locks (the
`after_locks` hook of `apps.access.services`, or `_locked_target` of `staff_accounts`); `second` must be seen
blocked by `first`'s backend, then both finish and the end state is asserted in both orders. The deadlock and
free-running tests start both threads together; the lock-order test also holds each thread between its two row
locks (a barrier in the account lookup that follows each lock), the only point where a wrong lock order can
deadlock. Audit queries are scoped by `target_type` and `target_id`. Run as its own session:
`pytest tests_committed`.
"""

from __future__ import annotations

import threading
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.db import connection, transaction
from django.db.backends.signals import connection_created
from django.utils import timezone

from apps.access import selectors
from apps.access import services as access_services
from apps.access.capabilities import role_may_hold
from apps.access.models import GrantablePermission, PermissionGrant
from apps.accounts.models import Account, AccountSession, AccountState, Role, SecurityState
from apps.accounts.services import staff_accounts
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api
from tests_committed import race
from tests_committed.race import JOIN, active_admin, committed, new_staff, pause_race, suspend

pytestmark = pytest.mark.django_db

PROCTOR = GrantablePermission.PROCTOR
REVIEW = GrantablePermission.SIDEQUEST_REVIEW
MANAGE = GrantablePermission.SIDEQUEST_MANAGE
NONE_ = SecurityState.NONE


@pytest.fixture(autouse=True)
def _lock_timeout():
    """No test can hang on a lock: every connection opened meanwhile gives up after 25 s."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


# --- building blocks --------------------------------------------------------------------------------------


def _staff(role: str) -> int:
    return new_staff(role, security_state=NONE_)


def _as(pk: int) -> Account:
    return Account.objects.get(pk=pk)


def _grant(actor: int, target: int, permission=PROCTOR):
    return lambda: (
        access_services.grant_permission(
            target, permission, expires_at=None, actor=_as(actor), source_address=None
        ).pk
    )


def _revoke(grant_id: int, actor: int):
    return lambda: (
        access_services.revoke_permission(grant_id, reason="race", actor=_as(actor), source_address=None).pk
    )


def _change_role(target: int, role: str, actor: int):
    return lambda: (
        staff_accounts.change_role(target, role=role, reason="race", actor=_as(actor), source_address=None).pk
    )


def _make_grant(actor: int, target: int, permission=PROCTOR) -> int:
    return committed(_grant(actor, target, permission))


def _grants(pk: int) -> list[PermissionGrant]:
    return list(PermissionGrant.objects.filter(account_id=pk).order_by("pk"))


def _live_grants_the_role_may_not_hold(pk: int) -> list[str]:
    account = _as(pk)
    live = PermissionGrant.objects.filter(selectors.live_q(timezone.now()), account_id=pk)
    return [g.permission for g in live if not role_may_hold(account.role, g.permission)]


def _audit(grant_id: int, action: str | None = None):
    rows = AuditLog.objects.filter(target_type="permission_grant", target_id=str(grant_id))
    return rows.filter(action=action) if action else rows


def _on_grant_locks(monkeypatch, observer, first, second, **options):
    """`first` pauses right after taking the actor and target row locks of a grant or revocation."""
    return pause_race(
        monkeypatch, observer, first, second, owner=access_services, name="after_locks", **options
    )


def _on_target_lock(monkeypatch, observer, first, second):
    """`first` is a suspend or role change holding the Admin-set lock and the target row."""
    return pause_race(monkeypatch, observer, first, second, owner=staff_accounts, name="_locked_target")


def _free_run(first, second) -> dict:
    """Start both operations at the same instant on their own connections, no pause."""
    results: dict = {}
    start = threading.Barrier(2)

    def worker(name, fn):
        def gated():
            start.wait(10)
            return fn()

        race._thread_worker(results, name, gated)

    threads = [
        threading.Thread(target=worker, args=(name, fn), name=name)
        for name, fn in (("first", first), ("second", second))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(JOIN)
    assert not any(t.is_alive() for t in threads), f"a racing operation did not finish: {results}"
    return results


def _no_errors(results: dict) -> None:
    for name in ("first", "second"):
        assert results[name][0] != "error", f"{name}: {results[name][1]}\n{results.get(f'{name}_traceback')}"


class _Objects:
    """Stands in for `Model.objects` in a module under test: every `filter` call is reported to `hook`."""

    def __init__(self, real, hook):
        self._real, self._hook = real, hook

    def filter(self, *args, **kwargs):
        self._hook(kwargs)
        return self._real.filter(*args, **kwargs)


# --- 1. two managers granting to each other ---------------------------------------------------------------


def test_two_sidequest_managers_granting_to_each_other_both_succeed_with_one_blocking_the_other(
    monkeypatch, observer
):
    a, b = _staff(Role.SIDEQUEST_MANAGER), _staff(Role.SIDEQUEST_MANAGER)
    results = _on_grant_locks(monkeypatch, observer, _grant(a, b), _grant(b, a))
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    (to_b,), (to_a,) = _grants(b), _grants(a)
    assert (to_b.granted_by_id, to_b.permission, to_b.revoked_at) == (a, PROCTOR, None)
    assert (to_a.granted_by_id, to_a.permission, to_a.revoked_at) == (b, PROCTOR, None)
    assert _audit(to_b.pk).count() == 1 and _audit(to_a.pk).count() == 1


def test_mutual_grants_never_deadlock_even_when_each_holds_one_lock_before_asking_for_the_other(monkeypatch):
    """Each thread waits (up to 2 s) after its first row lock for the other to take its own first lock. Taken
    in primary-key order the second thread is already blocked on that same first row and the wait times out;
    taken target-first the two cross and PostgreSQL reports a deadlock."""
    a, b = _staff(Role.SIDEQUEST_MANAGER), _staff(Role.SIDEQUEST_MANAGER)
    gate = threading.Barrier(2)
    seen = threading.local()
    hits = []

    def hook(kwargs):
        # only the lookups under the row locks (the unlocked pre-check runs outside the transaction)
        if "pk" in kwargs and connection.in_atomic_block and not getattr(seen, "done", False):
            seen.done = True
            hits.append(threading.current_thread().name)
            try:
                gate.wait(2)
            except threading.BrokenBarrierError:
                pass

    shim = SimpleNamespace(_meta=Account._meta, objects=_Objects(Account.objects, hook))
    monkeypatch.setattr(access_services, "Account", shim)
    results = _free_run(_grant(a, b), _grant(b, a))
    _no_errors(results)
    assert sorted(hits) == ["first", "second"], hits  # the barrier was reached in both threads
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert len(_grants(a)) == 1 and len(_grants(b)) == 1


# --- 2. a grant racing the Coordinator's demotion ---------------------------------------------------------


def test_a_grant_committed_first_is_revoked_by_the_waiting_demotion_to_volunteer(monkeypatch, observer):
    admin, coordinator = active_admin(), _staff(Role.EVENT_COORDINATOR)
    results = _on_grant_locks(
        monkeypatch,
        observer,
        _grant(admin, coordinator, MANAGE),
        _change_role(coordinator, Role.VOLUNTEER, admin),
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    (grant,) = _grants(coordinator)
    assert grant.revoked_at is not None and grant.revoked_by_id == admin
    assert _as(coordinator).role == Role.VOLUNTEER
    assert _live_grants_the_role_may_not_hold(coordinator) == []
    # 4.3 CP-6 (H H-2): `context` is required; these grants are unscoped, so NO_CONTEXT decides them.
    assert not selectors.has_permission(_as(coordinator), MANAGE, context=selectors.NO_CONTEXT)
    assert [a.action for a in _audit(grant.pk).order_by("id")] == [
        AuditAction.PERMISSION_GRANTED,
        AuditAction.PERMISSION_REVOKED,
    ]
    assert _audit(grant.pk, AuditAction.PERMISSION_REVOKED).get().metadata["cause"] == "role_change"


def test_a_demotion_committed_first_makes_the_waiting_grant_refuse(monkeypatch, observer):
    admin, coordinator = active_admin(), _staff(Role.EVENT_COORDINATOR)
    results = _on_target_lock(
        monkeypatch,
        observer,
        _change_role(coordinator, Role.VOLUNTEER, admin),
        _grant(admin, coordinator, MANAGE),
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {
        "account_id": "An account with this role cannot hold this permission."
    }
    assert _grants(coordinator) == []
    assert _live_grants_the_role_may_not_hold(coordinator) == []


def test_a_demotion_revokes_the_grants_it_cannot_keep_and_leaves_the_ones_it_can(monkeypatch, observer):
    """Coordinator -> Volunteer keeps PROCTOR (a Volunteer may hold it) and ends the SideQuest grants."""
    admin, coordinator = active_admin(), _staff(Role.EVENT_COORDINATOR)
    proctor, review = _make_grant(admin, coordinator), _make_grant(admin, coordinator, REVIEW)
    results = _on_grant_locks(
        monkeypatch,
        observer,
        _grant(admin, coordinator, MANAGE),
        _change_role(coordinator, Role.VOLUNTEER, admin),
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    by_permission = {g.permission: g for g in _grants(coordinator)}
    assert by_permission[PROCTOR].revoked_at is None and by_permission[PROCTOR].pk == proctor
    assert by_permission[REVIEW].revoked_at is not None and by_permission[REVIEW].pk == review
    assert by_permission[MANAGE].revoked_at is not None
    assert _live_grants_the_role_may_not_hold(coordinator) == []


# --- 3. a grant racing a suspension of the target (or of the grantor) -------------------------------------


def test_a_grant_committed_before_the_suspension_never_counts_for_the_suspended_account(
    monkeypatch, observer
):
    manager, admin, volunteer = _staff(Role.SIDEQUEST_MANAGER), active_admin(), _staff(Role.VOLUNTEER)
    results = _on_grant_locks(monkeypatch, observer, _grant(manager, volunteer), suspend(volunteer, admin))
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert _as(volunteer).state == AccountState.SUSPENDED
    (grant,) = _grants(volunteer)
    assert grant.revoked_at is None  # a suspension keeps the row; the selector is what refuses it
    assert selectors.effective_grants(_as(volunteer)).count() == 0
    assert not selectors.has_permission(_as(volunteer), PROCTOR, context=selectors.NO_CONTEXT)  # H H-2


def test_a_suspension_committed_first_makes_the_waiting_grant_refuse(monkeypatch, observer):
    manager, admin, volunteer = _staff(Role.SIDEQUEST_MANAGER), active_admin(), _staff(Role.VOLUNTEER)
    results = _on_target_lock(monkeypatch, observer, suspend(volunteer, admin), _grant(manager, volunteer))
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"account_id": "Only an active account can be granted a permission."}
    assert _grants(volunteer) == []


def test_a_grantor_suspended_first_makes_its_waiting_grant_refuse_and_nothing_deadlocks(
    monkeypatch, observer
):
    """The suspension locks the grantor row FOR UPDATE; the grant takes it FOR SHARE and judges it after."""
    manager, admin, volunteer = _staff(Role.SIDEQUEST_MANAGER), active_admin(), _staff(Role.VOLUNTEER)
    results = _on_target_lock(monkeypatch, observer, suspend(manager, admin), _grant(manager, volunteer))
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert _grants(volunteer) == []


def test_a_grant_holding_the_grantor_row_lets_the_suspension_of_the_grantor_wait_then_succeed(
    monkeypatch, observer
):
    manager, admin, volunteer = _staff(Role.SIDEQUEST_MANAGER), active_admin(), _staff(Role.VOLUNTEER)
    results = _on_grant_locks(monkeypatch, observer, _grant(manager, volunteer), suspend(manager, admin))
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert _as(manager).state == AccountState.SUSPENDED
    assert len(_grants(volunteer)) == 1  # decided while its grantor was still active


# --- 4. a revocation racing a login of the holder ---------------------------------------------------------


def _holder_with_password() -> int:
    pk = _staff(Role.VOLUNTEER)

    def set_password():
        from django.contrib.auth.hashers import make_password

        Account.objects.filter(pk=pk).update(password=make_password(PASSWORD))

    committed(set_password)
    return pk


def _login(pk: int):
    def run():
        api = Api()
        response = api.login(_as(pk).email)
        return response.status_code, api.session_key

    return run


def test_a_login_racing_a_revocation_waits_for_it_and_the_session_it_gets_carries_no_permission(
    monkeypatch, observer
):
    admin, holder = active_admin(), _holder_with_password()
    grant_id = _make_grant(admin, holder)
    results = _on_grant_locks(monkeypatch, observer, _revoke(grant_id, admin), _login(holder))
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    status, cookie = results["second"][1]
    assert status == 200
    assert _grants(holder)[0].revoked_at is not None
    assert not selectors.has_permission(_as(holder), PROCTOR, context=selectors.NO_CONTEXT)  # H H-2
    # Whatever session the login holds, it carries no permission: the next request reads the grants afresh.
    session = AccountSession.objects.filter(account_id=holder)
    assert session.count() == 1 and session.get().session_key == cookie
    replay = Api()
    replay.client.cookies["sessionid"] = cookie
    me = replay.get("/api/auth/me")
    assert me.status_code == 200 and me.json()["account"]["permissions"] == []


def test_a_login_committed_before_the_revocation_has_its_session_deleted_by_it(monkeypatch, observer):
    """The other order: the login's session is committed, then the revocation deletes every session."""
    admin, holder = active_admin(), _holder_with_password()
    grant_id = _make_grant(admin, holder)
    status, cookie = committed(_login(holder))
    assert status == 200 and AccountSession.objects.filter(account_id=holder, session_key=cookie).exists()
    committed(_revoke(grant_id, admin))
    assert not AccountSession.objects.filter(account_id=holder).exists()


# --- 5. two expiry sweeps over the same lapsed grant ------------------------------------------------------


def _lapsed(actor: int, holder: int) -> int:
    def make():
        now = timezone.now()
        return PermissionGrant.objects.create(
            account_id=holder,
            permission=PROCTOR,
            granted_by_id=actor,
            granted_at=now - timedelta(hours=2),
            expires_at=now - timedelta(hours=1),
        ).pk

    return committed(make)


def test_two_sweeps_over_one_lapsed_grant_write_exactly_one_expiry_row(monkeypatch, observer):
    manager, holder = _staff(Role.SIDEQUEST_MANAGER), _staff(Role.VOLUNTEER)
    grant_id = _lapsed(manager, holder)
    results = pause_race(
        monkeypatch,
        observer,
        access_services.record_expired_grants,
        access_services.record_expired_grants,
        owner=audit,  # `first` has written its audit row, uncommitted, and still holds the sweep lock
        name="record",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert results["first"][1] >= 1  # the first sweep audited it (it may also have caught older lapses)
    assert _audit(grant_id, AuditAction.PERMISSION_EXPIRED).count() == 1
    assert _audit(grant_id).count() == 1
    committed(access_services.record_expired_grants)  # a later sweep finds nothing new
    assert _audit(grant_id).count() == 1


def test_a_lapse_audited_by_a_sweep_that_committed_after_the_candidate_scan_is_not_audited_again(monkeypatch):
    """The stale-scan case: the candidate list was read, then another sweep committed this grant's expiry row.
    The fresh-statement recheck must catch it (the scan's own `NOT EXISTS` cannot)."""
    manager, holder = _staff(Role.SIDEQUEST_MANAGER), _staff(Role.VOLUNTEER)
    grant_id = _lapsed(manager, holder)
    injected = []

    def hook(kwargs):
        if kwargs.get("target_id") == str(grant_id) and not injected:  # the recheck of this grant
            injected.append(True)

            def other_sweep():
                with transaction.atomic():
                    audit.record(
                        AuditAction.PERMISSION_EXPIRED,
                        actor=audit.SYSTEM,
                        correlation_id=audit.new_correlation_id(),
                        # N-9: no participant for a staff holder
                        target=("permission_grant", str(grant_id)),
                    )

            committed(other_sweep)

    shim = SimpleNamespace(objects=_Objects(AuditLog.objects, hook))
    monkeypatch.setattr(access_services, "AuditLog", shim)
    committed(access_services.record_expired_grants)
    assert injected == [True]
    assert _audit(grant_id, AuditAction.PERMISSION_EXPIRED).count() == 1


# --- 6. an Admin acting on account C while the same Admin grants to C -------------------------------------


@pytest.mark.parametrize("round_", range(3))
def test_an_admin_suspending_an_account_while_granting_to_it_never_deadlocks(round_):
    admin, coordinator = active_admin(), _staff(Role.EVENT_COORDINATOR)
    results = _free_run(_grant(admin, coordinator, REVIEW), suspend(coordinator, admin))
    _no_errors(results)
    assert results["second"][0] == "ok"
    assert results["first"][0] in ("ok", "refused")
    assert _as(coordinator).state == AccountState.SUSPENDED
    assert selectors.effective_grants(_as(coordinator)).count() == 0


@pytest.mark.parametrize("round_", range(3))
def test_an_admin_demoting_an_account_while_granting_to_it_never_deadlocks_or_leaves_a_stale_grant(round_):
    admin, coordinator = active_admin(), _staff(Role.EVENT_COORDINATOR)
    results = _free_run(_grant(admin, coordinator, REVIEW), _change_role(coordinator, Role.VOLUNTEER, admin))
    _no_errors(results)
    assert results["second"][0] == "ok" and results["first"][0] in ("ok", "refused")
    assert _as(coordinator).role == Role.VOLUNTEER
    assert _live_grants_the_role_may_not_hold(coordinator) == []
    assert selectors.effective_grants(_as(coordinator)).count() == 0


# --- 7. the unlocked pre-check (security L-3) -------------------------------------------------------------


def test_a_manager_granting_to_an_admin_while_that_admin_suspends_the_manager_is_refused_without_deadlock(
    monkeypatch, observer
):
    """Admin A (lower pk) suspends SideQuest Manager S, holding S's row. S posts a grant targeting A. Taken
    target-first the grant would lock A, then wait for S while the suspension's audit insert waits for A: a
    deadlock. The pre-check refuses S's request (A is outside S's authority) before any lock."""
    admin = active_admin()  # created first: the lower primary key
    manager = _staff(Role.SIDEQUEST_MANAGER)
    assert admin < manager
    results = pause_race(
        monkeypatch,
        observer,
        suspend(manager, admin),
        _grant(manager, admin),
        owner=staff_accounts,
        name="_locked_target",
        second_blocks=False,  # the grant must finish by itself while the suspension still holds S
    )
    _no_errors(results)
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert _as(manager).state == AccountState.SUSPENDED
    assert _grants(admin) == []


def test_an_admin_granting_to_a_lower_pk_admin_who_suspends_the_grantor_is_refused_not_deadlocked(
    monkeypatch, observer
):
    """A2 (lower pk) suspends A1 holding A1's row; A1 posts a grant targeting A2. An Admin is always in
    authority, so only the holder-role pre-check keeps this off the row locks (A2 cannot hold Proctor)."""
    a2 = active_admin()
    a1 = active_admin()
    assert a2 < a1
    results = pause_race(
        monkeypatch,
        observer,
        suspend(a1, a2),
        _grant(a1, a2),
        owner=staff_accounts,
        name="_locked_target",
        second_blocks=False,
    )
    _no_errors(results)
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert "account_id" in results["second_errors"]
    assert _as(a1).state == AccountState.SUSPENDED
    assert _grants(a2) == []


# --- 8. the expiry sweep racing a revocation of the lapsed grant (code review S1) --------------------------


def test_a_revocation_holding_the_holder_of_a_lapsed_grant_does_not_block_or_deadlock_the_sweep(
    monkeypatch, observer
):
    """The revocation holds the holder row FOR UPDATE and has not yet locked the grant. The sweep skips that
    holder (retried next sweep) instead of locking the grant and then waiting for the holder."""
    admin, holder = active_admin(), _staff(Role.VOLUNTEER)
    grant_id = _lapsed(admin, holder)
    results = _on_grant_locks(
        monkeypatch,
        observer,
        _revoke(grant_id, admin),
        access_services.record_expired_grants,
        second_blocks=False,
    )
    _no_errors(results)
    assert results["second"] == ("ok", 0)  # skipped: the holder was busy
    assert results["first"] == ("refused", 400, "VALIDATION_FAILED")  # "not live": it had lapsed already
    assert "grant_id" in results["first_errors"]
    assert _audit(grant_id, AuditAction.PERMISSION_EXPIRED).count() == 0
    assert _grants(holder)[0].revoked_at is None
    assert committed(access_services.record_expired_grants) >= 1  # the next sweep audits it, once
    assert _audit(grant_id, AuditAction.PERMISSION_EXPIRED).count() == 1


def test_a_revocation_waiting_for_a_sweep_that_audited_the_lapse_is_refused_with_one_expiry_row(
    monkeypatch, observer
):
    """The other order: the sweep holds the holder (KEY SHARE) and the grant and has written its audit row;
    the revocation waits on the holder, then finds the grant not live."""
    admin, holder = active_admin(), _staff(Role.VOLUNTEER)
    grant_id = _lapsed(admin, holder)
    results = pause_race(
        monkeypatch,
        observer,
        access_services.record_expired_grants,
        _revoke(grant_id, admin),
        owner=audit,
        name="record",
    )
    _no_errors(results)
    assert results["first"][0] == "ok" and results["first"][1] >= 1
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert _audit(grant_id, AuditAction.PERMISSION_EXPIRED).count() == 1
    assert _grants(holder)[0].revoked_at is None
