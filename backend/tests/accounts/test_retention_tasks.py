"""The retention tasks, their schedule and their constants (NFR-PRIV-3; plan 4.15a RT-2, RT-3, RT-10, RT-14).

Like `tests/access/test_grant_expiry.py`, the beat entries are pinned by key, and the tasks are called with
`.apply()`: no beat process or worker is needed.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts import retention, tasks
from apps.accounts.models import AccountState, PendingProfileChange
from apps.audit.actions import REASON_REQUIRED, AuditAction
from tests.accounts.retention_helpers import DAY, decided_account, make_account, pending

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def private_root(settings, tmp_path):
    settings.PRIVATE_MEDIA_ROOT = str(tmp_path / "private")
    return tmp_path / "private"


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
@pytest.mark.parametrize(
    ("key", "task"),
    [
        ("retention-pending-changes", "accounts.delete_due_pending_changes"),
        ("retention-id-documents", "accounts.delete_due_id_documents"),
    ],
)
def test_each_job_is_scheduled_hourly_under_its_documented_name(settings, key, task):
    """Mutation caught: a wrong task name (beat would send an unregistered task), or a schedule other than
    hourly (RT-3: the one-day margin assumes runs well inside a day)."""
    entry = settings.CELERY_BEAT_SCHEDULE[key]
    assert (entry["task"], entry["schedule"]) == (task, 3600.0)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_tasks_are_registered_under_the_names_beat_sends():
    assert tasks.delete_due_pending_changes.name == "accounts.delete_due_pending_changes"
    assert tasks.delete_due_id_documents.name == "accounts.delete_due_id_documents"


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_constants_are_the_owner_periods_and_a_one_day_margin():
    """SD-90 (30 days), SD-92 (90 days), RT-3 (one day). Mutation caught: any change of a period or the
    margin, which would move what is deleted."""
    assert retention.PENDING_CHANGE_MAX_AGE == timedelta(days=30)
    assert retention.ID_DOCUMENT_MAX_AGE == timedelta(days=90)
    assert retention.DUE_MARGIN == timedelta(days=1)
    assert retention.DEFAULT_LIMIT == 500
    assert retention.ID_DOCUMENT_STATES == (AccountState.ACTIVE, AccountState.REJECTED)  # SD-109 (5)


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_tasks_return_the_counts_and_a_second_call_returns_zero():
    """Mutation caught: a task that returns nothing, or that does not call the service."""
    person = make_account()
    row = pending(person, 0 * DAY)
    PendingProfileChange.objects.filter(pk=row.pk).update(created_at=timezone.now() - 40 * DAY)
    held = decided_account(AccountState.ACTIVE, age=timedelta(days=400))

    assert tasks.delete_due_pending_changes.apply().get() == 1
    assert tasks.delete_due_pending_changes.apply().get() == 0
    assert tasks.delete_due_id_documents.apply().get() == 1
    assert tasks.delete_due_id_documents.apply().get() == 0
    held.refresh_from_db()
    assert held.id_document_ref == ""


@pytest.mark.srs("NFR-PRIV-3", "FR-AUD-1", scope="infrastructure")
def test_the_retention_codes_are_catalogued_with_the_identity_module_and_need_no_reason():
    assert AuditAction.PENDING_CHANGES_DELETED == "identity.pending_changes_deleted"
    assert AuditAction.ID_DOCUMENTS_DELETED == "identity.id_documents_deleted"
    assert not {AuditAction.PENDING_CHANGES_DELETED, AuditAction.ID_DOCUMENTS_DELETED} & REASON_REQUIRED
