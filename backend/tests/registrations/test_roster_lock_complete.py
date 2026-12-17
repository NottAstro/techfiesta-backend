"""Owner decisions 7 and 8 (17 December 2026; ED-C20, ED-C20b): a team that was complete at roster lock is
CONFIRMED (QR, coins per ED-C26), whether the system had not finished confirming it or its payment landed
after
the lock. A team incomplete at lock still voids."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db.models.functions import Now
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.accounts.services import staff_accounts
from apps.events import service as event_service
from apps.events.models import RegisterableEvent
from apps.ledger.models import LedgerEntry
from apps.payments.models import Payment
from apps.registrations import clock, intervention, reevaluation, roster_lock, verify
from apps.registrations.models import Registration, Team, TeamMembership
from tests.accounts.auth_api import account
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
    """The roster locks now, on the database clock (a versioned edit, as every change to the time is): what
    was done before this call was done before lock."""
    edit_event(event, roster_lock_at=clock.checkout_instant().isoformat())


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


# --- Completeness is judged as of the lock, whatever changes before the job or capture runs -----------------


def edit_event(event, **data) -> None:
    """An Admin's configuration edit through the service, so it is versioned."""
    event.refresh_from_db()
    event_service.update_event(
        event.pk,
        data,
        version=event.version,
        reason="Corrected by the committee.",
        actor=account(role=Role.ADMIN),
        correlation_id=uuid.uuid4(),
    )


def admin_remove(team_ref, invitee) -> None:
    intervention.remove_member(
        team_ref,
        slot_of_ref(team_ref, invitee).ref,
        {"reason": "Removed after lock."},
        actor=account(role=Role.ADMIN),
        correlation_id=uuid.uuid4(),
    )


def paid_with_one_unanswered(*, reward=20):
    """A paid team at its minimum (leader and one accepted member) with a second invitation unanswered."""
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=reward, min_size=2, accept=False)
    slot = slot_of_ref(team_ref, invitees[0])
    assert send(client_for(invitees[0]), "POST", f"/api/invitations/{slot.ref}/accept", {}).status_code == 200
    pay(client, order_ref)
    return leader, invitees, event, team_ref


def voided_rows(team_ref) -> set:
    return {r.state for r in rows(team_ref)}


def test_removing_an_unanswered_invitation_after_lock_does_not_complete_the_team_for_the_lock_job():
    leader, invitees, event, team_ref = paid_with_one_unanswered()
    pass_lock(event)
    admin_remove(team_ref, invitees[1])
    result = roster_lock.run()
    assert (result["confirmed_teams"], result["voided_teams"]) == (0, 1)
    assert_voided(team_ref)


def test_removing_an_unanswered_invitation_after_lock_does_not_complete_the_team_for_reevaluation():
    leader, invitees, event, team_ref = paid_with_one_unanswered()
    Registration.objects.filter(team__ref=team_ref).update(held_reason="LOCK_SET_STALE")
    pass_lock(event)
    admin_remove(team_ref, invitees[1])
    assert reevaluation.run()["confirmed"] == 0
    assert voided_rows(team_ref) == {"PENDING_TEAM_CONFIRMATION"}
    roster_lock.run()
    assert_voided(team_ref)


def test_an_invitation_withdrawn_after_lock_does_not_complete_the_team_for_a_late_capture():
    """The binding sweep withdraws a duplicate held slot by itself, also after the lock."""
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=30, min_size=2, accept=False)
    slot = slot_of_ref(team_ref, invitees[0])
    assert send(client_for(invitees[0]), "POST", f"/api/invitations/{slot.ref}/accept", {}).status_code == 200
    payment = start_payment(client, order_ref)
    pass_lock(event)
    TeamMembership.objects.filter(pk=slot_of_ref(team_ref, invitees[1]).pk).update(
        state="REMOVED", removed_at=Now(), removed_by_id=leader.pk
    )
    assert webhook(capture_event(payment)).status_code == 200
    assert_voided(team_ref)


def test_a_minimum_lowered_after_lock_does_not_complete_the_team_for_the_lock_job():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=20, min_size=2)
    Account.objects.filter(pk=invitees[0].pk).update(state="SUSPENDED")  # paid, and the system did not finish
    pay(client, order_ref)
    Account.objects.filter(pk=invitees[0].pk).update(state="ACTIVE")
    edit_event(event, min_team_size=3)  # two members: incomplete from here
    pass_lock(event)
    edit_event(event, min_team_size=2)
    assert roster_lock.run()["voided_teams"] == 1
    assert_voided(team_ref)


