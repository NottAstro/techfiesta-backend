# ruff: noqa: E501  (long lines in test data and SQL text)
"""Team confirmation (4.6c1 CP-3; TM-12 to TM-14; ED-C19 (c); ED-37; AT-REG-03c/03d, 04, 05, 06, 15;
FR-REG-6c, 6d, 7, 8, 16, 17, FR-TEAM-1, 27). Payments are real signed fake-adapter deliveries."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account
from apps.ledger.models import LedgerEntry
from apps.payments.models import Payment
from apps.registrations import readiness, reevaluation, reversals, verify
from apps.registrations.models import Registration, RegistrationOrder, TeamMembership
from tests.payments.helpers import capture_event, deliver, new_key, post, webhook
from tests.registrations.helpers import audit_rows, client_for, send
from tests.registrations.team_world import new_sap, person, submit_team, team_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def build(
    members: int = 3,
    *,
    reward: int = 50,
    min_size: int = 2,
    max_size: int = 6,
    accept: bool = True,
    year: str = "",
    **event_kw,
):
    """A team checkout (unpaid) with `members` invitees, optionally all accepted."""
    leader = person(year=year)
    invitees = [person(year=year) for _ in range(members)]
    event = team_event(base_coin_reward=reward, min_size=min_size, max_size=max_size, **event_kw)
    client = client_for(leader)
    response = submit_team(client, event, [m.sap_id for m in invitees])
    assert response.status_code == 201, response.content
    order = response.json()["order"]
    team_ref = order["line_items"][0]["team_id"]
    if accept:
        for m in invitees:
            r = send(client_for(m), "POST", f"/api/invitations/{slot_of_ref(team_ref, m).ref}/accept", {})
            assert r.status_code == 200, r.content
    return leader, invitees, event, client, order["order_id"], team_ref


def slot_of_ref(team_ref, account):
    return TeamMembership.objects.get(team__ref=team_ref, account=account)


def pay(client, order_ref):
    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order_ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert started.status_code == 201, started.content
    payment = Payment.objects.get(ref=started.json()["payment"]["id"])
    assert deliver(payment).status_code == 200
    return payment


def rows_of_order(order_ref):
    return list(Registration.objects.filter(order__ref=order_ref).order_by("id"))


@pytest.mark.srs("AT-REG-06", "FR-REG-16", "FR-REG-17", "FR-REG-7", "AT-REG-03c", "AT-REG-03d", "FR-TEAM-27")
def test_a_ready_team_confirms_at_payment_with_capped_equal_shares_and_one_qr_each():
    leader, invitees, event, client, order_ref, team_ref = build(
        3, reward=50
    )  # 4 rows: 50 / 4 -> 13, 13, 12, 12
    pay(client, order_ref)
    rows = rows_of_order(order_ref)
    assert len(rows) == 4 and {r.state for r in rows} == {"CONFIRMED"}
    assert [r.base_coins_awarded for r in rows] == [13, 13, 12, 12]  # ED-C26: floor + remainder, leader first
    assert len({r.qr_token for r in rows}) == 4 and all(len(r.qr_token) == 26 for r in rows)
    entries = list(
        LedgerEntry.objects.filter(type="REGISTRATION_REWARD", source_id__in=[r.ref for r in rows])
    )
    by_source = {e.source_id: e.amount for e in entries}
    assert len(entries) == 4 and [by_source[r.ref] for r in rows] == [13, 13, 12, 12]
    assert len({e.correlation_id for e in entries}) == 1  # one correlation id (FR-REG-17)
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved) == (1, 0)  # one place for the team
    assert audit_rows("registration.team_confirmed").get().metadata["issued"] == 50
    assert verify.problems() == []


def test_a_reward_of_ten_over_three_rows_is_four_three_three_and_a_reward_of_zero_posts_nothing():
    leader, invitees, event, client, order_ref, _ = build(2, reward=10)
    pay(client, order_ref)
    assert [r.base_coins_awarded for r in rows_of_order(order_ref)] == [
        4,
        3,
        3,
    ]  # ED-C26: 10 over 3, not 4 x 3
    leader2, _, event2, client2, order2, _ = build(2, reward=0)
    pay(client2, order2)
    assert {r.base_coins_awarded for r in rows_of_order(order2)} == {0}
    assert not LedgerEntry.objects.filter(
        type="REGISTRATION_REWARD", source_id__in=[r.ref for r in rows_of_order(order2)]
    ).exists()


def fake_reverse(calls):
    """The adapter faked to post a REAL reversal through the session (what 4.6d1's `reverse_linked` will do)."""

    def reverse(*, session, entry, reason, request_key, correlation_id):
        calls.append(entry.source_id)
        return session.reverse(entry_id=entry.pk, correlation_id=correlation_id, reason=reason)

    return reverse


@pytest.mark.srs("AT-REG-04", "AT-REG-05", "FR-REG-8", "FR-REG-18", "AT-TEAM-10")
def test_paid_with_an_invitation_outstanding_waits_then_the_last_acceptance_confirms_and_a_decline_does_not():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=50, accept=False)
    pay(client, order_ref)
    rows = rows_of_order(order_ref)
    assert [r.state for r in rows] == ["PENDING_TEAM_CONFIRMATION"] and rows[
        0
    ].held_reason == "OUTSTANDING_INVITATIONS"
    assert rows[0].qr_token is None and rows[0].base_coins_awarded is None
    assert not LedgerEntry.objects.filter(type="REGISTRATION_REWARD").exists()
    first, second = invitees
    r = send(client_for(first), "POST", f"/api/invitations/{slot_of_ref(team_ref, first).ref}/accept", {})
    assert r.status_code == 200 and r.json()["registration"]["state"] == "PENDING_TEAM_CONFIRMATION"
    assert r.json()["registration"]["pending_reason"] == "OUTSTANDING_INVITATIONS"
    assert Registration.objects.get(participant=first).held_at is not None  # L-1: stamped on paid accept
    # a decline holds no ledger session, so it never confirms by itself; but the team is now ready, so its rows
    # are stamped LOCK_SET_STALE (no stale OUTSTANDING_INVITATIONS) and the job confirms them (review M-2)
    send(client_for(second), "POST", f"/api/invitations/{slot_of_ref(team_ref, second).ref}/decline", {})
    waiting = rows_of_order(order_ref)
    assert {r.state for r in waiting} == {"PENDING_TEAM_CONFIRMATION"}
    assert {r.held_reason for r in waiting} == {"LOCK_SET_STALE"}
    assert reevaluation.run()["confirmed"] == 1
    rows = rows_of_order(order_ref)
    assert {x.state for x in rows} == {"CONFIRMED"} and {x.base_coins_awarded for x in rows} == {25}
    # ... and a newcomer joins the confirmed team: confirmed at once, sharing only what is still unissued
    third = person()
    assert send(client, "POST", f"/api/teams/{team_ref}/members", {"key": third.sap_id}).status_code == 201
    r = send(client_for(third), "POST", f"/api/invitations/{slot_of_ref(team_ref, third).ref}/accept", {})
    assert r.status_code == 200 and r.json()["registration"]["state"] == "CONFIRMED"
    rows = rows_of_order(order_ref)
    assert {x.state for x in rows} == {"CONFIRMED"}
    assert [x.base_coins_awarded for x in rows] == [
        25,
        25,
        0,
    ]  # ED-C26: the pool of 50 is spent, the newcomer gets 0
    assert LedgerEntry.objects.filter(type="REGISTRATION_REWARD").count() == 2
    assert verify.problems() == []


