"""AT-PAY-12 / FR-LDG-11, FR-DATA-8: coins under hold cannot be spent; available = balance - active holds."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.ledger import selectors, verify
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.types import EntryType, HoldKind
from tests.ledger.helpers import cid, credit, hold, make_participant, posting, src, state_of

pytestmark = pytest.mark.django_db


@pytest.mark.srs("AT-PAY-12", "FR-LDG-11", "FR-DATA-8")
@pytest.mark.srs("AT-PAY-10", "FR-LDG-9", scope="infrastructure")  # the engine is the only spending path
def test_AT_PAY_12_held_coins_cannot_be_spent_and_available_equals_the_recompute():
    """Mutation (expected, not yet run): computing available without `held` lets the 50-coin debit through."""
    a = make_participant()
    credit(a, 100)
    hold(a, 60, HoldKind.REDEMPTION)
    for refused_call in ("fee", "hold"):
        with pytest.raises(LedgerRefusal) as refused, posting([a]) as session:
            if refused_call == "fee":
                session.debit(
                    participant=a.pk,
                    type=EntryType.CHALLENGE_ACCEPT_FEE,
                    amount=50,
                    source=src(),
                    correlation_id=cid(),
                )
            else:
                session.hold(
                    participant=a.pk, kind=HoldKind.PREDICTION, amount=50, source=src(), correlation_id=cid()
                )
        assert refused.value.reason == Refusal.INSUFFICIENT_COINS
    with posting([a]) as session:
        session.debit(
            participant=a.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=40,
            source=src(),
            correlation_id=cid(),
        )
    view = selectors.balance_row(a.pk)
    assert (view.confirmed_balance, view.active_holds, view.available_balance) == (60, 60, 0)
    assert state_of(a)[:2] == (60, 60)
    assert verify.problems() == []


@pytest.mark.srs("FR-DATA-8", scope="infrastructure")
def test_FR_DATA_8_the_active_holds_of_a_participant_are_read_by_an_index():
    a = make_participant()
    credit(a, 100)
    hold(a, 10, HoldKind.REDEMPTION)
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT indexdef FROM pg_indexes WHERE indexname = 'ledger_hold_active_idx'",
        )
        definition = cursor.fetchone()[0]
        cursor.execute("SET LOCAL enable_seqscan = off")
        cursor.execute(
            "EXPLAIN SELECT amount FROM ledger_hold WHERE participant_id = %s AND state = 'ACTIVE'", [a.pk]
        )
        plan = "\n".join(row[0] for row in cursor.fetchall())
    assert "(participant_id)" in definition and "state" in definition and "ACTIVE" in definition
    assert (
        "Seq Scan" not in plan and "ledger_hold" in plan
    )  # an index serves it (the FK index or the partial one)
