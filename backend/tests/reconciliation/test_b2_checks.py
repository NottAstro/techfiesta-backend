# ruff: noqa: E501, S608
"""4.14b2: E-1 events settled, X-1 coin expiry, V-1 vendor reconciliation with its fingerprinted keys, the
vendors route, the close-out report export and the end-to-end close (AT-ANL-09)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Role
from apps.events.models import RegisterableEvent
from apps.festival.models import PlatformSettings
from apps.ledger import expiry
from apps.ledger.models import LedgerEntry
from apps.ledger.types import EntryType
from apps.reconciliation import acknowledgements, checks, closeout, runs, vendors
from apps.reconciliation.models import CloseoutEvent
from apps.reconciliation.types import CheckStatus
from apps.registrations import event_cancellation
from apps.registrations.models import Registration
from apps.results import verify as results_verify
from tests.festival.fest_helpers import make_account
from tests.ledger.correction_helpers import approve, reverse
from tests.ledger.expiry_helpers import apply, cohort, drain, past
from tests.ledger.helpers import credit, make_staff
from tests.reconciliation.helpers import BASE, REASON, admin, post, scalar, signed_in
from tests.redemption.settlement_support import adjust, admin_client, debit_without_dispense, hand_over
from tests.redemption.world import make_scene, make_world, resolve_in_ledger
from tests.registrations.cancel_world import cancel_event
from tests.registrations.helpers import checkout, make_event, make_participant, set_confirmed
from tests.results.helpers import confirmed_in, finalise, live_event, settle, submit, unsettle

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.security.probe_urls")]
PASS, FAIL = CheckStatus.PASS, CheckStatus.FAIL
VENDORS = f"{BASE}/vendors"


def note(key: str, disposition: str = "EXPLAINED"):
    return acknowledgements.acknowledge(
        actor_id=admin().pk,
        subject_key=key,
        disposition=disposition,
        reason="Counted at the stall and explained",
        correlation_id=uuid.uuid4(),
    )


def finalised_event(*, then_settle: bool):
    event = live_event()
    people = [confirmed_in(event) for _ in range(2)]
    client = signed_in(admin())
    assert submit(client, event, [r for _, r in people]).status_code == 201
    assert finalise(client, event).status_code == 200
    if then_settle:
        assert settle(client, event).status_code == 200
    return event, client


def reverse_after_handover(scene) -> None:
    """Coins go back, the stock does not: a real STOCK_WITHOUT_COINS divergence."""
    row = hand_over(scene)
    debit = LedgerEntry.objects.get(pk=row.debit_entry_id)
    outcome = reverse(make_staff(Role.ADMIN), debit.ref)
    if outcome.status == 202:
        approve(make_staff(Role.ADMIN), outcome)


# --- E-1 ----------------------------------------------------------------------------------------------------


@pytest.mark.srs("FR-ANL-20", scope="infrastructure")
def test_e1_only_settled_cancelled_and_finished_or_unused_archived_events_pass():
    assert checks.evaluate("E-1").status == PASS
    settled, client = finalised_event(then_settle=True)
    assert checks.evaluate("E-1").status == PASS
    finalised, _ = finalised_event(then_settle=False)
    result = checks.evaluate("E-1")
    assert result.status == FAIL and result.refs == [finalised.ref] and result.acknowledgeable is False
    assert result.counts == {"unsettled": 1, "admin_finalized": 1}
    assert settle(client, finalised).status_code == 200

    draft = make_event(state="DRAFT")
    assert checks.evaluate("E-1").refs == [draft.ref]
    RegisterableEvent.objects.filter(pk=draft.pk).update(archived_at=timezone.now(), archived_by=admin())
    assert checks.evaluate("E-1").status == PASS  # archived and never used
    used = make_event(state="PUBLISHED")  # only a DRAFT or PUBLISHED event can be archived
    set_confirmed(confirmed_in(settled)[0], used)
    RegisterableEvent.objects.filter(pk=used.pk).update(archived_at=timezone.now(), archived_by=admin())
    assert checks.evaluate("E-1").refs == [used.ref]  # archived but it has a registration


@pytest.mark.srs("FR-ANL-20", "ED-10", scope="infrastructure")
def test_e1_a_cancelled_event_passes_only_when_its_cascade_has_finished():
    event = make_event(state="PUBLISHED", fee=0)
    cancel_event(event)
    result = checks.evaluate("E-1")
    assert result.status == FAIL and result.counts == {"unsettled": 1, "cancellation_unfinished": 1}
    event_cancellation.run()
    assert checks.evaluate("E-1").status == PASS


def test_e1_an_unsettle_after_the_close_shows_as_drift(monkeypatch):
    event, client = finalised_event(then_settle=True)
    only = tuple(entry for entry in checks.REGISTRY if entry[0] == "E-1")
    monkeypatch.setattr(checks, "REGISTRY", only)
    sha = post(client, f"{BASE}/closeout/preview").json()["report_sha256"]
    body = {"reason": REASON, "confirm": "CLOSE RECONCILIATION", "report_sha256": sha}
    assert post(client, f"{BASE}/closeout/close", body).status_code == 201
    closed = closeout.closed_at()
    assert unsettle(client, event, "A correction is needed").status_code == 200
    drift = closeout.drift()
    assert [(d["id"], d["now"]) for d in drift if d["kind"] == "CHECK"] == [("E-1", "FAIL")]
    assert closeout.closed_at() == closed


# --- X-1 ----------------------------------------------------------------------------------------------------


def set_expiry(at) -> None:
    PlatformSettings.objects.update(coin_expiry_at=at)


@pytest.mark.srs("FR-ANL-20", "FR-TOP-18", scope="infrastructure")
def test_x1_needs_the_time_passed_and_the_sweep_done_for_that_time():
    set_expiry(None)
    result = checks.evaluate("X-1")
    assert result.status == PASS and "No coin expiry" in result.note
    set_expiry(timezone.now() + timedelta(days=1))
    assert checks.evaluate("X-1").code == "EXPIRY_NOT_REACHED"
    make_world(price=70)  # someone with coins, so a run has work
    set_expiry(past(60))
    assert checks.evaluate("X-1").code == "SWEEP_NOT_DONE"
    run = expiry.ensure_global_run()
    result = checks.evaluate("X-1")
    assert result.code == "SWEEP_RUNNING" and result.refs == [run.ref] and result.acknowledgeable is False
    drain(run)
    assert checks.evaluate("X-1").status == PASS
    set_expiry(past(30))  # the Admin moved the time: the old run no longer counts
    assert checks.evaluate("X-1").code == "SWEEP_NOT_DONE"
    drain(expiry.ensure_global_run())
    assert checks.evaluate("X-1").status == PASS


def test_x1_a_running_cohort_expiry_blocks_too():
    make_world(price=70)
    set_expiry(past(60))
    drain(expiry.ensure_global_run())
    set_expiry(past(60))
    drain(expiry.ensure_global_run())
    assert checks.evaluate("X-1").status == PASS
    set_expiry(None)
    make_world(price=70)
    actor = make_staff(Role.ADMIN)
    run = apply(actor, cohort(actor, participant_type="NMIMS")).run
    set_expiry(past(60))
    result = checks.evaluate("X-1")
    assert result.status == FAIL and result.code == "SWEEP_RUNNING" and run.ref in result.refs


# --- V-1 ----------------------------------------------------------------------------------------------------


@pytest.mark.srs("AT-RDM-14", "FR-ANL-18", "FR-RDM-27", scope="infrastructure")
def test_v1_a_divergence_blocks_until_explained_and_new_money_needs_a_new_note():
    assert checks.evaluate("V-1").status == PASS
    scene = make_scene(price=70, stock=10, funds=500)
    reverse_after_handover(scene)
    result = checks.evaluate("V-1")
    [first] = result.refs
    assert result.status == FAIL and result.acknowledgeable is True
    assert (
        first.startswith(f"VENDOR:{scene.vendor.ref}:{scene.item.ref}:") and len(first.split(":")[-1]) == 12
    )
    note(first)
    assert checks.evaluate("V-1").status == PASS
    reverse_after_handover(scene)  # a second divergence on the same stall and item
    result = checks.evaluate("V-1")
    [second] = result.refs
    assert result.status == FAIL and second != first
    with pytest.raises(Exception) as refused:  # noqa: PT011
        note(first + "#2")  # the old figures are gone: not outstanding
    assert refused.value.status == 400


def test_v1_stock_adjustments_alone_are_not_divergent():
    scene = make_scene(price=70, stock=10, funds=500, scope="PER_VENDOR")
    hand_over(scene)
    adjust(admin_client(), scene, "WRITE_OFF", 1, vendor=scene.vendor.ref)
    assert checks.evaluate("V-1").status == PASS and vendors.collect().rows == ()


@pytest.mark.srs("FR-ANL-18", scope="infrastructure")
def test_v1_an_unattributed_debit_is_a_discrepancy_keyed_by_its_entry():
    world = make_world(price=70)
    entries = resolve_in_ledger(world, settle=True)  # coins moved; the redemption row was never linked
    ref = LedgerEntry.objects.get(pk=entries["debit"]).ref
    result = checks.evaluate("V-1")
    assert result.status == FAIL and result.refs == [f"VENDOR:UNATTRIBUTED:{ref}"]
    assert result.counts["unattributed_debits"] == 1
    note(result.refs[0], "RESOLVED_OUTSIDE")
    assert checks.evaluate("V-1").status == PASS


def test_the_vendor_acknowledgement_route_refuses_a_key_that_is_not_outstanding():
    debit_without_dispense(make_world(price=70))
    client = signed_in(admin())
    [row] = client.get(VENDORS).json()["results"]
    stale = row["subject_key"][:-12] + "0" * 12
    body = {"subject_key": stale, "disposition": "EXPLAINED", "reason": REASON}
    assert post(client, f"{BASE}/acknowledgements", body).status_code == 400
    body["subject_key"] = row["subject_key"]
    assert post(client, f"{BASE}/acknowledgements", body).status_code == 201
    [row] = client.get(VENDORS).json()["results"]
    assert row["acknowledgement"]["disposition"] == "EXPLAINED"


@pytest.mark.srs("ED-35", scope="infrastructure")
def test_the_vendors_route_is_admin_only_and_its_rows_carry_refs_and_figures_only():
    scene = make_scene(price=70, stock=10, funds=500)
    reverse_after_handover(scene)
    assert Client().get(VENDORS).status_code in (401, 403)
    for role in (Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER, Role.VENDOR, Role.PARTICIPANT):  # fmt: skip
        assert signed_in(make_account(role)).get(VENDORS).status_code == 403
    client = signed_in(admin())
    response = client.get(VENDORS)
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    assert scene.participant.unique_user_id.encode() not in response.content
    assert scene.participant.full_name.encode() not in response.content
    body = response.json()
    assert body["next"] is None and body["counts"]["divergent_rows"] == 1
    [row] = body["results"]
    assert client.get(f"{VENDORS}?after={row['subject_key']}").json()["results"] == []
    assert client.get(f"{VENDORS}?after=nope").status_code == 400


def test_the_vendors_route_query_count_does_not_grow_with_the_rows():
    def count(client) -> int:
        with CaptureQueriesContext(connection) as queries:
            assert client.get(VENDORS).status_code == 200
        return len(queries)

    debit_without_dispense(make_world(price=70))
    client = signed_in(admin())
    client.get(VENDORS)
    one = count(client)
    for _ in range(49):
        debit_without_dispense(make_world(price=70))
    assert len(client.get(VENDORS).json()["results"]) == 50
    assert count(client) == one


def test_one_evaluation_walks_the_redemptions_once(monkeypatch):
    from apps.redemption.services import settlement

    calls, real = [], settlement.reconcile
    monkeypatch.setattr(settlement, "reconcile", lambda **kw: calls.append(1) or real(**kw))
    debit_without_dispense(make_world(price=70))
    closeout.preview(actor=admin(), correlation_id=uuid.uuid4())
    assert len(calls) == 1


@pytest.mark.parametrize("ident", ["E-1", "S-1", "V-1", "X-1"])
def test_a_new_check_that_raises_is_a_fail(ident, monkeypatch):
    def boom():
        raise RuntimeError("secret detail")

    registry = tuple((i, t, boom if i == ident else f, a, s) for i, t, f, a, s in checks.REGISTRY)
    monkeypatch.setattr(checks, "REGISTRY", registry)
    result = checks.evaluate(ident)
    assert result.status == FAIL and result.code == "CHECK_RAISED" and "secret" not in result.note


# --- AT-ANL-09 ----------------------------------------------------------------------------------------------


def checked_out_and_settled():
    """A free event two participants register for through the checkout, then run, finalised and settled."""
    event = make_event(fee=0, winner_coin_reward=30)
    registrations = []
    for _ in range(2):
        participant = make_participant()
        assert checkout(signed_in(participant), [event], 0).status_code == 201
        registrations.append(Registration.objects.get(participant=participant, event=event))
    RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
    event.refresh_from_db()
    client = signed_in(admin())
    assert submit(client, event, registrations).status_code == 201
    assert finalise(client, event).status_code == 200
    assert settle(client, event).status_code == 200
    return event, client


@pytest.mark.srs("FR-ANL-20", "AT-ANL-09")
def test_a_finished_festival_passes_every_check_closes_and_lists_its_outstanding_notes(probe):
    settled, client = checked_out_and_settled()  # real confirmations: the integrity checks read this data
    dropped = make_event(state="PUBLISHED", fee=0)
    cancel_event(dropped)
    event_cancellation.run()
    scene = make_scene(price=70, stock=10, funds=0)
    credit(scene.participant, 500, EntryType.REFERRAL_REWARD)  # not a top-up: there is no top-up record
    reverse_after_handover(scene)
    for flow in ("REGISTRATION", "TOPUP", "ACCOMMODATION"):
        run = runs.request_run(flow=flow, scope="FULL", hours=None, actor_id=admin().pk, correlation_id=uuid.uuid4())  # fmt: skip
        runs.execute(run.pk)
    today = timezone.localdate()
    PlatformSettings.objects.update(festival_start_date=today - timedelta(days=4), festival_end_date=today - timedelta(days=1))  # fmt: skip
    for item in closeout.outstanding():
        note(item["subject_key"])

    preview = post(client, f"{BASE}/closeout/preview").json()
    not_passing = [
        (c["id"], c["status"], c["code"], c["refs"]) for c in preview["checks"] if c["status"] != "PASS"
    ]
    assert not_passing == [] and preview["can_close"] is True
    body = {"reason": REASON, "confirm": "CLOSE RECONCILIATION", "report_sha256": preview["report_sha256"]}
    response = post(client, f"{BASE}/closeout/close", body)
    assert response.status_code == 201, response.content
    report = CloseoutEvent.objects.get().report
    assert all(
        report["flows"][flow]["current"] and report["flows"][flow]["scope"] == "FULL"
        for flow in report["flows"]
    )
    assert report["circulation"]["balanced"] is True and report["holds"] == {"active_holds": 0}
    assert set(report["events"]["by_state"]) == {"SETTLED", "PUBLISHED"}  # PUBLISHED is the cancelled one
    [outstanding] = [d for d in report["outstanding"] if d["subject_key"].startswith("VENDOR:")]
    assert outstanding["disposition"] == "EXPLAINED" and report["vendors"]["divergent_rows"] == 1
    assert all(lines == [] for lines in report["verify"].values()) and len(report["verify"]) == 10
    assert closeout.drift() == [] and closeout.closed_at() is not None
    assert settled.ref and results_verify.problems() == []
    assert scalar("SELECT state FROM reconciliation_closeoutstate") == "CLOSED"


# --- the close-out report as CSV ----------------------------------------------------------------------------


@pytest.mark.srs("FR-ANL-20", "FR-ANL-22", scope="infrastructure")
def test_the_closeout_report_export_flattens_a_closed_report_without_any_person(monkeypatch):
    from apps.audit.models import AuditLog
    from tests.reconciliation.test_exports import parse

    scene = make_scene(price=70, stock=10, funds=500)
    reverse_after_handover(scene)
    [key] = checks.evaluate("V-1").refs
    note(key)
    only = tuple(entry for entry in checks.REGISTRY if entry[0] == "V-1")
    monkeypatch.setattr(checks, "REGISTRY", only)
    client = signed_in(admin())
    sha = post(client, f"{BASE}/closeout/preview").json()["report_sha256"]
    body = {"reason": REASON, "confirm": "CLOSE RECONCILIATION", "report_sha256": sha}
    assert post(client, f"{BASE}/closeout/close", body).status_code == 201

    response = client.get("/api/admin/exports/closeout_report?seq=1")
    assert response.status_code == 200 and response["Cache-Control"] == "no-store"
    rows = parse(response)
    assert rows[0] == ["Section", "Item", "Field", "Value"]
    assert ["check", "V-1", "status", "PASS"] in rows
    assert ["outstanding", key, "disposition", "EXPLAINED"] in rows
    assert ["report", "", "report_sha256", sha] in rows
    for secret in (scene.participant.unique_user_id, scene.participant.full_name, scene.participant.email):
        assert secret.encode() not in response.content
    audit = AuditLog.objects.get(action="reconciliation.exported")
    assert audit.metadata["kind"] == "closeout_report" and audit.metadata["filters"] == {"seq": "1"}

    reopen = {"reason": REASON, "confirm": "REOPEN RECONCILIATION"}
    assert post(client, f"{BASE}/closeout/reopen", reopen).status_code == 201
    assert (
        client.get("/api/admin/exports/closeout_report?seq=1").status_code == 200
    )  # the close stays on record
    for query in ("", "?seq=2", "?seq=9", "?seq=abc", "?seq=0", "?seq=1&event=x"):
        assert client.get(f"/api/admin/exports/closeout_report{query}").status_code == 400, query
    assert AuditLog.objects.filter(action="reconciliation.exported").count() == 2
