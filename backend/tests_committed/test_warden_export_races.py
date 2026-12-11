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
