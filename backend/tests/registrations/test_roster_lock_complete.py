"""Owner decisions 7 and 8 (17 December 2026; ED-C20, ED-C20b): a team that was complete at roster lock is
CONFIRMED (QR, coins per ED-C26), whether the system had not finished confirming it or its payment landed
after
the lock. A team incomplete at lock still voids."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account
from apps.events.models import RegisterableEvent
from apps.ledger.models import LedgerEntry
from apps.payments.models import Payment
from apps.registrations import reevaluation, roster_lock, verify
from apps.registrations.models import Registration, Team, TeamMembership
from tests.payments.helpers import capture_event, new_key, post, webhook
from tests.registrations.helpers import client_for, send
from tests.registrations.test_team_confirmation import build, pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
    pytest.mark.srs("FR-TEAM-42", "FR-TEAM-43", "FR-TEAM-44"),
]


def start_payment(client, order_ref) -> Payment:
    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": order_ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert started.status_code == 201, started.content
    return Payment.objects.get(ref=started.json()["payment"]["id"])


def pass_lock(event) -> None:
    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now() - timedelta(minutes=1))


def rows(team_ref):
    return list(Registration.objects.filter(team__ref=team_ref).order_by("id"))


def rewards() -> list[int]:
    return sorted(LedgerEntry.objects.filter(type="REGISTRATION_REWARD").values_list("amount", flat=True))


def assert_confirmed(team_ref, *, coins: list[int]) -> None:
    found = rows(team_ref)
    assert {r.state for r in found} == {"CONFIRMED"}
    assert all(r.qr_token and r.held_reason is None for r in found)
    assert rewards() == coins
    assert verify.problems() == []


def assert_voided(team_ref) -> None:
    assert {(r.state, r.void_reason) for r in rows(team_ref)} == {("VOID", "ROSTER_LOCK")}
    assert rewards() == []
    assert verify.problems() == []


def waiting_team(reason: str):
    """A paid, complete team that the system has not confirmed: paid while a member was suspended."""
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=21, min_size=2)
    Account.objects.filter(pk=invitees[0].pk).update(state="SUSPENDED")
    pay(client, order_ref)
    Account.objects.filter(pk=invitees[0].pk).update(state="ACTIVE")
    Registration.objects.filter(team__ref=team_ref).update(held_reason=reason)
    return event, team_ref


@pytest.mark.parametrize("reason", ["LOCK_SET_STALE", "ACCOUNT_NOT_ACTIVE"])
def test_the_lock_job_confirms_a_complete_team_the_system_had_not_confirmed(reason):
    event, team_ref = waiting_team(reason)
    pass_lock(event)
    result = roster_lock.run()
    assert (result["locked"], result["confirmed_teams"], result["voided_teams"]) == (1, 1, 0)
    assert_confirmed(team_ref, coins=[10, 11])
    assert Team.objects.get(ref=team_ref).locked_at is not None
    assert roster_lock.run()["locked"] == 0 and rewards() == [10, 11]


def test_the_reevaluation_job_after_the_lock_confirms_the_complete_team_and_never_marks_it_roster_locked():
    event, team_ref = waiting_team("LOCK_SET_STALE")
    pass_lock(event)
    assert reevaluation.run()["confirmed"] == 1
    assert_confirmed(team_ref, coins=[10, 11])


@pytest.mark.parametrize("job_ran_first", [False, True])
def test_a_payment_that_lands_after_the_lock_confirms_a_team_complete_at_lock(job_ran_first):
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=31, min_size=2)
    payment = start_payment(client, order_ref)
    pass_lock(event)
    if job_ran_first:
        assert roster_lock.run()["locked"] == 1
    assert webhook(capture_event(payment)).status_code == 200
    assert_confirmed(team_ref, coins=[15, 16])
    event.refresh_from_db()
    assert event.places_taken == 1
    roster_lock.run()
    assert_confirmed(team_ref, coins=[15, 16])


@pytest.mark.parametrize("job_ran_first", [False, True])
def test_a_payment_after_the_lock_still_voids_a_team_with_an_invitation_outstanding_at_lock(job_ran_first):
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=2, accept=False)
    slot = slot_of_ref(team_ref, invitees[0])
    assert send(client_for(invitees[0]), "POST", f"/api/invitations/{slot.ref}/accept", {}).status_code == 200
    payment = start_payment(client, order_ref)
    pass_lock(event)
    if job_ran_first:
        assert roster_lock.run()["locked"] == 1
        assert TeamMembership.objects.get(team__ref=team_ref, account=invitees[1]).state == "EXPIRED"
    assert webhook(capture_event(payment)).status_code == 200
    assert_voided(team_ref)
    event.refresh_from_db()
    assert event.places_taken == 0


def test_a_payment_after_the_lock_voids_a_team_below_the_minimum_size():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=30, min_size=2)
    RegisterableEvent.objects.filter(pk=event.pk).update(min_team_size=3)
    payment = start_payment(client, order_ref)
    pass_lock(event)
    assert webhook(capture_event(payment)).status_code == 200
    assert_voided(team_ref)


def test_a_payment_after_the_lock_voids_a_complete_team_with_a_member_who_is_not_active():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=30, min_size=2)
    payment = start_payment(client, order_ref)
    pass_lock(event)
    Account.objects.filter(pk=invitees[0].pk).update(state="SUSPENDED")
    assert webhook(capture_event(payment)).status_code == 200
    assert_voided(team_ref)
