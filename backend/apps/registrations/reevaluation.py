"""The re-evaluation job (4.6c1 CP-3; TM-18; 4.6b B-1 handover; ED-C20): `registrations.reevaluate_held`.

Every 60 seconds it (1) binds any held slot whose SAP ID now belongs to an ACTIVE account (the sweep of
`binding.py`), and (2) finishes the confirmations a webhook or an acceptance could not: a
PENDING_TEAM_CONFIRMATION
registration (a solo B-1 row, or a team's leader row) on a PAID order whose `held_reason` is
ACCOUNT_NOT_ACTIVE
(a suspended recipient that has since been reinstated: `reinstate` is not hooked, so the lag is one
period plus
one batch) or LOCK_SET_STALE (a member who joined after the capture's plain read), and whose recipients
are now
all ACTIVE. One transaction per candidate; every lock is `SKIP LOCKED` and the job NEVER waits; an error
on one
candidate is logged by its `RG-` ref and the run goes on (the 4.15a pattern). A team that is not ready
only gets
its reason refreshed. At most `BATCH` candidates per run.
"""

from __future__ import annotations

import logging
import uuid

from django.db import connection, transaction

from apps.audit.service import SYSTEM
from apps.core.db.retry import retry_on_conflict
from apps.ledger import engine

from . import binding, clock, confirmation, locks, readiness
from .models import Registration, RegistrationOrder, Team
from .types import RegistrationState

logger = logging.getLogger(__name__)
BATCH = 200
CANDIDATES = """
SELECT DISTINCT ON (COALESCE(r.team_id, -r.id)) r.id, r.ref FROM registrations_registration r
JOIN registrations_registrationorder o ON o.id = r.order_id
WHERE r.state = 'PENDING_TEAM_CONFIRMATION' AND r.held_reason IN ('ACCOUNT_NOT_ACTIVE', 'LOCK_SET_STALE')
  AND o.state = 'PAID'
  AND NOT EXISTS (
    SELECT 1 FROM registrations_registration x JOIN accounts_account a ON a.id = x.participant_id
    WHERE (x.id = r.id OR (r.team_id IS NOT NULL AND x.team_id = r.team_id))
      AND x.state IN ('PENDING_TEAM_CONFIRMATION', 'CONFIRMED', 'CHECKED_IN') AND a.state <> 'ACTIVE')
ORDER BY COALESCE(r.team_id, -r.id), r.id LIMIT %s
"""


def candidates(limit: int = BATCH) -> list[tuple[int, str]]:
    with connection.cursor() as cursor:
        cursor.execute(CANDIDATES, [limit])
        return [(row[0], row[1]) for row in cursor.fetchall()]


def run(limit: int = BATCH, *, at_lock_events: set[int] | None = None) -> dict[str, int]:
    swept = binding.sweep(limit)
    confirmed = still_held = skipped = errors = 0
    for registration_id, ref in candidates(limit):
        try:
            outcome = retry_on_conflict(
                lambda registration_id=registration_id, at_lock_events=at_lock_events: _one(
                    registration_id, at_lock_events=at_lock_events
                )
            )
        except Exception:
            logger.exception("Re-evaluating %s failed; the next run tries again.", ref)
            errors += 1
            continue
        if outcome == "confirmed":
            confirmed += 1
        elif outcome == "held":
            still_held += 1
        else:
            skipped += 1
    return {
        "bound": swept["bound"],
        "confirmed": confirmed,
        "still_held": still_held,
        "skipped": skipped,
        "errors": errors + swept["errors"],
    }


def _recipients(row: Registration) -> set[int]:
    if row.team_id is None:
        return {row.participant_id}
    ids = set(
        Registration.objects.filter(team_id=row.team_id)
        .exclude(state__in=("VOID", "CANCELLED"))
        .values_list("participant_id", flat=True)
    )
    return ids | locks.accepted_member_ids(row.order_id)


