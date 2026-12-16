# ruff: noqa: S101  (test assertions)
"""The warden export's group numbers and snapshot under concurrency (4.13b plan section 6, X4 and an X1 form).
Run as its own session: `pytest tests_committed`. Every race uses NEW participants (rows here can never be
deleted) and reads through committed worker connections.

MUTATION. X4, expected and NOT run: the number taken from `max(group_no) + 1` instead of the sequence would
make the loser fail on `accommodation_app_group_no_key` (23505)."""

from __future__ import annotations

import threading

import pytest
from django.db import connections

from apps.accommodation import review, warden_export
from apps.accommodation.models import Application
from apps.accounts.models import Account
from apps.audit import service as audit
from tests.accommodation.world import external, make_application, move, open_booking, staff
from tests_committed.race import committed

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-ACM-21", "FR-ACM-25", scope="infrastructure"),
]


@pytest.fixture(autouse=True)
def _booking_closed_afterwards(observer):
    yield
    observer.execute(
        "UPDATE accommodation_settings SET version = version + 1, intake_mode = 'CLOSED', capacity = NULL "
        "WHERE id = 1"
    )


def _paid_applications(n: int) -> tuple[int, list[str]]:
    def make():
        open_booking(capacity=100)
        admin = staff()
        rows = [make_application(external(), state="SUBMITTED") for _ in range(n)]
        for row in rows:
            move(row, "PAID")
        return admin.pk, [row.ref for row in rows]

    return committed(make)


