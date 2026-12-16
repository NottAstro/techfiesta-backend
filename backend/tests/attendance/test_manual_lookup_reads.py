# ruff: noqa: E501
"""Manual check-in, the key lookup and the counts (plan 4.6e T-7 to T-9; FR-REG-31, FR-REG-32, FR-API-31b)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.attendance.models import AttendanceRecord
from apps.audit.models import AuditLog
from apps.events.models import RegisterableEvent
from tests.attendance.conftest import *  # noqa: F403
from tests.attendance.helpers import (
    Desk,
    attendance_url,
    client_for,
    confirmed_in,
    live_event,
    make_account,
    post,
    staff_member,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def coord():
    event = live_event()
    return Desk(staff_member(Role.EVENT_COORDINATOR, event), event)


@pytest.mark.srs("FR-REG-32")
@pytest.mark.srs("FR-REG-32", scope="infrastructure")
def test_a_manual_check_in_needs_a_reason_and_is_audited_with_it(coord, settled):
    _, registration = confirmed_in(coord.event)
    for bad in ("", "   ", "bell\x07", "x" * 501, None, 5):
        response = post(
            coord.client,
            "/api/staff/checkin/manual",
            {"event_id": coord.event.pk, "registration": registration.ref, "reason": bad},
        )
        assert response.status_code == 400, bad
    body = coord.manual(registration, "Phone died at the gate.").json()
    assert body["outcome"] == "CHECKED_IN" and body["method"] == "MANUAL"
    record = AttendanceRecord.objects.get()
    assert (record.method, record.reason, record.key_reason) == ("MANUAL", "Phone died at the gate.", None)
    row = AuditLog.objects.get(action="attendance.manual_checkin")
    assert row.reason == "Phone died at the gate." and row.new_status == "CHECKED_IN"
    assert not AuditLog.objects.filter(action="attendance.checked_in").exists()


def test_the_manual_time_is_bounded(coord, settled):
    _, a = confirmed_in(coord.event)
    _, b = confirmed_in(coord.event)
    _, c = confirmed_in(coord.event)
    soon = (timezone.now() + timedelta(minutes=5)).isoformat()
    assert coord.manual(a, attended_at=soon).status_code == 400
    assert coord.manual(a, attended_at="yesterday").status_code == 400
    assert coord.manual(a, attended_at="2026-12-12T10:00:00").status_code == 400  # no zone
    assert coord.manual(a, attended_at=(timezone.now() - timedelta(hours=80)).isoformat()).status_code == 400
    earlier = timezone.now() - timedelta(hours=1)
    assert coord.manual(b, attended_at=earlier.isoformat()).json()["outcome"] == "CHECKED_IN"
    assert AttendanceRecord.objects.get(registration_id=b.pk).attended_at == earlier
    assert coord.manual(c).json()["outcome"] == "CHECKED_IN"


def test_manual_is_open_in_results_pending_and_scan_is_not_and_finalized_refuses_both(coord, settled):
    _, a = confirmed_in(coord.event)
    _, b = confirmed_in(coord.event)
    RegisterableEvent.objects.filter(pk=coord.event.pk).update(state="RESULTS_PENDING")
    assert coord.scan(a).status_code == 409
    assert coord.manual(a).json()["outcome"] == "CHECKED_IN"
    RegisterableEvent.objects.filter(pk=coord.event.pk).update(state="ADMIN_FINALIZED")
    assert coord.manual(b).status_code == 409


def test_a_manual_entry_for_an_unknown_registration_is_not_registered(coord):
    other = live_event()
    _, elsewhere = confirmed_in(other)
    assert coord.manual(elsewhere).json()["reason"] == "NOT_REGISTERED"


@pytest.mark.srs("FR-API-31b", "AT-API-02", scope="infrastructure")
def test_lookup_by_sap_id_and_by_unique_user_id_answers_a_card_and_writes_nothing(coord):
    participant, registration = confirmed_in(coord.event, sap_id="70055566677")
    audits = AuditLog.objects.count()
    for key in ("70055566677", participant.unique_user_id, participant.unique_user_id.lower()):
        body = coord.lookup(key).json()
        assert body["card"]["registration"] == {"ref": registration.ref, "state": "CONFIRMED"}, key
        assert body["card"]["name"] == participant.full_name and body["outcome"] is None
        assert participant.email not in str(body) and "70055566677" not in str(body)
    assert AuditLog.objects.count() == audits and AttendanceRecord.objects.count() == 0


def test_lookup_misses_are_one_answer_and_a_malformed_key_is_400(coord):
    registered, _ = confirmed_in(coord.event)
    from tests.registrations.helpers import make_participant

    known_unregistered = make_participant()
    answers = {
        str(coord.lookup("70000000001").json()),  # no such account
        str(coord.lookup("TF26-ZZZZZZZZ").json()),
        str(coord.lookup(known_unregistered.unique_user_id).json()),
    }
    assert len(answers) == 1 and "NOT_REGISTERED" in answers.pop()
    for bad in ("", "1234567", "12345678901234", "TF26-ILOU0000", "abc", None, 7, "70055566677 OR 1=1"):
        response = post(coord.client, "/api/staff/checkin/lookup", {"event_id": coord.event.pk, "key": bad})
        assert response.status_code == 400, bad
    assert registered.unique_user_id


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_the_thirty_first_lookup_in_five_minutes_is_429(coord, monkeypatch):
    from apps.accounts import throttles

    monkeypatch.setattr(throttles, "_now", lambda: 1_000_000_100.0)
    codes = [coord.lookup("70000000001").status_code for _ in range(31)]
    assert codes[:30] == [200] * 30 and codes[30] == 429


@pytest.mark.srs("FR-REG-31", "FR-REG-32", scope="infrastructure")
def test_the_counts_and_the_attendance_list(coord, settled):
    people = [confirmed_in(coord.event) for _ in range(4)]
    from tests.registrations.helpers import make_participant, set_confirmed

    unpaid = make_participant()
    set_confirmed(unpaid, coord.event)  # a fifth confirmed one nobody checks in
    coord.scan(people[0][1])
    coord.key_in(people[1][1])
    coord.manual(people[2][1])
    body = coord.client.get(attendance_url(coord.event)).json()
    assert body["counts"] == {
        "registered": 5,
        "paid": 5,
        "confirmed": 5,
        "checked_in": 3,
        "checked_in_by_method": {"QR": 1, "KEY": 1, "MANUAL": 1},
    }
    assert body["count"] == 3 and len(body["results"]) == 3
    assert set(body["results"][0]) == {
        "ref",
        "participant_name",
        "unique_user_id",
        "method",
        "key_reason",
        "attended_at",
        "staff_name",
    }
    only = coord.client.get(attendance_url(coord.event) + "?method=KEY").json()
    assert [r["method"] for r in only["results"]] == ["KEY"]
    assert coord.client.get(attendance_url(coord.event) + "?method=SKIP").status_code == 400
    assert body["event"]["ref"] == coord.event.ref
    assert client_for(make_account(Role.ADMIN)).get(attendance_url(coord.event)).status_code == 200


def test_the_device_label_is_a_conservative_label(coord):
    _, registration = confirmed_in(coord.event)
    for bad in ("Gate" + chr(10) + "2", "<b>x</b>", "a;drop", "caf" + chr(233), " ", "x" * 41, 5):
        response = post(
            coord.client,
            "/api/staff/checkin/scan",
            {
                "event_id": coord.event.pk,
                "registration": registration.ref,
                "key_reason": "QR_UNREADABLE",
                "device_label": bad,
            },
        )
        assert response.status_code == 400, bad
    assert coord.key_in(registration, device_label="Gate 2 #A-1.b").json()["outcome"] == "CHECKED_IN"


def test_a_lookup_hit_is_logged_with_refs_only(coord, caplog):
    import logging

    participant, registration = confirmed_in(coord.event, sap_id="70055566678")
    caplog.set_level(logging.INFO)
    coord.lookup("70055566678")
    text = " | ".join(r.getMessage() for r in caplog.records)
    assert f"registration={registration.ref}" in text and coord.event.ref in text
    assert "70055566678" not in text and participant.full_name not in text
