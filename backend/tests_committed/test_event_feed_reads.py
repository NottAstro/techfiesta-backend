# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The public event feed reads in a read-only snapshot and take no lock (4.2b plan §8, EF-14; review M-2).
Run as its own session: `pytest tests_committed`.

ONE test. The hook `feed.after_events_read` runs at the END of the body build of each of the three public
routes (after every read, so a lock taken by any of them is visible), on the request's own connection, and
checks the transaction the body is built in:

* `transaction_read_only = on`: so no row lock (`FOR UPDATE`, `FOR NO KEY UPDATE`, `FOR SHARE`) can be taken:
  PostgreSQL refuses it with SQLSTATE 25006 (read-only SQL transaction), never 55P03 (lock not available);
* `transaction_isolation = repeatable read`: one committed state for the whole body;
* no advisory lock held by this backend (`pg_locks` for `pg_backend_pid()`): advisory locks are allowed in a
  read-only transaction and invisible to a row probe, so they are checked directly.

The request runs on a worker connection outside the test's transaction: inside an open transaction
`read_snapshot()` does nothing (the outer transaction decides), so the main suite cannot prove this. Reads go
through the worker's own connection and the cleanup runs as the owner role through `observer`."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.test import Client
from django.utils import timezone

from apps.accounts.models import Account
from apps.events import feed, lifecycle
from apps.events import service as events_service
from apps.festival.models import EventCategory
from tests_committed.race import active_admin, committed

pytestmark = [
    pytest.mark.django_db,
    # Cited at infrastructure scope: a concurrency guarantee of the slice, not the requirement's behaviour.
    pytest.mark.srs("FR-API-10", "NFR-API-1", scope="infrastructure"),
]

SLUG = "feed-lock-probe"
PATHS = ["/api/events", f"/api/events/{SLUG}", "/api/schedule"]
DELETE_ORDER = (
    "events_eventslugalias",
    "events_eventconfigversion",
    "events_eventgate",
    "events_registerableevent",
)


@pytest.fixture(autouse=True)
def cleanup(observer):
    """Owner-role teardown: the event made here, then its category (its audit rows stay: append-only)."""
    yield
    observer.execute("SET lock_timeout = '15s'")  # fail fast rather than hang if a worker left a lock behind
    with observer.transaction():
        observer.execute("SET CONSTRAINTS ALL DEFERRED")
        for table in DELETE_ORDER:
            observer.execute(f"DELETE FROM {table}")
        observer.execute("DELETE FROM festival_eventcategory WHERE name LIKE 'Feed Race %'")


def _published_event(admin: int) -> int:
    """A PUBLISHED event, made by the real services on a worker connection so that it commits."""

    def make():
        now = timezone.now()
        actor = Account.objects.get(pk=admin)
        category = EventCategory.objects.create(name=f"Feed Race {uuid.uuid4().hex[:8]}")
        event = events_service.create_event(
            {
                "title": "Feed Lock Probe",
                "slug": SLUG,
                "category_id": category.pk,
                "registration_opens_at": (now + timedelta(days=1)).isoformat(),
                "registration_closes_at": (now + timedelta(days=10)).isoformat(),
            },
            actor=actor,
            correlation_id=uuid.uuid4(),
        )
        lifecycle.transition(
            event.pk,
            "PUBLISHED",
            expected_state="DRAFT",
            actor=actor,
            reason="Feed race setup",
            correlation_id=uuid.uuid4(),
        )
        return event.pk

    return committed(make)


def _scalar(cursor, statement: str):
    cursor.execute(statement)
    return cursor.fetchone()[0]


def test_each_public_body_is_built_in_a_read_only_repeatable_read_snapshot_holding_no_advisory_lock(
    monkeypatch,
):
    """Mutation caught: the build moved out of `read_snapshot()` (read-only would be off and the isolation
    would be read committed), a `select_for_update` or `FOR SHARE` added to a feed read (the savepoint probe
    below shows PostgreSQL refusing a row lock here, so a feed query that took one would fail with 25006 and
    answer 500), or an advisory lock taken by a feed read (counted for this backend)."""
    _published_event(active_admin())
    seen: list[dict] = []

    def look() -> None:
        with connection.cursor() as cursor:
            state = {
                "read_only": _scalar(cursor, "SHOW transaction_read_only"),
                "isolation": _scalar(cursor, "SHOW transaction_isolation"),
                "advisory": _scalar(
                    cursor,
                    "SELECT count(*) FROM pg_locks WHERE pid = pg_backend_pid() AND locktype = 'advisory'",
                ),
                "sqlstate": None,
            }
        try:
            with transaction.atomic():  # a savepoint: the refusal must not abort the body's transaction
                with connection.cursor() as cursor:
                    cursor.execute("SELECT id FROM events_registerableevent FOR NO KEY UPDATE")
        except DatabaseError as refused:
            state["sqlstate"] = getattr(refused.__cause__, "sqlstate", None)
        seen.append(state)

    monkeypatch.setattr(feed, "after_events_read", look)
    statuses = committed(lambda: [Client().get(path).status_code for path in PATHS])
    assert statuses == [200, 200, 200]
    assert len(seen) == 3  # the hook ran inside the build of each route
    for state in seen:
        assert state == {
            "read_only": "on",
            "isolation": "repeatable read",
            "advisory": 0,
            "sqlstate": "25006",
        }, state
