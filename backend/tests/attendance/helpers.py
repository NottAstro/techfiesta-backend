# ruff: noqa: E501
"""TEST-ONLY helpers for the 4.6e check-in tests. Worlds are built through the ORM (never an Admin client), so a
test that counts audit rows is unaffected. Test modules import these absolutely (`tests/` has no `__init__.py`)."""

from __future__ import annotations

import json
from datetime import timedelta

from django.conf import settings
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Account, Role
from apps.events.models import EventStaffAssignment, RegisterableEvent, StaffKind
from apps.registrations import qr
from apps.registrations.models import Registration
from tests.festival.fest_helpers import client_for, make_account
from tests.registrations.helpers import make_event, make_participant, set_confirmed

SCAN = "/api/staff/checkin/scan"
LOOKUP = "/api/staff/checkin/lookup"
MANUAL = "/api/staff/checkin/manual"
EVENTS = "/api/staff/checkin/events"

__all__ = [
    "EVENTS",
    "LOOKUP",
    "MANUAL",
    "SCAN",
    "Desk",
    "attendance_url",
    "client_for",
    "confirmed_in",
    "live_event",
    "make_account",
    "make_event",
    "make_participant",
    "payload_of",
    "post",
    "staff_member",
]


def live_event(title: str | None = None, **columns) -> RegisterableEvent:
    return make_event(title, state="LIVE", **columns)


def staff_member(role: str, *events: RegisterableEvent) -> Account:
    """A staff account assigned (effectively, E-10) to each of `events` with the kind of its role."""
    account = make_account(role)
    admin = Account.objects.filter(role=Role.ADMIN).order_by("pk").first() or make_account(Role.ADMIN)
    kind = {Role.EVENT_COORDINATOR: StaffKind.EVENT_COORDINATOR, Role.VOLUNTEER: StaffKind.VOLUNTEER}[role]
    for event in events:
        EventStaffAssignment.objects.create(event=event, account=account, kind=kind, assigned_by=admin)
    return account


def confirmed_in(event: RegisterableEvent, *, sap_id: str | None = None) -> tuple[Account, Registration]:
    """A fresh participant (SD-85) with a CONFIRMED registration (and QR token) in `event`."""
    participant = make_participant()
    if sap_id:
        Account.objects.filter(pk=participant.pk).update(sap_id=sap_id)
        participant.refresh_from_db()
    return participant, set_confirmed(participant, event)


def payload_of(registration: Registration, event: RegisterableEvent | None = None) -> str:
    event = event or registration.event
    return qr.payload(event_ref=event.ref, token=registration.qr_token)


def post(client: Client, path: str, body=None, *, raw: bytes | None = None):
    headers = {"HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value}
    data = raw if raw is not None else json.dumps(body if body is not None else {}).encode()
    return client.generic("POST", path, data, "application/json", **headers)


def attendance_url(event: RegisterableEvent) -> str:
    return f"/api/admin/events/{event.pk}/attendance"


class Desk:
    """A signed-in staff member at one event's desk."""

    def __init__(self, account: Account, event: RegisterableEvent):
        self.account, self.event = account, event
        self.client = client_for(account)

    def scan(self, registration: Registration | None = None, *, payload: str | None = None, **extra):
        body = {
            "event_id": self.event.pk,
            "payload": payload if payload is not None else payload_of(registration, self.event),
            **extra,
        }
        return post(self.client, SCAN, body)

    def key_in(self, registration: Registration, reason: str = "CAMERA_UNAVAILABLE", **extra):
        body = {"event_id": self.event.pk, "registration": registration.ref, "key_reason": reason, **extra}
        return post(self.client, SCAN, body)

    def lookup(self, key: str):
        return post(self.client, LOOKUP, {"event_id": self.event.pk, "key": key})

    def manual(self, registration: Registration, reason: str = "The QR code was damaged.", **extra):
        body = {"event_id": self.event.pk, "registration": registration.ref, "reason": reason, **extra}
        return post(self.client, MANUAL, body)


def minutes_ago(n: int):
    return (timezone.now() - timedelta(minutes=n)).isoformat()
