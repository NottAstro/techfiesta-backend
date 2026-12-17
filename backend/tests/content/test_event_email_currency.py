# ruff: noqa: E501, S101
"""Slice 4.7b2: event-scoped announcement currency check (`is_current`) before delivery."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts.models import AccountState
from apps.content import fanout
from apps.content.models import AnnouncementDispatch
from apps.notifications import service as email_service
from apps.notifications.models import EmailLog
from apps.registrations.models import Registration
from tests.content.announcement_helpers import make_announcement
from tests.content.test_at_cnt_02_event_email import _reg
from tests.festival.fest_helpers import make_account

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-CNT-9", "FR-CNT-8")
def test_cancelled_or_suspended_registrant_before_send_becomes_not_current(public_event):
    p_suspended = make_account("PARTICIPANT")
    p_cancel = make_account("PARTICIPANT")
    p_checked = make_account("PARTICIPANT")
    _reg(p_suspended, public_event, state="CONFIRMED")
    r_cancel = _reg(p_cancel, public_event, state="CONFIRMED")
    _reg(p_checked, public_event, state="CHECKED_IN")

    make_announcement(event=public_event, email=True)
    summary = fanout.run()
    assert summary["queued"] == 3
    dispatch = AnnouncementDispatch.objects.get()

    now = timezone.now()
    type(p_suspended).objects.filter(pk=p_suspended.pk).update(state=AccountState.SUSPENDED)
    Registration.objects.filter(pk=r_cancel.pk).update(
        state="CANCELLED",
        cancelled_at=now,
        cancelled_by=p_cancel,
        cancellation_reason="Cancelled",
        qr_invalidated_at=now,
    )

    mail.outbox.clear()
    suspended_row = EmailLog.objects.get(correlation_id=dispatch.correlation_id, account=p_suspended)
    cancel_row = EmailLog.objects.get(correlation_id=dispatch.correlation_id, account=p_cancel)
    ok_row = EmailLog.objects.get(correlation_id=dispatch.correlation_id, account=p_checked)

    assert email_service.deliver(suspended_row.pk, now=timezone.now() + timedelta(seconds=1)) == "FAILED"
    assert email_service.deliver(cancel_row.pk, now=timezone.now() + timedelta(seconds=1)) == "FAILED"
    assert email_service.deliver(ok_row.pk, now=timezone.now() + timedelta(seconds=1)) == "SENT"

    suspended_row.refresh_from_db()
    cancel_row.refresh_from_db()
    assert (suspended_row.state, suspended_row.last_error, suspended_row.attempts) == (
        "FAILED",
        "not-current",
        0,
    )
    assert (cancel_row.state, cancel_row.last_error, cancel_row.attempts) == ("FAILED", "not-current", 0)
    assert [m.to for m in mail.outbox] == [[p_checked.email]]
