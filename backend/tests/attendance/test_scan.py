# ruff: noqa: E501
"""The scan, the key check-in and the refusals (plan 4.6e T-1 to T-4, T-10, T-12; CI-6 to CI-12, CI-15)."""

from __future__ import annotations

import logging
import uuid

import pytest
from django.db import DatabaseError, connection, transaction

from apps.accounts.models import Account, AccountState, Role
from apps.attendance.models import AttendanceRecord
from apps.audit.models import AuditLog
from apps.ledger.models import Balance, LedgerEntry
from apps.registrations import qr
from apps.registrations.models import Registration
from tests.attendance.conftest import *  # noqa: F403
from tests.attendance.helpers import (
    SCAN,
    Desk,
    confirmed_in,
    live_event,
    payload_of,
    post,
    staff_member,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def desk():
    event = live_event()
    return Desk(staff_member(Role.VOLUNTEER, event), event)


@pytest.mark.srs("FR-REG-26", "FR-REG-27")
@pytest.mark.srs("FR-REG-22", scope="infrastructure")
def test_a_qr_scan_checks_in_with_every_field_one_audit_row_and_no_coins(desk, settled):
    participant, registration = confirmed_in(desk.event)
    coins = (LedgerEntry.objects.count(), list(Balance.objects.values_list("pk", "participant_id")))
    audits = AuditLog.objects.count()
    response = desk.scan(registration, device_label="Gate 2")
    assert response.status_code == 200, response.content
    body = response.json()
    assert body["ok"] is True and body["outcome"] == "CHECKED_IN" and body["reason"] is None
    assert body["method"] == "QR" and body["record"].startswith("CI-")
    registration.refresh_from_db()
    assert registration.state == "CHECKED_IN"
    record = AttendanceRecord.objects.get()
    assert (record.registration_id, record.event_id, record.participant_id) == (
        registration.pk,
        desk.event.pk,
        participant.pk,
    )
    assert record.staff_id == desk.account.pk and record.method == "QR"
    assert record.key_reason is None and record.reason is None
    assert record.attended_at == record.recorded_at  # QR is recorded at the instant of the scan
    assert record.device_label == "Gate 2" and len(record.staff_session_id) == 64
    assert record.correlation_id is not None
    row = AuditLog.objects.get(action="attendance.checked_in")
    assert AuditLog.objects.count() == audits + 1
    assert (row.actor_id, row.participant_id, row.target_type, row.target_id) == (
        desk.account.pk,
        participant.pk,
        "registration",
        registration.ref,
    )
    assert (row.event_ref, row.previous_status, row.new_status) == (desk.event.ref, "CONFIRMED", "CHECKED_IN")
    assert row.metadata == {"record": record.ref, "method": "QR", "device_label": "Gate 2"}
    assert (LedgerEntry.objects.count(), list(Balance.objects.values_list("pk", "participant_id"))) == coins
    assert response["Cache-Control"] == "private, no-store"


@pytest.mark.srs("FR-REG-28")
def test_a_second_scan_is_already_checked_in_with_the_original_and_writes_nothing(desk, settled):
    _, registration = confirmed_in(desk.event)
    first = desk.scan(registration).json()
    audits = AuditLog.objects.count()
    second = desk.key_in(registration).json()  # a different method the second time
    assert second["outcome"] == "ALREADY_CHECKED_IN"
    original = second["card"]["attendance"]
    assert original["record"] == first["record"] and original["method"] == "QR"
    assert original["attended_at"] == first["attended_at"]
    assert original["staff_name"] == desk.account.full_name
    assert AttendanceRecord.objects.count() == 1 and AuditLog.objects.count() == audits
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO attendance_attendancerecord (ref, registration_id, event_id, participant_id, staff_id,"
            " method, attended_at, correlation_id) SELECT 'CI-AAAAAAAA', registration_id, event_id,"
            " participant_id, staff_id, 'QR', statement_timestamp(), %s FROM attendance_attendancerecord",
            [uuid.uuid4()],
        )


@pytest.mark.srs("FR-REG-30", scope="infrastructure")
@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ("PENDING_PAYMENT", "UNPAID"),
        ("PENDING_TEAM_CONFIRMATION", "AWAITING_TEAM_CONFIRMATION"),
        ("VOID", "VOID"),
    ],
)
def test_a_registration_that_is_not_confirmed_is_refused_with_its_reason_and_nothing_is_written(
    desk, state, reason
):
    from apps.registrations.models import Registration as R
    from tests.registrations.helpers import planted

    participant, registration = confirmed_in(desk.event)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = %s, held_reason = CASE WHEN %s = 'PENDING_TEAM_CONFIRMATION' THEN 'ACCOUNT_NOT_ACTIVE' END, confirmed_at = NULL, base_coins_awarded = NULL, qr_token = NULL, voided_at = CASE WHEN %s = 'VOID' THEN statement_timestamp() END, void_reason = CASE WHEN %s = 'VOID' THEN 'ORDER_EXPIRED' END WHERE id = %s",
                [state, state, state, state, registration.pk],
            ),
        ]
    )
    registration = R.objects.get(pk=registration.pk)
    registration.qr_token = None
    audits = AuditLog.objects.count()
    # no QR exists for such a row: the desk reaches it through the key flow (the ref from a lookup)
    body = desk.key_in(registration).json()
    assert body["outcome"] == "REFUSED" and body["reason"] == reason
    assert body["card"]["registration"]["state"] == state
    assert AttendanceRecord.objects.count() == 0 and AuditLog.objects.count() == audits
    assert R.objects.get(pk=registration.pk).state == state


