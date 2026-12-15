# ruff: noqa: S101, S608, E501  (test assertions; fixed SQL text; long lines)
"""Results, finalisation and settlement under concurrency (plan 4.6f section 9, races R-1 to R-11),
on real worker connections that commit. Run as its own session: `pytest tests_committed`.

Not here: R-3 (submission against a check-in) is 4.6e's R-3 with the real edge now present (its probe takes the same
locks).

Every race builds NEW participants and events (results, registration, ledger and audit rows can never be deleted).
The file sorts after the event, prediction and registration race files, whose clean-up deletes event rows.

MUTATIONS (outcomes in the slice record): N-1 recipients not recomputed after the locks; N-2 the hooks run before
the blockers; N-3 the gate call missing from payment initiation (R-11); N-4 the settled guard missing from the
approval (R-8)."""

from __future__ import annotations

import sys
import uuid

import pytest
from django.db import transaction
from django.db.backends.signals import connection_created

from apps.accounts.models import Account, Role
from apps.events.models import RegisterableEvent
from apps.ledger import corrections, event_guard, sources, verify
from apps.ledger import locks as ledger_locks
from apps.ledger.types import EntryType
from apps.payments import initiation
from apps.predictions import service as prediction_service
from apps.registrations import checkout, selection
from apps.registrations.models import Registration
from apps.results import service
from tests.ledger.helpers import Actor, cid, credit, posting, src
from tests.ledger.helpers import make_participant as ledger_participant
from tests.predictions.helpers import market_data
from tests.predictions.helpers import stake as prediction_stake
from tests.registrations.helpers import make_event, make_participant
from tests_committed.race import active_admin, committed, pause_race

pytestmark = [pytest.mark.django_db, pytest.mark.srs("FR-REG-40", "FR-REG-43", scope="infrastructure")]
THIS = sys.modules[__name__]


@pytest.fixture(autouse=True)
def _probe_source():
    """Register the `probe` source when running this file standalone (outside `tests/results/conftest.py`)."""
    if not sources.is_registered("probe"):
        sources.register("probe", "A test-only business event")


@pytest.fixture(autouse=True)
def _short_lock_timeout():
    def apply(sender, connection, **kwargs):
        with connection.cursor() as cursor:
            cursor.execute("SET lock_timeout = '25s'")

    connection_created.connect(apply)
    yield
    connection_created.disconnect(apply)


def ctx():
    return service.Context(correlation_id=uuid.uuid4())


def world(*, participants: int = 2, reward: int = 30, state_after: str = "LIVE"):
    """A committed LIVE event (registered through the real zero-total checkout, so the counters stay consistent),
    an active Admin and `participants` confirmed registrations."""

    def make():
        with transaction.atomic():
            event = make_event(fee=0, winner_coin_reward=reward)
            payers = [make_participant() for _ in range(participants)]
        regs = []
        for payer in payers:
            checkout.submit(
                payer_id=payer.pk,
                entries=selection.Selection((selection.Entry(event.slug, None),), 0),
                request_key=f"race-{uuid.uuid4().hex[:20]}",
                correlation_id=uuid.uuid4(),
            )
            regs.append(Registration.objects.get(participant_id=payer.pk, event_id=event.pk))
        RegisterableEvent.objects.filter(pk=event.pk).update(state=state_after)
        return {"event": event.pk, "refs": [r.ref for r in regs], "people": [p.pk for p in payers]}

    w = committed(make)
    w["admin"] = active_admin()
    return w


def submit_body(w, revision=0, order=None):
    refs = [w["refs"][i] for i in (order or range(len(w["refs"])))]
    return {
        "expected_revision": revision,
        "placements": [{"position": i + 1, "registration": ref} for i, ref in enumerate(refs)],
        "notes": "",
        "reason": "Race results",
    }


def submit(w, revision=0, order=None):
    return lambda: service.submit(
        actor_id=w["admin"], event_id=w["event"], body=submit_body(w, revision, order), ctx=ctx()
    )


def finalise(w, revision=1, reward=30):
    body = {"expected_revision": revision, "expected_reward": reward, "reason": "Race finalise"}
    return lambda: service.finalise(actor_id=w["admin"], event_id=w["event"], body=body, ctx=ctx())


