# ruff: noqa: S101, S608  (test assertions; fixed SQL text)
"""The Admin extending the global coin expiry while the scheduled sweep is running, on real worker
connections that commit (FR-TOP-18, 20, 20c; ED-40). Run as its own session: `pytest tests_committed`.

The extension goes through the real configuration service; the sweep is `expiry.advance`. The run's cursor is
placed just before this race's own participants, so only they are swept.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Account
from apps.festival import service as festival_service
from apps.festival.models import PlatformSettings
from apps.ledger import engine, expiry, locks, verify
from apps.ledger.models import ExpiryRun, LedgerEntry
from tests.ledger.helpers import credit, make_participant, set_coin_expiry
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.srs("FR-TOP-18", "FR-TOP-20c", scope="infrastructure"),
]


def set_expiry(admin_pk: int, value) -> None:
    """The Admin's change through the real configuration service (run inside `committed`)."""
    festival_service.update_settings(
        {"coin_expiry_at": value},
        expected_version=PlatformSettings.objects.get(pk=1).version,
        actor=Account.objects.get(pk=admin_pk),
        reason="Expiry for the race",
        correlation_id=uuid.uuid4(),
    )


@pytest.fixture
def admin_pk():
    pk = active_admin()
    yield pk
    committed(lambda: set_coin_expiry(None))  # the settings row is a committed singleton


def a_running_sweep(admin_pk: int) -> tuple[int, int, int]:
    """Two funded participants and a RUNNING global run whose cursor sits just before them."""
    a = committed(lambda: make_participant().pk)
    b = committed(lambda: make_participant().pk)
    committed(lambda: credit(a, 100))
    committed(lambda: credit(b, 100))
    # a timestamp already reached: the service refuses to set a past one, so set-up writes it directly
    committed(lambda: set_coin_expiry(timezone.now() - timedelta(seconds=2)))

    def start() -> int:
        run = expiry.ensure_global_run()
        ExpiryRun.objects.filter(pk=run.pk).update(last_participant_id=min(a, b) - 1)
        return run.pk

    return a, b, committed(start)


def extend(admin_pk: int):
    return lambda: set_expiry(admin_pk, (timezone.now() + timedelta(hours=2)).isoformat())


def expired(pk: int) -> list[int]:
    return committed(
        lambda: list(
            LedgerEntry.objects.filter(participant_id=pk, type="EXPIRY").values_list("amount", flat=True)
        )
    )


def settle_down(run_pk: int) -> str:
    """Let the scheduler take the run again, then read its state."""
    committed(lambda: expiry.advance(run_pk))
    return committed(lambda: ExpiryRun.objects.get(pk=run_pk).state)


def test_an_extension_committed_before_a_participant_is_judged_spares_everyone(
    monkeypatch, observer, admin_pk
):
    """The sweep has passed its batch-start check and holds the first participant's balance lock when the
    extension commits: the recheck under the lock (M-1) spares both."""
    a, b, run_pk = a_running_sweep(admin_pk)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: expiry.advance(run_pk),
        extend(admin_pk),
        owner=locks,
        name="after_balances_locked",
        second_blocks=False,
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert results["first"][1][0] == 0
    assert expired(a) == [] and expired(b) == []
    assert settle_down(run_pk) in ("DONE", "SUPERSEDED")
    assert expired(a) == [] and expired(b) == []
    assert committed(verify.problems) == []


def test_an_extension_during_the_sweep_keeps_what_is_written_and_spares_the_rest(
    monkeypatch, observer, admin_pk
):
    """The extension lands after the first participant's EXPIRY is written and before it commits: that entry
    stays (restoring it is a compensating credit), and the next participant keeps the coins."""
    a, b, run_pk = a_running_sweep(admin_pk)
    results = pause_race(
        monkeypatch,
        observer,
        lambda: expiry.advance(run_pk),
        extend(admin_pk),
        owner=engine.Session,
        name="expire_available",
        second_blocks=False,
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert results["first"][1][0] == 1
    assert expired(a) == [100] and expired(b) == []
    assert settle_down(run_pk) in ("DONE", "SUPERSEDED")
    assert expired(a) == [100] and expired(b) == []
    assert committed(verify.problems) == []
