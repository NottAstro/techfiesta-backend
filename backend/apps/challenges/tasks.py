"""Challenge jobs (slice 4.9b). Every job is safe to run twice and never waits on a busy row."""

from __future__ import annotations

from celery import shared_task

from . import assignment, sweep


@shared_task(name="challenges.process_trigger")
def process_trigger(trigger_id: int) -> str:
    return assignment.process(trigger_id)


@shared_task(name="challenges.process_triggers")
def process_triggers() -> dict[str, int]:
    return assignment.process_due()


@shared_task(name="challenges.sweep_deadlines")
def sweep_deadlines() -> dict[str, int]:
    return {"expired": sweep.expire_due(), "failed": sweep.fail_due(), "reminded": sweep.remind_due()}
