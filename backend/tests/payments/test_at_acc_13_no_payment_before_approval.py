# ruff: noqa: S101
"""AT-ACC-13, FR-TEAM-15: an account waiting for approval cannot start a payment on any route that starts one:
checkout, top-up initiation, and `payments/initiate` for each payable target. Each case is set up while the
account is ACTIVE, refused while it is PENDING_APPROVAL, then repeated once ACTIVE again, which shows the
refusal was the account's state and not a bad request."""

from __future__ import annotations

import pytest

from apps.accounts.models import Account, AccountState
from apps.payments import registry
from apps.payments.models import Payment
from apps.registrations.models import RegistrationOrder
from apps.topups.models import TopUp
from tests.accommodation.world import historic_payments, make_application, open_booking
from tests.payments.helpers import post, signed_in
from tests.registrations.helpers import checkout, make_event, make_participant
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _checkout(account, client):
    event = make_event(fee=10000)
    return lambda: checkout(client, [event], 10000)


def _topup(account, client):
    tw.open_topups(10)
    body = tw.body_for(client, 10000)  # the terms are read while ACTIVE
    return lambda: tw.post(client, tw.INITIATE, body, HTTP_IDEMPOTENCY_KEY=tw.new_key())


def _pay(client, target_type, target_ref):
    return lambda: post(
        client,
        "/api/payments/initiate",
        {"target_type": target_type, "target_id": target_ref},
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )


def _pay_order(account, client):
    made = checkout(client, [make_event(fee=10000)], 10000)
    assert made.status_code == 201, made.content
    return _pay(client, "REGISTRATION_ORDER", RegistrationOrder.objects.get(payer=account).ref)


def _pay_topup(account, client):
    tw.open_topups(10)
    return _pay(client, "TOPUP", tw.started(client, 10000)["id"])


def _pay_accommodation(account, client):
    # 4.13d: nothing can be paid for accommodation any more. A historic charged row keeps this case
    # meaningful: the approval gate must still answer before the payable does.
    open_booking()
    return _pay(client, "ACCOMMODATION_APPLICATION", make_application(account).ref)


STARTS = {
    "checkout": _checkout,
    "topup-initiate": _topup,
    "pay-registration-order": _pay_order,
    "pay-topup": _pay_topup,
    "pay-accommodation": _pay_accommodation,
}


def test_every_payable_target_has_a_case():
    """A new payable target fails here until AT-ACC-13 covers it."""
    assert registry.registered() == {"REGISTRATION_ORDER", "TOPUP", "ACCOMMODATION_APPLICATION"}


@pytest.mark.srs("AT-ACC-13", "FR-TEAM-15")
@pytest.mark.parametrize("route", STARTS)
def test_no_payment_can_be_started_before_approval(route, monkeypatch):
    historic_payments(monkeypatch)
    account = make_participant()
    client = signed_in(account)
    start = STARTS[route](account, client)
    before = (Payment.objects.count(), RegistrationOrder.objects.count(), TopUp.objects.count())
    Account.objects.filter(pk=account.pk).update(state=AccountState.PENDING_APPROVAL)

    refused = start()

    assert refused.status_code == 403, refused.content
    assert refused.json()["code"] == "APPROVAL_PENDING", refused.content
    assert Payment.objects.count() == 0
    assert (Payment.objects.count(), RegistrationOrder.objects.count(), TopUp.objects.count()) == before

    Account.objects.filter(pk=account.pk).update(state=AccountState.ACTIVE)
    allowed = start()
    assert allowed.status_code == 201, allowed.content
