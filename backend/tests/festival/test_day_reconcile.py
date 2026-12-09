# ruff: noqa: S101  (test assertions)
"""Day-row reconciliation and its locks (4.1 plan S-3 revised, S-6, 6.2; R1 C 4.1-3).

The lock modes are asserted from the SQL the settings transaction issues (`FOR NO KEY UPDATE` for a label
edit, `FOR UPDATE` for a delete, none at all when the count and the labels do not change). Row locks do not
show in `pg_locks`, so the behaviour against a real concurrent writer is proven in tests_committed."""

from __future__ import annotations

import re
import uuid

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from apps.accounts.models import Account, AccountState, ParticipantType, Role
from apps.festival import days
from apps.festival.models import FestivalDay
from apps.festival.service import update_settings

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin() -> Account:
    return Account.objects.create_account(
        "days-admin@example.com",
        full_name="Days Admin",
        role=Role.ADMIN,
        participant_type=ParticipantType.STAFF,
        state=AccountState.ACTIVE,
    )


def _apply(admin: Account, changes: dict) -> list[str]:
    """Run one settings update; return the SQL it issued against the day table."""
    from apps.festival.service import current_settings

    with CaptureQueriesContext(connection) as queries:
        update_settings(
            changes,
            expected_version=current_settings().version,
            actor=admin,
            reason="Days",
            correlation_id=uuid.uuid4(),
        )
    return [q["sql"] for q in queries if "festival_festivalday" in q["sql"]]


def _locks(statements: list[str]) -> list[str]:
    return [s for s in statements if " FOR " in s]


FOUR = {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-21"}


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_a_date_shift_that_keeps_the_count_and_an_info_edit_take_no_day_lock(admin):
    """Mutation: lock every day row on every settings change (the first draft of S-3)."""
    _apply(admin, {**FOUR, "day_labels": ["A", "B", "C", "D"]})
    shifted = _apply(admin, {"festival_start_date": "2027-03-01", "festival_end_date": "2027-03-04"})
    assert _locks(shifted) == []
    assert not any(s.startswith(("UPDATE", "INSERT", "DELETE")) for s in shifted)  # no day row is rewritten
    info = _apply(admin, {"city": "Pune"})
    assert _locks(info) == []


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_a_label_edit_locks_only_the_changed_rows_for_no_key_update(admin):
    """A label edit must not block a 4.3 slot writer's FOR KEY SHARE (only FOR UPDATE conflicts with it)."""
    _apply(admin, {**FOUR, "day_labels": ["A", "B", "C", "D"]})
    statements = _apply(admin, {"day_labels": ["A", "B2", "C", "D2"]})
    locks = _locks(statements)
    assert (
        len(locks) == 1
        and "FOR NO KEY UPDATE" in locks[0]
        and "FOR UPDATE" not in locks[0].replace("FOR NO KEY UPDATE", "")
    )
    assert re.search(r'"day_number" IN \(2, 4\)', locks[0]) and "ORDER BY" in locks[0]
    assert [d.label for d in FestivalDay.objects.order_by("day_number")] == ["A", "B2", "C", "D2"]


@pytest.mark.srs("FR-CFG-14", scope="infrastructure")
def test_a_shrink_locks_the_removed_rows_for_update_in_ascending_order_after_the_label_locks(admin):
    _apply(admin, {**FOUR, "day_labels": ["A", "B", "C", "D"]})
    statements = _apply(admin, {"festival_end_date": "2027-02-19", "day_labels": ["A2", "B"]})
    locks = _locks(statements)
    assert len(locks) == 2  # one statement per mode, ascending day numbers: kept rows first
    assert "FOR NO KEY UPDATE" in locks[0] and re.search(r'"day_number" (IN \(1\)|= 1)', locks[0])
    assert "FOR UPDATE" in locks[1] and "FOR NO KEY UPDATE" not in locks[1]
    assert re.search(r'"day_number" IN \(3, 4\)', locks[1])
    assert list(FestivalDay.objects.order_by("day_number").values_list("day_number", "label")) == [
        (1, "A2"),
        (2, "B"),
    ]


def test_the_reference_check_runs_after_the_locks_and_only_for_removed_days(admin, monkeypatch):
    """S-3 step 3: a new statement after the locks, so it sees what a KEY SHARE holder committed.

    Mutation caught: calling the reference check before the delete-lock statement (or after the delete). The
    check records how many statements had run when it was called (4.1 review H L-6)."""
    _apply(admin, FOUR)
    log: list[str] = []
    queries = CaptureQueriesContext(connection)
    called_after: list[int] = []

    def check(day_numbers):
        log.append(f"check{list(day_numbers)}")
        called_after.append(len(queries.captured_queries))  # statements issued before the check ran
        return {}

    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [check])
    with queries:
        update_settings(
            {"festival_end_date": "2027-02-19"},
            expected_version=2,
            actor=admin,
            reason="Shrink",
            correlation_id=uuid.uuid4(),
        )
    assert log == ["check[3, 4]"]
    statements = [q["sql"] for q in queries]
    lock_at = next(i for i, s in enumerate(statements) if "festival_festivalday" in s and "FOR UPDATE" in s)
    delete_at = next(
        i for i, s in enumerate(statements) if s.startswith("DELETE") and "festival_festivalday" in s
    )
    assert lock_at < called_after[0] <= delete_at


