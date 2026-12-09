"""Scheduled account housekeeping (TB-68)."""

from __future__ import annotations

from celery import shared_task
from django.utils import timezone

from .models import AccountSession


@shared_task(name="accounts.purge_expired_sessions")
def purge_expired_sessions() -> int:
    """Delete session rows past their recorded expiry (defence in depth: see I-14)."""
    deleted, _ = AccountSession.objects.filter(expire_date__lte=timezone.now()).delete()
    return deleted
