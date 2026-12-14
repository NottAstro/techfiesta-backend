"""The event-cancellation cascade (slice 4.6d1 CP-3; plan 4.6d RL-4, RL-5, RL-27; ED-10; SRS FR-REG-35, 36).

After an Admin's marker commits (`events.cancellation`), this job ends what the event still holds:

  1. every unpaid order that contains the event (RL-5): its open payment is closed (CANCELLED,
  `TARGET_CLOSED`,
     S-10), the cancelled event's own child is CANCELLED, the order FAILED (`EVENT_CANCELLED`), every other
     reservation released and every sibling child VOID `ORDER_FAILED` (B-8). A captured payment leaves the
     order
     alone: the capture applies itself and cancels the child under the marker (4.6b1 H-h);
  2. every live registration of the event (PENDING_TEAM_CONFIRMATION, CONFIRMED, CHECKED_IN): `cancel_locked`,
  its
     reward reversed once, the place returned, the participant emailed;
  3. completion: re-counted under the event lock, stamped once (`cancellation_completed_at`), audited.

RESUMABLE AND NEVER WAITING: the marker is durable, every unit is its own transaction (`retry_on_conflict`),
every lock is `SKIP LOCKED` (a busy unit waits for the next beat), and the work is read from the database, not
from memory, so a crash after any commit resumes with no double reversal (the reversal key and the state
guard).
At most `LIMIT` units per run (60 s beat plus an on-commit kick).

AUTHORITY (RL-27, B-6): the units run as `Actor.staff(cancelled_by)`, so `ledger.lock()` takes the marker
Admin
`FOR SHARE` and re-reads its role as stored now. When that Admin is no longer an ACTIVE Admin the unit is
BLOCKED
(`AUTHORITY_INACTIVE`), listed, and resumes when the Admin is reinstated; any other Admin can cancel a listed
registration directly (`cancellation.cancel_registration`). A pending Coin Manager reversal request blocks its
unit the same way (`REVERSAL_PENDING`). A TEAM event's rows are blocked (`TEAM_ROWS`) until 4.6d2 builds team
cancellation: nothing guesses.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from django.db import connection, transaction

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict
from apps.core.errors import ApiError
from apps.events.models import ParticipationMode, RegisterableEvent
from apps.ledger import engine
from apps.ledger.models import Balance, ReversalRequest
from apps.ledger.types import RequestState
from apps.payments import api
from apps.payments.payables import PaymentBusy, Purpose, TargetType, target_locked

from . import cancellation, clock, failure, locks
from .models import OrderLineItem, OrderStateChange, Registration, RegistrationOrder, Team
from .types import HistoryCause, OrderState, RegistrationState

logger = logging.getLogger(__name__)

LIMIT = 200  # units per run
EVENTS_PER_RUN = 50
AUTHORITY_INACTIVE = "AUTHORITY_INACTIVE"
REVERSAL_PENDING = "REVERSAL_PENDING"
BLOCK_MESSAGES = {
    AUTHORITY_INACTIVE: "The Admin who cancelled the event is no longer an active Admin. Cancel directly.",
    REVERSAL_PENDING: "A reversal request for this reward is pending; approve or reject it first.",
}
LIVE = cancellation.CANCELLABLE
TARGET = TargetType.REGISTRATION_ORDER.value


# A unit that fails (a 409 from the reversal, a settled event, a missing reward entry) fails again on every
# run:
# it is not retried for FAIL_BACKOFF_S seconds (per worker process), so it cannot spend the budget of the rows
# behind it every minute (review F3). The failure is logged by reference each time it is tried.
FAIL_BACKOFF_S = 600.0
_FAILED: dict[int, float] = {}


def _recently_failed(row_id: int) -> bool:
    failed_at = _FAILED.get(row_id)
    if failed_at is None:
        return False
    if time.monotonic() - failed_at < FAIL_BACKOFF_S:
        return True
    del _FAILED[row_id]
    return False


def after_unit() -> None:
    """After a unit's writes, before its commit. A no-op; the crash and race tests replace it (R5)."""