def test_growing_inserts_only_the_new_rows_and_takes_no_lock(admin):
    _apply(admin, {**FOUR, "day_labels": ["A", "B", "C", "D"]})
    ids = {d.day_number: d.pk for d in FestivalDay.objects.all()}
    statements = _apply(admin, {"festival_end_date": "2027-02-22"})
    assert _locks(statements) == []
    assert {d.day_number: d.pk for d in FestivalDay.objects.all() if d.day_number <= 4} == ids  # same rows
    assert FestivalDay.objects.get(day_number=5).label is None


def test_a_refused_shrink_rolls_everything_back_including_the_settings_row(admin, monkeypatch):
    _apply(admin, FOUR)
    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [lambda ds: {4: ["Quiz"]}])
    from apps.festival.models import PlatformSettings, PlatformSettingsHistory
    from apps.festival.service import SettingsValidationError

    with pytest.raises(SettingsValidationError) as raised:
        update_settings(
            {"festival_end_date": "2027-02-19", "city": "Pune"},
            expected_version=2,
            actor=admin,
            reason="Shrink",
            correlation_id=uuid.uuid4(),
        )
    assert "festival_end_date" in raised.value.errors
    row = PlatformSettings.objects.get()
    assert (row.version, row.city, row.festival_end_date.isoformat()) == (2, None, "2027-02-21")
    assert PlatformSettingsHistory.objects.count() == 2 and FestivalDay.objects.count() == 4


def test_a_failure_part_way_through_leaves_nothing_written(admin, monkeypatch):
    """Atomicity: the history insert fails after the settings row and the day rows were changed."""
    from apps.festival import service
    from apps.festival.models import PlatformSettings, PlatformSettingsHistory

    _apply(admin, FOUR)

    def boom(*args, **kwargs):
        raise RuntimeError("history write failed")

    monkeypatch.setattr(service.PlatformSettingsHistory.objects, "create", boom)
    with pytest.raises(RuntimeError):
        update_settings(
            {"festival_end_date": "2027-02-19", "day_labels": ["X", "Y"]},
            expected_version=2,
            actor=admin,
            reason="Boom",
            correlation_id=uuid.uuid4(),
        )
    monkeypatch.undo()
    assert PlatformSettings.objects.get().version == 2
    assert PlatformSettingsHistory.objects.count() == 2
    assert FestivalDay.objects.count() == 4 and all(d.label is None for d in FestivalDay.objects.all())
