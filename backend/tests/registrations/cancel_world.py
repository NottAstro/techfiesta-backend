# ruff: noqa: E501  (long lines in test data)
"""TEST-ONLY builders for the 4.6d1 cancellation tests (absolute imports: `from tests.registrations.cancel_world
import ...`). A paid registration is made through the REAL checkout, payment initiation and a signed fake-gateway
webhook, so the reward, the QR token, the place and the history exist exactly as production writes them."""

from __future__ import annotations

import uuid

from apps.accounts.models import Account, AccountState, Role
from apps.events import cancellation
from apps.events.models import RegisterableEvent
from apps.ledger import sources
from apps.payments.models import Payment
from apps.registrations.models import Registration
from tests.festival.fest_helpers import make_account
from tests.payments.helpers import deliver, new_key, post
from tests.registrations.helpers import checkout, client_for, make_event, make_participant

REASON = "Disqualified for plagiarism."


def admin() -> Account:
    return make_account(Role.ADMIN)


def ledger_sources() -> None:
    sources.register("probe", "A test-only business event")


def start(client, events, total):
    """Checkout, then initiate the payment: (the PENDING payment, the order ref)."""
    created = checkout(client, events, total)
    assert created.status_code == 201, created.content
    ref = created.json()["order"]["order_id"]
    started = post(
        client,
        "/api/payments/initiate",
        {"target_type": "REGISTRATION_ORDER", "target_id": ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert started.status_code == 201, started.content
    return Payment.objects.get(ref=started.json()["payment"]["id"]), ref


def paid(event: RegisterableEvent, participant: Account | None = None, *, extra=()) -> Registration:
    """`participant` registers for `event` (and `extra` events in the same order) and pays; the row of `event`."""
    participant = participant or make_participant()
    events = [event, *extra]
    payment, _ = start(client_for(participant), events, sum(e.fee_amount for e in events))
    assert deliver(payment).status_code == 200
    return Registration.objects.filter(participant=participant, event=event).order_by("-id").first()


def unpaid(event: RegisterableEvent, participant: Account | None = None, *, extra=()):
    """An AWAITING_PAYMENT order for `event` (+ `extra`) with its payment initiated: (participant, payment, ref)."""
    participant = participant or make_participant()
    events = [event, *extra]
    payment, ref = start(client_for(participant), events, sum(e.fee_amount for e in events))
    return participant, payment, ref


def held(event: RegisterableEvent, participant: Account | None = None) -> Registration:
    """A paid registration of an account that was not ACTIVE when the payment landed: PENDING_TEAM_CONFIRMATION,
    paid, no reward, no token (ED-21, B-1)."""
    participant = participant or make_participant()
    payment, _ = start(client_for(participant), [event], event.fee_amount)
    Account.objects.filter(pk=participant.pk).update(state=AccountState.SUSPENDED)
    assert deliver(payment).status_code == 200
    Account.objects.filter(pk=participant.pk).update(state=AccountState.ACTIVE)
    row = Registration.objects.get(participant=participant, event=event)
    assert row.state == "PENDING_TEAM_CONFIRMATION", row.state
    return row


def cancel_event(
    event: RegisterableEvent, who: Account | None = None, reason: str = "The venue is unavailable."
):
    """The marker through the service (no cascade): the Admin who cancelled."""
    who = who or admin()
    event.refresh_from_db()
    cancellation.cancel_event(
        event.pk,
        {"reason": reason, "confirm": event.slug, "expected_version": event.version},
        actor=who,
        correlation_id=uuid.uuid4(),
    )
    return who


def rewarded_event(**columns) -> RegisterableEvent:
    columns.setdefault("fee", 10000)
    columns.setdefault("base_coin_reward", 50)
    return make_event(**columns)