def _admin_state(admin_id: int | None) -> Account | None:
    """The marker's Admin as stored now, if it is still an ACTIVE Admin with no security hold."""
    admin = Account.objects.filter(pk=admin_id).first()
    ok = (
        admin is not None
        and admin.role == Role.ADMIN
        and admin.state == AccountState.ACTIVE
        and admin.security_state == SecurityState.NONE
    )
    return admin if ok else None


def blocked_reason(
    row: Registration, event: RegisterableEvent, *, admin_ok: bool | None = None
) -> str | None:
    """Why the cascade cannot end this live row now (None when it can): plain reads, used by the progress
    read, `verify` and the direct cancel (which may only take a row the cascade has listed as blocked).
    `admin_ok` lets a caller that judges many rows check the marker's Admin once."""
    if row.state not in LIVE:
        return None
    if admin_ok is None:
        admin_ok = _admin_state(event.cancelled_by_id) is not None
    if not admin_ok:
        return AUTHORITY_INACTIVE
    if cancellation.pending_reversal_ref(row) is not None:
        return REVERSAL_PENDING
    return None


def event_block(event: RegisterableEvent) -> str | None:
    """A reason that blocks EVERY unit of the event, judged once before any lock is taken (review M1): the
    marker's Admin is no longer an active Admin."""
    if _admin_state(event.cancelled_by_id) is None:
        return AUTHORITY_INACTIVE
    return None


def blocked_units(event: RegisterableEvent) -> list[dict[str, str]]:
    """The progress read's `blocked` list (refs and codes only), at most 50."""
    found: list[dict[str, str]] = []
    rows = Registration.objects.filter(event_id=event.pk, state__in=LIVE).order_by("id")
    admin_ok = _admin_state(event.cancelled_by_id) is not None  # once, not once per row
    for row in rows.iterator():
        code = blocked_reason(row, event, admin_ok=admin_ok)
        if code is not None:
            found.append({"ref": row.ref, "code": code, "message": BLOCK_MESSAGES[code]})
            if len(found) >= 50:
                break
    return found


def blocked_provider(event: RegisterableEvent) -> list[dict[str, str]]:
    return blocked_units(event)


# --- Step 1: an unpaid order
# ---------------------------------------------------------------------------------


def _close_order(order_id: int, event_id: int, correlation_id: uuid.UUID) -> str:
    """One order unit. Returns `closed`, `skipped` or `blocked`."""
    with transaction.atomic():
        event = RegisterableEvent.objects.get(pk=event_id)  # a plain read: R-e, the order unit never locks it
        admin_id = event.cancelled_by_id
        order = locks.acquire_target(order_id, actor_id=admin_id, skip_locked=True)  # G1: payer + Admin, G12
        if order is None:
            return "skipped"
        admin = _admin_state(admin_id)
        if admin is None:
            transaction.set_rollback(True)
            return "blocked"
        if order.state != OrderState.AWAITING_PAYMENT.value:
            return "skipped"
        if api.succeeded_payment(target_type=TARGET, target_id=order.pk) is not None:
            logger.warning(
                "Order %s of a cancelled event has a captured payment: its capture applies itself.", order.ref
            )
            return "skipped"
        lock = target_locked(
            target_type=TARGET, target_id=order.pk, payer_id=order.payer_id, purpose=Purpose.CLOSE
        )
        try:
            result = api.close_open(
                lock=lock,
                to_state="CANCELLED",
                reason="TARGET_CLOSED",
                actor_id=admin.pk,
                correlation_id=correlation_id,
                skip_locked=True,
            )
        except PaymentBusy:
            transaction.set_rollback(True)
            return "skipped"
        if result.succeeded is not None:
            transaction.set_rollback(True)
            return "skipped"
        instant = clock.checkout_instant()
        payer = Account.objects.get(pk=order.payer_id)
        child = Registration.objects.filter(
            order_id=order.pk, event_id=event_id, state=RegistrationState.PENDING_PAYMENT.value
        ).first()
        if child is not None:
            cancellation.cancel_unpaid_of_cancelled_event(
                registration=child,
                event=event,
                payer=payer,
                admin=admin,
                instant=instant,
                correlation_id=correlation_id,
            )
        failure.fail_locked(
            order,
            instant=instant,
            cause=HistoryCause.EVENT_CANCELLED,
            correlation_id=correlation_id,
            payment_ref="",
            payment_reason="",
            actor=admin,
        )
        after_unit()
        return "closed"