@pytest.mark.srs("FR-REG-30", "FR-REG-23", scope="infrastructure")
def test_a_cancelled_registrations_qr_is_refused_cancelled(desk):
    from tests.registrations.helpers import planted

    _, registration = confirmed_in(desk.event)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', cancelled_at = now(), "
                "cancelled_by_id = participant_id, cancellation_reason = 'Test' WHERE id = %s",
                [registration.pk],
            )
        ]
    )
    body = desk.scan(registration).json()
    assert body["outcome"] == "REFUSED" and body["reason"] == "CANCELLED"


@pytest.mark.srs("FR-REG-21", "FR-REG-22", "FR-REG-23", scope="infrastructure")
def test_the_qr_of_another_event_a_forged_or_reissued_payload_is_refused_never_a_500(desk):
    other = live_event()
    _, elsewhere = confirmed_in(other)
    _, registration = confirmed_in(desk.event)
    wrong = desk.scan(payload=payload_of(elsewhere, other)).json()
    assert wrong["outcome"] == "REFUSED" and wrong["reason"] == "WRONG_EVENT"
    assert other.ref not in str(wrong) and wrong["card"] is None  # the other event is never named
    good = payload_of(registration)
    flipped = good[:-1] + ("A" if good[-1] != "A" else "B")
    foreign_salt = qr.Signer(salt="another", algorithm="sha256").sign(
        f"R1.{desk.event.ref}.{registration.qr_token}"
    )
    reissued = qr.payload(
        event_ref=desk.event.ref, token=qr.new_token()
    )  # signed, but no row holds this token
    for bad in (
        flipped,
        foreign_salt,
        good[:40],
        good + "A",
        "\x00" + good,
        "R1.É:" + "A" * 43,
        "x" * 129,
        "",
        reissued,
    ):
        body = desk.scan(payload=bad).json()
        assert body["outcome"] == "REFUSED" and body["reason"] == "QR_INVALID", bad
    assert Registration.objects.get(pk=registration.pk).state == "CONFIRMED"
    assert AttendanceRecord.objects.count() == 0


def test_a_registration_whose_token_was_reissued_while_the_old_payload_is_presented_is_refused(desk):
    _, registration = confirmed_in(desk.event)
    old = payload_of(registration)
    from tests.registrations.helpers import planted

    planted(
        [
            (
                "UPDATE registrations_registration SET qr_token = %s WHERE id = %s",
                [qr.new_token(), registration.pk],
            )
        ]
    )
    assert desk.scan(payload=old).json()["reason"] == "QR_INVALID"


