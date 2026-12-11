"""`predictions_verify` and its converse checks (review M-4; SD-120 C2): clean after real settlement, and each
problem found when planted (the owner role disables a guard trigger inside the test's transaction)."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from apps.ledger.sources import Source
from apps.ledger.types import HoldKind
from apps.predictions import verify
from apps.predictions.models import Stake
from tests.ledger.helpers import hold
from tests.predictions.helpers import (
    admin,
    all_immediate,
    funded,
    make_event,
    new_market,
    settle,
    stake,
    void,
)

pytestmark = pytest.mark.django_db


def _settled_pair():
    who, event = admin(), make_event()
    market = new_market(who, event)
    winner, loser = funded(100), funded(100)
    stake(winner, market, 1, 40)
    stake(winner, market, 1, 10)
    stake(loser, market, 2, 25)
    settle(who, market, event, outcome=1)
    return market, winner, loser


def _disable_stake_guard():
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE predictions_stake DISABLE TRIGGER predictions_stake_guard")


@pytest.mark.srs("FR-PRD-19", "FR-PRD-15", scope="infrastructure")
def test_a_settled_and_a_voided_book_verify_clean_and_the_command_says_so(capsys):
    _settled_pair()
    who, event = admin(), make_event()
    market = new_market(who, event)
    stake(funded(50), market, 1, 20)
    void(who, market)
    assert verify.problems() == []
    call_command("predictions_verify")
    assert "predictions_verify: OK" in capsys.readouterr().out


@pytest.mark.srs("FR-PRD-19", scope="infrastructure")
def test_a_prediction_hold_with_no_stake_is_found_and_the_command_exits_nonzero():
    a = funded(100)
    hold(a, 10, HoldKind.PREDICTION, source=Source("prediction_stake", "PS-ZZZZZZZZ"))
    found = verify.problems()
    assert any("a PREDICTION hold with no stake" in line for line in found), found
    with pytest.raises(CommandError, match="prediction problem"):
        call_command("predictions_verify")


@pytest.mark.srs("FR-PRD-15", "FR-PRD-17", scope="infrastructure")
def test_a_winner_with_no_bonus_a_wrong_bonus_and_a_wrong_state_are_each_found():
    market, winner, loser = _settled_pair()
    _disable_stake_guard()
    first = Stake.objects.filter(participant_id=winner.pk).order_by("id").first()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE predictions_stake DROP CONSTRAINT predictions_stake_bonus_fk")
        cursor.execute(
            "UPDATE predictions_stake SET bonus_amount = bonus_amount - 1 WHERE id = %s", [first.pk]
        )
    assert any("is not the rounded-up" in line for line in verify.problems())
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE predictions_stake SET bonus_entry_id = NULL, bonus_amount = NULL WHERE id = %s",
            [first.pk],
        )
    found = verify.problems()
    assert any("a winning stake and no bonus" in line for line in found), found
    assert any("belongs to 0 stakes" in line for line in found), found  # the bonus entry now has no owner
    lost = Stake.objects.get(participant_id=loser.pk)
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE predictions_stake DISABLE TRIGGER USER")
        cursor.execute("UPDATE predictions_stake SET state = 'RETURNED' WHERE id = %s", [lost.pk])
    found = verify.problems()
    assert any(
        "does not follow the winning outcome" in line or "resolution entry is" in line for line in found
    )
