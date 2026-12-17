"""Scheduled account housekeeping (TB-68)."""

from __future__ import annotations

from celery import shared_task
from django.utils import timezone

from . import retention
from .models import AccountSession


@shared_task(name="accounts.purge_expired_sessions")
def purge_expired_sessions() -> int:
    """Delete session rows past their recorded expiry (defence in depth: see I-14)."""
    deleted, _ = AccountSession.objects.filter(expire_date__lte=timezone.now()).delete()
    return deleted


@shared_task(name="accounts.delete_due_pending_changes")
def delete_due_pending_changes() -> int:
    """SD-90 (NFR-PRIV-3): delete the pending profile changes that are due; returns the rows deleted."""
    return retention.delete_due_pending_changes()


@shared_task(name="accounts.expire_unverified_signups")
def expire_unverified_signups() -> int:
    """N-5: expire the signups never verified in time; returns the accounts expired."""
    return retention.expire_unverified_signups()


@shared_task(name="accounts.delete_due_id_documents")
def delete_due_id_documents() -> int:
    """SD-92 (NFR-PRIV-3): delete the ID documents that are due; returns the accounts cleared."""
    return retention.delete_due_id_documents()
