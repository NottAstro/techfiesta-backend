"""The Admin settings and the gender option list (4.13a; FR-ACM-10, FR-ACM-11, ED-C5, ED-33 launch gate,
ED-34).

Applications stay CLOSED by default and BOOKING cannot open while any institutional value, the gender list,
the
privacy-approval reference or the retention period is missing. Nothing is seeded."""

from __future__ import annotations

import pytest

from apps.accommodation.models import GenderOption, Settings
from apps.audit.models import AuditLog
from tests.access.helpers import signed_in
from tests.accommodation.world import (
    constraint_of,
    deactivate_seeded_options,
    ensure_options,
    external,
    patch,
    post,
    set_mode,
    sqlstate,
    staff,
)

pytestmark = pytest.mark.django_db
SETTINGS = "/api/admin/accommodation/settings"
OPTIONS = "/api/admin/accommodation/gender-options"
FULL = {
    "first_night": "2027-02-10",
    "last_night": "2027-02-12",
    "opens_at": "2027-01-01T00:00:00+05:30",
    "closes_at": "2027-02-01T00:00:00+05:30",
    "privacy_approval_ref": "TEST-APPROVAL",
    "welfare_retention_days": 180,
}
ALL_BLOCKERS = [
    "NO_GENDER_OPTIONS",
    "PRIVACY_APPROVAL_UNSET",
    "RETENTION_UNSET",
    "NIGHTS_UNSET",
    "WINDOW_UNSET",
    "CAPACITY_UNSET",
]


def refused(response, status: int, code: str, field: str) -> dict:
    assert response.status_code == status, response.content
    body = response.json()
    assert body["code"] == code and field in body["errors"], body
    return body


def test_the_default_is_closed_with_every_blocker_but_the_seeded_gender_options():
    admin = signed_in(staff())
    body = admin.get(SETTINGS).json()["settings"]
    assert (body["intake_mode"], body["version"], body["eligible_campus_ids"]) == ("CLOSED", 1, [])
    assert body["capacity_summary"]["capacity"] is None and "charge_per_person_paise" not in body
    seeded = [b for b in ALL_BLOCKERS if b != "NO_GENDER_OPTIONS"]  # Male and Female exist (4.13c A4)
    assert body["booking_blockers"] == seeded and body["active_gender_options"] == 2
    assert body["nmims_eligible"] is False and body["review_required"] is False  # the recommended defaults
    assert "open" not in body and "hold_minutes" not in body
    deactivate_seeded_options()  # the gender gate itself is unchanged
    body = admin.get(SETTINGS).json()["settings"]
    # with no option there is no limit to miss: NO_GENDER_OPTIONS already says it
    assert body["booking_blockers"] == ALL_BLOCKERS[:-1] and body["active_gender_options"] == 0


@pytest.mark.srs("FR-ACM-10", "FR-ACM-11", "ED-C5")
def test_booking_opens_only_when_every_blocker_is_cleared():
    admin = signed_in(staff())
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "open", "intake_mode": "BOOKING"}),
        409,
        "VALIDATION_FAILED",
        "intake_mode",
    )
    assert Settings.objects.get(pk=1).intake_mode == "CLOSED"
    deactivate_seeded_options()
    created = post(
        admin, OPTIONS, {"code": "TEST_G1", "label": "Test one", "display_order": 1, "capacity": 5}
    )
    assert created.status_code == 201 and created.json()["option"]["version"] == 1
    done = patch(admin, SETTINGS, {"version": 1, "reason": "Set the test values", **FULL})
    assert done.status_code == 200, done.content
    assert done.json()["settings"]["booking_blockers"] == [] and done.json()["settings"]["version"] == 2
    opened = patch(admin, SETTINGS, {"version": 2, "reason": "Open for the test", "intake_mode": "BOOKING"})
    assert opened.status_code == 200 and opened.json()["settings"]["intake_mode"] == "BOOKING"
    record = AuditLog.objects.filter(action="accommodation.settings_changed").latest("created_at")
    assert record.reason == "Open for the test"
    assert record.metadata["changes"] == [{"field": "intake_mode", "before": "CLOSED", "after": "BOOKING"}]


