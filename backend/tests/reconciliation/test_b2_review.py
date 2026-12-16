# ruff: noqa: S101  (test assertions)
"""4.14b2 review fixes: rules over immutable history must not use current state (H-1), and the close-out
checks X-1 and V-1 (M-1, M-2, L-2)."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from apps.accommodation import verify as accommodation_verify
from apps.accommodation import welfare
from apps.accounts.models import Role
from apps.accounts.services import staff_accounts
from apps.attendance import verify as attendance_verify
from apps.reconciliation import checks, closeout, vendors
from apps.reconciliation.types import CheckStatus
from apps.redemption.services import settlement
from tests.accommodation.world import external, make_application, open_booking
from tests.attendance.helpers import Desk, confirmed_in, live_event, staff_member
from tests.ledger.expiry_helpers import apply, cohort
from tests.ledger.helpers import make_staff
from tests.reconciliation.helpers import BASE, admin, post, signed_in
from tests.reconciliation.test_b2_checks import reverse_after_handover, set_expiry
from tests.redemption.world import make_scene, make_world

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.srs("FR-ANL-20", scope="infrastructure"),
]


def test_h1_a_later_role_change_does_not_break_an_earlier_check_in():
    event = live_event()
    staff = staff_member(Role.VOLUNTEER, event)
    _, registration = confirmed_in(event)
    Desk(staff, event).scan(registration)
    assert attendance_verify.problems() == []
    staff_accounts.change_role(
        staff.pk, role=Role.COIN_MANAGER, reason="Moved to the coin desk", actor=admin(), source_address=None
    )
    assert attendance_verify.problems() == []


def test_h1_a_welfare_purge_already_done_is_not_a_missing_row():
    """The retention setting is current state: raising it after a purge must not turn the purge into a
    defect."""
    open_booking()
    make_application(external(), (external(),))
    assert welfare.purge_due(today=date(2027, 2, 12) + timedelta(days=31)) == 2
    assert accommodation_verify.problems() == []


def test_m1_a_running_expiry_blocks_even_when_no_global_expiry_time_is_set():
    make_world(price=70)
    set_expiry(None)
    actor = make_staff(Role.ADMIN)
    run = apply(actor, cohort(actor, participant_type="NMIMS")).run
    result = checks.evaluate("X-1")
    assert result.status == CheckStatus.FAIL and result.code == "SWEEP_RUNNING" and run.ref in result.refs


def test_m2_every_figure_of_a_vendor_row_changes_its_fingerprint():
    reverse_after_handover(make_scene(price=70, stock=10, funds=500))
    [row] = settlement.reconcile(divergent=True)["results"]
    figures = [name for name, value in row.items() if type(value) is int]
    assert {"coins_redeemed", "redemptions_completed", "written_off_units", "corrected_up_units"} <= set(
        figures
    )
    before = vendors.fingerprint(row)
    unchanged = [name for name in figures if vendors.fingerprint({**row, name: row[name] + 1}) == before]
    assert unchanged == []


def test_l2_a_failing_vendor_read_is_a_v1_fail_and_the_close_out_still_answers(monkeypatch):
    def boom():
        raise RuntimeError("secret detail")

    client = signed_in(admin())
    only = tuple(entry for entry in checks.REGISTRY if entry[0] == "V-1")
    monkeypatch.setattr(checks, "REGISTRY", only)
    sha = post(client, f"{BASE}/closeout/preview").json()["report_sha256"]
    body = {"reason": "Closing the festival", "confirm": "CLOSE RECONCILIATION", "report_sha256": sha}
    assert post(client, f"{BASE}/closeout/close", body).status_code == 201
    monkeypatch.setattr(vendors, "_read", boom)
    response = post(client, f"{BASE}/closeout/preview")
    assert response.status_code == 200 and b"secret" not in response.content
    [check] = response.json()["checks"]
    assert check["status"] == "FAIL" and check["code"] == "CHECK_RAISED"
    assert [(d["id"], d["now"]) for d in closeout.drift() if d["kind"] == "CHECK"] == [("V-1", "FAIL")]
