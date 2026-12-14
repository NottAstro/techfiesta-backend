# ruff: noqa: S608  (fixed SQL text)
"""The request tables' database layer, probed with raw SQL (4.4b plan section 4; AJ-3, AJ-5, AJ-11, M-1).

Each probe plants one row that violates exactly one rule, as the owner role in a savepoint, and asserts the
NAME of the constraint that refused it (a removed rule therefore fails its probe). PostgreSQL evaluates CHECKs
in alphabetical order, so a probe that breaks two says which comes first. A probe that unexpectedly succeeds
keeps its row (a savepoint does not undo a success), so the valid inserts come last in their tests. A
varchar probe must fit its column, or PostgreSQL answers 22001 before any CHECK runs."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.ledger import keys
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import admin, manager
from tests.ledger.helpers import all_immediate, credit, make_participant, sqlstate

pytestmark = pytest.mark.django_db

RESTRICT_VIOLATION = "23001"
ADJ, REV = "ledger_adjustmentrequest", "ledger_reversalrequest"
NOW = timezone.now()


def _refusal(statement: str, params=()) -> str | None:
    """The name of the constraint that refused the statement, or None when it was accepted."""
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        diag = getattr(exc.__cause__, "diag", None)
        return getattr(diag, "constraint_name", None) or getattr(exc.__cause__, "sqlstate", None)
    return None


@pytest.fixture
def world():
    """A participant with a 50-coin entry `e` and a 7-coin entry `f`; another with a 50-coin entry `qe`;
    a Coin Manager and an Admin."""
    p, q = make_participant(), make_participant()
    e = credit(p, 50, EntryType.WINNER_REWARD)
    f = credit(p, 7, EntryType.WINNER_REWARD)
    qe = credit(q, 50, EntryType.WINNER_REWARD)
    return {"p": p, "q": q, "e": e, "f": f, "qe": qe, "cm": manager(), "boss": admin()}


def _common(w, **override) -> dict:
    values = {
        "ref": keys.new_ref("AJ-"),
        "participant_id": w["p"].pk,
        "amount": 50,
        "reason": "Goodwill",
        "state": "PENDING_APPROVAL",
        "approval_required": True,
        "settings_version": 1,
        "requested_by_id": w["cm"].pk,
        "requested_role": "COIN_MANAGER",
        "request_key": "key-" + uuid.uuid4().hex[:16],
        "request_hash": "0" * 64,
        "correlation_id": str(uuid.uuid4()),
        "decided_by_id": None,
        "decided_at": None,
        "decision_reason": "",
        "applied_entry_id": None,
    }
    values.update(override)
    return values


def _adj(w, **override) -> dict:
    values = {**_common(w), "kind": "MANUAL_CREDIT", "direction": None, "linked_entry_id": None}
    values["threshold_seen"] = None
    values.update(override)
    return values


def _rev(w, **override) -> dict:
    values = {**_common(w, ref=keys.new_ref("RV-")), "target_entry_id": w["e"].id}
    values.update(override)
    return values


def _insert(table: str, values: dict) -> str | None:
    columns = ", ".join([*values, "created_at"])
    marks = ", ".join(["%s"] * len(values) + ["now()"])
    return _refusal(f"INSERT INTO {table} ({columns}) VALUES ({marks})", list(values.values()))


def _applied(w, **override) -> dict:
    """The columns of a request that was applied at once, by an Admin, for the 50-coin entry `e`."""
    values = {
        "state": "APPLIED",
        "approval_required": False,
        "requested_by_id": w["boss"].pk,
        "requested_role": "ADMIN",
        "decided_at": NOW,
        "applied_entry_id": w["e"].id,
    }
    values.update(override)
    return values


def _rejected(w, **override) -> dict:
    values = {
        "state": "REJECTED",
        "decided_by_id": w["boss"].pk,
        "decided_at": NOW,
        "decision_reason": "No",
    }
    values.update(override)
    return values


# --- CHECKs ---------------------------------------------------------------------------------------


@pytest.mark.srs("FR-LDG-16", "FR-LDG-13", scope="infrastructure")
def test_each_adjustment_check_refuses_its_probe_by_name_including_the_null_variants(world):
    """Mutation (expected, not yet run): dropping any one CHECK fails its own line below."""
    w = world
    e = w["e"].id
    probes = {
        "ledger_adjreq_amount_range": [{"amount": 0}, {"amount": 10**9 + 1}, {"amount": -5}],
        "ledger_adjreq_kind_shape": [
            {"kind": "BOGUS"},
            {"kind": "ADJUSTMENT"},  # NULL variant: an ADJUSTMENT with no direction and no link
            {"kind": "ADJUSTMENT", "direction": "CREDIT"},  # NULL variant: no link
            {"kind": "ADJUSTMENT", "direction": "UP", "linked_entry_id": e},
            {"kind": "ADJUSTMENT", "linked_entry_id": e},  # NULL variant: no direction
            {"direction": "CREDIT"},  # a manual credit has none
            {"linked_entry_id": e},
        ],
        "ledger_adjreq_approval_rule": [
            {"requested_role": "ADMIN"},  # an Admin never waits
            {"requested_role": "VOLUNTEER"},
            {"threshold_seen": -1},
            {"threshold_seen": 10**9 + 1, "approval_required": False, **_applied(w)},
            # NULL variant: a Coin Manager with the threshold unset must wait, however the row says otherwise
            {"approval_required": False, "state": "APPLIED", "applied_entry_id": e, "decided_at": NOW},
            # a Coin Manager at the threshold waits for nothing, but one above it must wait
            {
                "threshold_seen": 10,
                "amount": 50,
                "approval_required": False,
                **_applied(w, requested_by_id=w["cm"].pk, requested_role="COIN_MANAGER"),
            },
        ],
        "ledger_adjreq_state_shape": [
            {"state": "BOGUS"},
            {"decided_at": NOW},  # a waiting request with a decision time
            {**_rejected(w), "decided_by_id": None},  # NULL variant: rejected by nobody
            {**_rejected(w), "decided_by_id": w["cm"].pk},  # rejected by the requester
            {**_rejected(w), "decision_reason": ""},
            {**_rejected(w), "state": "CANCELLED"},  # cancelled by someone other than the requester
            {**_rejected(w), "state": "CANCELLED", "decided_by_id": w["cm"].pk, "decision_reason": "  "},
            {"state": "APPLIED", "decided_at": NOW, "decided_by_id": w["boss"].pk},  # applied with no entry
            {
                "state": "APPLIED",
                "applied_entry_id": e,
                "decided_at": NOW,
                "decided_by_id": None,
            },  # NULL variant
            {
                "state": "APPLIED",
                "applied_entry_id": e,
                "decided_at": NOW,
                "decided_by_id": w["cm"].pk,
            },  # self
            {**_applied(w), "decided_at": None},  # NULL variant: applied at no time
            {**_applied(w), "decision_reason": "x"},
        ],
        "ledger_adjreq_ref_format": [{"ref": "AJ-I0000000"}, {"ref": "XX-00000000"}, {"ref": "AJ-0000000a"}],
        "ledger_adjreq_key_format": [
            {"request_key": "abc"},
            {"request_key": "has a space"},
            {"request_hash": "G" * 64},
            {"request_hash": "a" * 63},
            {"request_hash": "A" * 64},
        ],
        "ledger_adjreq_text_shape": [
            {"reason": "   "},
            {"reason": ""},
            {"reason": "x" * 2001},
            {**_rejected(w), "decision_reason": "x" * 2001},
        ],
    }
    for name, overrides in probes.items():
        for override in overrides:
            assert _insert(ADJ, _adj(w, **override)) == name, (name, override)
    assert _insert(ADJ, _adj(w)) is None  # the valid pending row
    assert _insert(ADJ, _adj(w, **_applied(w, applied_entry_id=w["f"].id, amount=7))) is None
    assert _insert(ADJ, _adj(w, **_rejected(w))) is None


@pytest.mark.srs("FR-LDG-17", "FR-LDG-14", scope="infrastructure")
def test_each_reversal_check_refuses_its_probe_by_name_including_the_null_variants(world):
    w = world
    e = w["e"].id
    probes = {
        "ledger_revreq_amount_range": [{"amount": 0}, {"amount": 10**9 + 1}],
        "ledger_revreq_approval_rule": [
            {"requested_role": "ADMIN"},  # an Admin's reversal never waits
            {"requested_role": "VOLUNTEER"},
            {"requested_by_id": None, "requested_role": "COIN_MANAGER"},  # H-c: NULL requester is SYSTEM only
            {
                "requested_role": "SYSTEM",
                "requested_by_id": w["cm"].pk,
                "approval_required": False,
                "state": "APPLIED",
                "applied_entry_id": e,
                "decided_at": NOW,
            },
            {"requested_role": "SYSTEM", "requested_by_id": None, "approval_required": True},
            # a Coin Manager's reversal always waits, whatever the amount: no threshold branch exists
            {"approval_required": False, "state": "APPLIED", "applied_entry_id": e, "decided_at": NOW},
        ],
        "ledger_revreq_state_shape": [
            {"state": "BOGUS"},
            {**_rejected(w), "decided_by_id": None},
            {**_rejected(w), "decided_by_id": w["cm"].pk},
            {**_rejected(w), "state": "CANCELLED"},
            {"state": "APPLIED", "decided_at": NOW, "decided_by_id": w["boss"].pk},
            {"state": "APPLIED", "applied_entry_id": e, "decided_at": NOW, "decided_by_id": w["cm"].pk},
            {**_applied(w), "decided_at": None},
        ],
        "ledger_revreq_ref_format": [{"ref": "AJ-00000000"}, {"ref": "RV-I0000000"}],
        "ledger_revreq_key_format": [{"request_key": "abc"}, {"request_hash": "G" * 64}],
        "ledger_revreq_text_shape": [{"reason": "  "}, {"reason": "x" * 2001}],
    }
    for name, overrides in probes.items():
        for override in overrides:
            assert _insert(REV, _rev(w, **override)) == name, (name, override)
    assert _insert(REV, _rev(w)) is None
    # H-c: valid SYSTEM-authored applied reversal (no requester, no decider, approval_required False).
    assert (
        _insert(
            REV,
            _rev(
                w,
                target_entry_id=w["f"].id,
                requested_by_id=None,
                requested_role="SYSTEM",
                approval_required=False,
                state="APPLIED",
                applied_entry_id=w["f"].id,
                decided_by_id=None,
                decided_at=NOW,
                amount=7,
            ),
        )
        is None
    )


# --- Unique keys and the partial indexes ----------------------------------------------------------


@pytest.mark.srs("FR-LDG-16", "FR-LDG-17", "AJ-12", scope="infrastructure")
def test_every_unique_key_refuses_by_name_and_a_null_applied_entry_is_not_a_duplicate(world):
    w = world
    first = _adj(w)
    assert _insert(ADJ, first) is None
    assert _insert(ADJ, _adj(w, ref=first["ref"])) == "ledger_adjreq_ref_key"
    assert _insert(ADJ, _adj(w, request_key=first["request_key"])) == "ledger_adjreq_request_key"
    other = _adj(w, requested_by_id=w["boss"].pk, requested_role="ADMIN", approval_required=False)
    other.update(state="APPLIED", decided_at=NOW, applied_entry_id=w["e"].id)
    assert _insert(ADJ, {**other, "request_key": first["request_key"]}) is None  # keys are per requester
    # Two waiting rows have a NULL applied entry: the partial unique index does not see them (review M-1).
    assert _insert(ADJ, _adj(w)) is None
    # Two applied rows naming one entry are refused by the partial index.
    again = _adj(w, **_applied(w))
    assert _insert(ADJ, again) == "ledger_adjreq_applied_key"
    assert _insert(ADJ, _adj(w, **_applied(w, applied_entry_id=w["f"].id, amount=7))) is None

    reversal = _rev(w)
    assert _insert(REV, reversal) is None
    assert _insert(REV, _rev(w, ref=reversal["ref"], target_entry_id=w["f"].id, amount=7)) == (
        "ledger_revreq_ref_key"
    )
    assert _insert(
        REV, _rev(w, request_key=reversal["request_key"], target_entry_id=w["f"].id, amount=7)
    ) == ("ledger_revreq_request_key")
    # H-c: duplicate SYSTEM request_key refused by partial unique index.
    sys_key = f"sys-{uuid.uuid4().hex[:16]}"
    assert (
        _insert(
            REV,
            _rev(
                w,
                request_key=sys_key,
                requested_by_id=None,
                requested_role="SYSTEM",
                approval_required=False,
                state="APPLIED",
                applied_entry_id=w["f"].id,
                decided_by_id=None,
                decided_at=NOW,
                target_entry_id=w["f"].id,
                amount=7,
            ),
        )
        is None
    )
    assert _insert(
        REV,
        _rev(
            w,
            request_key=sys_key,
            participant_id=w["q"].pk,
            requested_by_id=None,
            requested_role="SYSTEM",
            approval_required=False,
            state="APPLIED",
            applied_entry_id=w["qe"].id,
            decided_by_id=None,
            decided_at=NOW,
            target_entry_id=w["qe"].id,
            amount=50,
        ),
    ) == ("ledger_revreq_system_request_key")


@pytest.mark.srs("FR-LDG-17", scope="infrastructure")
def test_at_most_one_open_or_applied_reversal_request_per_target_and_a_closed_one_frees_it(world):
    """AJ-11. Mutation (expected, not yet run): dropping the partial unique index lets two Coin Managers each
    hold a request to reverse the same entry."""
    w = world
    assert _insert(REV, _rev(w)) is None
    assert _insert(REV, _rev(w)) == "ledger_revreq_one_open"  # a second waiting request
    # An applied row for the same target is refused by the unique index at insert, before its keys.
    assert _insert(REV, _rev(w, **_applied(w, applied_entry_id=w["e"].id))) == "ledger_revreq_one_open"
    assert _insert(REV, _rev(w, **_rejected(w))) is None  # a rejected one does not hold the target
    assert _insert(REV, _rev(w, **_rejected(w), target_entry_id=w["e"].id)) is None
    assert _insert(REV, _rev(w, target_entry_id=w["f"].id, amount=7)) is None  # another target is free


@pytest.mark.srs("FR-LDG-16", "FR-LDG-17", scope="infrastructure")
def test_the_applied_entry_and_the_open_request_indexes_are_partial_unique_indexes(world):
    """Review M-1: `UNIQUE (applied_entry_id) WHERE applied_entry_id IS NOT NULL`, so setting the column on
    approval is a non-key update (`FOR NO KEY UPDATE`). Mutation (expected, not yet run): a plain unique
    constraint has no predicate and fails the first assertion."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.relname, i.indisunique, pg_get_expr(i.indpred, i.indrelid) FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relname = ANY(%s)",
            [
                [
                    "ledger_adjreq_applied_key",
                    "ledger_revreq_applied_key",
                    "ledger_revreq_one_open",
                    "ledger_adjreq_pending_idx",
                    "ledger_revreq_pending_idx",
                ]
            ],
        )
        found = {name: (unique, predicate) for name, unique, predicate in cursor.fetchall()}
    assert set(found) == {
        "ledger_adjreq_applied_key",
        "ledger_revreq_applied_key",
        "ledger_revreq_one_open",
        "ledger_adjreq_pending_idx",
        "ledger_revreq_pending_idx",
    }
    for name in ("ledger_adjreq_applied_key", "ledger_revreq_applied_key"):
        unique, predicate = found[name]
        assert unique is True and "applied_entry_id IS NOT NULL" in predicate, (name, predicate)
    unique, predicate = found["ledger_revreq_one_open"]
    assert unique is True and "PENDING_APPROVAL" in predicate and "APPLIED" in predicate
    for name in ("ledger_adjreq_pending_idx", "ledger_revreq_pending_idx"):
        assert found[name][0] is False and "PENDING_APPROVAL" in found[name][1]


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_every_constraint_and_trigger_the_plan_names_exists_and_the_composite_keys_are_not_deferrable():
    expected = {
        ADJ: {
            "ledger_adjreq_kind_shape",
            "ledger_adjreq_amount_range",
            "ledger_adjreq_text_shape",
            "ledger_adjreq_approval_rule",
            "ledger_adjreq_state_shape",
            "ledger_adjreq_ref_format",
            "ledger_adjreq_key_format",
            "ledger_adjreq_ref_key",
            "ledger_adjreq_request_key",
            "ledger_adjreq_linked_fk",
            "ledger_adjreq_applied_fk",
        },
        REV: {
            "ledger_revreq_amount_range",
            "ledger_revreq_text_shape",
            "ledger_revreq_approval_rule",
            "ledger_revreq_state_shape",
            "ledger_revreq_ref_format",
            "ledger_revreq_key_format",
            "ledger_revreq_ref_key",
            "ledger_revreq_request_key",
            "ledger_revreq_target_fk",
            "ledger_revreq_magnitude_fk",
            "ledger_revreq_applied_fk",
        },
    }
    with connection.cursor() as cursor:
        for table, names in expected.items():
            cursor.execute(
                "SELECT conname, condeferrable FROM pg_constraint WHERE conrelid = %s::regclass", [table]
            )
            found = dict(cursor.fetchall())
            assert names <= set(found), (table, names - set(found))
            assert all(found[name] is False for name in names if name.endswith("_fk")), table  # TD-41 (a)
            cursor.execute(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = %s::regclass AND NOT tgisinternal", [table]
            )
            assert {name for (name,) in cursor.fetchall()} == {
                "ledger_request_guard",
                "ledger_request_no_truncate",
            }