def test_the_request_shape_is_checked_before_anything_is_read(desk):
    _, registration = confirmed_in(desk.event)
    ref = registration.ref
    event_id = desk.event.pk
    bad = [
        {},
        {"event_id": event_id},
        {"event_id": event_id, "payload": "x", "registration": ref, "key_reason": "QR_UNREADABLE"},
        {"event_id": event_id, "payload": 5},
        {"event_id": event_id, "payload": "x" * 2000},
        {"event_id": event_id, "registration": ref},
        {"event_id": event_id, "registration": ref, "key_reason": "LAZY"},
        {"event_id": event_id, "registration": "nope", "key_reason": "QR_UNREADABLE"},
        {"event_id": "1", "payload": "x"},
        {"event_id": True, "payload": "x"},
        {"event_id": event_id, "payload": "x", "extra": 1},
        {"event_id": event_id, "payload": "x", "device_label": "y" * 41},
        {"event_id": event_id, "payload": "x", "key_reason": "QR_UNREADABLE"},
    ]
    for body in bad:
        response = post(desk.client, SCAN, body)
        assert response.status_code == 400, (body, response.content)
        assert response.json()["code"] == "VALIDATION_FAILED"
    assert post(desk.client, SCAN, raw=b"[1, 2]").status_code == 400
    assert post(desk.client, SCAN, raw=b"not json").status_code == 400
    assert AttendanceRecord.objects.count() == 0


@pytest.mark.srs("FR-API-31b", scope="infrastructure")
def test_a_key_checkin_needs_a_registration_of_this_event(desk, settled):
    other = live_event()
    _, elsewhere = confirmed_in(other)
    refused = desk.key_in(
        elsewhere
    ).json()  # a real ref, but of another event: the same answer as an unknown one
    assert refused["outcome"] == "REFUSED" and refused["reason"] == "NOT_REGISTERED"
    unknown = post(
        desk.client,
        SCAN,
        {"event_id": desk.event.pk, "registration": "RG-00000000", "key_reason": "QR_UNREADABLE"},
    ).json()
    assert unknown == refused
    _, registration = confirmed_in(desk.event)
    done = desk.key_in(registration, "QR_UNREADABLE", device_label="Desk 1").json()
    assert done["outcome"] == "CHECKED_IN" and done["method"] == "KEY"
    record = AttendanceRecord.objects.get()
    assert (record.method, record.key_reason, record.reason) == ("KEY", "QR_UNREADABLE", None)
    row = AuditLog.objects.get(action="attendance.checked_in")
    assert row.metadata == {
        "record": record.ref,
        "method": "KEY",
        "key_reason": "QR_UNREADABLE",
        "device_label": "Desk 1",
    }


@pytest.mark.srs("FR-REG-29", scope="infrastructure")
def test_the_card_has_a_fixed_key_set_and_no_personal_detail(desk):
    participant, registration = confirmed_in(desk.event, sap_id="70012345678")
    Account.objects.filter(pk=participant.pk).update(mobile="+919800000001")
    card = desk.scan(registration).json()["card"]
    assert set(card) == {
        "name",
        "unique_user_id",
        "event",
        "registration",
        "account_flag",
        "team",
        "attendance",
    }
    assert card["name"] == participant.full_name and card["unique_user_id"] == participant.unique_user_id
    assert card["event"] == {"ref": desk.event.ref, "title": desk.event.title}
    assert card["registration"] == {"ref": registration.ref, "state": "CHECKED_IN"}
    assert card["account_flag"] is None and card["team"] is None
    text = str(desk.scan(registration).json())
    for secret in (participant.email, "70012345678", "+919800000001", registration.qr_token):
        assert secret not in text


@pytest.mark.srs("FR-REG-29", scope="infrastructure")
def test_a_suspended_participant_is_refused_with_the_flag_on_the_card(desk):
    participant, registration = confirmed_in(desk.event)
    Account.objects.filter(pk=participant.pk).update(state=AccountState.SUSPENDED)
    body = desk.scan(registration).json()
    assert body["outcome"] == "REFUSED" and body["reason"] == "ACCOUNT_RESTRICTED"
    assert body["card"]["account_flag"] == "SUSPENDED"
    assert AttendanceRecord.objects.count() == 0


def test_a_team_event_before_its_roster_lock_is_refused(desk):
    from datetime import timedelta

    from django.utils import timezone

    team_event = live_event(
        participation_mode="TEAM",
        min_team_size=2,
        max_team_size=3,
        roster_lock_at=timezone.now() + timedelta(hours=1),
    )
    volunteer = Desk(staff_member(Role.VOLUNTEER, team_event), team_event)
    _, registration = confirmed_in(team_event)
    body = volunteer.scan(registration).json()
    assert body["outcome"] == "REFUSED" and body["reason"] == "ROSTER_NOT_LOCKED"
    Registration.objects.filter(pk=registration.pk).count()
    from apps.events.models import RegisterableEvent

    RegisterableEvent.objects.filter(pk=team_event.pk).update(
        roster_lock_at=timezone.now() - timedelta(minutes=1)
    )
    assert volunteer.scan(registration).json()["outcome"] == "CHECKED_IN"


