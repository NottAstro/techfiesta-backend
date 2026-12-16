# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text)
"""The close-out under concurrency, on real worker connections that commit (4.14b1 plan B.7: R-1, R-2, R-3,
T-14 and T-15 in their committed forms; 4.14b2 plan section 4: R-4, R-5, R-6). Run as its own session:
`pytest tests_committed`.

The close-out state is a singleton, so every test leaves it OPEN (a close is followed by a reopen) and the
checks are replaced by one passing check: these tests prove the engine's locking, not the sources. R-4 to R-6
replace it again with the one real check each of them races.

MUTATIONS, expected and NOT run: taking the singleton lock after the checks instead of first would let the two
closes of R-1 both pass the "already closed" test; opening the close in READ COMMITTED would make the waiting
close in T-15 see the first close's row and answer `ALREADY_CLOSED` without the 40001 retry (the test asserts
the retry happened)."""

from __future__ import annotations

import threading
import uuid

import pytest
from django.db import OperationalError, connection, connections

from apps.accounts.models import Account
from apps.audit.models import AuditLog
from apps.core.db import retry
from apps.core.errors import ApiError
from apps.events.models import RegisterableEvent
from apps.ledger.types import EntryType
from apps.reconciliation import acknowledgements, checks, closeout
from apps.reconciliation.checks import CheckResult
from apps.reconciliation.models import Acknowledgement, CloseoutEvent
from apps.reconciliation.types import CheckStatus
from tests.ledger.helpers import Actor, cid, credit, make_participant, make_staff, posting, src
from tests_committed.race import active_admin, committed

REAL_REGISTRY = checks.REGISTRY  # captured before the autouse fixture replaces it
pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-ANL-20", scope="infrastructure")]
REASON = "Closing for the race test"


@pytest.fixture(autouse=True)
def _one_passing_check(monkeypatch, observer):
    monkeypatch.setattr(
        checks,
        "REGISTRY",
        (("T-0", "A test check", lambda: CheckResult("", "", CheckStatus.PASS), False, "b1"),),
    )
    yield
    state = observer.execute("SELECT state FROM reconciliation_closeoutstate").fetchone()[0]
    if state == "CLOSED":  # leave it OPEN for the next test (a reopen is the only way back)
        admin = active_admin()
        committed(
            lambda: closeout.reopen(
                actor_id=admin,
                reason=REASON,
                confirm="REOPEN RECONCILIATION",
                key=_key(),
                correlation_id=uuid.uuid4(),
            )
        )


def _key() -> str:
    return "race-" + uuid.uuid4().hex[:16]


def _digest(admin_pk: int) -> str:
    def preview():
        return closeout.preview(actor=Account.objects.get(pk=admin_pk), correlation_id=uuid.uuid4())[
            "report_sha256"
        ]

    return committed(preview)


def _close(admin_pk: int, sha: str):
    return closeout.close(
        actor_id=admin_pk,
        reason=REASON,
        confirm="CLOSE RECONCILIATION",
        report_sha256=sha,
        key=_key(),
        correlation_id=uuid.uuid4(),
    )


def _events(observer) -> int:
    return observer.execute(
        "SELECT count(*) FROM reconciliation_closeoutevent WHERE kind = 'CLOSED'"
    ).fetchone()[0]


def _in_thread(results: dict, name: str, fn, start: threading.Barrier | None = None):
    def run():
        try:
            if start:
                start.wait(10)
            results[name] = fn()
        except BaseException as exc:  # noqa: BLE001  (reported to the test)
            results[name] = exc
        finally:
            connections.close_all()

    thread = threading.Thread(target=run, name=name)
    thread.start()
    return thread


def test_r1_two_closes_at_once_write_exactly_one_event_and_one_audit_row(observer):
    admin = active_admin()
    sha = _digest(admin)
    before, audits = _events(observer), AuditLog.objects.filter(action="reconciliation.closed").count()
    start, results = threading.Barrier(2), {}
    threads = [_in_thread(results, f"c{n}", lambda: _close(admin, sha), start) for n in range(2)]
    for thread in threads:
        thread.join(40)
    outcomes = sorted(
        (value[0] if isinstance(value, tuple) else getattr(value, "status", type(value).__name__))
        for value in results.values()
    )
    assert outcomes == [201, 409], results  # one close, one ALREADY_CLOSED (never a second event)
    loser = next(v for v in results.values() if isinstance(v, ApiError))
    assert loser.extra["detail_code"] == "ALREADY_CLOSED"
    assert _events(observer) == before + 1
    assert committed(lambda: AuditLog.objects.filter(action="reconciliation.closed").count()) == audits + 1