def unfinalise(w):
    return lambda: service.unfinalise(
        actor_id=w["admin"], event_id=w["event"], body={"reason": "Race undo"}, ctx=ctx()
    )


def settle(w):
    return lambda: service.settle(
        actor_id=w["admin"], event_id=w["event"], body={"reason": "Race settle"}, ctx=ctx()
    )


def finalised(w):
    committed(submit(w))
    committed(finalise(w))
    return w


def scalar(observer, statement: str, params=()):
    return observer.execute(statement, params).fetchone()[0]


def state_of_event(observer, w) -> str:
    return scalar(observer, "SELECT state FROM events_registerableevent WHERE id = %s", [w["event"]])


def award_entries(observer, w) -> int:
    return scalar(
        observer,
        "SELECT count(*) FROM ledger_ledgerentry e JOIN results_finalisationaward a ON a.entry_id = e.id WHERE a.event_id = %s",
        [w["event"]],
    )


def ledger_clean(w: dict) -> bool:
    return (
        committed(verify.problems) == []
        and committed(lambda: verify.problems(list(w["people"]), strict_corrections=True)) == []
    )


def test_race_R1_two_finalisations_of_one_event_post_one_set_of_entries(monkeypatch, observer):
    w = world()
    committed(submit(w))
    results = pause_race(
        monkeypatch, observer, finalise(w), finalise(w), owner=service, name="after_event_locked"
    )
    assert results["first"][1]["replayed"] is False and results["second"][1]["replayed"] is True, results
    assert award_entries(observer, w) == 1 and state_of_event(observer, w) == "ADMIN_FINALIZED"
    assert (
        scalar(observer, "SELECT count(*) FROM results_eventfinalisation WHERE event_id = %s", [w["event"]])
        == 1
    )
    assert ledger_clean(w)


def test_race_R2_a_finalisation_against_an_unfinalisation_is_serialised_at_the_event(monkeypatch, observer):
    w = world()
    committed(submit(w))
    results = pause_race(
        monkeypatch, observer, finalise(w), unfinalise(w), owner=service, name="after_event_locked"
    )
    assert results["first"][1]["replayed"] is False
    # The unfinalisation pre-read no finalisation, so once it holds the event it sees one it did not plan for.
    assert results["second"][:2] == ("refused", 409), results
    assert state_of_event(observer, w) == "ADMIN_FINALIZED" and award_entries(observer, w) == 1
    committed(unfinalise(w))  # the retry the Admin makes after reloading
    assert state_of_event(observer, w) == "RESULTS_PENDING"
    assert ledger_clean(w)


def test_race_R3_a_submission_holding_the_gate_refuses_a_waiting_scan_and_writes_no_late_record(
    monkeypatch, observer
):
    """4.6e's R-3 with the real edge (its probe took the same locks): the scan takes the gate `FOR SHARE` and is
    refused once the submission has moved the event out of LIVE."""
    from apps.attendance import service as attendance_service
    from tests.attendance.helpers import payload_of, staff_member

    w = world()

    def make():
        event = RegisterableEvent.objects.get(pk=w["event"])
        staff = staff_member(Role.VOLUNTEER, event)
        return staff.pk, payload_of(Registration.objects.get(ref=w["refs"][0]), event)

    staff_id, payload = committed(make)

    def scan():
        return attendance_service.scan(
            actor_id=staff_id,
            body={"event_id": w["event"], "payload": payload, "device_label": None},
            session_key=None,
            correlation_id=uuid.uuid4(),
        )

    results = pause_race(monkeypatch, observer, submit(w), scan, owner=service, name="after_event_locked")
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409), results
    assert (
        scalar(observer, "SELECT count(*) FROM attendance_attendancerecord WHERE event_id = %s", [w["event"]])
        == 0
    )
    assert state_of_event(observer, w) == "RESULTS_PENDING"


