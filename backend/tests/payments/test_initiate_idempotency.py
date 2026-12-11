"""FR-API-6 (payment initiation), review H-3: the `Idempotency-Key`, the order-request lease, the gateway's
idempotent order creation and the per-payer limit (plan sections 6.3, 7; adoption section 3)."""

from __future__ import annotations

import pytest

from apps.accounts import throttles
from apps.idempotency.models import IdempotencyRecord
from apps.payments import initiation
from apps.payments.adapters import fake
from apps.payments.models import Payment
from tests.festival.fest_helpers import refused
from tests.payments import stub
from tests.payments.helpers import deliver, initiate, new_key, payer, refresh, signed_in, started

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.fixture
def world(probe):
    account = payer()
    return account, stub.make_target(account.pk), signed_in(account)


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_a_repeat_with_the_same_key_returns_the_same_payment_with_replayed_true(world):
    account, target, client = world
    first = initiate(client, target, key="key-replay-0001")
    again = initiate(client, target, key="key-replay-0001")
    assert (first.status_code, again.status_code) == (201, 201)
    assert first.json()["replayed"] is False and again.json()["replayed"] is True
    assert first.json()["payment"]["id"] == again.json()["payment"]["id"]
    assert Payment.objects.count() == 1 and len(fake._MEMORY["orders"]) == 1  # one payment, one gateway order
    record = IdempotencyRecord.objects.get()
    assert record.state == "COMPLETED" and record.status_code == 201


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_the_same_key_with_another_body_is_409_and_a_missing_or_bad_key_is_400(world):
    account, target, client = world
    other_target = stub.make_target(account.pk)
    assert initiate(client, target, key="key-conflict-01").status_code == 201
    body = refused(initiate(client, other_target, key="key-conflict-01"), 409)
    assert "idempotency_key" in body["errors"]
    assert "idempotency_key" in refused(initiate(client, target, key=""), 400)["errors"]
    for bad in ("short", "has space in it", "x" * 65, "bad/char/chars"):
        assert "idempotency_key" in refused(initiate(client, target, key=bad), 400)["errors"], bad
    assert Payment.objects.count() == 1


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_a_key_is_per_payer_so_two_payers_may_use_one_string(probe):
    a, b = payer(), payer()
    ta, tb = stub.make_target(a.pk), stub.make_target(b.pk)
    assert initiate(signed_in(a), ta, key="key-shared-001").status_code == 201
    assert initiate(signed_in(b), tb, key="key-shared-001").status_code == 201
    assert Payment.objects.count() == 2


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_after_a_gateway_failure_the_same_key_resumes_at_the_order_step(world):
    account, target, client = world
    fake.FAILURES["create_order"] = 1
    down = initiate(client, target, key="key-resume-0001")
    assert down.status_code == 503 and down["Retry-After"] == "2" and down.json()["code"] == "SERVER_ERROR"
    [payment] = Payment.objects.all()
    assert payment.state == "INITIATED" and IdempotencyRecord.objects.get().state == "IN_PROGRESS"
    resumed = initiate(client, target, key="key-resume-0001")
    assert resumed.status_code == 201 and resumed.json()["replayed"] is True
    assert resumed.json()["payment"]["state"] == "PENDING" and Payment.objects.count() == 1
    assert IdempotencyRecord.objects.get().state == "COMPLETED"


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_with_the_precheck_bypassed_the_unique_key_and_the_open_payment_index_still_converge(
    world, monkeypatch
):
    """Mutation (expected, not yet run): with the pre-check AND the constraint mapping removed this is a
    500."""
    account, target, client = world
    assert initiate(client, target, key="key-bypass-0001").status_code == 201
    monkeypatch.setattr(
        initiation, "_lookup_record", lambda **kwargs: None
    )  # the pre-check never sees the record
    again = initiate(client, target, key="key-bypass-0001")
    assert again.status_code == 409  # the open-payment check (or pay_one_open) refuses; never a 500
    assert Payment.objects.count() == 1


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
def test_a_key_that_is_in_flight_with_a_live_lease_is_busy_not_a_second_gateway_order(world):
    account, target, client = world
    fake.FAILURES["create_order"] = 1
    assert initiate(client, target, key="key-lease-00001").status_code == 503
    payment = Payment.objects.get()
    from django.utils import timezone

    Payment.objects.filter(pk=payment.pk).update(
        order_lease_until=timezone.now() + timezone.timedelta(seconds=30)
    )
    busy = initiate(client, target, key="key-lease-00001")
    assert (
        refused(busy, 409)["errors"]["idempotency_key"] and fake._MEMORY.get("orders") is None
    )  # no order was made
    Payment.objects.filter(pk=payment.pk).update(
        order_lease_until=timezone.now() - timezone.timedelta(seconds=1)
    )
    assert initiate(client, target, key="key-lease-00001").status_code == 201  # the lease ran out: resume


@pytest.mark.srs("FR-PAY-10", "infrastructure", scope="infrastructure")
def test_a_second_gateway_order_is_never_recorded_and_its_capture_is_an_order_mismatch(world, monkeypatch):
    """Review H-3: the payer may pay the unrecorded order; it is listed, never applied."""
    account, target, client = world
    payment = started(client, target)
    assert payment.gateway_order_id
    # a slow duplicate create_order returns a different order id after the first was recorded
    from apps.payments.adapters.base import GatewayOrder

    monkeypatch.setattr(
        fake.FakeAdapter, "create_order", lambda self, **kw: GatewayOrder("order_second_orphan")
    )
    initiation._create_gateway_order(stub.StubPayable(), payment.pk, __import__("uuid").uuid4())
    payment = refresh(payment)
    assert payment.gateway_order_id != "order_second_orphan" and payment.state == "PENDING"
    assert deliver(payment, order_id="order_second_orphan").status_code == 200
    assert refresh(payment).state == "PENDING" and payment.receipts.get().outcome == "ORDER_MISMATCH"


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_gateway_calls_are_limited_per_payer_and_the_limit_fails_closed(world, monkeypatch):
    account, target, client = world
    from apps.festival.models import PlatformSettings

    PlatformSettings.objects.filter(pk=1).update(login_failures_per_account=2)
    for _ in range(2):
        fake.FAILURES["create_order"] = 1
        assert initiate(client, target, key=new_key()).status_code in (503, 409, 201)
    over = initiate(client, target, key=new_key())
    assert over.status_code == 429 and over.json()["code"] == "RATE_LIMITED"

    def down(self, identifier):
        raise throttles.RateLimitStoreUnavailable

    monkeypatch.setattr(throttles.AttemptLimiter, "consume", down)
    assert initiate(client, target, key=new_key()).status_code == 503  # fail closed: nothing is created