def test_t15_a_close_that_waited_behind_another_gets_40001_is_retried_and_answers_already_closed(
    observer, monkeypatch
):
    admin = active_admin()
    sha = _digest(admin)
    before = _events(observer)
    held, release = threading.Event(), threading.Event()
    original, attempts = closeout._lock_state, []

    def slow_lock():
        value = original()
        attempts.append(threading.current_thread().name)
        if threading.current_thread().name == "first" and len(attempts) == 1:
            held.set()
            assert release.wait(20)
        return value

    monkeypatch.setattr(closeout, "_lock_state", slow_lock)
    seen: list[str | None] = []
    real_sqlstate = retry.sqlstate_of
    monkeypatch.setattr(retry, "sqlstate_of", lambda exc: seen.append(real_sqlstate(exc)) or seen[-1])
    results: dict = {}
    first = _in_thread(results, "first", lambda: _close(admin, sha))
    assert held.wait(15)
    second = _in_thread(results, "second", lambda: _close(admin, sha))
    for _ in range(100):  # the second is waiting on the singleton row
        waiting = observer.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()"
        ).fetchone()[0]
        if waiting:
            break
        threading.Event().wait(0.1)
    release.set()
    first.join(40)
    second.join(40)
    assert results["first"][0] == 201
    assert (
        isinstance(results["second"], ApiError) and results["second"].extra["detail_code"] == "ALREADY_CLOSED"
    )
    assert "40001" in seen  # it waited, got a serialization failure and ran again as a fresh transaction
    assert _events(observer) == before + 1


def test_t15_with_the_retries_exhausted_the_serialization_failure_surfaces_and_nothing_is_written(
    observer, monkeypatch
):
    admin = active_admin()
    sha = _digest(admin)
    before = _events(observer)
    held, release = threading.Event(), threading.Event()
    original, count = closeout._lock_state, []

    def slow_lock():
        value = original()
        count.append(1)
        if threading.current_thread().name == "first" and len(count) == 1:
            held.set()
            assert release.wait(20)
        return value

    monkeypatch.setattr(closeout, "_lock_state", slow_lock)
    monkeypatch.setattr(closeout, "retry_on_conflict", lambda fn: retry.retry_on_conflict(fn, attempts=1))
    results: dict = {}
    first = _in_thread(results, "first", lambda: _close(admin, sha))
    assert held.wait(15)
    second = _in_thread(results, "second", lambda: _close(admin, sha))
    for _ in range(100):
        waiting = observer.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()"
        ).fetchone()[0]
        if waiting:
            break
        threading.Event().wait(0.1)
    release.set()
    first.join(40)
    second.join(40)
    assert results["first"][0] == 201
    assert (
        isinstance(results["second"], OperationalError) and retry.sqlstate_of(results["second"]) == "40001"
    )  # the busy answer, 503 with Retry-After
    assert _events(observer) == before + 1


def test_r2_a_reopen_waits_for_a_transaction_holding_closed_at_with_the_lock_and_then_wins(observer):
    admin = active_admin()
    committed(lambda: _close(admin, _digest(admin)))
    held, release = threading.Event(), threading.Event()
    results: dict = {}

    def purge_side():  # what 4.15b does at start, resume and each batch: read the marker FOR SHARE and work
        from django.db import transaction

        with transaction.atomic():
            results["seen"] = closeout.closed_at(lock=True)
            held.set()
            assert release.wait(20)

    first = _in_thread(results, "purge", purge_side)
    assert held.wait(15)
    reopening = _in_thread(
        results,
        "reopen",
        lambda: closeout.reopen(
            actor_id=admin,
            reason=REASON,
            confirm="REOPEN RECONCILIATION",
            key=_key(),
            correlation_id=uuid.uuid4(),
        ),
    )
    for _ in range(100):
        waiting = observer.execute(
            "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()"
        ).fetchone()[0]
        if waiting:
            break
        threading.Event().wait(0.1)
    assert waiting and "reopen" not in results  # the reopen waits for the purge side's transaction
    release.set()
    first.join(30)
    reopening.join(40)
    assert results["seen"] is not None and results["reopen"][0] == 201
    assert committed(closeout.closed_at) is None  # the other order: once reopened, the gate fails


