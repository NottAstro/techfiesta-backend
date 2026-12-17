# ruff: noqa: S101  (test assertions)
"""An unassignment against a Coordinator's roster download (FR-ANL-23, AT-ANL-07; 4.14 plan C-2), on real
worker connections that commit, in both orders. Run as its own session: `pytest tests_committed`.

The download holds the live assignment row `FOR SHARE`; the unassignment takes it `FOR NO KEY UPDATE`."""

from __future__ import annotations

import uuid

import pytest
from django.db import transaction

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.events import staff
from apps.events.models import EventStaffAssignment
from apps.reconciliation.exports import event_roster
from tests.attendance.helpers import staff_member
from tests.registrations.helpers import make_event
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-ANL-23", scope="infrastructure")]


def _world() -> dict:
    """A committed event, its Coordinator, an Admin and a prepared (unused) download token."""
    admin = active_admin()

    def make():
        with transaction.atomic():
            event = make_event(fee=0)
            coordinator = staff_member(Role.EVENT_COORDINATOR, event)
        assignment = EventStaffAssignment.objects.get(event=event, account=coordinator)
        token = event_roster.prepare(event.ref, actor_id=coordinator.pk, source_address=None)["token"]
        return {
            "admin": admin,
            "coordinator": coordinator.pk,
            "event": event.pk,
            "ref": event.ref,
            "assignment": assignment.pk,
            "token": token,
        }

    return committed(make)


def _download(w):
    def run():
        export = event_roster.download(w["ref"], w["token"], actor_id=w["coordinator"], source_address=None)
        return export.rows

    return run


def _unassign(w):
    def run():
        removed = staff.unassign(
            w["event"],
            w["assignment"],
            actor=Account.objects.get(pk=w["admin"]),
            correlation_id=uuid.uuid4(),
        )
        return removed.removed_at is not None

    return run


def _exports(w) -> int:
    return committed(
        lambda: AuditLog.objects.filter(action="events.roster_exported", event_ref=w["ref"]).count()
    )


def test_a_download_waits_for_an_unassignment_in_progress_and_is_refused(monkeypatch, observer):
    w = _world()
    results = pause_race(monkeypatch, observer, _unassign(w), _download(w), owner=staff, name="bump_version")
    assert results["first"] == ("ok", True)
    assert results["second"] == ("refused", 403, "FORBIDDEN")
    assert _exports(w) == 0


def test_an_unassignment_waits_for_a_download_in_progress(monkeypatch, observer):
    w = _world()
    results = pause_race(monkeypatch, observer, _download(w), _unassign(w), owner=event_roster, name="_audit")
    assert results["first"][0] == "ok" and results["second"] == ("ok", True)
    assert _exports(w) == 1
