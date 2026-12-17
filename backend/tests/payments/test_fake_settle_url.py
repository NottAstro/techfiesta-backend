"""`payments_fake_settle` posts only to a local server: the parsed hostname is compared exactly."""

from __future__ import annotations

import urllib.request

import pytest
from django.core.management import CommandError, call_command

from apps.payments.adapters import fake_simulator as sim

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.srs("infrastructure", scope="infrastructure"),
]


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost.example.test/api/webhooks/payment",
        "http://127.0.0.1.example.test/api/webhooks/payment",
        "http://localhost@example.test/api/webhooks/payment",
        "http://example.test\\@localhost/api/webhooks/payment",
        "https://example.test/",
        "file:///etc/hosts",
    ],
)
def test_a_url_that_only_looks_local_is_refused_before_anything_happens(url, monkeypatch, settings):
    settings.PAYMENT_PROVIDER = "fake"
    sent = []
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(sim, "capture", lambda **k: sent.append(k))
    with pytest.raises(CommandError, match="local URL"):
        call_command("payments_fake_settle", "PY-7K2M9QXA", url=url)
    assert sent == []
