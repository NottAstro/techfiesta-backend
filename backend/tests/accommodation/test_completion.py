"""Post-festival accommodation completion (4.13b WX-18; SRS §12.5)."""

from __future__ import annotations

from datetime import date, timedelta
from unittest import mock

import pytest
from django.utils import timezone

from apps.accommodation import completion, warden_export
from apps.accommodation.models import Application
from apps.accommodation.types import ApplicationState
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.festival.models import PlatformSettings
from tests.access.helpers import signed_in
from tests.accommodation.export_world import URL as EXPORT_URL
from tests.accommodation.export_world import confirmed, values, workbook
from tests.accommodation.world import external, make_application, open_booking, post, staff

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
COMPLETE_URL = "/api/admin/accommodation/complete"
REASON = "Festival ended and warden list verified."


@pytest.fixture(autouse=True)
def booking():
    open_booking()


@pytest.fixture
def admin():
    return signed_in(staff())


def _ist_today() -> date:
    return timezone.localdate(timezone.now())


def test_complete_requires_admin_before_body_is_parsed():
    anonymous_resp = staff()  # create at least one account
    assert anonymous_resp.pk is not None
    from tests.accounts.auth_api import Api

    anon = Api()
    import json

    assert anon.client.post(
        COMPLETE_URL, json.dumps({"reason": REASON}), content_type="application/json"
    ).status_code in (
        401,
        403,
    )
    for role in (
        Role.COIN_MANAGER,
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        Role.VOLUNTEER,
        Role.VENDOR,
    ):
        assert post(signed_in(staff(role)), COMPLETE_URL, {"reason": "x"}).status_code == 403
    assert post(signed_in(external()), COMPLETE_URL, {"reason": "x"}).status_code == 403


def test_complete_validates_reason_and_unknown_keys(admin):
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=_ist_today() - timedelta(days=3),
        festival_end_date=_ist_today() - timedelta(days=1),
    )
    bad_short = post(admin, COMPLETE_URL, {"reason": "abc"})
    assert bad_short.status_code == 400
    assert "reason" in bad_short.json()["errors"]

    multiline_ok = post(admin, COMPLETE_URL, {"reason": "Line one\nLine two"})
    assert multiline_ok.status_code == 200

    bad_extra = post(admin, COMPLETE_URL, {"reason": REASON, "extra": 1})
    assert bad_extra.status_code == 400
    assert bad_extra.json()["code"] == "VALIDATION_FAILED"


def test_complete_refuses_when_festival_end_unset_or_not_yet_ended(admin):
    PlatformSettings.objects.filter(pk=1).update(festival_start_date=None, festival_end_date=None)
    unset_resp = post(admin, COMPLETE_URL, {"reason": REASON})
    assert unset_resp.status_code == 409
    assert "festival" in unset_resp.json()["errors"]

    today = _ist_today()
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=today - timedelta(days=2), festival_end_date=today
    )
    same_day = post(admin, COMPLETE_URL, {"reason": REASON})
    assert same_day.status_code == 409
    assert "festival" in same_day.json()["errors"]

    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=today, festival_end_date=today + timedelta(days=2)
    )
    future = post(admin, COMPLETE_URL, {"reason": REASON})
    assert future.status_code == 409
    assert "festival" in future.json()["errors"]


def test_complete_batches_confirmed_leaves_paid_writes_audit_replays_and_stays_in_export(admin, monkeypatch):
    today = _ist_today()
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=today - timedelta(days=4),
        festival_end_date=today - timedelta(days=1),
    )
    confirmed_apps = [confirmed(external()) for _ in range(5)]
    paid_one = make_application(external(), state="PAID")
    paid_two = make_application(external(), state="PAID")
    submitted = make_application(external(), state="SUBMITTED")
    rejected = make_application(external(), state="REJECTED")
    expired = make_application(external(), state="EXPIRED")

    monkeypatch.setattr(completion, "BATCH_SIZE", 2)
    first = post(admin, COMPLETE_URL, {"reason": REASON})
    assert first.status_code == 200, first.content
    assert first.json() == {"ok": True, "completed": 5, "left_paid": 2}

    for app in confirmed_apps:
        refreshed = Application.objects.get(pk=app.pk)
        assert refreshed.state == ApplicationState.COMPLETED.value
        assert refreshed.completed_at is not None
        assert refreshed.group_no == app.group_no

    assert Application.objects.get(pk=paid_one.pk).state == ApplicationState.PAID.value
    assert Application.objects.get(pk=paid_two.pk).state == ApplicationState.PAID.value
    assert Application.objects.get(pk=submitted.pk).state == ApplicationState.SUBMITTED.value
    assert Application.objects.get(pk=rejected.pk).state == ApplicationState.REJECTED.value
    assert Application.objects.get(pk=expired.pk).state == ApplicationState.EXPIRED.value

    audits = list(
        AuditLog.objects.filter(action="accommodation.completed").order_by("target_id", "created_at")
    )
    assert len(audits) == 5
    batches = sorted(row.metadata["batch"] for row in audits)
    assert batches == [1, 1, 2, 2, 3]
    for row in audits:
        assert row.reason == REASON
        assert row.previous_status == "CONFIRMED"
        assert row.new_status == "COMPLETED"
        assert row.target_type == "accommodation_application"

    replay = post(admin, COMPLETE_URL, {"reason": "Idempotent replay check"})
    assert replay.status_code == 200
    assert replay.json() == {"ok": True, "completed": 0, "left_paid": 2}
    assert AuditLog.objects.filter(action="accommodation.completed").count() == 5

    # Export after COMPLETED still includes all COMPLETED applications (B-1)
    exported = post(admin, EXPORT_URL, {"scope": "FULL", "reason": "Post-festival export check"})
    assert exported.status_code == 200, exported.content
    sheet_rows = values(workbook(exported.content)[warden_export.SHEET_ROWS])[1:]
    exported_refs = {row[0] for row in sheet_rows}
    assert exported_refs == {app.ref for app in confirmed_apps}


def test_complete_lock_timeout_returns_503(admin, monkeypatch):
    from django.db import OperationalError

    today = _ist_today()
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=today - timedelta(days=2),
        festival_end_date=today - timedelta(days=1),
    )
    confirmed(external())
    monkeypatch.setattr(
        completion, "retry_on_conflict", mock.Mock(side_effect=OperationalError("lock timeout"))
    )
    resp = post(admin, COMPLETE_URL, {"reason": REASON})
    assert resp.status_code == 503
