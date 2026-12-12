# ruff: noqa: S101  (test assertions)
"""Settlement reads and exports under concurrency, on real worker connections that commit (4.12b1 plan
section 6; FR-RDM-27, FR-ANL-18, FR-ANL-22). Run as its own session: `pytest tests_committed`.

S1: a reconciliation read loop runs while handovers are confirmed on other connections. Each read is one
snapshot, so a debit is never seen without its DISPENSE: the stall's row is never divergent and its coins
always equal its units at the price. S2: two exports at once each write exactly one audit row.

MUTATION. S1's coin side and stock side come from ONE statement (`settlement._facts`), so reading each
without `read_snapshot()` would still pass this race: the layer is not separately testable here. The test
guards the property (a report never shows half a confirmation); it does not claim to catch that mutation."""

from __future__ import annotations

import threading
import uuid

import pytest
from django.db import connections

from apps.accounts.models import Account
from apps.redemption import verify
from apps.redemption.services import flow, settlement
from tests.ledger.helpers import make_staff
from tests.redemption.world import make_scene, new_key
from tests_committed.race import committed

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-RDM-27", "FR-ANL-18", scope="infrastructure")]

COUNT_EXPORTS = (
    "SELECT count(*) FROM audit_auditlog WHERE action = 'redemption.inventory_exported' AND actor_id = %s"
)
HANDOVERS = 5  # the cap of waiting redemptions per participant (RD-16)


def _start(scene) -> str:
    return flow.start(
        participant=Account.objects.get(pk=scene.participant.pk),
        token=scene.payload,
        item_ref=scene.item.ref,
        request_key=new_key(),
        correlation_id=uuid.uuid4(),
    ).ref


def _confirm(scene, ref: str) -> None:
    flow.confirm(
        stall_account=Account.objects.get(pk=scene.vendor.account_id),
        ref=ref,
        code=None,
        request_key=new_key(),
        correlation_id=uuid.uuid4(),
    )


def _row(report: dict, scene) -> dict | None:
    for row in report["results"]:
        if (row["stall"] or {}).get("ref") == scene.vendor.ref and row["item"]["ref"] == scene.item.ref:
            return row
    return None


def test_s1_a_report_read_during_handovers_never_shows_half_a_confirmation(observer):
    scene = committed(lambda: make_scene(price=10, stock=HANDOVERS + 2, funds=500))
    refs = [committed(lambda: _start(scene)) for _ in range(HANDOVERS)]
    done = threading.Event()
    failure: list[BaseException] = []

    def confirm_all():
        try:
            for ref in refs:
                _confirm(scene, ref)
        except BaseException as exc:  # noqa: BLE001  (reported to the test)
            failure.append(exc)
        finally:
            done.set()
            connections.close_all()

    worker = threading.Thread(target=confirm_all, name="confirmer")
    worker.start()
    seen: list[int] = []
    while True:
        finished = done.is_set()
        report = committed(settlement.reconcile)
        row = _row(report, scene)
        if row is not None:
            assert row["divergent"] is False and row["flags"] == [], row
            assert row["coins_net"] == row["expected_coins"] == 10 * row["units_dispensed"], row
            seen.append(row["units_dispensed"])
        if finished:
            break
    worker.join(60)
    assert not failure, failure
    assert seen[-1] == HANDOVERS and seen == sorted(seen)
    assert committed(verify.problems) == []


def test_s2_two_exports_at_once_write_one_audit_row_each(observer):
    admin_pk = committed(lambda: make_staff("ADMIN").pk)
    before = observer.execute(
        COUNT_EXPORTS,
        [admin_pk],
    ).fetchone()[0]
    out: dict = {}
    start = threading.Barrier(2, timeout=10)

    def worker(name):
        try:
            start.wait()
            out[name] = settlement.export_inventory(
                actor=Account.objects.get(pk=admin_pk), source_address=None
            )
        except BaseException as exc:  # noqa: BLE001  (reported to the test)
            out[name] = exc
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(n,)) for n in ("a", "b")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert all(isinstance(v, bytes) and v.startswith(b"\xef\xbb\xbf") for v in out.values()), out
    after = observer.execute(
        COUNT_EXPORTS,
        [admin_pk],
    ).fetchone()[0]
    assert after - before == 2