def test_race_R4_a_submission_against_opening_a_market_never_leaves_an_open_market_behind(
    monkeypatch, observer
):
    w = world()
    market = committed(
        lambda: (
            prediction_service.create_market(
                actor_id=w["admin"],
                data=market_data(RegisterableEvent.objects.get(pk=w["event"])),
                correlation_id=cid(),
            ).market
        )
    )
    revision = market.revision

    def opener():
        return prediction_service.open_market(
            actor_id=w["admin"], ref=market.ref, revision=revision, correlation_id=cid()
        )

    results = pause_race(monkeypatch, observer, submit(w), opener, owner=service, name="after_event_locked")
    assert results["first"][0] == "ok" and results["second"][0] == "refused", results
    assert scalar(observer, "SELECT state FROM predictions_market WHERE id = %s", [market.pk]) == "DRAFT"
    assert state_of_event(observer, w) == "RESULTS_PENDING"
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM predictions_market WHERE event_id = %s AND state = 'OPEN'",
            [w["event"]],
        )
        == 0
    )


def test_race_R5_a_resubmission_against_a_finalisation_lets_exactly_one_win(monkeypatch, observer):
    w = world()
    committed(submit(w))
    results = pause_race(
        monkeypatch,
        observer,
        submit(w, revision=1, order=[1, 0]),
        finalise(w, revision=1),
        owner=service,
        name="after_event_locked",
    )
    assert results["first"][1]["result"].revision == 2
    assert results["second"][:2] == ("refused", 409) and results["second_errors"].get("expected_revision"), (
        results
    )
    assert state_of_event(observer, w) == "RESULTS_PENDING" and award_entries(observer, w) == 0
    committed(finalise(w, revision=2))
    # the winner is now the second registrant
    paid = scalar(
        observer, "SELECT participant_id FROM results_finalisationaward WHERE event_id = %s", [w["event"]]
    )
    assert paid == w["people"][1]


def _spend(participant_id: int, amount: int):
    def run():
        with posting([participant_id], Actor.participant(participant_id)) as session:
            session.debit(
                participant=participant_id,
                type=EntryType.CHALLENGE_ACCEPT_FEE,
                amount=amount,
                source=src(),
                correlation_id=cid(),
            )

    return run


def test_race_R6_a_finalisation_against_the_winners_own_spend_is_serialised_at_the_balance(
    monkeypatch, observer
):
    w = world()
    winner = w["people"][0]
    committed(lambda: credit(Account.objects.get(pk=winner), 20))
    committed(submit(w))
    results = pause_race(
        monkeypatch,
        observer,
        _spend(winner, 10),
        finalise(w),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    assert results["second"][0] == "ok", results
    assert (
        scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [winner]) == 40
    )  # 20 - 10 + 30
    assert ledger_clean(w)


def test_race_R7_an_unfinalisation_against_the_winners_spend_computes_the_clamp_under_the_balance_lock(
    monkeypatch, observer
):
    w = finalised(world())
    winner = w["people"][0]
    results = pause_race(
        monkeypatch,
        observer,
        _spend(winner, 25),
        unfinalise(w),
        owner=ledger_locks,
        name="after_balances_locked",
    )
    done = results["second"][1]
    assert [(r["recovered"], r["shortfall"]) for r in done["reversals"]] == [(5, 25)], results
    assert scalar(observer, "SELECT balance FROM ledger_balance WHERE participant_id = %s", [winner]) == 0
    assert ledger_clean(w)


def _reverse(admin: int, entry_ref: str):
    return lambda: corrections.request_reversal(
        actor_id=admin,
        transaction_id=entry_ref,
        reason="Race fix",
        request_key=f"race-fix-{uuid.uuid4().hex[:12]}",
        correlation_id=cid(),
    )


def _award_ref(observer, w) -> str:
    return scalar(
        observer,
        "SELECT e.ref FROM ledger_ledgerentry e JOIN results_finalisationaward a ON a.entry_id = e.id WHERE a.event_id = %s",
        [w["event"]],
    )


def test_race_R8_a_settlement_holding_the_event_refuses_the_waiting_reversal_request(monkeypatch, observer):
    w = finalised(world())
    ref = _award_ref(observer, w)
    results = pause_race(
        monkeypatch, observer, settle(w), _reverse(w["admin"], ref), owner=service, name="after_event_locked"
    )
    assert results["first"][0] == "ok" and results["second"][:2] == ("refused", 409), results
    assert state_of_event(observer, w) == "SETTLED"
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_reversalrequest r JOIN ledger_ledgerentry e ON e.id = r.target_entry_id WHERE e.ref = %s",
            [ref],
        )
        == 0
    )


