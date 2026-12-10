# ruff: noqa: S101, S105  (test assertions and test values, as for tests/** in pyproject.toml)
"""Email template saves against each other, the worker and the actor's suspension, on two connections
(4.7a plan §10, review L-2; ET-10, ET-11, ET-14).

Four named races, each running the real services on their own connections, both committing:

1. two saves of one template at the same version: the unique key decides, one 200 and one 409;
2. the worker paused after it selected a version, against a save of the next one: the email carries the
   selected version's text and the log records that version; the next email uses the new one;
3. a save against the saving Admin's suspension, in both orders;
4. a real `deliver()` of a `reset_otp` email to the saving Admin, paused inside the send while it holds the
   Admin's account row: the save waits at G1, then completes, with no deadlock.

Only `external_approved` and `password_changed` are edited, never a credential template, because the rows
these tests commit persist (versions are append-only for the runtime role). Teardown runs as the owner role:
the `EmailLog` rows first (the foreign key is RESTRICT), then the version rows. Reads go through `observer`.
Run as its own session: `pytest tests_committed`.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.core.mail.backends import locmem
from django.db import transaction
from django.utils import timezone

from apps.accounts import passwords
from apps.accounts.models import Account, AccountState, OtpPurpose, Role
from apps.audit import service as audit
from apps.notifications import service, template_versions, templates
from apps.notifications.service import queue_email
from apps.notifications.templates import Template
from tests_committed.race import active_admin, committed, new_staff, pause_race, suspend

pytestmark = [
    pytest.mark.django_db,
    # Cited at infrastructure scope (a race proves the ordering, not the requirement's full behaviour).
    pytest.mark.srs("FR-CNT-15", "FR-CNT-14", scope="infrastructure"),
]
KEY = "password_changed"
TRIGGER = "race.tpl"
EDITED = ("external_approved", "password_changed")


@pytest.fixture(autouse=True)
def _no_dispatch_on_commit(monkeypatch):
    """Committing a queued email must not run the worker by itself (Celery is eager in the test settings)."""
    monkeypatch.setattr(service, "_dispatch", lambda email_id: None)


@pytest.fixture(autouse=True)
def _clean_up(observer):
    """Owner-role teardown: this test's `EmailLog` rows first, then the version rows it saved."""
    yield
    observer.execute("SET lock_timeout = '15s'")
    observer.execute("DELETE FROM notifications_emaillog WHERE trigger = %s", [TRIGGER])
    observer.execute(
        "DELETE FROM notifications_emailtemplateversion WHERE template_key = ANY(%s)", [list(EDITED)]
    )


def _save(admin_pk: int, subject: str, body: str, version: int, reason: str, key: str = KEY):
    """A callable saving a template version; a lost race is returned, not raised, for the race helper."""

    def run():
        try:
            saved = template_versions.save(
                key, expected_version=version, subject=subject, body=body, reason=reason,
                actor_id=admin_pk, correlation_id=uuid.uuid4(),
            )  # fmt: skip
        except template_versions.StaleVersion as stale:
            return ("stale", stale.current)
        return ("saved", saved.version)

    return run


def _queue(account_pk: int, template=Template.PASSWORD_CHANGED, purpose: str = "") -> int:
    def make():
        with transaction.atomic():
            return queue_email(
                template,
                account=Account.objects.get(pk=account_pk),
                trigger=TRIGGER,
                correlation_id=uuid.uuid4(),
                purpose=purpose,
            ).pk

    return committed(make)


def _deliver(row_pk: int):
    return lambda: service.deliver(row_pk, now=timezone.now() + timedelta(seconds=1))


def _versions(observer, key: str = KEY) -> list[int]:
    rows = observer.execute(
        "SELECT version FROM notifications_emailtemplateversion WHERE template_key = %s ORDER BY version",
        [key],
    ).fetchall()
    return [row[0] for row in rows]


def _audited(observer, reason: str) -> int:
    return observer.execute(
        "SELECT count(*) FROM audit_auditlog WHERE action = 'config.email_template_changed' AND reason = %s",
        [reason],
    ).fetchone()[0]


def _log(observer, row_pk: int) -> tuple:
    return observer.execute(
        "SELECT state, attempts, template_version FROM notifications_emaillog WHERE id = %s", [row_pk]
    ).fetchone()


# --- 1. two saves at the same version ---------------------------------------------------------------------


def test_two_saves_at_the_same_version_give_one_version_and_one_409(monkeypatch, observer):
    """ET-10: `UNIQUE (template_key, version)` is the arbiter. `first` is paused after its insert and audit
    record, uncommitted; `second` passes the version check (it cannot see `first`'s row), then waits on the
    unique key until `first` commits and is refused. Without the pre-check the result is the same, through the
    constraint-name mapping. Mutation caught: removing the mapping (a 500) or the UNIQUE (two rows)."""
    one, two = active_admin(), active_admin()
    reason = f"race-1 {uuid.uuid4().hex}"
    results = pause_race(
        monkeypatch,
        observer,
        _save(one, "First {{ name }}", "{{ changed_at }} first", 0, reason + " a"),
        _save(two, "Second {{ name }}", "{{ changed_at }} second", 0, reason + " b"),
        owner=audit,
        name="record",
    )
    assert results["first"] == ("ok", ("saved", 1))
    assert results["second"] == ("ok", ("stale", 1))  # the 409 the view maps to errors.version
    assert _versions(observer) == [1]
    assert _audited(observer, reason + " a") == 1 and _audited(observer, reason + " b") == 0
    subject = observer.execute(
        "SELECT subject FROM notifications_emailtemplateversion WHERE template_key = %s", [KEY]
    ).fetchone()[0]
    assert subject == "First {{ name }}"


