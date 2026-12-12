# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text)
"""The SideQuest lab desk under concurrency, on real worker connections that commit (plan 4.8a A.6, races R-a1 to
R-a10; SQ-6, SQ-12, IC-4). Run as its own session: `pytest tests_committed`.

Each race builds its own committed world (a new Admin, event, terminals, session and participants; the previous
test's activity is deactivated, because one active Typing activity may exist). Worker `first` pauses while it
holds its locks, `second` must be seen blocked by it, then both finish with one serial outcome and nothing
deadlocks. The SideQuest clock is pinned to Day 1, 10:00 IST.

IMPLEMENTED: R-a1, R-a2, R-a3, R-a5, R-a6, R-a7, R-a9, R-a10 and the registration race of R-a8 (as direct
SQL: 4.6d's cancel does not exist yet). NOT IMPLEMENTED: R-a4 is covered by the same counter lock as R-a9 (a
limit approval holds `ConfigCounter` `FOR UPDATE`, a start holds it `FOR SHARE`); R-a11 waits for 4.8d; R-a12
(the SETTLED transition against a start) needs the lifecycle transition and is proved at integration.

MUTATIONS expected to fail a race (none was run when this file was written): removing the partial terminal index
fails R-a1; reading the limit before the participant lock fails R-a3; locking the participant after the config or
session row fails the lock-order test in tests/sidequest."""

from __future__ import annotations

import uuid

import pytest
from django.db import connection, transaction

from apps.access import services as access_services
from apps.accounts.models import Account, AccountState
from apps.idempotency import records
from apps.sidequest import clock, configuration, lab, locks
from apps.sidequest.models import ProposalState
from tests.sidequest.world import World, ist
from tests_committed.race import Pause, _run, blocked_by, committed

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-SQ-11", "FR-SQ-22", scope="infrastructure")]


@pytest.fixture(autouse=True)
def _clock(monkeypatch):
    monkeypatch.setattr(clock, "instant", lambda: ist(1, 10, 0))


@pytest.fixture
def world():
    def build():
        from apps.sidequest.models import QuestActivity, SideQuestSettings

        QuestActivity.objects.update(active=False)  # one active Typing activity at a time
        SideQuestSettings.objects.filter(pk=1).update(lookup_limit_per_window=10000, default_daily_limit=2)
        w = World(tag=uuid.uuid4().hex[:6])
        w.proctor(w.volunteer, session=True)
        return w

    return committed(build)


def person(world) -> tuple[int, str]:
    def make():
        with transaction.atomic():  # the order's deferred check needs its line items in the same commit
            p = world.registered()
        return p.pk, p.unique_user_id

    return committed(make)


def checkin(world, uid: str, operator=None) -> str:
    return committed(
        lambda: (
            lab.check_in(
                operator_id=(operator or world.admin).pk,
                session_ref=world.session.ref,
                key_type="unique_user_id",
                key_value=uid,
                correlation_id=uuid.uuid4(),
            ).checkin.ref
        )
    )


def start(world, operator, cin: str, terminal, *, tier="EASY"):
    return (
        lambda: lab.start_attempt(
            operator_id=operator.pk,
            checkin_ref=cin,
            terminal_code=terminal.code,
            tier_code=tier,
            external_handle=f"h-{cin}",  # the same handle per participant: a differing one is refused
            idempotency_key=f"key-{uuid.uuid4().hex[:16]}",
            request_digest=records.request_hash({"k": uuid.uuid4().hex}),
            correlation_id=uuid.uuid4(),
        )
    )


def fields_of(results, name) -> dict:
    return results.get(f"{name}_errors") or {}


