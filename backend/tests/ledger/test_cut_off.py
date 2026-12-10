"""FR-TOP-17, 19, 19a, 19b, 19c, 20a, 21 / AT-TOP-11, 11a (infrastructure), 11b, 11c (plan 5.6, OQ-3,
SD-114 (2)).

Only `coin_expiry_at` decides (FR-TOP-19): the festival end date has no effect. After the cut-off every NEW
participant spend is refused; a hold placed before it may still settle or be released, and staff corrections
still apply."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings
from django.utils import timezone

from apps.accounts.models import Role
from apps.festival.models import PlatformSettings
from apps.ledger import clock
from apps.ledger.errors import LedgerRefusal, Refusal
from apps.ledger.types import EntryType, HoldKind
from tests.ledger.helpers import (
    Actor,
    cid,
    credit,
    hold,
    make_participant,
    make_staff,
    posting,
    seconds_from_now,
    set_coin_expiry,
    src,
    state_of,
)

pytestmark = pytest.mark.django_db


def _spend(a, what):
    with posting([a]) as session:
        if what == "fee":
            return session.debit(
                participant=a.pk,
                type=EntryType.CHALLENGE_ACCEPT_FEE,
                amount=1,
                source=src(),
                correlation_id=cid(),
            )
        return session.hold(
            participant=a.pk, kind=HoldKind.REDEMPTION, amount=1, source=src(), correlation_id=cid()
        )


@pytest.mark.srs("FR-TOP-19", "FR-TOP-19b", "AT-TOP-11", scope="infrastructure")
def test_a_festival_that_ended_yesterday_does_not_stop_spending_while_no_expiry_is_set():
    """FR-TOP-19: the festival end date is not the cut-off. Mutation (expected, not yet run): reading
    festival_end_date in the engine closes spending here."""
    yesterday = timezone.localdate() - timedelta(days=1)
    PlatformSettings.objects.filter(pk=1).update(
        festival_start_date=yesterday - timedelta(days=2), festival_end_date=yesterday
    )
    a = make_participant()
    credit(a, 10)
    assert _spend(a, "hold").amount == 1
    set_coin_expiry(seconds_from_now(3600))
    assert _spend(a, "fee").amount == 1  # an expiry in the future leaves spending open


@pytest.mark.srs("FR-TOP-19", "FR-TOP-19c", "AT-TOP-11", "AT-TOP-11a", scope="infrastructure")
@pytest.mark.parametrize("what", ["fee", "hold"])
def test_once_the_expiry_has_passed_a_new_spend_is_refused(what):
    """Mutation (expected, not yet run): comparing `>` instead of `>=` at the boundary (next test)."""
    a = make_participant()
    credit(a, 10)
    set_coin_expiry(seconds_from_now(-1))
    with pytest.raises(LedgerRefusal) as refused:
        _spend(a, what)
    assert refused.value.reason == Refusal.COIN_SPENDING_CLOSED
    assert state_of(a) == (10, 0, 1)


@pytest.mark.srs("FR-TOP-19c", "FR-TOP-17", scope="infrastructure")
def test_the_boundary_is_closed_at_the_expiry_instant_and_open_a_minute_before(monkeypatch):
    a = make_participant()
    credit(a, 10)
    instant = timezone.now()
    monkeypatch.setattr(clock, "posting_instant", lambda: instant)
    set_coin_expiry(instant)  # instant >= expiry is closed
    with pytest.raises(LedgerRefusal) as refused:
        _spend(a, "fee")
    assert refused.value.reason == Refusal.COIN_SPENDING_CLOSED
    set_coin_expiry(instant + timedelta(seconds=60))
    assert _spend(a, "fee").amount == 1


@pytest.mark.srs("FR-TOP-19c", "AT-TOP-11a", scope="infrastructure")
def test_after_the_cut_off_a_prior_hold_settles_and_releases_and_staff_corrections_apply():
    """SD-114 (2). Mutation (expected, not yet run): applying the cut-off to settlement refuses the first
    call."""
    a = make_participant()
    credit(a, 100)
    to_settle, to_release = hold(a, 10, HoldKind.REDEMPTION), hold(a, 10, HoldKind.PREDICTION)
    set_coin_expiry(seconds_from_now(-1))
    manager = Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})
    with posting([a], manager) as session:
        settled = session.settle(hold_id=to_settle.id, correlation_id=cid())
        released = session.release(hold_id=to_release.id, correlation_id=cid())
        debit = session.debit(
            participant=a.pk,
            type=EntryType.MANUAL_DEBIT,
            amount=5,
            source=src(),
            correlation_id=cid(),
            reason="Correction",
        )
        reversal = session.reverse(entry_id=debit.id, correlation_id=cid(), reason="Undone")
    assert (settled.type, released.type) == ("REDEMPTION_DEBIT", "PREDICTION_RETURN")
    assert reversal.balance_effect == 5 and state_of(a)[:2] == (90, 0)  # 100 - 10 settled - 5 + 5


@pytest.mark.srs("FR-TOP-19b", "FR-TOP-20", "AT-TOP-11c", scope="infrastructure")
def test_extending_or_clearing_the_expiry_reopens_spending():
    a = make_participant()
    credit(a, 10)
    set_coin_expiry(seconds_from_now(-60))
    with pytest.raises(LedgerRefusal):
        _spend(a, "fee")
    set_coin_expiry(seconds_from_now(3600))
    assert _spend(a, "fee").amount == 1
    set_coin_expiry(seconds_from_now(-60))
    with pytest.raises(LedgerRefusal):
        _spend(a, "hold")
    set_coin_expiry(None)
    assert _spend(a, "hold").amount == 1


@pytest.mark.srs("FR-TOP-19", scope="infrastructure")
def test_nothing_in_the_ledger_app_reads_the_festival_dates():
    """FR-TOP-19: the cut-off is `coin_expiry_at` alone. A guard on the source text."""
    root = Path(settings.BASE_DIR) / "apps" / "ledger"
    offenders = [
        path.name
        for path in root.rglob("*.py")
        if "migrations" not in path.parts
        and any(
            name in path.read_text(encoding="utf-8") for name in ("festival_start_date", "festival_end_date")
        )
    ]
    assert offenders == []
