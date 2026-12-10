# ruff: noqa: S608, S311  (fixed SQL text; seeded generators, not cryptography)
"""The ledger's database layer, probed with raw SQL (4.4a plan sections 4 and 12; LG-3, LG-4, LG-5, LG-6).

Each probe plants one row that violates exactly one rule, as the owner role in a savepoint, and asserts
the NAME
of the constraint that refused it (a removed rule therefore fails its probe). PostgreSQL evaluates CHECKs in
alphabetical order, so a probe that breaks two says which comes first. A probe that unexpectedly succeeds
keeps
its row (a savepoint does not undo a success), so the one valid insert comes last in its test."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.ledger import keys, verify
from apps.ledger.models import Balance, Hold, LedgerEntry
from apps.ledger.types import HoldKind
from tests.ledger.helpers import cid, credit, hold, make_participant, make_staff, posting, sqlstate

pytestmark = pytest.mark.django_db

RESTRICT_VIOLATION = "23001"


def _refusal(statement: str, params=()) -> str | None:
    """The name of the constraint that refused the statement, or None when it was accepted."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        diag = getattr(exc.__cause__, "diag", None)
        return getattr(diag, "constraint_name", None) or getattr(exc.__cause__, "sqlstate", None)
    return None


def _next_entry(participant, **override):
    """Columns of a valid QUEST_REWARD +10 entry that continues the participant's chain, with `override`."""
    head = LedgerEntry.objects.filter(participant=participant).order_by("-seq").first()
    unique = uuid.uuid4().hex[:8]
    values = {
        "ref": keys.new_ref(keys.ENTRY_PREFIX),
        "participant_id": participant.pk,
        "seq": head.seq + 1,
        "prev_seq": head.seq,
        "type": "QUEST_REWARD",
        "direction": None,
        "amount": 10,
        "shortfall": 0,
        "balance_effect": 10,
        "held_effect": 0,
        "abs_effect": 10,
        "balance_after": head.balance_after + 10,
        "held_after": head.held_after,
        "prev_balance_after": head.balance_after,
        "prev_held_after": head.held_after,
        "idempotency_key": f"QUEST_REWARD:probe:p{unique}:{participant.pk}",
        "correlation_id": str(uuid.uuid4()),
        "source_type": "probe",
        "source_id": f"p{unique}",
        "actor_type": "SYSTEM",
        "actor_id": None,
        "reason": "",
        "linked_entry_id": None,
        "reverses_id": None,
        "settings_version": 1,
    }
    values.update(override)
    return values


def _insert(values: dict) -> str | None:
    columns = ", ".join([*values, "created_at"])
    marks = ", ".join(["%s"] * len(values) + ["now()"])
    return _refusal(f"INSERT INTO ledger_ledgerentry ({columns}) VALUES ({marks})", list(values.values()))


@pytest.fixture
def account():
    participant = make_participant()
    credit(participant, 100)
    return participant


@pytest.mark.srs("FR-LDG-4", "FR-LDG-10", "FR-LDG-11", scope="infrastructure")
def test_each_check_refuses_its_probe_by_name(account):
    """Mutation (expected, not yet run): dropping any one CHECK fails its own line below."""
    first = LedgerEntry.objects.get(participant=account, seq=1)
    staff = make_staff()
    probes = {
        "ledger_entry_effects": [
            {"type": "BOGUS"},
            {"direction": "CREDIT"},  # a direction on a type that has none
            {
                "type": "REVERSAL",
                "direction": None,
                "reason": "x",
                "linked_entry_id": first.pk,
                "reverses_id": first.pk,
            },
            {
                "balance_effect": 11,
                "abs_effect": 11,
                "balance_after": 111,
            },  # an effect that is not the amount
        ],
        "ledger_entry_direction_valid": [{"direction": "UP"}],
        "ledger_entry_chain_shape": [
            {"prev_seq": None},  # NULL-variant: seq 2 with no predecessor
            {"prev_balance_after": None},
            {"prev_held_after": None},
            {"prev_balance_after": 99},  # not balance_after - effect
            {
                "seq": 1,
                "prev_seq": None,
                "prev_balance_after": None,
                "prev_held_after": None,
            },  # balance_after 110
        ],
        "ledger_entry_balance_bounds": [
            {
                "type": "CHALLENGE_ACCEPT_FEE",
                "amount": 500,
                "balance_effect": -500,
                "abs_effect": 500,
                "balance_after": -400,
            },
            {
                "type": "REDEMPTION_HOLD",
                "amount": 500,
                "balance_effect": 0,
                "held_effect": 500,
                "abs_effect": 0,
                "balance_after": 100,
                "held_after": 500,
            },
        ],
        "ledger_entry_shortfall_exhausts": [
            {
                "type": "REVERSAL",
                "direction": "DEBIT",
                "amount": 10,
                "shortfall": 5,
                "balance_effect": -5,
                "abs_effect": 5,
                "balance_after": 95,
                "reason": "x",
                "linked_entry_id": first.pk,
                "reverses_id": first.pk,
            }
        ],
        "ledger_entry_amount_range": [
            {"amount": 0, "balance_effect": 0, "abs_effect": 0, "balance_after": 100}
        ],
        "ledger_entry_abs_effect": [{"abs_effect": 11}],
        "ledger_entry_key_format": [{"idempotency_key": "bad key"}],
        "ledger_entry_ref_format": [{"ref": "tx-xxxx"}],
        "ledger_entry_source_format": [{"source_id": "has space"}],
        "ledger_entry_actor_shape": [
            {"actor_id": staff.pk},
            {"actor_type": "STAFF"},
            {"actor_type": "ROBOT"},
        ],
        "ledger_entry_reason_shape": [{"type": "MANUAL_CREDIT"}],  # a manual credit with no reason
        "ledger_entry_linked_shape": [{"linked_entry_id": first.pk}],
        "ledger_entry_reverses_shape": [{"reverses_id": first.pk}],
    }
    for name, overrides in probes.items():
        for override in overrides:
            assert _insert(_next_entry(account, **override)) == name, (name, override)
    assert LedgerEntry.objects.filter(participant=account).count() == 1  # every probe left nothing behind
    assert (
        _insert(_next_entry(account)) is None
    )  # the unmodified row is valid, so each probe failed on its own
    assert Balance.objects.get(pk=account.pk).last_seq == 1  # (the cache is the engine's, not this insert's)