def test_r_a1_two_starts_on_one_terminal(monkeypatch, observer, world):
    (_, uid1), (_, uid2) = person(world), person(world)
    c1, c2 = checkin(world, uid1), checkin(world, uid2)
    pause = Pause()
    original = locks.lock_terminal

    def wrapped(*a, **k):
        value = original(*a, **k)
        pause.stop()
        return value

    monkeypatch.setattr(locks, "lock_terminal", wrapped)
    results = _run(
        pause,
        start(world, world.volunteer, c1, world.t1),
        start(world, world.admin, c2, world.t1),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the terminal row lock",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409) and "terminal" in fields_of(results, "second")


def test_r_a2_one_participant_started_on_two_terminals(monkeypatch, observer, world):
    _, uid = person(world)
    cin = checkin(world, uid)
    pause = Pause()
    original = locks.lock_participant_limit

    def wrapped(*a, **k):
        original(*a, **k)
        pause.stop()

    monkeypatch.setattr(locks, "lock_participant_limit", wrapped)
    results = _run(
        pause,
        start(world, world.volunteer, cin, world.t1),
        start(world, world.admin, cin, world.t2),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the participant limit lock",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409) and "participant" in fields_of(results, "second")


def test_r_a3_two_starts_at_limit_minus_one_let_exactly_one_through(monkeypatch, observer, world):
    from apps.sidequest.models import Attempt

    pid, uid = person(world)
    cin = checkin(world, uid)
    done = committed(start(world, world.admin, cin, world.t1))  # attempt 1 of 2
    committed(
        lambda: lab.finish_attempt(
            operator_id=world.admin.pk, attempt_ref=done.attempt.ref, correlation_id=uuid.uuid4()
        )
    )
    pause = Pause()
    original = locks.lock_participant_limit

    def wrapped(*a, **k):
        original(*a, **k)
        pause.stop()

    monkeypatch.setattr(locks, "lock_participant_limit", wrapped)
    results = _run(
        pause,
        start(world, world.volunteer, cin, world.t1),
        start(world, world.admin, cin, world.t2),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the participant limit lock",
    )
    assert sorted(r[0] for r in (results["first"], results["second"])) == ["ok", "refused"]
    assert Attempt.objects.filter(participant_id=pid).count() == 2  # the limit of 2 holds


def test_r_a5_proctor_revoked_during_a_start(monkeypatch, observer, world):
    from apps.access.models import PermissionGrant

    _, uid = person(world)
    cin = checkin(world, uid, operator=world.volunteer)
    grant = PermissionGrant.objects.get(account_id=world.volunteer.pk, permission="PROCTOR")
    pause = Pause()
    monkeypatch.setattr(access_services, "after_locks", pause.stop)
    results = _run(
        pause,
        lambda: (
            access_services.revoke_permission(
                grant.pk,
                reason="End of shift",
                actor=Account.objects.get(pk=world.admin.pk),
                source_address=None,
            ).pk
        ),
        start(world, world.volunteer, cin, world.t1),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the holder's account row",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 403)  # never started after the revocation


def test_r_a6_terminal_set_out_of_service_during_a_start(monkeypatch, observer, world):
    _, uid = person(world)
    cin = checkin(world, uid)
    pause = Pause()
    original = locks.lock_terminal

    def wrapped(*a, **k):
        value = original(*a, **k)
        pause.stop()
        return value

    monkeypatch.setattr(locks, "lock_terminal", wrapped)
    results = _run(
        pause,
        lambda: (
            configuration.update_terminal(
                actor=world.admin,
                terminal_id=world.t1.pk,
                changes={"status": "OUT_OF_SERVICE"},
                version=world.t1.version,
                correlation_id=uuid.uuid4(),
            ).pk
        ),
        start(world, world.volunteer, cin, world.t1),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the terminal row lock",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409) and "terminal" in fields_of(results, "second")


def test_r_a7_session_closed_during_a_start(monkeypatch, observer, world):
    _, uid = person(world)
    cin = checkin(world, uid)
    pause = Pause()
    original = locks.lock_session

    def wrapped(*a, **k):
        value = original(*a, **k)
        if a[1] == locks.NO_KEY_UPDATE:
            pause.stop()
        return value

    monkeypatch.setattr(locks, "lock_session", wrapped)
    results = _run(
        pause,
        lambda: (
            configuration.close_session(
                actor=world.admin, ref=world.session.ref, correlation_id=uuid.uuid4()
            ).ref
        ),
        start(world, world.admin, cin, world.t1),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the session row lock",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409) and "session" in fields_of(results, "second")


def test_r_a8_registration_cancelled_during_a_start(monkeypatch, observer, world):
    """Direct SQL until 4.6d: the registration row `FOR SHARE` serialises the cancel against the start."""
    from apps.registrations.models import Registration

    pid, uid = person(world)
    cin = checkin(world, uid)
    pause = Pause()

    def cancel():
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM registrations_registration WHERE participant_id = %s FOR UPDATE", [pid]
                )
            pause.stop()
            Registration.objects.filter(participant_id=pid).update(state="CANCELLED")

    # Merge fix: the CONFIRMED -> CANCELLED edge is 4.6d1's; until it lands, the guard is lifted for this test only.
    guard = "ALTER TABLE registrations_registration {} TRIGGER registrations_registration_guard"

    def alter(word):
        def run():
            with connection.cursor() as cursor:  # on its own connection, committed at once
                cursor.execute(guard.format(word))

        return run

    committed(alter("DISABLE"))
    try:
        results = _run(
            pause,
            cancel,
            start(world, world.admin, cin, world.t1),
            second_waits=lambda: blocked_by(observer, pause.pid),
            what="the registration row lock",
        )
    finally:
        committed(alter("ENABLE"))
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)  # NOT_REGISTERED is answered 409 ELIGIBILITY_FAILED


def test_r_a9_two_overrides_approved_for_one_participant_and_day_both_apply(monkeypatch, observer, world):
    from apps.audit.models import AuditLog
    from apps.sidequest.models import AttemptOverride

    pid, uid = person(world)

    def requests():
        out = []
        for _ in range(2):
            out.append(
                configuration.request_override(
                    actor=world.sqm,
                    participant_key=("unique_user_id", uid),
                    activity_id=world.activity.pk,
                    day_number=1,
                    extra_attempts=1,
                    reason="A documented lab failure",
                    correlation_id=uuid.uuid4(),
                ).pk
            )
        return out

    one, two = committed(requests)
    pause = Pause()
    original = locks.lock_counter

    def wrapped(*a, **k):
        value = original(*a, **k)
        pause.stop()
        return value

    monkeypatch.setattr(locks, "lock_counter", wrapped)

    def approve(pk):
        return lambda: (
            configuration.decide_override(
                actor=world.admin,
                override_id=pk,
                approve=True,
                reason="Verified",
                correlation_id=uuid.uuid4(),
            ).pk
        )

    results = _run(
        pause,
        approve(one),
        approve(two),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the counter lock",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert AttemptOverride.objects.filter(participant_id=pid, state=ProposalState.APPROVED).count() == 2
    assert (
        AuditLog.objects.filter(
            action="sidequest.override_decided", target_id__in=[str(one), str(two)]
        ).count()
        == 2
    )


def test_r_a10_participant_suspended_during_a_start(monkeypatch, observer, world):
    pid, uid = person(world)
    cin = checkin(world, uid)
    pause = Pause()

    def suspend():
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute("SELECT id FROM accounts_account WHERE id = %s FOR UPDATE", [pid])
            pause.stop()
            Account.objects.filter(pk=pid).update(state=AccountState.SUSPENDED)

    results = _run(
        pause,
        suspend,
        start(world, world.admin, cin, world.t1),
        second_waits=lambda: blocked_by(observer, pause.pid),
        what="the participant's account row (locked with the operator at G1)",
    )
    assert results["first"][0] == "ok"
    assert results["second"][:2] == ("refused", 409)  # ACCOUNT_NOT_ACTIVE; no deadlock


def test_l1_two_check_ins_of_one_participant_both_succeed_with_one_row(monkeypatch, observer, world):
    """The participant limit lock (FOR UPDATE) serialises the check-ins: no unique-key 500."""
    from apps.sidequest.models import LabCheckIn

    pid, uid = person(world)
    pause = Pause()
    original = locks.lock_participant_limit

    def wrapped(*a, **k):
        original(*a, **k)
        pause.stop()

    monkeypatch.setattr(locks, "lock_participant_limit", wrapped)

    def check():
        return lab.check_in(
            operator_id=world.admin.pk,
            session_ref=world.session.ref,
            key_type="unique_user_id",
            key_value=uid,
            correlation_id=uuid.uuid4(),
        ).created

    results = _run(
        pause, check, check, second_waits=lambda: blocked_by(observer, pause.pid), what="the limit lock"
    )
    assert (results["first"][1], results["second"][1]) == (True, False)
    assert LabCheckIn.objects.filter(participant_id=pid).count() == 1
