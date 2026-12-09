"""Email worker tasks (FR-CNT-13, FR-CNT-14; TB-47, TB-65 narrowed, TB-68)."""

from __future__ import annotations

from celery import shared_task

from . import service


@shared_task(name="notifications.dispatch_email")
def dispatch_email(email_id: int) -> str | None:
    """Send one queued email (dispatched after the business transaction commits)."""
    return service.deliver(email_id)


@shared_task(name="notifications.retry_pending_emails")
def retry_pending_emails() -> int:
    """Scheduled sweep (TB-68): send every due `PENDING` email, including any whose dispatch was lost."""
    sent = 0
    for email_id in service.due_email_ids():
        if service.deliver(email_id) is not None:
            sent += 1
    return sent
