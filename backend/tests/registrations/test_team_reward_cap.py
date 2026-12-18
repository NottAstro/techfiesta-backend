# ruff: noqa: E501, S311  (long lines in test data; a seeded generator, not a secret)
"""ED-C26 (owner, 12 December): a team's registration reward is capped at the event's reward R, shared equally
(floor, the remainder one coin each to the first members by ascending registration id), and the team's net
issuance (rewards minus linked reversals) never exceeds R. Unit tests of the share function, pool accounting for
joiners, replacements and demotion, and a property-style run over generated membership sequences."""

from __future__ import annotations

import random

import pytest

from apps.ledger.models import LedgerEntry
from apps.registrations import reevaluation, reversals, verify
from apps.registrations.confirmation import split_pool, team_net_issued
from apps.registrations.models import Registration, TeamMembership
from tests.registrations.helpers import client_for, send
from tests.registrations.team_world import person
from tests.registrations.test_team_confirmation import build, fake_reverse, pay, rows_of_order, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


@pytest.mark.parametrize("reward", [0, 1, 2, 3, 7, 10, 50, 100, 101])
@pytest.mark.parametrize("count", range(1, 9))
def test_the_share_function_is_equal_floor_plus_a_remainder_to_the_first_and_never_exceeds_the_pool(
    reward, count
):
    shares = split_pool(reward, count)
    assert len(shares) == count and sum(shares) == reward  # exactly the pool: never more, never less
    assert max(shares) - min(shares) <= 1  # equal distribution, within one coin
    assert shares == sorted(shares, reverse=True)  # the remainder goes to the FIRST members
    assert all(share >= reward // count for share in shares)


def test_fifty_over_four_is_thirteen_thirteen_twelve_twelve_and_a_reward_below_the_count_pays_the_first_only():
    assert split_pool(50, 4) == [13, 13, 12, 12]  # the retired ceil rule issued 52
    assert split_pool(3, 5) == [1, 1, 1, 0, 0]  # R < n
    assert split_pool(0, 3) == [0, 0, 0] and split_pool(5, 0) == []


def _net(team) -> int:
    return team_net_issued(team)


def test_a_newcomer_to_a_confirmed_team_shares_only_what_is_unissued_and_a_replacement_gets_the_freed_amount(
    monkeypatch,
):
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=100, min_size=2)
    pay(client, order_ref)
    team = Registration.objects.get(participant=leader).team
    assert [r.base_coins_awarded for r in rows_of_order(order_ref)] == [34, 33, 33] and _net(team) == 100
    newcomer = person()
    send(client, "POST", f"/api/teams/{team_ref}/members", {"key": newcomer.sap_id})
    send(client_for(newcomer), "POST", f"/api/invitations/{slot_of_ref(team_ref, newcomer).ref}/accept", {})
    assert Registration.objects.get(participant=newcomer).base_coins_awarded == 0  # the pool is spent
    assert _net(team) == 100  # nobody was debited, nothing more was issued
    calls: list[str] = []
    monkeypatch.setattr(reversals, "available", lambda: True)
    monkeypatch.setattr(reversals, "reverse_reward", fake_reverse(calls))
    victim = invitees[0]
    assert (
        send(
            client, "DELETE", f"/api/teams/{team_ref}/members/{slot_of_ref(team_ref, victim).ref}"
        ).status_code
        == 200
    )
    assert _net(team) == 67  # the reversal returned exactly the victim's 33 to the pool
    replacement = person()
    send(client, "POST", f"/api/teams/{team_ref}/members", {"key": replacement.sap_id})
    send(
        client_for(replacement),
        "POST",
        f"/api/invitations/{slot_of_ref(team_ref, replacement).ref}/accept",
        {},
    )
    assert Registration.objects.get(participant=replacement).base_coins_awarded == 33
    assert _net(team) == 100  # back at R, never above
    assert verify.problems() == []