# --- Composite foreign keys (ledger.0004) ---------------------------------------------------------


@pytest.mark.srs("FR-LDG-14", "FR-LDG-17", scope="infrastructure")
def test_the_composite_keys_refuse_another_participants_entry_a_wrong_amount_and_a_wrong_magnitude(world):
    w = world
    link = {"kind": "ADJUSTMENT", "direction": "CREDIT"}
    assert _insert(ADJ, _adj(w, **link, linked_entry_id=w["qe"].id)) == "ledger_adjreq_linked_fk"
    assert _insert(ADJ, _adj(w, **_applied(w, applied_entry_id=w["qe"].id))) == "ledger_adjreq_applied_fk"
    assert _insert(ADJ, _adj(w, **_applied(w, amount=49))) == "ledger_adjreq_applied_fk"  # amount differs
    assert _insert(REV, _rev(w, target_entry_id=w["qe"].id)) == "ledger_revreq_target_fk"
    assert _insert(REV, _rev(w, amount=49)) == "ledger_revreq_magnitude_fk"  # not the target's magnitude
    assert _insert(REV, _rev(w, **_applied(w, applied_entry_id=w["f"].id))) == "ledger_revreq_applied_fk"
    # Valid links pass; a NULL link and a NULL applied entry are not checked (MATCH SIMPLE).
    assert _insert(ADJ, _adj(w, **link, linked_entry_id=w["e"].id)) is None
    assert _insert(ADJ, _adj(w)) is None
    assert _insert(REV, _rev(w)) is None