def test_x4_two_confirmations_at_once_get_distinct_permanent_group_numbers():
    admin_pk, refs = _paid_applications(2)
    start = threading.Barrier(2)
    results: dict[str, object] = {}

    def confirm(ref: str):
        try:
            start.wait(10)
            admin = Account.objects.get(pk=admin_pk)
            results[ref] = review.confirm(actor=admin, ref=ref, correlation_id=audit.new_correlation_id())
        except Exception as exc:  # noqa: BLE001  (reported to the test)
            results[ref] = exc
        finally:
            connections.close_all()

    threads = [threading.Thread(target=confirm, args=(ref,)) for ref in refs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert all(not isinstance(results[ref], BaseException) for ref in refs), results
    rows = committed(lambda: list(Application.objects.filter(ref__in=refs).values_list("state", "group_no")))
    assert sorted(state for state, _ in rows) == ["CONFIRMED", "CONFIRMED"]
    numbers = [number for _, number in rows]
    assert None not in numbers and len(set(numbers)) == 2


def test_x1_an_export_sees_a_confirmation_wholly_or_not_at_all():
    """A confirmation that commits while an export reads is wholly in the file or wholly out. The export is
    one REPEATABLE READ snapshot, so its selection is read directly here (a bare fixture has no payment)."""
    admin_pk, refs = _paid_applications(1)
    seen: list[tuple] = []

    def snapshot():
        from apps.core.db.snapshot import read_snapshot

        with read_snapshot():
            rows = Application.objects.filter(ref__in=refs, state__in=warden_export.EXPORTED_STATES)
            first = list(rows.values_list("ref", "group_no"))
            # the confirmation commits on another connection between the two reads
            committed(
                lambda: review.confirm(
                    actor=Account.objects.get(pk=admin_pk),
                    ref=refs[0],
                    correlation_id=audit.new_correlation_id(),
                )
            )
            second = list(rows.values_list("ref", "group_no"))
        seen.extend([first, second])

    committed(snapshot)
    assert seen[0] == seen[1] == []  # the snapshot never changes underneath the export
    after = committed(lambda: list(Application.objects.filter(ref__in=refs).values_list("state", "group_no")))
    assert after[0][0] == "CONFIRMED" and after[0][1] is not None


def test_x2_export_against_rejection_sees_confirmed_or_not_and_later_delta_lists_removed():
    admin_pk, refs = _paid_applications(1)
    committed(
        lambda: review.confirm(
            actor=Account.objects.get(pk=admin_pk),
            ref=refs[0],
            correlation_id=audit.new_correlation_id(),
        )
    )
    ref = refs[0]
    seen: list[tuple[list[tuple], list[str]]] = []

    def snapshot():
        from apps.accommodation import clock
        from apps.core.db.snapshot import read_snapshot

        with read_snapshot():
            snap_at = clock.instant()
            rows = Application.objects.filter(ref=ref, state__in=warden_export.EXPORTED_STATES)
            first = list(rows.values_list("ref", "group_no"))
            removed_before = [r[0] for r in warden_export._removed(snap_at)]
            committed(
                lambda: review.reject(
                    actor=Account.objects.get(pk=admin_pk),
                    ref=ref,
                    reason="Capacity adjustment after confirmation",
                    correlation_id=audit.new_correlation_id(),
                )
            )
            second = list(rows.values_list("ref", "group_no"))
            removed_during = [r[0] for r in warden_export._removed(snap_at)]
            seen.append((first, removed_before))
            seen.append((second, removed_during))
            return snap_at

    snap_at = committed(snapshot)
    assert seen[0][0] == seen[1][0] and len(seen[0][0]) == 1
    assert seen[0][1] == seen[1][1] == []
    later_removed = committed(lambda: warden_export._removed(snap_at))
    assert any(r[0] == ref and r[1] == seen[0][0][0][1] for r in later_removed)


def test_x3_delta_commit_order_gap_absent_without_overlap_and_captured_with_wx9_overlap(monkeypatch):
    from datetime import timedelta

    from apps.accommodation import clock, payable

    admin_pk, refs = _paid_applications(1)
    ref = refs[0]
    paused = threading.Event()
    release = threading.Event()
    original_record = payable.audit.record

    def paused_record(action, **kw):
        res = original_record(action, **kw)
        if action == payable.AuditAction.ACCOMMODATION_CONFIRMED and kw.get("target") == (
            "accommodation_application",
            ref,
        ):
            paused.set()
            assert release.wait(15)
        return res

    monkeypatch.setattr(payable.audit, "record", paused_record)

    since_initial = committed(clock.instant)
    confirm_result: dict[str, object] = {}

    def run_confirm():
        try:
            confirm_result["ok"] = review.confirm(
                actor=Account.objects.get(pk=admin_pk),
                ref=ref,
                correlation_id=audit.new_correlation_id(),
            )
        except Exception as exc:  # noqa: BLE001
            confirm_result["err"] = exc
        finally:
            connections.close_all()

    t = threading.Thread(target=run_confirm)
    t.start()
    try:
        assert paused.wait(15)

        def delta_snapshot(since):
            from apps.core.db.snapshot import read_snapshot

            with read_snapshot():
                snap_at = clock.instant()
                found = list(
                    Application.objects.filter(
                        ref=ref,
                        state__in=warden_export.EXPORTED_STATES,
                        confirmed_at__gte=since,
                    ).values_list("ref", "confirmed_at")
                )
                return snap_at, found

        snap1, found1 = committed(lambda: delta_snapshot(since_initial))
        assert found1 == []
    finally:
        release.set()
    t.join(15)
    assert "ok" in confirm_result, confirm_result

    # Uncommitted confirmed_at used transaction_timestamp(), which precedes snap1's statement_timestamp()
    zero_overlap_snap, found_zero = committed(lambda: delta_snapshot(snap1))
    assert zero_overlap_snap >= snap1
    assert found_zero == []

    # With WX-9's 10-minute overlap window, the next DELTA captures it cleanly
    _, found_overlap = committed(lambda: delta_snapshot(snap1 - timedelta(minutes=10)))
    assert len(found_overlap) == 1 and found_overlap[0][0] == ref


@pytest.mark.parametrize("complete_first", [True, False])
def test_x5_complete_against_reject_has_one_serial_outcome(observer, monkeypatch, complete_first):
    from datetime import timedelta

    from apps.accommodation import completion
    from apps.core.errors import ApiError
    from apps.festival.models import PlatformSettings

    admin_pk, refs = _paid_applications(1)
    ref = refs[0]
    app_id = committed(lambda: Application.objects.filter(ref=ref).values_list("id", flat=True).get())
    committed(
        lambda: review.confirm(
            actor=Account.objects.get(pk=admin_pk),
            ref=ref,
            correlation_id=audit.new_correlation_id(),
        )
    )
    prev_dates = committed(
        lambda: (
            PlatformSettings.objects.filter(pk=1)
            .values_list("festival_start_date", "festival_end_date")
            .get()
        )
    )
    today_ist = observer.execute(
        "SELECT (statement_timestamp() AT TIME ZONE 'Asia/Kolkata')::date"
    ).fetchone()[0]
    committed(
        lambda: PlatformSettings.objects.filter(pk=1).update(
            festival_start_date=today_ist - timedelta(days=3),
            festival_end_date=today_ist - timedelta(days=1),
        )
    )
    try:
        paused = threading.Event()
        release = threading.Event()
        outcomes: dict[str, object] = {}

        if complete_first:
            orig_lock_row = completion.locks.lock_row

            def paused_complete_lock(table, col, value, mode, **kw):
                res = orig_lock_row(table, col, value, mode, **kw)
                if table == "accommodation_application" and value == app_id:
                    paused.set()
                    assert release.wait(15)
                return res

            monkeypatch.setattr(completion.locks, "lock_row", paused_complete_lock)
        else:
            orig_lock_app = review.locks.lock_application

            def paused_reject_lock(pk):
                orig_lock_app(pk)
                paused.set()
                assert release.wait(15)

            monkeypatch.setattr(review.locks, "lock_application", paused_reject_lock)

        def do_complete():
            try:
                if not complete_first:
                    assert paused.wait(15)
                admin = Account.objects.get(pk=admin_pk)
                outcomes["complete"] = completion.complete_after_festival(
                    actor=admin,
                    reason="Race test festival complete",
                    correlation_id=audit.new_correlation_id(),
                )
            except Exception as exc:  # noqa: BLE001
                outcomes["complete"] = exc
            finally:
                connections.close_all()

        def do_reject():
            try:
                if complete_first:
                    assert paused.wait(15)
                admin = Account.objects.get(pk=admin_pk)
                outcomes["reject"] = review.reject(
                    actor=admin,
                    ref=ref,
                    reason="Race test post-confirm reject",
                    correlation_id=audit.new_correlation_id(),
                )
            except ApiError as exc:
                outcomes["reject"] = ("refused", str(exc.code))
            except Exception as exc:  # noqa: BLE001
                outcomes["reject"] = exc
            finally:
                connections.close_all()

        t1 = threading.Thread(target=do_complete)
        t2 = threading.Thread(target=do_reject)
        t1.start()
        t2.start()
        try:
            assert paused.wait(15)
            # Let the second thread enter and wait on the G12 lock before releasing the holder
            threading.Event().wait(0.2)
        finally:
            release.set()
        t1.join(30)
        t2.join(30)

        assert not isinstance(outcomes.get("complete"), BaseException), outcomes
        row = observer.execute(
            "SELECT state, completed_at, rejected_at FROM accommodation_application WHERE ref = %s",
            [ref],
        ).fetchone()
        state, completed_at, rejected_at = row
        if complete_first:
            assert state == "COMPLETED", row
            assert completed_at is not None and rejected_at is None
            assert outcomes["reject"] == ("refused", "VALIDATION_FAILED"), outcomes
        else:
            assert state == "REJECTED", row
            assert rejected_at is not None and completed_at is None
            assert isinstance(outcomes["reject"], review.Decided), outcomes
            assert outcomes["reject"].ref == ref

        replay = committed(
            lambda: completion.complete_after_festival(
                actor=Account.objects.get(pk=admin_pk),
                reason="Replay check",
                correlation_id=audit.new_correlation_id(),
            )
        )
        assert replay.completed == 0
    finally:
        committed(
            lambda: PlatformSettings.objects.filter(pk=1).update(
                festival_start_date=prev_dates[0],
                festival_end_date=prev_dates[1],
            )
        )
