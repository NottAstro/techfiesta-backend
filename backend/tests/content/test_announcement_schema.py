# ruff: noqa: E501, S101, S608  (test assertions; fixed SQL text)
"""The 4.7b1 schema (plan 4): every CHECK with its NULL variants, the triggers, the partial unique index and the
reverse guards of the three migrations. Constraints are matched by name, never by message."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import DatabaseError, IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.content.models import Announcement, AnnouncementDispatch
from tests.content.announcement_helpers import make_announcement, make_dispatch, make_participant, new_ref
from tests.ledger.helpers import all_immediate

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def refused(constraint: str, **changes):
    """Insert a row that differs from a valid one by `changes`; the savepoint must fail on `constraint`."""
    base = make_announcement()
    values = {
        "ref": new_ref(),
        "title": "A valid title",
        "body": "A body",
        "severity": "INFO",
        "is_pinned": False,
        "email_dispatch": False,
        "created_by": base.created_by,
        "updated_by": base.created_by,
        "version": 1,
    }
    values.update(changes)
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        Announcement.objects.create(**values)
    assert constraint in str(caught.value), (constraint, str(caught.value)[:200])


def accepted(**changes):
    base = make_announcement()
    values = {
        "ref": new_ref(),
        "title": "A valid title",
        "body": "A body",
        "severity": "INFO",
        "is_pinned": False,
        "email_dispatch": False,
        "created_by": base.created_by,
        "updated_by": base.created_by,
        "version": 1,
    }
    values.update(changes)
    with transaction.atomic():
        return Announcement.objects.create(**values)


NOW = timezone.now


@pytest.mark.srs("FR-CNT-7", scope="infrastructure")
@pytest.mark.parametrize(
    ("constraint", "changes"),
    [
        ("content_ann_ref_format", {"ref": "AN-1234567"}),
        ("content_ann_ref_format", {"ref": "AN-1234567I"}),
        ("content_ann_ref_format", {"ref": "an-12345678"}),
        ("content_ann_text", {"title": "A"}),
        ("content_ann_text", {"title": "  A "}),
        ("content_ann_text", {"body": ""}),
        ("content_ann_text", {"title": "Bad =? title"}),
        ("content_ann_text", {"body": "y" * 5001}),
        ("content_ann_severity", {"severity": "LOW"}),
        ("content_ann_window", {"published_at": NOW(), "expires_at": NOW() - timedelta(hours=1)}),
        ("content_ann_email_ack", {"email_dispatch": True}),
        ("content_ann_version_positive", {"version": 0}),
    ],
)
def test_every_announcement_check_refuses_its_bad_row(constraint, changes):
    refused(constraint, **changes)


def test_a_draft_may_carry_an_expiry_and_a_published_row_may_not_end_before_it_starts():
    accepted(published_at=None, expires_at=NOW() + timedelta(days=1))
    accepted(published_at=NOW(), expires_at=NOW() + timedelta(days=1))
    accepted(published_at=NOW(), expires_at=None)
    # One instant: two NOW() calls differ by microseconds on a fast clock, and that is a valid window.
    instant = NOW()
    refused("content_ann_window", published_at=instant, expires_at=instant)


def test_the_title_length_boundaries_are_2_and_150():
    accepted(title="ab")
    accepted(title="x" * 150)
    with pytest.raises(DatabaseError), transaction.atomic():
        Announcement.objects.create(**_values(title="x" * 151))
    refused("content_ann_text", title=" a ")


def _values(**changes):
    base = make_announcement()
    values = {
        "ref": new_ref(),
        "title": "A valid title",
        "body": "A body",
        "severity": "INFO",
        "is_pinned": False,
        "email_dispatch": False,
        "created_by": base.created_by,
        "updated_by": base.created_by,
        "version": 1,
    }
    values.update(changes)
    return values


def test_event_scoped_email_and_acknowledgement_constraints(
    event,
):
    """AN-7 & 4.7b2: acknowledgement CHECK remains; interim event-scope CHECK was dropped by 0003."""
    refused("content_ann_email_ack", email_dispatch=True, email_acknowledged_at=None)
    refused("content_ann_email_ack", email_dispatch=True, email_acknowledged_at=None, event=event)
    accepted(email_dispatch=True, email_acknowledged_at=NOW())
    accepted(email_dispatch=True, email_acknowledged_at=NOW(), event=event)
    accepted(event=event, email_dispatch=False)


@pytest.mark.parametrize(
    "changes",
    [
        {"unpublished_at": NOW(), "unpublished_by": "ADMIN", "unpublish_reason": None, "published_at": NOW()},
        {"unpublished_at": NOW(), "unpublished_by": None, "unpublish_reason": "r", "published_at": NOW()},
        {"unpublished_at": NOW(), "unpublished_by": "ADMIN", "unpublish_reason": "  ", "published_at": NOW()},
        {"unpublished_at": NOW(), "unpublished_by": "ADMIN", "unpublish_reason": "r", "published_at": None},
        {"unpublished_at": None, "unpublished_by": "ADMIN", "unpublish_reason": None},
        {"unpublished_at": None, "unpublished_by": None, "unpublish_reason": "r"},
    ],
    ids=["no-reason", "no-actor", "blank-reason", "never-published", "actor-alone", "reason-alone"],
)
def test_the_unpublish_shape_check_refuses_every_partial_shape_including_null_variants(changes):
    admin = make_announcement().created_by
    changes = {k: (admin if v == "ADMIN" else v) for k, v in changes.items()}
    refused("content_ann_unpublish_shape", **changes)
    accepted(unpublished_at=NOW(), unpublished_by=admin, unpublish_reason="Withdrawn", published_at=NOW())


@pytest.mark.parametrize(
    ("constraint", "changes"),
    [
        ("content_dispatch_shape", {"audience": "EVERYONE"}),
        ("content_dispatch_shape", {"rate_per_minute": 0}),
        ("content_dispatch_shape", {"rate_per_minute": 101}),
        ("content_dispatch_shape", {"queued_count": -1}),
        ("content_dispatch_shape", {"suppressed_count": -1}),
        ("content_dispatch_shape", {"severity": "LOW"}),
        ("content_dispatch_shape", {"state": "DONE"}),
        ("content_dispatch_shape", {"state": "QUEUED", "fanned_out_at": None}),
        ("content_dispatch_shape", {"state": "CANCELLED", "cancelled_at": None}),
        ("content_dispatch_shape", {"state": "FANNING_OUT", "cancelled_at": "NOW"}),
    ],
)
def test_the_dispatch_shape_check_refuses_every_bad_row(constraint, changes):
    announcement = make_announcement(email=True)
    values = {
        "announcement": announcement,
        "correlation_id": uuid.uuid4(),
        "title": "t",
        "body": "b",
        "severity": "INFO",
        "audience": "ALL_PARTICIPANTS",
        "rate_per_minute": 60,
        "state": "FANNING_OUT",
        "queued_count": 0,
        "suppressed_count": 0,
        "started_at": NOW(),
        "fanned_out_at": None,
        "cancelled_at": None,
    }
    values.update({k: (NOW() if v == "NOW" else v) for k, v in changes.items()})
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        AnnouncementDispatch.objects.create(**values)
    allowed = (
        ("content_dispatch_shape", "content_dispatch_audience_event")
        if changes == {"audience": "EVERYONE"}
        else (constraint,)
    )
    assert any(name in str(caught.value) for name in allowed)


def test_one_dispatch_per_announcement_and_one_per_correlation_id():
    announcement = make_announcement(email=True)
    first = make_dispatch(announcement)
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        make_dispatch(announcement)
    assert "content_dispatch_announcement_key" in str(caught.value)
    other = make_announcement(email=True)
    with pytest.raises(IntegrityError) as caught, transaction.atomic():
        AnnouncementDispatch.objects.create(
            announcement=other,
            correlation_id=first.correlation_id,
            title="t",
            body="b",
            severity="INFO",
            audience="ALL_PARTICIPANTS",
            rate_per_minute=60,
            state="CANCELLED",
            queued_count=0,
            suppressed_count=0,
            started_at=NOW(),
            cancelled_at=NOW(),
        )
    assert "content_dispatch_correlation_key" in str(caught.value)


# --- the triggers -------------------------------------------------------------------------------------


def sql_refused(statement: str, params=(), *, message: str):
    with pytest.raises(DatabaseError) as caught, transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(statement, list(params))
    assert message in str(caught.value), str(caught.value)[:200]


@pytest.mark.srs("FR-CNT-10", scope="infrastructure")
def test_an_announcement_and_a_dispatch_can_never_be_deleted_or_truncated():
    row = make_announcement(email=True)
    dispatch = make_dispatch(row)
    all_immediate()  # no deferred foreign-key check may be pending when TRUNCATE runs
    sql_refused("DELETE FROM content_announcement WHERE id = %s", [row.pk], message="never deleted")
    sql_refused("TRUNCATE content_announcement CASCADE", message="never deleted")
    sql_refused(
        "DELETE FROM content_announcementdispatch WHERE id = %s", [dispatch.pk], message="never deleted"
    )
    sql_refused("TRUNCATE content_announcementdispatch", message="never deleted")


@pytest.mark.srs("FR-CNT-10", scope="infrastructure")
def test_the_identity_columns_never_change_and_every_update_raises_the_version_by_one():
    row = make_announcement()
    other = make_participant(role="ADMIN")
    sql_refused(
        "UPDATE content_announcement SET ref = %s, version = version + 1 WHERE id = %s",
        [new_ref(), row.pk],
        message="never change",
    )
    sql_refused(
        "UPDATE content_announcement SET created_by_id = %s, version = version + 1 WHERE id = %s",
        [other.pk, row.pk],
        message="never change",
    )
    sql_refused(
        "UPDATE content_announcement SET created_at = created_at - interval '1 day', version = version + 1 "
        "WHERE id = %s",
        [row.pk],
        message="never change",
    )
    sql_refused(
        "UPDATE content_announcement SET title = 'Changed' WHERE id = %s", [row.pk], message="version by one"
    )
    sql_refused(
        "UPDATE content_announcement SET title = 'Changed', version = version + 2 WHERE id = %s",
        [row.pk],
        message="version by one",
    )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE content_announcement SET title = 'Changed', version = version + 1 WHERE id = %s", [row.pk]
        )
    assert Announcement.objects.get(pk=row.pk).version == 2


@pytest.mark.srs("FR-CNT-10", scope="infrastructure")
def test_an_unpublished_announcement_is_frozen_completely():
    """AN-3. Mutation caught: a terminal row that still changes."""
    row = make_announcement(unpublished=True)
    sql_refused(
        "UPDATE content_announcement SET title = 'Back', version = version + 1 WHERE id = %s",
        [row.pk],
        message="can no longer change",
    )
    sql_refused(
        "UPDATE content_announcement SET is_pinned = true, version = version + 1 WHERE id = %s",
        [row.pk],
        message="can no longer change",
    )


@pytest.mark.srs("FR-CNT-6", scope="infrastructure")
def test_a_published_time_may_change_only_while_it_is_null_or_in_the_future():
    draft = make_announcement(published_at=None)
    future = make_announcement(published_at=NOW() + timedelta(days=1))
    live = make_announcement()
    bump = ", version = version + 1"
    with connection.cursor() as cursor:
        cursor.execute(
            f"UPDATE content_announcement SET published_at = statement_timestamp(){bump} WHERE id = %s",
            [draft.pk],
        )
        cursor.execute(
            f"UPDATE content_announcement SET published_at = statement_timestamp() + interval '2 days'{bump} "
            "WHERE id = %s",
            [future.pk],
        )
    sql_refused(
        f"UPDATE content_announcement SET published_at = published_at + interval '1 hour'{bump} WHERE id = %s",
        [live.pk],
        message="keeps its publication time",
    )
    sql_refused(
        f"UPDATE content_announcement SET published_at = NULL{bump} WHERE id = %s",
        [live.pk],
        message="keeps its publication time",
    )


@pytest.mark.srs("FR-CNT-8", scope="infrastructure")
def test_the_email_setting_and_the_event_scope_are_fixed_once_a_dispatch_exists(event):
    """AN-7. Mutation caught: the switch or the scope changing after the email started."""
    row = make_announcement(email=True)
    make_dispatch(row)
    bump = ", version = version + 1"
    sql_refused(
        f"UPDATE content_announcement SET email_dispatch = false, email_acknowledged_at = NULL{bump} WHERE id = %s",
        [row.pk],
        message="fixed once the email started",
    )
    sql_refused(
        f"UPDATE content_announcement SET event_id = %s{bump} WHERE id = %s",
        [event.pk, row.pk],
        message="fixed once the email started",
    )
    with connection.cursor() as cursor:  # other fields still change
        cursor.execute(
            f"UPDATE content_announcement SET title = 'Still editable'{bump} WHERE id = %s", [row.pk]
        )


@pytest.mark.srs("FR-CNT-11", scope="infrastructure")
def test_a_dispatch_keeps_its_snapshot_only_moves_forward_and_never_lowers_a_counter():
    """AN-9, AN-13. Mutation caught: a snapshot that changes, a backwards state edge, a decreasing counter."""
    row = make_announcement(email=True)
    dispatch = make_dispatch(row, state="FANNING_OUT")
    for column, value in (
        ("title", "'Other'"),
        ("body", "'Other'"),
        ("severity", "'URGENT'"),
        ("rate_per_minute", "7"),
        ("started_at", "started_at - interval '1 day'"),
        ("correlation_id", "gen_random_uuid()"),
        ("announcement_id", f"{make_announcement().pk}"),
    ):
        sql_refused(
            f"UPDATE content_announcementdispatch SET {column} = {value} WHERE id = %s",
            [dispatch.pk],
            message="keeps its snapshot",
        )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE content_announcementdispatch SET queued_count = 5, suppressed_count = 2, cursor_account_id = 9 "
            "WHERE id = %s",
            [dispatch.pk],
        )
    for assignment in (
        "queued_count = 4",
        "suppressed_count = 1",
        "cursor_account_id = 8",
        "cursor_account_id = NULL",
    ):
        sql_refused(
            f"UPDATE content_announcementdispatch SET {assignment} WHERE id = %s",
            [dispatch.pk],
            message="never decrease",
        )
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE content_announcementdispatch SET state = 'QUEUED', fanned_out_at = statement_timestamp() "
            "WHERE id = %s",
            [dispatch.pk],
        )
        cursor.execute(
            "UPDATE content_announcementdispatch SET state = 'CANCELLED', cancelled_at = statement_timestamp() "
            "WHERE id = %s",
            [dispatch.pk],
        )
    for state in ("FANNING_OUT", "QUEUED"):
        sql_refused(
            f"UPDATE content_announcementdispatch SET state = '{state}', cancelled_at = NULL, "
            "fanned_out_at = statement_timestamp() WHERE id = %s",
            [dispatch.pk],
            message="only moves forward",
        )


def test_a_queued_dispatch_cannot_go_back_to_fanning_out():
    dispatch = make_dispatch(make_announcement(email=True), state="QUEUED")
    sql_refused(
        "UPDATE content_announcementdispatch SET state = 'FANNING_OUT' WHERE id = %s",
        [dispatch.pk],
        message="only moves forward",
    )


@pytest.mark.srs("FR-CNT-11", scope="infrastructure")
def test_the_partial_unique_index_covers_only_announcement_emails():
    from apps.notifications.models import EmailLog

    person = make_participant()
    cid = uuid.uuid4()
    for template, expect_refused in (("announcement", True), ("password_changed", False)):
        EmailLog.objects.create(
            recipient="a@example.com", template=template, trigger="t", account=person, correlation_id=cid
        )
        if expect_refused:
            with pytest.raises(IntegrityError) as caught, transaction.atomic():
                EmailLog.objects.create(
                    recipient="a@example.com",
                    template=template,
                    trigger="t",
                    account=person,
                    correlation_id=cid,
                )
            assert "notif_email_announcement_once" in str(caught.value)
        else:
            EmailLog.objects.create(
                recipient="a@example.com", template=template, trigger="t", account=person, correlation_id=cid
            )


# --- the reverse guards (TD-42) -----------------------------------------------------------------------


def _restore(executor: MigrationExecutor, app: str) -> None:
    # Deliberate change (4.9c integration): every app, because `challenges` depends on `notifications`.
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())


def _exists(table: str) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass(%s) IS NOT NULL", [f"public.{table}"])
        return cursor.fetchone()[0]


@pytest.mark.srs("FR-CNT-7", scope="infrastructure")
def test_content_0002_refuses_to_reverse_while_an_announcement_exists_and_round_trips_when_none_does():
    all_immediate()
    make_announcement()
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="announcements exist"):
            executor.migrate([("content", "0001_initial")])
        assert _exists("content_announcement")
    finally:
        _restore(executor, "content")
    assert Announcement.objects.exists()


@pytest.mark.srs("FR-CNT-7", scope="infrastructure")
def test_content_0002_round_trips_with_no_rows():
    all_immediate()
    executor = MigrationExecutor(connection)
    try:
        for _ in range(2):
            executor.loader.build_graph()
            executor.migrate([("content", "0001_initial")])
            assert not _exists("content_announcement") and not _exists("content_announcementdispatch")
            _restore(executor, "content")
            assert _exists("content_announcement") and _exists("content_announcementdispatch")
    finally:
        _restore(executor, "content")


@pytest.mark.srs("FR-CNT-16", scope="infrastructure")
def test_notifications_0003_refuses_to_reverse_while_a_preference_or_an_announcement_email_exists():
    from apps.notifications.models import EmailLog, NotificationPreference

    all_immediate()
    person = make_participant()
    NotificationPreference.objects.create(account=person, announcement_email=False)
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="preferences or announcement emails exist"):
            executor.migrate([("notifications", "0002_email_templates")])
    finally:
        _restore(executor, "notifications")
    NotificationPreference.objects.all().delete()
    EmailLog.objects.create(
        recipient="a@example.com",
        template="announcement",
        trigger="t",
        account=person,
        correlation_id=uuid.uuid4(),
    )
    try:
        with pytest.raises(RuntimeError, match="preferences or announcement emails exist"):
            executor.loader.build_graph()
            executor.migrate([("notifications", "0002_email_templates")])
    finally:
        _restore(executor, "notifications")
    EmailLog.objects.all().delete()
    try:
        executor.loader.build_graph()
        executor.migrate([("notifications", "0002_email_templates")])
        assert not _exists("notifications_notificationpreference")
    finally:
        _restore(executor, "notifications")
    assert _exists("notifications_notificationpreference")


@pytest.mark.srs("FR-CNT-11", scope="infrastructure")
def test_festival_0011_reverse_refuses_while_the_rate_is_not_the_default_and_round_trips_at_the_default():
    all_immediate()
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE festival_platformsettings SET announcement_emails_per_minute = 30 WHERE id = 1"
        )
    executor = MigrationExecutor(connection)
    try:
        with pytest.raises(RuntimeError, match="not the default"):
            executor.migrate([("festival", "0010_topup_settings")])
    finally:
        _restore(executor, "festival")
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE festival_platformsettings SET announcement_emails_per_minute = 60 WHERE id = 1"
        )
    try:
        executor.loader.build_graph()
        executor.migrate([("festival", "0010_topup_settings")])
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT count(*) FROM information_schema.columns WHERE table_name = 'festival_platformsettings' "
                "AND column_name = 'announcement_emails_per_minute'"
            )
            assert cursor.fetchone()[0] == 0
    finally:
        _restore(executor, "festival")


@pytest.mark.srs("FR-CNT-11", scope="infrastructure")
def test_the_rate_check_refuses_0_and_101_and_the_default_is_60():
    with connection.cursor() as cursor:
        cursor.execute("SELECT announcement_emails_per_minute FROM festival_platformsettings WHERE id = 1")
        assert cursor.fetchone()[0] == 60
    for value in (0, 101, -1):
        sql_refused(
            "UPDATE festival_platformsettings SET announcement_emails_per_minute = %s WHERE id = 1",
            [value],
            message="festival_ps_",
        )
