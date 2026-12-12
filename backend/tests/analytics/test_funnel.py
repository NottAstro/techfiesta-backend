"""T-8 (FR-ANL-5, 6; AN-9; AT-ANL-01 Partial): stages and drop-off on seeded states."""

from __future__ import annotations

import pytest

from apps.registrations.models import Registration
from tests.analytics.world import admin_api, fetch
from tests.registrations.helpers import make_event, make_participant, set_confirmed

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def stage(body, key):
    return next(s for s in body["events"][0]["stages"] if s["key"] == key)["count"]


@pytest.mark.srs("FR-ANL-5", "FR-ANL-6", "AT-ANL-01", scope="infrastructure")
def test_stage_counts_and_drop_off_with_void_counted_as_registered():
    event = make_event()
    for _ in range(4):
        set_confirmed(make_participant(), event)
    Registration.objects.filter(event=event).order_by("id")[:1]
    first = Registration.objects.filter(event=event).order_by("id").first()
    Registration.objects.filter(pk=first.pk).update(state="CHECKED_IN")
    voided = set_confirmed(make_participant(), event)
    Registration.objects.filter(pk=voided.pk).update(
        state="VOID", is_paid=False, paid_at=None, voided_at=voided.created_at, void_reason="ORDER_EXPIRED"
    )
    body = fetch(admin_api(), "funnel", event=event.ref)
    assert [stage(body, k) for k in ("registered", "paid", "confirmed", "checked_in")] == [5, 4, 4, 1]
    drops = {d["from"]: d for d in body["events"][0]["drop_off"]}
    assert (drops["registered"]["count"], drops["registered"]["percent"]) == (1, 20.0)
    assert (drops["confirmed"]["count"], drops["confirmed"]["percent"]) == (3, 75.0)
    flags = {s["key"]: s["available"] for s in body["events"][0]["stages"]}
    assert flags["registered"] is True and flags["checked_in"] is False  # no attendance module yet


def test_a_zero_denominator_gives_null_never_an_error_and_unknown_events_are_404():
    event = make_event()
    body = fetch(admin_api(), "funnel", event=event.ref)
    assert all(d["percent"] is None and d["count"] == 0 for d in body["events"][0]["drop_off"])
    api = admin_api()
    assert api.client.get("/api/admin/analytics/funnel", {"event": "EV-ZZZZZZZZ"}).status_code == 404
    assert api.client.get("/api/admin/analytics/funnel", {"event": "bad"}).status_code == 400
    assert len(fetch(api, "funnel")["events"]) >= 1