# --- Step 2: a live registration
# -----------------------------------------------------------------------------


def _cancel_row(row_id: int, correlation_id: uuid.UUID) -> tuple[str, str]:
    """One registration unit. Returns (`cancelled`|`skipped`|`blocked`, code)."""
    pre = Registration.objects.select_related("event").filter(pk=row_id).first()
    if pre is None or pre.state not in LIVE:
        return "skipped", ""
    event = pre.event
    if event.participation_mode == ParticipationMode.TEAM and pre.team_id is not None:
        outcome, code, _ = _cancel_team_unit(pre.team_id, correlation_id)
        return outcome, code
    try:
        with transaction.atomic():
            admin_id = event.cancelled_by_id
            if admin_id is None:
                return "blocked", AUTHORITY_INACTIVE
            # Lock G1 (participant KEY SHARE, marker Admin SHARE) non-blocking in ascending id order first,
            # so a busy Admin or participant account always skips and never reaches a blocking retry.
            if not locks.lock_account_modes(
                {pre.participant_id: locks.KEY_SHARE, admin_id: locks.SHARE_MODE}, skip_locked=True
            ):
                transaction.set_rollback(True)
                return "skipped", ""
            held = (pre.participant_id, admin_id)
            actor = engine.Actor.staff(admin_id, roles={Role.ADMIN})
            session = engine.lock(
                participants=[pre.participant_id],
                actor=actor,
                skip_locked=True,
                held_for_update=held,
            )  # G3 (+ role check); the marker's Admin is re-read as stored now
            if session is None:
                # A participant with no balance row (a free event with no reward) is not "busy": SKIP LOCKED
                # never creates the row, so wait for it once, as `locks.acquire_confirm` does (4.6b H-2).
                if locks._balance_row_exists(pre.participant_id):  # noqa: SLF001  (the same module family)
                    transaction.set_rollback(True)
                    return "skipped", ""
                session = engine.lock(
                    participants=[pre.participant_id],
                    actor=actor,
                    skip_locked=False,
                    held_for_update=held,
                )
            if not locks.lock_event_skip_locked(event.pk):  # G8
                transaction.set_rollback(True)
                return "skipped", ""
            if not locks.lock_order(pre.order_id, skip_locked=True):  # G12
                transaction.set_rollback(True)
                return "skipped", ""
            admin = session.actor_account
            if admin is None or _admin_state(admin.pk) is None:
                transaction.set_rollback(True)
                return "blocked", AUTHORITY_INACTIVE
            row = Registration.objects.select_related("event").get(pk=row_id)
            if row.state not in LIVE:
                return "skipped", ""
            fresh = RegisterableEvent.objects.get(pk=event.pk)
            cancellation.cancel_locked(
                row=row,
                session=session,
                admin=admin,
                reason=fresh.cancel_reason or "The event was cancelled.",
                correlation_id=correlation_id,
                cause=cancellation.CAUSE_EVENT,
                release_place=True,
            )
            after_unit()
            return "cancelled", ""
    except cancellation.ReversalBlocked:
        return "blocked", REVERSAL_PENDING
    except ApiError as refused:
        if refused.status == 403:  # `ledger.lock` re-read the Admin: no longer an Admin
            return "blocked", AUTHORITY_INACTIVE
        raise


