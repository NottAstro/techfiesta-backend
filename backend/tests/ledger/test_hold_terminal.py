"""FR-LDG-20 (infrastructure): every hold kind has a terminal path, and after a job run no due REDEMPTION
hold is
left ACTIVE (within the batch limit). The holds report itself is 4.4b's."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.ledger import clock, tasks
from apps.ledger.models import Hold
from apps.ledger.types import HoldKind
from tests.ledger.helpers import cid, credit, hold, make_participant, posting

pytestmark = pytest.mark.django_db


@pytest.mark.srs("FR-LDG-20", scope="infrastructure")
@pytest.mark.parametrize("kind", list(HoldKind))
def test_every_hold_kind_ends_by_settlement_or_release(kind):
    a = make_participant()
    credit(a, 100)
    for what in ("settle", "release"):
        placed = hold(a, 10, kind)
        with posting([a]) as session:
            getattr(session, what)(hold_id=placed.id, correlation_id=cid())
        assert Hold.objects.get(pk=placed.id).state == ("SETTLED" if what == "settle" else "RELEASED")


@pytest.mark.srs("FR-LDG-20", scope="infrastructure")
def test_after_a_run_no_due_redemption_hold_is_left_active(monkeypatch):
    a = make_participant()
    credit(a, 100)
    past = timezone.now() - timedelta(minutes=90)
    with monkeypatch.context() as patched:
        patched.setattr(clock, "posting_instant", lambda: past)
        for _ in range(3):
            hold(a, 10, HoldKind.REDEMPTION)
    assert tasks.release_expired_holds() == 3
    assert not Hold.objects.filter(kind="REDEMPTION", state="ACTIVE", expires_at__lte=timezone.now()).exists()