@pytest.mark.srs("FR-DATA-5", "FR-DATA-7", scope="infrastructure")
def test_each_unique_key_and_composite_key_refuses_its_probe_by_name(account):
    first = LedgerEntry.objects.get(participant=account, seq=1)
    probes = {
        "ledger_entry_ref_key": {"ref": first.ref},
        "ledger_entry_idempotency_key": {"idempotency_key": first.idempotency_key},
        # a forked history: seq 1 again, with balances that satisfy the shape CHECK
        "ledger_entry_seq_key": {
            "seq": 1,
            "prev_seq": None,
            "prev_balance_after": None,
            "prev_held_after": None,
            "balance_after": 10,
            "held_after": 0,
        },
        # a wrong predecessor: the shape CHECK holds, but no entry (participant, 1, 105, 0) exists
        "ledger_entry_chain_fk": {"prev_balance_after": 105, "balance_after": 115},
    }
    for name, override in probes.items():
        assert _insert(_next_entry(account, **override)) == name, name
    # a foreign participant's entry cannot be linked (composite `ledger_entry_linked_fk`)
    other = make_participant()
    credit(other, 5)
    foreign = LedgerEntry.objects.get(participant=other, seq=1)
    assert (
        _insert(
            _next_entry(
                account, type="ADJUSTMENT", direction="CREDIT", reason="x", linked_entry_id=foreign.pk
            )
        )
        == "ledger_entry_linked_fk"
    )
    assert LedgerEntry.objects.filter(participant=account).count() == 1


@pytest.mark.srs("FR-LDG-19", "FR-LDG-20", scope="infrastructure")
def test_a_second_resolution_of_one_hold_entry_is_refused_by_the_unique_index(account):
    first, second = hold(account, 10, HoldKind.REDEMPTION), hold(account, 10, HoldKind.REDEMPTION)
    with posting([account]) as session:
        session.settle(hold_id=first.id, correlation_id=cid())
    # a second settlement-shaped entry for the same hold entry: every CHECK and key holds except one
    again = _next_entry(
        account,
        type="REDEMPTION_DEBIT",
        amount=10,
        balance_effect=-10,
        held_effect=-10,
        abs_effect=10,
        linked_entry_id=first.hold_entry_id,
    )
    head = LedgerEntry.objects.filter(participant=account).order_by("-seq").first()
    again.update(balance_after=head.balance_after - 10, held_after=head.held_after - 10)
    assert head.held_after == 10 and second.id
    assert _insert(again) == "ledger_entry_one_resolution"


def _insert_hold(participant, entry_id, **override) -> str | None:
    values = {
        "ref": keys.new_ref(keys.HOLD_PREFIX),
        "participant_id": participant.pk,
        "kind": "REDEMPTION",
        "amount": 10,
        "state": "ACTIVE",
        "hold_entry_id": entry_id,
        "source_type": "probe",
        "source_id": f"h{uuid.uuid4().hex[:8]}",
    }
    values.update(override)
    expires = values.pop("expires_sql", "now() + interval '1 hour'")
    columns = ", ".join([*values, "expires_at", "created_at"])
    marks = ", ".join(["%s"] * len(values) + [expires, "now()"])
    return _refusal(f"INSERT INTO ledger_hold ({columns}) VALUES ({marks})", list(values.values()))


