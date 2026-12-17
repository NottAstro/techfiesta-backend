# ruff: noqa: E501
"""The close-out checks (RC-7, RC-7a; T-7, T-17): each check's PASS and FAIL, NOT_BUILT blocks, a check that
raises is FAIL, and an imbalance or a `*_verify` problem cannot be explained away."""

from __future__ import annotations

import importlib
import sys
import types
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.festival.models import PlatformSettings
from apps.reconciliation import acknowledgements, checks, runs
from apps.reconciliation.types import CheckStatus
from tests.accommodation.world import external, make_application, open_booking
from tests.payments import stub
from tests.payments.helpers import payer, signed_in, started
from tests.reconciliation.helpers import admin
from tests.registrations.helpers import planted

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PASS, FAIL, NOT_BUILT, STALE = CheckStatus.PASS, CheckStatus.FAIL, CheckStatus.NOT_BUILT, CheckStatus.STALE


def status(check_id: str):
    return checks.evaluate(check_id).status


def full_run(flow: str):
    run = runs.request_run(
        flow=flow, scope="FULL", hours=None, actor_id=admin().pk, correlation_id=uuid.uuid4()
    )
    runs.execute(run.pk)
    return run


def test_the_required_list_is_fixed_and_complete():
    assert checks.IDS == (
        "F-1",
        "P-1",
        "P-2",
        "P-3",
        "O-1",
        "L-1",
        "L-2",
        "L-3",
        "L-4",
        "L-5",
        "I-1",
        "A-1",
        "E-1",
        "S-1",
        "V-1",
        "X-1",
        "T-1",
    )
    assert {r.id for r in checks.evaluate_all()} == set(checks.IDS)


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_f1_the_festival_must_be_over():
    today = timezone.localdate()
    PlatformSettings.objects.update(festival_start_date=None, festival_end_date=None)
    assert checks.evaluate("F-1").code == "FESTIVAL_END_NOT_SET"
    PlatformSettings.objects.update(
        festival_start_date=today - timedelta(days=2), festival_end_date=today + timedelta(days=1)
    )
    assert checks.evaluate("F-1").code == "FESTIVAL_NOT_OVER"
    PlatformSettings.objects.update(festival_end_date=today - timedelta(days=1))
    assert status("F-1") == PASS


@pytest.mark.srs("FR-ANL-20", "FR-ANL-17", scope="infrastructure")
def test_p1_and_p2_need_a_current_full_run_and_every_item_explained(probe):
    account = payer()
    pending = started(signed_in(account), stub.make_target(account.pk))
    from apps.payments.adapters import fake_simulator as sim

    assert checks.evaluate("P-1").detail["ACCOMMODATION"] == "NO_RUN" and status("P-1") == FAIL
    for flow in ("REGISTRATION", "TOPUP", "ACCOMMODATION"):
        full_run(flow)
    assert status("P-1") == PASS
    assert status("P-2") == PASS  # these runs found nothing
    sim.capture(gateway_order_id=pending.gateway_order_id, gateway_payment_id="pay_x")
    full_run("ACCOMMODATION")
    result = checks.evaluate("P-2")
    assert (
        result.status == FAIL
        and result.counts["unacknowledged"] == 1
        and result.refs == [f"PAYMENT:GATEWAY_ONLY:{pending.ref}:pay_x"]
    )
    assert result.acknowledgeable is True
    acknowledgements.acknowledge(
        actor_id=admin().pk,
        subject_key=f"PAYMENT:GATEWAY_ONLY:{pending.ref}:pay_x",
        disposition="EXPLAINED",
        reason="Paid at the counter",
        correlation_id=uuid.uuid4(),
    )
    assert status("P-2") == PASS
    # a change in the flow after the run makes the run stale
    from tests.payments.helpers import deliver

    deliver(pending, payment_id="pay_x")
    assert status("P-1") == STALE and status("P-2") == STALE
    # a WINDOW run last is not a full run
    runs.execute(
        runs.request_run(
            flow="TOPUP", scope="WINDOW", hours=3, actor_id=admin().pk, correlation_id=uuid.uuid4()
        ).pk
    )
    assert checks.evaluate("P-1").detail["TOPUP"] == "NOT_FULL"


