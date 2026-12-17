# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The coin expiry sweep against a stake or redemption release, and against itself, on real worker connections
that commit (4.11b plan section 6; ED-12). Run as its own session: `pytest tests_committed`.

Whichever of the two postings takes the participant's ledger lock first, no coin escapes expiry:
* sweep first: it expires balance minus the active hold and marks the hold; the release that follows is
  expired by one linked EXPIRY (`EXPIRY:after:<entry>`);
* release first: the hold is no longer active, so the sweep expires the whole balance and marks nothing.
Either way the balance ends at 0, the ledger verifies, and the entries are the serial outcome. Each race uses
NEW participants and a run it creates itself; the run is closed afterwards as the owner-visible observer.
"""

from __future__ import annotations

import uuid

import pytest

from apps.ledger import expiry, keys, locks, releasers, sources, verify
from apps.ledger.models import ExpiryCohort, ExpiryRun
from apps.ledger.types import HoldKind
from tests.ledger.helpers import cid, credit, hold, make_participant, posting
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-TOP-18", "FR-LDG-9", scope="infrastructure"),
]
sources.register("probe", "A test-only business event")


@pytest.fixture(autouse=True)
def _probe_releaser():
    releasers.register("probe", releasers.default_releaser)
    yield
    releasers.unregister("probe")


def _scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def _world(kind: HoldKind) -> tuple[int, int, int]:
    """A funded participant (100) with one 30-coin hold, and a COHORT run over everyone of its type."""
    pk = committed(lambda: make_participant().pk)
    committed(lambda: credit(pk, 100))
    hold_id = committed(lambda: hold(pk, 30, kind).id)
    admin_pk = active_admin()

    def make_run() -> int:
        row = ExpiryCohort.objects.create(
            ref=keys.new_ref("XC-"),
            name="race-" + uuid.uuid4().hex[:12],
            participant_type="NMIMS",
            created_by_id=admin_pk,
        )
        return ExpiryRun.objects.create(
            ref=keys.new_ref("XR-"),
            kind="COHORT",
            cohort=row,
            state="RUNNING",
            reason="race",
            requested_by_id=admin_pk,
            request_key=uuid.uuid4().hex[:16],
            request_hash="0" * 64,
            correlation_id=cid(),
        ).pk

    return pk, hold_id, committed(make_run)


def _close(observer, run_id: int) -> None:
    observer.execute(
        "UPDATE ledger_expiryrun SET state = 'DONE', completed_at = now() WHERE id = %s", [run_id]
    )


def _sweep(run_id: int, pk: int):
    return lambda: expiry._expire_one(run_id, pk)


def _release(pk: int, hold_id: int):
    def run():
        with posting([pk]) as session:
            return session.release(hold_id=hold_id, correlation_id=cid()).id

    return run


def _outcome(observer, pk: int) -> dict:
    rows = observer.execute(
        "SELECT type, amount, linked_entry_id IS NOT NULL FROM ledger_ledgerentry "
        "WHERE participant_id = %s AND type = 'EXPIRY' ORDER BY seq",
        [pk],
    ).fetchall()
    balance, held = observer.execute(
        "SELECT balance, held FROM ledger_balance WHERE participant_id = %s", [pk]
    ).fetchone()
    return {"expiries": [(amount, linked) for _, amount, linked in rows], "balance": balance, "held": held}


@pytest.mark.parametrize("kind", [HoldKind.PREDICTION, HoldKind.REDEMPTION])
def test_sweep_first_then_the_release_is_expired_by_one_linked_entry(monkeypatch, observer, kind):
    """Mutation (expected, not yet run): without the mark the release returns 30 coins no sweep will take."""
    pk, hold_id, run_id = _world(kind)
    results = pause_race(
        monkeypatch,
        observer,
        _sweep(run_id, pk),
        _release(pk, hold_id),
        owner=locks,
        name="after_balances_locked",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert _outcome(observer, pk) == {"expiries": [(70, False), (30, True)], "balance": 0, "held": 0}
    assert committed(lambda: verify.problems([pk])) == []
    _close(observer, run_id)


@pytest.mark.parametrize("kind", [HoldKind.PREDICTION, HoldKind.REDEMPTION])
def test_release_first_then_the_sweep_expires_the_whole_balance_with_nothing_linked(
    monkeypatch, observer, kind
):
    pk, hold_id, run_id = _world(kind)
    results = pause_race(
        monkeypatch,
        observer,
        _release(pk, hold_id),
        _sweep(run_id, pk),
        owner=locks,
        name="after_balances_locked",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert _outcome(observer, pk) == {"expiries": [(100, False)], "balance": 0, "held": 0}
    assert committed(lambda: verify.problems([pk])) == []
    _close(observer, run_id)


def test_two_workers_on_one_run_write_one_entry(monkeypatch, observer):
    pk, hold_id, run_id = _world(HoldKind.PREDICTION)
    results = pause_race(
        monkeypatch,
        observer,
        _sweep(run_id, pk),
        _sweep(run_id, pk),
        owner=locks,
        name="after_balances_locked",
    )
    assert results["first"] == ("ok", True) and results["second"] == ("ok", False)
    assert _outcome(observer, pk) == {"expiries": [(70, False)], "balance": 30, "held": 30}
    assert committed(lambda: verify.problems([pk])) == []
    del hold_id
    _close(observer, run_id)


def test_l4_two_applies_with_the_same_key_give_one_run_and_a_replay(monkeypatch, observer):
    """L-4: the loser of the unique `ledger_exprun_request_key` answers as a replay, not a 500."""
    pk, _, run_id = _world(HoldKind.PREDICTION)
    _close(observer, run_id)
    admin_pk = active_admin()
    committed(lambda: [make_participant() for _ in range(10)])  # ED-C25: the cohort's minimum membership
    name = "apply-" + uuid.uuid4().hex[:10]
    cohort_pk = committed(
        lambda: (
            ExpiryCohort.objects.create(
                ref=keys.new_ref("XC-"), name=name, participant_type="NMIMS", created_by_id=admin_pk
            ).pk
        )
    )
    ref = committed(lambda: ExpiryCohort.objects.get(pk=cohort_pk).ref)
    found = committed(lambda: expiry.preview(ExpiryCohort.objects.get(pk=cohort_pk)))
    key = "same-" + uuid.uuid4().hex[:12]

    def call():
        return expiry.apply_cohort(
            actor_id=admin_pk,
            cohort_ref=ref,
            reason="race",
            confirm_count=found.count,
            confirm_total=found.total,
            request_key=key,
            correlation_id=cid(),
        )

    results = pause_race(
        monkeypatch,
        observer,
        lambda: call().replayed,
        lambda: call().replayed,
        owner=expiry,
        name="preview",
        second_blocks=False,
    )
    assert sorted([results["first"][1], results["second"][1]]) == [False, True]
    assert _scalar(observer, "SELECT count(*) FROM ledger_expiryrun WHERE request_key = %s", [key]) == 1
    observer.execute(
        "UPDATE ledger_expiryrun SET state = 'DONE', completed_at = now() "
        "WHERE request_key = %s AND state = 'RUNNING'",
        [key],
    )
    assert pk


def test_l3_a_second_copy_of_the_sweep_job_skips_while_the_first_runs(observer):
    observer.execute("SELECT pg_advisory_lock(%s)", [expiry.RUN_LOCK_KEY])
    try:
        assert committed(lambda: expiry.run_due()) == 0
    finally:
        observer.execute("SELECT pg_advisory_unlock(%s)", [expiry.RUN_LOCK_KEY])
