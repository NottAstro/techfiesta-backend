# ruff: noqa: E501  (long SQL text and test data)
"""The Admin route that applies a missed payment (FR-ANL-17, FR-PAY-10; T-3; AT-PAY-20): through the audited
4.5 service only, on the ACCOMMODATION flow, never a direct write; the watermark makes the earlier run stale."""

from __future__ import annotations

import ast
import re
import uuid
from pathlib import Path

import pytest

from apps.accommodation.models import Application
from apps.audit.models import AuditLog
from apps.idempotency.models import IdempotencyRecord
from apps.notifications.models import EmailLog
from apps.payments.adapters import fake_simulator as sim
from apps.payments.models import Payment
from apps.reconciliation import runs
from apps.reconciliation.models import Run
from tests.accommodation.world import external, historic_payments, make_application, open_booking
from tests.payments.helpers import post as pay_post
from tests.payments.helpers import signed_in as participant_client
from tests.reconciliation.helpers import BASE, REASON, admin, new_key, post, signed_in

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def missed(monkeypatch):
    """An accommodation application with a PENDING payment whose capture the gateway has, with no webhook."""
    open_booking()
    historic_payments(monkeypatch)  # 4.13d: a payment admitted before payments stopped
    applicant = external()
    application = make_application(applicant)
    response = pay_post(
        participant_client(applicant),
        "/api/payments/initiate",
        {"target_type": "ACCOMMODATION_APPLICATION", "target_id": application.ref},
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert response.status_code == 201, response.content
    payment = Payment.objects.get(ref=response.json()["payment"]["id"])
    sim.capture(gateway_order_id=payment.gateway_order_id, gateway_payment_id="pay_missed_1")
    return application, payment


def run_flow():
    run = runs.request_run(
        flow="ACCOMMODATION", scope="FULL", hours=None, actor_id=admin().pk, correlation_id=uuid.uuid4()
    )
    runs.execute(run.pk)
    return Run.objects.get(pk=run.pk)


@pytest.mark.srs("AT-PAY-20")
@pytest.mark.srs("FR-ANL-17", "FR-PAY-10", "AT-PAY-20", scope="infrastructure")
def test_applying_a_missed_accommodation_capture_confirms_through_on_success_and_makes_the_run_stale(missed):
    application, payment = missed
    first = run_flow()
    assert f"PAYMENT:GATEWAY_ONLY:{payment.ref}:pay_missed_1" in first.items.values_list(
        "subject_key", flat=True
    )
    assert runs.is_current(first)
    who = admin()
    client = signed_in(who)
    key = new_key()
    response = post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON}, key=key)
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True and body["payment"] == payment.ref and body["outcome"] == "APPLIED"
    stored = Application.objects.get(pk=application.pk)
    assert stored.state == "CONFIRMED" and stored.confirmed_at  # on_success ran, through process()
    assert Payment.objects.get(pk=payment.pk).state == "SUCCESS"
    assert response["Cache-Control"] == "no-store"
    applied = AuditLog.objects.get(action="payments.reconciliation_applied")
    assert applied.actor_id == who.pk and applied.reason == REASON and applied.target_id == payment.ref
    assert EmailLog.objects.filter(template="accommodation_confirmed").exists()
    # the earlier run is stale (RC-4); a new run shows the item gone
    assert not runs.is_current(Run.objects.get(pk=first.pk))
    second = run_flow()
    assert not second.items.filter(subject_key__contains=payment.ref).exists()
    # a replay with the same key returns the first answer and does not apply twice
    replay = post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON}, key=key)
    assert replay.status_code == 200 and replay.json() == body
    assert AuditLog.objects.filter(action="payments.reconciliation_applied").count() == 1
    assert IdempotencyRecord.objects.filter(scope="reconciliation-apply", key=key).count() == 1


