"""Scheduled SideQuest maintenance tasks (4.8c C.5 orphan evidence cleanup)."""

from __future__ import annotations

from celery import shared_task

from . import evidence


@shared_task(name="sidequest.cleanup_orphan_evidence")
def cleanup_orphan_evidence() -> int:
    """Delete unreferenced `SQ_EVIDENCE` files older than 24 hours; returns count removed."""
    return evidence.cleanup_orphan_evidence()