def test_r3_the_same_discrepancy_acknowledged_twice_at_once_gives_one_row_and_one_409(observer):
    def make():
        manager = Actor.staff(make_staff().pk, roles={"COIN_MANAGER"})
        who = make_participant()
        original = credit(who, 100)
        with posting([who]) as session:
            session.debit(
                participant=who.pk,
                type=EntryType.CHALLENGE_ACCEPT_FEE,
                amount=70,
                source=src(),
                correlation_id=cid(),
            )
        with posting([who], manager) as session:
            return session.reverse(
                entry_id=original.id, correlation_id=cid(), reason="Refunded", type=EntryType.REVERSAL
            ).ref

    from apps.ledger import releasers, sources

    sources.register("probe", "A test-only business event")
    releasers.register("probe", releasers.default_releaser)
    try:
        ref = committed(make)
    finally:
        releasers.unregister("probe")
    admin = active_admin()
    start, results = threading.Barrier(2), {}

    def acknowledge():
        from django.db import transaction

        with transaction.atomic():
            return acknowledgements.acknowledge(
                actor_id=admin,
                subject_key=f"SHORTFALL:{ref}",
                disposition="EXPLAINED",
                reason="Explained in the race",
                correlation_id=uuid.uuid4(),
            )

    threads = [_in_thread(results, f"a{n}", acknowledge, start) for n in range(2)]
    for thread in threads:
        thread.join(30)
    errors = [v for v in results.values() if isinstance(v, ApiError)]
    assert len(errors) == 1 and errors[0].extra["detail_code"] == "ALREADY_ACKNOWLEDGED", results
    assert committed(lambda: Acknowledgement.objects.filter(subject_key=f"SHORTFALL:{ref}").count()) == 1


def test_t14_an_event_written_in_an_earlier_transaction_cannot_close_the_state(observer):
    """RC-11: the guard names the transaction. A CLOSED event committed earlier cannot be used by a later
    transaction to flip the row, even as the table owner."""
    admin = active_admin()
    committed(lambda: _close(admin, _digest(admin)))
    committed(
        lambda: closeout.reopen(
            actor_id=admin,
            reason=REASON,
            confirm="REOPEN RECONCILIATION",
            key=_key(),
            correlation_id=uuid.uuid4(),
        )
    )
    event = observer.execute(
        "SELECT id FROM reconciliation_closeoutevent WHERE kind = 'CLOSED' ORDER BY seq DESC LIMIT 1"
    ).fetchone()[0]

    def forge():
        with connection.cursor() as cursor:
            cursor.execute(
                "UPDATE reconciliation_closeoutstate SET state = 'CLOSED', current_event_id = %s, version = version + 1 WHERE id = 1",
                [event],
            )

    with pytest.raises(Exception) as refused:  # noqa: PT011
        committed(forge)
    assert "23001" in str(getattr(refused.value.__cause__, "sqlstate", "")) or "CLOSED" in str(refused.value)
    assert observer.execute("SELECT state FROM reconciliation_closeoutstate").fetchone()[0] == "OPEN"
    assert CloseoutEvent is not None