def test_an_event_that_is_not_live_is_409(desk):
    from apps.events.models import RegisterableEvent

    _, registration = confirmed_in(desk.event)
    for state in ("REGISTRATION_CLOSED", "RESULTS_PENDING", "ADMIN_FINALIZED", "SETTLED"):
        RegisterableEvent.objects.filter(pk=desk.event.pk).update(state=state)
        response = desk.scan(registration)
        assert response.status_code == 409, state
        body = response.json()
        assert (
            body["ok"] is False
            and body["errors"]["event"] == "Check-in is open only while the event is live."
        )
    assert AttendanceRecord.objects.count() == 0


def test_an_unknown_event_is_404(desk):
    response = post(desk.client, SCAN, {"event_id": 999999, "payload": "x"})
    assert response.status_code == 404 and response.json()["code"] == "NOT_FOUND"


@pytest.mark.srs("NFR-SEC-8", scope="infrastructure")
def test_the_two_hundred_and_forty_first_scan_in_a_minute_is_429(desk, monkeypatch):
    from apps.accounts import throttles

    now = [1_000_000_020.0]  # mid-window, so the minute does not roll over
    monkeypatch.setattr(throttles, "_now", lambda: now[0])
    codes = [desk.scan(payload="x").status_code for _ in range(241)]
    assert codes[:240] == [200] * 240 and codes[240] == 429


def test_no_payload_token_or_key_reaches_a_log_line(desk, caplog):
    _, registration = confirmed_in(desk.event, sap_id="70099988877")
    caplog.set_level(logging.DEBUG)
    good = payload_of(registration)
    # a bad signature (flake fix, 4.6c1: the last character must really change, 1 time in 32 it was already "A")
    desk.scan(payload=good[:-1] + ("B" if good[-1] == "A" else "A"))  # logged at WARNING without the payload
    desk.scan(registration)
    desk.lookup("70099988877")
    desk.key_in(registration)
    text = "\n".join(r.getMessage() for r in caplog.records)
    for secret in (good, registration.qr_token, "70099988877", registration.participant.full_name):
        assert secret not in text
    assert "bad signature" in text


@pytest.mark.srs("FR-REG-30")
def test_every_state_that_is_not_confirmed_is_refused_with_its_own_reason(desk):
    """Unpaid, awaiting team confirmation, cancelled and void, each refused with its reason."""
    from tests.registrations.helpers import planted

    held = "CASE WHEN %s = 'PENDING_TEAM_CONFIRMATION' THEN 'ACCOUNT_NOT_ACTIVE' END"
    cleared = (
        "UPDATE registrations_registration SET state = %s, held_reason = " + held + ", confirmed_at = NULL, "  # noqa: S608
        "base_coins_awarded = NULL, qr_token = NULL, voided_at = CASE WHEN %s = 'VOID' THEN "
        "statement_timestamp() END, void_reason = CASE WHEN %s = 'VOID' THEN 'ORDER_EXPIRED' END WHERE id = %s"
    )
    for state, reason in (
        ("PENDING_PAYMENT", "UNPAID"),
        ("PENDING_TEAM_CONFIRMATION", "AWAITING_TEAM_CONFIRMATION"),
        ("VOID", "VOID"),
    ):
        _, registration = confirmed_in(desk.event)
        planted([(cleared, [state, state, state, state, registration.pk])])
        registration.refresh_from_db()
        body = desk.key_in(registration).json()
        assert (body["outcome"], body["reason"]) == ("REFUSED", reason), state
    _, cancelled = confirmed_in(desk.event)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', cancelled_at = now(), "
                "cancelled_by_id = participant_id, cancellation_reason = 'Test' WHERE id = %s",
                [cancelled.pk],
            )
        ]
    )
    body = desk.scan(cancelled).json()
    assert (body["outcome"], body["reason"]) == ("REFUSED", "CANCELLED")
    assert AttendanceRecord.objects.count() == 0
