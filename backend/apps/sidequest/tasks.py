"""Scheduled SideQuest maintenance tasks (4.8c orphan evidence, 4.8d due day settlements)."""

from __future__ import annotations

from celery import shared_task

from . import evidence, settlement


@shared_task(name="sidequest.cleanup_orphan_evidence")
def cleanup_orphan_evidence() -> int:
    """Delete unreferenced `SQ_EVIDENCE` files older than 24 hours; returns count removed."""
    return evidence.cleanup_orphan_evidence()


@shared_task(name="sidequest.settle_due_days")
def settle_due_days() -> dict[str, int]:
    """Settle past festival days or today past `settlement_local_time` when clean (4.8d LB-07)."""
    return settlement.auto_settle_due_days()
