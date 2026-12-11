"""One pool of coins (FR-TOP-24, FR-TOP-26): purchased coins are `TOPUP_CREDIT` and spend like any other."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from tests.ledger.helpers import hold, state_of
from tests.payments.helpers import deliver
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-TOP-24", "FR-TOP-26")
def test_the_credit_is_a_topup_credit_never_a_reward_type_and_purchased_only_coins_can_be_held():
    from apps.ledger import sources

    sources.register("probe", "A test-only business event")  # the ledger helpers hold with this source type
    tw.open_topups(10)
    account = tw.participant()
    client = tw.signed_in(account)
    shown = tw.started(client, 10000)
    assert deliver(tw.paying(client, shown["id"])).status_code == 200
    (entry,) = LedgerEntry.objects.filter(participant_id=account.pk, balance_effect__gt=0)
    assert entry.type == EntryType.TOPUP_CREDIT.value
    # a participant who holds only purchased coins starts a spend like any other balance
    hold(account, 400)
    assert state_of(account)[:2] == (1000, 400)


@pytest.mark.srs("FR-TOP-26", "infrastructure", scope="infrastructure")
def test_no_spend_path_of_the_engine_filters_by_how_coins_were_acquired():
    engine_path = Path(__file__).resolve().parents[2] / "apps" / "ledger" / "engine.py"
    tree = ast.parse(engine_path.read_text(encoding="utf-8"))
    owners = set()  # the functions that name either type in code (a docstring is prose)
    for function in ast.walk(tree):
        if isinstance(function, ast.FunctionDef):
            for node in ast.walk(function):
                if isinstance(node, ast.Attribute) and node.attr in {"TOPUP_CREDIT", "TOPUP_PENDING"}:
                    owners.add(function.name)
    # only the correction path (`reverse`) names a top-up credit: it refuses to reverse anything else
    assert owners == {"reverse"}
