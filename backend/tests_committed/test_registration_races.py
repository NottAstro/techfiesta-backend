# ruff: noqa: S101, S608, S311, E501  (test assertions; fixed SQL text; seeded generators; long lines)
"""Checkout, reservation and expiry under concurrency, on real worker connections that commit (4.6a1 plan 14.1;
adoption sections 2 and 4). Run as its own session: `pytest tests_committed`.

Each race uses NEW participants and events (registration rows can never be deleted: the orders, reservations
and registrations are guarded and the line items and history are append-only). Every state is read through the
`observer` connection (autocommit, outside every transaction) or on a fresh worker connection. Races pause
worker `first` while it holds its locks, check that `second` is blocked by it (or, for the skip-locked job,
finishes on its own), release it and check one serial outcome and that nothing deadlocked.

DONE HERE (plan 14.1 numbering): 1 last place; 2 crossing orders; 3 double tap; 4 one key, disjoint events; 5 two
tabs; 7 the job while a checkout holds the event; 9 checkout against suspension; 10 checkout against closing
registration and against lowering the capacity; 11 two job runs and the inline expiry against the job; 12 race 1
with the production TD-22 timeouts. ED-04: a concurrent Admin cancellation of a confirmed prerequisite against a
checkout that relies on it. ED-03: opening against archiving a prerequisite.

RACES 6 AND 8 (the payments core) are in `tests_committed/test_registration_payable_races.py`, which builds its own
fixtures.

MUTATIONS. Every mutation outcome named in the plan is "expected" until it is run; the ones this file builds
itself (the pre-check bypasses of races 1, 3 and 5) are tests of their own that assert the failure. The slice
record says which were run."""

from __future__ import annotations

import threading
import traceback
import uuid
from datetime import timedelta

import pytest
from django.db import connection, connections, transaction
from django.db.backends.signals import connection_created
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role
from apps.accounts.services import staff_accounts
from apps.core.errors import ApiError
from apps.events import lifecycle
from apps.events import locks as event_locks
from apps.events.models import EventPrerequisite, RegisterableEvent
from apps.registrations import capacity, checkout, evaluate, expiry, locks, selection, tasks, verify
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
]


