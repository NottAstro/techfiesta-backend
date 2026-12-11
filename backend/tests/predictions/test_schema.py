"""The predictions schema (4.10 plan section 3): every named CHECK with its NULL variants, the guard triggers
for every role, the composite keys, the exclusion and the privileges. Raw SQL as the owner role, each inside a
savepoint (`sqlstate`); a refused statement leaves the row unchanged."""

from __future__ import annotations

import pytest
from django.db import connection

from apps.core.db.privileges import privilege_problems
from apps.predictions.models import Market, Outcome, Stake
from tests.ledger.helpers import sqlstate
from tests.predictions.helpers import admin, all_immediate, close, funded, make_event, new_market, stake

pytestmark = pytest.mark.django_db

CHECK = "23514"
RESTRICT = "23001"
FOREIGN_KEY = "23503"


@pytest.fixture
def world():
    who, event = admin(), make_event()
    market = new_market(who, event)
    a = funded(500)
    placed = stake(a, market, 1, 30).stake
    return who, event, market, a, placed


def _names(table: str, kind: str) -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname FROM pg_constraint WHERE conrelid = %s::regclass AND contype = %s", [table, kind]
        )
        return {row[0] for row in cursor.fetchall()}


@pytest.mark.srs("FR-PRD-2", "FR-LDG-12", scope="infrastructure")
def test_every_named_constraint_exists_and_the_composite_keys_are_not_deferrable():
    assert _names("predictions_market", "c") == {
        "predictions_market_ref_format",
        "predictions_market_limits",
        "predictions_market_window",
        "predictions_market_text_shape",
        "predictions_market_state_shape",
        "predictions_market_resolution_shape",
    }
    assert _names("predictions_outcome", "c") == {"predictions_outcome_shape"}
    assert _names("predictions_stake", "c") == {
        "predictions_stake_ref_format",
        "predictions_stake_key_format",
        "predictions_stake_amount_range",
        "predictions_stake_state_shape",
        "predictions_stake_bonus_floor",
    }
    assert "predictions_stake_one_outcome" in _names("predictions_stake", "x")
    assert {
        "predictions_market_ref_key",
        "predictions_market_basis_key",
        "predictions_market_mode_key",
    } <= _names("predictions_market", "u")
    assert {
        "predictions_outcome_position_key",
        "predictions_outcome_market_key",
        "predictions_outcome_rate_key",
    } <= _names("predictions_outcome", "u")
    assert {
        "predictions_stake_ref_key",
        "predictions_stake_request_key",
        "predictions_stake_hold_key",
    } <= _names("predictions_stake", "u")
    composite = {
        "predictions_market_winner_fk",
        "predictions_stake_outcome_fk",
        "predictions_stake_basis_fk",
        "predictions_stake_mode_fk",
        "predictions_stake_hold_fk",
        "predictions_stake_hold_row_fk",
        "predictions_stake_resolution_fk",
        "predictions_stake_bonus_fk",
    }
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT conname, condeferrable, confmatchtype FROM pg_constraint WHERE conname = ANY(%s)",
            [sorted(composite)],
        )
        rows = cursor.fetchall()
    assert {r[0] for r in rows} == composite
    assert all(
        not deferrable and match == "s" for _, deferrable, match in rows
    )  # NOT DEFERRABLE, MATCH SIMPLE
    assert privilege_problems() == []  # full DML on the three tables; the entry table still append-only


