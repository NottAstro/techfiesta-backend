# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The event catalogue under concurrency, on real worker connections that commit (4.3 plan §10.4; E-24, E-31,
E-32, E-33, C 4.3-3, C 4.3-4, H M-3, H M-6). Run as its own session: `pytest tests_committed`.

Done here (12 of the 16 plan §10.4 hazards, 26 tests):
 1. lost update on an event            2. double transition              3. duplicate slug (3 variants)
 4. capacity below occupancy (2 orders)  5. day removed under a slot (2 orders)  6. duplicate assignment
 7. prerequisite cycle                 8. blocker against finalisation (2 orders)
 9. live event under an archived exhibit: create, restore and move, each in both orders (6)
10. opening with an archived prerequisite (2 orders)
11. Coordinator write against demotion and suspension (4)    12. blocker creator against the counter

Left for CP-6 (they involve grants): a scoped grant against an unassignment; the 10.3 pair (a scoped grant to
X against X's schedule edit on E); a scoped grant against a slug change; the duplicate live grant (exclusion
constraint). They are in tests_committed/test_grant_scope_races.py.

13. the event detail built from one snapshot (4.3 review H M-1).

Not raced: -> PUBLISHED against an exhibit archive. An exhibit that still has an event, even a draft one,
cannot be archived, so no commit order lets both succeed; the exhibit's FOR SHARE lock on publication is
exercised by the lock-order test in tests/events/test_lifecycle.py.

Every test pauses worker `first` while it holds a lock, checks that `second` is blocked by it, releases, and
checks one serial outcome. Committed rows are removed afterwards (the events tables, the settings row and its
history, the day rows and the categories made here); audit rows are append-only and stay.
"""

from __future__ import annotations

import sys
import uuid

import pytest
from django.db import IntegrityError, transaction
from psycopg import sql
from psycopg.types.json import Jsonb

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role, SecurityState
from apps.accounts.services import staff_accounts
from apps.events import blockers, lifecycle, locks, schedule, service, slugs, staff
from apps.events.blockers import Blocker
from apps.events.models import (
    EventPrerequisite,
    EventStaffAssignment,
    ParentExhibit,
    RegisterableEvent,
    ScheduleSlot,
)
from apps.festival import days
from apps.festival.models import EventCategory, PlatformSettings
from apps.festival.service import SettingsValidationError, update_settings
from tests_committed.race import active_admin, committed, new_staff, pause_race

pytestmark = pytest.mark.django_db

DELETE_ORDER = (
    "events_scheduleslot",
    "events_eventoption",
    "events_eventeligiblecampus",
    "events_eventprerequisite",
    "events_eventstaffassignment",
    "events_eventslugalias",
    "events_eventconfigversion",
    "events_eventgate",
    "events_registerableevent",
    "events_parentexhibit",
)
SLOT = {"day": 4, "start": "10:00", "end": "11:00", "venue": "Race Hall", "note": None}
FOUR = {"festival_start_date": "2027-02-18", "festival_end_date": "2027-02-21"}


@pytest.fixture(autouse=True)
def cleanup(observer):
    """Snapshot the settings row; afterwards delete this test's committed rows and restore the settings."""
    cursor = observer.execute("SELECT * FROM festival_platformsettings WHERE id = 1")
    columns = [c.name for c in cursor.description]
    row = cursor.fetchone()
    history_max = observer.execute("SELECT max(version) FROM festival_platformsettingshistory").fetchone()[0]
    yield
    # Fail fast instead of hanging if a worker left a lock behind (as test_config_festival_races does).
    observer.execute("SET lock_timeout = '15s'")
    with observer.transaction():
        observer.execute("SET CONSTRAINTS ALL DEFERRED")
        for table in DELETE_ORDER:
            observer.execute(f"DELETE FROM {table}")
        values = [Jsonb(v) if isinstance(v, dict | list) else v for v in row]
        assignments = sql.SQL(", ").join(sql.SQL("{} = %s").format(sql.Identifier(c)) for c in columns)
        observer.execute(
            sql.SQL("UPDATE festival_platformsettings SET {} WHERE id = 1").format(assignments), values
        )
        observer.execute("DELETE FROM festival_platformsettingshistory WHERE version > %s", [history_max])
        observer.execute("DELETE FROM festival_festivalday")
        observer.execute("DELETE FROM festival_eventcategory WHERE name LIKE 'Race %'")