# --- The guard trigger ----------------------------------------------------------------------------


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
@pytest.mark.parametrize("table", [ADJ, REV])
def test_a_request_changes_once_only_its_decision_columns_and_is_never_deleted_or_truncated(world, table):
    """AJ-3. The trigger binds every role, the owner included. Mutation (expected, not yet run): dropping it
    lets a decided request be decided again, or its amount change."""
    w = world
    values = _adj(w) if table == ADJ else _rev(w)
    assert _insert(table, values) is None
    all_immediate()  # TRUNCATE refuses while a deferred foreign-key check is pending
    ref = values["ref"]
    decide = (
        f"UPDATE {table} SET state = 'REJECTED', decided_by_id = %s, decided_at = now(), "
        "decision_reason = 'No' WHERE ref = %s"
    )
    for statement, params in (
        (f"UPDATE {table} SET amount = 49 WHERE ref = %s", [ref]),
        (f"UPDATE {table} SET reason = 'Edited' WHERE ref = %s", [ref]),
        (f"UPDATE {table} SET decision_reason = 'Early' WHERE ref = %s", [ref]),  # no state change
        (f"UPDATE {table} SET requested_by_id = %s WHERE ref = %s", [w["boss"].pk, ref]),
        (f"UPDATE {table} SET participant_id = %s WHERE ref = %s", [w["q"].pk, ref]),
        (f"DELETE FROM {table} WHERE ref = %s", [ref]),
        (f"TRUNCATE {table}", []),
    ):
        assert sqlstate(statement, params) == RESTRICT_VIOLATION, statement
    assert sqlstate(decide, [w["boss"].pk, ref]) is None  # the one allowed change
    for statement, params in (
        (decide, [w["boss"].pk, ref]),  # decided again
        (f"UPDATE {table} SET state = 'CANCELLED', decided_by_id = %s WHERE ref = %s", [w["cm"].pk, ref]),
        (f"UPDATE {table} SET state = 'PENDING_APPROVAL' WHERE ref = %s", [ref]),
        (f"UPDATE {table} SET decision_reason = 'Edited' WHERE ref = %s", [ref]),
        (f"DELETE FROM {table} WHERE ref = %s", [ref]),
    ):
        assert sqlstate(statement, params) == RESTRICT_VIOLATION, statement


@pytest.mark.srs("FR-LDG-16", scope="infrastructure")
def test_a_waiting_request_can_be_applied_by_a_decision_update_that_names_its_entry(world):
    """The approval's UPDATE: state, decider, time, note and applied entry change together, and the composite
    key checks the entry's participant and amount in the same statement."""
    w = world
    values = _adj(w)
    assert _insert(ADJ, values) is None
    approve = (
        f"UPDATE {ADJ} SET state = 'APPLIED', decided_by_id = %s, decided_at = now(), decision_reason = '', "
        "applied_entry_id = %s WHERE ref = %s"
    )
    foreign_key_violation = "23503"  # the composite key (7 coins, not 50) refuses the entry
    assert sqlstate(approve, [w["boss"].pk, w["f"].id, values["ref"]]) == foreign_key_violation
    assert sqlstate(approve, [w["boss"].pk, w["e"].id, values["ref"]]) is None