@pytest.mark.srs("FR-LDG-19", "FR-DATA-8", scope="infrastructure")
def test_hold_constraints_and_the_hold_guard(account):
    placed = hold(account, 10, HoldKind.REDEMPTION)
    plain_credit = LedgerEntry.objects.get(participant=account, seq=1)  # amount 100: not a hold entry
    # a hold amount that differs from its entry's: the composite `ledger_hold_entry_fk`
    assert _insert_hold(account, plain_credit.pk, amount=9) == "ledger_hold_entry_fk"
    # a REDEMPTION hold needs an expiry after its creation; a PREDICTION hold must not have one
    assert (
        _insert_hold(account, plain_credit.pk, amount=100, expires_sql="NULL") == "ledger_hold_expiry_by_kind"
    )
    assert (
        _insert_hold(account, plain_credit.pk, amount=100, kind="PREDICTION") == "ledger_hold_expiry_by_kind"
    )
    # (an unknown kind also fails `ledger_hold_kind_valid`; PostgreSQL reports the alphabetically first)
    assert _insert_hold(account, plain_credit.pk, amount=100, kind="BOGUS") == "ledger_hold_expiry_by_kind"
    # one hold per hold entry, and one per source
    assert _insert_hold(account, placed.hold_entry_id) == "ledger_hold_entry_key"
    assert (
        _insert_hold(account, plain_credit.pk, amount=100, source_id=placed.source_id)
        == "ledger_hold_source_key"
    )
    # the guard: nothing but ACTIVE -> SETTLED or RELEASED, and never a delete
    assert sqlstate("UPDATE ledger_hold SET amount = 11 WHERE id = %s", [placed.id]) == RESTRICT_VIOLATION
    assert (
        sqlstate("UPDATE ledger_hold SET expires_at = now() WHERE id = %s", [placed.id]) == RESTRICT_VIOLATION
    )
    assert sqlstate("DELETE FROM ledger_hold WHERE id = %s", [placed.id]) == RESTRICT_VIOLATION
    # a state change with no resolution entry passes the guard and fails the shape CHECK
    assert (
        _refusal("UPDATE ledger_hold SET state = 'SETTLED', resolved_at = now() WHERE id = %s", [placed.id])
        == "ledger_hold_resolution_shape"
    )
    assert Hold.objects.get(pk=placed.id).state == "ACTIVE"


@pytest.mark.srs("FR-LDG-2", "FR-LDG-9", scope="infrastructure")
def test_balance_row_constraints_and_the_null_safe_guard(account):
    pk = account.pk
    # the cache must equal a real ledger state: (participant, last_seq, balance, held) is an entry (head FK)
    assert (
        _refusal("UPDATE ledger_balance SET balance = 999, last_seq = 2 WHERE participant_id = %s", [pk])
        == "ledger_balance_head_fk"
    )
    # NULL-safe guard: a move to NULL, no move and a move backwards are all refused (restrict_violation)
    assert (
        sqlstate("UPDATE ledger_balance SET last_seq = NULL WHERE participant_id = %s", [pk])
        == RESTRICT_VIOLATION
    )
    assert (
        sqlstate("UPDATE ledger_balance SET updated_at = now() WHERE participant_id = %s", [pk])
        == RESTRICT_VIOLATION
    )
    assert (
        sqlstate(
            "UPDATE ledger_balance SET participant_id = participant_id + 1 WHERE participant_id = %s", [pk]
        )
        == RESTRICT_VIOLATION
    )
    assert (
        _refusal("UPDATE ledger_balance SET balance = -1, last_seq = 2 WHERE participant_id = %s", [pk])
        == "ledger_balance_bounds"
    )
    assert Balance.objects.get(pk=pk).balance == 100


@pytest.mark.srs("FR-LDG-4", scope="infrastructure")
def test_verify_flags_a_hold_whose_entry_is_of_the_wrong_kind(account):
    """The database does not tie a hold row to a hold-type entry (Lows, LG-4); `verify` does. Planted as the
    owner role: a REDEMPTION hold row on the plain credit entry (amount matches, so every key accepts it)."""
    credit_entry = LedgerEntry.objects.get(participant=account, seq=1)
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO ledger_hold (ref, participant_id, kind, amount, state, hold_entry_id, source_type,"
            " source_id, expires_at, created_at) VALUES ('HD-EEEEEEEE', %s, 'REDEMPTION', 100, 'ACTIVE', %s,"
            " 'probe', 'planted', now() + interval '1 hour', now())",
            [account.pk, credit_entry.pk],
        )
    found = verify.problems([account.pk])
    assert any("not a REDEMPTION hold entry" in line for line in found)
    assert any("differs from the active holds" in line for line in found)
