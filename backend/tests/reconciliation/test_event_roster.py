# ruff: noqa: E501
"""C-2 (FR-ANL-23, AT-ANL-07; ED-35, ED-C16): an Event Coordinator exports the registrations and attendance of
an assigned event only: Unique User ID, name, registration state, checked-in. Assignment is judged when the
export is prepared and again when it is downloaded."""

from __future__ import annotations

import csv
import io
import json

import pytest
from django.core import signing
from django.test import Client

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.events.models import EventStaffAssignment
from apps.reconciliation.exports import event_roster
from tests.attendance.helpers import Desk, live_event, post, staff_member
from tests.festival.fest_helpers import client_for, make_account
from tests.registrations.helpers import make_participant, set_confirmed

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]

COLUMNS = ["Unique User ID", "Name", "Registration state", "Checked in"]
CREATED, EXPORTED = "events.roster_export_created", "events.roster_exported"


def url(event) -> str:
    return f"/api/admin/event-exports/{event.ref}"


def world():
    mine, theirs = live_event("Mine"), live_event("Theirs")
    me = staff_member(Role.EVENT_COORDINATOR, mine)
    other = staff_member(Role.EVENT_COORDINATOR, theirs)
    return mine, theirs, me, other


def prepare(client: Client, event) -> dict:
    response = post(client, url(event))
    assert response.status_code == 201, response.content
    return response.json()["export"]


def download(client: Client, event, token: str):
    return post(client, url(event) + "/download", {"token": token})


def rows(response) -> list[list[str]]:
    assert response.status_code == 200, response.content
    return list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))


def unassign(account: Account) -> None:
    EventStaffAssignment.objects.filter(account=account, removed_at__isnull=True).update(
        removed_at="2027-01-01T00:00:00+05:30", removed_by=make_account(Role.ADMIN)
    )


@pytest.mark.srs("FR-ANL-23")
def test_AT_ANL_07_a_coordinator_exports_only_the_assigned_events_registrations():
    mine, theirs, me, _other = world()
    first = make_participant(full_name="Asha Rao")
    second = make_participant(full_name="Bela Shah")
    elsewhere = make_participant(full_name="Chitra Iyer")
    checked_in = set_confirmed(first, mine)
    set_confirmed(second, mine)
    set_confirmed(elsewhere, theirs)
    Desk(me, mine).scan(checked_in)

    client = client_for(me)
    export = prepare(client, mine)
    assert export["row_count"] == 2 and export["expires_in"] == event_roster.TOKEN_SECONDS
    response = download(client, mine, export["token"])
    assert rows(response) == [
        COLUMNS,
        [first.unique_user_id, "Asha Rao", "CHECKED_IN", "true"],
        [second.unique_user_id, "Bela Shah", "CONFIRMED", "false"],
    ]
    assert response["Content-Type"].startswith("text/csv")
    assert response["Content-Disposition"].startswith(f'attachment; filename="tf-event-{mine.ref}-')
    assert response["Cache-Control"] == "no-store" and response["X-Content-Type-Options"] == "nosniff"
    text = response.content.decode("utf-8-sig")
    for forbidden in (first.email, second.email, elsewhere.full_name, elsewhere.unique_user_id):
        assert forbidden not in text


@pytest.mark.srs("FR-ANL-23")
def test_both_steps_are_audited_without_a_value_from_the_file():
    mine, _theirs, me, _other = world()
    person = make_participant(full_name="Asha Rao")
    set_confirmed(person, mine)
    client = client_for(me)
    token = prepare(client, mine)["token"]
    assert [a.action for a in AuditLog.objects.filter(action__in=[CREATED, EXPORTED])] == [CREATED]
    assert download(client, mine, token).status_code == 200
    entries = list(AuditLog.objects.filter(action__in=[CREATED, EXPORTED]).order_by("id"))
    assert [e.action for e in entries] == [CREATED, EXPORTED]
    for entry in entries:
        assert entry.actor_id == me.pk and entry.event_ref == mine.ref
        assert entry.metadata == {"row_count": 1, "columns_version": event_roster.COLUMNS_VERSION}
        stored = json.dumps([entry.metadata, entry.target_id, entry.reason])
        assert person.full_name not in stored and person.unique_user_id not in stored and token not in stored


@pytest.mark.srs("FR-ANL-23")
def test_a_formula_in_a_name_is_neutralised():
    mine, _theirs, me, _other = world()
    set_confirmed(make_participant(full_name='=HYPERLINK("http://x.invalid")'), mine)
    client = client_for(me)
    response = download(client, mine, prepare(client, mine)["token"])
    assert rows(response)[1][1] == '\'=HYPERLINK("http://x.invalid")'


@pytest.mark.srs("FR-ANL-23")
@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.EVENT_COORDINATOR])
def test_every_other_role_is_refused(role):
    mine, _theirs, me, _other = world()
    token = prepare(client_for(me), mine)["token"]
    client = client_for(make_account(role))
    for response in (post(client, url(mine)), download(client, mine, token)):
        assert response.status_code == 403, response.content
        assert response.json()["code"] == "FORBIDDEN"


@pytest.mark.srs("FR-ANL-23")
def test_a_coordinator_of_another_event_is_refused():
    mine, _theirs, me, other = world()
    token = prepare(client_for(me), mine)["token"]
    intruder = client_for(other)
    assert post(intruder, url(mine)).status_code == 403
    # someone else's token, on the event they are not assigned to
    assert download(intruder, mine, token).status_code == 403
    assert not AuditLog.objects.filter(action=EXPORTED).exists()


