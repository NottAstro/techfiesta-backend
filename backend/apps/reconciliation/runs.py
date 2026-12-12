# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""Gateway reconciliation runs (RC-2, RC-4; FR-ANL-16, FR-PAY-10, NFR-ANL-1).

An Admin requests a run for one flow; a background task executes it, because `payments.reconcile.compare()`
calls the gateway (a list, then up to 200 re-fetches with 10 s timeouts) and cannot run inside a page request.

* `request_run` inserts the QUEUED run (a partial unique index allows one non-terminal run per flow) and
  queues the task after the commit.
* `execute` claims the run (QUEUED to RUNNING, taking the flow's watermark first), calls `compare()` UNCHANGED
  outside any transaction, then stores the items and the counts in one transaction (DONE). A gateway failure
  gives FAILED with a code, never a message from the gateway.
* The watermark (RC-4) is the latest change of any payment or receipt of the flow when the run starts. A run is
  CURRENT while nothing in the flow has changed since. Applying a missed capture changes it, so the earlier run
  is stale and a new run must show the item gone.
* `fail_stale` fails a run left RUNNING (a dead worker) or QUEUED (a lost message) for too long.
* A run that reaches the 200 re-fetch cap records `counts.refetch_capped`; the close-out treats it as not
  clean. `compare()` does not report the cap, so the cap is detected by counting its re-fetch calls (a run
  that makes exactly 200 is treated as capped: conservative).
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta

from django.db import IntegrityError, connection, transaction

from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.errors import ApiError
from apps.payments import reconcile
from apps.payments.adapters.base import GatewayUnavailable
from apps.payments.adapters.registry import AdapterUnavailable
from apps.payments.models import Payment

from . import refs
from .errors import conflict, invalid
from .models import Item, Run
from .types import (
    ACTIVE_RUN_STATES,
    FLOWS,
    MAX_ITEMS_PER_RUN,
    STALE_RUN_MINUTES,
    RunError,
    RunState,
    Scope,
)

logger = logging.getLogger(__name__)

MAX_HOURS = 24 * 31
_PATCH_LOCK = threading.Lock()


# --- the watermark (RC-4) -----------------------------------------------------------------------------------


def watermark(flow: str) -> datetime | None:
    """The latest change in `flow`: the newest `state_changed_at` of its payments and `received_at` of its
    receipts. None when the flow has neither."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT greatest("
            "(SELECT max(state_changed_at) FROM payments_payment WHERE flow = %s), "
            "(SELECT max(r.received_at) FROM payments_webhookreceipt r "
            " JOIN payments_payment p ON p.id = r.payment_id WHERE p.flow = %s))",
            [flow, flow],
        )
        return cursor.fetchone()[0]


def is_current(run: Run) -> bool:
    """A finished run whose flow has not changed since it started."""
    return run.state == RunState.DONE and watermark(run.flow) == run.flow_watermark


def latest_run(flow: str) -> Run | None:
    return Run.objects.filter(flow=flow).order_by("-id").first()


def latest_done_run(flow: str) -> Run | None:
    return Run.objects.filter(flow=flow, state=RunState.DONE).order_by("-id").first()


def subject_key(klass: str, payment_ref: str | None, gateway_payment_id: str | None, fallback: str) -> str:
    """RC-3: `PAYMENT:<klass>:<payment ref or gateway payment id>`: stable across runs."""
    return f"PAYMENT:{klass}:{payment_ref or gateway_payment_id or fallback}"


# --- requesting a run ---------------------------------------------------------------------------------------


def _clean(flow: object, scope: object, hours: object) -> tuple[str, str, int | None]:
    if not isinstance(flow, str) or flow not in FLOWS:
        raise invalid("flow", "Choose REGISTRATION, TOPUP or ACCOMMODATION.")
    if not isinstance(scope, str) or scope not in {s.value for s in Scope}:
        raise invalid("scope", "Choose FULL or WINDOW.")
    if scope == Scope.FULL:
        if hours is not None:
            raise invalid("hours", "A full run has no window.")
        return flow, scope, None
    if isinstance(hours, bool) or not isinstance(hours, int) or not 1 <= hours <= MAX_HOURS:
        raise invalid("hours", f"A window run needs a whole number of hours from 1 to {MAX_HOURS}.")
    return flow, scope, hours


def request_run(
    *, flow: object, scope: object, hours: object, actor_id: int, correlation_id: uuid.UUID
) -> Run:
    """Insert the QUEUED run and queue its execution once the transaction commits. 409 when the flow already
    has a queued or running run."""
    flow, scope, hours = _clean(flow, scope, hours)
    with transaction.atomic():
        admin = Account.objects.select_for_update().get(pk=actor_id, role=Role.ADMIN)
        if Run.objects.filter(flow=flow, state__in=[s.value for s in ACTIVE_RUN_STATES]).exists():
            raise _run_active()
        for _attempt in range(refs.MAX_ATTEMPTS):
            try:
                with transaction.atomic():
                    run = Run.objects.create(
                        ref=refs.new_ref(),
                        flow=flow,
                        scope=scope,
                        state=RunState.QUEUED.value,
                        requested_by=admin,
                        correlation_id=correlation_id,
                        counts={} if hours is None else {"hours": hours},
                    )
                break
            except IntegrityError as exc:
                if "recon_run_one_active" in str(exc):
                    raise _run_active() from None
                if "recon_run_ref_key" not in str(exc):
                    raise
        else:
            raise RuntimeError("Could not draw a free run reference.")
        audit.record(
            AuditAction.RECONCILIATION_RUN_REQUESTED,
            actor=admin,
            correlation_id=correlation_id,
            target=("reconciliation_run", run.ref),
            metadata={"flow": flow, "scope": scope, "hours": hours, "run": run.ref},
        )
        transaction.on_commit(lambda: _enqueue(run.pk))
    return run


def _run_active() -> ApiError:
    return conflict("flow", "A reconciliation run is already queued or running for this flow.", "RUN_ACTIVE")


def _enqueue(run_id: int) -> None:
    from .tasks import execute_run

    try:
        execute_run.delay(run_id)
    except Exception as exc:  # noqa: BLE001  (the broker is down: the stale sweep fails the run)
        logger.error("Could not queue reconciliation run %s (%s).", run_id, type(exc).__name__)


# --- executing a run ----------------------------------------------------------------------------------------


@contextmanager
def _counting_refetches() -> Iterator[dict[str, int]]:
    """Count the re-fetches `compare()` makes, without changing it."""
    calls = {"n": 0}
    original = reconcile._recheck

    def counting(adapter, klass, subject):
        calls["n"] += 1
        return original(adapter, klass, subject)

    with _PATCH_LOCK:
        reconcile._recheck = counting
        try:
            yield calls
        finally:
            reconcile._recheck = original


def execute(run_id: int) -> str:
    """Execute one QUEUED run; returns the run's final state ("" when there was nothing to do)."""
    claimed = _claim(run_id)
    if claimed is None:
        return ""
    flow, since, until = claimed.flow, claimed.since, claimed.until
    try:
        with _counting_refetches() as calls:
            found = reconcile.compare(flow=flow, since=since, until=until)
    except (GatewayUnavailable, AdapterUnavailable, ApiError) as exc:
        logger.warning("Reconciliation run %s: the gateway failed (%s).", claimed.ref, type(exc).__name__)
        return _fail(run_id, RunError.GATEWAY_ERROR)
    except Exception as exc:  # noqa: BLE001
        logger.error("Reconciliation run %s failed (%s).", claimed.ref, type(exc).__name__)
        return _fail(run_id, RunError.INTERNAL)
    found = _only_this_flow(found, flow)
    if len(found) > MAX_ITEMS_PER_RUN:
        return _fail(run_id, RunError.TOO_MANY_ITEMS)
    return _finish(run_id, found, capped=calls["n"] >= reconcile.MAX_REFETCH)


def _only_this_flow(found: list[reconcile.Item], flow: str) -> list[reconcile.Item]:
    """A run of one flow never shows another flow's payment (T-2). `compare()` matches a gateway capture to a
    local payment of ANY flow, so a capture of a payment that belongs to another flow comes back as a
    GATEWAY_ONLY item of this one; it is dropped here (`compare()` itself is not changed). A capture with no
    local payment at all cannot be attributed to a flow and stays."""
    refs_seen = {item.payment_ref for item in found if item.payment_ref}
    foreign = set(Payment.objects.filter(ref__in=refs_seen).exclude(flow=flow).values_list("ref", flat=True))
    return [item for item in found if item.payment_ref not in foreign]


def _claim(run_id: int) -> Run | None:
    with transaction.atomic():
        run = Run.objects.select_for_update().filter(pk=run_id).first()
        if run is None or run.state != RunState.QUEUED:
            return None
        started = _db_now()
        mark = watermark(run.flow)  # first: a change during the run makes the run stale
        if run.scope == Scope.FULL:
            with connection.cursor() as cursor:
                cursor.execute("SELECT min(created_at) FROM payments_payment WHERE flow = %s", [run.flow])
                earliest = cursor.fetchone()[0]
            since = earliest or started
        else:
            since = started - timedelta(hours=int((run.counts or {}).get("hours", 1)))
        Run.objects.filter(pk=run.pk).update(
            state=RunState.RUNNING.value,
            since=since,
            until=started,
            started_at=started,
            flow_watermark=mark,
        )
        run.refresh_from_db()
        return run


def _db_now() -> datetime:
    with connection.cursor() as cursor:
        cursor.execute("SELECT statement_timestamp()")
        return cursor.fetchone()[0]


def _finish(run_id: int, found: list[reconcile.Item], *, capped: bool) -> str:
    with transaction.atomic():
        run = Run.objects.select_for_update().get(pk=run_id)
        if run.state != RunState.RUNNING:  # the stale sweep failed it meanwhile
            return run.state
        rows = [
            Item(
                run=run,
                klass=item.klass,
                payment_ref=item.payment_ref,
                gateway_order_id=item.gateway_order_id,
                gateway_payment_id=item.gateway_payment_id,
                system_amount_paise=item.system_amount_paise,
                gateway_amount_paise=item.gateway_amount_paise,
                subject_key=subject_key(
                    item.klass,
                    item.payment_ref,
                    item.gateway_payment_id,
                    item.gateway_order_id or f"n{index}",
                ),
            )
            for index, item in enumerate(found)
        ]
        Item.objects.bulk_create(rows)
        by_class = Counter(item.klass for item in found)
        counts = {
            "by_class": {klass: by_class.get(klass, 0) for klass in reconcile.CLASSES},
            "total": len(found),
            "refetch_capped": capped,
        }
        if (run.counts or {}).get("hours") is not None:
            counts["hours"] = run.counts["hours"]
        Run.objects.filter(pk=run.pk).update(state=RunState.DONE.value, finished_at=_db_now(), counts=counts)
        audit.record(
            AuditAction.PAYMENT_RECONCILIATION_RUN,
            actor=run.requested_by,
            correlation_id=run.correlation_id,
            target=("reconciliation_run", run.ref),
            metadata={"flow": run.flow, "run": run.ref, "counts": counts["by_class"]},
        )
    return RunState.DONE.value


def _fail(run_id: int, code: RunError) -> str:
    with transaction.atomic():
        run = Run.objects.select_for_update().filter(pk=run_id).first()
        if run is None or run.state not in {s.value for s in ACTIVE_RUN_STATES}:
            return run.state if run else ""
        counts = {"hours": run.counts["hours"]} if (run.counts or {}).get("hours") is not None else {}
        Run.objects.filter(pk=run.pk).update(
            state=RunState.FAILED.value, finished_at=_db_now(), error_code=code.value, counts=counts
        )
        audit.record(
            AuditAction.PAYMENT_RECONCILIATION_RUN,
            actor=run.requested_by,
            correlation_id=run.correlation_id,
            target=("reconciliation_run", run.ref),
            metadata={"flow": run.flow, "run": run.ref, "failed": code.value},
        )
    return RunState.FAILED.value


def fail_stale(*, minutes: int = STALE_RUN_MINUTES) -> int:
    """Fail a run left RUNNING (its worker died) or QUEUED (its message was lost) for more than `minutes`."""
    cutoff = _db_now() - timedelta(minutes=minutes)
    stale = list(
        Run.objects.filter(state=RunState.RUNNING, started_at__lt=cutoff).values_list("pk", flat=True)
    ) + list(Run.objects.filter(state=RunState.QUEUED, requested_at__lt=cutoff).values_list("pk", flat=True))
    return sum(1 for run_id in stale if _fail(run_id, RunError.STALE) == RunState.FAILED)
