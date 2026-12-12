"""The announcement email job of slice 4.7b1 (plan 5.4; AN-8, AN-9)."""

from __future__ import annotations

from celery import shared_task

from . import fanout


@shared_task(name="content.announcements_fan_out")
def announcements_fan_out() -> dict[str, int]:
    """Start the email dispatch of each live, email-marked announcement and queue its recipients in batches.
    Never waits: every lock is `SKIP LOCKED`, so a busy row is handled on the next run (60 s)."""
    return fanout.run()