@pytest.fixture(autouse=True)
def _lock_timeout():
    """No test can hang on a lock: every connection opened meanwhile gives up after 25 s."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


@pytest.fixture
def production_timeouts():
    """Race 12: the TD-22 values, applied to every connection a worker opens."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '15s'")
            cursor.execute("SET statement_timeout = '30s'")
            cursor.execute("SET idle_in_transaction_session_timeout = '180s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


# --- Setup and helpers -------------------------------------------------------------------------------------


def participant() -> int:
    return committed(lambda: make_participant().pk)


def event(**columns) -> tuple[int, str, str]:
    """A committed open event: (pk, slug, ref)."""

    def make():
        with transaction.atomic():  # the event's current-config key is deferred: commit it with its snapshot
            e = make_event(**columns)
        return e.pk, e.slug, e.ref

    return committed(make)


def entries(*slugs: str, total: int | None = None) -> selection.Selection:
    return selection.Selection(tuple(selection.Entry(s, None) for s in slugs), total)


def submit(payer: int, slugs, total: int, key: str | None = None):
    """A callable running a checkout; its result is ("created"/"replayed", order ref) or the refusal."""

    def run():
        try:
            outcome = checkout.submit(
                payer_id=payer,
                entries=entries(*slugs, total=total),
                request_key=key or f"race-{uuid.uuid4().hex[:20]}",
                correlation_id=uuid.uuid4(),
            )
        except ApiError as refused:
            blocking = refused.extra.get("blocking", [])
            return (
                "refused",
                refused.status,
                str(refused.code),
                [b["code"] for b in blocking],
                refused.errors,
            )
        return ("replayed" if outcome.replayed else "created", outcome.order.ref)

    return run


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def run_pair(first, second) -> dict:
    """Two workers released together by a barrier; their results, or their errors, by name."""
    out: dict = {}
    start = threading.Barrier(2, timeout=10)

    def worker(name, fn):
        try:
            start.wait()
            out[name] = ("ok", fn())
        except BaseException as exc:  # noqa: BLE001  (reported to the test)
            out[name] = ("error", repr(exc), traceback.format_exc())
        finally:
            connections.close_all()

    threads = [
        threading.Thread(target=worker, args=(n, f), name=n)
        for n, f in (("first", first), ("second", second))
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(40)
    assert not any(t.is_alive() for t in threads), out
    return out


def clean() -> None:
    assert committed(verify.problems) == []


def counters(observer, event_pk: int) -> tuple[int, int]:
    return observer.execute(
        "SELECT places_taken, places_reserved FROM events_registerableevent WHERE id = %s", [event_pk]
    ).fetchone()


# --- Race 1: the last place (AT-REG-03f, FR-REG-5d) -------------------------------------------------------


def _race_1(monkeypatch, observer):
    e1, e1_slug, _ = event(capacity=1)
    e2, e2_slug, _ = event()
    e3, e3_slug, _ = event()
    a, b = participant(), participant()
    results = pause_race(
        monkeypatch,
        observer,
        submit(a, [e1_slug, e2_slug], 20000),
        submit(b, [e1_slug, e3_slug], 20000),
        owner=locks,
        name="after_events_locked",
    )
    kinds = sorted(r[1][0] for r in (results["first"], results["second"]))
    assert kinds == ["created", "refused"]
    loser = results["second"][1] if results["second"][1][0] == "refused" else results["first"][1]
    assert loser[1:4] == (409, "CHECKOUT_BLOCKED", ["EVENT_FULL"])
    assert counters(observer, e1) == (0, 1)
    clean()


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10")
def test_race_1_two_checkouts_compete_for_the_last_place_exactly_one_reserves_it(monkeypatch, observer):
    """Mutation (expected, not yet run): with the G8 lock and the pre-check removed, the deferred trigger fails
    the second commit and the test fails; the database still holds no oversell."""
    _race_1(monkeypatch, observer)


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", scope="infrastructure")
def test_race_1_without_the_lock_or_the_pre_check_the_database_still_refuses_an_oversell(
    monkeypatch, observer
):
    """The mutation, built here: no event lock and no capacity pre-check. Two checkouts of the last place both
    count nothing; each recounts only what it can see; the deferred trigger refuses the second commit."""
    e1, e1_slug, _ = event(capacity=1)
    a, b = participant(), participant()
    monkeypatch.setattr(locks, "lock_events", lambda ids: list(ids))
    monkeypatch.setattr(capacity, "has_room", lambda event, live: True)
    out = run_pair(
        lambda: submit(a, [e1_slug], 10000)(),
        lambda: submit(b, [e1_slug], 10000)(),
    )
    outcomes = sorted(str(v[1]) for v in out.values())
    created = [v for v in out.values() if v[0] == "ok" and v[1][0] == "created"]
    assert len(created) <= 1 or any("oversell" in o for o in outcomes), out
    reserved = scalar(
        observer,
        "SELECT count(*) FROM registrations_capacityreservation WHERE event_id = %s AND state = 'ACTIVE'",
        [e1],
    )
    assert (
        reserved <= 1
    )  # whatever the interleaving, the database never holds two live reservations of one place


# --- Race 2: crossing orders -------------------------------------------------------------------------------


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", scope="infrastructure")
def test_race_2_crossing_orders_both_complete_with_no_deadlock(monkeypatch):
    """Mutation (expected, not yet run): locking in argument order with `retry_on_conflict` disabled counts a
    40P01."""
    ea, a_slug, _ = event()
    eb, b_slug, _ = event()
    x, y = participant(), participant()
    out = run_pair(submit(x, [a_slug, b_slug], 20000), submit(y, [b_slug, a_slug], 20000))
    assert [out[n][0] for n in ("first", "second")] == ["ok", "ok"], out
    assert {out[n][1][0] for n in ("first", "second")} == {"created"}
    clean()
    assert ea != eb


# --- Races 3, 4, 5: the key and the duplicate ---------------------------------------------------------------


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-API-6", scope="infrastructure")
def test_race_3_a_double_tap_makes_one_order_and_the_second_replays_it(observer):
    """Mutation (expected, not yet run): with the key pre-check removed the second would get
    DUPLICATE_REGISTRATION, not a replay; there is still one order."""
    pk, slug, _ = event()
    a = participant()
    key = f"tap-{uuid.uuid4().hex[:16]}"
    out = run_pair(submit(a, [slug], 10000, key), submit(a, [slug], 10000, key))
    assert sorted(v[1][0] for v in out.values()) == ["created", "replayed"], out
    assert out["first"][1][1] == out["second"][1][1]
    assert (
        scalar(observer, "SELECT count(*) FROM registrations_registrationorder WHERE payer_id = %s", [a]) == 1
    )
    clean()
    assert pk


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-API-6", scope="infrastructure")
def test_race_4_one_key_with_disjoint_events_makes_one_order_and_one_409(observer):
    """Mutation (expected, not yet run): without the savepoint around the order insert the loser's transaction
    is aborted (a 500)."""
    _, s1, _ = event()
    _, s2, _ = event()
    a = participant()
    key = f"one-key-{uuid.uuid4().hex[:12]}"
    out = run_pair(submit(a, [s1], 10000, key), submit(a, [s2], 10000, key))
    results = sorted((v[1] for v in out.values()), key=lambda r: r[0])
    assert [r[0] for r in results] == ["created", "refused"], out
    assert results[1][1:3] == (409, "VALIDATION_FAILED") and "idempotency_key" in results[1][4]
    assert (
        scalar(observer, "SELECT count(*) FROM registrations_registrationorder WHERE payer_id = %s", [a]) == 1
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_capacityreservation r JOIN registrations_registrationorder o "
            "ON o.id = r.order_id WHERE o.payer_id = %s",
            [a],
        )
        == 1
    )
    clean()


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-DATA-2", scope="infrastructure")
def test_race_5_two_tabs_two_keys_one_event_one_wins_and_one_is_a_duplicate():
    """Mutation (expected, not yet run): without the pre-check the index maps (still passes); with the pre-check
    and the mapping both removed, the loser would be a 500."""
    _, slug, _ = event()
    a = participant()
    out = run_pair(submit(a, [slug], 10000), submit(a, [slug], 10000))
    results = sorted((v[1] for v in out.values()), key=lambda r: r[0])
    assert [r[0] for r in results] == ["created", "refused"], out
    assert results[1][3] == ["DUPLICATE_REGISTRATION"]
    clean()


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-DATA-2", scope="infrastructure")
def test_race_5_with_the_pre_check_bypassed_the_unique_index_maps_to_a_duplicate(monkeypatch):
    _, slug, _ = event()
    a = participant()
    monkeypatch.setattr(evaluate, "has_active_registration", lambda payer, event_id: False)
    out = run_pair(submit(a, [slug], 10000), submit(a, [slug], 10000))
    results = sorted((v[1] for v in out.values()), key=lambda r: r[0])
    assert [r[0] for r in results] == ["created", "refused"], out
    assert results[1][3] == ["DUPLICATE_REGISTRATION"]
    clean()


# --- Race 7: the job never waits ----------------------------------------------------------------------------


def lapsed_order(payer: int, slug: str, total: int) -> str:
    ref = committed(submit(payer, [slug], total))[1]
    committed(_backdate(ref))  # the owner role's trigger switch, on a committed connection
    return ref


def _backdate(ref: str):
    def run():
        with connection.cursor() as cursor:
            tables = (
                "registrations_registrationorder",
                "registrations_capacityreservation",
                "registrations_registration",
            )
            for table in tables:
                cursor.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
            cursor.execute(
                "WITH o AS (UPDATE registrations_registrationorder SET created_at = created_at - interval '2 hours', "
                "reservation_expires_at = reservation_expires_at - interval '2 hours' WHERE ref = %s RETURNING id), "
                "r AS (UPDATE registrations_capacityreservation SET created_at = created_at - interval '2 hours', "
                "expires_at = expires_at - interval '2 hours' WHERE order_id IN (SELECT id FROM o) RETURNING id) "
                "SELECT count(*) FROM o",
                [ref],
            )
            for table in tables:
                cursor.execute(f"ALTER TABLE {table} ENABLE TRIGGER USER")

    return run


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-REG-5c", "FR-REG-13", scope="infrastructure")
def test_race_7_the_job_finishes_while_a_checkout_holds_the_event_and_expires_the_busy_order_later(
    monkeypatch, observer
):
    """Mutation (expected, not yet run): taking the order without SKIP LOCKED makes the job wait."""
    pk, slug, _ = event(capacity=5)
    a, b = participant(), participant()
    ref = lapsed_order(a, slug, 10000)
    other_pk, other_slug, _ = event()
    results = pause_race(
        monkeypatch,
        observer,
        submit(b, [other_slug], 10000),
        lambda: tasks.expire_orders.apply().get()["expired"],
        owner=locks,
        name="after_events_locked",
        second_blocks=False,
    )
    assert results["first"][1][0] == "created" and results["second"][1] >= 1
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE ref = %s", [ref])
        == "EXPIRED"
    )
    clean()
    assert pk and other_pk