@pytest.mark.srs("FR-PRD-2", scope="infrastructure")
@pytest.mark.parametrize(
    ("assignment", "code"),
    [
        ("min_stake = 0", CHECK),
        ("max_stake = 1000000001", CHECK),
        ("max_stake = min_stake - 1", CHECK),
        ("closes_at = opens_at", CHECK),
        ("closes_at = '2100-01-01 00:00+00'", CHECK),
        ("question = '  '", CHECK),
        ("description = repeat('x', 2001)", CHECK),
        ("basis_version = 0", CHECK),
        ("state = 'DRAFT'", CHECK),  # OPEN with opened_at set: the DRAFT shape needs it NULL
        ("state = 'BOGUS'", CHECK),
        ("resolution = 'OUTCOME'", CHECK),  # a resolution with no winner, no actor
        ("resolved_at = now()", CHECK),  # a resolved_at without the rest
    ],
)
def test_the_market_checks_refuse_each_bad_row(world, assignment, code):
    """The guard trigger would refuse most of these first, so it is disabled (owner role, rolled back with the
    test): only the CHECK can be the one that refuses."""
    market = world[2]
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE predictions_market DISABLE TRIGGER predictions_market_guard")
    assert sqlstate(f"UPDATE predictions_market SET {assignment} WHERE id = %s", [market.pk]) == code  # noqa: S608
    assert Market.objects.get(pk=market.pk).question == market.question


@pytest.mark.srs("FR-PRD-4", "FR-PRD-13", scope="infrastructure")
def test_the_market_guard_freezes_terms_refuses_delete_and_illegal_moves_for_every_role(world):
    who, event, market, a, placed = world
    assert sqlstate("DELETE FROM predictions_market WHERE id = %s", [market.pk]) == RESTRICT
    assert sqlstate("UPDATE predictions_market SET question = 'x' WHERE id = %s", [market.pk]) == RESTRICT
    assert sqlstate("UPDATE predictions_market SET max_stake = 999 WHERE id = %s", [market.pk]) == RESTRICT
    assert (
        sqlstate("UPDATE predictions_market SET ref = 'PM-ZZZZZZZZ' WHERE id = %s", [market.pk]) == RESTRICT
    )
    assert sqlstate("UPDATE predictions_market SET state = 'SETTLED' WHERE id = %s", [market.pk]) == RESTRICT
    assert sqlstate("UPDATE predictions_market SET state = 'DRAFT' WHERE id = %s", [market.pk]) == RESTRICT
    # A resolution is declared on a CLOSED market only.
    assert (
        sqlstate("UPDATE predictions_market SET resolution = 'VOID' WHERE id = %s", [market.pk]) == RESTRICT
    )
    close(who, market)
    assert (
        sqlstate(
            "UPDATE predictions_market SET closes_at = closes_at + interval '1 day' WHERE id = %s",
            [market.pk],
        )
        == RESTRICT
    )
    # No stake may be ACTIVE when the market completes (FR-PRD-19).
    code = sqlstate(
        "UPDATE predictions_market SET state = 'VOIDED', resolution = 'VOID', "
        "resolved_by_id = created_by_id, resolved_at = now(), "
        "resolution_correlation_id = gen_random_uuid(), resolution_reason = 'r', "
        "completed_at = now() WHERE id = %s",
        [market.pk],
    )
    assert code == RESTRICT
    assert Market.objects.get(pk=market.pk).state == "CLOSED"


@pytest.mark.srs("FR-PRD-4", scope="infrastructure")
def test_the_outcome_guard_allows_changes_only_in_draft_or_a_rate_in_an_unstaked_open_market(world):
    who, event, market, a, placed = world
    one = Outcome.objects.get(market_id=market.pk, position=1)
    assert (
        sqlstate("UPDATE predictions_outcome SET bonus_rate_x100 = 999 WHERE id = %s", [one.pk]) == RESTRICT
    )  # staked
    assert sqlstate("UPDATE predictions_outcome SET label = 'Z' WHERE id = %s", [one.pk]) == RESTRICT
    assert sqlstate("DELETE FROM predictions_outcome WHERE id = %s", [one.pk]) == RESTRICT
    assert (
        sqlstate(
            "INSERT INTO predictions_outcome (market_id, position, label, bonus_rate_x100) "
            "VALUES (%s, 3, 'C', 100)",
            [market.pk],
        )
        == RESTRICT
    )
    other = new_market(who, event)  # OPEN, no stake: a rate may change, a label may not
    two = Outcome.objects.get(market_id=other.pk, position=1)
    assert sqlstate("UPDATE predictions_outcome SET bonus_rate_x100 = 999 WHERE id = %s", [two.pk]) is None
    assert sqlstate("UPDATE predictions_outcome SET label = 'Z' WHERE id = %s", [two.pk]) == RESTRICT
    assert sqlstate("UPDATE predictions_outcome SET bonus_rate_x100 = 0 WHERE id = %s", [two.pk]) == CHECK