@pytest.fixture(autouse=True)
def clean_registry():
    saved = {k: list(v) for k, v in blockers._PROVIDERS.items()}
    yield
    blockers._PROVIDERS.clear()
    blockers._PROVIDERS.update(saved)


# --- Setup helpers (each runs on its own committed connection) ------------------------------------


def _actor(pk: int) -> Account:
    return Account.objects.get(pk=pk)


def category() -> int:
    return committed(lambda: EventCategory.objects.create(name=f"Race {uuid.uuid4().hex[:8]}").pk)


def new_event(admin: int, **fields) -> int:
    def make():
        data = {"title": f"Race {uuid.uuid4().hex[:6]}", "slug": f"race-{uuid.uuid4().hex[:10]}", **fields}
        return service.create_event(data, actor=_actor(admin), correlation_id=uuid.uuid4()).pk

    return committed(make)


def ready_event(admin: int, *states: str, **fields) -> int:
    """An event with a category and a future window, moved through `states` in order."""
    from datetime import timedelta

    from django.utils import timezone

    now = timezone.now()
    pk = new_event(
        admin,
        category_id=category(),
        registration_opens_at=(now + timedelta(days=1)).isoformat(),
        registration_closes_at=(now + timedelta(days=10)).isoformat(),
        **fields,
    )
    for target in states:
        committed(lambda target=target: _move(admin, pk, target))
    return pk


def _move(admin: int, pk: int, to: str):
    current = RegisterableEvent.objects.get(pk=pk).state
    return lifecycle.transition(
        pk, to, expected_state=current, actor=_actor(admin), reason="Race setup", correlation_id=uuid.uuid4()
    )


def version_of(pk: int) -> int:
    return RegisterableEvent.objects.get(pk=pk).version


def festival_days(admin: int) -> None:
    def make():
        current = PlatformSettings.objects.get(pk=1).version
        update_settings(
            FOUR, expected_version=current, actor=_actor(admin), reason="Race", correlation_id=uuid.uuid4()
        )

    committed(make)


def pause_point() -> None:
    """Where a test-only writer pauses while it holds its locks; `pause_race` wraps this function."""


def _here():
    return sys.modules[__name__]


def _versioned_update(admin: int, pk: int, version: int, data: dict, **kw):
    """`update_event` at an explicit version (both racers read it before either writes)."""
    return lambda: (
        service.update_event(
            pk, data, version=version, actor=_actor(admin), correlation_id=uuid.uuid4(), **kw
        ).pk
    )


def _transition(admin: int, pk: int, to: str, expected: str):
    return lambda: (
        lifecycle.transition(
            pk, to, expected_state=expected, actor=_actor(admin), reason="Race", correlation_id=uuid.uuid4()
        ).state
    )


def _create(admin: int, **fields):
    def run():
        data = {"title": "Race create", "slug": f"race-{uuid.uuid4().hex[:10]}", **fields}
        return service.create_event(data, actor=_actor(admin), correlation_id=uuid.uuid4()).pk

    return run


# --- 1. Lost update -------------------------------------------------------------------------------


def test_two_patches_at_the_same_version_one_wins_and_the_other_is_stale(monkeypatch, observer):
    """Mutation caught: check `version` before taking the event lock (both would pass it)."""
    admin = active_admin()
    pk = new_event(admin)
    results = pause_race(
        monkeypatch,
        observer,
        _versioned_update(admin, pk, 1, {"title": "Winner"}),
        _versioned_update(admin, pk, 1, {"title": "Loser"}),
        owner=locks,
        name="lock_event",
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert results["second_errors"] == {"version": "The current version is 2."}
    stored = RegisterableEvent.objects.get(pk=pk)
    assert (stored.title, stored.version) == ("Winner", 2)


# --- 2. Double transition -------------------------------------------------------------------------


def test_close_against_unpublish_exactly_one_transition_wins(monkeypatch, observer):
    """`expected_state` is judged under the event lock. Mutation caught: judge it before the lock."""
    admin = active_admin()
    pk = ready_event(admin, "PUBLISHED", "REGISTRATION_OPEN")
    results = pause_race(
        monkeypatch,
        observer,
        _transition(admin, pk, "REGISTRATION_CLOSED", "REGISTRATION_OPEN"),
        _transition(admin, pk, "PUBLISHED", "REGISTRATION_OPEN"),
        owner=locks,
        name="lock_event",
    )
    assert results["first"] == ("ok", "REGISTRATION_CLOSED")
    assert results["second"] == ("refused", 409, "VALIDATION_FAILED")
    assert results["second_errors"] == {"expected_state": "The event is now REGISTRATION_CLOSED."}
    assert RegisterableEvent.objects.get(pk=pk).state == "REGISTRATION_CLOSED"


# --- 3. Duplicate slug ----------------------------------------------------------------------------


def _slug_taken(results):
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"slug": slugs.SLUG_TAKEN}


