# ruff: noqa: E501, S101
"""FR-TOP-15 evidence checks for top-up reversals (slice 4.11a2 §C.2, §C.4, §C.6, X-2)."""

from __future__ import annotations

import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import Role
from apps.ledger import corrections
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType, GatewayReason
from apps.topups import reversal_evidence
from apps.topups.models import TopUp
from tests.festival.fest_helpers import client_for, make_account
from tests.ledger.helpers import credit, make_participant
from tests.payments.helpers import deliver
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _credited_topup():
    tw.open_topups(10)
    p = tw.participant()
    pc = tw.signed_in(p)
    shown = tw.started(pc, 10000)
    pay = tw.paying(pc, shown["id"])
    assert deliver(pay).status_code == 200
    topup = TopUp.objects.get(ref=shown["id"])
    entry = LedgerEntry.objects.get(pk=topup.credit_entry_id)
    return p, topup, entry, pay


@pytest.mark.srs("FR-TOP-15")
def test_evidence_validation_and_conflicts_write_nothing():
    p, topup, entry, pay = _credited_topup()
    admin_acc = make_account(Role.ADMIN)
    c = client_for(admin_acc)

    # Missing gateway_reason or evidence_payment -> 400
    r1 = tw.post(
        c,
        "/api/admin/coins/reversals",
        {"transaction_id": entry.ref, "reason": "Missing evidence"},
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    body1 = tw.refused(r1, 400)
    assert set(body1["errors"]) == {"gateway_reason", "evidence_payment"}

    # Bad gateway_reason / bad PY ref format -> 400
    r2 = tw.post(
        c,
        "/api/admin/coins/reversals",
        {
            "transaction_id": entry.ref,
            "reason": "Bad formats",
            "gateway_reason": "NOT_A_REASON",
            "evidence_payment": "INVALID",
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    body2 = tw.refused(r2, 400)
    assert set(body2["errors"]) == {"gateway_reason", "evidence_payment"}

    # Other top-up's SUCCESS payment -> 409 errors.evidence_payment
    _, _, _, other_pay = _credited_topup()
    r3 = tw.post(
        c,
        "/api/admin/coins/reversals",
        {
            "transaction_id": entry.ref,
            "reason": "Wrong payment",
            "gateway_reason": "CHARGEBACK",
            "evidence_payment": other_pay.ref,
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    assert "evidence_payment" in tw.refused(r3, 409)["errors"]

    # Unpaid (PENDING/FAILED) payment of THIS top-up -> 409 errors.evidence_payment
    pc = tw.signed_in(p)
    shown2 = tw.started(pc, 10000)
    unpaid = tw.paying(pc, shown2["id"])
    r4 = tw.post(
        c,
        "/api/admin/coins/reversals",
        {
            "transaction_id": entry.ref,
            "reason": "Failed payment",
            "gateway_reason": "GATEWAY_REVERSAL",
            "evidence_payment": unpaid.ref,
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    assert "evidence_payment" in tw.refused(r4, 409)["errors"]

    # Unknown PY ref -> 409 errors.evidence_payment
    r5 = tw.post(
        c,
        "/api/admin/coins/reversals",
        {
            "transaction_id": entry.ref,
            "reason": "Unknown payment",
            "gateway_reason": "DUPLICATE_CHARGE",
            "evidence_payment": "PY-23456789",
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    assert "evidence_payment" in tw.refused(r5, 409)["errors"]

    # Gateway fields on a non-top-up credit -> 400 NOT_ACCEPTED
    non_topup = credit(p, 50, EntryType.WINNER_REWARD)
    r6 = tw.post(
        c,
        "/api/admin/coins/reversals",
        {
            "transaction_id": non_topup.ref,
            "reason": "Not a topup",
            "gateway_reason": "CHARGEBACK",
            "evidence_payment": pay.ref,
        },
        HTTP_IDEMPOTENCY_KEY=tw.new_key(),
    )
    body6 = tw.refused(r6, 400)
    assert set(body6["errors"]) == {"gateway_reason", "evidence_payment"}
    assert not ReversalRequest.objects.exists()


@pytest.mark.srs("FR-TOP-15")
def test_unregistered_checker_fails_closed():
    _, _, entry, pay = _credited_topup()
    admin_acc = make_account(Role.ADMIN)
    corrections.unregister_reversal_evidence(EntryType.TOPUP_CREDIT)
    try:
        assert corrections.reversal_obstacle(entry) == "TOPUP_LATER"
        c = client_for(admin_acc)
        resp = tw.post(
            c,
            "/api/admin/coins/reversals",
            {
                "transaction_id": entry.ref,
                "reason": "Checker missing",
                "gateway_reason": "CHARGEBACK",
                "evidence_payment": pay.ref,
            },
            HTTP_IDEMPOTENCY_KEY=tw.new_key(),
        )
        assert resp.status_code == 409
    finally:
        reversal_evidence.register()


@pytest.mark.srs("FR-TOP-15", "infrastructure", scope="infrastructure")
def test_db_check_and_trigger_reject_missing_evidence_on_topup_target():
    p, _, entry, _ = _credited_topup()
    admin_acc = make_account(Role.ADMIN)
    with pytest.raises(DatabaseError):
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO ledger_reversalrequest
                (ref, participant_id, target_entry_id, amount, reason, state, approval_required,
                 requested_by_id, requested_role, request_key, request_hash, correlation_id,
                 gateway_reason, evidence_ref)
                VALUES ('RV-22223333', %s, %s, %s, 'Bypass service', 'PENDING_APPROVAL', true,
                        %s, 'ADMIN', %s, %s, %s, NULL, NULL)
                """,
                [p.pk, entry.pk, entry.amount, admin_acc.pk, tw.new_key(), "0" * 64, str(uuid.uuid4())],
            )
    assert not ReversalRequest.objects.exists()
    assert GatewayReason.CHARGEBACK.value == "CHARGEBACK"
    assert make_participant() is not None
