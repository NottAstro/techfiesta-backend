# ruff: noqa: E501, S101
"""Top-up reversal approval workflow, double-request conflict and audit PII boundaries (slice 4.11a2 §C.5, §C.6)."""

from __future__ import annotations

import logging
import uuid

import pytest

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType
from apps.topups.models import TopUp
from tests.festival.fest_helpers import client_for, make_account
from tests.payments.helpers import deliver
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-TOP-15", "FR-LDG-17", "FR-RBAC-5")
def test_coin_manager_request_waits_for_different_admin_and_second_reversal_or_reversing_reversal_refused(
    caplog,
):
    tw.open_topups(10)
    participant = tw.participant()
    type(participant).objects.filter(pk=participant.pk).update(
        full_name="Topup Sensitive Name",
        campus_other="Private Offcampus Campus",
    )
    participant.refresh_from_db()

    pc = tw.signed_in(participant)
    shown = tw.started(pc, 10000)
    payment = tw.paying(pc, shown["id"])
    assert deliver(payment).status_code == 200
    topup = TopUp.objects.get(ref=shown["id"])
    credit_entry = LedgerEntry.objects.get(pk=topup.credit_entry_id)

    cm = make_account(Role.COIN_MANAGER)
    admin1 = make_account(Role.ADMIN)
    cm_client = client_for(cm)
    admin_client = client_for(admin1)

    with caplog.at_level(logging.INFO):
        req_resp = tw.post(
            cm_client,
            "/api/admin/coins/reversals",
            {
                "transaction_id": credit_entry.ref,
                "reason": "Gateway duplicate capture",
                "gateway_reason": "DUPLICATE_CHARGE",
                "evidence_payment": payment.ref,
            },
            HTTP_IDEMPOTENCY_KEY=tw.new_key(),
        )
        assert req_resp.status_code == 202, req_resp.content
        req_data = req_resp.json()["request"]
        assert req_data["state"] == "PENDING_APPROVAL"
        assert req_data["gateway_reason"] == "DUPLICATE_CHARGE"
        assert req_data["evidence_payment"] == payment.ref
        assert tw.balance_of(participant) == 1000

        # Coin Manager cannot approve their own request -> 403
        self_approve = tw.post(cm_client, f"/api/admin/coins/reversals/{req_data['id']}/approve", {})
        assert self_approve.status_code == 403

        # Duplicate open request for the same credit -> 409 REVERSAL_OPEN
        dup = tw.post(
            admin_client,
            "/api/admin/coins/reversals",
            {
                "transaction_id": credit_entry.ref,
                "reason": "Second request",
                "gateway_reason": "CHARGEBACK",
                "evidence_payment": payment.ref,
            },
            HTTP_IDEMPOTENCY_KEY=tw.new_key(),
        )
        assert "transaction_id" in tw.refused(dup, 409)["errors"]

        # Admin approves -> 200 and posts one TOPUP_REVERSAL linked to credit
        app = tw.post(
            admin_client, f"/api/admin/coins/reversals/{req_data['id']}/approve", {"note": "Verified"}
        )
        assert app.status_code == 200, app.content
        app_req = app.json()["request"]
        assert app_req["state"] == "APPLIED"
        rev_entry = LedgerEntry.objects.get(ref=app_req["transaction_id"])
        assert rev_entry.type == EntryType.TOPUP_REVERSAL.value
        assert rev_entry.linked_entry_id == credit_entry.pk
        assert ReversalRequest.objects.get(ref=req_data["id"]).applied_entry_id == rev_entry.pk

        # Top-up stays CREDITED (X-5)
        topup.refresh_from_db()
        assert topup.state == "CREDITED"

        # Already reversed credit cannot be reversed again -> 409
        again = tw.post(
            admin_client,
            "/api/admin/coins/reversals",
            {
                "transaction_id": credit_entry.ref,
                "reason": "Again",
                "gateway_reason": "CHARGEBACK",
                "evidence_payment": payment.ref,
            },
            HTTP_IDEMPOTENCY_KEY=tw.new_key(),
        )
        assert "transaction_id" in tw.refused(again, 409)["errors"]

        # TOPUP_REVERSAL itself cannot be reversed (X-8)
        entry_lookup = admin_client.get(f"/api/admin/coins/entries/{rev_entry.ref}")
        assert entry_lookup.status_code == 200
        assert entry_lookup.json()["reversible"] is False
        rev_rev = tw.post(
            admin_client,
            "/api/admin/coins/reversals",
            {"transaction_id": rev_entry.ref, "reason": "Reverse the reversal"},
            HTTP_IDEMPOTENCY_KEY=tw.new_key(),
        )
        assert "transaction_id" in tw.refused(rev_rev, 409)["errors"]

    # Audit metadata and zero PII in AuditLog / logs
    logs_qs = AuditLog.objects.filter(
        action__in=["coins.reversal_requested", "coins.reversal_approved"]
    ).order_by("id")
    assert logs_qs.count() == 2
    for row in logs_qs:
        assert row.metadata["gateway_reason"] == "DUPLICATE_CHARGE"
        assert row.metadata["evidence_payment"] == payment.ref
        serialized = repr(row.metadata) + row.reason + str(row.target_id)
        for sensitive in (
            participant.email,
            participant.full_name,
            participant.campus_other,
            payment.gateway_order_id,
        ):
            if sensitive:
                assert sensitive not in serialized
    for secret in (participant.email, participant.full_name, participant.campus_other):
        assert secret not in caplog.text
    assert uuid.UUID(str(rev_entry.correlation_id))
