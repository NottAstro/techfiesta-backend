# ruff: noqa: S101, S608  (test assertions; fixed SQL text for a test-only table)
"""Festival configuration under concurrency, on real worker connections that commit (4.1 plan 10.1
"Concurrency"; S-3 revised, S-6, SD-38, SD-87; R1 C 4.1-3). Run as its own session: `pytest tests_committed`.

1. Two settings PATCHes at the same version: one wins, the other is refused as stale.
2. Two campus creates with the same name ignoring case: one wins, the other gets `errors.name`.
3. A day shrink against a test-only reference writer (a stand-in for 4.3's slot writer), in both orders:
   - the writer commits first: the shrink's reference check, a new statement after its locks, sees the
     slot and refuses, so nothing is orphaned;
   - the shrink commits first: the writer's `FOR KEY SHARE` returns no row and it reports the missing day.
4. A label edit against a writer holding `FOR KEY SHARE` on the same day: neither waits.
5. `read_snapshot()` gives one committed state across several reads (4.1 review H L-2, TD-36).
6. `GET /api/fest` and `GET /api/admin/config` build their body in that one snapshot (4.1 re-review S-1).

Committed rows are restored afterwards (settings row, history, day rows, lists): this throwaway database
is shared by the other tests of the session. Audit rows are append-only and stay.
"""

from __future__ import annotations

import sys
import uuid

import pytest
from django.db import connection, transaction
from psycopg import sql
from psycopg.types.json import Jsonb

from apps.accounts.models import Account
from apps.festival import catalogue, days
from apps.festival.models import Campus, PlatformSettings, PlatformSettingsHistory
from apps.festival.service import SettingsValidationError, StaleSettingsVersion, update_settings
from tests_committed.race import active_admin, committed, pause_race

pytestmark = pytest.mark.django_db

SLOTS = "tf_race_slot"
FOUR = {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-21"}


@pytest.fixture
def restore(observer):
    """Snapshot the settings row and history; put them back (lists and days emptied) afterwards."""
    cursor = observer.execute("SELECT * FROM festival_platformsettings WHERE id = 1")
    columns = [c.name for c in cursor.description]
    row = cursor.fetchone()
    history_max = observer.execute("SELECT max(version) FROM festival_platformsettingshistory").fetchone()[0]
    yield
    # Fail fast instead of hanging: the DROP needs an exclusive lock on festival_festivalday (the slot table
    # references it), which waits for the test transaction if the test body read that table through the
    # test connection; read festival_festivalday only through `observer` in these tests.
    observer.execute("SET lock_timeout = '15s'")
    observer.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(SLOTS)))
    values = [Jsonb(v) if isinstance(v, dict | list) else v for v in row]
    assignments = sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in columns)
    observer.execute(
        sql.SQL("UPDATE festival_platformsettings SET {} WHERE id = 1").format(assignments), values
    )
    observer.execute("DELETE FROM festival_platformsettingshistory WHERE version > %s", [history_max])
    observer.execute("DELETE FROM festival_festivalday")
    observer.execute("DELETE FROM festival_campus WHERE name LIKE 'Race %'")


def _update(admin_pk: int, changes: dict, version: int):
    """A callable running `update_settings`; a refusal is returned, not raised, for the race helper."""

    def run():
        try:
            return (
                "ok",
                update_settings(
                    changes,
                    expected_version=version,
                    actor=Account.objects.get(pk=admin_pk),
                    reason="Race",
                    correlation_id=uuid.uuid4(),
                ).version,
            )
        except StaleSettingsVersion as stale:
            return ("stale", stale.current)
        except SettingsValidationError as invalid:
            return ("invalid", invalid.errors)

    return run


def _baseline(admin_pk: int, observer) -> int:
    """Four labelled days committed through the service, and a test-only slot table over day numbers."""
    # Deliberate change (4.4b review M-1): the settings may be past version 1 (the coin-correction races
    # change the threshold through `update_settings`), so the baseline starts from the stored version.
    current = observer.execute("SELECT version FROM festival_platformsettings WHERE id = 1").fetchone()[0]
    version = committed(_update(admin_pk, {**FOUR, "day_labels": ["A", "B", "C", "D"]}, current))[1]
    observer.execute(
        sql.SQL(
            "CREATE TABLE {} (id integer PRIMARY KEY,"
            " day integer NOT NULL REFERENCES festival_festivalday (day_number))"
        ).format(sql.Identifier(SLOTS))
    )
    return version


