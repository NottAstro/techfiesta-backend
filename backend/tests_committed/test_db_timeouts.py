# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""TD-22 under real connections (4.4a plan sections 6 and 12.1, races 12 and 14). Run as its own session:
`pytest tests_committed`.

Race 12: `retry_on_conflict` around a deadlock built from two probe rows locked in opposite order: one
attempt gets
40P01 and is retried; both commit. With `attempts=1` the victim is not retried and the deadlock reaches
the caller.
Race 14: a `lock_timeout` of 200 ms behind a held row raises 55P03; an
`idle_in_transaction_session_timeout` of 1 s
ends the idle session and frees its lock (the waiter proceeds).

The probe rows are `festival_campus` rows made here and removed afterwards through the owner connection."""

from __future__ import annotations

import threading
import time
import traceback

import psycopg
import pytest
from django.db import OperationalError, connection, connections, transaction
from django.db.backends.signals import connection_created

from apps.core.db.retry import retry_on_conflict, sqlstate_of
from apps.festival.models import Campus
from tests.db_guard import connect_guarded
from tests_committed.race import committed

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-LDG-9", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _lock_timeout():
    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


@pytest.fixture
def probes(observer):
    """Two committed rows to lock in opposite order; removed afterwards."""
    ids = committed(lambda: [Campus.objects.create(name=f"Timeout Probe {n}").pk for n in (1, 2)])
    yield ids
    observer.execute("SET lock_timeout = '15s'")
    observer.execute("DELETE FROM festival_campus WHERE name LIKE 'Timeout Probe %'")


def _raw():
    db = connection.settings_dict
    return connect_guarded(
        host=db["HOST"], port=db["PORT"], dbname=db["NAME"], user=db["USER"], password=db["PASSWORD"]
    )


def _lock_both(order, attempts_seen, barrier):
    """One transaction: lock the rows in `order`; on the first attempt only, wait for the other thread to hold
    its first row, so the two requests for the second row form a cycle."""

    def run():
        attempts_seen.append(threading.current_thread().name)
        with transaction.atomic(), connection.cursor() as cursor:
            for position, pk in enumerate(order):
                cursor.execute("SELECT id FROM festival_campus WHERE id = %s FOR UPDATE", [pk])
                if (
                    position == 0
                    and len([n for n in attempts_seen if n == threading.current_thread().name]) == 1
                ):
                    barrier.wait()
        return "committed"

    return run


def _deadlock(probes, attempts: int):
    one, two = probes
    seen: list[str] = []
    barrier = threading.Barrier(2, timeout=10)
    out: dict = {}

    def worker(name, order):
        try:
            out[name] = ("ok", retry_on_conflict(_lock_both(order, seen, barrier), attempts=attempts))
        except OperationalError as exc:
            out[name] = ("deadlock" if sqlstate_of(exc) == "40P01" else "error", sqlstate_of(exc))
        except BaseException:  # noqa: BLE001  (reported to the test)
            out[name] = ("error", traceback.format_exc())
        finally:
            connections.close_all()

    threads = [
        threading.Thread(target=worker, args=("first", (one, two)), name="first"),
        threading.Thread(target=worker, args=("second", (two, one)), name="second"),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(40)
    assert not any(t.is_alive() for t in threads), out
    return out, seen


def test_race_12_a_deadlock_is_retried_once_and_both_transactions_commit(probes):
    """Mutation: `attempts=1` fails this test (the next test shows the victim's deadlock reaching the
    caller)."""
    out, seen = _deadlock(probes, attempts=3)
    assert out == {"first": ("ok", "committed"), "second": ("ok", "committed")}, out
    assert len(seen) == 3  # two first attempts, and the victim's one retry


def test_race_12_with_one_attempt_the_victim_is_not_retried(probes):
    out, seen = _deadlock(probes, attempts=1)
    kinds = sorted(result[0] for result in out.values())
    assert kinds == ["deadlock", "ok"], out
    assert len(seen) == 2


def test_race_14_a_lock_timeout_of_200_ms_behind_a_held_row_raises_55p03(probes):
    holder, waiter = _raw(), _raw()
    try:
        holder.execute("SELECT id FROM festival_campus WHERE id = %s FOR UPDATE", [probes[0]])
        waiter.execute("SET lock_timeout = '200ms'")
        started = time.monotonic()
        with pytest.raises(psycopg.errors.LockNotAvailable) as refused:
            waiter.execute("SELECT id FROM festival_campus WHERE id = %s FOR UPDATE", [probes[0]])
        assert refused.value.sqlstate == "55P03" and time.monotonic() - started < 5
    finally:
        holder.rollback()
        holder.close()
        waiter.close()


def test_race_14_an_idle_in_transaction_session_is_ended_and_its_lock_is_freed(probes):
    idle, waiter = _raw(), _raw()
    try:
        idle.execute("SET idle_in_transaction_session_timeout = '1s'")
        idle.execute(
            "SELECT id FROM festival_campus WHERE id = %s FOR UPDATE", [probes[0]]
        )  # opens a transaction
        waiter.execute("SET lock_timeout = '15s'")
        started = time.monotonic()
        waiter.execute("SELECT id FROM festival_campus WHERE id = %s FOR UPDATE", [probes[0]])  # waits ~1 s
        waited = time.monotonic() - started
        assert 0.5 < waited < 10  # it waited for the idle session, then proceeded
        waiter.rollback()
        with pytest.raises(psycopg.errors.IdleInTransactionSessionTimeout):  # ended by the server (25P03)
            idle.execute("SELECT 1")
    finally:
        idle.close()
        waiter.close()