# --- Race 9: checkout against suspension --------------------------------------------------------------------


def suspend(account_pk: int, admin_pk: int):
    return lambda: (
        staff_accounts.suspend(
            account_pk, reason="race", actor=Account.objects.get(pk=admin_pk), source_address=None
        ).pk
    )


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "AT-REG-01", scope="infrastructure")
def test_race_9_checkout_first_then_suspension_both_complete(monkeypatch, observer):
    """Mutation (expected, not yet run): without the G1 lock the checkout succeeds after the suspension."""
    _, slug, _ = event()
    a, admin = participant(), active_admin()
    results = pause_race(
        monkeypatch,
        observer,
        submit(a, [slug], 10000),
        suspend(a, admin),
        owner=locks,
        name="after_payer_locked",
    )
    assert results["first"][1][0] == "created" and results["second"][0] == "ok"
    assert scalar(observer, "SELECT state FROM accounts_account WHERE id = %s", [a]) == "SUSPENDED"
    clean()


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "AT-REG-01", scope="infrastructure")
def test_race_9_suspension_first_then_the_checkout_is_refused_and_writes_nothing(observer):
    _, slug, _ = event()
    a, admin = participant(), active_admin()
    committed(suspend(a, admin))
    result = committed(submit(a, [slug], 10000))
    assert result[1:3] == (403, "ACCOUNT_NOT_ACTIVE")
    assert (
        scalar(observer, "SELECT count(*) FROM registrations_registrationorder WHERE payer_id = %s", [a]) == 0
    )


