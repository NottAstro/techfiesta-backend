# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""Scoped grants under concurrency, on real worker connections that commit (4.3 plan section 10.4, CP-6; E-24,
E-30, E-32, H M-2, H M-3, C 4.3-4, C 4.3-6). Run as its own session: `pytest tests_committed`.

The four hazards that involve grants (the other twelve are in `test_event_races.py`):
 1. a scoped grant against an unassignment (both orders)       2. the 10.3 pair: a scoped grant to X against
 X's schedule edit on E (both orders)    3. a scoped grant against a confirmed slug change (both orders)
 4. a duplicate live grant that slips past the service check, stopped by the exclusion constraint
    `access_grant_one_live_per_scope` (unscoped and scoped).

Every test pauses worker `first` while it holds a lock, checks that `second` is blocked by it, releases, and
checks one serial outcome and that nothing deadlocked. Every state is read through the `observer` connection
(autocommit, outside every transaction), never the test's own. Committed rows are removed afterwards: scoped
grants first (they protect their event), then the events tables, the settings row and its history, the day
rows and the categories made here. Audit rows are append-only and stay.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db.backends.signals import connection_created
from django.utils import timezone
from psycopg import sql
from psycopg.types.json import Jsonb

from apps.access import services as access_services
from apps.accounts.models import Account, Role, SecurityState
from apps.events import lifecycle, scope, service, staff
from apps.events import schedule as event_schedule
from apps.festival.models import EventCategory, PlatformSettings
from apps.festival.service import update_settings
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
ALREADY_HELD = "This account already holds this permission."


@pytest.fixture(autouse=True)
def _lock_timeout():
    """No test can hang on a lock: every connection opened meanwhile gives up after 25 s."""

    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


@pytest.fixture(autouse=True)
def cleanup(observer):
    """Snapshot the settings row; afterwards delete this test's committed rows and restore the settings."""
    cursor = observer.execute("SELECT * FROM festival_platformsettings WHERE id = 1")
    columns = [c.name for c in cursor.description]
    row = cursor.fetchone()
    history_max = observer.execute("SELECT max(version) FROM festival_platformsettingshistory").fetchone()[0]
    yield
    observer.execute("SET lock_timeout = '15s'")
    with observer.transaction():
        observer.execute("SET CONSTRAINTS ALL DEFERRED")
        observer.execute("DELETE FROM access_permissiongrant WHERE scope_event_id IS NOT NULL")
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


# --- Setup (each helper runs on its own committed connection) ----------------------------------------------


def _actor(pk: int) -> Account:
    return Account.objects.get(pk=pk)


def _staff(role: str) -> int:
    return new_staff(role, security_state=SecurityState.NONE)


def new_event(admin: int, **fields) -> int:
    def make():
        data = {
            "title": f"Race {uuid.uuid4().hex[:6]}",
            "slug": f"race-{uuid.uuid4().hex[:10]}",
            "requires_sidequest_linkage": True,
            **fields,
        }
        return service.create_event(data, actor=_actor(admin), correlation_id=uuid.uuid4()).pk

    return committed(make)


def published_event(admin: int) -> int:
    """A SideQuest event moved to PUBLISHED, so a slug change is the confirmed FR-API-19 kind."""
    now = timezone.now()
    category = committed(lambda: EventCategory.objects.create(name=f"Race {uuid.uuid4().hex[:8]}").pk)
    pk = new_event(
        admin,
        category_id=category,
        registration_opens_at=(now + timedelta(days=1)).isoformat(),
        registration_closes_at=(now + timedelta(days=10)).isoformat(),
    )
    committed(
        lambda: lifecycle.transition(
            pk,
            "PUBLISHED",
            expected_state="DRAFT",
            actor=_actor(admin),
            reason="Race setup",
            correlation_id=uuid.uuid4(),
        )
    )
    return pk


def assign(admin: int, event: int, coordinator: int) -> int:
    return committed(
        lambda: staff.assign(event, coordinator, actor=_actor(admin), correlation_id=uuid.uuid4()).pk
    )


def festival_days(admin: int) -> None:
    def make():
        current = PlatformSettings.objects.get(pk=1).version
        update_settings(
            FOUR, expected_version=current, actor=_actor(admin), reason="Race", correlation_id=uuid.uuid4()
        )

    committed(make)


def grant(actor: int, holder: int, event: int | None):
    """A callable granting scoped (or unscoped) Proctor; it returns the grant's id."""
    return lambda: (
        access_services.grant_permission(
            holder,
            "PROCTOR",
            reason="race",
            expires_at=None,
            scope_event_id=event,
            actor=_actor(actor),
            source_address=None,
        ).pk
    )


