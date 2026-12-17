"""The welfare purge (ED-33) and `accommodation_verify` (plan section 7, AC-23), each with a planted row."""

from __future__ import annotations

from datetime import date, timedelta
from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accommodation import verify, welfare
from apps.accommodation.models import Occupant, OccupantWelfare
from apps.audit.models import AuditLog
from apps.notifications.models import EmailLog
from tests.accommodation.world import external, make_application, open_booking, record_gender, set_settings

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def booking():
    open_booking()


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_the_purge_deletes_welfare_rows_after_the_retention_and_audits_one_row_per_application():
    old, fresh = make_application(external(), (external(),)), make_application(external())
    assert (
        welfare.purge_due(today=date(2027, 2, 12) + timedelta(days=30)) == 0
    )  # the last night + 30 is not past
    removed = welfare.purge_due(today=date(2027, 2, 12) + timedelta(days=31))
    assert removed == 3 and not OccupantWelfare.objects.exists()
    rows = AuditLog.objects.filter(action="accommodation.welfare_purged")
    assert rows.count() == 2 and {r.target_id for r in rows} == {old.ref, fresh.ref}
    assert all(set(r.metadata) == {"rows", "retention_days"} for r in rows)
    assert welfare.purge_due(today=date(2030, 1, 1)) == 0  # nothing left


def test_nothing_is_purged_while_the_retention_period_is_unset():
    make_application(external())
    set_settings(intake_mode="CLOSED", welfare_retention_days=None)
    assert welfare.purge_due(today=date(2040, 1, 1)) == 0 and OccupantWelfare.objects.count() == 1


def run_verify() -> list[str]:
    return verify.problems()


def test_a_consistent_world_verifies_clean_and_the_command_says_ok():
    make_application(external(), (external(),))
    assert run_verify() == []
    out = StringIO()
    call_command("accommodation_verify", stdout=out)
    assert "accommodation_verify: OK" in out.getvalue()


def test_each_check_finds_its_planted_row():
    # 1: a missing occupant
    row = make_application(external(), (external(),))
    Occupant.objects.filter(application=row, position=2).update(position=2)
    from django.db import connection

    OccupantWelfare.objects.filter(occupant__application=row, occupant__position=2).delete()
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE accommodation_occupant DISABLE TRIGGER accommodation_occupant_no_delete")
        cursor.execute(
            "DELETE FROM accommodation_occupant WHERE application_id = %s AND position = 2", [row.pk]
        )
        cursor.execute("ALTER TABLE accommodation_occupant ENABLE TRIGGER accommodation_occupant_no_delete")
    assert any("occupants, expected 2" in p for p in run_verify())


def test_check_2_released_at_must_follow_the_state():
    row = make_application(external())
    Occupant.objects.filter(application=row).update(released_at=row.created_at)
    assert any("released_at disagrees" in p for p in run_verify())


def test_check_3_a_profile_gender_must_match_the_group():
    person = external()
    make_application(person)
    record_gender(person, "TEST_G2")
    assert any("profile gender differs" in p for p in run_verify())


def test_check_4_held_places_never_exceed_the_capacity():
    from django.db import connection

    make_application(external(), (external(), external()))
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute(
            "ALTER TABLE accommodation_genderoption DISABLE TRIGGER accommodation_option_limit_guard"
        )
        cursor.execute("UPDATE accommodation_genderoption SET capacity = 1 WHERE code = 'TEST_G1'")
        cursor.execute(
            "ALTER TABLE accommodation_genderoption ENABLE TRIGGER accommodation_option_limit_guard"
        )
    assert any("exceed the capacity" in p for p in run_verify())


def test_check_5_a_paid_state_needs_exactly_one_applied_payment():
    make_application(external(), state="PAID")
    problems = run_verify()
    assert any("0 applied success payments in state PAID" in p for p in problems)


def test_check_6_a_confirmed_application_needs_one_email_per_occupant_and_a_rejected_one_a_rejection():
    confirmed = make_application(external(), (external(),), state="CONFIRMED")
    assert any("0 confirmation emails for 2 occupants" in p for p in run_verify())
    EmailLog.objects.all().delete()
    rejected = make_application(external(), state="REJECTED")
    assert any(f"{rejected.ref}: no rejection email" in p for p in run_verify())
    assert confirmed.ref


def test_check_7_a_held_application_needs_its_welfare_rows():
    row = make_application(external())
    OccupantWelfare.objects.filter(occupant__application=row).delete()
    assert any("welfare rows" in p for p in run_verify())


def test_check_8_an_unswept_lapsed_hold_is_reported(monkeypatch):
    from apps.accommodation import clock

    make_application(external())
    real = clock.instant
    monkeypatch.setattr(clock, "instant", lambda: real() + timedelta(minutes=45))
    assert any("not swept" in p for p in run_verify())


def test_the_command_fails_with_the_problems_listed():
    row = make_application(external())
    Occupant.objects.filter(application=row).update(released_at=row.created_at)
    with pytest.raises(CommandError):
        call_command("accommodation_verify", stdout=StringIO())


@pytest.mark.srs("NFR-PRIV-3", scope="infrastructure")
def test_m4_an_access_note_is_capped_kept_apart_from_the_audit_and_purged_with_the_retention():
    """Security review M-4: a note is at most 120 characters, is not copied into the append-only audit, and is
    deleted once the welfare retention has passed."""
    from datetime import timedelta

    from django.utils import timezone

    from apps.accommodation.models import WelfareAccessNote
    from tests.access.helpers import signed_in
    from tests.accommodation.world import post, staff

    admin = signed_in(staff())
    row = make_application(external())
    url = f"/api/admin/accommodation/applications/{row.ref}/welfare"
    assert post(admin, url, {"purpose": "EMERGENCY", "note": "x" * 121}).status_code == 400
    assert post(admin, url, {"purpose": "EMERGENCY", "note": "x" * 120}).status_code == 200
    entry = AuditLog.objects.get(action="accommodation.welfare_viewed")
    assert "note" not in entry.metadata and "x" * 20 not in str(entry.metadata)
    assert post(admin, url, {"purpose": "EMERGENCY"}).status_code == 200  # no note: no note row
    assert WelfareAccessNote.objects.count() == 1
    WelfareAccessNote.objects.update(created_at=timezone.now() - timedelta(days=31))
    welfare.purge_due(today=date(2027, 2, 12))  # nothing else is due yet
    assert not WelfareAccessNote.objects.exists()