def test_race_R8_a_reversal_request_holding_the_event_makes_the_settlement_wait_and_both_are_consistent(
    monkeypatch, observer
):
    w = finalised(world())
    ref = _award_ref(observer, w)
    results = pause_race(
        monkeypatch,
        observer,
        _reverse(w["admin"], ref),
        settle(w),
        owner=event_guard,
        name="after_event_share_locked",
    )
    assert results["first"][0] == "ok" and results["second"][0] == "ok", results
    assert state_of_event(observer, w) == "SETTLED"
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM ledger_reversalrequest r JOIN ledger_ledgerentry e ON e.id = r.target_entry_id WHERE e.ref = %s AND r.state = 'APPLIED'",
            [ref],
        )
        == 1
    )
    assert ledger_clean(w)


def test_race_R9_a_settlement_against_a_declaration_is_never_settled_with_one_pending(monkeypatch, observer):
    w = world()
    event = RegisterableEvent.objects.get(pk=w["event"])

    def open_one():
        made = prediction_service.create_market(
            actor_id=w["admin"], data=market_data(event), correlation_id=cid()
        ).market
        return prediction_service.open_market(
            actor_id=w["admin"], ref=made.ref, revision=made.revision, correlation_id=cid()
        ).market

    market = committed(open_one)

    def stake_once():
        staker = ledger_participant()  # not registered for the event: the market excludes registrants
        credit(staker, 100)
        return prediction_stake(staker, market, 1, 30)

    committed(stake_once)  # a stake keeps the declaration pending until the apply job runs
    committed(submit(w))  # closes the market
    committed(finalise(w))

    def declare():
        return prediction_service.declare(
            actor_id=w["admin"],
            ref=market.ref,
            revision=scalar_rev(market),
            winning_outcome=1,
            reason=None,
            void=False,
            correlation_id=cid(),
        )

    results = pause_race(
        monkeypatch, observer, declare, settle(w), owner=prediction_service, name="after_market_locked"
    )
    assert results["first"][0] == "ok", results
    # the unresolved-market blocker refuses the settlement: a pending declaration is not a settled market
    assert results["second"][0] == "refused" and results["second"][1] == 400, results
    assert state_of_event(observer, w) == "ADMIN_FINALIZED"


def scalar_rev(market) -> int:
    from apps.predictions.models import Market

    return Market.objects.get(pk=market.pk).revision


def test_race_R11_a_submission_holding_the_gate_refuses_a_waiting_payment_initiation(monkeypatch, observer):
    def make():
        with transaction.atomic():
            event = make_event(fee=5000, state="REGISTRATION_OPEN")
            payer = make_participant()
        order = checkout.submit(
            payer_id=payer.pk,
            entries=selection.Selection((selection.Entry(event.slug, None),), 5000),
            request_key=f"race-{uuid.uuid4().hex[:20]}",
            correlation_id=uuid.uuid4(),
        ).order
        RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE")
        return event.pk, payer.pk, order.ref

    event_id, payer_id, order_ref = committed(make)
    w = {"event": event_id, "admin": active_admin(), "refs": [], "people": []}
    body = {
        "expected_revision": 0,
        "placements": [],
        "notes": "No placings in this race.",
        "reason": "Race results",
    }

    def submission():
        return service.submit(actor_id=w["admin"], event_id=event_id, body=body, ctx=ctx())

    def pay():
        return initiation.initiate(
            payer=Account.objects.get(pk=payer_id),
            target_type="REGISTRATION_ORDER",
            target_ref=order_ref,
            key=f"race-{uuid.uuid4().hex[:16]}",
            correlation_id=cid(),
        )

    results = pause_race(monkeypatch, observer, submission, pay, owner=service, name="after_event_locked")
    assert results["first"][0] == "ok", results
    assert results["second"][:2] == ("refused", 409) and results["second"][2] == "RESERVATION_EXPIRED", (
        results
    )
    assert (
        scalar(
            observer,
            "SELECT count(*) FROM payments_payment WHERE target_id = (SELECT id FROM registrations_registrationorder WHERE ref = %s)",
            [order_ref],
        )
        == 0
    )
    assert state_of_event(observer, w) == "RESULTS_PENDING"


