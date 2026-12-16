# ruff: noqa: E501  (long lines in test data)
"""The registration confirm hook (4.9c plan section 5.2): every path to CONFIRMED announces the rows once,
with its cause, and a faulty consumer never undoes a confirmation."""

from __future__ import annotations

import logging

import pytest

from apps.accounts.models import Account
from apps.registrations import confirm_hooks, reevaluation
from apps.registrations.models import Registration
from tests.payments.helpers import deliver
from tests.registrations.helpers import checkout, client_for, make_event, make_participant, send
from tests.registrations.team_world import person
from tests.registrations.test_confirmation import order_of, start
from tests.registrations.test_team_confirmation import build, pay, rows_of_order, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


@pytest.fixture
def fired():
    calls: list[tuple[list[int], str]] = []

    def record(ids, *, instant, cause):
        states = set(Registration.objects.filter(pk__in=ids).values_list("state", flat=True))
        assert states == {"CONFIRMED"}  # fired after the rows moved
        calls.append((sorted(ids), cause))

    confirm_hooks.register(record)
    yield calls
    confirm_hooks.unregister(record)


def ids_of(order_ref):
    return sorted(r.pk for r in rows_of_order(order_ref))


def test_a_paid_solo_order_announces_its_children_once(shopper, fired):
    _, client = shopper
    events = [make_event(fee=10000), make_event(fee=5000)]
    payment, ref = start(client, events, 15000)
    assert fired == []
    assert deliver(payment).status_code == 200
    assert deliver(payment).status_code == 200
    assert fired == [(ids_of(ref), "PAYMENT")]


def test_a_zero_total_checkout_announces_in_the_checkout_itself(shopper, fired):
    _, client = shopper
    response = checkout(client, [make_event(fee=0)], 0)
    assert response.status_code == 201
    assert fired == [(ids_of(response.json()["order"]["order_id"]), "ZERO_TOTAL")]


def test_a_held_solo_row_is_announced_only_when_the_job_confirms_it(shopper, fired):
    account, client = shopper
    payment, ref = start(client, [make_event(fee=10000)], 10000)
    Account.objects.filter(pk=account.pk).update(state="SUSPENDED")
    assert deliver(payment).status_code == 200
    assert fired == []
    Account.objects.filter(pk=account.pk).update(state="ACTIVE")
    assert reevaluation.run()["confirmed"] == 1
    assert fired == [(ids_of(ref), "REINSTATEMENT")]


def test_a_team_ready_at_payment_announces_every_row_in_one_call(fired):
    _, _, _, client, order_ref, _ = build(2)
    pay(client, order_ref)
    assert fired == [(ids_of(order_ref), "TEAM")]


def test_a_team_confirmed_by_the_job_and_then_a_late_member_are_announced(fired):
    _, invitees, _, client, order_ref, team_ref = build(2, accept=False)
    pay(client, order_ref)
    for member in invitees:
        url = f"/api/invitations/{slot_of_ref(team_ref, member).ref}"
        choice = "accept" if member is invitees[0] else "decline"
        assert send(client_for(member), "POST", f"{url}/{choice}", {}).status_code == 200
    assert fired == []
    assert reevaluation.run()["confirmed"] == 1
    team_rows = sorted(r.pk for r in rows_of_order(order_ref) if r.state == "CONFIRMED")
    assert fired == [(team_rows, "TEAM")]

    # invitation acceptance on a confirmed team: only the newcomer is announced
    newcomer = person()
    assert send(client, "POST", f"/api/teams/{team_ref}/members", {"key": newcomer.sap_id}).status_code == 201
    url = f"/api/invitations/{slot_of_ref(team_ref, newcomer).ref}/accept"
    assert send(client_for(newcomer), "POST", url, {}).status_code == 200
    assert fired[1:] == [([Registration.objects.get(participant=newcomer).pk], "TEAM")]


def test_a_failing_consumer_undoes_nothing_and_the_others_still_run(shopper, fired, caplog):
    def broken(ids, *, instant, cause):
        Registration.objects.filter(pk__in=ids).update(is_paid=False)  # rolled back with its savepoint
        raise RuntimeError("consumer fault")

    confirm_hooks._HOOKS.insert(0, broken)
    try:
        _, client = shopper
        payment, ref = start(client, [make_event(fee=10000)], 10000)
        with caplog.at_level(logging.ERROR, logger=confirm_hooks.logger.name):
            assert deliver(payment).status_code == 200
    finally:
        confirm_hooks.unregister(broken)
    row = Registration.objects.get(order__ref=ref)
    assert order_of(ref).state == "PAID" and (row.state, row.is_paid) == ("CONFIRMED", True)
    assert fired == [([row.pk], "PAYMENT")]
    assert [r.getMessage() for r in caplog.records if r.name == confirm_hooks.logger.name] == [
        "Registration confirm hook broken failed"
    ]


def test_nothing_confirmed_announces_nothing(fired):
    account = make_participant()
    payment, _ = start(client_for(account), [make_event(fee=10000)], 10000)
    Account.objects.filter(pk=account.pk).update(state="SUSPENDED")
    assert deliver(payment).status_code == 200
    assert fired == []
