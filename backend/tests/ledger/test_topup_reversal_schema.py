# ruff: noqa: S608  (fixed SQL text)
"""Schema, trigger and migration tests for `ledger.0009_topup_reversal_evidence` (4.11a2 §C.2; TD-42)."""

from __future__ import annotations

import importlib
import uuid
from types import SimpleNamespace

import pytest
from django.db import DatabaseError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.core.db.privileges import privilege_problems
from apps.ledger import keys
from apps.ledger.types import EntryType
from tests.ledger.correction_helpers import admin, manager, restore_leaf
from tests.ledger.helpers import all_immediate, credit, make_participant, sqlstate

pytestmark = pytest.mark.django_db

REV = "ledger_reversalrequest"
RESTRICT_VIOLATION = "23001"
PY_REF = "PY-23456789"
NOW = timezone.now()


def _refusal(statement: str, params=()) -> str | None:
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement, params)
    except DatabaseError as exc:
        diag = getattr(exc.__cause__, "diag", None)
        return getattr(diag, "constraint_name", None) or getattr(exc.__cause__, "sqlstate", None)
    return None


def _rev_row(participant, manager_acc, target, **override) -> dict:
    values = {
        "ref": keys.new_ref("RV-"),
        "participant_id": participant.pk,
        "target_entry_id": target.id,
        "amount": abs(target.balance_effect),
        "reason": "Gateway notice",
        "state": "PENDING_APPROVAL",
        "approval_required": True,
        "settings_version": 1,
        "requested_by_id": manager_acc.pk,
        "requested_role": "COIN_MANAGER",
        "request_key": "key-" + uuid.uuid4().hex[:16],
        "request_hash": "0" * 64,
        "correlation_id": str(uuid.uuid4()),
        "decided_by_id": None,
        "decided_at": None,
        "decision_reason": "",
        "applied_entry_id": None,
        "gateway_reason": None,
        "evidence_ref": None,
    }
    values.update(override)
    return values


def _insert(values: dict) -> str | None:
    columns = ", ".join([*values, "created_at"])
    marks = ", ".join(["%s"] * len(values) + ["now()"])
    return _refusal(f"INSERT INTO {REV} ({columns}) VALUES ({marks})", list(values.values()))


@pytest.fixture
def world():
    p = make_participant()
    topup = credit(p, 100, EntryType.TOPUP_CREDIT)
    reward = credit(p, 50, EntryType.WINNER_REWARD)
    return {"p": p, "topup": topup, "reward": reward, "cm": manager(), "boss": admin()}


@pytest.mark.srs("FR-TOP-15", scope="infrastructure")
def test_gateway_shape_check_refuses_null_variants_and_bad_values(world):
    p, topup, reward, cm = world["p"], world["topup"], world["reward"], world["cm"]
    null_asymmetry_probes = [
        {"gateway_reason": "CHARGEBACK", "evidence_ref": None},
        {"gateway_reason": None, "evidence_ref": PY_REF},
    ]
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute(f"ALTER TABLE {REV} DISABLE TRIGGER USER")
    try:
        for override in null_asymmetry_probes:
            assert _insert(_rev_row(p, cm, topup, **override)) == "ledger_revreq_gateway_shape", override
    finally:
        all_immediate()
        with connection.cursor() as cursor:
            cursor.execute(f"ALTER TABLE {REV} ENABLE TRIGGER USER")

    bad_probes = [
        {"gateway_reason": "OTHER", "evidence_ref": PY_REF},
        {"gateway_reason": "CHARGEBACK", "evidence_ref": "PY-ILLEGAL1"},
        {"gateway_reason": "CHARGEBACK", "evidence_ref": "TX-23456789"},
        {"gateway_reason": "CHARGEBACK", "evidence_ref": "PY-2345678"},
    ]
    for override in bad_probes:
        assert _insert(_rev_row(p, cm, topup, **override)) == "ledger_revreq_gateway_shape", override
    for reason in ("DUPLICATE_CHARGE", "CHARGEBACK", "GATEWAY_REVERSAL"):
        topup_n = credit(p, 10, EntryType.TOPUP_CREDIT)
        assert _insert(_rev_row(p, cm, topup_n, gateway_reason=reason, evidence_ref=PY_REF)) is None
    assert _insert(_rev_row(p, cm, reward)) is None