def test_a_repeated_acceptance_or_job_run_never_issues_a_second_reward():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=50)
    pay(client, order_ref)
    team = Registration.objects.get(participant=leader).team
    before = LedgerEntry.objects.filter(type="REGISTRATION_REWARD").count()
    slot = slot_of_ref(team_ref, invitees[0])
    for _ in range(2):
        assert (
            send(client_for(invitees[0]), "POST", f"/api/invitations/{slot.ref}/accept", {}).status_code
            == 200
        )
        reevaluation.run()
    assert LedgerEntry.objects.filter(type="REGISTRATION_REWARD").count() == before == 2 and _net(team) == 50


def test_verify_flags_a_team_whose_net_issuance_is_above_the_reward():
    from apps.events.models import RegisterableEvent

    leader, invitees, event, client, order_ref, team_ref = build(2, reward=60)
    pay(client, order_ref)
    assert verify.problems() == []
    RegisterableEvent.objects.filter(pk=event.pk).update(base_coin_reward=30)  # lowered after the issuance
    assert any("net Base Coin issuance" in problem for problem in verify.problems())


@pytest.mark.parametrize("seed", range(8))
def test_net_issuance_never_exceeds_the_reward_over_generated_membership_sequences(seed, monkeypatch):
    """Join, leave, replace, demote and reconfirm, repeated requests: after every step the team's net issuance is
    at most R and `registrations_verify` is clean (deterministic per seed)."""
    rng = random.Random(seed)
    reward = rng.choice([0, 1, 5, 7, 50, 100])
    min_size = rng.choice([2, 3])
    leader, invitees, event, client, order_ref, team_ref = build(
        min_size - 1, reward=reward, min_size=min_size, max_size=6
    )
    calls: list[str] = []
    monkeypatch.setattr(reversals, "available", lambda: True)
    monkeypatch.setattr(reversals, "reverse_reward", fake_reverse(calls))
    pay(client, order_ref)
    team = Registration.objects.get(participant=leader).team
    assert _net(team) <= reward
    for _ in range(10):
        live = list(TeamMembership.objects.filter(team=team, role="MEMBER", state="ACCEPTED"))
        action = rng.choice(["join", "join", "leave", "again", "job"])
        if (
            action == "join"
            and TeamMembership.objects.filter(team=team, state__in=("INVITED", "ACCEPTED")).count() < 6
        ):
            newcomer = person()
            send(client, "POST", f"/api/teams/{team_ref}/members", {"key": newcomer.sap_id})
            invitation = TeamMembership.objects.filter(team=team, account=newcomer, state="INVITED").first()
            if invitation is not None:
                send(client_for(newcomer), "POST", f"/api/invitations/{invitation.ref}/accept", {})
        elif action == "leave" and live:
            victim = rng.choice(live)
            send(client, "DELETE", f"/api/teams/{team_ref}/members/{victim.ref}")
        elif action == "again" and live:
            member = rng.choice(live)
            send(client_for(member.account), "POST", f"/api/invitations/{member.ref}/accept", {})
        else:
            reevaluation.run()
        assert 0 <= _net(team) <= reward, (seed, action, _net(team), reward)
    assert verify.problems() == []