def _one(registration_id: int, *, at_lock_events: set[int] | None = None) -> str:
    """'confirmed', 'held' or 'skipped' for one candidate, in its own transaction."""
    with transaction.atomic():
        plain = Registration.objects.filter(pk=registration_id).first()
        if plain is None or plain.state != RegistrationState.PENDING_TEAM_CONFIRMATION.value:
            return "skipped"
        recipients = sorted(_recipients(plain))
        session = engine.lock(participants=recipients, actor=engine.Actor.system(), skip_locked=True)
        if session is None:
            # 4.6b H-2: `SKIP LOCKED` never creates a balance row, so a member who has none yet (a new
            # participant) would be skipped for ever. If one has none, create it by waiting once (the balance
            # row is the one thing the job may wait for, and only the first time; residual: if another
            # recipient is concurrently locked during that first creation, this call waits with it, bounded
            # by PostgreSQL's lock_timeout); otherwise every row exists and one is busy: skip.
            if all(locks._balance_row_exists(pid) for pid in recipients):  # noqa: SLF001
                return "skipped"
            session = engine.lock(participants=recipients, actor=engine.Actor.system(), skip_locked=False)
        locks.after_payer_locked()
        if not locks._lock_one(
            "events_registerableevent", plain.event_id, locks.SHARE_MODE, skip_locked=True
        ):  # noqa: SLF001
            return "skipped"
        if not locks.lock_order(plain.order_id, skip_locked=True):
            return "skipped"
        order = RegistrationOrder.objects.get(pk=plain.order_id)
        row = Registration.objects.select_related("event").get(pk=registration_id)  # as stored now
        if (
            order.state != "PAID"
            or row.state != RegistrationState.PENDING_TEAM_CONFIRMATION.value
            or row.held_reason not in ("ACCOUNT_NOT_ACTIVE", "LOCK_SET_STALE")
        ):
            return "skipped"
        event = row.event
        instant = clock.checkout_instant()
        correlation_id = uuid.uuid4()
        base = {"order": order.ref, "payment": None}
        if row.team_id is None:
            if not _solo_open(event):
                # The event is over or cancelled: the row leaves the candidates (no starvation of the batch)
                Registration.objects.filter(pk=row.pk).update(
                    held_reason="EVENT_CLOSED", held_at=instant, updated_at=instant
                )
                return "held"
            ok = confirmation.confirm_held_solo_locked(
                registration=row,
                event=event,
                session=session,
                instant=instant,
                audit_actor=SYSTEM,
                correlation_id=correlation_id,
                base=base,
            )
            return "confirmed" if ok else "held"
        team = Team.objects.get(pk=row.team_id)
        try:
            reason = readiness.evaluate(
                team=team,
                event=event,
                order=order,
                instant=instant,
                session_accounts=session.participants,
                skip_locked=True,
                bypass_roster_lock=at_lock_events is not None and event.pk in at_lock_events,
            )
        except readiness.Busy:
            return "skipped"
        if reason is None:
            confirmation.confirm_team_locked(
                team=team,
                event=event,
                session=session,
                instant=instant,
                cause="REINSTATEMENT",
                audit_actor=SYSTEM,
                correlation_id=correlation_id,
                base=base,
            )
            return "confirmed"
        confirmation.hold_team_locked(
            team=team,
            event=event,
            reason=reason,
            instant=instant,
            audit_actor=SYSTEM,
            correlation_id=correlation_id,
            base=base,
        )
        return "held"


def _solo_open(event) -> bool:
    """Review M-4: a solo row is never confirmed (and never paid coins) once the event is over or
    cancelled."""
    from apps.events.models import EventState

    return (
        getattr(event, "cancelled_at", None) is None
        and event.archived_at is None
        and event.state in (EventState.REGISTRATION_OPEN, EventState.REGISTRATION_CLOSED, EventState.LIVE)
    )