@pytest.mark.srs("FR-TOP-15", scope="infrastructure")
def test_request_guard_trigger_enforces_target_kind_and_immutability_and_preserves_0008(world):
    p, topup, reward, cm, boss = world["p"], world["topup"], world["reward"], world["cm"], world["boss"]
    # TOPUP_CREDIT without evidence -> refused by trigger
    assert _insert(_rev_row(p, cm, topup)) == RESTRICT_VIOLATION
    # Non-TOPUP_CREDIT with evidence -> refused by trigger
    assert _insert(_rev_row(p, cm, reward, gateway_reason="CHARGEBACK", evidence_ref=PY_REF)) == (
        RESTRICT_VIOLATION
    )
    # 0008 SYSTEM reversal on non-topup target still accepted
    reward2 = credit(p, 25, EntryType.WINNER_REWARD)
    assert (
        _insert(
            _rev_row(
                p,
                cm,
                reward2,
                requested_by_id=None,
                requested_role="SYSTEM",
                approval_required=False,
                state="APPLIED",
                applied_entry_id=reward2.id,
                decided_at=NOW,
            )
        )
        is None
    )
    # Immutability on UPDATE
    row = _rev_row(p, cm, topup, gateway_reason="CHARGEBACK", evidence_ref=PY_REF)
    assert _insert(row) is None
    all_immediate()
    assert (
        sqlstate(
            f"UPDATE {REV} SET gateway_reason = 'DUPLICATE_CHARGE', state = 'REJECTED', "
            "decided_by_id = %s, decided_at = now(), decision_reason = 'No' WHERE ref = %s",
            [boss.pk, row["ref"]],
        )
        == RESTRICT_VIOLATION
    )
    assert (
        sqlstate(
            f"UPDATE {REV} SET evidence_ref = 'PY-AAAAAAAA', state = 'REJECTED', "
            "decided_by_id = %s, decided_at = now(), decision_reason = 'No' WHERE ref = %s",
            [boss.pk, row["ref"]],
        )
        == RESTRICT_VIOLATION
    )
    assert (
        sqlstate(
            f"UPDATE {REV} SET state = 'REJECTED', decided_by_id = %s, decided_at = now(), "
            "decision_reason = 'No' WHERE ref = %s",
            [boss.pk, row["ref"]],
        )
        is None
    )


@pytest.mark.srs("FR-TOP-15", scope="infrastructure")
def test_0009_reverse_guard_and_round_trip(world):
    p, topup, reward, cm = world["p"], world["topup"], world["reward"], world["cm"]
    guard = importlib.import_module(
        "apps.ledger.migrations.0009_topup_reversal_evidence"
    ).refuse_reverse_while_topup_reversals_exist
    editor = SimpleNamespace(connection=connection)
    guard(None, editor)  # empty: passes
    # Non-topup row: still passes reverse guard
    assert _insert(_rev_row(p, cm, reward)) is None
    guard(None, editor)
    # Top-up reversal row: reverse guard refuses
    assert _insert(_rev_row(p, cm, topup, gateway_reason="CHARGEBACK", evidence_ref=PY_REF)) is None
    with pytest.raises(RuntimeError, match="top-up reversal requests exist"):
        guard(None, editor)


@pytest.mark.srs("FR-TOP-15", scope="infrastructure")
def test_0009_unapplies_to_0008_and_reapplies_cleanly():
    all_immediate()
    executor = MigrationExecutor(connection)
    executor.migrate([("ledger", "0008_system_reversals")])
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'ledger_reversalrequest' "
                "AND column_name IN ('gateway_reason', 'evidence_ref')"
            )
            assert cursor.fetchall() == []
            cursor.execute("SELECT pg_get_functiondef('ledger_request_guard()'::regprocedure)")
            fn_text = cursor.fetchone()[0]
            assert "TOPUP_CREDIT" not in fn_text
    finally:
        restore_leaf(executor)
    assert privilege_problems() == []