def test_two_creates_with_the_same_slug_one_wins_under_the_slug_claim_lock(monkeypatch, observer):
    admin = active_admin()
    results = pause_race(
        monkeypatch,
        observer,
        _create(admin, slug="race-same-slug"),
        _create(admin, slug="race-same-slug"),
        owner=locks,
        name="after_advisory",  # `first` holds events.slug_claim; `second` waits on that advisory lock
    )
    _slug_taken(results)
    assert RegisterableEvent.objects.filter(slug="race-same-slug").count() == 1


def test_a_slug_change_racing_a_create_for_the_same_slug_leaves_one_owner(monkeypatch, observer):
    admin = active_admin()
    pk = new_event(admin, slug="race-old-draft")
    results = pause_race(
        monkeypatch,
        observer,
        _versioned_update(admin, pk, 1, {"slug": "race-contested"}),
        _create(admin, slug="race-contested"),
        owner=locks,
        name="after_advisory",
    )
    _slug_taken(results)
    assert list(RegisterableEvent.objects.filter(slug="race-contested").values_list("pk", flat=True)) == [pk]


def test_a_reclaimed_alias_and_a_create_for_it_leave_exactly_one_owner(monkeypatch, observer):
    """An event takes back its own retired slug while another event is created with it."""
    admin = active_admin()
    pk = ready_event(admin, "PUBLISHED", slug="race-first-name")
    committed(
        lambda: service.update_event(
            pk,
            {"slug": "race-second-name"},
            version=version_of(pk),
            confirm_slug_change=True,
            reason="Rename",
            actor=_actor(admin),
            correlation_id=uuid.uuid4(),
        )
    )
    results = pause_race(
        monkeypatch,
        observer,
        _versioned_update(
            admin, pk, version_of(pk), {"slug": "race-first-name"}, confirm_slug_change=True, reason="Reclaim"
        ),
        _create(admin, slug="race-first-name"),
        owner=locks,
        name="after_advisory",
    )
    _slug_taken(results)
    assert RegisterableEvent.objects.get(pk=pk).slug == "race-first-name"
    assert RegisterableEvent.objects.filter(slug="race-first-name").count() == 1


# --- 4. Capacity below occupancy ------------------------------------------------------------------


def _counter_writer(pk: int, taken: int):
    """A stand-in for 4.6a: increment the counter under the event lock (G8), the way a reservation will."""

    def run():
        try:
            with transaction.atomic():
                locks.lock_event(pk)
                RegisterableEvent.objects.filter(pk=pk).update(places_taken=taken)
                pause_point()
            return ("written", taken)
        except IntegrityError as exc:
            return ("check", constraint_name(exc))

    return run


def test_lowering_the_limit_against_a_counter_increment_keeps_the_invariant(monkeypatch, observer):
    admin = active_admin()
    pk = new_event(admin, capacity_limit=30)
    results = pause_race(
        monkeypatch,
        observer,
        _counter_writer(pk, 28),
        _versioned_update(admin, pk, 1, {"capacity_limit": 20}),
        owner=_here(),
        name="pause_point",
    )
    assert results["first"] == ("ok", ("written", 28))
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert list(results["second_errors"]) == ["capacity_limit"]
    stored = RegisterableEvent.objects.get(pk=pk)
    assert (stored.capacity_limit, stored.places_taken) == (30, 28)