def _slot_check(day_numbers):
    """The test-only reference check (what 4.3 registers): a new statement reading the committed slots."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT day FROM {SLOTS} WHERE day = ANY(%s)", [list(day_numbers)])
        return {day: ["Race Quiz"] for (day,) in cursor.fetchall()}


def pause_point() -> None:
    """Where a slot writer pauses while holding its KEY SHARE lock; `pause_race` wraps this function."""


def _slot_writer(day: int, slot_id: int):
    """A test-only 4.3 slot writer: take the day row `FOR KEY SHARE`, compare with what was asked, insert."""

    def run():
        with transaction.atomic():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT day_number FROM festival_festivalday WHERE day_number = ANY(%s)"
                    " ORDER BY day_number FOR KEY SHARE",
                    [[day]],
                )
                found = [d for (d,) in cursor.fetchall()]
                if found != [day]:  # a shrink committed while we waited: a clean error, never a FK error
                    return ("missing", day)
                cursor.execute(f"INSERT INTO {SLOTS} (id, day) VALUES (%s, %s)", [slot_id, day])
            pause_point()
        return ("written", day)

    return run


def _label(observer, day: int) -> str | None:
    """A committed day label, read through `observer` (never the test connection; see `restore`)."""
    return observer.execute("SELECT label FROM festival_festivalday WHERE day_number = %s", [day]).fetchone()[
        0
    ]


def _slots(observer) -> list[int]:
    return [d for (d,) in observer.execute(f"SELECT day FROM {SLOTS} ORDER BY id").fetchall()]


def _days(observer) -> list[int]:
    return [
        d for (d,) in observer.execute("SELECT day_number FROM festival_festivalday ORDER BY 1").fetchall()
    ]


# --- 1 and 2: SD-38, SD-87 ----------------------------------------------------------------------------------


def test_two_patches_at_the_same_version_one_wins_and_the_other_is_stale(monkeypatch, observer, restore):
    admin = active_admin()
    version = PlatformSettings.objects.get().version
    results = pause_race(
        monkeypatch,
        observer,
        _update(admin, {"city": "Pune"}, version),
        _update(admin, {"city": "Goa"}, version),
        owner=days,
        name="reconcile_days",  # `first` holds the settings row, uncommitted
    )
    assert results["first"] == ("ok", ("ok", version + 1))
    assert results["second"] == ("ok", ("stale", version + 1))  # it waited, then saw the version moved
    row = PlatformSettings.objects.get()
    assert (row.version, row.city) == (version + 1, "Pune")
    assert PlatformSettingsHistory.objects.filter(version=version + 1).count() == 1  # one history row
    assert PlatformSettingsHistory.objects.filter(version=version + 2).count() == 0


def _create(admin_pk: int, name: str):
    def run():
        try:
            entry = catalogue.create_entry(
                Campus,
                name=name,
                reason="Race",
                actor=Account.objects.get(pk=admin_pk),
                correlation_id=uuid.uuid4(),
            )
            return ("created", entry.pk)
        except catalogue.CatalogueValidationError as invalid:
            return ("invalid", invalid.errors)

    return run


def test_two_campus_creates_with_the_same_name_ignoring_case_one_wins_and_one_gets_errors_name(
    monkeypatch, observer, restore
):
    admin = active_admin()
    results = pause_race(
        monkeypatch,
        observer,
        _create(admin, "Race Campus"),
        _create(admin, "RACE campus"),
        owner=catalogue,
        name="_save_unique",  # `first` has inserted its row, uncommitted; the pre-check cannot see it
    )
    assert results["first"][1][0] == "created"
    assert results["second"] == (
        "ok",
        ("invalid", {"name": catalogue.NAME_TAKEN}),
    )  # mapped by constraint name
    assert Campus.objects.filter(name__iexact="race campus").count() == 1


# --- 3: a day shrink against a reference writer -------------------------------------------------------------


def test_shrink_against_a_writer_that_commits_first_is_refused_and_orphans_nothing(
    monkeypatch, observer, restore
):
    """Mutation: run the reference check before the day rows are locked (it would not see the slot)."""
    admin = active_admin()
    version = _baseline(admin, observer)
    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [_slot_check])
    results = pause_race(
        monkeypatch,
        observer,
        _slot_writer(4, 1),  # holds FOR KEY SHARE on day 4 with its slot inserted, uncommitted
        _update(admin, {"festival_end_date": "2027-02-19"}, version),
        owner=sys.modules[__name__],
        name="pause_point",
    )
    assert results["first"] == ("ok", ("written", 4))
    outcome, errors = results["second"][1]
    assert (
        outcome == "invalid"
        and "Race Quiz" in errors["festival_end_date"]
        and "Day 4" in errors["festival_end_date"]
    )
    assert _days(observer) == [1, 2, 3, 4] and _slots(observer) == [4]  # nothing orphaned
    assert PlatformSettings.objects.get().version == version  # the shrink wrote nothing


def test_shrink_that_commits_first_makes_the_writer_report_the_missing_day(monkeypatch, observer, restore):
    """The writer's FOR KEY SHARE returns no row and it reports the day, never a foreign-key error."""
    admin = active_admin()
    version = _baseline(admin, observer)
    monkeypatch.setattr(days, "_REFERENCE_CHECKS", [_slot_check])
    results = pause_race(
        monkeypatch,
        observer,
        _update(admin, {"festival_end_date": "2027-02-19"}, version),  # holds FOR UPDATE on days 3 and 4
        _slot_writer(4, 1),
        owner=days,
        name="reconcile_days",
    )
    assert results["first"] == ("ok", ("ok", version + 1))
    assert results["second"] == ("ok", ("missing", 4))
    assert _days(observer) == [1, 2] and _slots(observer) == []


