"""Review M-2 / plan PY-17: forged webhook traffic cannot grow the audit log without bound. Rejections are
counted
per address (an IPv6 address by its /64) and in total; a verified webhook is never throttled and never
consults the store; an unavailable store answers 503 and writes no audit row."""

from __future__ import annotations

import pytest
from django.test import Client

from apps.accounts import throttles
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from tests.payments import stub
from tests.payments.helpers import WEBHOOK, capture_event, payer, signed_in, started, webhook

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def forge(address: str = "203.0.113.9"):
    return Client().generic("POST", WEBHOOK, b"{}", "application/json", REMOTE_ADDR=address)


def rows() -> int:
    return AuditLog.objects.filter(action="payments.webhook_rejected").count()


def limit() -> int:
    return PlatformSettings.objects.get(pk=1).login_failures_per_ip


@pytest.mark.srs("FR-PAY-6", "infrastructure", scope="infrastructure")
def test_rejections_per_address_stop_being_audited_at_the_limit(caplog):
    PlatformSettings.objects.filter(pk=1).update(login_failures_per_ip=3)
    assert [forge().status_code for _ in range(3)] == [400, 400, 400]
    assert rows() == 3
    over = forge()
    assert over.status_code == 429 and over.json()["code"] == "RATE_LIMITED" and over["Retry-After"]
    assert rows() == 3  # logged, not audited
    assert any("limit is reached" in r.getMessage() for r in caplog.records)
    assert forge("203.0.113.10").status_code == 400  # another address still gets its own allowance


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_an_ipv6_address_is_counted_by_its_slash_64():
    PlatformSettings.objects.filter(pk=1).update(login_failures_per_ip=2)
    assert forge("2001:db8:1:2::1").status_code == 400
    assert forge("2001:db8:1:2:ffff::9").status_code == 400  # a different address in the same /64
    assert forge("2001:db8:1:2:aaaa::7").status_code == 429
    assert forge("2001:db8:1:3::1").status_code == 400  # the next /64 is a new counter


@pytest.mark.srs("infrastructure", scope="infrastructure")
def test_the_global_cap_bounds_audit_growth_across_many_addresses():
    PlatformSettings.objects.filter(pk=1).update(login_failures_per_ip=1)  # per address 1, global 10
    statuses = [forge(f"198.51.100.{n}").status_code for n in range(1, 14)]
    assert statuses[:10] == [400] * 10 and set(statuses[10:]) == {429}
    assert rows() == 10


@pytest.mark.srs("FR-PAY-6", "infrastructure", scope="infrastructure")
def test_an_unavailable_store_answers_503_and_writes_no_audit_row(monkeypatch):
    def down(self, identifier):
        raise throttles.RateLimitStoreUnavailable

    monkeypatch.setattr(throttles.AttemptLimiter, "consume", down)
    response = forge()
    assert response.status_code == 503 and rows() == 0


@pytest.mark.srs("FR-PAY-7", "FR-API-23", "infrastructure", scope="infrastructure")
def test_a_verified_webhook_is_never_throttled_and_never_consults_the_store(probe, monkeypatch):
    account = payer()
    payment = started(signed_in(account), stub.make_target(account.pk))
    PlatformSettings.objects.filter(pk=1).update(login_failures_per_ip=1)
    forge()  # the address has used its allowance
    assert forge().status_code == 429

    def refuse(*args, **kwargs):
        raise AssertionError("a verified webhook consulted the rate-limit store")

    monkeypatch.setattr(throttles.AttemptLimiter, "consume", refuse)
    assert webhook(capture_event(payment), REMOTE_ADDR="203.0.113.9").status_code == 200
