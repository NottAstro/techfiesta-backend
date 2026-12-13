# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Team confirmation under concurrency (4.6c1 CP-3 plan 13.1: T3, T6, T7, T10, T11; T9 waits for the Admin team-size
guard, which is not built). Real worker connections that commit; new participants and events per race; builders
are the committed ones of `test_team_races`. Run as its own session: `pytest tests_committed`.

MUTATIONS (expected, not yet run): T3 the event FOR SHARE removed from acceptance: an acceptance commits after
the lock moved. T6 the R-g check removed: LedgerMisuse (a participant not in the session) as a 500. T7
`acquire(CONFIRM)` without the accepted members: the same, inside Tx-P as a 503. T10 `lock_accounts` in argument
order: a 40P01 (counted with retries off)."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction
from django.db.backends.signals import connection_created
from django.utils import timezone

from apps.accounts.models import Account
from apps.events import locks as event_locks
from apps.events.models import RegisterableEvent
from apps.payments import clock, initiation, registry, webhook
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.registrations import invitations, locks, reevaluation
from apps.registrations import verify as registration_verify
from tests.registrations import payable_world as pw
from tests_committed.race import committed, pause_race
from tests_committed.test_registration_races import run_pair, scalar
from tests_committed.test_team_races import (  # noqa: F401  (the autouse fixtures are re-used)
    _BASELINE,
    _baseline,
    _team_on,
    person,
    respond,
    sap_of,
    slot_ref,
    team_checkout,
    team_event,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-REG-7", "FR-REG-16", "FR-TEAM-27", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _world():
    pw.LOG.clear()
    pw.remove_probes()
    sim.reset()

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    handler = pw.LoggingPayable()
    with registry.override({handler.target_type: handler}):
        yield
    connection_created.disconnect(apply)
    pw.remove_probes()
    sim.reset()


def clean() -> None:
    found = set(committed(registration_verify.problems)) - _BASELINE
    assert found == set(), found


def team_order(members: int, *, accepted: int, reward: int = 30, **event_kw):
    """(event pk, leader, [members], order ref): a team checkout with `accepted` of the members accepted."""
    pk, slug = team_event(base_coin_reward=reward, **{"max_team_size": 8, **event_kw})
    leader = person()
    invitees = [person() for _ in range(members)]
    outcome = committed(team_checkout(leader, slug, [sap_of(m) for m in invitees]))
    assert outcome[0] == "created"
    for m in invitees[:accepted]:
        assert committed(respond(invitations.accept, m, slot_ref(leader, account=m)))[0] == "ok"
    return pk, leader, invitees, outcome[1]


def pay(leader: int, order_ref: str) -> Payment:
    def start():
        result = initiation.initiate(
            payer=Account.objects.get(pk=leader),
            target_type="REGISTRATION_ORDER",
            target_ref=order_ref,
            key=f"key-{uuid.uuid4().hex[:16]}",
            correlation_id=uuid.uuid4(),
        )
        return result.payment.pk

    return Payment.objects.get(pk=committed(start))


def capture(payment: Payment):
    body = sim.event_body(
        event="payment.captured",
        order_id=payment.gateway_order_id,
        payment_id=f"pay_{uuid.uuid4().hex[:14]}",
        receipt=payment.ref,
        amount=payment.amount_paise,
        event_id=f"evt_{uuid.uuid4().hex[:12]}",
    )
    return lambda: (
        webhook.receive(
            body=body,
            headers=sim.signed_headers(body, timestamp=int(clock.now().timestamp())),
            address="203.0.113.7",
        ).status
    )


def rewards(observer, order_ref: str) -> list:
    return observer.execute(
        "SELECT e.participant_id, e.amount FROM ledger_ledgerentry e JOIN registrations_registration g ON g.ref = e.source_id "
        "JOIN registrations_registrationorder o ON o.id = g.order_id WHERE o.ref = %s AND e.type = 'REGISTRATION_REWARD' ORDER BY 1",
        [order_ref],
    ).fetchall()


def states(observer, order_ref: str) -> set[str]:
    return {
        r[0]
        for r in observer.execute(
            "SELECT g.state FROM registrations_registration g JOIN registrations_registrationorder o ON o.id = g.order_id WHERE o.ref = %s",
            [order_ref],
        ).fetchall()
    }


def test_t6_the_last_two_acceptances_at_once_confirm_the_team_once_with_every_share(observer):
    _, leader, invitees, order_ref = team_order(2, accepted=0, reward=30)
    assert committed(capture(pay(leader, order_ref))) == 200
    assert states(observer, order_ref) == {"PENDING_TEAM_CONFIRMATION"}
    a, b = invitees
    out = run_pair(
        respond(invitations.accept, a, slot_ref(leader, account=a)),
        respond(invitations.accept, b, slot_ref(leader, account=b)),
    )
    assert all(v[0] == "ok" and v[1][0] == "ok" for v in out.values()), out
    assert states(observer, order_ref) == {"CONFIRMED"}
    assert [r[1] for r in rewards(observer, order_ref)] == [10, 10, 10]  # n shares, each once
    clean()


def test_t7_a_capture_against_the_last_acceptance_confirms_once_with_coins_once_per_member(observer):
    _, leader, invitees, order_ref = team_order(2, accepted=1, reward=30)
    payment = pay(leader, order_ref)
    last = invitees[1]
    out = run_pair(capture(payment), respond(invitations.accept, last, slot_ref(leader, account=last)))
    assert out["first"] == ("ok", 200), out
    assert out["second"][0] == "ok", out
    result = out["second"][1]
    if result[0] == "refused":
        pytest.fail(f"the acceptance was refused: {result}")
    # A capture whose plain read missed the acceptance holds the team with LOCK_SET_STALE (R-g: never an
    # exception on the webhook path); the job finishes it. Either way: one confirmation, coins once each.
    committed(reevaluation.run)
    assert states(observer, order_ref) == {"CONFIRMED"}
    assert [r[1] for r in rewards(observer, order_ref)] == [10, 10, 10]
    clean()


def test_t10_two_leaders_accepting_into_each_others_teams_complete_without_a_deadlock():
    _, slug_a = team_event()
    _, slug_b = team_event()
    la, lb = person(), person()
    assert committed(team_checkout(la, slug_a, [sap_of(lb)]))[0] == "created"
    assert committed(team_checkout(lb, slug_b, [sap_of(la)]))[0] == "created"
    out = run_pair(
        respond(invitations.accept, la, slot_ref(lb, account=la)),
        respond(invitations.accept, lb, slot_ref(la, account=lb)),
    )
    assert [v[1][0] for v in out.values()] == ["ok", "ok"], out
    clean()


def test_t3_an_acceptance_against_the_roster_lock_moving_to_now_is_one_serial_outcome(monkeypatch, observer):
    pk, leader, invitees, order_ref = team_order(1, accepted=0)
    member = invitees[0]
    ref = slot_ref(leader, account=member)

    def move_lock():
        with transaction.atomic():
            event_locks.lock_event(pk)
            RegisterableEvent.objects.filter(pk=pk).update(roster_lock_at=timezone.now())
        return "moved"

    results = pause_race(
        monkeypatch,
        observer,
        respond(invitations.accept, member, ref),
        move_lock,
        owner=locks,
        name="after_events_locked",
    )
    assert results["first"][1][0] == "ok"  # it held the event FOR SHARE first: accepted before the lock moved
    assert (
        scalar(observer, "SELECT state FROM registrations_teammembership WHERE ref = %s", [ref]) == "ACCEPTED"
    )
    assert (
        committed(respond(invitations.decline, member, ref))[0] == "refused"
    )  # and after it, everything is closed
    clean()


def test_t11_the_job_against_a_second_suspension_never_pays_a_non_active_recipient(observer):
    _, leader, invitees, order_ref = team_order(2, accepted=2, reward=30)
    member = invitees[0]
    committed(lambda: Account.objects.filter(pk=member).update(state="SUSPENDED"))
    assert committed(capture(pay(leader, order_ref))) == 200
    assert states(observer, order_ref) == {"PENDING_TEAM_CONFIRMATION"}
    committed(lambda: Account.objects.filter(pk=member).update(state="ACTIVE"))

    def suspend():
        with transaction.atomic():
            Account.objects.select_for_update().get(pk=member)
            Account.objects.filter(pk=member).update(state="SUSPENDED")
        return "suspended"

    out = run_pair(lambda: reevaluation.run(), suspend)
    assert all(v[0] == "ok" for v in out.values()), out
    paid = rewards(observer, order_ref)
    if states(observer, order_ref) == {"CONFIRMED"}:
        assert len(paid) == 3  # the job ran first: everyone was ACTIVE then
    else:
        assert paid == [] and states(observer, order_ref) == {"PENDING_TEAM_CONFIRMATION"}
    clean()


def test_t9_an_invite_against_the_admin_lowering_the_maximum_has_one_serial_outcome(observer):
    from apps.accounts.models import Role
    from apps.core.errors import ApiError
    from apps.events import service as events_service
    from apps.registrations import roster
    from tests_committed.race import new_staff

    pk, slug = team_event(base_coin_reward=0)
    committed(lambda: RegisterableEvent.objects.filter(pk=pk).update(max_team_size=3))
    leader, member = person(), person()
    assert committed(team_checkout(leader, slug, [sap_of(member)]))[0] == "created"
    from tests_committed.test_team_races import team_ref

    tref = team_ref(leader)
    admin = new_staff(Role.ADMIN, security_state="NONE")
    version = scalar(observer, "SELECT version FROM events_registerableevent WHERE id = %s", [pk])
    third = sap_of(person())

    def invite():
        try:
            return (
                "ok",
                roster.invite(
                    leader_id=leader, team_ref=tref, raw_key=third, correlation_id=uuid.uuid4()
                ).slot.state,
            )
        except ApiError as refused:
            return ("refused", str(refused.code))

    def lower():
        try:
            events_service.update_event(
                pk,
                {"max_team_size": 2},
                version=version,
                actor=Account.objects.get(pk=admin),
                correlation_id=uuid.uuid4(),
            )
            return ("ok", "lowered")
        except ApiError as refused:
            return ("refused", str(refused.code), refused.errors)

    out = run_pair(invite, lower)
    invited, lowered = out["first"][1], out["second"][1]
    assert (invited[0], lowered[0]) in (("ok", "refused"), ("refused", "ok")), out  # one wins, never both
    live = scalar(
        observer,
        "SELECT count(*) FROM registrations_teammembership WHERE team_id IN (SELECT id FROM registrations_team WHERE event_id = %s) AND state IN ('INVITED', 'ACCEPTED')",
        [pk],
    )
    maximum = scalar(observer, "SELECT max_team_size FROM events_registerableevent WHERE id = %s", [pk])
    assert live <= maximum
    clean()


def test_t16_a_removal_against_a_newcomers_acceptance_never_pushes_net_issuance_above_the_reward(
    monkeypatch, observer
):
    """ED-C26: a confirmed team (R = 90, 30 each), one member removed with a real reversal while a newcomer
    accepts: either order, the newcomer shares only what is unissued and the team's net issuance stays <= 90."""
    import uuid

    from apps.registrations import reversals, roster
    from tests_committed.test_team_races import team_ref

    _, leader, invitees, order_ref = team_order(2, accepted=2, reward=90)
    assert committed(capture(pay(leader, order_ref))) == 200
    assert states(observer, order_ref) == {"CONFIRMED"}

    def reverse(*, session, entry, reason, request_key, correlation_id):
        return session.reverse(entry_id=entry.pk, correlation_id=correlation_id, reason=reason)

    monkeypatch.setattr(reversals, "available", lambda: True)
    monkeypatch.setattr(reversals, "reverse_reward", reverse)
    newcomer = person()
    tref = team_ref(leader)
    invited = committed(
        lambda: (
            roster.invite(
                leader_id=leader, team_ref=tref, raw_key=sap_of(newcomer), correlation_id=uuid.uuid4()
            ).slot.ref
        )
    )
    victim = slot_ref(leader, account=invitees[0])

    def remove():
        return roster.remove(
            leader_id=leader, team_ref=tref, member_ref=victim, correlation_id=uuid.uuid4()
        ).slot.state

    out = run_pair(respond(invitations.accept, newcomer, invited), remove)
    assert all(v[0] == "ok" for v in out.values()), out

    def net() -> int:
        issued = observer.execute(
            "SELECT COALESCE(sum(e.amount), 0), COALESCE(sum((SELECT COALESCE(sum(r.amount), 0) FROM ledger_ledgerentry r "
            "WHERE r.reverses_id = e.id)), 0) FROM ledger_ledgerentry e JOIN registrations_registration g ON g.ref = e.source_id "
            "JOIN registrations_registrationorder o ON o.id = g.order_id WHERE o.ref = %s AND e.type = 'REGISTRATION_REWARD'",
            [order_ref],
        ).fetchone()
        return issued[0] - issued[1]

    assert net() <= 90
    committed(reevaluation.run)
    assert net() <= 90
    clean()