# --- 2. the worker against a save --------------------------------------------------------------------------


def test_a_worker_paused_after_selecting_a_version_sends_that_versions_text_and_records_it(
    monkeypatch, observer
):
    """ET-14: the version is read once and never re-read. The save of the next version completes while the
    worker is paused (no lock conflict). Mutation caught: re-reading the version after rendering (the email
    would carry v1's text and v2's number, or v2's text), or recording the latest version instead of the one
    used."""
    admin = active_admin()
    staff = new_staff(Role.VOLUNTEER)
    assert committed(_save(admin, "Old {{ name }}", "{{ changed_at }} OLDMARK", 0, "race-2 v1")) == (
        "saved",
        1,
    )
    first_email = _queue(staff)
    results = pause_race(
        monkeypatch,
        observer,
        _deliver(first_email),
        _save(admin, "New {{ name }}", "{{ changed_at }} NEWMARK", 1, "race-2 v2"),
        owner=templates,
        name="after_template_selected",
        second_blocks=False,  # the save must finish on its own while the worker is paused
    )
    assert results["first"] == ("ok", "SENT") and results["second"] == ("ok", ("saved", 2))
    assert len(mail.outbox) == 1 and "OLDMARK" in mail.outbox[0].body and "NEWMARK" not in mail.outbox[0].body
    assert mail.outbox[0].subject.startswith("Old ")
    assert _log(observer, first_email) == ("SENT", 1, 1)  # the log says which version was used

    second_email = _queue(staff)
    assert committed(_deliver(second_email)) == "SENT"
    assert "NEWMARK" in mail.outbox[1].body and mail.outbox[1].subject.startswith("New ")
    assert _log(observer, second_email) == ("SENT", 1, 2)
    assert _versions(observer) == [1, 2]


# --- 3. a save against the actor's suspension --------------------------------------------------------------


def test_a_suspension_first_refuses_the_save_and_writes_nothing(monkeypatch, observer):
    """ET-11: the actor is re-read under `FOR SHARE` after the suspension released its row. `first` is paused
    inside the suspension while it holds the Admin's row; the save waits behind it, then is refused 403.
    Mutation caught: trusting the Admin loaded at the start of the request (a suspended Admin's edit would
    be written)."""
    actor, other = active_admin(), active_admin()
    reason = f"race-3a {uuid.uuid4().hex}"
    results = pause_race(
        monkeypatch,
        observer,
        suspend(actor, other),
        _save(actor, "Late {{ name }}", "{{ changed_at }} late", 0, reason),
        owner=passwords,
        name="revoke_issued_credentials",
        before=True,  # paused while it holds the Admin's row, before it changes anything
    )
    assert results["first"] == ("ok", actor)
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert Account.objects.get(pk=actor).state == AccountState.SUSPENDED
    assert _versions(observer) == [] and _audited(observer, reason) == 0


def test_a_save_first_completes_and_the_waiting_suspension_then_completes_with_no_deadlock(
    monkeypatch, observer
):
    """`first` is paused after its insert and audit record, holding the Admin's row `FOR SHARE`; the
    suspension waits for it (it needs `FOR UPDATE`), then both finish. Mutation caught: a save that takes a
    stronger lock on the actor than the suspension can wait out (a deadlock), or one that is lost."""
    actor, other = active_admin(), active_admin()
    reason = f"race-3b {uuid.uuid4().hex}"
    results = pause_race(
        monkeypatch,
        observer,
        _save(actor, "Early {{ name }}", "{{ changed_at }} early", 0, reason),
        suspend(actor, other),
        owner=audit,
        name="record",
    )
    assert results["first"] == ("ok", ("saved", 1)) and results["second"] == ("ok", actor)
    assert Account.objects.get(pk=actor).state == AccountState.SUSPENDED
    assert _versions(observer) == [1] and _audited(observer, reason) == 1


# --- 4. a save against a worker holding the Admin's row ------


def test_a_save_waits_for_a_worker_sending_to_the_saving_admin_then_completes(monkeypatch, observer):
    """R6: a real `deliver()` of a `reset_otp` email to the Admin, paused inside the send, holds the Admin's
    account `FOR NO KEY UPDATE` (SD-86). The save needs `FOR SHARE` on the same row, which conflicts: it waits
    at G1 (seen blocked by the worker's backend), then completes after the release. Mutation caught: a save
    that skips the actor lock (it would not wait), or one that deadlocks."""
    admin = active_admin()
    reset_email = _queue(admin, Template.RESET_OTP, OtpPurpose.PASSWORD_RESET)
    reason = f"race-4 {uuid.uuid4().hex}"
    results = pause_race(
        monkeypatch,
        observer,
        _deliver(reset_email),
        _save(admin, "Held {{ name }}", "{{ changed_at }} held", 0, reason),
        owner=locmem.EmailBackend,
        name="send_messages",
    )
    assert results["first"] == ("ok", "SENT") and results["second"] == ("ok", ("saved", 1))
    assert len(mail.outbox) == 1 and mail.outbox[0].to  # the reset code email left
    assert _log(observer, reset_email) == ("SENT", 1, None)  # a template nobody edited: NULL (built-in)
    assert _versions(observer) == [1] and _audited(observer, reason) == 1