def test_a_clamped_reversal_leaves_its_shortfall_counted_as_issued_and_verify_reads_abs_effect(monkeypatch):
    """H-1 (ED-C26 + LG-14): when a removed member's reversal is clamped, only `abs_effect` (recovered coins)
    returns to the pool; the unrecovered `shortfall` stays counted as issued in both `team_net_issued` and
    `registrations_verify`."""
    import uuid

    from django.db import transaction

    from apps.events.models import RegisterableEvent
    from apps.ledger import engine
    from apps.ledger.sources import Source
    from apps.ledger.types import HoldKind

    leader, invitees, event, client, order_ref, team_ref = build(2, reward=100, min_size=2)
    pay(client, order_ref)
    team = Registration.objects.get(participant=leader).team
    victim = invitees[0]
    victim_reg = Registration.objects.get(participant=victim)
    # Victim holds/spends 23 of their 33 coins, leaving 10 available so the reversal is clamped (shortfall = 23).
    with transaction.atomic():
        session = engine.lock(participants=[victim.pk], actor=engine.Actor.participant(victim.pk))
        hold = session.hold(
            participant=victim.pk,
            kind=HoldKind.REDEMPTION,
            amount=23,
            source=Source("redemption", "RD-EDC26-1"),
            correlation_id=uuid.uuid4(),
        )
        session.settle(hold_id=hold.id, correlation_id=uuid.uuid4())
    calls: list[str] = []
    monkeypatch.setattr(reversals, "available", lambda: True)
    monkeypatch.setattr(reversals, "reverse_reward", fake_reverse(calls))
    assert (
        send(
            client, "DELETE", f"/api/teams/{team_ref}/members/{slot_of_ref(team_ref, victim).ref}"
        ).status_code
        == 200
    )
    reward_entry = LedgerEntry.objects.get(type="REGISTRATION_REWARD", source_id=victim_reg.ref)
    reversal_entry = LedgerEntry.objects.get(linked_entry_id=reward_entry.pk, type="REVERSAL")
    assert (reversal_entry.amount, reversal_entry.abs_effect, reversal_entry.shortfall) == (33, 10, 23)
    assert _net(team) == 90  # 100 - 10 recovered; the 23 shortfall stays counted as issued
    replacement = person()
    assert (
        send(client, "POST", f"/api/teams/{team_ref}/members", {"key": replacement.sap_id}).status_code == 201
    )
    assert (
        send(
            client_for(replacement),
            "POST",
            f"/api/invitations/{slot_of_ref(team_ref, replacement).ref}/accept",
            {},
        ).status_code
        == 200
    )
    assert Registration.objects.get(participant=replacement).base_coins_awarded == 10
    assert _net(team) == 100
    assert verify.problems() == []
    # Lowering R to 80: net issuance is 100 > 80 (with the old rv.amount bug, 100 - 33 + 10 = 77 <= 80 slipped past).
    RegisterableEvent.objects.filter(pk=event.pk).update(base_coin_reward=80)
    assert any("net Base Coin issuance" in problem for problem in verify.problems())


def test_the_remainder_coins_rotate_to_members_who_have_received_fewer_of_them_and_the_total_is_unchanged():
    """ED-C51: 50 over 4 gives 13, 13, 12, 12. A member who got a remainder coin last time goes behind the
    others the next time; with no history the order is ascending registration id (the same 13, 13, 12, 12)."""
    import uuid
    from types import SimpleNamespace

    from apps.audit import service as audit
    from apps.audit.actions import AuditAction
    from apps.registrations.confirmation import split_rotating

    people = [person() for _ in range(4)]
    rows = [SimpleNamespace(pk=100 + i, participant_id=p.pk) for i, p in enumerate(people)]
    amounts, extras = split_rotating(50, rows)
    assert [amounts[r.pk] for r in rows] == [13, 13, 12, 12] and extras == {100, 101}
    for p in people[:2]:  # the first two were paid a remainder coin last time
        audit.record(
            AuditAction.REGISTRATION_CONFIRMED,
            actor=audit.SYSTEM,
            correlation_id=uuid.uuid4(),
            participant=p,
            target=("registration", f"R-{p.pk}"),
            event_ref="E-0",
            metadata={"extra_coin": True},
        )
    amounts, extras = split_rotating(50, rows)
    assert [amounts[r.pk] for r in rows] == [12, 12, 13, 13] and extras == {102, 103}
    assert sum(amounts.values()) == 50  # never more than the reward
    amounts, extras = split_rotating(52, rows)  # no remainder: nobody carries an extra coin
    assert set(amounts.values()) == {13} and extras == set()