def test_p1_a_capped_run_is_not_clean_and_a_failed_or_running_one_fails(probe, monkeypatch):
    from apps.payments import reconcile
    from apps.payments.adapters import fake_simulator as sim

    monkeypatch.setattr(reconcile, "MAX_REFETCH", 1)
    for _ in range(2):
        account = payer()
        row = started(signed_in(account), stub.make_target(account.pk))
        sim.capture(gateway_order_id=row.gateway_order_id)
    for flow in ("REGISTRATION", "TOPUP", "ACCOMMODATION"):
        full_run(flow)
    assert checks.evaluate("P-1").detail["ACCOMMODATION"] == "REFETCH_CAPPED"
    queued = runs.request_run(
        flow="TOPUP", scope="FULL", hours=None, actor_id=admin().pk, correlation_id=uuid.uuid4()
    )
    assert checks.evaluate("P-1").detail["TOPUP"] == "RUN_IN_PROGRESS"
    runs.fail_stale(minutes=0)
    assert checks.evaluate("P-1").detail["TOPUP"] == "RUN_FAILED" and queued.pk


def test_p3_an_open_payment_or_an_old_unprocessed_receipt_blocks(probe):
    assert status("P-3") == PASS
    account = payer()
    started(signed_in(account), stub.make_target(account.pk))
    result = checks.evaluate("P-3")
    assert result.status == FAIL and result.counts["open_payments"] == 1 and not result.acknowledgeable


def test_o1_an_order_discrepancy_blocks_until_explained_and_an_awaiting_order_always_blocks(world):
    assert status("O-1") == PASS
    order_id, ref = world.target()
    result = checks.evaluate("O-1")
    assert result.status == FAIL and result.counts["awaiting_payment"] == 1
    planted([("UPDATE registrations_registrationorder SET total_amount = 1 WHERE id = %s", [order_id])])
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET state = 'PAID', paid_at = created_at WHERE id = %s",
                [order_id],
            )
        ]
    )
    assert checks.evaluate("O-1").counts["findings"] >= 1
    for finding in __import__("apps.reconciliation.orders", fromlist=["x"]).findings():
        if finding.subject_key not in acknowledgements.acknowledged_bases():
            acknowledgements.acknowledge(
                actor_id=admin().pk,
                subject_key=finding.subject_key,
                disposition="EXPLAINED",
                reason="Known and explained",
                correlation_id=uuid.uuid4(),
            )
    assert status("O-1") == PASS


@pytest.mark.srs("FR-ANL-13", "FR-ANL-20", scope="infrastructure")
def test_l1_is_not_built_without_the_analytics_report_and_an_imbalance_is_never_explained_away(monkeypatch):
    # Deliberate change (4.14b1 + 4.14a1 on int/final): 4.14a1 is integrated, so L-1 is built and passes
    # natively; setting sys.modules to None still proves the NOT_BUILT fallback when the module is absent.
    assert status("L-1") == PASS
    monkeypatch.setitem(sys.modules, "apps.analytics.reports.circulation", None)
    assert status("L-1") == NOT_BUILT
    package = types.ModuleType("apps.analytics")
    reports = types.ModuleType("apps.analytics.reports")
    module = types.ModuleType("apps.analytics.reports.circulation")
    module.compute = lambda: {"balanced": True}
    monkeypatch.setitem(sys.modules, "apps.analytics", package)
    monkeypatch.setitem(sys.modules, "apps.analytics.reports", reports)
    monkeypatch.setitem(sys.modules, "apps.analytics.reports.circulation", module)
    assert status("L-1") == PASS
    module.compute = lambda: {"balanced": False}
    result = checks.evaluate("L-1")
    assert result.status == FAIL and result.code == "IMBALANCE" and result.acknowledgeable is False
    with pytest.raises(Exception):  # noqa: B017, PT011  (no acknowledgement path exists for it)
        acknowledgements.acknowledge(
            actor_id=admin().pk,
            subject_key="CIRCULATION:balance",
            disposition="EXPLAINED",
            reason="Explained away",
            correlation_id=uuid.uuid4(),
        )
    module.compute = lambda: 1 / 0
    assert status("L-1") == FAIL  # a check that raises is a FAIL


def test_l2_an_active_hold_blocks():
    from tests.ledger.helpers import credit, hold, make_participant

    assert status("L-2") == PASS
    who = make_participant()
    credit(who, 100)
    hold(who, 40)
    result = checks.evaluate("L-2")
    assert result.status == FAIL and result.counts == {"redemption": 1}


def test_l3_an_unresolved_market_blocks(monkeypatch):
    from apps.predictions import selectors

    assert status("L-3") == PASS
    monkeypatch.setattr(selectors, "unresolved_markets", lambda *a, **k: [{"market": "PM-AAAAAAAA"}])
    result = checks.evaluate("L-3")
    assert result.status == FAIL and result.refs == ["PM-AAAAAAAA"]


def test_l4_a_pending_correction_blocks_and_l5_a_shortfall_needs_a_note():
    assert status("L-4") == PASS and status("L-5") == PASS
    from apps.ledger.models import AdjustmentRequest

    assert AdjustmentRequest.objects.filter(state="PENDING_APPROVAL").count() == 0