@pytest.mark.srs("FR-TEAM-27", "FR-REG-7", scope="infrastructure")
def test_withdrawing_the_last_outstanding_invitation_of_a_paid_team_lets_the_job_confirm_it():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, accept=False)
    pay(client, order_ref)
    first, second = invitees
    send(client_for(first), "POST", f"/api/invitations/{slot_of_ref(team_ref, first).ref}/accept", {})
    r = send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot_of_ref(team_ref, second).ref}")
    assert r.status_code == 200
    assert {x.held_reason for x in rows_of_order(order_ref) if x.state != "VOID"} == {"LOCK_SET_STALE"}
    assert reevaluation.run()["confirmed"] == 1
    rows = [x for x in rows_of_order(order_ref) if x.state != "VOID"]
    assert {x.state for x in rows} == {"CONFIRMED"} and {x.base_coins_awarded for x in rows} == {15}


@pytest.mark.srs("FR-TEAM-1", "FR-REG-7", "TM-18", scope="infrastructure")
def test_a_suspended_member_holds_the_team_and_the_job_confirms_it_after_reinstatement():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30)
    Account.objects.filter(pk=invitees[0].pk).update(state="SUSPENDED")
    pay(client, order_ref)
    rows = rows_of_order(order_ref)
    assert {r.state for r in rows} == {"PENDING_TEAM_CONFIRMATION"} and {r.held_reason for r in rows} == {
        "ACCOUNT_NOT_ACTIVE"
    }
    assert not LedgerEntry.objects.filter(type="REGISTRATION_REWARD").exists()
    assert reevaluation.run()["confirmed"] == 0  # still suspended: nothing to do
    Account.objects.filter(pk=invitees[0].pk).update(state="ACTIVE")
    result = reevaluation.run()
    assert result["confirmed"] == 1 and result["errors"] == 0
    rows = rows_of_order(order_ref)
    assert {r.state for r in rows} == {"CONFIRMED"} and {r.base_coins_awarded for r in rows} == {10}
    assert reevaluation.run()["confirmed"] == 0  # idempotent
    assert verify.problems() == []


