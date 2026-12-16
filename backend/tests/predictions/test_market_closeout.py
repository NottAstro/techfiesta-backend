"""4.14b2: AT-PRD-17 end to end, the active-holds report and the close-out report together."""

from __future__ import annotations

import uuid

import pytest

from apps.accounts.models import Role
from apps.reconciliation import closeout
from tests.festival.fest_helpers import make_account
from tests.predictions.helpers import close, funded, make_event, new_market, stake, void
from tests.reconciliation.helpers import signed_in

pytestmark = pytest.mark.django_db


@pytest.mark.srs("AT-PRD-17", "FR-LDG-19a")
def test_a_market_never_settled_is_in_both_reports_until_it_is_voided():
    who = make_account(Role.ADMIN)
    market = new_market(who, make_event())
    stake(funded(100), market, 1, 30)
    close(who, market)

    def reports() -> tuple[bool, list[str]]:
        held = signed_in(who).get("/api/admin/analytics/holds")
        assert held.status_code == 200, held.content
        report = closeout.preview(actor=who, correlation_id=uuid.uuid4())["report"]
        [check] = [c for c in report["checks"] if c["id"] == "L-3"]
        return market.ref.encode() in held.content, check["refs"]

    assert reports() == (True, [market.ref])
    void(who, market)
    assert reports() == (False, [])
