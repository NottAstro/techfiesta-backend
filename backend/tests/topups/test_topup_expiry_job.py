# ruff: noqa: E501  (long docstrings and fixed SQL text)
"""The expiry job (TU-16; FR-PAY-11): `acquire(CLOSE, skip_locked)`, a re-check, `close_open`, then the close."""

from __future__ import annotations

import logging

import pytest
from django.conf import settings

from apps.audit.models import AuditLog
from apps.payments import api
from apps.payments.payables import ClosedPayments, PaymentBusy
from apps.topups import expiry, payable
from apps.topups.tasks import expire_due
from tests.payments.helpers import refresh
from tests.topups import world as tw

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _two(advance=None):
    tw.open_topups(10)
    client = tw.signed_in()
    first, second = tw.started(client, 10000), tw.started(client, 20000)
    return client, first, second


@pytest.mark.srs("FR-PAY-11", scope="infrastructure")
def test_lapsed_top_ups_become_expired_and_their_open_payments_are_closed(advance):
    client, first, second = _two()
    payment = tw.paying(client, first["id"])
    assert expiry.expire_due().done == 0  # nothing is due yet
    advance(24 * 3600)
    report = expiry.expire_due()
    assert (report.done, report.errors) == (2, 0)
    for ref in (first["id"], second["id"]):
        row = tw.topup(ref)
        assert (row.state, row.close_reason, row.credit_entry_id) == ("UNFULFILLED", "EXPIRED", None)
    assert refresh(payment).state == "EXPIRED"
    assert AuditLog.objects.filter(action="topups.closed").count() == 2
    assert expiry.expire_due().done == 0  # idempotent


@pytest.mark.srs("FR-PAY-11", scope="infrastructure")
def test_a_busy_top_up_is_skipped_and_an_error_is_isolated(advance, monkeypatch, caplog):
    client, first, second = _two()
    advance(24 * 3600)
    real = payable.TopupPayable.acquire

    def busy_for_first(self, *, target_id, purpose, actor_id, skip_locked):
        if target_id == tw.topup(first["id"]).pk:
            return None  # the row is held elsewhere (SKIP LOCKED gave nothing)
        return real(self, target_id=target_id, purpose=purpose, actor_id=actor_id, skip_locked=skip_locked)

    with monkeypatch.context() as patched:
        patched.setattr(payable.TopupPayable, "acquire", busy_for_first)
        report = expiry.expire_due()
    assert (report.done, report.skipped) == (1, 1)
    assert tw.topup(first["id"]).state == "AWAITING_PAYMENT" and tw.topup(second["id"]).state == "UNFULFILLED"

    def boom(*args, **kwargs):
        raise RuntimeError("planted")

    monkeypatch.setattr(expiry, "_expire_locked", boom)
    with caplog.at_level(logging.ERROR, logger="apps.topups.expiry"):
        report = expiry.expire_due()
    assert (report.done, report.errors) == (0, 1) and report.refs == [first["id"]]
    assert tw.topup(first["id"]).state == "AWAITING_PAYMENT"


@pytest.mark.srs("FR-PAY-11", scope="infrastructure")
def test_a_busy_payment_skips_the_top_up_and_a_planted_success_logs_an_error_and_rolls_back(
    advance, monkeypatch, caplog
):
    client, first, _ = _two()
    payment = tw.paying(client, first["id"])
    advance(24 * 3600)

    def busy(**kwargs):
        raise PaymentBusy("held")

    monkeypatch.setattr(api, "close_open", busy)
    report = expiry.expire_due()  # both lapsed top-ups meet the busy payment helper
    assert (report.done, report.skipped, report.errors) == (0, 2, 0)
    assert tw.topup(first["id"]).state == "AWAITING_PAYMENT"
    view = api.open_payment(target_type="TOPUP", target_id=payment.target_id)

    def success(**kwargs):
        return ClosedPayments(closed=(), succeeded=view)

    monkeypatch.setattr(api, "close_open", success)
    with caplog.at_level(logging.ERROR, logger="apps.topups.expiry"):
        report = expiry.expire_due()
    assert report.done == 0
    assert any("succeeded" in r.getMessage() for r in caplog.records)
    assert tw.topup(first["id"]).state == "AWAITING_PAYMENT"  # rolled back, never expired over a success


@pytest.mark.srs("FR-PAY-11", scope="infrastructure")
def test_the_beat_entry_and_the_task_exist():
    entry = settings.CELERY_BEAT_SCHEDULE["expire-due-topups"]
    assert entry == {"task": "topups.expire_due", "schedule": 60.0}
    assert expire_due.name == "topups.expire_due"
    assert expire_due.run() == 0
