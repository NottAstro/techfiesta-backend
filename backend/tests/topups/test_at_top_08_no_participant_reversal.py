# ruff: noqa: E501, S101
"""AT-TOP-08 & FR-TOP-15: no participant reversal path; staff roles enforced before any lookup (slice 4.11a2)."""

from __future__ import annotations

import uuid

import pytest
from django.urls import URLPattern, URLResolver, get_resolver

from apps.accounts.models import Role
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.ledger.types import EntryType
from apps.topups.models import TopUp
from tests.festival.fest_helpers import client_for, make_account
from tests.payments.helpers import deliver
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _iter_routes(patterns=None, prefix: str = ""):
    if patterns is None:
        patterns = get_resolver().url_patterns
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _iter_routes(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + str(entry.pattern), entry.name


@pytest.mark.srs("AT-TOP-08", "FR-TOP-15")
def test_AT_TOP_08_no_participant_route_names_or_accepts_reversal_and_staff_roles_enforced():
    # 1. No participant route name or path exposes reversal
    for path, name in _iter_routes():
        if path.startswith(("admin/", "api/admin/", "staff/", "api/staff/", "webhooks/", "api/webhooks/")):
            continue
        assert "reversal" not in path.lower(), (path, name)
        assert not name or "reversal" not in name.lower(), (path, name)

    # 2. Seed a credited top-up and verify participant routes never trigger a reversal
    tw.open_topups(10)
    participant = tw.participant()
    p_client = tw.signed_in(participant)
    shown = tw.started(p_client, 10000)
    payment = tw.paying(p_client, shown["id"])
    assert deliver(payment).status_code == 200
    topup = TopUp.objects.get(ref=shown["id"])
    credit_entry = LedgerEntry.objects.get(pk=topup.credit_entry_id)

    reversal_body = {
        "transaction_id": credit_entry.ref,
        "reason": "Participant tries reversal",
        "gateway_reason": "CHARGEBACK",
        "evidence_payment": payment.ref,
    }
    for path in (
        "/api/topups/terms",
        "/api/topups/initiate",
        f"/api/topups/{topup.ref}",
        "/api/topups/reversal",
    ):
        resp = tw.post(p_client, path, reversal_body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
        assert resp.status_code in (400, 404, 405), (path, resp.status_code, resp.content)
    assert not ReversalRequest.objects.exists()
    assert not LedgerEntry.objects.filter(type=EntryType.TOPUP_REVERSAL.value).exists()

    # 3. Non-Coin-Manager/Admin roles get 403 on reversal and topups admin routes
    denied_roles = [
        Role.PARTICIPANT,
        Role.VENDOR,
        Role.VOLUNTEER,
        Role.EVENT_COORDINATOR,
        Role.SIDEQUEST_MANAGER,
    ]
    for role in denied_roles:
        actor = make_account(role)
        c = client_for(actor)
        r_rev = tw.post(c, "/api/admin/coins/reversals", reversal_body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
        assert r_rev.status_code == 403, (role, r_rev.status_code)
        r_list = c.get("/api/admin/topups")
        assert r_list.status_code == 403, (role, r_list.status_code)
        r_det = c.get(f"/api/admin/topups/{topup.ref}")
        assert r_det.status_code == 403, (role, r_det.status_code)

    # 4. Coin Manager creates a 202 PENDING_APPROVAL request with no coins moved until Admin approves
    cm = make_account(Role.COIN_MANAGER)
    cm_client = client_for(cm)
    r_cm = tw.post(cm_client, "/api/admin/coins/reversals", reversal_body, HTTP_IDEMPOTENCY_KEY=tw.new_key())
    assert r_cm.status_code == 202, r_cm.content
    req_ref = r_cm.json()["request"]["id"]
    assert tw.balance_of(participant) == 1000
    assert not LedgerEntry.objects.filter(type=EntryType.TOPUP_REVERSAL.value).exists()

    # Approve as Admin -> 200 and coins reversed
    admin_acc = make_account(Role.ADMIN)
    admin_client = client_for(admin_acc)
    r_app = tw.post(admin_client, f"/api/admin/coins/reversals/{req_ref}/approve", {})
    assert r_app.status_code == 200, r_app.content
    assert tw.balance_of(participant) == 0
    assert (
        LedgerEntry.objects.filter(type=EntryType.TOPUP_REVERSAL.value, participant=participant).count() == 1
    )
    assert uuid.UUID(str(ReversalRequest.objects.get(ref=req_ref).applied_entry.correlation_id))
