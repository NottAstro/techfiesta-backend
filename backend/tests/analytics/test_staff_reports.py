"""T-9, T-15 (FR-ANL-8, 11, 15; AN-10): staff activity, Coin Manager reports and the existing history."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from apps.accounts.models import Role
from apps.analytics.reports import common
from apps.audit.models import AuditLog
from apps.ledger.types import EntryType
from tests.analytics.world import admin_api, fetch
from tests.ledger.correction_helpers import adjust, admin, approve, manager, reject, set_threshold
from tests.ledger.helpers import credit, make_participant

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]


def test_window_rules_asia_kolkata_inclusive_at_most_31_days_default_seven():
    w = common.window_from({"from": "2026-12-01", "to": "2026-12-03"})
    assert w.start.isoformat() == "2026-12-01T00:00:00+05:30"
    assert w.end.isoformat() == "2026-12-04T00:00:00+05:30"
    d = common.window_from({}, today=date(2026, 12, 12))
    assert (d.first, d.last) == (date(2026, 12, 6), date(2026, 12, 12))
    assert common.window_from({"from": "2026-12-01", "to": "2026-12-31"}).last == date(2026, 12, 31)
    api = admin_api()
    for query in (
        {"from": "2026-12-01", "to": "2027-01-15"},
        {"from": "bad"},
        {"from": "2026-12-05", "to": "2026-12-01"},
    ):
        assert api.client.get("/api/admin/analytics/staff-activity", query).status_code == 400


@pytest.mark.srs("FR-ANL-8", scope="infrastructure")
def test_staff_activity_counts_actions_per_staff_member_and_excludes_participants():
    cm = manager()
    p = make_participant()
    credit(p, 100, EntryType.TOPUP_CREDIT)
    adjust(cm, p, amount=10)
    adjust(cm, p, amount=11)
    from tests.ledger.helpers import make_staff

    AuditLog.objects.filter(actor=cm).count()
    api = admin_api()
    body = fetch(api, "staff-activity")
    mine = next(r for r in body["results"] if r["actor"]["id"] == cm.pk)
    assert mine["actor"]["role"] == Role.COIN_MANAGER and mine["total"] == sum(
        a["count"] for a in mine["actions"]
    )
    assert all(r["actor"]["role"] != Role.PARTICIPANT for r in body["results"])
    assert p.pk not in {r["actor"]["id"] for r in body["results"]}
    other = fetch(api, "staff-activity", actor=cm.pk)
    assert [r["actor"]["id"] for r in other["results"]] == [cm.pk]
    old = (date.today() - timedelta(days=60)).isoformat()
    assert fetch(api, "staff-activity", **{"from": old, "to": old})["results"] == []
    del make_staff


@pytest.mark.srs("FR-ANL-11", scope="infrastructure")
def test_coin_manager_report_totals_match_the_seeded_requests():
    boss, cm = admin(), manager()
    set_threshold(boss, 100)
    p = make_participant()
    credit(p, 1000, EntryType.TOPUP_CREDIT)
    adjust(cm, p, kind="MANUAL_CREDIT", amount=40)  # below the threshold: applied
    adjust(cm, p, kind="MANUAL_DEBIT", amount=30)
    granted = adjust(cm, p, kind="MANUAL_CREDIT", amount=500)  # needs approval
    refused = adjust(cm, p, kind="MANUAL_CREDIT", amount=600)
    adjust(cm, p, kind="MANUAL_CREDIT", amount=700)  # stays pending
    approve(boss, granted)
    reject(boss, refused)
    body = fetch(admin_api(), "coin-managers")
    (row,) = [r for r in body["coin_managers"] if r["actor"]["id"] == cm.pk]
    assert row["manual_credit"] == {"count": 2, "value": 540}
    assert row["manual_debit"] == {"count": 1, "value": 30}
    assert (
        row["approvals_requested"],
        row["approvals_granted"],
        row["approvals_refused"],
        row["pending"],
    ) == (3, 1, 1, 1)
    decision = next(d for d in body["decisions"] if d["actor"]["id"] == boss.pk)
    assert (decision["granted"], decision["refused"]) == (1, 1)
    assert body["admins"] == []


@pytest.mark.srs("FR-ANL-15", scope="infrastructure")
def test_the_staff_history_has_every_field_fr_anl_15_names():
    from tests.access.helpers import signed_in

    boss = admin()
    p = make_participant()
    credit(p, 100, EntryType.TOPUP_CREDIT)
    api = signed_in(boss)
    body = api.client.get(f"/api/admin/coins/participants/{p.unique_user_id}/history").json()
    row = body["results"][0]
    for field in (
        "transaction_id",
        "type",
        "amount",
        "balance_after",
        "reason",
        "actor",
        "linked_transaction_id",
    ):
        assert field in row