def test_an_ineligible_member_after_acceptance_holds_the_team_as_ineligible():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=20, eligible_years=["3"], year="3")
    invitees[0].year_of_study = "1"  # a profile change after acceptance
    invitees[0].save()
    pay(client, order_ref)
    assert {r.held_reason for r in rows_of_order(order_ref)} == {"INELIGIBLE"}


@pytest.mark.srs("ED-C19", scope="infrastructure")
def test_a_confirmed_team_below_its_minimum_returns_to_pending_and_reconfirms_with_the_same_coins():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=0, min_size=3)
    pay(client, order_ref)
    assert {r.state for r in rows_of_order(order_ref)} == {"CONFIRMED"}
    tokens = {r.participant_id: r.qr_token for r in rows_of_order(order_ref)}
    slot = slot_of_ref(team_ref, invitees[0])
    r = send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot.ref}")
    assert r.status_code == 200, r.content
    rows = {r.participant_id: r for r in rows_of_order(order_ref)}
    assert rows[invitees[0].pk].state == "VOID" and rows[invitees[0].pk].void_reason == "MEMBER_REMOVED"
    kept = [rows[leader.pk], rows[invitees[1].pk]]
    assert {x.state for x in kept} == {"PENDING_TEAM_CONFIRMATION"} and {x.held_reason for x in kept} == {
        "TEAM_SIZE"
    }
    assert {x.qr_token for x in kept} == {
        tokens[leader.pk],
        tokens[invitees[1].pk],
    }  # ED-37: nothing taken back
    assert all(x.confirmed_at is not None for x in kept)
    assert all(x.held_at is not None for x in kept)
    # the replacement joins: back at the minimum, the team confirms again (same tokens, no second reward)
    new = person()
    assert send(client, "POST", f"/api/teams/{team_ref}/members", {"key": new.sap_id}).status_code == 201
    r = send(client_for(new), "POST", f"/api/invitations/{slot_of_ref(team_ref, new).ref}/accept", {})
    assert r.status_code == 200 and r.json()["registration"]["state"] == "CONFIRMED"
    live = [x for x in rows_of_order(order_ref) if x.state != "VOID"]
    assert {x.state for x in live} == {"CONFIRMED"} and len(live) == 3
    assert all(x.held_at is None for x in live)  # M-2: cleared on re-confirmation
    assert verify.problems() == []