def test_a_counter_increment_after_the_limit_was_lowered_hits_the_check(monkeypatch, observer):
    admin = active_admin()
    pk = new_event(admin, capacity_limit=30)
    results = pause_race(
        monkeypatch,
        observer,
        _versioned_update(admin, pk, 1, {"capacity_limit": 20}),
        _counter_writer(pk, 25),
        owner=locks,
        name="lock_event",
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("ok", ("check", "events_event_capacity_respected"))
    stored = RegisterableEvent.objects.get(pk=pk)
    assert (stored.capacity_limit, stored.places_taken) == (20, 0)


# --- 5. A day removed under a slot ----------------------------------------------------------------


def _shrink(admin: int):
    def run():
        try:
            current = PlatformSettings.objects.get(pk=1).version
            update_settings(
                {"festival_end_date": "2027-02-19"},
                expected_version=current,
                actor=_actor(admin),
                reason="Race",
                correlation_id=uuid.uuid4(),
            )
            return ("shrunk",)
        except SettingsValidationError as invalid:
            return ("invalid", invalid.errors)

    return run


def _put_slot(admin: int, pk: int):
    return lambda: (
        schedule.replace_schedule(
            pk, [SLOT], version=version_of(pk), actor=_actor(admin), correlation_id=uuid.uuid4()
        ).pk
    )


def _stored_days(observer) -> list[int]:
    return [
        d for (d,) in observer.execute("SELECT day_number FROM festival_festivalday ORDER BY 1").fetchall()
    ]


def test_a_slot_writer_committing_first_makes_the_festival_shrink_refuse_and_orphans_nothing(
    monkeypatch, observer
):
    """4.1 S-3 with the real writer. Mutation caught: forget the day `FOR KEY SHARE`."""
    admin = active_admin()
    festival_days(admin)
    pk = new_event(admin, title="Race Quiz")
    results = pause_race(
        monkeypatch,
        observer,
        _put_slot(admin, pk),
        _shrink(admin),
        owner=locks,
        name="lock_days_key_share",  # `first` holds KEY SHARE on day 4
    )
    assert results["first"][0] == "ok"
    outcome, errors = results["second"][1]
    assert (
        outcome == "invalid"
        and "Race Quiz" in errors["festival_end_date"]
        and "Day 4" in errors["festival_end_date"]
    )
    assert _stored_days(observer) == [1, 2, 3, 4]
    assert ScheduleSlot.objects.filter(event_id=pk).count() == 1


def test_a_festival_shrink_committing_first_makes_the_slot_writer_report_the_missing_day(
    monkeypatch, observer
):
    admin = active_admin()
    festival_days(admin)
    pk = new_event(admin)
    results = pause_race(
        monkeypatch,
        observer,
        _shrink(admin),
        _put_slot(admin, pk),
        owner=days,
        name="reconcile_days",  # `first` holds FOR UPDATE on days 3 and 4, uncommitted
    )
    assert results["first"] == ("ok", ("shrunk",))
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"slots[0].day": "Day 4 no longer exists. Reload the festival days."}
    assert _stored_days(observer) == [1, 2]
    assert not ScheduleSlot.objects.filter(event_id=pk).exists()


# --- 6. Duplicate assignment ----------------------------------------------------------------------


def test_two_admins_assigning_the_same_account_one_wins_and_the_other_is_a_field_error(monkeypatch, observer):
    first_admin, second_admin = active_admin(), active_admin()
    pk = new_event(first_admin)
    volunteer = new_staff(Role.VOLUNTEER, security_state=SecurityState.NONE)

    def assign(admin: int):
        return lambda: staff.assign(pk, volunteer, actor=_actor(admin), correlation_id=uuid.uuid4()).pk

    results = pause_race(
        monkeypatch, observer, assign(first_admin), assign(second_admin), owner=locks, name="lock_event"
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"account_id": "This account is already assigned to the event."}
    assert EventStaffAssignment.objects.filter(event_id=pk, removed_at__isnull=True).count() == 1


# --- 7. Prerequisite cycle ------------------------------------------------------------------------