def _cancel_team_unit(team_id: int, correlation_id: uuid.UUID) -> tuple[str, str, int]:
    """Cancel one live team of a cancelled event (RL-12; G1+G3 -> G8 -> G12, SKIP LOCKED)."""
    from . import intervention

    pre_team = Team.objects.select_related("event", "order").filter(pk=team_id).first()
    if pre_team is None:
        return "skipped", "", 0
    event = pre_team.event
    live_count = Registration.objects.filter(team_id=team_id, state__in=LIVE).count()
    if live_count == 0:
        return "skipped", "", 0
    admin_id = event.cancelled_by_id
    if admin_id is None:
        return "blocked", AUTHORITY_INACTIVE, live_count
    accounts_set = intervention._team_accounts(team_id)  # noqa: SLF001
    participant_ids = sorted(accounts_set)
    existing = set(
        Balance.objects.filter(participant_id__in=participant_ids).values_list("participant_id", flat=True)
    )
    modes = {pid: (locks.KEY_SHARE if pid in existing else "FOR UPDATE") for pid in participant_ids}
    modes[admin_id] = locks.SHARE_MODE
    try:
        with transaction.atomic():
            if not locks.lock_account_modes(modes, skip_locked=True):
                transaction.set_rollback(True)
                return "skipped", "", 0
            held = tuple(sorted(modes))
            actor = engine.Actor.staff(admin_id, roles={Role.ADMIN})
            session = engine.lock(
                participants=participant_ids,
                actor=actor,
                skip_locked=True,
                held_for_update=held,
            )
            if session is None:
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT count(*) FROM ledger_balance WHERE participant_id = ANY(%s)",
                        [participant_ids],
                    )
                    total = cursor.fetchone()[0]
                    cursor.execute(
                        "SELECT count(*) FROM (SELECT 1 FROM ledger_balance WHERE participant_id = ANY(%s) "
                        "FOR NO KEY UPDATE SKIP LOCKED) locked",
                        [participant_ids],
                    )
                    lockable = cursor.fetchone()[0]
                if lockable < total:
                    transaction.set_rollback(True)
                    return "skipped", "", 0
                missing_now = set(participant_ids) - set(
                    Balance.objects.filter(participant_id__in=participant_ids).values_list(
                        "participant_id", flat=True
                    )
                )
                if missing_now and not locks.lock_account_modes(
                    {pid: "FOR UPDATE" for pid in sorted(missing_now)}, skip_locked=True
                ):
                    transaction.set_rollback(True)
                    return "skipped", "", 0
                session = engine.lock(
                    participants=participant_ids,
                    actor=actor,
                    skip_locked=False,
                    held_for_update=held,
                )
            if not locks.lock_event_skip_locked(event.pk):
                transaction.set_rollback(True)
                return "skipped", "", 0
            if not locks.lock_order(pre_team.order_id, skip_locked=True):
                transaction.set_rollback(True)
                return "skipped", "", 0
            if intervention._team_accounts(team_id) - accounts_set:  # noqa: SLF001
                transaction.set_rollback(True)
                return "skipped", "", 0
            admin = session.actor_account
            if admin is None or _admin_state(admin.pk) is None:
                transaction.set_rollback(True)
                return "blocked", AUTHORITY_INACTIVE, live_count
            live_rows = list(Registration.objects.filter(team_id=team_id, state__in=LIVE).order_by("id"))
            if not live_rows:
                return "skipped", "", 0
            fresh = RegisterableEvent.objects.get(pk=event.pk)
            team = Team.objects.get(pk=team_id)
            order = RegistrationOrder.objects.get(pk=pre_team.order_id)
            intervention.cancel_team_locked(
                team=team,
                session=session,
                admin=admin,
                event=fresh,
                order=order,
                reason=fresh.cancel_reason or "The event was cancelled.",
                instant=clock.checkout_instant(),
                correlation_id=correlation_id,
                cause=cancellation.CAUSE_EVENT,
            )
            after_unit()
            return "cancelled", "", len(live_rows)
    except cancellation.ReversalBlocked:
        return "blocked", REVERSAL_PENDING, live_count
    except ApiError as refused:
        if refused.status == 403:
            return "blocked", AUTHORITY_INACTIVE, live_count
        raise