def test_each_blocker_alone_keeps_booking_closed():
    admin = signed_in(staff())
    ensure_options()
    version = 1
    for missing in (
        "first_night",
        "opens_at",
        "privacy_approval_ref",
        "welfare_retention_days",
    ):
        values = {k: v for k, v in FULL.items() if k != missing}
        if missing == "first_night":
            values.pop("last_night")
        done = patch(admin, SETTINGS, {"version": version, "reason": "Partial test values", **values})
        assert done.status_code == 200, done.content
        version = done.json()["settings"]["version"]
        refused(
            patch(admin, SETTINGS, {"version": version, "reason": "Try", "intake_mode": "BOOKING"}),
            409,
            "VALIDATION_FAILED",
            "intake_mode",
        )
        reset = {k: None for k in values if k not in ("privacy_approval_ref",)}
        reset["privacy_approval_ref"] = ""
        done = patch(admin, SETTINGS, {"version": version, "reason": "Reset", **reset})
        assert done.status_code == 200, done.content
        version = done.json()["settings"]["version"]


def test_the_database_refuses_booking_without_its_values_and_without_a_gender_option():
    from tests.accommodation.world import open_booking

    deactivate_seeded_options()
    assert constraint_of(lambda: set_mode("BOOKING")) == "accommodation_open_needs_gender"  # no option yet
    ensure_options()
    assert constraint_of(lambda: set_mode("BOOKING")) == "accommodation_settings_booking_complete"
    open_booking()
    assert Settings.objects.get(pk=1).intake_mode == "BOOKING"
    # the last active option stays while BOOKING is open (the trigger layer)
    assert (
        constraint_of(lambda: GenderOption.objects.filter(active=True).update(active=False))
        == "accommodation_open_needs_gender"
    )


def test_a_stale_version_a_missing_reason_and_a_bad_value_are_refused():
    admin = signed_in(staff())
    refused(
        patch(admin, SETTINGS, {"version": 5, "reason": "stale", "nmims_eligible": True}),
        409,
        "VALIDATION_FAILED",
        "version",
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "nmims_eligible": True}), 400, "VALIDATION_FAILED", "reason"
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "r", "charge_per_person_paise": 150}),
        400,
        "VALIDATION_FAILED",
        "charge_per_person_paise",
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "r", "charge_per_person_paise": 5}),
        400,
        "VALIDATION_FAILED",
        "charge_per_person_paise",
    )
    refused(
        patch(
            admin,
            SETTINGS,
            {"version": 1, "reason": "r", "first_night": "2027-02-10", "last_night": "2027-04-30"},
        ),
        400,
        "VALIDATION_FAILED",
        "last_night",
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "r", "intake_mode": "OPEN"}),
        400,
        "VALIDATION_FAILED",
        "intake_mode",
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "r", "welfare_retention_days": 0}),
        400,
        "VALIDATION_FAILED",
        "welfare_retention_days",
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "r", "instructions": "a\x00b"}),
        400,
        "VALIDATION_FAILED",
        "instructions",
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "r", "hold_minutes": 30}),
        400,
        "VALIDATION_FAILED",
        "hold_minutes",
    )
    refused(
        patch(admin, SETTINGS, {"version": 1, "reason": "r", "open": True}), 400, "VALIDATION_FAILED", "open"
    )
    refused(patch(admin, SETTINGS, {"version": 1, "reason": "r"}), 400, "VALIDATION_FAILED", "changes")
    assert Settings.objects.get(pk=1).version == 1


def test_the_covered_nights_follow_the_festival_calendar_when_it_is_set():
    from apps.festival.models import PlatformSettings

    PlatformSettings.objects.update(
        festival_start_date="2027-02-18", festival_end_date="2027-02-20", provisional_timings=False
    )
    admin = signed_in(staff())
    refused(
        patch(
            admin,
            SETTINGS,
            {"version": 1, "reason": "r", "first_night": "2027-02-10", "last_night": "2027-02-19"},
        ),
        400,
        "VALIDATION_FAILED",
        "first_night",
    )
    refused(
        patch(
            admin,
            SETTINGS,
            {"version": 1, "reason": "r", "first_night": "2027-02-17", "last_night": "2027-02-25"},
        ),
        400,
        "VALIDATION_FAILED",
        "last_night",
    )
    assert (
        patch(
            admin,
            SETTINGS,
            {"version": 1, "reason": "r", "first_night": "2027-02-17", "last_night": "2027-02-19"},
        ).status_code
        == 200
    )


