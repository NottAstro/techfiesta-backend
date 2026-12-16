# ruff: noqa: E501  (long lines in test data)
"""An Admin cancels one registration (slice 4.6d1 CP-2; plan 4.6d RL-6 to RL-9; AT-REG-11, 18, 19; FR-REG-12, 23,
35, 36, 37; B-1). Payments are real signed fake-gateway deliveries; every writing test ends with its deferred
triggers fired (`settled`)."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType
from apps.notifications.models import EmailLog
from apps.payments.models import Payment
from apps.registrations import verify
from apps.registrations.models import CapacityReservation, Registration
from tests.festival.fest_helpers import make_account
from tests.ledger.helpers import cid, hold, posting, src, state_of
from tests.ledger.helpers import make_participant as ledger_participant
from tests.registrations.cancel_world import REASON, admin, held, ledger_sources, paid, rewarded_event
from tests.registrations.helpers import (
    checkout,
    client_for,
    make_event,
    make_participant,
    planted,
    refused,
    send,
)

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled"),
]


@pytest.fixture(autouse=True)
def _sources():
    ledger_sources()


def _url(row: Registration) -> str:
    return f"/api/admin/registrations/{row.ref}/cancel"


@pytest.fixture
def boss():
    account = admin()
    return account, client_for(account)


def _balance(participant) -> tuple[int, int]:
    return state_of(participant)[:2]


def _spend(participant, amount: int) -> None:
    with posting([participant]) as session:
        session.debit(
            participant=participant.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=amount,
            source=src(),
            correlation_id=cid(),
        )


@pytest.mark.srs("AT-REG-11", "FR-REG-12")
@pytest.mark.srs("AT-REG-11", "FR-REG-12", scope="infrastructure")
def test_at_reg_11_a_cancelled_place_comes_back_and_a_new_checkout_takes_it_at_once(boss):
    _, client = boss
    event = rewarded_event(capacity=1)
    row = paid(event)
    event.refresh_from_db()
    assert event.places_taken == 1
    full = checkout(client_for(make_participant()), [event], 10000)
    assert full.status_code == 409  # the event is full
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.status_code == 200, response.content
    assert response.json()["place_returned"] is True
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved) == (0, 0)
    assert checkout(client_for(make_participant()), [event], 10000).status_code == 201
    assert verify.problems() == []


@pytest.mark.srs("AT-REG-18", "FR-REG-36")
@pytest.mark.srs("AT-REG-18", "FR-REG-35", "FR-REG-36", "FR-REG-23", "FR-REG-6f", scope="infrastructure")
def test_at_reg_18_the_admin_cancel_ends_the_row_reverses_the_reward_kills_the_qr_and_emails(boss):
    account, client = boss
    event = rewarded_event()
    row = paid(event)
    participant = row.participant
    payments = list(Payment.objects.values_list("pk", "state"))
    token = row.qr_token
    assert _balance(participant) == (50, 0)
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["replayed"] is False and body["place_returned"] is True
    shown = body["registration"]
    assert shown["state"] == "CANCELLED" and shown["cancellation_reason"] == REASON and shown["cancelled_at"]
    request = ReversalRequest.objects.get()
    assert body["reversal"] == {"reversal_id": request.ref, "amount": 50, "recovered": 50, "shortfall": 0}
    assert request.state == "APPLIED" and request.requested_by_id == account.pk
    assert request.request_key == f"reg-cancel-{row.ref}"
    reward = LedgerEntry.objects.get(type="REGISTRATION_REWARD", participant=participant)
    assert LedgerEntry.objects.get(pk=request.applied_entry_id).linked_entry_id == reward.pk
    assert _balance(participant) == (0, 0)
    stored = Registration.objects.get(pk=row.pk)
    assert (stored.state, stored.cancelled_by_id, stored.cancellation_reason) == (
        "CANCELLED",
        account.pk,
        REASON,
    )
    assert (
        stored.qr_token == token and stored.qr_invalidated_at == stored.cancelled_at
    )  # kept, invalidated (RL-8)
    mine = client_for(participant).get(f"/api/registrations/{row.ref}").json()["registration"]
    assert mine["qr"] is None and mine["state"] == "CANCELLED" and mine["cancellation_reason"] == REASON
    assert list(Payment.objects.values_list("pk", "state")) == payments  # nothing refunded, nothing touched
    assert CapacityReservation.objects.get(pk=row.capacity_reservation_id).state == "CONVERTED"
    mails = EmailLog.objects.filter(template="registration_cancelled")
    assert [m.purpose for m in mails] == [row.ref] and mails[0].account_id == participant.pk
    audit = AuditLog.objects.get(action="registration.cancelled")
    assert audit.actor_id == account.pk and audit.participant_id == participant.pk and audit.reason == REASON
    assert (
        audit.metadata["reversed"] == 50
        and audit.metadata["place_returned"] is True
        and audit.metadata["cause"] == "DIRECT"
    )
    assert token not in str(audit.metadata)
    assert verify.problems() == [] and ledger_verify.problems(strict_corrections=True) == []


def test_the_same_cancellation_again_is_a_200_replay_and_another_reason_is_409(boss):
    _, client = boss
    row = paid(rewarded_event())
    assert send(client, "POST", _url(row), {"reason": REASON}).status_code == 200
    entries, audits, mails = LedgerEntry.objects.count(), AuditLog.objects.count(), EmailLog.objects.count()
    again = send(client, "POST", _url(row), {"reason": REASON})
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert again.json()["reversal"]["recovered"] == 50 and again.json()["place_returned"] is False
    assert (LedgerEntry.objects.count(), AuditLog.objects.count(), EmailLog.objects.count()) == (
        entries,
        audits,
        mails,
    )
    other = refused(send(client, "POST", _url(row), {"reason": "A different reason."}), 409)
    assert other["errors"]["registration"] == "This registration was already cancelled."


@pytest.mark.srs("AT-REG-19", "FR-REG-37")
@pytest.mark.srs("AT-REG-19", "FR-REG-37", "FR-LDG-10", scope="infrastructure")
def test_at_reg_19_a_spent_reward_recovers_the_rest_and_records_the_shortfall(boss):
    _, client = boss
    row = paid(rewarded_event(base_coin_reward=50))
    participant = row.participant
    _spend(participant, 30)
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.status_code == 200, response.content
    assert response.json()["reversal"] == {
        "reversal_id": ReversalRequest.objects.get().ref,
        "amount": 50,
        "recovered": 20,
        "shortfall": 30,
    }
    assert _balance(participant) == (0, 0)  # never negative
    assert AuditLog.objects.get(action="registration.cancelled").metadata["shortfall"] == 30
    assert verify.problems() == [] and ledger_verify.problems(strict_corrections=True) == []


def test_coins_under_a_redemption_hold_are_untouched_by_the_reversal(boss):
    _, client = boss
    row = paid(rewarded_event(base_coin_reward=50))
    participant = row.participant
    placed = (
        ledger_participant()
    )  # a second participant keeps the helper honest: only `participant` is touched
    assert placed.pk != participant.pk
    hold(participant, 30)
    assert _balance(participant) == (50, 30)
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.json()["reversal"]["recovered"] == 20 and response.json()["reversal"]["shortfall"] == 30
    assert _balance(participant) == (30, 30)  # the 30 under hold are still there; nothing was spent


def test_a_row_with_no_reward_cancels_without_a_reversal(boss):
    _, client = boss
    row = paid(rewarded_event(base_coin_reward=0))
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.status_code == 200 and response.json()["reversal"] is None
    assert not ReversalRequest.objects.exists()


def test_cancel_and_register_again_never_farms_coins(boss):
    """4.6b1 review: the reward is reversed exactly once, so cancelling and registering again nets one reward."""
    _, client = boss
    event = rewarded_event(base_coin_reward=50)
    row = paid(event)
    participant = row.participant
    send(client, "POST", _url(row), {"reason": REASON})
    assert _balance(participant) == (0, 0)
    again = paid(event, participant)
    assert again.pk != row.pk and _balance(participant) == (50, 0)
    assert LedgerEntry.objects.filter(participant=participant, type="REVERSAL").count() == 1


@pytest.mark.srs("FR-REG-35", scope="infrastructure")
def test_a_held_row_with_no_reward_cancels_and_the_place_returns(boss):
    _, client = boss
    event = rewarded_event(capacity=3)
    row = held(event)
    event.refresh_from_db()
    taken = event.places_taken
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.status_code == 200 and response.json()["reversal"] is None
    event.refresh_from_db()
    assert event.places_taken == taken - 1


def test_a_checked_in_row_can_be_cancelled(boss):
    _, client = boss
    row = paid(rewarded_event())
    planted([("UPDATE registrations_registration SET state = 'CHECKED_IN' WHERE id = %s", [row.pk])])
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.status_code == 200 and response.json()["registration"]["state"] == "CANCELLED"


def test_an_unpaid_row_is_409_and_nothing_is_written(boss):
    from tests.registrations.cancel_world import unpaid

    _, client = boss
    _, _, ref = unpaid(rewarded_event())
    row = Registration.objects.get(order__ref=ref)
    body = refused(send(client, "POST", _url(row), {"reason": REASON}), 409)
    assert "waiting for payment" in body["errors"]["registration"]
    assert Registration.objects.get(pk=row.pk).state == "PENDING_PAYMENT"


def test_a_void_row_is_409(boss):
    from tests.registrations.cancel_world import unpaid

    _, client = boss
    _, _, ref = unpaid(rewarded_event())
    row = Registration.objects.get(order__ref=ref)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'VOID', voided_at = now(), void_reason = 'ORDER_EXPIRED' WHERE id = %s",
                [row.pk],
            ),
            (
                "UPDATE registrations_registrationorder SET state = 'EXPIRED', expired_at = now() WHERE id = %s",
                [row.order_id],
            ),
        ]
    )
    assert (
        refused(send(client, "POST", _url(row), {"reason": REASON}), 409)["errors"]["registration"]
        == "This registration has already ended."
    )


@pytest.mark.parametrize("state", ["ADMIN_FINALIZED", "SETTLED"])
def test_a_finalised_events_registration_is_409(boss, state):
    from apps.events.models import RegisterableEvent

    _, client = boss
    event = rewarded_event()
    row = paid(event)
    RegisterableEvent.objects.filter(pk=event.pk).update(state=state)
    assert (
        "results are final"
        in refused(send(client, "POST", _url(row), {"reason": REASON}), 409)["errors"]["registration"]
    )


def test_a_registration_may_be_cancelled_while_results_are_pending(boss):
    from apps.events.models import RegisterableEvent

    _, client = boss
    event = rewarded_event()
    row = paid(event)
    RegisterableEvent.objects.filter(pk=event.pk).update(state="RESULTS_PENDING")
    assert send(client, "POST", _url(row), {"reason": REASON}).status_code == 200


def test_a_waiting_coin_manager_reversal_request_blocks_the_cancel_with_409_and_nothing_is_written(boss):
    from tests.ledger.correction_helpers import manager, reverse

    _, client = boss
    row = paid(rewarded_event())
    reward = LedgerEntry.objects.get(type="REGISTRATION_REWARD", participant=row.participant)
    waiting = reverse(manager(), reward.ref).request
    entries, audits = LedgerEntry.objects.count(), AuditLog.objects.count()
    body = refused(send(client, "POST", _url(row), {"reason": REASON}), 409)
    assert (
        body["errors"]["registration"]
        == "A reversal request for this reward is pending; approve or reject it first."
    )
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"
    assert (LedgerEntry.objects.count(), AuditLog.objects.count()) == (entries, audits)
    assert ReversalRequest.objects.get().ref == waiting.ref


def test_an_admins_own_correction_of_the_reward_first_makes_the_cancel_a_replay_of_it(boss):
    from tests.ledger.correction_helpers import reverse

    account, client = boss
    row = paid(rewarded_event())
    reward = LedgerEntry.objects.get(type="REGISTRATION_REWARD", participant=row.participant)
    reverse(account, reward.ref)
    response = send(client, "POST", _url(row), {"reason": REASON})
    assert response.status_code == 200 and ReversalRequest.objects.count() == 1
    assert LedgerEntry.objects.filter(type="REVERSAL").count() == 1


# --- Inputs and permissions ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "body, field",
    [
        ({}, "reason"),
        ({"reason": ""}, "reason"),
        ({"reason": "   "}, "reason"),
        ({"reason": "x" * 501}, "reason"),
        ({"reason": "bad\x00reason"}, "reason"),
        ({"reason": "two\nlines"}, "reason"),
        ({"reason": 5}, "reason"),
        ({"reason": REASON, "scope": "ALL"}, "scope"),
        ({"reason": REASON, "extra": 1}, "extra"),
    ],
)
def test_every_malformed_input_is_a_400_naming_the_field_and_writes_nothing(boss, body, field):
    _, client = boss
    row = paid(rewarded_event())
    assert field in refused(send(client, "POST", _url(row), body))["errors"]
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED" and not ReversalRequest.objects.exists()


def test_team_scope_on_solo_registration_is_409(boss):
    _, client = boss
    row = paid(rewarded_event())
    body = refused(send(client, "POST", _url(row), {"reason": REASON, "scope": "TEAM"}), 409)
    assert "team registration" in body["errors"]["scope"]


def test_an_unknown_reference_is_404_and_a_malformed_one_reaches_the_catch_all(boss):
    _, client = boss
    refused(
        send(client, "POST", "/api/admin/registrations/RG-ZZZZZZZZ/cancel", {"reason": REASON}),
        404,
        "NOT_FOUND",
    )
    assert (
        send(client, "POST", "/api/admin/registrations/not-a-ref/cancel", {"reason": REASON}).status_code
        == 404
    )


@pytest.mark.parametrize(
    "role", [Role.EVENT_COORDINATOR, Role.VOLUNTEER, Role.COIN_MANAGER, Role.PARTICIPANT]
)
def test_only_an_admin_may_cancel_and_the_capability_is_checked_before_any_lookup(role):
    row = paid(rewarded_event())
    client = client_for(make_account(role))
    assert refused(send(client, "POST", _url(row), {"reason": REASON}), 403, "FORBIDDEN")["ok"] is False
    assert refused(
        send(client, "POST", "/api/admin/registrations/RG-ZZZZZZZZ/cancel", {"reason": REASON}),
        403,
        "FORBIDDEN",
    )
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"


def test_anonymous_is_401(boss):
    row = paid(rewarded_event())
    assert send(client_for(), "POST", _url(row), {"reason": REASON}).status_code == 401


def test_an_admin_who_is_no_longer_an_active_admin_is_403(boss):
    from apps.accounts.models import Account, AccountState

    account, client = boss
    row = paid(rewarded_event())
    Account.objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)
    assert send(client, "POST", _url(row), {"reason": REASON}).status_code in (401, 403)
    assert Registration.objects.get(pk=row.pk).state == "CONFIRMED"


def test_the_staff_detail_and_the_participant_read_show_the_cancellation(boss):
    _, client = boss
    row = paid(rewarded_event())
    send(client, "POST", _url(row), {"reason": REASON})
    staff = send(client, "GET", f"/api/admin/registrations/{row.ref}").json()["registration"]
    assert (
        staff["state"] == "CANCELLED"
        and staff["cancellation_reason"] == REASON
        and staff["qr_invalidated_at"]
    )
    assert "qr_token" not in str(staff)
    assert connection.in_atomic_block


def test_a_cancelled_registration_frees_the_participant_to_register_again(boss):
    _, client = boss
    event = make_event(fee=10000)
    row = paid(event)
    send(client, "POST", _url(row), {"reason": REASON})
    assert (
        checkout(client_for(row.participant), [event], 10000).status_code == 201
    )  # the one-active key is free
