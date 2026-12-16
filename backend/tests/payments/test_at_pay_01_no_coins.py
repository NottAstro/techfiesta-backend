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


@pytest.mark.srs("AT-PAY-01", "FR-PAY-1")
@pytest.mark.srs("AT-PAY-01", "FR-PAY-1", "infrastructure", scope="infrastructure")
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
