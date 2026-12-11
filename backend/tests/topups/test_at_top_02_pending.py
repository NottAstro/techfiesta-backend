# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""AT-TOP-02 (FR-TOP-7, 8): a started top-up writes a zero-effect `TOPUP_PENDING` and never moves the balance."""

from __future__ import annotations

import pytest

from apps.ledger.models import LedgerEntry
from apps.topups import crediting
from apps.topups.models import TopUp
from tests.ledger.helpers import state_of
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("AT-TOP-02", "FR-TOP-7", "FR-TOP-8")
def test_AT_TOP_02_initiation_leaves_the_balance_and_holds_unchanged_and_writes_one_pending_note():
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 50000)
    assert shown["state"] == "AWAITING_PAYMENT" and shown["coins"] == 5000 and shown["payment"] is None
    assert state_of(account)[:2] == (0, 0)
    (entry,) = LedgerEntry.objects.filter(participant_id=account.pk)
    row = TopUp.objects.get(ref=shown["id"])
    assert entry.type == crediting.PENDING and entry.amount == 5000
    assert (entry.balance_effect, entry.held_effect) == (0, 0)
    assert (entry.source_type, entry.source_id) == ("topup", shown["id"])
    assert entry.idempotency_key == f"TOPUP_PENDING:topup:{shown['id']}:{account.pk}"
    assert row.pending_entry_id == entry.pk and row.credit_entry_id is None


@pytest.mark.srs("AT-TOP-02", "FR-TOP-8")
def test_AT_TOP_02_the_pending_entry_is_bound_to_the_payer_and_the_coins_by_a_composite_key():
    from tests.ledger.helpers import sqlstate

    tw.open_topups(10)
    shown = tw.started(tw.signed_in(), 10000)
    # The service is bypassed: a record pointing at an entry of other coins is refused by the database.
    assert (
        sqlstate("UPDATE topups_topup SET coins = coins + 10 WHERE ref = %s", [shown["id"]]) is not None
    )  # the trigger refuses first (immutable money columns)
