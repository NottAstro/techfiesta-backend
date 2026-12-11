"""The adapter contract suite against the fake adapter."""

from __future__ import annotations

import pytest
from django.conf import settings

from apps.payments.adapters import fake
from apps.payments.adapters import fake_simulator as sim
from tests.payments.adapter_contract import AdapterContract


class TestFakeAdapter(AdapterContract):
    @pytest.fixture
    def adapter(self):
        sim.reset()
        yield fake.FakeAdapter()
        sim.reset()

    @pytest.fixture
    def sign(self):
        return lambda body, *, secret, timestamp: sim.signed_headers(body, secret=secret, timestamp=timestamp)

    @pytest.fixture
    def make_event(self):
        return sim.event_body

    @pytest.fixture
    def secret(self):
        return settings.PAYMENT_WEBHOOK_SECRETS[0]

    def test_the_fake_keeps_no_table_and_refuses_a_capture_after_the_orders_expiry(self, adapter):
        from datetime import UTC, datetime, timedelta

        from apps.payments.adapters.base import GatewayUnavailable

        order = adapter.create_order(
            receipt="PY-ABCDEFGH",
            amount_paise=5000,
            currency="INR",
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        with pytest.raises(GatewayUnavailable):
            sim.capture(gateway_order_id=order.gateway_order_id)
        assert sim.capture(gateway_order_id=order.gateway_order_id, force=True).amount_paise == 5000
        assert adapter.fetch_order(gateway_order_id=order.gateway_order_id).gateway_payment_id
        assert adapter.fetch_order(gateway_order_id="order_nobody") is None
