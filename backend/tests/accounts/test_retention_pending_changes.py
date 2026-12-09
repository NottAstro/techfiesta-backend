"""SD-90 retention of pending profile changes (NFR-PRIV-3; plan 4.15a RT-3, RT-4, RT-5, RT-10, RT-11).

The job deletes every `PendingProfileChange` that is 29 days old or more (30 days less the one-day margin),
counted from `created_at`, consumed or not. The two-connection races are in
`backend/tests_committed/test_retention_races.py`.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts import retention
from apps.accounts.models import AccountState, PendingProfileChange, ProfileField
from apps.audit.actions import REASON_REQUIRED, AuditAction
from apps.audit.models import AuditLog
from apps.notifications import service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.templates import Template
from tests.accounts.auth_api import PASSWORD, last_code, refused
from tests.accounts.profile_api import VERIFY, patch, signed_in, student
from tests.accounts.retention_helpers import DAY, NOW, SECOND, audits, everything, make_account, pending

pytestmark = pytest.mark.django_db
DUE = AuditAction.PENDING_CHANGES_DELETED


@pytest.fixture
def sent(django_capture_on_commit_callbacks):
    def run(fn):
        with django_capture_on_commit_callbacks(execute=True):
            return fn()

    return run


def _left(account) -> list[int]:
    return list(
        PendingProfileChange.objects.filter(account=account).order_by("pk").values_list("pk", flat=True)
    )


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_change_one_second_short_of_29_days_is_kept_and_one_of_exactly_29_days_is_deleted():
    """Mutation caught: a cutoff of 30 days (no margin), a strict `<` instead of `<=`, or deleting by
    `consumed_at` instead of `created_at`."""
    person = make_account()
    near = pending(person, 29 * DAY - SECOND, field=ProfileField.EMAIL)
    due = pending(person, 29 * DAY, field=ProfileField.SAP, value="70012345678")

    assert retention.delete_due_pending_changes(now=NOW) == 1

    assert _left(person) == [near.pk]
    assert not PendingProfileChange.objects.filter(pk=due.pk).exists()


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_consumed_and_unconsumed_changes_are_deleted_alike():
    """Mutation caught: a filter that keeps unconsumed rows (an expired or stuck request) or consumed ones."""
    person = make_account()
    applied = pending(person, 40 * DAY, consumed=True)
    retired = pending(person, 35 * DAY, consumed=True)
    live = pending(person, 30 * DAY, field=ProfileField.SAP, value="70012345678")

    assert retention.delete_due_pending_changes(now=NOW) == 3

    assert _left(person) == []
    assert not PendingProfileChange.objects.filter(pk__in=[applied.pk, retired.pk, live.pk]).exists()


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_other_accounts_and_young_rows_are_untouched():
    """Mutation caught: a delete that is not scoped to the due rows of the locked account."""
    old_owner, young_owner, bare = make_account(), make_account(), make_account()
    old = pending(old_owner, 31 * DAY)
    young = pending(young_owner, 2 * DAY)

    assert retention.delete_due_pending_changes(now=NOW) == 1

    assert _left(old_owner) == [] and _left(young_owner) == [young.pk] and _left(bare) == []
    assert not PendingProfileChange.objects.filter(pk=old.pk).exists()
    assert audits(young_owner, DUE) == [] and audits(bare, DUE) == []  # nothing written when nothing deleted


@pytest.mark.srs("NFR-PRIV-3", "FR-AUD-1", scope="infrastructure")
def test_one_audit_row_per_account_names_the_ids_and_nothing_personal():
    """Mutation caught: one row per deleted change, a row for a kept account, a missing id, an actor other
    than SYSTEM, a reason, or a participant that is not the account."""
    one, two = make_account(), make_account()
    a1 = pending(one, 31 * DAY, consumed=True)
    a2 = pending(one, 32 * DAY, field=ProfileField.SAP, value="70012345678")
    b1 = pending(two, 33 * DAY)

    assert retention.delete_due_pending_changes(now=NOW) == 3

    for person, ids in ((one, [a1.pk, a2.pk]), (two, [b1.pk])):
        (row,) = audits(person, DUE)
        assert (row.actor_id, row.actor_role, row.participant_id) == (None, "SYSTEM", person.pk)
        assert (row.target_type, row.target_id, row.reason) == ("account", str(person.pk), "")
        assert row.metadata == {"pending_change_ids": sorted(ids), "rule": "SD-90", "max_age_days": 30}
    assert DUE not in REASON_REQUIRED


@pytest.mark.srs("NFR-PRIV-3", "FR-AUD-1", scope="infrastructure")
def test_no_column_of_the_audit_row_contains_a_deleted_value():
    """Mutation caught: recording `new_value` (an address or SAP ID) in the audit row (SD-88)."""
    person = make_account()
    secret_email, secret_sap = "private.value.xyz@example.com", "70099911122"
    pending(person, 31 * DAY, value=secret_email)
    pending(person, 31 * DAY, field=ProfileField.SAP, value=secret_sap)

    assert retention.delete_due_pending_changes(now=NOW) == 2

    (row,) = audits(person, DUE)
    text = everything(row)
    assert secret_email not in text and secret_sap not in text and "private.value" not in text


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_second_run_deletes_nothing_and_writes_nothing():
    """Mutation caught: an audit row (or a count) for rows already gone."""
    person = make_account()
    pending(person, 31 * DAY)
    assert retention.delete_due_pending_changes(now=NOW) == 1
    rows = AuditLog.objects.filter(action=DUE).count()

    assert retention.delete_due_pending_changes(now=NOW) == 0

    assert AuditLog.objects.filter(action=DUE).count() == rows == 1


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_run_handles_at_most_the_limit_of_accounts_in_ascending_id_order():
    """Mutation caught: ignoring `limit`, or taking the accounts in a different order."""
    first, second, third = make_account(), make_account(), make_account()
    for person in (third, first, second):
        pending(person, 31 * DAY)

    assert retention.delete_due_pending_changes(now=NOW, limit=2) == 2
    assert _left(first) == [] and _left(second) == [] and len(_left(third)) == 1
    assert retention.delete_due_pending_changes(now=NOW, limit=2) == 1
    assert _left(third) == []


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_one_accounts_failure_rolls_that_account_back_and_the_others_are_still_processed(monkeypatch, caplog):
    """Mutation caught: a failure that aborts the run (finding 2), or one that leaves the failed account's
    rows deleted without their audit row."""
    bad, good = make_account(), make_account()
    kept = pending(bad, 31 * DAY)
    gone = pending(good, 31 * DAY)
    real = retention.audit.record

    def flaky(action, **kwargs):
        if kwargs["target"] == ("account", str(bad.pk)):
            raise RuntimeError("boom with a private value")
        return real(action, **kwargs)

    monkeypatch.setattr(retention.audit, "record", flaky)
    with caplog.at_level("INFO", logger="apps.accounts.retention"):
        assert retention.delete_due_pending_changes(now=NOW) == 1

    assert _left(bad) == [kept.pk] and audits(bad, DUE) == []  # rolled back whole
    assert not PendingProfileChange.objects.filter(pk=gone.pk).exists() and len(audits(good, DUE)) == 1
    assert f"account {bad.pk}" in caplog.text and "private value" not in caplog.text  # id only (RT-15)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_account_is_locked_no_key_update_then_the_rows_for_update_both_skip_locked():
    """Finding 8, RT-5. Mutation caught: a lock mode that does not conflict with `update_profile`'s
    `FOR UPDATE` (no G1 deadlock protection), a wait instead of `SKIP LOCKED`, or the rows before the
    account."""
    person = make_account()
    pending(person, 31 * DAY)
    with CaptureQueriesContext(connection) as ctx:
        assert retention.delete_due_pending_changes(now=NOW) == 1
    sql = [q["sql"] for q in ctx.captured_queries]  # read at once: a later request replaces the log

    locks = [t for t in sql if "SKIP LOCKED" in t]
    assert len(locks) == 2
    account_lock, rows_lock = locks
    assert 'FROM "accounts_account"' in account_lock and "FOR NO KEY UPDATE SKIP LOCKED" in account_lock
    assert 'FROM "accounts_pendingprofilechange"' in rows_lock and "FOR UPDATE SKIP LOCKED" in rows_lock
    assert "NO KEY" not in rows_lock


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_a_state_of_the_account_does_not_matter_to_the_pending_change_rule():
    """The rule is on the change, not on the account state (RT-4)."""
    people = [make_account(state) for state in (AccountState.PENDING_APPROVAL, AccountState.SUSPENDED)]
    for person in people:
        pending(person, 31 * DAY)
    assert retention.delete_due_pending_changes(now=NOW) == 2


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_task_wrapper_uses_the_real_clock_and_returns_the_count():
    from apps.accounts.tasks import delete_due_pending_changes

    person = make_account()
    row = pending(person, 0 * DAY)
    PendingProfileChange.objects.filter(pk=row.pk).update(created_at=timezone.now() - 30 * DAY)
    assert delete_due_pending_changes.apply().get() == 1


# --- Regression: what the deletion does to the profile flow (FR-TEAM-50; plan 4.1) -----------------------


@pytest.mark.srs("FR-TEAM-50", "NFR-PRIV-3", scope="infrastructure")
def test_after_the_job_deletes_a_live_change_its_code_is_refused_and_a_new_request_works(sent):
    """Mutation caught: a deletion that leaves the change confirmable, or that breaks the next request."""
    person = student()
    api = signed_in(person)
    new_email = "fresh.address@example.com"
    assert sent(lambda: patch(api, {"current": PASSWORD, "email": new_email})).status_code == 200
    code = last_code()
    PendingProfileChange.objects.filter(account=person).update(created_at=timezone.now() - 31 * DAY)

    assert retention.delete_due_pending_changes() == 1

    refused(api.post(VERIFY, {"purpose": "EMAIL_CHANGE", "otp": code}), 400, "OTP_INVALID")
    body = patch(api, {"name": "Asha V. Verma"}).json()
    assert body["pending"] == []
    again = sent(lambda: patch(api, {"current": PASSWORD, "email": "another.address@example.com"}))
    assert again.status_code == 200
    assert PendingProfileChange.objects.filter(account=person, consumed_at__isnull=True).count() == 1


@pytest.mark.srs("FR-TEAM-50", "NFR-PRIV-3", scope="infrastructure")
def test_a_profile_otp_email_still_queued_when_its_change_is_deleted_ends_failed_not_current():
    """Mutation caught: the worker sending a code for a change that no longer exists (SD-81)."""
    person = student()
    api = signed_in(person)
    assert patch(api, {"current": PASSWORD, "email": "fresh.address@example.com"}).status_code == 200
    queued = EmailLog.objects.get(account=person, template=Template.PROFILE_OTP)
    assert queued.state == EmailState.PENDING
    PendingProfileChange.objects.filter(account=person).update(created_at=timezone.now() - 31 * DAY)

    assert retention.delete_due_pending_changes() == 1

    result = service.deliver(queued.pk, now=timezone.now() + timedelta(seconds=1))
    queued.refresh_from_db()
    assert result == EmailState.FAILED and queued.last_error == service.NOT_CURRENT