@pytest.mark.srs("FR-ANL-23")
def test_a_token_is_bound_to_its_coordinator_and_its_event():
    mine, theirs, me, _other = world()
    second = staff_member(Role.EVENT_COORDINATOR, mine)
    EventStaffAssignment.objects.create(
        event=theirs, account=me, kind="EVENT_COORDINATOR", assigned_by=make_account(Role.ADMIN)
    )
    client = client_for(me)
    token = prepare(client, mine)["token"]
    assert download(client_for(second), mine, token).status_code == 400
    assert download(client, theirs, token).status_code == 400
    assert not AuditLog.objects.filter(action=EXPORTED).exists()


@pytest.mark.srs("FR-ANL-23")
def test_unassignment_after_the_export_was_prepared_blocks_the_download():
    mine, _theirs, me, _other = world()
    set_confirmed(make_participant(), mine)
    client = client_for(me)
    token = prepare(client, mine)["token"]
    unassign(me)
    response = download(client, mine, token)
    assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"
    assert post(client, url(mine)).status_code == 403
    assert not AuditLog.objects.filter(action=EXPORTED).exists()


@pytest.mark.srs("FR-ANL-23")
@pytest.mark.parametrize("body", [None, {}, {"token": 7}, {"token": "x" * 2000}, {"token": "nonsense"}])
def test_a_missing_or_forged_token_is_400(body):
    mine, _theirs, me, _other = world()
    response = post(client_for(me), url(mine) + "/download", body)
    assert response.status_code == 400 and "token" in response.json()["errors"]


@pytest.mark.srs("FR-ANL-23")
def test_an_expired_token_is_400(monkeypatch):
    mine, _theirs, me, _other = world()
    client = client_for(me)
    token = prepare(client, mine)["token"]
    monkeypatch.setattr(event_roster, "TOKEN_SECONDS", -1)
    assert download(client, mine, token).status_code == 400
    assert signing.loads(token, salt=event_roster.SALT)  # genuine, only too old


@pytest.mark.srs("FR-ANL-23")
def test_an_unknown_event_is_404_and_a_get_is_405():
    mine, _theirs, me, _other = world()
    client = client_for(me)
    assert post(client, "/api/admin/event-exports/EV-00000000").status_code == 404
    assert post(client, "/api/admin/event-exports/nope").status_code == 404
    assert client.get(url(mine)).status_code == 405
    assert client.get(url(mine) + "/download").status_code == 405


@pytest.mark.srs("FR-ANL-23")
def test_above_the_row_cap_nothing_is_prepared(settings):
    mine, _theirs, me, _other = world()
    settings.RECONCILIATION_EXPORT_MAX_ROWS = 1
    set_confirmed(make_participant(), mine)
    set_confirmed(make_participant(), mine)
    response = post(client_for(me), url(mine))
    assert response.status_code == 400 and response.json()["detail_code"] == "TOO_MANY_ROWS"
    assert not AuditLog.objects.filter(action=CREATED).exists()


@pytest.mark.srs("FR-ANL-23")
def test_a_token_downloads_once():
    mine, _theirs, me, _other = world()
    set_confirmed(make_participant(), mine)
    client = client_for(me)
    token = prepare(client, mine)["token"]
    assert download(client, mine, token).status_code == 200
    replay = download(client, mine, token)
    assert replay.status_code == 400 and "token" in replay.json()["errors"]
    assert replay["Content-Type"] == "application/json"
    assert AuditLog.objects.filter(action=EXPORTED).count() == 1


@pytest.mark.srs("FR-ANL-23")
def test_every_preparation_gives_a_token_of_its_own(monkeypatch):
    """Two preparations within one second must not share a token, or the second download would be refused."""
    monkeypatch.setattr(signing.time, "time", lambda: 1_800_000_001.0)
    mine, _theirs, me, _other = world()
    client = client_for(me)
    first, second = prepare(client, mine)["token"], prepare(client, mine)["token"]
    assert first != second
    assert download(client, mine, first).status_code == 200
    assert download(client, mine, second).status_code == 200


@pytest.mark.srs("FR-ANL-23")
def test_without_the_store_nothing_is_downloaded(monkeypatch):
    mine, _theirs, me, _other = world()
    set_confirmed(make_participant(), mine)
    client = client_for(me)
    token = prepare(client, mine)["token"]

    def down(*args, **kwargs):
        raise ConnectionError("store down")

    with monkeypatch.context() as patch:
        patch.setattr(event_roster.cache, "add", down)
        response = download(client, mine, token)
    assert response.status_code == 503, response.content
    assert response["Content-Type"] == "application/json"
    assert not AuditLog.objects.filter(action=EXPORTED).exists()


@pytest.mark.srs("FR-ANL-23")
@pytest.mark.parametrize(
    "ref", ["%00", "EV-%00AAAAAAA", "EV-AAAAAAAA%00", "EV-AAAAAAAA%0A", "ev-aaaaaaaa", "EV-AAAAAAA"]
)
def test_a_malformed_event_ref_is_404_before_any_event_query(ref, monkeypatch):
    mine, _theirs, me, _other = world()
    client = client_for(me)

    def queried(*args, **kwargs):
        raise AssertionError("the ref reached the database")

    monkeypatch.setattr(event_roster.scope, "lock_actor", queried)
    for path, body in (("", {}), ("/download", {"token": "nonsense"})):
        response = post(client, f"/api/admin/event-exports/{ref}{path}", body)
        assert response.status_code == 404, response.content
        assert response.json()["code"] == "NOT_FOUND"