@pytest.mark.srs("FR-PRD-13", scope="infrastructure")
def test_the_stake_guard_and_checks_for_every_role(world):
    who, event, market, a, placed = world
    assert sqlstate("UPDATE predictions_stake SET amount = 31 WHERE id = %s", [placed.pk]) == RESTRICT
    assert (
        sqlstate(
            "UPDATE predictions_stake SET participant_id = participant_id + 1 WHERE id = %s", [placed.pk]
        )
        == RESTRICT
    )
    assert (
        sqlstate("UPDATE predictions_stake SET state = 'WON' WHERE id = %s", [placed.pk]) == CHECK
    )  # no entry
    assert (
        sqlstate(
            "UPDATE predictions_stake SET state = 'LOST', resolved_at = now() WHERE id = %s", [placed.pk]
        )
        == CHECK
    )
    assert sqlstate("DELETE FROM predictions_stake WHERE id = %s", [placed.pk]) == RESTRICT
    all_immediate()  # TRUNCATE refuses (55006) while a deferred foreign-key check is pending
    assert sqlstate("TRUNCATE predictions_stake") == RESTRICT
    assert sqlstate("TRUNCATE predictions_market, predictions_outcome, predictions_stake") == RESTRICT
    assert Stake.objects.get(pk=placed.pk).state == "ACTIVE"


@pytest.mark.srs("FR-PRD-4", "FR-PRD-16", scope="infrastructure")
def test_a_stake_keeps_its_markets_basis_and_its_outcomes_rate_by_composite_key(world):
    """With the guard triggers removed (the owner role, rolled back with the test), the composite keys alone
    still refuse a rate or a basis change under a stake."""
    who, event, market, a, placed = world
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE predictions_market DISABLE TRIGGER predictions_market_guard")
        cursor.execute("ALTER TABLE predictions_outcome DISABLE TRIGGER predictions_outcome_guard")
    one = Outcome.objects.get(market_id=market.pk, position=1)
    assert (
        sqlstate("UPDATE predictions_outcome SET bonus_rate_x100 = 999 WHERE id = %s", [one.pk])
        == FOREIGN_KEY
    )
    assert (
        sqlstate("UPDATE predictions_market SET basis_version = 2 WHERE id = %s", [market.pk]) == FOREIGN_KEY
    )
    assert (
        sqlstate("UPDATE predictions_market SET multiple_outcomes = true WHERE id = %s", [market.pk])
        == FOREIGN_KEY
    )


@pytest.mark.srs("FR-PRD-15", scope="infrastructure")
def test_the_stake_state_shape_and_bonus_floor_checks_refuse_each_bad_resolution(world):
    who, event, market, a, placed = world
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute("ALTER TABLE predictions_stake DISABLE TRIGGER predictions_stake_guard")
    bad = [
        "state = 'ACTIVE', resolved_at = now()",  # an ACTIVE stake with a resolution time
        "state = 'RETURNED', resolved_at = now(), bonus_amount = 5",  # a bonus on a RETURNED stake
        "state = 'BOGUS'",
        "bonus_amount = 0",  # a bonus on an ACTIVE stake
        "request_key = 'short'",
        "amount = 0",
        "bonus_rate_x100 = 10001",
    ]
    for assignment in bad:
        statement = f"UPDATE predictions_stake SET {assignment} WHERE id = %s"  # noqa: S608
        assert sqlstate(statement, [placed.pk]) == CHECK, assignment