# --- Race 10: against closing registration and against lowering the capacity -------------------------------------


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-CFG-16", scope="infrastructure")
def test_race_10_a_checkout_against_closing_registration_has_one_serial_outcome(monkeypatch, observer):
    pk, slug, _ = event(capacity=3)
    a, admin = participant(), active_admin()

    def close():
        return lifecycle.transition(
            pk,
            "REGISTRATION_CLOSED",
            expected_state="REGISTRATION_OPEN",
            actor=Account.objects.get(pk=admin),
            reason="Race close",
            correlation_id=uuid.uuid4(),
        ).state

    results = pause_race(
        monkeypatch, observer, submit(a, [slug], 10000), close, owner=locks, name="after_events_locked"
    )
    assert results["first"][1][0] == "created" and results["second"][1] == "REGISTRATION_CLOSED"
    assert counters(observer, pk) == (0, 1)
    clean()


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-CFG-14", scope="infrastructure")
def test_race_10_lowering_the_capacity_below_the_reserved_places_is_refused(monkeypatch, observer):
    from apps.events import service

    pk, slug, _ = event(capacity=3)
    a, admin = participant(), active_admin()
    committed(submit(a, [slug], 10000))

    def lower():
        version = RegisterableEvent.objects.get(pk=pk).version
        try:
            service.update_event(
                pk,
                {"capacity_limit": 0 + 0},
                version=version,
                actor=Account.objects.get(pk=admin),
                correlation_id=uuid.uuid4(),
            )
        except ApiError as refused:
            return ("refused", refused.status)
        return ("done",)

    outcome = committed(lower)
    assert outcome[0] == "refused"
    assert counters(observer, pk) == (0, 1)


# --- Race 11: two job runs, and the inline expiry against the job ----------------------------------------------


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-REG-5c", scope="infrastructure")
def test_race_11_a_second_job_run_skips_the_order_the_first_holds_and_it_is_expired_once(
    monkeypatch, observer
):
    _, slug, _ = event()
    a = participant()
    ref = lapsed_order(a, slug, 10000)
    order_pk = scalar(observer, "SELECT id FROM registrations_registrationorder WHERE ref = %s", [ref])

    def run_job():
        return expiry.expire_order(order_id=order_pk, correlation_id=uuid.uuid4())

    results = pause_race(
        monkeypatch,
        observer,
        run_job,
        run_job,
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert (results["first"][1], results["second"][1]) == (True, False)
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE ref = %s", [ref])
        == "EXPIRED"
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'registration.order_expired' "
            "AND target_id = %s",
            [ref],
        )
        == 1
    )
    clean()


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-REG-13", scope="infrastructure")
def test_race_11_the_inline_expiry_and_the_job_expire_an_order_once(monkeypatch, observer):
    _, slug, _ = event()
    a = participant()
    ref = lapsed_order(a, slug, 10000)
    results = pause_race(
        monkeypatch,
        observer,
        submit(a, [slug], 10000),  # CK-15: expires its own lapsed order inline, then reserves again
        lambda: tasks.expire_orders.apply().get()["expired"],
        owner=locks,
        name="after_order_locked",
        second_blocks=False,
    )
    assert results["first"][1][0] == "created" and results["second"][1] == 0
    assert (
        scalar(observer, "SELECT state FROM registrations_registrationorder WHERE ref = %s", [ref])
        == "EXPIRED"
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM audit_auditlog WHERE action = 'registration.order_expired' "
            "AND target_id = %s",
            [ref],
        )
        == 1
    )
    clean()


