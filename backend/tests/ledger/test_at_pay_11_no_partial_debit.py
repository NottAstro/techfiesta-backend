"""AT-PAY-11 / FR-LDG-10: a debit above the available balance is refused in full; no partial debit exists."""

from __future__ import annotations

import pytest
from django.db import IntegrityError

from apps.ledger import engine
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from tests.ledger.helpers import cid, credit, make_participant, posting, src, state_of

pytestmark = pytest.mark.django_db


def _fee(session, a, amount):
    return session.debit(
        participant=a.pk,
        type=EntryType.CHALLENGE_ACCEPT_FEE,
        amount=amount,
        source=src(),
        correlation_id=cid(),
    )


@pytest.mark.srs("AT-PAY-11", "FR-LDG-10")
def test_AT_PAY_11_a_debit_above_available_is_refused_in_full_and_writes_nothing():
    """Mutation (expected, not yet run): clamping instead of refusing writes a 50-coin entry."""
    a = make_participant()
    credit(a, 50)
    with pytest.raises(LedgerRefusal) as refused, posting([a]) as session:
        _fee(session, a, 80)
    assert (refused.value.reason, refused.value.field) == (Refusal.INSUFFICIENT_COINS, "amount")
    assert state_of(a) == (50, 0, 1) and LedgerEntry.objects.filter(participant=a).count() == 1


@pytest.mark.srs("AT-PAY-11", "FR-LDG-10")
def test_AT_PAY_11_with_the_funds_check_bypassed_the_database_still_refuses_it(monkeypatch):
    """Mutation (expected, not yet run): dropping CHECK `ledger_entry_balance_bounds` lets a negative
    balance in."""
    a = make_participant()
    credit(a, 50)
    monkeypatch.setattr(engine.Session, "_need_funds", staticmethod(lambda state, amount: None))
    with pytest.raises(IntegrityError) as refused, posting([a]) as session:
        _fee(session, a, 80)
    assert engine.constraint_of(refused.value) == "ledger_entry_balance_bounds"
    assert state_of(a) == (50, 0, 1) and LedgerEntry.objects.filter(participant=a).count() == 1