@pytest.mark.srs("FR-ANL-17", scope="infrastructure")
def test_the_route_refuses_what_the_service_refuses_and_a_reused_key_with_another_body(missed):
    _, payment = missed
    client = signed_in(admin())
    missing_ref = post(client, f"{BASE}/payments/PY-ZZZZZZZZ/apply", {"reason": REASON})
    assert missing_ref.status_code == 404
    assert post(client, f"{BASE}/payments/not-a-ref/apply", {"reason": REASON}).status_code == 404
    assert post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": "short"}).status_code == 400
    assert post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON, "x": 1}).status_code == 400
    assert (
        post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON}, key=None).status_code == 400
    )
    assert (
        post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON}, key="short").status_code
        == 400
    )
    key = new_key()
    assert (
        post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON}, key=key).status_code == 200
    )
    other = post(client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON + " again"}, key=key)
    assert other.status_code == 409 and other.json()["detail_code"] == "KEY_REUSED"
    again = post(
        client, f"{BASE}/payments/{payment.ref}/apply", {"reason": REASON}
    )  # a new key: the payment is closed
    assert again.status_code == 409 and again.json()["code"] == "VALIDATION_FAILED"
    assert AuditLog.objects.filter(action="payments.reconciliation_applied").count() == 1


def test_a_payment_with_no_capture_at_the_gateway_is_refused_and_nothing_changes(probe):
    from tests.payments import stub
    from tests.payments.helpers import payer, started

    account = payer()
    pending = started(participant_client(account), stub.make_target(account.pk))
    refused = post(signed_in(admin()), f"{BASE}/payments/{pending.ref}/apply", {"reason": REASON})
    assert refused.status_code == 409
    assert Payment.objects.get(pk=pending.pk).state == "PENDING"
    assert not AuditLog.objects.filter(action="payments.reconciliation_applied").exists()


WRITE_VERBS = {
    "create",
    "bulk_create",
    "update",
    "bulk_update",
    "delete",
    "get_or_create",
    "update_or_create",
    "save",
}
OWN_MODELS = {"Run", "Item", "Acknowledgement", "CloseoutEvent", "CloseoutState"}
APP = Path(__file__).resolve().parents[2] / "apps" / "reconciliation"


@pytest.mark.srs("AT-PAY-20")
@pytest.mark.srs("FR-ANL-17", "AT-PAY-20", scope="infrastructure")
def test_the_app_writes_no_payment_order_registration_or_ledger_row_of_its_own():
    """The effect of an apply comes only from `process()`: this app's ORM writes name only its own models, and
    its SQL writes touch only `reconciliation_*` tables."""
    offenders: list[str] = []
    for source in sorted(APP.rglob("*.py")):
        if "migrations" in source.parts:
            continue
        text = source.read_text(encoding="utf-8")
        for match in re.finditer(r"(?<!FOR )\b(INSERT INTO|UPDATE|DELETE FROM)\s+([a-z_]+)", text):
            if not match.group(2).startswith("reconciliation_") and match.group(2) not in {"the", "a", "set"}:
                offenders.append(f"{source.name}: {match.group(0)}")
        for node in ast.walk(ast.parse(text)):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in WRITE_VERBS
            ):
                chain = ast.unparse(node.func)
                model = chain.split(".")[0]
                if ".objects." in chain and model not in OWN_MODELS:
                    offenders.append(f"{source.name}: {chain}")
    assert offenders == [], offenders


def test_a_request_that_finished_while_another_waited_is_replayed_not_run_twice(monkeypatch):
    """Review L-3: after the advisory lock the record is read again; a COMPLETED one is replayed."""
    from apps.idempotency import records
    from apps.reconciliation import idempotent

    who = admin()
    fields = {"a": 1}
    record = records.claim(
        account_id=who.pk,
        scope="reconciliation-apply",
        key="replay-key-001",
        request_hash=records.request_hash(fields),
        resource_ref="PY-AAAAAAAA",
    )
    stale = records.lookup(account_id=who.pk, scope="reconciliation-apply", key="replay-key-001")
    records.complete(record, status_code=200, response={"ok": True, "first": True})
    real, calls = records.lookup, []

    def lookup(**kwargs):
        calls.append(1)
        return stale if len(calls) == 1 else real(**kwargs)  # the first read is the stale IN_PROGRESS one

    monkeypatch.setattr(idempotent.records, "lookup", lookup)
    ran = []
    status, body = idempotent.claim_first(
        account_id=who.pk,
        scope="reconciliation-apply",
        key="replay-key-001",
        fields=fields,
        resource_ref="PY-AAAAAAAA",
        operation=lambda: ran.append(1) or (200, {"ok": True, "first": False}),
    )
    assert (status, body) == (200, {"ok": True, "first": True}) and ran == []