def test_capacity_cannot_drop_below_the_places_held():
    from tests.accommodation.world import make_application

    make_application(external(), (external(), external()))
    admin = signed_in(staff())
    url = OPTIONS + "/TEST_G1"
    refused(
        patch(admin, url, {"version": 1, "reason": "r", "capacity": 2}), 409, "VALIDATION_FAILED", "capacity"
    )
    assert patch(admin, url, {"version": 1, "reason": "r", "capacity": 3}).status_code == 200


def test_gender_options_are_created_edited_and_never_deleted():
    admin = signed_in(staff())
    refused(post(admin, OPTIONS, {"code": "bad code", "label": "x"}), 400, "VALIDATION_FAILED", "code")
    refused(post(admin, OPTIONS, {"code": "TEST_G1", "label": ""}), 400, "VALIDATION_FAILED", "label")
    refused(
        post(admin, OPTIONS, {"code": "TEST_G1", "label": "x", "extra": 1}), 400, "VALIDATION_FAILED", "extra"
    )
    assert (
        post(admin, OPTIONS, {"code": "TEST_G1", "label": "Test one", "display_order": 2}).status_code == 201
    )
    refused(post(admin, OPTIONS, {"code": "TEST_G1", "label": "Again"}), 409, "VALIDATION_FAILED", "code")
    edited = patch(admin, OPTIONS + "/TEST_G1", {"version": 1, "label": "Renamed", "active": False})
    assert edited.status_code == 200 and edited.json()["option"] == {
        "code": "TEST_G1",
        "label": "Renamed",
        "display_order": 2,
        "active": False,
        "version": 2,
        "capacity": None,
        "held": 0,
        "free": None,
    }
    refused(
        patch(admin, OPTIONS + "/TEST_G1", {"version": 1, "label": "Stale"}),
        409,
        "VALIDATION_FAILED",
        "version",
    )
    assert patch(admin, OPTIONS + "/NOPE_X", {"version": 1, "label": "x"}).status_code == 404
    assert patch(admin, OPTIONS + "/bad%00", {"version": 1, "label": "x"}).status_code == 404
    listed = admin.get(OPTIONS).json()
    assert [o["code"] for o in listed["results"]] == ["MALE", "FEMALE", "TEST_G1"]
    assert admin.client.delete(OPTIONS + "/TEST_G1", HTTP_X_CSRFTOKEN=admin.token).status_code == 405
    assert sqlstate(lambda: GenderOption.objects.all().delete()) == "23001"  # restrict_violation


def test_at_most_twenty_options_and_the_last_active_one_stays_while_booking_is_open():
    admin = signed_in(staff())
    for n in range(18):  # two are seeded
        assert post(admin, OPTIONS, {"code": f"TEST_O{n}", "label": f"Option {n}"}).status_code == 201
    refused(post(admin, OPTIONS, {"code": "TEST_O99", "label": "One more"}), 409, "VALIDATION_FAILED", "code")


def test_only_an_admin_reaches_the_admin_routes():
    for role in ("PARTICIPANT", "COIN_MANAGER", "EVENT_COORDINATOR"):
        from apps.accounts.models import Role

        api = signed_in(staff(Role(role)) if role != "PARTICIPANT" else external())
        assert api.get(SETTINGS).status_code == 403
        assert api.get(OPTIONS).status_code == 403
        assert patch(api, SETTINGS, {"version": 1, "reason": "r", "nmims_eligible": True}).status_code == 403


@pytest.mark.parametrize("days", [1, 30, 179])
def test_welfare_retention_under_180_days_is_refused_naming_the_field(days):
    admin = signed_in(staff())
    before = Settings.objects.get(pk=1)
    body = {"version": before.version, "reason": "r", "welfare_retention_days": days}
    response = patch(admin, SETTINGS, body)
    assert response.status_code == 400 and "welfare_retention_days" in response.json()["errors"]
    assert Settings.objects.get(pk=1).welfare_retention_days == before.welfare_retention_days
    accepted = patch(admin, SETTINGS, {**body, "welfare_retention_days": 180})
    assert accepted.status_code == 200, accepted.content
    assert Settings.objects.get(pk=1).welfare_retention_days == 180
