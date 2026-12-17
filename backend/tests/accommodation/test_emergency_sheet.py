"""The offline emergency sheet (4.13d; owner decision D5, 17 December 2026, which replaces ED-C18's "no
offline copy"). It is the most sensitive download in the module: Admin only, its own capability, a written
reason, a CSRF POST, a per-Admin limit, one audit row with counts only, never cached and never stored."""

from __future__ import annotations

from unittest import mock

import pytest
from django.utils import timezone

from apps.access.capabilities import CAPABILITY_ROLES, Capability
from apps.accommodation.models import Application, OccupantWelfare
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.access.helpers import signed_in
from tests.accommodation.export_world import workbook
from tests.accommodation.world import external, make_application, open_booking, post, staff

pytestmark = pytest.mark.django_db

URL = "/api/admin/accommodation/emergency-sheet"
ACTION = "accommodation.emergency_sheet_downloaded"
REASON = "Offline copy for the festival control room"
HEADERS = [
    "Application ID",
    "Participant name",
    "Unique User ID",
    "Gender",
    "Mobile number",
    "Arrival date",
    "Arrival time",
    "Departure date",
    "Departure time",
    "Emergency contact name",
    "Relationship",
    "Emergency contact phone",
    "Medical",
    "Accessibility",
]


@pytest.fixture(autouse=True)
def booking():
    open_booking()


@pytest.fixture
def boss():
    person = staff()
    person.full_name = "Meera Control"
    person.save(update_fields=["full_name"])
    return person


def stay(name: str, state: str = "CONFIRMED", **welfare):
    person = external(full_name=name)
    application = make_application(person, state=state, free=True)
    if welfare:
        OccupantWelfare.objects.filter(occupant__application=application).update(**welfare)
    return Application.objects.get(pk=application.pk)


def download(admin, reason: str | None = REASON):
    return post(signed_in(admin), URL, {} if reason is None else {"reason": reason})


def rows(response) -> list[list]:
    assert response.status_code == 200, response.content
    (sheet,) = workbook(response.content).values()
    return [[cell[0] for cell in row] for row in sheet]


def names(response) -> list[str]:
    return [row[1] for row in rows(response)[2:]]


def test_the_sheet_carries_the_emergency_details_and_a_confidentiality_line(boss):
    application = stay(
        "Asha Rao",
        medical_status="DECLARED",
        medical_description="MEDMARK asthma",
        accessibility_status="NONE",
    )
    response = download(boss)
    table = rows(response)
    line = table[0][0]
    for part in ("CONFIDENTIAL", "Meera Control", "delete after 180 days", "IST"):
        assert part in line, part
    assert table[1] == HEADERS
    row = dict(zip(HEADERS, table[2], strict=False))
    assert row["Application ID"] == application.ref
    assert row["Participant name"] == "Asha Rao"
    assert row["Unique User ID"] == application.applicant.unique_user_id
    assert row["Gender"] == "Test group one"
    assert row["Emergency contact name"] == "Asha Verma"
    assert row["Relationship"] == "Mother"
    assert row["Emergency contact phone"] == "9123456780"
    assert row["Medical"] == "MEDMARK asthma"
    assert row["Accessibility"] == "None declared"
    assert response["Cache-Control"] == "no-store"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert response["Content-Disposition"].startswith('attachment; filename="emergency-sheet-')


def test_only_accepted_and_unpurged_stays_are_listed(boss):
    stay("Kept Person")
    stay("Completed Person", state="CONFIRMED")
    Application.objects.filter(applicant__full_name="Completed Person").update(
        state="COMPLETED", completed_at=timezone.now()
    )
    stay("Waiting Person", state="SUBMITTED")
    stay("Refused Person", state="REJECTED")
    purged = stay("Purged Person")
    OccupantWelfare.objects.filter(occupant__application=purged).delete()
    assert names(download(boss)) == ["Completed Person", "Kept Person"]


def test_a_formula_looking_value_stays_text(boss):
    stay("=Name Trick", medical_status="DECLARED", medical_description='=HYPERLINK("x")')
    response = download(boss)
    (sheet,) = workbook(response.content).values()
    values = {value: style for value, style in sheet[2]}
    assert values['=HYPERLINK("x")'] == 4  # inline string with quotePrefix
    assert values["=Name Trick"] == 4


@pytest.mark.parametrize(
    "role",
    [Role.PARTICIPANT, Role.EVENT_COORDINATOR, Role.VOLUNTEER, Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER],
)
def test_no_other_role_may_download_it(role):
    stay("Asha Rao")
    response = download(staff(role))
    assert response.status_code == 403, response.content
    assert not AuditLog.objects.filter(action=ACTION).exists()


def test_it_has_its_own_admin_only_capability():
    assert CAPABILITY_ROLES[Capability.DOWNLOAD_ACCOMMODATION_EMERGENCY_SHEET] == frozenset({Role.ADMIN})


def test_it_is_a_csrf_protected_post_only(boss):
    api = signed_in(boss)
    assert api.client.get(URL).status_code == 405
    refused = api.client.post(URL, {"reason": REASON}, content_type="application/json")
    assert refused.status_code == 403
    assert not AuditLog.objects.filter(action=ACTION).exists()


@pytest.mark.parametrize("reason", [None, "", "abc", "x" * 501])
def test_a_written_reason_is_required(boss, reason):
    response = download(boss, reason)
    assert response.status_code == 400, response.content
    assert "reason" in response.json()["errors"]
    assert not AuditLog.objects.filter(action=ACTION).exists()


def test_each_download_is_audited_with_counts_only_and_nothing_else_is_written(boss):
    stay("Asha Rao", medical_status="DECLARED", medical_description="MEDMARK asthma")
    before = EmailLog.objects.count()
    assert download(boss).status_code == 200
    row = AuditLog.objects.get(action=ACTION)
    assert row.actor_id == boss.pk
    assert row.reason == REASON
    assert sorted(row.metadata) == ["applications", "people", "snapshot_at"]
    assert (row.metadata["applications"], row.metadata["people"]) == (1, 1)
    for value in ("MEDMARK", "Asha Verma", "9123456780", "Asha Rao"):
        assert value not in f"{row.metadata}{row.target_id}{row.reason}", value
    assert EmailLog.objects.count() == before


def test_no_file_leaves_when_the_audit_write_fails(boss):
    stay("Asha Rao")
    api = signed_in(boss)  # signing in writes its own audit row
    with mock.patch("apps.audit.service.record", side_effect=RuntimeError("down")):
        response = post(api, URL, {"reason": REASON})
    assert response.status_code == 503
    assert response["Content-Type"].startswith("application/json")
    assert b"Asha" not in response.content


def test_the_downloads_are_limited_per_admin(boss):
    stay("Asha Rao")
    api = signed_in(boss)
    for _ in range(5):
        assert post(api, URL, {"reason": REASON}).status_code == 200
    response = post(api, URL, {"reason": REASON})
    assert response.status_code == 429, response.content
    assert AuditLog.objects.filter(action=ACTION).count() == 5
    assert download(staff()).status_code == 200  # the other Admin has their own window
