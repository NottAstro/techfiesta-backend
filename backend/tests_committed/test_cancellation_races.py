# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Event cancellation under concurrency, on real worker connections that commit (slice 4.6d1 CP-1; plan 4.6d
section 13.1, races R3 and R4). Run as its own session: `pytest tests_committed`.

R3 the marker against a checkout of the event; R4 the marker against `open_market`. Thread `first` (the marker)
pauses right after it has taken the event's gate (G8g), while it holds the event row (G8) and the gate; `second`
must be seen blocked by it. After the marker commits the second operation is refused, so no registration can be
created, and no market can open, on a cancelled event.

MUTATIONS (outcomes recorded in the slice record, never claimed before they are run): R3, remove the G8 re-read
of `cancelled_at` in the checkout (`evaluate._first_problem`): an order is created on the cancelled event; R4,
remove the gate lock from `open_market`: an OPEN market survives the marker."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction

from apps.accounts.models import Account
from apps.core.errors import ApiError
from apps.events import blockers, cancellation
from apps.events.models import RegisterableEvent
from apps.predictions import service as market_service
from tests.predictions.helpers import market_data
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-REG-35", "FR-PRD-7", scope="infrastructure"),
]


def scalar(observer, sql: str, params=()):
    return observer.execute(sql, params).fetchone()[0]


_MADE: list[int] = []  # the events this module committed: their rows go at the end of each test


@pytest.fixture(autouse=True)
def cleanup(observer):
    """The markets and events these races commit go again, so a later module's cleanup of the events tables
    meets no foreign key from them (the 4.10 races do the same). Only this module's events are removed:
    registrations of other modules can never be deleted."""
    yield
    ids = list(_MADE)
    _MADE.clear()
    if not ids:
        return
    observer.execute("SET lock_timeout = '15s'")
    with observer.transaction():
        for table in ("predictions_stake", "predictions_outcome", "predictions_market"):
            observer.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
        observer.execute(
            "DELETE FROM predictions_stake WHERE market_id IN (SELECT id FROM predictions_market WHERE event_id = ANY(%s))",
            [ids],
        )
        observer.execute("DELETE FROM predictions_market WHERE event_id = ANY(%s)", [ids])
        observer.execute(
            "DELETE FROM predictions_outcome WHERE market_id NOT IN (SELECT id FROM predictions_market)"
        )
        observer.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for table in ("predictions_stake", "predictions_outcome", "predictions_market"):
            observer.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")
    with observer.transaction():
        observer.execute("SET CONSTRAINTS ALL DEFERRED")
        for table in (
            "events_eventprerequisite",
            "events_eventslugalias",
            "events_eventconfigversion",
            "events_eventgate",
        ):
            observer.execute(f"DELETE FROM {table} WHERE event_id = ANY(%s)", [ids])
        observer.execute("DELETE FROM events_registerableevent WHERE id = ANY(%s)", [ids])


def _event() -> tuple[int, str, int]:
    def make():
        with transaction.atomic():
            e = make_event(fee=10000)
        return e.pk, e.slug, e.version

    made = committed(make)
    _MADE.append(made[0])
    return made


def _cancel(admin: int, event_pk: int, slug: str, version: int):
    def run():
        outcome = cancellation.cancel_event(
            event_pk,
            {"reason": "Venue lost", "confirm": slug, "expected_version": version},
            actor=Account.objects.get(pk=admin),
            correlation_id=uuid.uuid4(),
        )
        return "cancelled" if not outcome.replayed else "replayed"

    return run


def test_r3_a_checkout_waits_for_the_marker_and_is_then_refused(monkeypatch, observer):
    from apps.registrations import checkout, selection

    admin = active_admin()
    event_pk, slug, version = _event()
    payer = committed(lambda: make_participant().pk)

    def submit():
        try:
            checkout.submit(
                payer_id=payer,
                entries=selection.Selection((selection.Entry(slug, None),), 10000),
                request_key=f"race-{uuid.uuid4().hex[:20]}",
                correlation_id=uuid.uuid4(),
            )
        except ApiError as refused:
            return ("refused", refused.status, [b["code"] for b in refused.extra.get("blocking", [])])
        return ("created",)

    results = pause_race(
        monkeypatch,
        observer,
        _cancel(admin, event_pk, slug, version),
        submit,
        owner=blockers,
        name="lock_gate_for_check",
    )
    assert results["first"][1] == "cancelled"
    assert results["second"][1] == ("refused", 409, ["REGISTRATION_CLOSED"])
    # never a reservation or a registration created after the marker
    assert (
        scalar(
            observer, "SELECT count(*) FROM registrations_capacityreservation WHERE event_id = %s", [event_pk]
        )
        == 0
    )
    assert (
        scalar(observer, "SELECT count(*) FROM registrations_registration WHERE event_id = %s", [event_pk])
        == 0
    )
    assert scalar(
        observer, "SELECT cancelled_at IS NOT NULL FROM events_registerableevent WHERE id = %s", [event_pk]
    )


def test_r4_a_market_cannot_open_while_the_marker_holds_the_gate_and_is_refused_after(monkeypatch, observer):
    admin = active_admin()
    event_pk, slug, version = _event()

    def draft():
        with transaction.atomic():
            return market_service.create_market(
                actor_id=admin,
                data=market_data(RegisterableEvent.objects.get(pk=event_pk)),
                correlation_id=uuid.uuid4(),
            ).market

    market = committed(draft)

    def open_it():
        try:
            market_service.open_market(
                actor_id=admin, ref=market.ref, revision=market.revision, correlation_id=uuid.uuid4()
            )
        except ApiError as refused:
            return ("refused", refused.status, refused.errors.get("event", ""))
        return ("opened",)

    results = pause_race(
        monkeypatch,
        observer,
        _cancel(admin, event_pk, slug, version),
        open_it,
        owner=blockers,
        name="lock_gate_for_check",
    )
    assert results["first"][1] == "cancelled"
    assert results["second"][1] == ("refused", 409, "This event has been cancelled.")
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM predictions_market WHERE event_id = %s AND state = 'OPEN'",
            [event_pk],
        )
        == 0
    )
    assert scalar(observer, "SELECT state FROM predictions_market WHERE id = %s", [market.pk]) == "DRAFT"