# --- Step 3: completion
# --------------------------------------------------------------------------------------


def _open_orders(event_id: int) -> list[int]:
    return sorted(
        OrderLineItem.objects.filter(event_id=event_id, order__state=OrderState.AWAITING_PAYMENT.value)
        .values_list("order_id", flat=True)
        .distinct()
    )


def _complete(event_id: int) -> bool:
    with transaction.atomic():
        if not locks.lock_event_skip_locked(event_id):
            return False
        event = RegisterableEvent.objects.get(pk=event_id)
        if event.cancelled_at is None or event.cancellation_completed_at is not None:
            return False
        if Registration.objects.filter(event_id=event_id, state__in=LIVE).exists() or _open_orders(event_id):
            return False  # the recount under the lock: something is still live
        with connection.cursor() as cursor:  # the database clock, never before the marker (cancel_done)
            cursor.execute(
                "UPDATE events_registerableevent SET cancellation_completed_at = "
                "GREATEST(statement_timestamp(), cancelled_at) WHERE id = %s "
                "RETURNING cancellation_completed_at",
                [event_id],
            )
            now = cursor.fetchone()[0]
        cancelled = list(
            Registration.objects.filter(
                event_id=event_id,
                state=RegistrationState.CANCELLED.value,
                cancelled_at__gte=event.cancelled_at,  # this cancellation's own (not earlier direct ones)
            ).values_list("ref", flat=True)
        )
        if cancelled:
            reversals = ReversalRequest.objects.filter(
                state=RequestState.APPLIED.value,
                applied_entry__isnull=False,
                request_key__in=[cancellation.request_key(ref) for ref in cancelled],
                target_entry__balance_effect__gt=0,
                target_entry__source_type="registration",
                target_entry__source_id__in=cancelled,
            ).select_related("applied_entry")
            coins = sum(abs(r.applied_entry.balance_effect) for r in reversals)
            shortfall = sum(r.applied_entry.shortfall for r in reversals)
        else:
            coins = 0
            shortfall = 0
        orders = OrderStateChange.objects.filter(
            cause=HistoryCause.EVENT_CANCELLED.value,
            order__in=OrderLineItem.objects.filter(event_id=event_id).values("order_id"),
        ).count()
        audit.record(
            AuditAction.EVENT_CANCELLATION_COMPLETED,
            actor=audit.SYSTEM,
            correlation_id=uuid.uuid4(),
            target=("event", str(event_id)),
            event_ref=event.ref,
            metadata={
                "cancelled": len(cancelled),
                "orders_closed": orders,
                "coins_reversed": coins,
                "shortfall_total": shortfall,
                "duration_s": int((now - event.cancelled_at).total_seconds()),
            },
        )
        return True


# --- The job
# ------------------------------------------------------------------------------------------------------


def candidates(limit: int = EVENTS_PER_RUN) -> list[int]:
    """The events on `events_event_cancel_open_idx`, oldest marker first (a plain read)."""
    return list(
        RegisterableEvent.objects.filter(cancelled_at__isnull=False, cancellation_completed_at__isnull=True)
        .order_by("cancelled_at", "id")
        .values_list("pk", flat=True)[:limit]
    )


