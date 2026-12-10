"""FR-LDG-18 (held), SD-114 (5) (4.4b plan 5.2, 11): a reversal is possible even where the coins were spent.

It recovers up to the available balance, records the rest as a shortfall on the entry (shown to staff and to
the participant's row), and never touches coins under hold."""

from __future__ import annotations

import pytest

from apps.ledger.models import Hold, LedgerEntry
from apps.ledger.types import EntryType, HoldKind
from tests.festival.fest_helpers import client_for
from tests.ledger.correction_helpers import admin, approve, manager, reverse
from tests.ledger.helpers import Actor, cid, credit, hold, make_participant, posting, src, state_of

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-LDG-18", "FR-LDG-17", "AT-PAY-14")
def test_an_approved_reversal_of_100_with_30_available_recovers_30_and_records_a_shortfall_of_70():
    """Mutation (expected, not yet run): reversing for the target's full amount instead of the clamp would
    take 100 coins from a balance of 50 and fail `ledger_entry_balance_bounds` (23514); recovering 30 without
    recording the shortfall fails `ledger_entry_effects`."""
    participant = make_participant()
    target = credit(participant, 100, EntryType.QUEST_REWARD)
    with posting([participant], Actor.system()) as session:  # 50 spent
        session.debit(
            participant=participant.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=50,
            source=src(),
            correlation_id=cid(),
        )
    placed = hold(participant, 20, HoldKind.REDEMPTION)  # 50 left, 20 of it held: 30 available
    assert state_of(participant)[:2] == (50, 20)
    boss = admin()
    waiting = reverse(manager(), target.ref, reason="Awarded in error")

    approved = approve(boss, waiting)

    entry = LedgerEntry.objects.get(pk=approved.entry.id)
    assert (entry.type, entry.direction, entry.amount, entry.balance_effect, entry.shortfall) == (
        "REVERSAL",
        "DEBIT",
        100,
        -30,
        70,
    )
    assert state_of(participant)[:2] == (20, 20)  # 30 recovered; the 20 under hold untouched
    assert Hold.objects.get(pk=placed.id).state == "ACTIVE"
    assert approved.entry.shortfall == 70

    staff = client_for(boss)
    rows = {
        row["transaction_id"]: row
        for row in staff.get(f"/api/admin/coins/participants/{participant.unique_user_id}/history").json()[
            "results"
        ]
    }
    assert (rows[entry.ref]["shortfall"], rows[entry.ref]["balance_change"]) == (70, -30)
    one = staff.get(f"/api/admin/coins/entries/{target.ref}").json()
    assert one["reversible"] is False and one["not_reversible_because"] == "ALREADY_REVERSED"
    request = staff.get("/api/admin/coins/reversals").json()["results"]
    assert [(r["transaction_id"], r["shortfall"], r["amount"]) for r in request] == [(entry.ref, 70, 100)]
    seen = client_for(participant).get("/api/coins/history").json()["results"]
    assert {r["transaction_id"]: r["shortfall"] for r in seen}[entry.ref] == 70