def test_r2_variant_a_reopen_that_waited_for_a_purge_that_commits_cooling_off_is_refused_without_a_40001(
    observer,
):
    """Review M-1: the reopen runs in READ COMMITTED, so after waiting for 4.15b's FOR SHARE it reads the
    committed purge state afresh and answers PURGE_STARTED, through the real SQL function. A stand-in
    `privacy_purgerun` table (4.15b's own is not built) holds the COOLING_OFF row the purge side commits. In
    REPEATABLE READ the reopen's snapshot would predate that row and the reopen would wrongly succeed."""
    admin = active_admin()
    committed(lambda: _close(admin, _digest(admin)))
    observer.execute(
        "CREATE TABLE IF NOT EXISTS privacy_purgerun (id bigint PRIMARY KEY, state varchar(20) NOT NULL)"
    )
    try:
        held, release = threading.Event(), threading.Event()
        results: dict = {}

        def purge_side():
            from django.db import connection, transaction

            with transaction.atomic():
                closeout.closed_at(lock=True)
                with connection.cursor() as cursor:
                    cursor.execute("INSERT INTO privacy_purgerun VALUES (1, 'COOLING_OFF')")
                held.set()
                assert release.wait(20)

        first = _in_thread(results, "purge", purge_side)
        assert held.wait(15)
        reopening = _in_thread(
            results,
            "reopen",
            lambda: closeout.reopen(
                actor_id=admin,
                reason=REASON,
                confirm="REOPEN RECONCILIATION",
                key=_key(),
                correlation_id=uuid.uuid4(),
            ),
        )
        for _ in range(100):
            if observer.execute(
                "SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock' AND datname = current_database()"
            ).fetchone()[0]:
                break
            threading.Event().wait(0.1)
        release.set()
        first.join(30)
        reopening.join(40)
        refused = results["reopen"]
        assert isinstance(refused, ApiError) and refused.extra["detail_code"] == "PURGE_STARTED", results
        assert committed(closeout.closed_at) is not None  # still closed
    finally:
        observer.execute("DROP TABLE IF EXISTS privacy_purgerun")


# --- 4.14b2: R-4 to R-6 --------------------------------------------------------------------------------------


@pytest.fixture
def probe_source():
    from apps.ledger import releasers, sources

    if not sources.is_registered("probe"):
        sources.register("probe", "A test-only business event")
    releasers.register("probe", releasers.default_releaser)
    yield
    releasers.unregister("probe")


def _only(monkeypatch, check_id: str, function=None) -> None:
    """The one real check `check_id`, or `function` in its place."""
    monkeypatch.setattr(
        checks,
        "REGISTRY",
        tuple((i, t, function or f, a, s) for i, t, f, a, s in REAL_REGISTRY if i == check_id),
    )


def test_r4_an_unsettle_that_commits_during_a_close_is_reported_as_drift_and_leaks_no_40001(
    observer, monkeypatch, probe_source
):
    """The close decides on its own snapshot (the event is SETTLED in it); the unsettle is not blocked by it."""
    from apps.results import service as results_service
    from tests_committed.test_results_races import ctx, finalised, settle, world

    w = finalised(world())
    committed(settle(w))
    ref = committed(lambda: RegisterableEvent.objects.get(pk=w["event"]).ref)
    real = checks._events_settled

    def our_event_only():  # earlier race files leave unsettled events behind, which can never be removed
        refs = [r for r in real().refs if r == ref]
        status = CheckStatus.FAIL if refs else CheckStatus.PASS
        return CheckResult("", "", status, refs=refs)

    monkeypatch.setattr(checks, "MAX_REFS", 10**6)
    _only(monkeypatch, "E-1", our_event_only)
    admin = active_admin()
    sha = _digest(admin)
    before = _events(observer)
    held, release = threading.Event(), threading.Event()
    original = closeout.build_report

    def paused_after_the_checks(results):
        if threading.current_thread().name == "first":
            held.set()
            assert release.wait(20)
        return original(results)

    monkeypatch.setattr(closeout, "build_report", paused_after_the_checks)
    results: dict = {}
    first = _in_thread(results, "first", lambda: _close(admin, sha))
    assert held.wait(15), results
    committed(
        lambda: results_service.unsettle(
            actor_id=w["admin"], event_id=w["event"], body={"reason": "Race unsettle"}, ctx=ctx()
        )
    )
    release.set()
    first.join(40)
    assert isinstance(results["first"], tuple) and results["first"][0] == 201, results
    assert _events(observer) == before + 1
    assert [(d["id"], d["now"]) for d in committed(closeout.drift) if d["kind"] == "CHECK"] == [
        ("E-1", "FAIL")
    ]


