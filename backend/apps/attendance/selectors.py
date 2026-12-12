"""Reads (plan 4.6e sections 5.4, CI-16; handover to 4.8 and 4.14). No lock; the caller wraps one snapshot."""

from __future__ import annotations

from django.db.models import Count, Q, QuerySet

from apps.access.capabilities import Capability, role_has
from apps.accounts.models import Account
from apps.events import scope
from apps.events.models import EventState
from apps.registrations.models import Registration
from apps.registrations.types import CONFIRMED_STATES

from . import cancellation
from .models import AttendanceRecord
from .types import Method


def is_checked_in(registration: Registration) -> bool:
    """FR-SQ-31 handover (4.8): the registration's attendance record exists."""
    return AttendanceRecord.objects.filter(registration_id=registration.pk).exists()


def checkin_events(actor: Account) -> list[dict]:
    """The actor's events at which check-in is open (section 5.4, CI-3): LIVE; an actor who may also enter a
    manual check-in sees RESULTS_PENDING too. An event with the cancellation marker is filtered out
    (CI-17)."""
    states = [EventState.LIVE.value]
    if role_has(actor.role, Capability.RECORD_MANUAL_CHECKIN):
        states.append(EventState.RESULTS_PENDING.value)
    events = cancellation.exclude_cancelled(scope.checkin_events(actor).filter(state__in=states))
    return [
        {"event_id": event.pk, "ref": event.ref, "title": event.title, "state": event.state}
        for event in events.order_by("title", "pk")
    ]


def counts(event_id: int) -> dict:
    """CI-16, FR-REG-31, FR-REG-32: two aggregate queries."""
    registrations = Registration.objects.filter(event_id=event_id).aggregate(
        registered=Count("pk"),
        paid=Count("pk", filter=Q(is_paid=True)),
        confirmed=Count("pk", filter=Q(state__in=CONFIRMED_STATES)),
    )
    by_method = dict(
        AttendanceRecord.objects.filter(event_id=event_id)
        .values_list("method")
        .annotate(n=Count("pk"))
        .values_list("method", "n")
    )
    return {
        **registrations,
        "checked_in": sum(by_method.values()),
        "checked_in_by_method": {m.value: by_method.get(m.value, 0) for m in Method},
    }


def records(event_id: int, method: str | None = None) -> QuerySet[AttendanceRecord]:
    rows = AttendanceRecord.objects.filter(event_id=event_id)
    if method:
        rows = rows.filter(method=method)
    return rows.order_by("-attended_at", "-id")
