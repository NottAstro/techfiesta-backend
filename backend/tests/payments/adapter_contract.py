# ruff: noqa: S101
"""The adapter contract suite (PY-24, review L-8): every gateway adapter (the fake today, the live one at
the OD-01
follow-up) passes this. Subclass `AdapterContract` and supply `adapter` and `sign(body, *, secret, timestamp)`
returning the headers a verified webhook carries, plus `make_event(**fields)` returning the signed bytes of an
event. AT-PAY-03 is re-run on the live adapter before go-live."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from apps.payments.adapters import base
from apps.payments.types import EventKind


class AdapterContract:
    def test_create_order_is_idempotent_on_the_receipt(self, adapter):
        expires = datetime.now(UTC) + timedelta(minutes=30)
        first = adapter.create_order(
            receipt="PY-ABCDEFGH", amount_paise=5000, currency="INR", expires_at=expires
        )
        again = adapter.create_order(
            receipt="PY-ABCDEFGH", amount_paise=5000, currency="INR", expires_at=expires
        )
        other = adapter.create_order(
            receipt="PY-ABCDEFGJ", amount_paise=5000, currency="INR", expires_at=expires
        )
        assert first == again and first != other

    def test_checkout_params_are_publishable_strings_only(self, adapter):
        params = adapter.checkout_params(gateway_order_id="order_x")
        assert all(isinstance(k, str) and isinstance(v, str) for k, v in params.items())
        assert not any("secret" in k.lower() for k in params)

    def test_a_signed_body_verifies_and_every_tamper_is_rejected(self, adapter, sign, make_event, secret):
        body = make_event(
            event="payment.captured",
            order_id="order_1",
            payment_id="pay_1",
            receipt="PY-ABCDEFGH",
            amount=5000,
        )
        now = datetime.now(UTC)
        stamp = int(now.timestamp())
        verified = adapter.verify(body=body, headers=sign(body, secret=secret, timestamp=stamp), now=now)
        assert isinstance(verified, base.Verified) and verified.body == body
        assert adapter.verify(
            body=body + b" ", headers=sign(body, secret=secret, timestamp=stamp), now=now
        ) == base.Rejection(base.SIGNATURE_INVALID)
        assert adapter.verify(body=body, headers={}, now=now) == base.Rejection(base.SIGNATURE_MISSING)
        assert (
            adapter.verify(body=b"", headers=sign(b"", secret=secret, timestamp=stamp), now=now).code
            == base.MALFORMED
        )
        assert adapter.verify(body=b"x" * 65_537, headers={}, now=now).code == base.TOO_LARGE

    def test_the_replay_window_is_300_seconds_back_and_60_ahead(self, adapter, sign, make_event, secret):
        body = make_event(
            event="payment.captured",
            order_id="order_1",
            payment_id="pay_1",
            receipt="PY-ABCDEFGH",
            amount=5000,
        )
        now = datetime.now(UTC)
        stamp = int(now.timestamp())
        assert isinstance(
            adapter.verify(body=body, headers=sign(body, secret=secret, timestamp=stamp - 299), now=now),
            base.Verified,
        )
        assert (
            adapter.verify(body=body, headers=sign(body, secret=secret, timestamp=stamp - 301), now=now).code
            == base.TIMESTAMP_OUT_OF_RANGE
        )
        assert (
            adapter.verify(body=body, headers=sign(body, secret=secret, timestamp=stamp + 61), now=now).code
            == base.TIMESTAMP_OUT_OF_RANGE
        )

    def test_parse_gives_validated_scalars_and_an_event_key_from_the_signed_bytes(self, adapter, make_event):
        body = make_event(
            event="payment.captured",
            order_id="order_1",
            payment_id="pay_1",
            receipt="PY-ABCDEFGH",
            amount=5000,
            event_id="evt_k1",
        )
        event = adapter.parse(verified=base.Verified(body=body, signature="s", signed_at=None))
        assert event.kind is EventKind.CAPTURED and event.event_key == "evt:evt_k1"
        assert (event.gateway_order_id, event.gateway_payment_id, event.payment_ref) == (
            "order_1",
            "pay_1",
            "PY-ABCDEFGH",
        )
        assert (event.amount_paise, event.currency) == (5000, "INR")

    def test_an_invalid_field_makes_the_event_other_keyed_by_the_hash(self, adapter, make_event):
        body = make_event(
            event="payment.captured",
            order_id="order_1",
            payment_id="pay_1",
            receipt="PY-ABCDEFGH",
            amount=True,
        )
        event = adapter.parse(verified=base.Verified(body=body, signature="s", signed_at=None))
        assert (
            event.kind is EventKind.OTHER
            and event.event_key.startswith("sha256:")
            and event.gateway_order_id is None
        )
        junk = adapter.parse(verified=base.Verified(body=b"\xff\x00{", signature="s", signed_at=None))
        assert junk.kind is EventKind.OTHER

    def test_events_normalise_to_the_kinds_the_core_knows(self, adapter, make_event):
        for name, kind in (
            ("payment.attempt_failed", EventKind.ATTEMPT_FAILED),
            ("order.failed", EventKind.ORDER_FAILED),
            ("payment.cancelled", EventKind.CANCELLED),
            ("payment.refunded", EventKind.REFUNDED),
            ("payment.disputed", EventKind.DISPUTED),
            ("unheard.of", EventKind.OTHER),
        ):
            body = make_event(
                event=name, order_id="order_1", payment_id="pay_1", receipt="PY-ABCDEFGH", amount=5000
            )
            assert (
                adapter.parse(verified=base.Verified(body=body, signature="s", signed_at=None)).kind is kind
            ), name

    @pytest.mark.parametrize(
        "broken",
        [{"order_id": None}, {"payment_id": None}, {"amount": None}, {"currency": None}, {"currency": "USD"}],
    )
    def test_a_capture_without_its_order_payment_amount_or_inr_binding_is_never_a_capture(
        self, adapter, make_event, broken
    ):
        fields = {"order_id": "order_1", "payment_id": "pay_1", "receipt": "PY-ABCDEFGH", "amount": 5000}
        body = make_event(event="payment.captured", **{**fields, "currency": "INR", **broken})
        event = adapter.parse(verified=base.Verified(body=body, signature="s", signed_at=None))
        assert event.kind is EventKind.OTHER

    def test_the_name_signature_and_event_key_fit_what_the_core_stores(
        self, adapter, sign, make_event, secret
    ):
        assert re.fullmatch(r"[a-z]{2,16}", adapter.name)
        body = make_event(
            event="payment.captured",
            order_id="order_1",
            payment_id="pay_1",
            receipt="PY-ABCDEFGH",
            amount=5000,
        )
        now = datetime.now(UTC)
        headers = sign(body, secret=secret, timestamp=int(now.timestamp()))
        verified = adapter.verify(body=body, headers=headers, now=now)
        assert isinstance(verified.signature, str) and 1 <= len(verified.signature) <= 512
        assert re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", adapter.parse(verified=verified).event_key)

    def test_a_signature_made_with_another_secret_is_rejected(self, adapter, sign, make_event):
        body = make_event(
            event="payment.captured",
            order_id="order_1",
            payment_id="pay_1",
            receipt="PY-ABCDEFGH",
            amount=5000,
        )
        now = datetime.now(UTC)
        headers = sign(body, secret="x" * 48, timestamp=int(now.timestamp()))
        assert adapter.verify(body=body, headers=headers, now=now) == base.Rejection(base.SIGNATURE_INVALID)

    def test_an_order_with_no_capture_fetches_as_none(self, adapter):
        order = adapter.create_order(
            receipt="PY-ABCDEFGH",
            amount_paise=5000,
            currency="INR",
            expires_at=datetime.now(UTC) + timedelta(minutes=30),
        )
        assert adapter.fetch_order(gateway_order_id=order.gateway_order_id) is None
        assert adapter.fetch_order(gateway_order_id="order_unknown") is None