def test_a_minimum_lowered_after_lock_does_not_complete_the_team_for_a_late_capture():
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=20, min_size=2)
    payment = start_payment(client, order_ref)
    edit_event(event, min_team_size=3)  # two members: incomplete from here
    pass_lock(event)
    edit_event(event, min_team_size=2)
    assert webhook(capture_event(payment)).status_code == 200
    assert_voided(team_ref)


@pytest.mark.parametrize("answer", ["declined", "withdrawn"])
def test_an_invitation_closed_before_lock_leaves_the_team_complete(answer):
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=21, min_size=2, accept=False)
    first = slot_of_ref(team_ref, invitees[0])
    assert (
        send(client_for(invitees[0]), "POST", f"/api/invitations/{first.ref}/accept", {}).status_code == 200
    )
    Account.objects.filter(pk=invitees[0].pk).update(state="SUSPENDED")  # paid, and the system did not finish
    pay(client, order_ref)
    second = slot_of_ref(team_ref, invitees[1])
    if answer == "declined":
        response = send(client_for(invitees[1]), "POST", f"/api/invitations/{second.ref}/decline", {})
    else:
        response = send(client, "DELETE", f"/api/teams/{team_ref}/members/{second.ref}")
    assert response.status_code == 200, response.content
    Account.objects.filter(pk=invitees[0].pk).update(state="ACTIVE")
    pass_lock(event)
    assert roster_lock.run()["confirmed_teams"] == 1
    assert_confirmed_rows(team_ref, coins=[10, 11])


def assert_confirmed_rows(team_ref, *, coins: list[int]) -> None:
    """As `assert_confirmed`, for a team that also has an ended (CANCELLED) row."""
    live = [r for r in rows(team_ref) if r.state != "CANCELLED"]
    assert {r.state for r in live} == {"CONFIRMED"}
    assert rewards() == coins
    assert verify.problems() == []


def waiting_trio(*, min_size: int):
    """A paid team of three, all accepted before lock, that the system has not confirmed."""
    leader, invitees, event, client, order_ref, team_ref = build(2, reward=21, min_size=min_size)
    Account.objects.filter(pk=invitees[0].pk).update(state="SUSPENDED")
    pay(client, order_ref)
    Account.objects.filter(pk=invitees[0].pk).update(state="ACTIVE")
    return invitees, event, team_ref


def test_a_member_removed_after_lock_from_a_complete_team_leaves_the_rest_confirmed():
    invitees, event, team_ref = waiting_trio(min_size=2)
    pass_lock(event)
    admin_remove(team_ref, invitees[1])
    assert roster_lock.run()["confirmed_teams"] == 1
    assert_confirmed_rows(team_ref, coins=[10, 11])


def test_a_member_removed_after_lock_that_takes_the_team_below_the_minimum_still_voids_it():
    invitees, event, team_ref = waiting_trio(min_size=3)
    pass_lock(event)
    admin_remove(team_ref, invitees[1])
    assert roster_lock.run()["voided_teams"] == 1
    assert {r.state for r in rows(team_ref)} == {"VOID", "CANCELLED"}
    assert rewards() == []


def test_a_lock_time_an_admin_sets_in_the_past_counts_what_was_done_before_the_edit():
    """The roster stayed open until the edit, so the edit is when it locked."""
    event, team_ref = waiting_team("LOCK_SET_STALE")
    edit_event(event, roster_lock_at=(timezone.now() - timedelta(hours=1)).isoformat())
    assert roster_lock.run()["confirmed_teams"] == 1
    assert_confirmed(team_ref, coins=[10, 11])


@pytest.mark.parametrize("reinstated", ["before lock", "after lock"])
def test_a_member_suspended_at_lock_leaves_the_team_incomplete(reinstated):
    leader, invitees, event, client, order_ref, team_ref = build(1, reward=21, min_size=2)
    admin = account(role=Role.ADMIN)
    staff_accounts.suspend(invitees[0].pk, reason="Under review.", actor=admin, source_address=None)
    pay(client, order_ref)

    def reinstate():
        staff_accounts.reinstate(invitees[0].pk, reason="Cleared.", actor=admin, source_address=None)

    if reinstated == "before lock":
        reinstate()
        pass_lock(event)
        assert roster_lock.run()["confirmed_teams"] == 1
        assert_confirmed(team_ref, coins=[10, 11])
    else:
        pass_lock(event)
        reinstate()
        assert roster_lock.run()["voided_teams"] == 1
        assert_voided(team_ref)