def unassign(admin: int, event: int, assignment: int):
    return lambda: staff.unassign(event, assignment, actor=_actor(admin), correlation_id=uuid.uuid4()).pk


def edit_schedule(actor: int, event: int, observer):
    version = observer.execute(
        "SELECT version FROM events_registerableevent WHERE id = %s", [event]
    ).fetchone()[0]
    return lambda: (
        event_schedule.replace_schedule(
            event, [SLOT], version=version, actor=_actor(actor), correlation_id=uuid.uuid4()
        ).pk
    )


def change_slug(admin: int, event: int, observer):
    version = observer.execute(
        "SELECT version FROM events_registerableevent WHERE id = %s", [event]
    ).fetchone()[0]
    return lambda: (
        service.update_event(
            event,
            {"slug": f"race-moved-{uuid.uuid4().hex[:8]}"},
            version=version,
            reason="Race slug change",
            confirm_slug_change=True,
            actor=_actor(admin),
            correlation_id=uuid.uuid4(),
        ).pk
    )


def grants_of(observer, holder: int) -> list[tuple]:
    """(scope_event_id, revoked) of the holder's grants, read on the observer."""
    return observer.execute(
        "SELECT scope_event_id, revoked_at IS NOT NULL FROM access_permissiongrant"
        " WHERE account_id = %s ORDER BY id",
        [holder],
    ).fetchall()


def live_assignments(observer, event: int) -> int:
    return observer.execute(
        "SELECT count(*) FROM events_eventstaffassignment WHERE event_id = %s AND removed_at IS NULL", [event]
    ).fetchone()[0]


def slug_of(observer, event: int) -> str:
    return observer.execute("SELECT slug FROM events_registerableevent WHERE id = %s", [event]).fetchone()[0]


# --- 1. A Coordinator's scoped grant against an unassignment ----------------------------------------------