def test_r5_a_note_racing_new_money_lands_on_the_old_key_and_the_new_key_still_blocks(
    observer, monkeypatch, probe_source
):
    from apps.reconciliation import vendors
    from tests.reconciliation.test_b2_checks import reverse_after_handover
    from tests.redemption.world import make_scene

    scene = committed(lambda: make_scene(price=70, stock=10, funds=500))
    committed(lambda: reverse_after_handover(scene))

    def our_key() -> str:
        [key] = [k for k in vendors.collect().keys if f":{scene.item.ref}:" in k]
        return key

    old = committed(our_key)
    admin = active_admin()
    held, release = threading.Event(), threading.Event()
    original = acknowledgements.is_outstanding

    def paused_after_the_read(base):
        found = original(base)
        if threading.current_thread().name == "first":
            held.set()
            assert release.wait(20)
        return found

    monkeypatch.setattr(acknowledgements, "is_outstanding", paused_after_the_read)

    def acknowledge():
        from django.db import transaction

        with transaction.atomic():
            return acknowledgements.acknowledge(
                actor_id=admin,
                subject_key=old,
                disposition="EXPLAINED",
                reason="Explained in the race",
                correlation_id=uuid.uuid4(),
            )

    results: dict = {}
    first = _in_thread(results, "first", acknowledge)
    assert held.wait(15), results
    committed(lambda: reverse_after_handover(scene))  # not blocked: the money moves while the note is written
    release.set()
    first.join(30)
    assert getattr(results["first"], "subject_key", None) == old, results
    new = committed(our_key)
    assert new != old
    assert not Acknowledgement.objects.filter(subject_key=new).exists()
    _only(monkeypatch, "V-1")
    monkeypatch.setattr(checks, "MAX_REFS", 10**6)
    result = committed(lambda: checks.evaluate("V-1"))
    assert result.status == CheckStatus.FAIL and new in result.refs and old not in result.refs


def test_r6_a_close_against_a_finishing_expiry_sweep_is_decided_on_its_snapshot_without_waiting(
    observer, monkeypatch, probe_source
):
    """The sweep's last transaction stays open while the close runs under a 5 s statement timeout."""
    from django.db import transaction

    from apps.festival.models import PlatformSettings
    from apps.ledger import expiry
    from apps.ledger.models import ExpiryRun
    from tests.ledger.expiry_helpers import drain, past

    def drain_all():
        for run in ExpiryRun.objects.filter(state=expiry.RUNNING):
            drain(run)

    def due_run():
        credit(make_participant(), 100)
        PlatformSettings.objects.update(coin_expiry_at=past(60))
        return expiry.ensure_global_run().pk

    try:
        committed(drain_all)
        run_id = committed(due_run)
        _only(monkeypatch, "X-1")
        admin = active_admin()
        held, release = threading.Event(), threading.Event()

        def sweep():
            with transaction.atomic():
                drain(ExpiryRun.objects.get(pk=run_id))
                held.set()
                assert release.wait(20)
            return "swept"

        def close_with_a_timeout(sha):
            with connection.cursor() as cursor:
                cursor.execute("SET statement_timeout = '5s'")
            return _close(admin, sha)

        before = _events(observer)
        sha = _digest(admin)
        results: dict = {}
        first = _in_thread(results, "sweep", sweep)
        assert held.wait(20), results
        second = _in_thread(results, "close", lambda: close_with_a_timeout(sha))
        second.join(20)
        finished_while_the_sweep_was_open = not second.is_alive()
        release.set()
        first.join(30)
        second.join(30)
        assert finished_while_the_sweep_was_open and results["sweep"] == "swept", results
        refused = results["close"]
        assert isinstance(refused, ApiError) and refused.extra["detail_code"] == "CHECKS_FAILED", results
        assert [c["code"] for c in refused.extra["checks"]] == ["SWEEP_RUNNING"]
        assert _events(observer) == before
        assert _close_committed(admin)[0] == 201  # a fresh snapshot sees the finished sweep
    finally:
        observer.execute("UPDATE festival_platformsettings SET coin_expiry_at = NULL WHERE id = 1")


def _close_committed(admin_pk: int):
    sha = _digest(admin_pk)
    return committed(lambda: _close(admin_pk, sha))