@pytest.mark.srs("ED-C19", scope="infrastructure")
def test_removing_a_member_who_holds_coins_waits_for_the_reversal_and_posts_it_when_the_adapter_exists(
    monkeypatch,
):
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=3)
    pay(client, order_ref)
    victim = invitees[0]
    slot = slot_of_ref(team_ref, victim)
    refused = send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot.ref}")
    assert refused.status_code == 409 and "Base Coins" in refused.json()["errors"]["team"]
    assert Registration.objects.get(participant=victim).state == "CONFIRMED"  # nothing changed
    calls = []
    monkeypatch.setattr(reversals, "available", lambda: True)
    monkeypatch.setattr(reversals, "reverse_reward", lambda **kw: calls.append(kw["entry"].source_id))
    done = send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot.ref}")
    assert done.status_code == 200, done.content
    assert calls == [
        Registration.objects.get(participant=victim).ref
    ]  # only the removed member's entry (ED-37)
    others = Registration.objects.filter(order__ref=order_ref).exclude(participant=victim)
    assert {r.state for r in others} == {"PENDING_TEAM_CONFIRMATION"} and {
        r.base_coins_awarded for r in others
    } == {10}


def test_a_failed_payment_ends_the_team_and_voids_the_member_rows_with_the_member_as_participant():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30)
    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order_ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    payment = Payment.objects.get(ref=started.json()["payment"]["id"])
    assert webhook(capture_event(payment, event="order.failed")).status_code == 200
    assert RegistrationOrder.objects.get(ref=order_ref).state == "FAILED"
    assert set(TeamMembership.objects.filter(team__ref=team_ref).values_list("state", "expire_reason")) == {
        ("EXPIRED", "ORDER_FAILED")
    }
    voided = audit_rows("registration.voided")
    assert {a.participant_id for a in voided} == {leader.pk, *[m.pk for m in invitees]}
    assert audit_rows("registration.team_ended").count() == 1


def test_readiness_precedence_is_pinned():
    assert [reason for reason in readiness.PRECEDENCE] == [
        "ROSTER_LOCKED",
        "EVENT_CLOSED",
        "OUTSTANDING_INVITATIONS",
        "TEAM_SIZE",
        "ACCOUNT_NOT_ACTIVE",
        "INELIGIBLE",
        "LOCK_SET_STALE",
    ]
    assert new_sap()


@pytest.mark.srs("ED-C19", scope="infrastructure")
def test_a_demoted_member_who_keeps_coins_is_removed_only_with_a_reversal_and_never_silently(monkeypatch):
    """Review HIGH-1: a PENDING_TEAM_CONFIRMATION row that kept its reward (ED-37) is voided only with its
    reward reversed; coins with no entry to reverse refuse (fail closed); re-inviting cannot mint a share."""
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=3)
    pay(client, order_ref)
    calls: list[str] = []
    monkeypatch.setattr(reversals, "available", lambda: True)
    monkeypatch.setattr(reversals, "reverse_reward", fake_reverse(calls))
    first, second = invitees
    assert (
        send(
            client, "DELETE", f"/api/teams/{team_ref}/members/{slot_of_ref(team_ref, first).ref}"
        ).status_code
        == 200
    )
    demoted = Registration.objects.get(participant=second)
    assert demoted.state == "PENDING_TEAM_CONFIRMATION" and demoted.base_coins_awarded == 10
    # removing the demoted member needs the reversal: refused while the adapter is unavailable ...
    monkeypatch.setattr(reversals, "available", lambda: False)
    slot = slot_of_ref(team_ref, second)
    refused = send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot.ref}")
    assert refused.status_code == 409 and "Base Coins" in refused.json()["errors"]["team"]
    assert Registration.objects.get(participant=second).state == "PENDING_TEAM_CONFIRMATION"
    # ... and refused when the coins have no entry to reverse (never a silent skip)
    real_entry = reversals.reward_entry
    monkeypatch.setattr(reversals, "available", lambda: True)
    monkeypatch.setattr(reversals, "reward_entry", lambda ref: None)
    assert send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot.ref}").status_code == 409
    monkeypatch.setattr(reversals, "reward_entry", real_entry)
    monkeypatch.setattr(reversals, "reverse_reward", fake_reverse(calls))
    done = send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot.ref}")
    assert done.status_code == 200, done.content
    row = Registration.objects.get(participant=second)
    assert (row.state, row.void_reason) == ("VOID", "MEMBER_REMOVED")
    assert calls[-1] == row.ref and len(calls) == 2  # the first member's reversal, then this one
    # re-inviting both removed people cannot mint a second share for anyone: the live rows are paid once each
    # and, with the two reversals, the coins outstanding equal the live rows' coins
    for person_ in (first, second):
        assert (
            send(client, "POST", f"/api/teams/{team_ref}/members", {"key": person_.sap_id}).status_code == 201
        )
        accepted = send(
            client_for(person_),
            "POST",
            f"/api/invitations/{TeamMembership.objects.get(team__ref=team_ref, account=person_, state='INVITED').ref}/accept",
            {},
        )
        assert accepted.status_code == 200, accepted.content
    live = [r for r in rows_of_order(order_ref) if r.state != "VOID"]
    assert {r.state for r in live} == {"CONFIRMED"} and len(live) == 3
    from apps.registrations.confirmation import team_net_issued

    net: dict[int, int] = {}
    for entry in LedgerEntry.objects.filter(type="REGISTRATION_REWARD"):
        back = sum(LedgerEntry.objects.filter(reverses_id=entry.pk).values_list("amount", flat=True))
        net[entry.participant_id] = net.get(entry.participant_id, 0) + entry.amount - back
    # the removed people were re-invited and re-accepted: each holds one share now, never two
    assert all(amount == 10 for amount in net.values()) and sum(net.values()) == 30
    assert team_net_issued(live[0].team) == 30 == sum(r.base_coins_awarded for r in live)
    assert verify.problems() == []


