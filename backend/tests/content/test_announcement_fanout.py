# ruff: noqa: E501, S101  (test assertions)
"""The announcement email: publish, fan-out, rate, snapshot, currency and unpublish (4.7b1 plan 5.4, 5.5; AN-8
to AN-14; B-1 to B-3; AT-CNT-01, AT-CNT-03; FR-CNT-8, FR-CNT-10, FR-CNT-11)."""

from __future__ import annotations

import smtplib
from datetime import timedelta

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role
from apps.audit.models import AuditLog
from apps.content import fanout
from apps.content.models import Announcement, AnnouncementDispatch, DispatchState
from apps.festival.models import PlatformSettings
from apps.notifications import service
from apps.notifications.models import EmailLog, NotificationPreference
from tests.content.announcement_helpers import (
    ADMIN_URL,
    DASHBOARD_URL,
    PUBLIC_URL,
    admin_client,
    audit_rows,
    client_for,
    create,
    make_announcement,
    make_participant,
    send,
    url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def later(minutes: int = 120):
    return timezone.now() + timedelta(minutes=minutes)


def sweep(now=None) -> int:
    """What the beat sweep does: deliver every due row (at `now`, default two hours ahead)."""
    sent = 0
    for email_id in service.due_email_ids(now=now or later(), limit=100_000):
        if service.deliver(email_id, now=now or later()) is not None:
            sent += 1
    return sent


def publish_with_email(client, **fields):
    response = create(
        client,
        published_at=timezone.now().isoformat(),
        email_dispatch=True,
        acknowledge_email_irrevocable=True,
        **fields,
    )
    assert response.status_code == 201, response.content
    return response.json()["announcement"]


def rows_of(dispatch: AnnouncementDispatch):
    return EmailLog.objects.filter(correlation_id=dispatch.correlation_id, template="announcement")


@pytest.mark.srs("AT-CNT-01", "FR-CNT-8", "FR-CNT-11")
def test_at_cnt_01_a_platform_wide_announcement_is_public_on_the_dashboard_and_emailed_to_active_participants():
    """AT-CNT-01. The Admin publishes with email; the public API and the dashboard show it; the job queues one
    row per ACTIVE participant, not a staff account or an unverified one; the sweep sends them; the dashboard
    then shows SENT. Mutation caught: a wrong audience (B-1), a missing email, a status that never moves."""
    client = admin_client()
    people = [make_participant(name=f"Person {chr(65 + i)}") for i in range(3)]
    make_participant(state=AccountState.PENDING_OTP)
    make_participant(state=AccountState.SUSPENDED)
    make_participant(role=Role.VOLUNTEER)
    row = publish_with_email(
        client, title="Gate change", severity="IMPORTANT", body="Use **Gate 2**.\n\nBring your pass."
    )
    assert [r["id"] for r in Client_public().json()["results"]] == [row["id"]]

    summary = fanout.run()
    assert summary["started"] == 1 and summary["queued"] == 3 and summary["errors"] == 0
    dispatch = AnnouncementDispatch.objects.get()
    assert dispatch.state == DispatchState.QUEUED and dispatch.queued_count == 3 and dispatch.fanned_out_at
    assert dispatch.audience == "ALL_PARTICIPANTS" and dispatch.rate_per_minute == 60
    emails = rows_of(dispatch)
    assert sorted(emails.values_list("account_id", flat=True)) == sorted(p.pk for p in people)
    assert set(emails.values_list("trigger", flat=True)) == {"Announcements marked for email"}

    dash = client_for(people[0])
    assert dash.get(DASHBOARD_URL).json()["results"][0]["email"] == "PENDING"
    assert sweep() == 3
    assert len(mail.outbox) == 3
    first = next(m for m in mail.outbox if m.to == [people[0].email])
    assert first.subject == "Important: Gate change"
    assert "Use **Gate 2**.\n\nBring your pass." in first.body  # paragraphs kept (AN-12)
    assert first.body.startswith("Hello Person A,")
    assert dash.get(DASHBOARD_URL).json()["results"][0]["email"] == "SENT"
    detail = client.get(url(row)).json()["announcement"]["email"]
    assert (detail["state"], detail["recipients"], detail["sent"], detail["pending"]) == ("QUEUED", 3, 3, 0)
    assert audit_rows("content.announcement_email_started").count() == 1
    queued = audit_rows("content.announcement_email_queued").get()
    assert queued.metadata == {"queued": 3, "suppressed": 0} and queued.actor_role == "SYSTEM"


def Client_public():
    from django.test import Client

    return Client().get(PUBLIC_URL)


@pytest.mark.srs("FR-CNT-11")
def test_the_rows_are_staggered_by_the_rate_and_the_rate_is_copied_onto_the_dispatch():
    """AN-9. Mutation caught: `queue_bulk` dispatching on commit (N-2): the rows would all be due at once."""
    PlatformSettings.objects.filter(pk=1).update(announcement_emails_per_minute=2)
    for _ in range(5):
        make_participant()
    make_announcement(email=True)
    fanout.run()
    dispatch = AnnouncementDispatch.objects.get()
    assert dispatch.rate_per_minute == 2
    steps = [
        int((due - dispatch.started_at).total_seconds() // 60)
        for due in rows_of(dispatch).order_by("account_id").values_list("next_attempt_at", flat=True)
    ]
    assert steps == [0, 0, 1, 1, 2]
    # Changing the setting afterwards does not change a dispatch in progress.
    PlatformSettings.objects.filter(pk=1).update(announcement_emails_per_minute=100)
    assert AnnouncementDispatch.objects.get().rate_per_minute == 2
    # Nothing is sent at queue time: only the rows that are due go at a sweep.
    assert len(mail.outbox) == 0
    assert sweep(now=dispatch.started_at + timedelta(seconds=30)) == 2


@pytest.mark.srs("FR-CNT-11")
def test_batches_resume_from_the_cursor_and_each_recipient_is_queued_exactly_once(monkeypatch):
    """AN-9. Mutation caught: a cursor that does not advance (duplicates), or one that skips people."""
    monkeypatch.setattr(fanout, "BATCH_SIZE", 3)
    monkeypatch.setattr(fanout, "MAX_BATCHES_PER_RUN", 2)
    people = [make_participant() for _ in range(8)]
    make_announcement(email=True)
    first = fanout.run()
    assert first["batches"] == 2 and first["queued"] == 6
    dispatch = AnnouncementDispatch.objects.get()
    assert dispatch.state == DispatchState.FANNING_OUT and dispatch.queued_count == 6
    assert dispatch.cursor_account_id == sorted(p.pk for p in people)[5]
    second = fanout.run()
    assert second["batches"] == 1 and second["queued"] == 2
    dispatch.refresh_from_db()
    assert dispatch.state == DispatchState.QUEUED and dispatch.queued_count == 8
    ids = list(rows_of(dispatch).values_list("account_id", flat=True))
    assert len(ids) == len(set(ids)) == 8
    again = fanout.run()  # nothing left to do: no second dispatch, no more rows
    assert again["started"] == 0 and again["batches"] == 0 and rows_of(dispatch).count() == 8
    assert audit_rows("content.announcement_email_queued").count() == 1


@pytest.mark.srs("FR-CNT-11")
def test_a_full_page_of_500_then_the_rest_one_dispatch_with_a_cursor():
    """AN-9: batches of 500. 501 participants take two batches."""
    admin = make_announcement().created_by
    Account.objects.bulk_create(
        [
            Account(
                email=f"bulk{i}@example.com",
                password="!",
                role=Role.PARTICIPANT,
                participant_type="NMIMS",
                state=AccountState.ACTIVE,
                full_name="Bulk Person",
                unique_user_id=f"TF26-B{i:07d}",
            )
            for i in range(501)
        ]
    )
    assert admin
    make_announcement(email=True)
    result = fanout.run()
    assert result["batches"] == 2 and result["queued"] == 501
    assert rows_of(AnnouncementDispatch.objects.get()).count() == 501


@pytest.mark.srs("FR-CNT-16", "AT-CNT-06")
def test_an_opted_out_participant_is_counted_as_suppressed_and_gets_no_row():
    """B-3, AN-15. Mutation caught: the fan-out ignoring the preference (N-1)."""
    stays, leaves = make_participant(), make_participant()
    NotificationPreference.objects.create(account=leaves, announcement_email=False)
    make_announcement(email=True)
    fanout.run()
    dispatch = AnnouncementDispatch.objects.get()
    assert (dispatch.queued_count, dispatch.suppressed_count) == (1, 1)
    assert list(rows_of(dispatch).values_list("account_id", flat=True)) == [stays.pk]
    assert audit_rows("content.announcement_email_queued").get().metadata == {"queued": 1, "suppressed": 1}


@pytest.mark.srs("FR-CNT-8")
def test_a_scheduled_announcement_is_emailed_when_it_goes_live_not_when_it_is_saved():
    """AN-8."""
    make_participant()
    make_announcement(email=True, published_at=timezone.now() + timedelta(hours=1))
    assert fanout.run()["started"] == 0
    assert not AnnouncementDispatch.objects.exists()
    assert fanout.run(now=later(61))["started"] == 1


@pytest.mark.srs("FR-CNT-9", "FR-CNT-8")
def test_an_event_scoped_announcement_skips_if_event_hidden_or_no_provider_registered(
    event, public_event, monkeypatch, caplog
):
    """V-3 & V-7: a hidden event waits until published; missing provider fails closed (skips & logs ERROR)."""
    from apps.content import audiences

    make_participant()
    make_announcement(event=event, email=True)
    assert fanout.due_announcement_ids(timezone.now()) == []
    assert not EmailLog.objects.filter(template="announcement").exists()

    visible = make_announcement(event=public_event, email=True)
    assert fanout.due_announcement_ids(timezone.now()) == [visible.pk]
    monkeypatch.setattr(audiences, "_provider", None)
    with caplog.at_level("ERROR", logger="apps.content.fanout"):
        summary = fanout.run()
    assert summary["started"] == 0
    assert not AnnouncementDispatch.objects.exists()
    assert visible.ref in caplog.text


@pytest.mark.srs("FR-CNT-11")
def test_a_failing_send_retries_then_fails_and_shows_on_the_deliveries_route_with_the_type_only(monkeypatch):
    """AN-10. Mutation caught: a failure that vanishes, or a message with an address kept."""
    client = admin_client()
    person = make_participant()
    row = make_announcement(email=True)
    fanout.run()
    dispatch = AnnouncementDispatch.objects.get()

    def fail(self, fail_silently=False):
        raise smtplib.SMTPException(f"550 rejected for {person.email}")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", fail)
    when = later(0)
    for _ in range(service.MAX_ATTEMPTS):
        when += timedelta(minutes=30)
        sweep(now=when)
    (email,) = rows_of(dispatch)
    assert (email.state, email.attempts, email.last_error) == (
        "FAILED",
        service.MAX_ATTEMPTS,
        "SMTPException",
    )
    page = client.get(url(row.ref, "/deliveries") + "?state=FAILED").json()
    assert page["count"] == 1 and page["results"][0]["last_error"] == "SMTPException"
    assert person.email not in str(page["results"][0]["last_error"])
    body = client.get(url(row.ref)).json()["announcement"]["email"]
    assert body["failed"] == 1 and body["sent"] == 0


@pytest.mark.srs("FR-CNT-10")
def test_an_edit_after_the_email_started_changes_the_web_text_but_not_the_queued_text():
    """AN-13: the snapshot. Mutation caught: rendering from the live row."""
    client = admin_client()
    make_participant()
    row = publish_with_email(client, title="Original title", body="Original body.")
    fanout.run()
    edited = send(
        client, "PATCH", url(row), {"version": 1, "title": "Changed title", "body": "Changed body."}
    )
    assert edited.status_code == 200, edited.content
    sweep()
    (sent,) = mail.outbox
    assert sent.subject == "Important: Original title" or sent.subject.endswith("Original title")
    assert "Original body." in sent.body and "Changed" not in sent.body


@pytest.mark.srs("FR-CNT-10", "FR-CNT-16")
@pytest.mark.parametrize("why", ["unpublished", "expired", "suspended", "opted_out", "cancelled_dispatch"])
def test_a_queued_email_that_is_no_longer_current_ends_not_current_with_no_attempt(why):
    """AN-14, B-2. Mutation caught: a currency check that always passes (N-3)."""
    person = make_participant()
    row = make_announcement(email=True, published_at=timezone.now() - timedelta(days=2))
    fanout.run()
    (email,) = EmailLog.objects.filter(template="announcement")
    dispatch = AnnouncementDispatch.objects.get()
    if why == "unpublished":
        client = admin_client()
        send(client, "POST", url(row.ref, "/unpublish"), {"version": 1, "reason": "Withdrawn"})
        EmailLog.objects.filter(pk=email.pk).update(state="PENDING", last_error="")  # as if a worker held it
    elif why == "expired":
        _expire(row)
    elif why == "suspended":
        Account.objects.filter(pk=person.pk).update(state=AccountState.SUSPENDED)
    elif why == "opted_out":
        NotificationPreference.objects.create(account=person, announcement_email=False)
    else:
        AnnouncementDispatch.objects.filter(pk=dispatch.pk).update(
            state=DispatchState.CANCELLED, cancelled_at=timezone.now()
        )
    assert service.deliver(email.pk, now=later()) == "FAILED"
    email.refresh_from_db()
    assert (email.state, email.last_error, email.attempts) == ("FAILED", "not-current", 0)
    assert mail.outbox == []


def _expire(row) -> None:
    """Move the expiry into the past through a one-off trigger-safe path: a new expiry needs a version bump."""
    Announcement.objects.filter(pk=row.pk).update(expires_at=timezone.now() - timedelta(hours=1), version=2)


@pytest.mark.srs("AT-CNT-03", "FR-CNT-10")
def test_at_cnt_03_unpublish_after_some_were_sent_cancels_the_rest_and_says_what_cannot_be_recalled():
    """AT-CNT-03. Mutation caught: pending rows still sent after an unpublish, a wrong count, a missing audit
    row, or a notice that does not state the irrevocable part."""
    client = admin_client()
    people = [make_participant() for _ in range(5)]
    PlatformSettings.objects.filter(pk=1).update(announcement_emails_per_minute=1)
    row = publish_with_email(client)
    fanout.run()
    dispatch = AnnouncementDispatch.objects.get()
    assert rows_of(dispatch).count() == 5
    # The first one falls due now; the others are minutes away.
    assert sweep(now=dispatch.started_at + timedelta(seconds=10)) == 1
    assert len(mail.outbox) == 1
    done = send(client, "POST", url(row, "/unpublish"), {"version": 1, "reason": "Wrong venue announced"})
    assert done.status_code == 200, done.content
    body = done.json()
    assert (
        body["email_notice"]
        == "1 email was already sent and cannot be recalled. 4 queued emails were cancelled."
    )
    entry = audit_rows("content.announcement_unpublished", row["id"]).get()
    assert entry.reason == "Wrong venue announced"
    assert entry.metadata == {"emails_sent": 1, "emails_cancelled": 4, "emails_in_flight": 0}
    assert (
        audit_rows("content.announcement_email_cancelled", row["id"]).get().metadata["cause"] == "UNPUBLISHED"
    )
    assert sweep() == 0 and len(mail.outbox) == 1  # nothing else is ever sent
    dispatch.refresh_from_db()
    assert dispatch.state == DispatchState.CANCELLED and dispatch.cancelled_at
    cancelled = rows_of(dispatch).filter(state="FAILED", last_error="cancelled")
    assert cancelled.count() == 4
    # Gone from the public list and the dashboard.
    assert Client_public().json()["results"] == []
    assert client_for(people[0]).get(DASHBOARD_URL).json()["results"] == []
    # The create response carried the irrevocable-email warning (AN-7).
    created = create(client, email_dispatch=True, acknowledge_email_irrevocable=True).json()
    assert "cannot be recalled" in created["email_warning"]
    replay = send(client, "POST", url(row, "/unpublish"), {"version": 1, "reason": "Again"}).json()
    assert replay["replayed"] is True and replay["email_notice"].startswith("1 email was already sent")


@pytest.mark.srs("FR-CNT-10")
def test_unpublishing_while_the_fan_out_is_running_stops_it(monkeypatch):
    """B-2. The dispatch is cancelled with the announcement, so the next batch queues nobody."""
    monkeypatch.setattr(fanout, "BATCH_SIZE", 2)
    monkeypatch.setattr(fanout, "MAX_BATCHES_PER_RUN", 1)
    client = admin_client()
    for _ in range(5):
        make_participant()
    row = publish_with_email(client)
    fanout.run()
    assert AnnouncementDispatch.objects.get().state == DispatchState.FANNING_OUT
    done = send(client, "POST", url(row, "/unpublish"), {"version": 1, "reason": "Stop"})
    assert done.status_code == 200, done.content
    assert (
        done.json()["email_notice"]
        == "0 emails were already sent and cannot be recalled. 2 queued emails were cancelled."
    )
    after = fanout.run()
    assert after["batches"] == 0 and EmailLog.objects.filter(template="announcement").count() == 2


@pytest.mark.srs("FR-CNT-11")
def test_the_unique_index_makes_a_second_row_for_one_recipient_in_one_dispatch_impossible():
    """AN-10: the second layer under the cursor."""
    person = make_participant()
    make_announcement(email=True)
    fanout.run()
    dispatch = AnnouncementDispatch.objects.get()
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        EmailLog.objects.create(
            recipient=person.email,
            template="announcement",
            trigger="t",
            account=person,
            correlation_id=dispatch.correlation_id,
        )
    assert "notif_email_announcement_once" in str(caught.value)
    # Other templates are not covered by the index.
    with transaction.atomic():
        EmailLog.objects.create(
            recipient=person.email,
            template="password_changed",
            trigger="t",
            account=person,
            correlation_id=dispatch.correlation_id,
        )


def test_the_audit_trail_of_the_job_holds_no_title_body_or_address():
    """SD-88. A planted unique string in each must be absent from every audit column."""
    client = admin_client()
    person = make_participant(name="Zebulon Quux")
    publish_with_email(client, title="Plantedtitle91", body="Plantedbody92 text")
    fanout.run()
    sweep()
    blob = "".join(str(vars(row)) for row in AuditLog.objects.all())
    for needle in ("Plantedtitle91", "Plantedbody92", person.email, "Zebulon"):
        assert needle not in blob, needle


def test_the_admin_list_is_not_affected_by_the_job():
    client = admin_client()
    make_announcement()
    assert client.get(ADMIN_URL).json()["count"] == 1
