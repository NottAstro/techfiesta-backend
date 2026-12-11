"""The warden Excel export (4.13b; AT-ACM-11 to AT-ACM-14; FR-ACM-20 to FR-ACM-25; FR-ACM-9, ED-33, ED-35,
CADO-13). Applications are confirmed through real signed fake-gateway deliveries."""

from __future__ import annotations

import ast
import hashlib
import json
import logging
from datetime import timedelta
from pathlib import Path
from unittest import mock

import pytest
from django.db import connection
from django.utils import timezone

import apps.accommodation as accommodation_package
from apps.accommodation import warden_export
from apps.accommodation.models import Application, OccupantWelfare
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.access.helpers import signed_in
from tests.accommodation.export_world import URL, confirmed, parts, serial, values, workbook
from tests.accommodation.world import (
    external,
    make_application,
    nmims,
    open_booking,
    post,
    set_settings,
    staff,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
HEADERS = [
    "Application ID",
    "Group number",
    "Participant name",
    "Unique User ID",
    "Gender",
    "College / institution",
    "Mobile number",
    "Email",
    "Arrival date",
    "Departure date",
    "Nights",
    "Amount paid",
    "Payment Transaction ID",
    "Applicant / group leader",
]


@pytest.fixture(autouse=True)
def booking():
    open_booking()


@pytest.fixture
def boss():
    return staff()


@pytest.fixture
def admin(boss):
    return signed_in(boss)


def export(api, scope="FULL", **extra):
    body = {"scope": scope, "reason": "Warden, Hostel B, first list", **extra}
    return post(api, URL, body)


def rows_of(response) -> list[list]:
    assert response.status_code == 200, response.content
    return values(workbook(response.content)[warden_export.SHEET_ROWS])


def named(**fields):
    return external(**fields)


# --- AT-ACM-11 ---------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ACM-20", "FR-ACM-21", "FR-ACM-22", "AT-ACM-11")
def test_the_workbook_has_the_14_columns_one_row_per_person_sorted_and_filterable(admin):
    a1 = named(institution_name="Alpha College", mobile="9000000001", full_name="Aarav One")
    a2, a2b = named(institution_name="Beta College", full_name="Bela Two"), named(full_name="Bina Two")
    a4 = [named(full_name=f"Chand {i}") for i in range(4)]
    g2 = confirmed(a2, (a2b,), gender_id="TEST_G2")
    g1_single = confirmed(a1)
    g1_four = confirmed(a4[0], tuple(a4[1:]))
    response = export(admin)
    assert response.status_code == 200
    book = workbook(response.content)
    assert list(book) == [warden_export.SHEET_ROWS, warden_export.SHEET_DETAILS]
    grid = values(book[warden_export.SHEET_ROWS])
    assert grid[0] == HEADERS
    body = grid[1:]
    assert len(body) == 7
    # gender label, then group number, then position
    assert [r[0] for r in body] == [g1_single.ref] + [g1_four.ref] * 4 + [g2.ref] * 2
    assert [r[4] for r in body] == ["Test group one"] * 5 + ["Test group two"] * 2
    single = body[0]
    assert single[1] == float(g1_single.group_no)
    assert single[2:4] == ["Aarav One", a1.unique_user_id] and single[5] == "Alpha College"
    assert single[6] == "9000000001" and single[7] == a1.email
    assert single[8] == float(serial(g1_single.arrival_date)) and single[9] == float(
        serial(g1_single.departure_date)
    )
    assert single[10] == 3.0 and single[11] == 1000.0 and single[13] == "Yes"
    payment_ids = {r[12] for r in body if r[12]}
    assert len(payment_ids) == 3 and all(p.startswith("pay_") for p in payment_ids)
    # the amount and payment id only on each applicant's row; the flag says who
    for row in body:
        leader = row[13] == "Yes"
        assert (row[11] is not None) == leader and (row[12] is not None) == leader
    assert sum(r[13] == "Yes" for r in body) == 3
    assert [r[13] for r in body[1:5]] == ["Yes", "No", "No", "No"]
    assert body[1][11] == 4000.0 and body[5][11] == 2000.0
    # dates are numeric cells carrying the date style; money carries the money style
    raw = workbook(response.content)[warden_export.SHEET_ROWS][1]
    assert raw[8][1] == 2 and raw[9][1] == 2 and raw[11][1] == 3
    files = parts(response.content)
    sheet = files["xl/worksheets/sheet1.xml"].decode()
    assert '<autoFilter ref="A1:N8"/>' in sheet and 'state="frozen"' in sheet


@pytest.mark.srs("FR-ACM-21")
def test_columns_are_exactly_the_documented_fourteen_and_no_welfare_header_exists():
    assert list(warden_export.HEADERS) == HEADERS
    banned = ("medical", "accessib", "emergency", "welfare", "contact", "sap", "code", "health")
    assert not [h for h in HEADERS if any(b in h.lower() for b in banned)]


# --- AT-ACM-12 ---------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ACM-24", "AT-ACM-12")
def test_only_confirmed_and_completed_applications_are_exported(admin):
    shown = confirmed(external())
    done = confirmed(external())
    set_settings(review_required=True)
    paid = make_application(external(), state="PAID")
    submitted = make_application(external())
    expired = make_application(external(), state="EXPIRED")
    rejected = make_application(external(), state="REJECTED")
    with connection.cursor() as cursor:  # the festival is over: CONFIRMED -> COMPLETED
        cursor.execute(
            "UPDATE accommodation_application SET state='COMPLETED', completed_at=now() WHERE id=%s",
            [done.pk],
        )
    refs = {r[0] for r in rows_of(export(admin))[1:]}
    assert refs == {shown.ref, done.ref}
    assert not refs & {paid.ref, submitted.ref, expired.ref, rejected.ref}


# --- AT-ACM-13 ---------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ACM-23", "FR-ANL-22", "AT-ACM-13")
def test_each_export_is_audited_with_the_admin_the_time_the_reason_and_the_hash(admin, boss):
    confirmed(external())
    first, second = export(admin), export(admin, reason="Second copy for the warden")
    rows = list(AuditLog.objects.filter(action="accommodation.warden_exported").order_by("id"))
    assert len(rows) == 2
    for record, response in zip(rows, (first, second), strict=True):
        assert record.actor_id == boss.pk and record.created_at <= timezone.now()
        assert record.reason
        assert set(record.metadata) == {
            "scope",
            "since",
            "snapshot_at",
            "applications",
            "rows",
            "removed",
            "sha256",
            "filename",
        }
        assert record.metadata["sha256"] == hashlib.sha256(response.content).hexdigest()
        assert (
            record.target_type == "accommodation_export"
            and record.target_id == record.metadata["sha256"][:16]
        )
        assert record.metadata["applications"] == 1 and record.metadata["rows"] == 1
    assert rows[1].reason == "Second copy for the warden"


@pytest.mark.srs("FR-ACM-23", "AT-ACM-13")
def test_if_the_audit_write_fails_no_file_leaves(admin):
    confirmed(external())
    with mock.patch("apps.accommodation.warden_export.audit.record", side_effect=RuntimeError("down")):
        response = export(admin)
    assert response.status_code == 503 and response.json()["ok"] is False
    assert b"PK" not in response.content[:2] and "xlsx" not in response.get("Content-Type", "")
    assert not AuditLog.objects.filter(action="accommodation.warden_exported").exists()
    assert not EmailLog.objects.filter(template="accommodation_export_notice").exists()


def test_the_audit_row_is_committed_before_the_bytes_are_returned(admin):
    confirmed(external())
    seen = {}
    real = warden_export.record_release

    def spy(*args, **kwargs):
        real(*args, **kwargs)
        seen["rows"] = AuditLog.objects.filter(action="accommodation.warden_exported").count()

    with mock.patch("apps.accommodation.export_views.warden_export.record_release", spy):
        assert export(admin).status_code == 200
    assert seen == {"rows": 1}


# --- AT-ACM-14 ---------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ACM-25", "AT-ACM-14")
def test_a_delta_lists_only_confirmations_since_the_date_with_the_same_group_numbers(admin):
    early = confirmed(external())
    late = confirmed(external())
    since = Application.objects.get(pk=late.pk).confirmed_at
    full = {r[0]: r[1] for r in rows_of(export(admin))[1:]}
    delta = {r[0]: r[1] for r in rows_of(export(admin, "DELTA", since=since.isoformat()))[1:]}
    assert set(full) == {early.ref, late.ref}
    assert set(delta) == {late.ref}  # the boundary is inclusive
    assert delta[late.ref] == full[late.ref] == float(late.group_no)
    after = since + timedelta(microseconds=1)
    assert rows_of(export(admin, "DELTA", since=after.isoformat()))[1:] == []


@pytest.mark.srs("FR-ACM-25")
def test_a_delta_has_a_removed_since_sheet_with_only_three_columns(admin):
    gone = confirmed(external())
    kept = confirmed(external())
    before = timezone.now() - timedelta(hours=1)
    other = staff()
    Application.objects.filter(pk=gone.pk).update(
        state="REJECTED", rejected_at=timezone.now(), rejected_by=other, rejection_reason="Duplicate."
    )
    response = export(admin, "DELTA", since=before.isoformat())
    book = workbook(response.content)
    assert list(book) == [warden_export.SHEET_ROWS, warden_export.SHEET_DETAILS, warden_export.SHEET_REMOVED]
    removed = values(book[warden_export.SHEET_REMOVED])
    assert removed[0] == ["Application ID", "Group number", "Rejected on"]
    assert removed[1][:2] == [gone.ref, float(gone.group_no)] and len(removed) == 2
    assert {r[0] for r in values(book[warden_export.SHEET_ROWS])[1:]} == {kept.ref}
    assert "Duplicate" not in json.dumps(book, default=str)
    full = workbook(export(admin).content)
    assert warden_export.SHEET_REMOVED not in full


# --- values ------------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ACM-21")
def test_college_rules_and_the_payment_id_fallback(admin):
    from apps.festival.models import Campus

    campus = Campus.objects.get_or_create(name="Test Campus")[0]
    listed = nmims()
    listed.campus = campus
    listed.save(update_fields=["campus"])
    other = nmims()
    other.campus_other = "SECRET-CAMPUS-TEXT"
    other.save(update_fields=["campus_other"])
    assert warden_export.college(listed) == "NMIMS, Test Campus"
    assert warden_export.college(other) == "NMIMS, other campus"
    assert warden_export.college(external(institution_name="Gamma")) == "Gamma"
    row = confirmed(external())
    from apps.payments.models import Payment

    Payment.objects.filter(target_type="ACCOMMODATION_APPLICATION", target_id=row.pk)  # gateway id kept
    with mock.patch(
        "apps.accommodation.warden_export.selectors.paid_payment",
        side_effect=lambda a: type(
            "P", (), {"amount_paise": a.total_paise, "gateway_payment_id": None, "ref": "PY-ABC"}
        )(),
    ):
        grid = rows_of(export(admin))
    assert grid[1][12] == "PY-ABC"


@pytest.mark.srs("FR-ACM-24")
def test_a_missing_or_mismatched_payment_is_a_409_and_no_file_or_audit(admin):
    row = confirmed(external())
    with mock.patch("apps.accommodation.warden_export.selectors.paid_payment", return_value=None):
        response = export(admin)
    assert response.status_code == 409 and "export" in response.json()["errors"]
    assert row.ref in response.json()["errors"]["export"]
    assert not AuditLog.objects.filter(action="accommodation.warden_exported").exists()


def test_an_empty_export_is_a_valid_workbook_with_only_the_header(admin):
    grid = rows_of(export(admin))
    assert grid == [HEADERS]


def test_the_response_headers_and_the_filename_carry_no_personal_data(admin):
    person = external(full_name="Quokka Zed")
    confirmed(person)
    response = export(admin)
    assert response["Content-Type"] == warden_export.CONTENT_TYPE
    assert response["Cache-Control"] == "no-store" and response["X-Content-Type-Options"] == "nosniff"
    assert response["Content-Length"] == str(len(response.content))
    disposition = response["Content-Disposition"]
    assert disposition.startswith('attachment; filename="warden-export-full-') and disposition.endswith(
        '.xlsx"'
    )
    for marker in ("Quokka", person.email, person.unique_user_id):
        assert marker not in "".join(f"{k}{v}" for k, v in response.items())


# --- privacy -----------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ACM-9", "ED-33", "ED-35", scope="infrastructure")
def test_no_welfare_field_name_or_value_can_appear_in_the_workbook_audit_log_or_notice(admin, caplog):
    sap_person = nmims()
    sap_person.campus_other = "CAMPUSMARK-9"
    sap_person.save(update_fields=["campus_other"])
    friend = external(full_name="Friend Planted")
    row = confirmed(external(full_name="Applicant Planted", mobile="9111111111"), (friend, sap_person))
    OccupantWelfare.objects.filter(occupant__application=row).update(
        medical_status="DECLARED",
        medical_description="MEDMARK-asthma-inhaler",
        accessibility_status="DECLARED",
        accessibility_description="ACCMARK-wheelchair",
        contact_name="CONTACTMARK Guardian",
        contact_relationship="RELMARK",
        contact_phone="9222222222",
    )
    caplog.set_level(logging.DEBUG)
    response = export(admin, reason="Warden list for hostel")
    assert response.status_code == 200
    forbidden = [
        "MEDMARK", "ACCMARK", "CONTACTMARK", "RELMARK", "9222222222", "9123456780", "Asha Verma",
        "CAMPUSMARK", sap_person.sap_id, "TEST_G1", "medical", "accessib", "emergency", "welfare",
        "notice_version", "contact_phone",
    ]  # fmt: skip
    for name, body in parts(response.content).items():
        text = body.decode("utf-8")
        for marker in forbidden:
            # sheet 2 says, by design (WX-12), that the file "contains no medical or emergency information"
            if name.endswith("sheet2.xml") and marker in ("medical", "emergency"):
                continue
            assert marker not in text, (name, marker)
    dump = json.dumps(list(AuditLog.objects.values()), default=str) + "\n".join(
        r.getMessage() for r in caplog.records
    )
    dump += "".join(f"{k}{v}" for k, v in response.items())
    for marker in forbidden[:9]:
        assert marker not in dump, marker
    for planted in ("Applicant Planted", "Friend Planted", friend.email, "9111111111"):
        assert planted not in dump, planted
    assert not any(planted in str(v) for v in EmailLog.objects.values() for planted in ("MEDMARK", "Planted"))


@pytest.mark.srs("FR-ACM-9", "ED-33", scope="infrastructure")
def test_no_export_module_imports_or_names_the_welfare_models():
    package = Path(accommodation_package.__file__).parent
    for name in ("warden_export.py", "xlsx.py", "export_views.py", "export_notice.py"):
        tree = ast.parse((package / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert (
                    node.module not in {"apps.accommodation.welfare", "welfare"} and node.module != "welfare"
                )
                assert not any("welfare" in a.name.lower() for a in node.names), name
                assert not (node.module or "").endswith("welfare"), name
            if isinstance(node, ast.Import):
                assert not any("welfare" in a.name.lower() for a in node.names), name
            if isinstance(node, ast.Attribute | ast.Name):
                assert "OccupantWelfare" not in ast.unparse(node), name
                assert "welfare" not in getattr(node, "attr", getattr(node, "id", "")).lower(), name
