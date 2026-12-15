# ruff: noqa: E501, S101, S608  (test assertions; fixed SQL text)
"""Event-scoped announcement races under concurrency (4.7b2 R8 and R9). Run as `pytest tests_committed`.

Kept separate from `test_announcement_races.py` (which runs before `test_content_races.py` and
`test_event_races.py`): those earlier files globally delete all `events_*` tables in fixture teardown,
whereas registrations hold append-only foreign keys to `events_registerableevent` and
`events_eventconfigversion` and must run after them alphabetically. Both races register through
`checkout.submit` on free events and keep `registrations.verify.problems()` clean."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Account
from apps.content import fanout
from apps.content.models import AnnouncementDispatch
from apps.events.models import RegisterableEvent
from apps.notifications import service
from apps.notifications.models import EmailLog
from apps.registrations import checkout, selection, verify
from apps.registrations.models import Registration
from tests.content.announcement_helpers import make_announcement
from tests.registrations.helpers import make_event as make_reg_event
from tests.registrations.helpers import make_participant
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-CNT-9", "FR-CNT-8", "FR-CNT-10", "FR-CNT-11", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def only_this_races_participants(observer):
    suspend = (
        "UPDATE accounts_account SET state = 'SUSPENDED' WHERE role = 'PARTICIPANT' AND state = 'ACTIVE'"
    )
    observer.execute(suspend)
    yield
    observer.execute(suspend)


def _people(n: int) -> list[int]:
    return committed(lambda: [make_participant().pk for _ in range(n)])


def _register_free(participant_id: int, ev: RegisterableEvent) -> Registration:
    outcome = checkout.submit(
        payer_id=participant_id,
        entries=selection.Selection((selection.Entry(ev.slug, None),), 0),
        request_key=f"race-cnt-{uuid.uuid4().hex[:16]}",
        correlation_id=uuid.uuid4(),
    )
    return Registration.objects.get(order=outcome.order, participant_id=participant_id)


def _started(admin: int, event: RegisterableEvent) -> AnnouncementDispatch:
    aid = committed(
        lambda: make_announcement(admin=Account.objects.get(pk=admin), email=True, event=event).pk
    )
    assert committed(lambda: fanout.start(aid)) is True
    return AnnouncementDispatch.objects.get(announcement_id=aid)


def _rows(dispatch: AnnouncementDispatch, accounts: list[int] | None = None):
    found = EmailLog.objects.filter(correlation_id=dispatch.correlation_id, template="announcement")
    return found.filter(account_id__in=accounts) if accounts is not None else found


def test_r8_registration_cancelled_between_batch_and_deliver_marks_not_current_and_sends_nothing(observer):
    """4.7b2 R8: an `EVENT_CONFIRMED` announcement queues a row while the registration is CONFIRMED; the
    registration is CANCELLED before `deliver()` runs -> `FAILED` (`not-current`), nothing sent."""
    admin = active_admin()
    participant_id = _people(1)[0]

    def setup():
        with transaction.atomic():
            ev_ = make_reg_event(fee=0)
        reg_ = _register_free(participant_id, ev_)
        return ev_, reg_

    ev, reg = committed(setup)
    dispatch = _started(admin, ev)
    committed(lambda: fanout.run_batch(dispatch.pk))
    email_id = _rows(dispatch, [participant_id]).values_list("pk", flat=True).get()

    def cancel_reg():
        now = timezone.now()
        with transaction.atomic():
            Registration.objects.filter(pk=reg.pk).update(
                state="CANCELLED",
                cancelled_at=now,
                cancelled_by_id=participant_id,
                cancellation_reason="Participant withdrew before send",
                qr_invalidated_at=now,
            )
            RegisterableEvent.objects.filter(pk=ev.pk).update(places_taken=0)

    committed(cancel_reg)
    mail.outbox.clear()
    later = timezone.now() + timedelta(hours=2)
    assert committed(lambda: service.deliver(email_id, now=later)) == "FAILED"
    assert mail.outbox == []
    state = observer.execute(
        "SELECT state, last_error, attempts FROM notifications_emaillog WHERE id = %s",
        [email_id],
    ).fetchone()
    assert state == ("FAILED", "not-current", 0)
    assert committed(verify.problems) == []


def test_r9_concurrent_confirmation_during_batch_queues_at_most_once_and_unique_index_guards_duplicates(
    monkeypatch, observer
):
    """4.7b2 R9: confirming a registration while a batch runs for that event queues the participant once or not
    at all (never twice), and a duplicate announcement insert hits SQLSTATE 23505 on
    `notif_email_announcement_once`."""
    admin = active_admin()
    already_id, late_id = _people(2)

    def setup():
        with transaction.atomic():
            ev_ = make_reg_event(fee=0)
        _register_free(already_id, ev_)
        return ev_

    ev = committed(setup)
    dispatch = _started(admin, ev)

    results = pause_race(
        monkeypatch,
        observer,
        lambda: fanout.run_batch(dispatch.pk),
        lambda: _register_free(late_id, ev),
        owner=fanout,
        name="after_batch_locked",
        second_blocks=False,
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    committed(lambda: fanout.run_batch(dispatch.pk))

    assert _rows(dispatch, [already_id]).count() == 1
    assert _rows(dispatch, [late_id]).count() in (0, 1)

    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        EmailLog.objects.create(
            recipient="dup@example.com",
            template="announcement",
            trigger="Announcements marked for email",
            account_id=already_id,
            correlation_id=dispatch.correlation_id,
        )
    assert "notif_email_announcement_once" in str(caught.value)
    assert _rows(dispatch, [already_id]).count() == 1
    assert committed(verify.problems) == []