def test_race_R10_finalise_against_admin_cancellation_never_rewards_a_cancelled_entrant(
    monkeypatch, observer
):
    """R-10 (CP-5 + 4.6d): finalise holding G8 vs Admin direct cancellation of the placed 1st-place
    registration serialise cleanly: either finalise wins and the cancellation is refused 409, or the
    cancellation commits first and finalise refuses 409 PLACEMENT_NOT_LIVE with zero WINNER_REWARD."""
    from apps.registrations import cancellation

    w = world()
    committed(submit(w))
    winner_ref = w["refs"][0]

    def cancel_winner():
        return cancellation.cancel_registration(
            winner_ref,
            {"reason": "Disqualified"},
            actor=Account.objects.get(pk=w["admin"]),
            correlation_id=cid(),
        )

    results = pause_race(
        monkeypatch, observer, cancel_winner, finalise(w), owner=cancellation, name="after_row_read"
    )
    assert results["first"][0] == "ok", results
    assert results["second"][0] == "refused", results
    assert award_entries(observer, w) == 0
    assert (
        scalar(observer, "SELECT state FROM registrations_registration WHERE ref = %s", [winner_ref])
        == "CANCELLED"
    )
    assert state_of_event(observer, w) == "RESULTS_PENDING"
    assert ledger_clean(w)


def test_race_R10_team_submit_against_admin_team_cancellation_serialises_at_event(monkeypatch, observer):
    """R-10 (TEAM): submitting results holding G8 vs Admin whole-team cancellation on a TEAM event serialise:
    submit moves the event to RESULTS_PENDING and cancel_team refuses 409 RESULTS_PENDING."""
    from datetime import timedelta

    from django.utils import timezone

    from apps.registrations import features, intervention, invitations, keys
    from apps.registrations.models import Team, TeamMembership

    monkeypatch.setattr(features, "TEAM_CHECKOUT_ENABLED", True)

    def make_team_world():
        with transaction.atomic():
            event = make_event(
                fee=0,
                winner_coin_reward=40,
                participation_mode="TEAM",
                min_team_size=2,
                max_team_size=4,
                roster_lock_at=timezone.now() + timedelta(days=2),
            )
            leader = make_participant(sap_id=f"9{uuid.uuid4().int % 10_000_000:07d}")
            member = make_participant(sap_id=f"8{uuid.uuid4().int % 10_000_000:07d}")
        spec = selection.TeamSpec("RaceTeam", (keys.parse(member.sap_id),))
        res = checkout.submit(
            payer_id=leader.pk,
            entries=selection.Selection((selection.Entry(event.slug, None, spec),), 0),
            request_key=f"race-{uuid.uuid4().hex[:20]}",
            correlation_id=cid(),
        )
        team = Team.objects.get(order_id=res.order.pk)
        slot = TeamMembership.objects.get(team=team, account=member)
        invitations.accept(account_id=member.pk, ref=slot.ref, correlation_id=cid())
        lock_at = timezone.now() - timedelta(minutes=5)
        RegisterableEvent.objects.filter(pk=event.pk).update(state="LIVE", roster_lock_at=lock_at)
        Team.objects.filter(pk=team.pk).update(locked_at=lock_at)
        return {"event": event.pk, "team_ref": team.ref, "people": [leader.pk, member.pk]}

    w = committed(make_team_world)
    w["admin"] = active_admin()

    def sub():
        return service.submit(
            actor_id=w["admin"],
            event_id=w["event"],
            body={
                "expected_revision": 0,
                "placements": [{"position": 1, "team": w["team_ref"]}],
                "notes": "",
                "reason": "Team race",
            },
            ctx=ctx(),
        )

    def cancel():
        return intervention.cancel_team(
            w["team_ref"],
            {"reason": "Team race cancel"},
            actor=Account.objects.get(pk=w["admin"]),
            correlation_id=cid(),
        )

    results = pause_race(monkeypatch, observer, sub, cancel, owner=service, name="after_event_locked")
    assert results["first"][0] == "ok", results
    assert results["second"][:2] == ("refused", 409), results
    assert state_of_event(observer, w) == "RESULTS_PENDING"
    assert ledger_clean(w)