# --- 4: a label edit never waits for a slot writer, nor the writer for the edit -----------------------------


def test_a_label_edit_does_not_wait_for_a_writer_holding_key_share_on_the_same_day(
    monkeypatch, observer, restore
):
    """Mutation: lock the day rows `FOR UPDATE` for a label edit (the first draft of S-3)."""
    admin = active_admin()
    version = _baseline(admin, observer)
    results = pause_race(
        monkeypatch,
        observer,
        _slot_writer(4, 1),  # paused holding FOR KEY SHARE on day 4
        _update(admin, {"day_labels": ["A", "B", "C", "D2"]}, version),  # relabels day 4
        owner=sys.modules[__name__],
        name="pause_point",
        second_blocks=False,  # must finish on its own while the writer is still paused
    )
    assert results["second"] == ("ok", ("ok", version + 1))
    assert results["first"] == ("ok", ("written", 4))
    assert _label(observer, 4) == "D2" and _slots(observer) == [4]


def test_a_writer_does_not_wait_for_a_label_edit_in_progress(monkeypatch, observer, restore):
    admin = active_admin()
    version = _baseline(admin, observer)
    results = pause_race(
        monkeypatch,
        observer,
        _update(admin, {"day_labels": ["A", "B", "C", "D2"]}, version),  # paused holding NO KEY UPDATE
        _slot_writer(4, 1),
        owner=days,
        name="reconcile_days",
        second_blocks=False,
    )
    assert results["second"] == ("ok", ("written", 4))
    assert results["first"] == ("ok", ("ok", version + 1))
    assert _label(observer, 4) == "D2"


def test_a_multi_statement_read_sees_one_committed_state(observer, restore):
    """5. The helper `read_snapshot()` (4.1 review H L-2) runs its reads in one REPEATABLE READ, READ ONLY
    snapshot: a label change that another connection commits between two reads is not seen by the second one.
    That the views use the helper is test 6.

    Mutation caught: dropping the snapshot. Under READ COMMITTED the second read shows "Changed" for day 1, a
    state that mixes two commits."""
    from apps.core.db.snapshot import read_snapshot

    admin = active_admin()
    _baseline(admin, observer)

    def read():
        with read_snapshot():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT current_setting('transaction_isolation'),"
                    " current_setting('transaction_read_only')"
                )
                mode = cursor.fetchone()
            # The snapshot was taken by the first statement above; the change below commits after it.
            end = PlatformSettings.objects.get(pk=1).festival_end_date
            observer.execute("UPDATE festival_festivalday SET label = 'Changed' WHERE day_number = 1")
            labels = days.stored_labels()
        return mode, end.isoformat(), labels

    mode, end, labels = committed(read)
    assert mode == ("repeatable read", "on")
    assert end == "2027-02-21"
    assert labels == ["A", "B", "C", "D"]
    stored = observer.execute("SELECT label FROM festival_festivalday WHERE day_number = 1").fetchone()
    assert stored == ("Changed",)  # the change did commit: the snapshot, not a lock, kept it out


@pytest.mark.urls("tests.security.probe_urls")  # the real routes plus the test-only sign-in probe
@pytest.mark.parametrize("path", ["/api/fest", "/api/admin/config"])
def test_the_endpoints_build_their_body_from_one_snapshot(monkeypatch, observer, restore, path):
    """6. The views use `read_snapshot()`, not only the helper (4.1 re-review S-1). The real endpoint is
    called on a worker connection, outside any test transaction; between its settings read and its day-label
    read, another connection commits a label change. The body must show the state before that commit.

    Mutation caught: removing `with read_snapshot():` from `FestView.get` or `AdminConfigView.get` (the
    label read would then see "Changed" for day 1)."""
    from django.test import Client

    admin = active_admin()
    _baseline(admin, observer)
    real = days.stored_labels

    def stored_labels_after_a_concurrent_commit():
        observer.execute("UPDATE festival_festivalday SET label = 'Changed' WHERE day_number = 1")
        return real()

    monkeypatch.setattr(days, "stored_labels", stored_labels_after_a_concurrent_commit)

    def call():
        client = Client()
        if path != "/api/fest":
            assert client.post("/probe/sign-in", {"account": admin}).status_code == 200  # as the main suite
        response = client.get(path)
        return response.status_code, response.json()

    try:
        status, body = committed(call)
    finally:
        observer.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [admin])
    assert status == 200, body
    entries = body["fest"]["days"] if path == "/api/fest" else body["days"]
    assert [entry["label"] for entry in entries] == ["A", "B", "C", "D"]
    assert _label(observer, 1) == "Changed"  # the change did commit, between the two reads
