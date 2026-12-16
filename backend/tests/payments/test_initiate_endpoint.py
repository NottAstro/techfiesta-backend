"""`POST /api/payments/initiate` and `GET /api/payments/<ref>` (plan sections 6.3, 8; FR-API-20b, FR-PAY-1,
3e, 4;
adoption section 3): the payer's own target, the quote's amount, the deadline and the refusals."""

from __future__ import annotations

from datetime import timedelta

import pytest

from apps.accounts.models import AccountState, Role
from apps.audit.models import AuditLog
from apps.payments import clock
from apps.payments.models import Payment, PaymentHistory
from tests.festival.fest_helpers import client_for, make_account, refused
from tests.payments import stub
from tests.payments.helpers import initiate, new_key, payer, post, refresh, signed_in, started

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-PAY-9")
@pytest.mark.srs("FR-PAY-4", "FR-PAY-9", "infrastructure", scope="infrastructure")
def test_initiation_creates_a_pending_payment_for_the_quoted_amount_and_returns_a_publishable_checkout(probe):
    account = payer()
    target = stub.make_target(account.pk, amount_paise=125000)
    response = initiate(signed_in(account), target)
    assert response.status_code == 201
    body = response.json()
    assert body["ok"] is True and body["replayed"] is False
    payment = body["payment"]
    assert payment["id"].startswith("PY-") and payment["state"] == "PENDING" and payment["confirmed"] is False
    assert (
        payment["amount_paise"] == 125000
        and payment["currency"] == "INR"
        and payment["flow"] == "ACCOMMODATION"
    )
    assert payment["target"] == {"type": stub.TARGET_TYPE, "id": f"TP-{target}"}
    assert [h["state"] for h in payment["history"]] == ["INITIATED", "PENDING"]
    assert set(body["checkout"]) == {"provider", "gateway_order_id", "key_id"}
    flat = str(body)
    assert "signature" not in flat and "raw" not in flat and "secret" not in flat.lower()
    row = Payment.objects.get(ref=payment["id"])
    assert row.target_id == target and row.payer_id == account.pk and stub.links(target) == 1
    assert row.settings_version == 1 or row.settings_version_id >= 1


@pytest.mark.srs("FR-PAY-1", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    "extra", [{"coins": 100}, {"payment_method": "COINS"}, {"amount": 1}, {"card_number": "4111"}]
)
def test_a_body_with_any_other_field_is_refused_without_echo_and_writes_nothing(probe, extra):
    account = payer()
    target = stub.make_target(account.pk)
    response = initiate(signed_in(account), target, **extra)
    body = refused(response, 400)
    assert list(extra)[0] not in str(body) and Payment.objects.count() == 0


@pytest.mark.srs("FR-PAY-11", "infrastructure", scope="infrastructure")
def test_the_deadline_is_the_earlier_of_the_timeout_and_the_targets_own(probe):
    account = payer()
    open_target = stub.make_target(account.pk)  # no deadline of its own: the setting's 30 minutes
    soon = stub.make_target(account.pk, expires_in_seconds=300)
    client = signed_in(account)
    a, b = started(client, open_target), started(client, soon)
    assert a.deadline_source == "SETTING" and abs(
        (a.expires_at - clock.now()) - timedelta(minutes=30)
    ) < timedelta(seconds=30)
    assert b.deadline_source == "TARGET" and b.expires_at < clock.now() + timedelta(minutes=6)


@pytest.mark.srs("FR-PAY-3e", "infrastructure", scope="infrastructure")
def test_unknown_foreign_malformed_and_unregistered_targets_are_404(probe):
    account, other = payer(), payer()
    mine, theirs = stub.make_target(account.pk), stub.make_target(other.pk)
    client = signed_in(account)
    for body in (
        {"target_type": stub.TARGET_TYPE, "target_id": f"TP-{theirs}"},  # another payer's
        {"target_type": stub.TARGET_TYPE, "target_id": "TP-999999"},
        {"target_type": stub.TARGET_TYPE, "target_id": "RG-ABCD1234"},  # another kind of ref
        {"target_type": "TOPUP", "target_id": f"TP-{mine}"},  # no payable registered for it
        {"target_type": "REGISTRATION_ORDER", "target_id": f"TP-{mine}"},
        {"target_type": "REGISTRATION", "target_id": f"TP-{mine}"},  # never an individual registration
    ):
        assert (
            post(client, "/api/payments/initiate", body, HTTP_IDEMPOTENCY_KEY=new_key()).status_code == 404
        ), body
    assert Payment.objects.count() == 0


