# ruff: noqa: E501, S101, S608  (test assertions; fixed SQL text)
"""Announcement email under concurrency, on real worker connections that commit (4.7b1 plan 6.2; R1 to R7).
Run as its own session: `pytest tests_committed`.

Lock order (plan 6.1): announcement, then dispatch, then email rows. Every job acquisition is `SKIP LOCKED`.

R1 unpublish against a fan-out batch, in both orders; R2 two workers starting one announcement; R3 an edit
against the dispatch start, in both orders; R4 an opt-out against a batch; R5 a crash between the email INSERT
and the cursor update; R6 an unpublish against a `deliver` in flight; R7 two Admin edits at one version. The
two-connection probe at the end shows an announcement UPDATE is a non-key update that never blocks a dispatch
insert.

Mutations (expected, not yet run; recorded at the checkpoint that runs them): R1 batch without the announcement
`FOR SHARE` re-check; R2 start without the savepoint on `content_dispatch_announcement_key`; R3 start without
`FOR SHARE`; R4 currency check removed; R5 cursor updated in a separate transaction (the unique index then
raises 23505, the second layer).

Committed announcements, dispatches and email rows cannot be deleted (append-only triggers and audit rows
reference accounts), so each race uses its own participants, and a fixture suspends the participants of earlier
races (the audit rows stay). Races call `fanout.start` and `fanout.run_batch` by id, never the whole job."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.utils import timezone

from apps.accounts.models import Account
from apps.content import announcements, fanout
from apps.content.models import Announcement, AnnouncementDispatch, DispatchState
from apps.notifications import preferences, service, templates
from apps.notifications.models import EmailLog
from tests.content.announcement_helpers import make_announcement, make_participant
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-CNT-8", "FR-CNT-10", "FR-CNT-11", "FR-CNT-16", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def only_this_races_participants(observer):
    suspend = (
        "UPDATE accounts_account SET state = 'SUSPENDED' WHERE role = 'PARTICIPANT' AND state = 'ACTIVE'"
    )
    observer.execute(suspend)
    yield
    observer.execute(suspend)


def _meta() -> dict:
    return {"correlation_id": uuid.uuid4(), "source_address": None}


def people(n: int) -> list[int]:
    return committed(lambda: [make_participant().pk for _ in range(n)])


def new_announcement(admin: int, **fields) -> int:
    return committed(lambda: make_announcement(admin=Account.objects.get(pk=admin), email=True, **fields).pk)


def started(announcement_id: int) -> AnnouncementDispatch:
    assert committed(lambda: fanout.start(announcement_id)) is True
    return AnnouncementDispatch.objects.get(announcement_id=announcement_id)


def rows(dispatch: AnnouncementDispatch, accounts: list[int] | None = None):
    found = EmailLog.objects.filter(correlation_id=dispatch.correlation_id, template="announcement")
    return found.filter(account_id__in=accounts) if accounts is not None else found


def unpublish(admin: int, announcement_id: int):
    ref = Announcement.objects.get(pk=announcement_id).ref
    version = Announcement.objects.get(pk=announcement_id).version
    return lambda: announcements.unpublish(
        actor_id=admin, ref=ref, version=version, reason="Race withdrawal", **_meta()
    )


def edit(admin: int, announcement_id: int, version: int, **fields):
    ref = Announcement.objects.get(pk=announcement_id).ref
    return lambda: announcements.update(
        actor_id=admin, ref=ref, data={"version": version, **fields}, **_meta()
    )


# --- R1 ------------------------------------------------------------------------------------------------


def test_r1_an_unpublish_waits_for_a_running_batch_then_cancels_everything_it_queued(monkeypatch, observer):
    """R1 (first order): the batch holds the announcement `FOR SHARE`; the unpublish waits, then runs after the
    batch committed, so every queued row is cancelled and `queued = sent + cancelled + in_flight`. Mutation
    (expected): a batch without the announcement lock would insert rows after the unpublish committed."""
    admin = active_admin()
    accounts = people(3)
    aid = new_announcement(admin)
    dispatch = started(aid)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: fanout.run_batch(dispatch.pk),
        unpublish(admin, aid),
        owner=fanout,
        name="after_batch_locked",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert results["first"][1]["result"] == "batch"
    result = results["second"][1]
    queued = rows(dispatch, accounts).count()
    assert queued == 3
    assert (result.sent, result.in_flight) == (0, 0) and result.cancelled >= 3
    assert not rows(dispatch).filter(state="PENDING").exists()
    # Nothing more is ever queued: the dispatch is cancelled.
    assert committed(lambda: fanout.run_batch(dispatch.pk))["result"] == "skipped"
    assert rows(dispatch, accounts).count() == 3


def test_r1_a_batch_that_finds_the_announcement_busy_skips_and_queues_nothing(monkeypatch, observer):
    """R1 (second order): the unpublish holds the announcement `FOR NO KEY UPDATE`; the batch skips at once."""
    admin = active_admin()
    accounts = people(2)
    aid = new_announcement(admin)
    dispatch = started(aid)
    results = pause_race(
        monkeypatch,
        observer,
        unpublish(admin, aid),
        lambda: fanout.run_batch(dispatch.pk),
        owner=announcements,
        name="after_announcement_locked",
        second_blocks=False,
    )
    assert results["second"][1]["result"] == "skipped", results
    assert rows(dispatch, accounts).count() == 0
    assert AnnouncementDispatch.objects.get(pk=dispatch.pk).state == DispatchState.CANCELLED
    assert committed(lambda: fanout.run_batch(dispatch.pk))["result"] == "skipped"
    assert rows(dispatch, accounts).count() == 0


# --- R2 ------------------------------------------------------------------------------------------------


def test_r2_two_workers_starting_one_announcement_make_one_dispatch(monkeypatch, observer):
    """R2. The first worker pauses holding `FOR SHARE` (compatible with the second's); the second inserts the
    dispatch and commits; the first then loses on `content_dispatch_announcement_key` in its savepoint and
    returns False. Mutation (expected): without the savepoint the first raises a 500 in the job."""
    admin = active_admin()
    accounts = people(2)
    aid = new_announcement(admin)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: fanout.start(aid),
        lambda: fanout.start(aid),
        owner=fanout,
        name="after_start_locked",
        second_blocks=False,
    )
    assert results["first"] == ("ok", False) and results["second"] == ("ok", True), results
    assert AnnouncementDispatch.objects.filter(announcement_id=aid).count() == 1
    dispatch = AnnouncementDispatch.objects.get(announcement_id=aid)
    from apps.audit.models import AuditLog

    assert (
        AuditLog.objects.filter(
            action="content.announcement_email_started", target_id=Announcement.objects.get(pk=aid).ref
        ).count()
        == 1
    )
    while committed(lambda: fanout.run_batch(dispatch.pk))["result"] == "batch" and (
        AnnouncementDispatch.objects.get(pk=dispatch.pk).state == DispatchState.FANNING_OUT
    ):
        pass
    got = list(rows(dispatch, accounts).values_list("account_id", flat=True))
    assert sorted(got) == sorted(accounts)  # each recipient exactly once


# --- R3 ------------------------------------------------------------------------------------------------


def test_r3_an_edit_in_progress_makes_the_start_skip_and_the_next_start_snapshots_the_new_text(
    monkeypatch, observer
):
    admin = active_admin()
    people(1)
    aid = new_announcement(admin, title="Old title")
    results = pause_race(
        monkeypatch,
        observer,
        edit(admin, aid, 1, title="New title", body="New body"),
        lambda: fanout.start(aid),
        owner=announcements,
        name="after_announcement_locked",
        second_blocks=False,
    )
    assert results["second"] == ("ok", False), results  # skipped: the edit holds the row
    assert not AnnouncementDispatch.objects.filter(announcement_id=aid).exists()
    dispatch = started(aid)
    assert (dispatch.title, dispatch.body) == ("New title", "New body")  # one committed version: all new


def test_r3_a_start_in_progress_makes_the_edit_wait_and_the_snapshot_is_the_old_text(monkeypatch, observer):
    """Mutation (expected): a start without `FOR SHARE` could snapshot a mixed state under a paused edit."""
    admin = active_admin()
    people(1)
    aid = new_announcement(admin, title="Old title")
    old_body = Announcement.objects.get(pk=aid).body
    results = pause_race(
        monkeypatch,
        observer,
        lambda: fanout.start(aid),
        edit(admin, aid, 1, title="New title", body="New body"),
        owner=fanout,
        name="after_start_locked",
        second_blocks=True,
    )
    assert results["first"] == ("ok", True) and results["second"][0] == "ok", results
    dispatch = AnnouncementDispatch.objects.get(announcement_id=aid)
    assert (dispatch.title, dispatch.body) == ("Old title", old_body)
    assert Announcement.objects.get(pk=aid).title == "New title"


# --- R4 ------------------------------------------------------------------------------------------------


def test_r4_an_opt_out_committed_while_a_batch_is_paused_suppresses_the_person(monkeypatch, observer):
    """R4. Mutation (expected): the fan-out ignoring the preference would queue the person."""
    admin = active_admin()
    stays, leaves = people(2)
    aid = new_announcement(admin)
    dispatch = started(aid)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: fanout.run_batch(dispatch.pk),
        lambda: preferences.set_announcement_email(actor_id=leaves, value=False, **_meta()),
        owner=fanout,
        name="after_batch_locked",
        second_blocks=False,
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert rows(dispatch, [stays]).count() == 1
    assert rows(dispatch, [leaves]).count() == 0
    assert AnnouncementDispatch.objects.get(pk=dispatch.pk).suppressed_count >= 1


def test_r4_an_opt_out_after_the_batch_cancels_the_pending_row_and_nothing_is_ever_sent():
    admin = active_admin()
    (person,) = people(1)
    aid = new_announcement(admin)
    dispatch = started(aid)
    committed(lambda: fanout.run_batch(dispatch.pk))
    assert rows(dispatch, [person]).filter(state="PENDING").count() == 1
    done = committed(lambda: preferences.set_announcement_email(actor_id=person, value=False, **_meta()))
    assert done.cancelled_pending == 1
    (email,) = rows(dispatch, [person])
    assert (email.state, email.last_error, email.attempts) == ("FAILED", "cancelled", 0)
    assert committed(lambda: service.deliver(email.pk, now=timezone.now() + timedelta(hours=2))) is None
    assert mail.outbox == []


# --- R5 ------------------------------------------------------------------------------------------------


def test_r5_a_crash_between_the_email_insert_and_the_cursor_update_rolls_both_back_and_the_resume_is_exact(
    monkeypatch,
):
    """R5. Mutation (expected): the cursor updated in a separate transaction would queue twice, and the unique
    index `notif_email_announcement_once` raises 23505 (the second layer)."""
    admin = active_admin()
    accounts = people(3)
    aid = new_announcement(admin)
    dispatch = started(aid)

    def crash():
        raise RuntimeError("simulated crash")

    with monkeypatch.context() as patched:
        patched.setattr(fanout, "after_emails_queued", crash)
        with pytest.raises(RuntimeError, match="simulated crash"):
            committed(lambda: fanout.run_batch(dispatch.pk))
    assert rows(dispatch, accounts).count() == 0
    fresh = AnnouncementDispatch.objects.get(pk=dispatch.pk)
    assert (fresh.cursor_account_id, fresh.queued_count, fresh.state) == (None, 0, DispatchState.FANNING_OUT)
    committed(lambda: fanout.run_batch(dispatch.pk))
    ids = list(rows(dispatch, accounts).values_list("account_id", flat=True))
    assert sorted(ids) == sorted(accounts)  # each exactly once


# --- R6 ------------------------------------------------------------------------------------------------


def test_r6_an_unpublish_during_a_send_in_flight_counts_that_row_as_in_flight_and_sends_nothing_else(
    monkeypatch, observer
):
    admin = active_admin()
    accounts = people(3)
    aid = new_announcement(admin)
    dispatch = started(aid)
    committed(lambda: fanout.run_batch(dispatch.pk))
    ids = sorted(rows(dispatch, accounts).values_list("pk", flat=True))
    later = timezone.now() + timedelta(hours=2)
    mail.outbox.clear()
    results = pause_race(
        monkeypatch,
        observer,
        lambda: service.deliver(ids[0], now=later),
        unpublish(admin, aid),
        owner=templates,
        name="after_template_selected",
        second_blocks=False,
    )
    assert results["first"] == ("ok", "SENT"), results
    outcome = results["second"][1]
    assert (outcome.in_flight, outcome.cancelled) == (1, 2), results
    assert len(mail.outbox) == 1
    states = sorted(rows(dispatch, accounts).values_list("state", flat=True))
    assert states == ["FAILED", "FAILED", "SENT"]
    for email_id in ids[1:]:
        assert committed(lambda email_id=email_id: service.deliver(email_id, now=later)) is None
    assert len(mail.outbox) == 1


# --- R7 ------------------------------------------------------------------------------------------------


def test_r7_two_admin_edits_at_one_version_make_one_200_and_one_409(monkeypatch, observer):
    admin = active_admin()
    other = active_admin()
    aid = new_announcement(admin)
    results = pause_race(
        monkeypatch,
        observer,
        edit(admin, aid, 1, title="First wins"),
        edit(other, aid, 1, title="Second loses"),
        owner=announcements,
        name="after_announcement_locked",
        second_blocks=True,
    )
    assert results["first"][0] == "ok", results
    assert results["second"][:2] == ("refused", 409), results
    assert "version" in results["second_errors"]
    row = Announcement.objects.get(pk=aid)
    assert (row.title, row.version) == ("First wins", 2)


# --- the non-key UPDATE probe (plan 6.3) ----------------------------------------------------------------


def test_an_announcement_update_is_a_non_key_update_that_never_blocks_a_dispatch_insert(observer):
    """Plan 6.3: `ref`, `announcement_id` and `correlation_id` never change, so an announcement UPDATE takes
    `FOR NO KEY UPDATE` and a dispatch INSERT (which takes `FOR KEY SHARE` on it) does not wait."""
    from tests.db_guard import connect_guarded
    from tests_committed.conftest import raw_params

    admin = active_admin()
    aid = new_announcement(admin)
    holder = connect_guarded(**raw_params(), autocommit=True)
    try:
        with holder.transaction():
            holder.execute(
                "UPDATE content_announcement SET title = 'Held open', version = version + 1 WHERE id = %s",
                [aid],
            )
            observer.execute("SET lock_timeout = '3s'")
            observer.execute(
                "INSERT INTO content_announcementdispatch (announcement_id, correlation_id, title, body, "
                "severity, audience, rate_per_minute, state, queued_count, suppressed_count, started_at) "
                "VALUES (%s, %s, 't', 'b', 'INFO', 'ALL_PARTICIPANTS', 60, 'FANNING_OUT', 0, 0, now())",
                [aid, str(uuid.uuid4())],
            )  # a wait would raise 55P03 after 3 s
    finally:
        holder.close()
    assert AnnouncementDispatch.objects.filter(announcement_id=aid).count() == 1