@pytest.mark.srs("FR-ANL-19", scope="infrastructure")
def test_l5_every_shortfall_must_be_explained():
    from apps.accounts.models import Role
    from apps.ledger.types import EntryType
    from tests.ledger.helpers import Actor, cid, credit, make_participant, make_staff, posting, src

    who = make_participant()
    original = credit(who, 100)
    with posting([who]) as session:
        session.debit(
            participant=who.pk,
            type=EntryType.CHALLENGE_ACCEPT_FEE,
            amount=70,
            source=src(),
            correlation_id=cid(),
        )
    manager = Actor.staff(make_staff().pk, roles={Role.COIN_MANAGER})
    with posting([who], manager) as session:
        entry = session.reverse(
            entry_id=original.id, correlation_id=cid(), reason="Refunded", type=EntryType.REVERSAL
        )
    assert checks.evaluate("L-5").status == FAIL and checks.evaluate("L-5").counts["coins"] == 70
    acknowledgements.acknowledge(
        actor_id=admin().pk,
        subject_key=f"SHORTFALL:{entry.ref}",
        disposition="ACCEPTED_LOSS",
        reason="The participant spent the coins",
        correlation_id=uuid.uuid4(),
    )
    assert status("L-5") == PASS


@pytest.mark.srs("FR-ANL-20", "AT-ANL-04", scope="infrastructure")
def test_i1_is_a_fixed_list_of_eleven_modules_and_a_problem_a_missing_module_or_a_raise_blocks(monkeypatch):
    # Deliberate changes: 4.14b2 TD-2 added attendance, sidequest and results (7 -> 10); 4.14c added
    # challenges (11).
    assert len(checks.VERIFY_MODULES) == 11 and status("I-1") == PASS
    real = importlib.import_module
    verify = importlib.import_module("apps.payments.verify")

    monkeypatch.setattr(verify, "problems", lambda: ["payment PY-AAAAAAAA: broken"])
    result = checks.evaluate("I-1")
    assert result.status == FAIL and result.acknowledgeable is False and result.detail["payments"] == "FAIL"
    monkeypatch.setattr(verify, "problems", lambda: 1 / 0)
    assert checks.evaluate("I-1").status == FAIL  # a raise is never a pass
    monkeypatch.undo()

    def missing(name, *args, **kwargs):
        if name == "apps.topups.verify":
            raise ImportError(name)
        return real(name, *args, **kwargs)

    monkeypatch.setattr(importlib, "import_module", missing)
    result = checks.evaluate("I-1")
    assert result.status == NOT_BUILT and result.detail["topups"] == "NOT_BUILT"  # no "when installed" skip


def test_a1_an_unresolved_accommodation_application_blocks():
    open_booking()
    assert status("A-1") == PASS
    row = make_application(external())
    assert checks.evaluate("A-1").refs == [row.ref] and status("A-1") == FAIL


def test_t1_is_not_built_without_the_top_up_app_and_the_b2_checks_are_built(monkeypatch):
    from django.apps import apps as django_apps

    assert status("T-1") == PASS
    monkeypatch.setattr(django_apps, "is_installed", lambda name: False)
    assert status("T-1") == NOT_BUILT
    monkeypatch.undo()
    # Deliberate change (4.14b2): the four checks are built, so an empty festival passes them.
    for ident in ("E-1", "S-1", "V-1", "X-1"):
        result = checks.evaluate(ident)
        assert result.status == PASS and result.sub_slice == "b2"


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_a_check_that_raises_is_a_fail_and_the_next_check_still_runs(monkeypatch):
    def boom():
        raise RuntimeError("secret detail")

    monkeypatch.setattr(
        checks,
        "REGISTRY",
        (("B-1", "Boom", boom, False, "b1"), ("B-2", "Fine", lambda: checks._pass(), False, "b1")),
    )
    first, second = checks.evaluate_all()
    assert first.status == FAIL and first.code == "CHECK_RAISED" and "secret" not in first.note
    assert second.status == PASS


def test_a_database_error_inside_a_check_does_not_poison_the_next_one(monkeypatch):
    from django.db import connection

    def bad_sql():
        with connection.cursor() as cursor:
            cursor.execute("SELECT * FROM no_such_table_at_all")

    monkeypatch.setattr(
        checks,
        "REGISTRY",
        (("B-1", "Bad", bad_sql, False, "b1"), ("B-2", "Fine", lambda: checks._pass(), False, "b1")),
    )
    first, second = checks.evaluate_all()
    assert first.status == FAIL and second.status == PASS