@pytest.mark.srs("FR-ANL-16a", scope="infrastructure")
def test_verify_finds_a_removed_member_whose_coins_were_never_reversed():
    from tests.registrations.helpers import planted

    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=3)
    pay(client, order_ref)
    victim = Registration.objects.get(participant=invitees[0])
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'VOID', voided_at = statement_timestamp(), "
                "void_reason = 'MEMBER_REMOVED', held_reason = NULL WHERE id = %s",
                [victim.pk],
            )
        ]
    )
    assert any("holding Base Coins has not exactly one reversal" in p for p in verify.problems())


def test_the_job_finds_a_late_member_whose_team_leader_is_already_confirmed():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=0, min_size=2, max_size=6)
    pay(client, order_ref)
    assert {r.state for r in rows_of_order(order_ref)} == {"CONFIRMED"}
    Account.objects.filter(pk=invitees[0].pk).update(state="SUSPENDED")
    newcomer = person()
    assert send(client, "POST", f"/api/teams/{team_ref}/members", {"key": newcomer.sap_id}).status_code == 201
    r = send(
        client_for(newcomer), "POST", f"/api/invitations/{slot_of_ref(team_ref, newcomer).ref}/accept", {}
    )
    assert r.status_code == 200 and r.json()["registration"]["state"] == "PENDING_TEAM_CONFIRMATION"
    assert Registration.objects.get(participant=leader).state == "CONFIRMED"  # nothing but the size demotes
    Account.objects.filter(pk=invitees[0].pk).update(state="ACTIVE")
    assert reevaluation.run()["confirmed"] == 1  # the newcomer's row, not the leader's, is the candidate
    assert Registration.objects.get(participant=newcomer).state == "CONFIRMED"


def test_removing_an_invitation_never_takes_a_confirmed_team_back_and_a_raised_minimum_does_not_either():
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=0, min_size=2, max_size=6)
    pay(client, order_ref)
    extra = person()
    assert send(client, "POST", f"/api/teams/{team_ref}/members", {"key": extra.sap_id}).status_code == 201
    from apps.events.models import RegisterableEvent

    RegisterableEvent.objects.filter(pk=event.pk).update(min_team_size=4)  # raised above the team's size
    done = send(client, "DELETE", f"/api/teams/{team_ref}/members/{slot_of_ref(team_ref, extra).ref}")
    assert done.status_code == 200
    assert {r.state for r in rows_of_order(order_ref)} == {"CONFIRMED"}  # decision L2