def test_two_events_requiring_each_other_concurrently_at_most_one_edge_commits(monkeypatch, observer):
    """G0 `events.prereq_graph`. Mutation caught: check the cycle without the advisory lock (both commit)."""
    admin = active_admin()
    a, b = new_event(admin), new_event(admin)
    results = pause_race(
        monkeypatch,
        observer,
        _versioned_update(admin, a, 1, {"eligibility": {"prior_event_ids": [b]}}),
        _versioned_update(admin, b, 1, {"eligibility": {"prior_event_ids": [a]}}),
        owner=locks,
        name="after_advisory",
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert list(results["second_errors"]) == ["eligibility.prior_event_ids"]
    assert EventPrerequisite.objects.count() == 1


# --- 8. Blocker against finalisation (E-31, H M-6) ------------------------------------------------

CREATED: set[int] = set()  # events that now have a blocker (a stand-in for a flag, hold or unconfirmed team)


def _provider(event):
    return [Blocker("race.blocker", 1, "A blocker exists.", (), None)] if event.pk in CREATED else []


def _blocker_creator(pk: int):
    """What a provider slice does: take the gate `FOR SHARE`, re-read the state, then create the blocker."""

    def run():
        with transaction.atomic():
            state = blockers.lock_gate_for_creation(pk)
            if state != "DRAFT":
                return ("refused", state)
            pause_point()
            CREATED.add(pk)
        return ("created",)

    return run


@pytest.fixture
def blocker_registered():
    CREATED.clear()
    blockers.register("PUBLISHED", _provider)
    yield
    CREATED.clear()


def test_a_blocker_created_first_is_seen_by_the_waiting_transition(monkeypatch, observer, blocker_registered):
    admin = active_admin()
    pk = ready_event(admin)
    results = pause_race(
        monkeypatch,
        observer,
        _blocker_creator(pk),
        _transition(admin, pk, "PUBLISHED", "DRAFT"),
        owner=_here(),
        name="pause_point",  # the creator holds the gate FOR SHARE
    )
    assert results["first"] == ("ok", ("created",))
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"blockers": "A blocker exists."}
    assert RegisterableEvent.objects.get(pk=pk).state == "DRAFT"


def test_a_transition_committed_first_makes_the_waiting_blocker_creator_refuse(
    monkeypatch, observer, blocker_registered
):
    admin = active_admin()
    pk = ready_event(admin)
    results = pause_race(
        monkeypatch,
        observer,
        _transition(admin, pk, "PUBLISHED", "DRAFT"),
        _blocker_creator(pk),
        owner=locks,
        name="lock_gate",  # the transition holds the gate FOR NO KEY UPDATE
    )
    assert results["first"] == ("ok", "PUBLISHED")
    assert results["second"] == ("ok", ("refused", "PUBLISHED"))  # the state re-read after the gate lock
    assert pk not in CREATED


# --- 9. A live event under an archived exhibit (C 4.3-3, E-33) ------------------------------------


def new_exhibit(admin: int) -> int:
    def make():
        slug = f"race-exhibit-{uuid.uuid4().hex[:8]}"
        return service.create_exhibit(
            {"title": "Race exhibit", "slug": slug}, actor=_actor(admin), correlation_id=uuid.uuid4()
        ).pk

    return committed(make)


def _archive_exhibit(admin: int, pk: int):
    return lambda: (
        service.archive_exhibit(
            pk, version=1, reason="Race", actor=_actor(admin), correlation_id=uuid.uuid4()
        ).pk
    )


def _event_write(kind: str, admin: int, exhibit: int, event: int | None):
    if kind == "create":
        return _create(admin, exhibit_id=exhibit)
    if kind == "restore":
        return lambda: (
            service.restore_event(
                event,
                version=version_of(event),
                reason="Race",
                actor=_actor(admin),
                correlation_id=uuid.uuid4(),
            ).pk
        )
    return _versioned_update(admin, event, 1, {"exhibit_id": exhibit})  # move


def _event_for(kind: str, admin: int, exhibit: int) -> int | None:
    if kind == "create":
        return None
    pk = new_event(admin, exhibit_id=exhibit if kind == "restore" else None)
    if kind == "restore":
        committed(
            lambda: service.archive_event(
                pk, version=1, reason="Race", actor=_actor(admin), correlation_id=uuid.uuid4()
            )
        )
    return pk


def _invariant(exhibit: int) -> tuple[bool, int]:
    archived = ParentExhibit.objects.get(pk=exhibit).archived_at is not None
    live = RegisterableEvent.objects.filter(parent_exhibit_id=exhibit, archived_at__isnull=True).count()
    return archived, live


