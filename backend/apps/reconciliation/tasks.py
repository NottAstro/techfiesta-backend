# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The reconciliation background jobs (RC-2).

`reconciliation.execute_run` runs one gateway reconciliation (it calls the gateway, so never inside a request);
`reconciliation.fail_stale_runs` is the beat job (every 5 minutes) that fails a run left RUNNING for 15 minutes,
or QUEUED for as long (its message was lost), so a flow is never blocked for good."""

from __future__ import annotations

from celery import shared_task

from . import runs


@shared_task(name="reconciliation.execute_run")
def execute_run(run_id: int) -> str:
    """Execute one QUEUED run; returns its final state."""
    return runs.execute(run_id)


@shared_task(name="reconciliation.fail_stale_runs")
def fail_stale_runs() -> int:
    """Fail the runs that stopped; returns how many."""
    return runs.fail_stale()
