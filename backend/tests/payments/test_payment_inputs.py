"""Plan section 10: every path, header, body and webhook input is pattern-checked before any query; nothing
malformed is ever a 500 (TD-14, TD-42; 4.3 L-1, 4.2a M1)."""

from __future__ import annotations

import json

import pytest

from apps.payments.models import Payment
from tests.festival.fest_helpers import client_for
from tests.payments import stub
from tests.payments.helpers import INITIATE, new_key, payer, post, signed_in, webhook

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
NASTY = [
    "",
    " ",
    "\u0000",
    "a\u0000b",
    "TP-1\u0000",
    "x" * 5000,
    "../etc",
    "TP-1; DROP TABLE",
    "💥",
    "TP-１２",
    "-1",
    "0",
    "9" * 40,
]


@pytest.mark.srs("infrastructure", scope="infrastructure")
@pytest.mark.parametrize("value", NASTY)
def test_a_malformed_target_id_or_type_is_a_clean_400_or_404_never_a_500(probe, value):
    client = signed_in(payer())
    for body in (
        {"target_type": stub.TARGET_TYPE, "target_id": value},
        {"target_type": value, "target_id": "TP-1"},
    ):
        response = post(client, INITIATE, body, HTTP_IDEMPOTENCY_KEY=new_key())
        assert response.status_code in (400, 404), (body, response.status_code)
    assert Payment.objects.count() == 0


@pytest.mark.srs("infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    "body",
    [[], "text", 5, None, {"target_type": 5, "target_id": 6}, {"target_type": [], "target_id": {}}, {}],
)
def test_a_body_that_is_not_the_exact_object_is_a_400(probe, body):
    client = signed_in(payer())
    token = client.cookies["csrftoken"].value
    response = client.generic(
        "POST",
        INITIATE,
        json.dumps(body),
        "application/json",
        HTTP_X_CSRFTOKEN=token,
        HTTP_IDEMPOTENCY_KEY=new_key(),
    )
    assert response.status_code == 400


@pytest.mark.srs("FR-API-6", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    "key", ["\u0000" * 8, "k" * 8 + "\u0000", "emoji-💥-key", "tab\tkey-12345", " " * 10]
)
def test_a_malformed_idempotency_key_is_a_400(probe, key):
    account = payer()
    target = stub.make_target(account.pk)
    response = post(
        signed_in(account),
        INITIATE,
        {"target_type": stub.TARGET_TYPE, "target_id": f"TP-{target}"},
        HTTP_IDEMPOTENCY_KEY=key,
    )
    assert response.status_code == 400 and Payment.objects.count() == 0


@pytest.mark.srs("FR-API-23", "infrastructure", scope="infrastructure")
@pytest.mark.parametrize(
    "body",
    [
        b"\x00",
        b"\xff\xfe\x00bad",
        b"[]",
        b"null",
        b'{"id": "evt_1", "payload": 5}',
        b'{"id":"' + b"x" * 200 + b'"}',
        b"\x00" * 100,
    ],
)
def test_any_signed_garbage_body_is_a_200_with_no_effect_never_a_500(probe, body):
    assert webhook(body).status_code == 200
    from apps.payments.models import WebhookReceipt

    receipt = WebhookReceipt.objects.get()
    assert receipt.outcome == "UNMATCHED" and receipt.raw_body is None


@pytest.mark.srs("FR-API-23", "infrastructure", scope="infrastructure")
def test_a_path_with_a_nul_or_a_bad_ref_is_404_and_a_wrong_method_is_405(probe):
    client = signed_in(payer())
    for ref in ("PY-%00", "PY-0000000%00", "%00", "PY-" + "0" * 30):
        assert client.get(f"/api/payments/{ref}").status_code == 404, ref
    assert post(client, "/api/payments/PY-00000000", {}).status_code == 405
    assert client_for(None).get("/api/webhooks/payment").status_code == 405