def test_an_unassignment_waits_for_a_scoped_grant_that_already_holds_the_assignment_and_both_complete(
    monkeypatch, observer
):
    """Mutation caught: read the Coordinator's assignment without `FOR SHARE` (the unassignment would not be
    seen to wait, and the grant could be written against an assignment that is ending)."""
    admin, coordinator, holder = active_admin(), _staff(Role.EVENT_COORDINATOR), _staff(Role.VOLUNTEER)
    event = new_event(admin)
    assignment = assign(admin, event, coordinator)
    results = pause_race(
        monkeypatch,
        observer,
        grant(coordinator, holder, event),
        unassign(admin, event, assignment),
        owner=scope,
        name="is_assigned_under_share_lock",  # `first` holds the assignment row FOR SHARE (G9)
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert grants_of(observer, holder) == [(event, False)]  # the grant was made while the assignment stood
    assert live_assignments(observer, event) == 0


def test_a_scoped_grant_that_waits_for_an_unassignment_is_refused_after_it_commits(monkeypatch, observer):
    """Mutation caught: judge the assignment from the pre-check, before the unassignment committed."""
    admin, coordinator, holder = active_admin(), _staff(Role.EVENT_COORDINATOR), _staff(Role.VOLUNTEER)
    event = new_event(admin)
    assignment = assign(admin, event, coordinator)
    results = pause_race(
        monkeypatch,
        observer,
        unassign(admin, event, assignment),
        grant(coordinator, holder, event),
        owner=lifecycle,
        name="require_editable",  # `first` holds the assignment row FOR NO KEY UPDATE (G9)
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert grants_of(observer, holder) == []
    assert live_assignments(observer, event) == 0


# --- 2. The 10.3 pair: a scoped grant to X against X's own schedule edit -----------------------------------


def test_a_scoped_grant_to_a_coordinator_waits_for_the_coordinators_schedule_edit_and_both_complete(
    monkeypatch, observer
):
    """E-32: the edit locks its actor FOR SHARE at G1 first, and the grant waits on it; both complete. (4.3
    review H L-2: this pair cannot catch "lock the actor late", because the grant takes only KEY SHARE on the
    event, which never conflicts with the edit's NO KEY UPDATE; that mutation is caught by
    tests_committed/test_event_races.py test 11, "edit committed first".) Mutation caught: the grant failing
    or deadlocking against a Coordinator's schedule edit."""
    admin, coordinator = active_admin(), _staff(Role.EVENT_COORDINATOR)
    festival_days(admin)
    event = new_event(admin)
    assign(admin, event, coordinator)
    results = pause_race(
        monkeypatch,
        observer,
        edit_schedule(coordinator, event, observer),
        grant(admin, coordinator, event),
        owner=scope,
        name="lock_actor",  # `first` holds the Coordinator's account row FOR SHARE (G1)
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert grants_of(observer, coordinator) == [(event, False)]
    slots = observer.execute("SELECT count(*) FROM events_scheduleslot WHERE event_id = %s", [event])
    assert slots.fetchone()[0] == 1


def test_a_schedule_edit_waits_for_a_scoped_grant_to_its_coordinator_and_both_complete(monkeypatch, observer):
    admin, coordinator = active_admin(), _staff(Role.EVENT_COORDINATOR)
    festival_days(admin)
    event = new_event(admin)
    assign(admin, event, coordinator)
    results = pause_race(
        monkeypatch,
        observer,
        grant(admin, coordinator, event),
        edit_schedule(coordinator, event, observer),
        owner=access_services,
        name="after_locks",  # `first` holds the Coordinator's account row FOR UPDATE as the grant's target
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert grants_of(observer, coordinator) == [(event, False)]
    slots = observer.execute("SELECT count(*) FROM events_scheduleslot WHERE event_id = %s", [event])
    assert slots.fetchone()[0] == 1


# --- 3. A scoped grant against a confirmed slug change ------------------------------------------------------


def test_a_scoped_grant_waits_for_a_slug_change_on_its_event_and_both_complete(monkeypatch, observer):
    """R2 / R3 (revised): the slug change takes the event FOR UPDATE and locked its actor first, so the
    grant's foreign-key lock on the event waits and then proceeds; both complete. Mutation caught: the grant
    refused or deadlocked by a concurrent slug change. (4.3 review H L-2: "a slug change that waits on G1"
    cannot be caught here: an Admin, the slug changer, can never be a grant target.)"""
    admin, other_admin, holder = active_admin(), active_admin(), _staff(Role.VOLUNTEER)
    event = published_event(admin)
    before = slug_of(observer, event)
    results = pause_race(
        monkeypatch,
        observer,
        change_slug(other_admin, event, observer),
        grant(admin, holder, event),
        owner=service,
        name="_claim_slug",  # `first` holds the event FOR UPDATE
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert slug_of(observer, event) != before
    assert grants_of(observer, holder) == [(event, False)]


def test_a_slug_change_waits_for_a_scoped_grant_that_holds_the_event_and_both_complete(monkeypatch, observer):
    admin, other_admin, holder = active_admin(), active_admin(), _staff(Role.VOLUNTEER)
    event = published_event(admin)
    before = slug_of(observer, event)
    results = pause_race(
        monkeypatch,
        observer,
        grant(admin, holder, event),
        change_slug(other_admin, event, observer),
        owner=access_services,
        name="_scope_event_under_locks",  # `first` holds the event FOR KEY SHARE and the holder FOR UPDATE
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok"
    assert slug_of(observer, event) != before
    assert grants_of(observer, holder) == [(event, False)]


# --- 4. A duplicate live grant against the exclusion constraint --------------------------------------------


@pytest.mark.parametrize("scoped", [True, False], ids=["scoped", "unscoped"])
def test_two_admins_granting_the_same_proctor_leave_one_row_and_a_400_with_the_service_check_bypassed(
    monkeypatch, observer, scoped
):
    """E-30 / C 4.3-6: the service's held-check is replaced by 'not held', so the second insert reaches the
    database. Mutation caught: drop `access_grant_one_live_per_scope` (two live rows), or fail to map it (a
    500 instead of the field error)."""
    first_admin, second_admin, holder = active_admin(), active_admin(), _staff(Role.VOLUNTEER)
    event = new_event(first_admin) if scoped else None
    monkeypatch.setattr(access_services, "_live_grant_exists", lambda *args, **kwargs: False)
    results = pause_race(
        monkeypatch,
        observer,
        grant(first_admin, holder, event),
        grant(second_admin, holder, event),
        owner=access_services,
        name="after_locks",  # `first` holds the holder FOR UPDATE; `second` waits for it, then inserts
    )
    assert results["first"][0] == "ok"
    assert results["second"] == ("refused", 400, "VALIDATION_FAILED")
    assert results["second_errors"] == {"permission": ALREADY_HELD}
    assert grants_of(observer, holder) == [(event, False)]  # one row, still live
    audits = observer.execute(
        "SELECT count(*) FROM audit_auditlog WHERE action = 'access.permission_granted'"
        " AND target_type = 'permission_grant' AND target_id = %s",
        [str(results["first"][1])],
    ).fetchone()[0]
    assert audits == 1
