"""Challenge jobs (slice 4.9b). Every job is safe to run twice and never waits on a busy row."""

from __future__ import annotations

from celery import shared_task

from . import assignment, submissions, sweep, worker


@shared_task(name="challenges.process_trigger")
def process_trigger(trigger_id: int) -> str:
    return assignment.process(trigger_id)


@shared_task(name="challenges.process_triggers")
def process_triggers() -> dict[str, int]:
    return assignment.process_due()


@shared_task(name="challenges.sweep_deadlines")
def sweep_deadlines() -> dict[str, int]:
    return {"expired": sweep.expire_due(), "failed": sweep.fail_due(), "reminded": sweep.remind_due()}


@shared_task(name="challenges.process_signal")
def process_signal(signal_id: int) -> str:
    return worker.process_signal(signal_id)


@shared_task(name="challenges.process_conditions")
def process_conditions() -> dict[str, int]:
    return worker.process_due()


@shared_task(name="challenges.cleanup_orphan_evidence")
def cleanup_orphan_evidence() -> int:
    return submissions.cleanup_orphans()