@pytest.mark.parametrize("kind", ["create", "restore", "move"])
def test_an_exhibit_archive_committing_first_refuses_the_event_write(monkeypatch, observer, kind):
    admin = active_admin()
    exhibit = new_exhibit(admin)
    event = _event_for(kind, admin, exhibit)
    results = pause_race(
        monkeypatch,
        observer,
        _archive_exhibit(admin, exhibit),
        _event_write(kind, admin, exhibit, event),
        owner=locks,
        name="lock_exhibit",  # `first` holds the exhibit FOR NO KEY UPDATE
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert list(results["second_errors"]) == ["exhibit_id"]
    assert _invariant(exhibit) == (True, 0)


@pytest.mark.parametrize("kind", ["create", "restore", "move"])
def test_an_event_write_committing_first_refuses_the_exhibit_archive(monkeypatch, observer, kind):
    """Mutation caught: skip the exhibit `FOR SHARE` in the event writers (both would commit)."""
    admin = active_admin()
    exhibit = new_exhibit(admin)
    event = _event_for(kind, admin, exhibit)
    results = pause_race(
        monkeypatch,
        observer,
        _event_write(kind, admin, exhibit, event),
        _archive_exhibit(admin, exhibit),
        owner=locks,
        name="lock_exhibit",  # `first` holds the exhibit FOR SHARE
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert list(results["second_errors"]) == ["events"]
    assert _invariant(exhibit) == (False, 1)


# --- 10. Opening against an archived prerequisite (C 4.3-3, E-33) ---------------------------------


def _open_with_prerequisite(admin: int):
    # Deliberate change (4.6a1, ED-03): a prerequisite must be announced (PUBLISHED) before it opens.
    prerequisite = ready_event(admin)
    committed(lambda: _move(admin, prerequisite, "PUBLISHED"))
    event = ready_event(admin, eligibility={"prior_event_ids": [prerequisite]})
    committed(lambda: _move(admin, event, "PUBLISHED"))
    return event, prerequisite


def _archive_event(admin: int, pk: int):
    return lambda: (
        service.archive_event(
            pk, version=version_of(pk), reason="Race", actor=_actor(admin), correlation_id=uuid.uuid4()
        ).pk
    )


def test_a_prerequisite_archive_committing_first_refuses_the_opening(monkeypatch, observer):
    admin = active_admin()
    event, prerequisite = _open_with_prerequisite(admin)
    results = pause_race(
        monkeypatch,
        observer,
        _archive_event(admin, prerequisite),
        _transition(admin, event, "REGISTRATION_OPEN", "PUBLISHED"),
        owner=locks,
        name="lock_event",  # `first` holds the prerequisite FOR NO KEY UPDATE
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert list(results["second_errors"]) == ["eligibility.prior_event_ids"]
    assert RegisterableEvent.objects.get(pk=event).state == "PUBLISHED"


def test_an_opening_committing_first_makes_the_prerequisite_archive_wait_and_then_be_refused(
    monkeypatch, observer
):
    admin = active_admin()
    event, prerequisite = _open_with_prerequisite(admin)
    results = pause_race(
        monkeypatch,
        observer,
        _transition(admin, event, "REGISTRATION_OPEN", "PUBLISHED"),
        _archive_event(admin, prerequisite),
        owner=locks,
        name="lock_event_and_prerequisites",  # `first` holds the event and the prerequisite FOR SHARE
    )
    assert results["first"] == ("ok", "REGISTRATION_OPEN")
    # Deliberate change (4.6a1, ED-03 (ii)): archiving a prerequisite of an event that has opened is refused
    # once the opening committed (it used to stay allowed). Its other order (archive first) is the opening's
    # readiness refusal, in tests_committed/test_registration_races.py.
    assert results["second"][0] == "refused" and results["second"][2] == "VALIDATION_FAILED"
    assert RegisterableEvent.objects.get(pk=prerequisite).archived_at is None


# --- 11. A Coordinator's write against a demotion or suspension (E-32, H M-3) ---------------------


def _coordinator_setup():
    admin = active_admin()
    festival_days(admin)
    coordinator = new_staff(Role.EVENT_COORDINATOR, security_state=SecurityState.NONE)
    pk = new_event(admin)
    committed(lambda: staff.assign(pk, coordinator, actor=_actor(admin), correlation_id=uuid.uuid4()))
    return admin, coordinator, pk


def _edit_as(coordinator: int, pk: int):
    return lambda: (
        schedule.replace_schedule(
            pk, [SLOT], version=version_of(pk), actor=_actor(coordinator), correlation_id=uuid.uuid4()
        ).pk
    )


def _demote(admin: int, coordinator: int):
    return lambda: (
        staff_accounts.change_role(
            coordinator, role=Role.VOLUNTEER, reason="Race", actor=_actor(admin), source_address=None
        ).pk
    )


def _suspend(admin: int, coordinator: int):
    return lambda: (
        staff_accounts.suspend(coordinator, reason="Race", actor=_actor(admin), source_address=None).pk
    )


ACCOUNT_CHANGES = [pytest.param(_demote, id="demotion"), pytest.param(_suspend, id="suspension")]


@pytest.mark.parametrize("change", ACCOUNT_CHANGES)
def test_a_change_committed_first_refuses_the_queued_schedule_edit_and_writes_nothing(
    monkeypatch, observer, change
):
    """E-32: the Coordinator is locked `FOR SHARE` at G1, so the edit waits for the demotion or suspension
    (`FOR UPDATE`) and then judges the stored account. Mutation caught: judge the pre-lock instance."""
    admin, coordinator, pk = _coordinator_setup()
    results = pause_race(
        monkeypatch,
        observer,
        change(admin, coordinator),
        _edit_as(coordinator, pk),
        owner=staff_accounts,
        name="_locked_target",  # `first` holds the Admin-set lock and the Coordinator row FOR UPDATE
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert not ScheduleSlot.objects.filter(event_id=pk).exists()


@pytest.mark.parametrize("change", ACCOUNT_CHANGES)
def test_an_edit_committed_first_completes_and_then_the_change_proceeds_without_deadlock(
    monkeypatch, observer, change
):
    admin, coordinator, pk = _coordinator_setup()
    results = pause_race(
        monkeypatch,
        observer,
        _edit_as(coordinator, pk),
        change(admin, coordinator),
        owner=locks,
        name="lock_event",  # `first` holds the Coordinator row FOR SHARE (G1) and the event (G8)
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert ScheduleSlot.objects.filter(event_id=pk).count() == 1
    stored = Account.objects.get(pk=coordinator)
    assert stored.role == Role.VOLUNTEER or stored.state == "SUSPENDED"


# --- 12. A blocker creator does not delay the capacity counter (E-31, H M-6) ----------------------


def test_a_writer_holding_the_gate_does_not_delay_a_counter_update_on_the_event(monkeypatch, observer):
    """Mutation caught: lock the event row (instead of its gate row) in `lock_gate_for_creation`."""
    admin = active_admin()
    pk = new_event(admin, capacity_limit=10)

    def holder():
        with transaction.atomic():
            blockers.lock_gate_for_creation(pk)
            pause_point()
        return ("held",)

    def counter():
        with transaction.atomic():
            RegisterableEvent.objects.filter(pk=pk).update(places_taken=3)
        return ("counted",)

    results = pause_race(
        monkeypatch, observer, holder, counter, owner=_here(), name="pause_point", second_blocks=False
    )
    assert results["first"] == ("ok", ("held",))
    assert results["second"] == ("ok", ("counted",))  # it finished while the gate was still held
    assert RegisterableEvent.objects.get(pk=pk).places_taken == 3


@pytest.mark.urls("tests.security.probe_urls")  # the real routes plus the test-only sign-in probe
def test_the_event_detail_is_built_from_one_snapshot(monkeypatch, observer):
    """13. 4.3 review H M-1 (the 4.1 re-review S-1 class): `GET /api/admin/events/:id` builds its body in one
    REPEATABLE READ snapshot. The real endpoint runs on a worker connection, outside any test transaction;
    after the event row is read and before the slots are, another connection commits a venue change. The body
    must show the venue from before that commit.

    Mutation caught: removing `with read_snapshot():` from `_event_response` (the slots read would then see
    "Changed", next to a `version` that does not include it)."""
    from django.test import Client

    from apps.events import eligibility

    admin = active_admin()
    festival_days(admin)
    pk = new_event(admin)
    committed(_put_slot(admin, pk))
    real_load = eligibility.load

    def load_after_a_concurrent_commit(event):
        observer.execute("UPDATE events_scheduleslot SET venue = 'Changed' WHERE event_id = %s", [pk])
        return real_load(event)

    monkeypatch.setattr(eligibility, "load", load_after_a_concurrent_commit)

    def call():
        client = Client()
        assert client.post("/probe/sign-in", {"account": admin}).status_code == 200
        response = client.get(f"/api/admin/events/{pk}")
        return response.status_code, response.json()

    try:
        status, body = committed(call)
    finally:
        observer.execute("DELETE FROM accounts_accountsession WHERE account_id = %s", [admin])
    assert status == 200, body
    assert [slot["venue"] for slot in body["event"]["slots"]] == [SLOT["venue"]]
    stored = observer.execute("SELECT venue FROM events_scheduleslot WHERE event_id = %s", [pk]).fetchone()
    assert stored == ("Changed",)  # the change did commit, between the two reads
