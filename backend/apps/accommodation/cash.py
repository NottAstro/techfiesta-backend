"""The cash record of the hostel warden's money (4.13e; owner decisions ED-C49 and ED-C51, 18 December 2026).

The portal takes no accommodation payment and computes no amount. An external participant pays the hostel
warden in cash; the warden decides the amount. An Admin records, on the warden's behalf (there is no warden
login), the amount the warden confirmed. Participants of the university's campuses are ₹0 and have no record.

* Statuses of a collection: NOT_COLLECTED (the warden confirmed the amount, the cash is not yet handed over),
  COLLECTED, CANCELLED. A refund is RECORDED or CANCELLED.
* Nothing is edited or deleted (trigger and REVOKE). A wrong entry is cancelled with a mandatory reason
  (`CashEvent`), then a corrected entry is made (`corrects`).
* A refund is recorded with its amount, date, reason and the person who paid it; never more than the cash
  still held as collected for that person.
* One writer at a time per application (`locks.lock_application`), so two Admins cannot record the same
  collection twice, and a refund cannot overspend a collection that a second Admin is cancelling.

Every write is one transaction with its audit row (`ACCOMMODATION_CASH_*`). The reason of a cancellation or a
refund is audit text and a column; no health or identity detail belongs in it."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.retry import retry_on_conflict

from . import locks, refs
from .errors import conflict, invalid, not_found
from .models import Application, CashEntry, CashEvent, Occupant
from .types import ApplicationState

COLLECTION, REFUND = "COLLECTION", "REFUND"
NOT_COLLECTED, COLLECTED, RECORDED, CANCELLED = "NOT_COLLECTED", "COLLECTED", "RECORDED", "CANCELLED"
MAX_PAISE = 10_000_000  # ₹1,00,000 for one person: a typing-error guard, not a charge
NMIMS = "NMIMS"
MAX_REF_ATTEMPTS = 3


@dataclass(frozen=True)
class Recorded:
    ref: str


def status_of(entry: CashEntry, events: list[CashEvent] | None = None) -> str:
    """The entry's present status: CANCELLED once cancelled, COLLECTED once collected, else as recorded."""
    kinds = {e.event for e in (events if events is not None else entry.events.all())}
    if CANCELLED in kinds:
        return CANCELLED
    if COLLECTED in kinds:
        return COLLECTED
    return entry.status


def _live(entry: CashEntry, events: list[CashEvent]) -> bool:
    return status_of(entry, events) != CANCELLED


def person_entries(application_id: int, account_id: int) -> list[tuple[CashEntry, str]]:
    entries = list(
        CashEntry.objects.filter(application_id=application_id, account_id=account_id)
        .prefetch_related("events")
        .order_by("id")
    )
    return [(entry, status_of(entry)) for entry in entries]


def held_paise(application_id: int, account_id: int) -> int:
    """Cash the warden holds for this person: collected, not cancelled, minus refunds not cancelled."""
    total = 0
    for entry, status in person_entries(application_id, account_id):
        if status == COLLECTED and entry.kind == COLLECTION:
            total += entry.amount_paise
        elif status == RECORDED and entry.kind == REFUND:
            total -= entry.amount_paise
    return total


def _today() -> date:
    return timezone.localdate()


def _day_ok(value: date, *, field: str) -> None:
    if value > _today():
        raise invalid(field, "The date cannot be in the future.")


def _lock(ref: str) -> Application:
    application = Application.objects.filter(ref=ref).first()
    if application is None:
        raise not_found()
    locks.lock_application(application.pk)
    return application


def _occupant(application: Application, position: int) -> Occupant:
    occupant = (
        Occupant.objects.select_related("account").filter(application=application, position=position).first()
    )
    if occupant is None:
        raise invalid("occupant", "There is no such person on this application.")
    return occupant


def _external_only(account: Account) -> None:
    if account.participant_type == NMIMS:
        raise conflict(
            "occupant",
            "A university participant pays nothing for accommodation (₹0), so no cash record is made.",
        )


def _new_entry(**fields) -> CashEntry:
    for attempt in range(MAX_REF_ATTEMPTS):
        try:
            with transaction.atomic():
                return CashEntry.objects.create(ref=refs.new_cash_ref(), **fields)
        except IntegrityError:
            if attempt == MAX_REF_ATTEMPTS - 1:
                raise
    raise AssertionError("unreachable")  # pragma: no cover


def _corrects(application: Application, account: Account, kind: str, corrects_ref: str | None):
    if corrects_ref is None:
        return None
    entry = CashEntry.objects.filter(ref=corrects_ref).first()
    if entry is None or entry.application_id != application.pk or entry.account_id != account.pk:
        raise invalid("corrects", "Name a cancelled record of this person on this application.")
    if entry.kind != kind or status_of(entry) != CANCELLED:
        raise invalid("corrects", "Only a cancelled record of the same kind can be corrected.")
    if CashEntry.objects.filter(corrects_id=entry.pk).exists():
        raise conflict("corrects", "That record has already been corrected.")
    return entry


