# ruff: noqa: E501
"""TEST-ONLY helpers for the 4.6f results tests. Worlds are built through the ORM and the real services (never
an Admin client for rows a test counts). Test modules import these absolutely (`tests/` has no `__init__.py`)."""

from __future__ import annotations

import json

from django.conf import settings
from django.test import Client

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.events.models import EventStaffAssignment, RegisterableEvent, StaffKind
from apps.ledger.models import LedgerEntry
from apps.registrations.models import Registration
from tests.festival.fest_helpers import client_for, make_account
from tests.ledger.helpers import state_of
from tests.registrations.helpers import make_event, make_participant, set_confirmed

__all__ = [
    "Account",
    "Role",
    "audit_rows",
    "balance_of",
    "client_for",
    "confirmed_in",
    "coordinator_of",
    "entries",
    "finalise",
    "live_event",
    "make_account",
    "make_participant",
    "plant",
    "post",
    "settle",
    "submit",
    "unfinalise",
    "unsettle",
    "url",
]


RESULTS_TABLES = ("results_finalisationaward", "results_eventfinalisation", "results_eventresult")


def plant(*statements, tables=RESULTS_TABLES) -> None:
    """Run raw statements with the user triggers of `tables` off, inside the test's own transaction (the owner
    role owns the tables; the transaction is rolled back, so nothing leaks): the `registrations` `planted`
    pattern. Pending deferred checks are fired first and again before the triggers are switched back on."""
    from django.db import connection

    from tests.registrations.helpers import fire_deferred

    fire_deferred()
    with connection.cursor() as cursor:
        for table in tables:
            cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")  # noqa: S608
        try:
            for sql in statements:
                cursor.execute(*sql) if isinstance(sql, tuple) else cursor.execute(sql)
        finally:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            for table in tables:
                cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")  # noqa: S608
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def url(event: RegisterableEvent, tail: str = "results") -> str:
    return f"/api/admin/events/{event.pk}/{tail}"


def post(client: Client, path: str, body=None, *, raw: bytes | None = None):
    headers = {"HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value}
    data = raw if raw is not None else json.dumps(body if body is not None else {}).encode()
    return client.generic("POST", path, data, "application/json", **headers)


def live_event(title: str | None = None, **columns) -> RegisterableEvent:
    """A LIVE solo event, free to register, with a winner reward of 30 coins."""
    columns.setdefault("winner_coin_reward", 30)
    columns.setdefault("fee", 0)
    return make_event(title, state="LIVE", **columns)


def confirmed_in(event: RegisterableEvent) -> tuple[Account, Registration]:
    participant = make_participant()
    return participant, set_confirmed(participant, event)


def coordinator_of(event: RegisterableEvent) -> Account:
    account = make_account(Role.EVENT_COORDINATOR)
    admin = Account.objects.filter(role=Role.ADMIN).order_by("pk").first() or make_account(Role.ADMIN)
    EventStaffAssignment.objects.create(
        event=event, account=account, kind=StaffKind.EVENT_COORDINATOR, assigned_by=admin
    )
    return account


def submit(client, event, registrations, *, revision=0, reason="Final standings", notes=None, **extra):
    """`registrations` in placing order: first is position 1."""
    body = {
        "expected_revision": revision,
        "placements": [{"position": i + 1, "registration": r.ref} for i, r in enumerate(registrations)],
        "reason": reason,
        **extra,
    }
    if notes is not None:
        body["notes"] = notes
    return post(client, url(event), body)


def finalise(client, event, *, revision=1, reward=None, reason="Results checked"):
    reward = event.winner_coin_reward if reward is None else reward
    return post(
        client,
        url(event, "finalize"),
        {"expected_revision": revision, "expected_reward": reward, "reason": reason},
    )


def unfinalise(client, event, reason="Wrong winner"):
    return post(client, url(event, "unfinalize"), {"reason": reason})


def settle(client, event, reason="All done"):
    return post(client, url(event, "settle"), {"reason": reason})


def unsettle(client, event, reason="Reopen"):
    return post(client, url(event, "unsettle"), {"reason": reason})


def audit_rows(action: str, event: RegisterableEvent | None = None):
    rows = AuditLog.objects.filter(action=action)
    return rows.filter(event_ref=event.ref) if event is not None else rows


def entries(participant, entry_type: str | None = None):
    rows = LedgerEntry.objects.filter(participant_id=participant.pk)
    return rows.filter(type=entry_type) if entry_type else rows


def balance_of(participant) -> int:
    return state_of(participant)[0]
