# ruff: noqa: E501, S101
"""Slice 4.7b2: participant dashboard `for_my_events` flag and `?mine=` filter."""

from __future__ import annotations

import pytest

from apps.events.models import RegisterableEvent
from tests.content.announcement_helpers import DASHBOARD_URL, client_for, make_announcement, refused
from tests.content.conftest import advance, create_event, ready_fields
from tests.content.test_at_cnt_02_event_email import _reg
from tests.festival.fest_helpers import make_account

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def _pub(event_client) -> RegisterableEvent:
    body = create_event(event_client, **ready_fields())
    advance(event_client, body, "PUBLISHED")
    return RegisterableEvent.objects.get(pk=body["id"])


@pytest.mark.srs("FR-CNT-8", "FR-CNT-9")
def test_dashboard_for_my_events_and_mine_filter_follow_callers_confirmed_and_checked_in_events(event_client):
    ev_conf = _pub(event_client)
    ev_checked = _pub(event_client)
    ev_void = _pub(event_client)
    ev_other = _pub(event_client)

    me = make_account("PARTICIPANT")
    stranger = make_account("PARTICIPANT")
    _reg(me, ev_conf, state="CONFIRMED")
    _reg(me, ev_checked, state="CHECKED_IN")
    _reg(me, ev_void, state="VOID", paid=False)
    _reg(stranger, ev_other, state="CONFIRMED")

    ann_global = make_announcement(title="All")
    ann_conf = make_announcement(title="Mine conf", event=ev_conf)
    ann_checked = make_announcement(title="Mine checked", event=ev_checked)
    ann_void = make_announcement(title="Voided", event=ev_void)
    ann_other = make_announcement(title="Other", event=ev_other)

    client = client_for(me)
    all_rows = client.get(DASHBOARD_URL).json()["results"]
    by_id = {row["id"]: row for row in all_rows}
    assert set(by_id) == {ann_global.ref, ann_conf.ref, ann_checked.ref, ann_void.ref, ann_other.ref}
    assert by_id[ann_global.ref]["for_my_events"] is False
    assert by_id[ann_conf.ref]["for_my_events"] is True
    assert by_id[ann_checked.ref]["for_my_events"] is True
    assert by_id[ann_void.ref]["for_my_events"] is False
    assert by_id[ann_other.ref]["for_my_events"] is False

    mine_rows = client.get(f"{DASHBOARD_URL}?mine=true").json()["results"]
    assert {r["id"] for r in mine_rows} == {ann_conf.ref, ann_checked.ref}
    assert all(r["for_my_events"] is True for r in mine_rows)

    false_rows = client.get(f"{DASHBOARD_URL}?mine=false").json()["results"]
    assert {r["id"] for r in false_rows} == set(by_id)

    for bad in ("1", "yes", "", "true%00"):
        err = refused(client.get(f"{DASHBOARD_URL}?mine={bad}"))["errors"]
        assert "mine" in err
