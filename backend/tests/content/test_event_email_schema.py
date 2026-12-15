# ruff: noqa: E501, S101
"""Slice 4.7b2 schema constraints, composite FK, trigger immutability, and 0003 reverse guard."""

from __future__ import annotations

import uuid

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.content.models import AnnouncementDispatch, DispatchAudience, DispatchState
from tests.content.announcement_helpers import make_announcement
from tests.ledger.helpers import all_immediate

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


@pytest.mark.srs("FR-CNT-9", scope="infrastructure")
def test_dispatch_audience_event_constraints_and_composite_fk(event, public_event):
    now = timezone.now()
    global_ann = make_announcement()
    with pytest.raises(IntegrityError) as err1, transaction.atomic():
        AnnouncementDispatch.objects.create(
            announcement=global_ann,
            correlation_id=uuid.uuid4(),
            title="t",
            body="b",
            severity="INFO",
            audience=DispatchAudience.ALL_PARTICIPANTS,
            event=event,
            rate_per_minute=60,
            state=DispatchState.FANNING_OUT,
            queued_count=0,
            suppressed_count=0,
            started_at=now,
        )
    assert "content_dispatch_audience_event" in str(err1.value)

    scoped_ann = make_announcement(event=public_event, email=True)
    with pytest.raises(IntegrityError) as err2, transaction.atomic():
        AnnouncementDispatch.objects.create(
            announcement=scoped_ann,
            correlation_id=uuid.uuid4(),
            title="t",
            body="b",
            severity="INFO",
            audience=DispatchAudience.EVENT_CONFIRMED,
            event=None,
            rate_per_minute=60,
            state=DispatchState.FANNING_OUT,
            queued_count=0,
            suppressed_count=0,
            started_at=now,
        )
    assert "content_dispatch_audience_event" in str(err2.value)

    with pytest.raises(IntegrityError) as err3, transaction.atomic():
        AnnouncementDispatch.objects.create(
            announcement=scoped_ann,
            correlation_id=uuid.uuid4(),
            title="t",
            body="b",
            severity="INFO",
            audience=DispatchAudience.EVENT_CONFIRMED,
            event=event,
            rate_per_minute=60,
            state=DispatchState.FANNING_OUT,
            queued_count=0,
            suppressed_count=0,
            started_at=now,
        )
    assert "content_dispatch_event_fk" in str(err3.value)

    valid = AnnouncementDispatch.objects.create(
        announcement=scoped_ann,
        correlation_id=uuid.uuid4(),
        title="t",
        body="b",
        severity="INFO",
        audience=DispatchAudience.EVENT_CONFIRMED,
        event=public_event,
        rate_per_minute=60,
        state=DispatchState.FANNING_OUT,
        queued_count=0,
        suppressed_count=0,
        started_at=now,
    )
    with pytest.raises(IntegrityError, match="snapshot, audience, rate and identity"), transaction.atomic():
        AnnouncementDispatch.objects.filter(pk=valid.pk).update(event=event)


@pytest.mark.srs("FR-CNT-9", scope="infrastructure")
def test_content_0003_round_trips_twice_with_no_rows():
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        for _ in range(2):
            executor.loader.build_graph()
            executor.migrate([("content", "0002_announcements")])
            executor.loader.build_graph()
            executor.migrate([("content", "0003_event_scoped_email")])
    finally:
        executor.loader.build_graph()
        executor.migrate([("content", "0003_event_scoped_email")])


@pytest.mark.srs("FR-CNT-9", scope="infrastructure")
def test_content_0003_reverse_guard_refuses_while_event_email_exists(public_event):
    all_immediate()
    make_announcement(event=public_event, email=True)
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="event-scoped announcement emails exist"):
            executor.migrate([("content", "0002_announcements")])
    finally:
        executor.loader.build_graph()
        executor.migrate([("content", "0003_event_scoped_email")])