def test_a_solo_row_held_for_an_ended_event_leaves_the_candidates_and_is_never_confirmed():
    from tests.registrations.helpers import checkout, make_event, make_participant, planted

    payer = make_participant()
    event = make_event(fee=10000, base_coin_reward=20)
    client = client_for(payer)
    created = checkout(client, [event], 10000)
    order_ref = created.json()["order"]["order_id"]
    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order_ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    payment = Payment.objects.get(ref=started.json()["payment"]["id"])
    Account.objects.filter(pk=payer.pk).update(state="SUSPENDED")  # held at capture: ACCOUNT_NOT_ACTIVE
    assert deliver(payment).status_code == 200
    row = Registration.objects.get(participant=payer)
    assert row.state == "PENDING_TEAM_CONFIRMATION" and row.held_reason == "ACCOUNT_NOT_ACTIVE"
    planted([("UPDATE events_registerableevent SET state = 'RESULTS_PENDING' WHERE id = %s", [event.pk])])
    Account.objects.filter(pk=payer.pk).update(state="ACTIVE")
    assert reevaluation.run()["confirmed"] == 0
    row.refresh_from_db()
    assert (row.state, row.held_reason) == ("PENDING_TEAM_CONFIRMATION", "EVENT_CLOSED")
    assert reevaluation.candidates() == []
    assert not LedgerEntry.objects.filter(type="REGISTRATION_REWARD", source_id=row.ref).exists()


def test_readiness_answers_the_roster_lock_before_a_closed_event():
    from datetime import timedelta

    from django.utils import timezone

    leader, invitees, event, client, order_ref, team_ref = build(1, reward=0)
    team = Registration.objects.get(participant=leader).team
    order = RegistrationOrder.objects.get(ref=order_ref)
    now = timezone.now()
    event.roster_lock_at = now - timedelta(seconds=1)
    event.archived_at = now
    assert (
        readiness.evaluate(team=team, event=event, order=order, instant=now, session_accounts=None).value
        == "ROSTER_LOCKED"
    )
    event.roster_lock_at = now + timedelta(days=1)
    assert (
        readiness.evaluate(team=team, event=event, order=order, instant=now, session_accounts=None).value
        == "EVENT_CLOSED"
    )


def test_reevaluation_skips_a_team_with_a_suspended_checked_in_member_until_reinstatement():
    """L-2: `CANDIDATES` includes `CHECKED_IN` members in its inactive-account subquery."""
    from datetime import timedelta

    from django.utils import timezone

    from apps.accounts.models import Role
    from apps.events.models import RegisterableEvent
    from tests.attendance.helpers import Desk
    from tests.festival.fest_helpers import make_account

    leader, invitees, event, client, order_ref, team_ref = build(1, reward=0, min_size=2, max_size=6)
    pay(client, order_ref)
    member = invitees[0]
    member_row = Registration.objects.get(participant=member)
    now = timezone.now()
    RegisterableEvent.objects.filter(pk=event.pk).update(
        state="LIVE", roster_lock_at=now - timedelta(minutes=5)
    )
    event.refresh_from_db()
    admin = make_account(Role.ADMIN)
    assert Desk(admin, event).scan(member_row).json()["outcome"] == "CHECKED_IN"
    member_row.refresh_from_db()
    assert member_row.state == "CHECKED_IN"
    RegisterableEvent.objects.filter(pk=event.pk).update(state="REGISTRATION_OPEN", roster_lock_at=None)
    Account.objects.filter(pk=member.pk).update(state="SUSPENDED")
    newcomer = person()
    assert send(client, "POST", f"/api/teams/{team_ref}/members", {"key": newcomer.sap_id}).status_code == 201
    r = send(
        client_for(newcomer), "POST", f"/api/invitations/{slot_of_ref(team_ref, newcomer).ref}/accept", {}
    )
    assert r.status_code == 200 and r.json()["registration"]["state"] == "PENDING_TEAM_CONFIRMATION"
    assert r.json()["registration"]["pending_reason"] == "ACCOUNT_NOT_ACTIVE"
    assert reevaluation.candidates() == []
    assert reevaluation.run()["confirmed"] == 0
    Account.objects.filter(pk=member.pk).update(state="ACTIVE")
    assert reevaluation.run()["confirmed"] == 1
    assert Registration.objects.get(participant=newcomer).state == "CONFIRMED"