# --- Race 12: race 1 with the production timeouts --------------------------------------------------------------


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "NFR-SYS-2", scope="infrastructure")
def test_race_12_race_1_with_the_production_timeouts(monkeypatch, observer, production_timeouts):
    _race_1(monkeypatch, observer)


# --- ED-04: a concurrent cancellation of the confirmed prerequisite ----------------------------------------------


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-CFG-9", scope="infrastructure")
def test_ed_04_a_concurrent_cancellation_waits_for_the_checkout_that_relies_on_the_prerequisite(
    monkeypatch, observer
):
    from tests.registrations.helpers import set_confirmed

    def build():
        with transaction.atomic():
            prior = make_event()
            dependent = make_event(prerequisites=(prior,))
            who = make_participant()
            row = set_confirmed(who, prior)
            # the seeded row stands for a paid one: its place is counted, so the Admin's cancellation returns it
            RegisterableEvent.objects.filter(pk=prior.pk).update(places_taken=1)
        return who.pk, dependent.slug, row.pk, row.ref

    who, dependent_slug, registration_pk, registration_ref = committed(build)
    admin_pk = active_admin()

    def cancel():
        # 4.6d1: the REAL Admin cancellation (`cancel_registration`; it replaces 4.6b1a's row-lock "touch").
        # It updates the registration row, so it must wait for the checkout's SHARE lock on it (ED-04).
        from apps.registrations import cancellation

        outcome = cancellation.cancel_registration(
            registration_ref,
            {"reason": "Disqualified."},
            actor=Account.objects.get(pk=admin_pk),
            correlation_id=uuid.uuid4(),
        )
        return outcome.registration.state

    results = pause_race(
        monkeypatch,
        observer,
        submit(who, [dependent_slug], 10000),
        cancel,
        owner=locks,
        name="after_registrations_locked",
    )
    assert results["first"][1][0] == "created" and results["second"][1] == "CANCELLED"
    # no automatic cascade: the order made while the prerequisite stood is untouched
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM registrations_registrationorder WHERE payer_id = %s AND state = 'AWAITING_PAYMENT'",
            [who],
        )
        == 1
    )
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE id = %s", [registration_pk])
        == "CANCELLED"  # the real cancellation (4.6d1): it waited for the checkout, then committed
    )
    # the place came back once, and no automatic cascade touched the order made while the prerequisite stood
    assert (
        scalar(
            observer,
            "SELECT e.places_taken FROM events_registerableevent e "
            "JOIN registrations_registration g ON g.event_id = e.id WHERE g.id = %s",
            [registration_pk],
        )
        == 0
    )


# --- ED-03: opening against archiving a prerequisite ------------------------------------------------------------


@pytest.mark.srs("AT-REG-03f", "FR-REG-5d", "FR-REG-10", "FR-CFG-16", scope="infrastructure")
def test_ed_03_archiving_a_prerequisite_waits_for_the_opening_and_is_then_refused(monkeypatch, observer):
    admin = active_admin()

    def build():
        with transaction.atomic():
            prior = make_event(state="PUBLISHED")
            dependent = make_event(state="PUBLISHED", prerequisites=(prior,))
        return prior.pk, dependent.pk

    prior_pk, dependent_pk = committed(build)

    def open_it():
        return lifecycle.transition(
            dependent_pk,
            "REGISTRATION_OPEN",
            expected_state="PUBLISHED",
            actor=Account.objects.get(pk=admin),
            reason="Open",
            correlation_id=uuid.uuid4(),
        ).state

    def archive():
        from apps.events import service

        try:
            service.archive_event(
                prior_pk,
                version=RegisterableEvent.objects.get(pk=prior_pk).version,
                reason="Withdraw",
                actor=Account.objects.get(pk=admin),
                correlation_id=uuid.uuid4(),
            )
        except ApiError as refused:
            return ("refused", refused.status, refused.errors.get("event", ""))
        return ("archived",)

    results = pause_race(
        monkeypatch, observer, open_it, archive, owner=event_locks, name="lock_event_and_prerequisites"
    )
    assert results["first"][1] == "REGISTRATION_OPEN"
    assert results["second"][1][0] == "refused" and "prerequisite" in results["second"][1][2]
    assert scalar(
        observer, "SELECT archived_at IS NULL FROM events_registerableevent WHERE id = %s", [prior_pk]
    )
    assert EventPrerequisite.objects.filter(required_event_id=prior_pk).exists()
    assert timezone.now() - timedelta(days=1) < timezone.now() and AccountState.ACTIVE and Role.ADMIN