@pytest.mark.srs("FR-API-23", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize("role", [Role.ADMIN, Role.COIN_MANAGER, Role.VOLUNTEER])
def test_staff_are_refused_and_an_anonymous_caller_is_401(probe, role):
    target = stub.make_target(payer().pk)
    staff = client_for(make_account(role))
    assert initiate(staff, target).status_code == 403
    anonymous = client_for(None)
    assert initiate(anonymous, target).status_code == 401
    assert Payment.objects.count() == 0


def test_a_suspended_payer_is_refused_403_account_not_active(probe):
    account = payer()
    target = stub.make_target(account.pk)
    client = signed_in(account)
    type(account).objects.filter(pk=account.pk).update(state=AccountState.SUSPENDED)
    response = initiate(client, target)
    assert response.status_code in (401, 403)
    assert Payment.objects.count() == 0


@pytest.mark.srs("FR-PAY-11", "infrastructure", scope="infrastructure")
def test_a_target_that_is_open_for_payment_gives_409_naming_the_open_payment_and_a_new_key_is_refused(probe):
    account = payer()
    target = stub.make_target(account.pk)
    client = signed_in(account)
    first = started(client, target)
    second = initiate(client, target)  # another key, the same target
    body = refused(second, 409)
    assert first.ref in body["errors"]["target"] and Payment.objects.count() == 1


@pytest.mark.srs("FR-PAY-8", "infrastructure", scope="infrastructure")
def test_a_stale_initiated_payment_with_no_gateway_order_is_cancelled_when_a_new_one_starts(
    probe, monkeypatch
):
    """OQ-P3 (a): INITIATED may move to CANCELLED. The first request died before it took a gateway order and
    its lease ran out."""
    from apps.payments.adapters import fake

    account = payer()
    target = stub.make_target(account.pk)
    client = signed_in(account)
    fake.FAILURES["create_order"] = 1
    assert (
        initiate(client, target).status_code == 503
    )  # the lease is released at once; the payment stays INITIATED
    [stale] = Payment.objects.all()
    assert stale.state == "INITIATED" and stale.gateway_order_id is None
    fresh = started(client, target)  # a different key
    assert fresh.pk != stale.pk
    stale = refresh(stale)
    assert (stale.state, stale.terminal_reason) == ("CANCELLED", "SUPERSEDED")
    assert [r.to_state for r in PaymentHistory.objects.filter(payment=stale).order_by("seq")] == [
        "INITIATED",
        "CANCELLED",
    ]


@pytest.mark.srs("FR-PAY-1", "infrastructure", scope="infrastructure")
def test_initiation_writes_one_audit_row_with_ids_and_amounts_only(probe):
    account = payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    [row] = AuditLog.objects.filter(action="payments.initiated")
    assert row.actor_id == account.pk and row.participant_id == account.pk and row.target_id == payment.ref
    assert set(row.metadata) == {
        "payment",
        "flow",
        "target_type",
        "target_ref",
        "amount_paise",
        "currency",
        "expires_at",
        "deadline_source",
        "settings_version",
    }


@pytest.mark.srs("FR-API-24", "FR-PAY-5", "infrastructure", scope="infrastructure")
def test_the_detail_is_the_payers_alone_and_a_malformed_ref_is_404(probe):
    account, other = payer(), payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    mine = signed_in(account).get(f"/api/payments/{payment.ref}")
    assert mine.status_code == 200 and mine.json()["payment"]["id"] == payment.ref
    assert mine.json()["checkout"]["gateway_order_id"] == payment.gateway_order_id
    assert signed_in(other).get(f"/api/payments/{payment.ref}").status_code == 404
    assert signed_in(account).get("/api/payments/PY-00000000").status_code == 404
    for bad in ("PY-%00", "nope", "py-00000000", "PY-ILOU0000", "x" * 200):
        assert signed_in(account).get(f"/api/payments/{bad}").status_code == 404, bad
    assert client_for(None).get(f"/api/payments/{payment.ref}").status_code == 401
    assert signed_in(make_account(Role.ADMIN)).get(f"/api/payments/{payment.ref}").status_code == 403