def run(limit: int = LIMIT) -> dict[str, int]:
    """One run: at most `limit` units over all pending events. Never raises for a unit: an error rolls that
    unit back, is logged by its reference, and the run goes on (the 4.15a pattern).

    BLOCKED WORK NEVER SPENDS THE BUDGET (review M1). What blocks a whole event (a TEAM event, an inactive
    marker Admin) is judged once per event before any lock; a row whose reward has a waiting Coin Manager
    request is judged by a plain read before its unit starts. Both are counted as `blocked` and skipped, so
    they cannot starve the rows behind them."""
    tally = {"orders_closed": 0, "cancelled": 0, "blocked": 0, "skipped": 0, "completed": 0, "errors": 0}
    budget = limit
    for event_id in candidates():
        event = RegisterableEvent.objects.get(pk=event_id)
        orders = _open_orders(event_id)
        live = Registration.objects.filter(event_id=event_id, state__in=LIVE)
        block = event_block(event)
        if block is not None and (orders or live.exists()):
            tally["blocked"] += len(orders) + live.count()
            continue
        for order_id in orders:
            if budget <= 0:
                return tally
            budget -= 1
            try:
                outcome = retry_on_conflict(lambda o=order_id, e=event_id: _close_order(o, e, uuid.uuid4()))
            except Exception:
                logger.exception("Closing the order %s of cancelled event %s failed.", order_id, event_id)
                tally["errors"] += 1
                continue
            tally["orders_closed" if outcome == "closed" else outcome] += 1
        if event.participation_mode == ParticipationMode.TEAM:
            by_team: dict[int, list[Registration]] = {}
            orphans: list[Registration] = []
            for row in live.order_by("id").iterator():
                if row.team_id is None:
                    orphans.append(row)
                else:
                    by_team.setdefault(row.team_id, []).append(row)
            for row in orphans:
                if cancellation.pending_reversal_ref(row) is not None:
                    tally["blocked"] += 1
                    continue
                if _recently_failed(row.pk):
                    tally["errors"] += 1
                    continue
                if budget <= 0:
                    return tally
                budget -= 1
                try:
                    outcome, _ = retry_on_conflict(lambda r=row.pk: _cancel_row(r, uuid.uuid4()))
                except Exception:
                    logger.exception(
                        "Cancelling registration %s of cancelled event %s failed.", row.ref, event_id
                    )
                    _FAILED[row.pk] = time.monotonic()
                    tally["errors"] += 1
                    continue
                tally["cancelled" if outcome == "cancelled" else outcome] += 1
            for team_id, team_rows in sorted(by_team.items()):
                if any(cancellation.pending_reversal_ref(r) is not None for r in team_rows):
                    tally["blocked"] += len(team_rows)
                    continue
                if any(_recently_failed(r.pk) for r in team_rows):
                    tally["errors"] += len(team_rows)
                    continue
                if budget <= 0:
                    return tally
                budget -= 1
                try:
                    outcome, _, count = retry_on_conflict(
                        lambda t=team_id: _cancel_team_unit(t, uuid.uuid4())
                    )
                except Exception:
                    logger.exception("Cancelling team %s of cancelled event %s failed.", team_id, event_id)
                    now_fail = time.monotonic()
                    for r in team_rows:
                        _FAILED[r.pk] = now_fail
                    tally["errors"] += len(team_rows)
                    continue
                if outcome == "cancelled":
                    tally["cancelled"] += count
                elif outcome == "blocked":
                    tally["blocked"] += count
                else:
                    tally["skipped"] += len(team_rows)
        else:
            for row in live.order_by("id").iterator():
                if cancellation.pending_reversal_ref(row) is not None:
                    tally["blocked"] += 1  # judged without a lock and without spending a unit
                    continue
                if _recently_failed(row.pk):
                    tally["errors"] += 1  # failed on a recent run: counted, not retried yet, no unit spent
                    continue
                if budget <= 0:
                    return tally
                budget -= 1
                try:
                    outcome, _ = retry_on_conflict(lambda r=row.pk: _cancel_row(r, uuid.uuid4()))
                except Exception:
                    logger.exception(
                        "Cancelling registration %s of cancelled event %s failed.", row.ref, event_id
                    )
                    _FAILED[row.pk] = time.monotonic()
                    tally["errors"] += 1
                    continue
                tally["cancelled" if outcome == "cancelled" else outcome] += 1
        if budget > 0:
            try:
                if retry_on_conflict(lambda e=event_id: _complete(e)):
                    tally["completed"] += 1
            except Exception:
                logger.exception("Completing the cancellation of event %s failed.", event_id)
                tally["errors"] += 1
    return tally


def kick(event: Any) -> None:
    """The marker's after-commit hook: ask the worker to run the cascade now (the 60 s beat is the
    fallback)."""
    from .tasks import cancel_event_registrations

    cancel_event_registrations.delay()
