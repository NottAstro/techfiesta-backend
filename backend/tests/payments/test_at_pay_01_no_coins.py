"""AT-PAY-01 / FR-PAY-1 (infrastructure scope: the registration fee itself is slice 4.6b's): coins are not a
payment method. The payments core accepts no coin field and never imports the coin ledger."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from apps.payments.payables import Quote
from tests.festival.fest_helpers import refused
from tests.payments import stub
from tests.payments.helpers import initiate, payer, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PAYMENTS = Path(__file__).resolve().parents[2] / "apps" / "payments"
FORBIDDEN_PREFIXES = ("apps.ledger", "apps.registrations", "apps.events", "apps.content")


def imports_of(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom):
            base = ("." * node.level) + (node.module or "")
            found.add(base)
            found |= {f"{base}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
    return found


@pytest.mark.srs("AT-PAY-01", "FR-PAY-1", scope="infrastructure")
def test_coins_offered_as_payment_are_refused_and_the_amount_is_the_quotes(probe):
    account = payer()
    target = stub.make_target(account.pk, amount_paise=70000)
    client = signed_in(account)
    for field in ({"coins": 700}, {"payment_method": "COINS"}, {"currency": "COIN"}, {"amount_paise": 1}):
        refused(initiate(client, target, **field), 400)
    assert (
        initiate(client, target).json()["payment"]["amount_paise"] == 70000
    )  # only the target's own quote counts


@pytest.mark.srs("FR-PAY-1", "infrastructure", scope="infrastructure")
def test_the_payments_package_imports_neither_the_ledger_nor_a_business_app():
    problems = []
    for path in sorted(PAYMENTS.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        bad = [name for name in imports_of(path) if name.startswith(FORBIDDEN_PREFIXES)]
        problems += [f"{path.name}: {name}" for name in bad]
    assert problems == []


@pytest.mark.srs("FR-PAY-1", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("amount", [0, -5, 1.5, True, "100", None, 1_000_000_001])
def test_a_quote_refuses_a_zero_negative_or_non_integer_amount(amount):
    with pytest.raises(ValueError):
        Quote(amount_paise=amount, not_after=None, label="x")
    assert Quote(amount_paise=1, not_after=None, label="ok").amount_paise == 1
    with pytest.raises(ValueError):
        Quote(amount_paise=5, not_after=None, label="x" * 81)


@pytest.mark.srs("AT-PAY-01")
def test_coins_offered_for_a_real_registration_fee_are_refused():
    """A real paid event: coins offered at checkout or at payment initiation are refused, nothing is paid."""
    from apps.payments.models import Payment
    from apps.registrations.models import RegistrationOrder
    from tests.payments.helpers import new_key, post
    from tests.registrations.helpers import checkout, client_for, make_event, make_participant

    buyer = make_participant()
    client = client_for(buyer)
    event = make_event(fee=10000)
    for field in ({"coins": 100}, {"payment_method": "COINS"}):
        assert checkout(client, [event], 10000, extra=field).status_code == 400, field
    assert not Payment.objects.exists()
    ordered = checkout(client, [event], 10000)
    assert ordered.status_code == 201, ordered.content
    order = RegistrationOrder.objects.get(payer_id=buyer.pk)
    api = signed_in(buyer)
    for field in ({"coins": 100}, {"payment_method": "COINS"}, {"currency": "COIN"}):
        response = post(
            api,
            "/api/payments/initiate",
            {"target_type": "REGISTRATION_ORDER", "target_id": order.ref, **field},
            HTTP_IDEMPOTENCY_KEY=new_key(),
        )
        assert response.status_code == 400, (field, response.content)
    order.refresh_from_db()
    assert order.state == "AWAITING_PAYMENT" and not Payment.objects.exists()