def record(
    *,
    actor: Account,
    application_ref: str,
    position: int,
    kind: str,
    amount_paise: int,
    status: str,
    collection_date: date | None,
    warden_name: str,
    responsible_name: str,
    reason: str,
    corrects_ref: str | None,
    correlation_id: uuid.UUID,
) -> Recorded:
    """Record a collection or a refund. The caller has validated the shapes; this applies the rules."""

    def attempt() -> Recorded:
        nonlocal collection_date
        with transaction.atomic():
            application = _lock(application_ref)
            occupant = _occupant(application, position)
            account = occupant.account
            _external_only(account)
            if not 0 < amount_paise <= MAX_PAISE:
                raise invalid("amount_paise", "Enter the amount the warden confirmed, in paise.")
            if collection_date is not None:
                _day_ok(collection_date, field="collection_date")
            corrected = _corrects(application, account, kind, corrects_ref)
            if kind == COLLECTION:
                if application.state in (ApplicationState.REJECTED.value, ApplicationState.EXPIRED.value):
                    raise conflict(
                        "application", "No cash is recorded for a rejected or expired application."
                    )
                if status == COLLECTED and collection_date is None:
                    raise invalid("collection_date", "Give the date the cash was handed to the warden.")
                if status == NOT_COLLECTED:
                    collection_date = None
                live = [
                    e
                    for e, s in person_entries(application.pk, account.pk)
                    if e.kind == COLLECTION and s != CANCELLED
                ]
                if live:
                    raise conflict(
                        "occupant",
                        "This person already has a cash record. Cancel it with a reason, then record "
                        "the corrected one.",
                    )
                kept_status, action = status, AuditAction.ACCOMMODATION_CASH_RECORDED
            else:
                if collection_date is None:
                    raise invalid("collection_date", "Give the date the refund was paid.")
                if held_paise(application.pk, account.pk) < amount_paise:
                    raise conflict(
                        "amount_paise",
                        "A refund cannot be more than the cash recorded as collected from this person.",
                    )
                kept_status, action = RECORDED, AuditAction.ACCOMMODATION_CASH_REFUNDED
            entry = _new_entry(
                application=application,
                account=account,
                kind=kind,
                amount_paise=amount_paise,
                status=kept_status,
                collection_date=collection_date,
                warden_name=warden_name,
                responsible_name=responsible_name if kind == REFUND else "",
                reason=reason if kind == REFUND else "",
                corrects=corrected,
                recorded_by=actor,
                correlation_id=correlation_id,
            )
            audit.record(
                action,
                actor=actor,
                correlation_id=correlation_id,
                participant=account,
                target=("accommodation_cash", entry.ref),
                reason=reason if kind == REFUND else "",
                new_status=kept_status,
                metadata={
                    "application": application.ref,
                    "amount_paise": amount_paise,
                    "kind": kind,
                    "corrects": corrected.ref if corrected else "",
                },
            )
            return Recorded(entry.ref)

    return retry_on_conflict(attempt)


def _entry_locked(ref: str) -> tuple[CashEntry, Application]:
    found = CashEntry.objects.select_related("application").filter(ref=ref).first()
    if found is None:
        raise not_found("There is no such cash record.")
    application = _lock(found.application.ref)
    return CashEntry.objects.get(pk=found.pk), application


def mark_collected(*, actor: Account, ref: str, collection_date: date, correlation_id: uuid.UUID) -> Recorded:
    """The warden has now been handed the cash the record promised: NOT_COLLECTED to COLLECTED."""

    def attempt() -> Recorded:
        with transaction.atomic():
            entry, application = _entry_locked(ref)
            _day_ok(collection_date, field="collection_date")
            if entry.kind != COLLECTION or status_of(entry) != NOT_COLLECTED:
                raise conflict("status", "Only a record that is not yet collected can be marked collected.")
            CashEvent.objects.create(
                entry=entry,
                event=COLLECTED,
                collection_date=collection_date,
                by=actor,
                correlation_id=correlation_id,
            )
            audit.record(
                AuditAction.ACCOMMODATION_CASH_COLLECTED,
                actor=actor,
                correlation_id=correlation_id,
                participant=entry.account,
                target=("accommodation_cash", entry.ref),
                previous_status=NOT_COLLECTED,
                new_status=COLLECTED,
                metadata={"application": application.ref, "amount_paise": entry.amount_paise},
            )
            return Recorded(entry.ref)

    return retry_on_conflict(attempt)


def cancel(*, actor: Account, ref: str, reason: str, correlation_id: uuid.UUID) -> Recorded:
    """Cancel a wrong record, with a reason. A collection that still has a refund against it is refused until
    the refund is cancelled, so the cash the warden holds never goes below zero."""

    def attempt() -> Recorded:
        with transaction.atomic():
            entry, application = _entry_locked(ref)
            previous = status_of(entry)
            if previous == CANCELLED:
                raise conflict("status", "That record is already cancelled.")
            if entry.kind == COLLECTION and previous == COLLECTED:
                held = held_paise(application.pk, entry.account_id)
                if held - entry.amount_paise < 0:
                    raise conflict("status", "Cancel the refund recorded against this collection first.")
            CashEvent.objects.create(
                entry=entry, event=CANCELLED, reason=reason, by=actor, correlation_id=correlation_id
            )
            audit.record(
                AuditAction.ACCOMMODATION_CASH_CANCELLED,
                actor=actor,
                correlation_id=correlation_id,
                participant=entry.account,
                target=("accommodation_cash", entry.ref),
                reason=reason,
                previous_status=previous,
                new_status=CANCELLED,
                metadata={
                    "application": application.ref,
                    "amount_paise": entry.amount_paise,
                    "kind": entry.kind,
                },
            )
            return Recorded(entry.ref)

    return retry_on_conflict(attempt)
