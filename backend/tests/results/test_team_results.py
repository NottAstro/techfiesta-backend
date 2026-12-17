# ruff: noqa: S101, E501  (test assertions)
"""Team results (4.6f CP-5 / H-4) and RL-23 (b) blocker proofs (H-5):
* T-9: team submission by TM- ref, anchor-row liveness after leadership transfer, candidates read with redaction,
  ED-C26 equal split (`floor(R / n)` + remainder by ascending registration id, total capped at R),
  multi-recipient WINNER_REWARD postings & emails, unfinalise with shortfalls, settle/unsettle, results_verify.
* B-5: cancelled placed team blocks finalisation (`PLACEMENT_NOT_LIVE`) and reports in `verify.notices()`.
* H-5: real `registrations.pending_confirmations` blocks `finalise` & `settle`; real `held_rows_with_rewards` blocks
  `submit`; real `void_held_at_end` hook voids rewardless pending rows as SYSTEM when `submit` moves to
  RESULTS_PENDING."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.events.models import RegisterableEvent
from apps.ledger import verify as ledger_verify
from apps.ledger.models import LedgerEntry, ReversalRequest
from apps.notifications.models import EmailLog
from apps.registrations import verify as reg_verify
from apps.registrations.models import CapacityReservation, Registration, Team
from apps.results import blockers as result_blockers
from apps.results import verify as results_verify
from apps.results.models import EventFinalisation, EventResult, FinalisationAward, ResultPlacement
from tests.ledger.helpers import Actor, cid, posting, src
from tests.registrations.helpers import planted, send
from tests.registrations.test_team_confirmation import build, pay, rows_of_order, slot_of_ref
from tests.results.helpers import (
    audit_rows,
    balance_of,
    client_for,
    confirmed_in,
    coordinator_of,
    finalise,
    live_event,
    make_account,
    plant,
    post,
    settle,
    submit,
    unfinalise,
    unsettle,
    url,
)

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("settled", "team_on")]


def _admin():
    return client_for(make_account(Role.ADMIN))


def _move_live_past_lock(event: RegisterableEvent) -> None:
    RegisterableEvent.objects.filter(pk=event.pk).update(
        state="LIVE",
        roster_lock_at=timezone.now() - timedelta(minutes=5),
    )


def _submit_teams(client, event, team_refs, *, revision=0, reason="Team standings", notes=""):
    return post(
        client,
        url(event),
        {
            "expected_revision": revision,
            "placements": [{"position": i + 1, "team": ref} for i, ref in enumerate(team_refs)],
            "notes": notes,
            "reason": reason,
        },
    )


def _join_existing_event(event: RegisterableEvent, n_invitees: int):
    from tests.registrations.team_world import person, submit_team

    leader = person()
    invitees = [person() for _ in range(n_invitees)]
    c = client_for(leader)
    res = submit_team(c, event, [m.sap_id for m in invitees], name=f"Team-{leader.pk}")
    assert res.status_code == 201, res.content
    order = res.json()["order"]
    team_ref = order["line_items"][0]["team_id"]
    for m in invitees:
        acc = send(client_for(m), "POST", f"/api/invitations/{slot_of_ref(team_ref, m).ref}/accept", {})
        assert acc.status_code == 200, acc.content
    return leader, invitees, c, order["order_id"], team_ref


# --- T-9 & ED-C26: team placement, finalisation, unfinalisation, settle -------------------------------------


@pytest.mark.srs("FR-REG-40", "FR-REG-38")
@pytest.mark.srs("FR-REG-41", "FR-DATA-18", scope="infrastructure")
def test_team_results_submit_finalise_unfinalise_and_settle():
    # 4-member winning team with R = 50 -> [13, 13, 12, 12] (ED-C26 cap: sum == 50, never 52)
    leader1, invitees1, event, c1, o1, t1_ref = build(
        3, reward=0, min_size=2, max_size=5, lock_in=timedelta(days=2)
    )
    RegisterableEvent.objects.filter(pk=event.pk).update(winner_coin_reward=50)
    pay(c1, o1)

    # Second team (3 members): transfer leadership BEFORE RESULTS_PENDING so leader != founding payer (RF-6)
    leader2, invitees2, c2, o2, t2_ref = _join_existing_event(event, 2)
    pay(c2, o2)
    admin_client = _admin()
    m2_slot = slot_of_ref(t2_ref, invitees2[0])
    xfer = send(
        admin_client,
        "POST",
        f"/api/admin/teams/{t2_ref}/leader",
        {"member_id": m2_slot.ref, "reason": "Transfer before results"},
    )
    assert xfer.status_code == 200, xfer.content

    # Third team cancelled by Admin before results: must not appear in candidates and is refused if submitted
    _l3, _i3, c3, o3, t3_ref = _join_existing_event(event, 1)
    pay(c3, o3)
    assert (
        send(admin_client, "POST", f"/api/admin/teams/{t3_ref}/cancel", {"reason": "Withdrawn"}).status_code
        == 200
    )

    _move_live_past_lock(event)
    event.refresh_from_db()

    # Check in one member of t1 via real attendance scan so C-2 checked_in snapshot reads True on t1 and False on t2
    from tests.attendance.helpers import SCAN as SCAN_URL
    from tests.attendance.helpers import payload_of
    from tests.attendance.helpers import post as att_post

    t1_rows = rows_of_order(o1)
    scan_res = att_post(
        admin_client, SCAN_URL, {"event_id": event.pk, "payload": payload_of(t1_rows[1], event)}
    )
    assert scan_res.status_code == 200 and scan_res.json()["outcome"] == "CHECKED_IN", scan_res.content

    # Candidates read: scoped to live teams only, PII redacted
    coord = coordinator_of(event)
    coord_client = client_for(coord)
    cand_res = coord_client.get(url(event, "results/candidates"))
    assert cand_res.status_code == 200, cand_res.content
    cand_refs = {c["team"] for c in cand_res.json()["results"]}
    assert cand_refs == {t1_ref, t2_ref}
    text = cand_res.content.decode()
    for banned in ("@example.com", "sap_id", "mobile", "gender", "emergency", "medical", "accessib"):
        assert banned not in text.lower()
    assert [
        c["team"]
        for c in coord_client.get(url(event, "results/candidates") + f"?q={t2_ref}").json()["results"]
    ] == [t2_ref]

    # Cancelled team refused on submit (409 ELIGIBILITY_FAILED PLACEMENT_NOT_LIVE)
    bad = _submit_teams(coord_client, event, [t3_ref])
    assert bad.status_code == 409 and bad.json()["reason"] == "PLACEMENT_NOT_LIVE"
    assert "placements[0].team" in bad.json()["errors"]

    # Coordinator submits both teams (including leadership-transferred t2!)
    sub = _submit_teams(coord_client, event, [t1_ref, t2_ref], notes="Team finals")
    assert sub.status_code == 201, sub.content
    assert sub.json()["event"]["state"] == "RESULTS_PENDING"
    res_obj = EventResult.objects.get(event_id=event.pk)
    assert res_obj.participation_mode == "TEAM"
    p1, p2 = ResultPlacement.objects.filter(result=res_obj).order_by("position")
    assert (p1.team.ref, p1.registration_id, p1.participant_id, p1.checked_in_at_submission) == (
        t1_ref,
        None,
        None,
        True,
    )
    assert (p2.team.ref, p2.registration_id, p2.participant_id, p2.checked_in_at_submission) == (
        t2_ref,
        None,
        None,
        False,
    )

    # Read view shows placements, members and recipients_preview summing to R = 50
    page = admin_client.get(url(event)).json()
    assert page["total_preview"] == 50
    assert sorted(r["share"] for r in page["recipients_preview"]) == [12, 12, 13, 13]
    assert page["current"]["placements"][0]["team"] == t1_ref
    assert len(page["current"]["placements"][0]["members"]) == 4

    # Finalise as Admin (Coordinator cannot)
    assert finalise(coord_client, event, reward=50).status_code == 403
    fin_res = finalise(admin_client, event, reward=50)
    assert fin_res.status_code == 200, fin_res.content
    fin_body = fin_res.json()
    assert fin_body["total_issued"] == 50 and fin_body["event"]["state"] == "ADMIN_FINALIZED"
    fin = EventFinalisation.objects.get(event_id=event.pk)

    # Ascending registration id shares == [13, 13, 12, 12]
    awards = list(FinalisationAward.objects.filter(finalisation=fin).order_by("registration_id"))
    assert [(a.share, a.team_size) for a in awards] == [(13, 4), (13, 4), (12, 4), (12, 4)]
    assert [balance_of(r.participant) for r in t1_rows] == [13, 13, 12, 12]
    for m in [leader2, *invitees2]:
        assert balance_of(m) == 0

    winner_entries = LedgerEntry.objects.filter(source_type="event_finalisation", source_id=fin.ref)
    assert winner_entries.count() == 4 and len({e.correlation_id for e in winner_entries}) == 1
    assert EmailLog.objects.filter(template="event_winner", purpose=fin.ref).count() == 4

    # Settle & Unsettle work, and verify is completely clean
    assert results_verify.problems() == []
    assert results_verify.notices() == []
    assert ledger_verify.problems(strict_corrections=True) == []
    assert reg_verify.problems() == []
    assert settle(admin_client, event).status_code == 200
    assert unsettle(admin_client, event).status_code == 200

    # Tampered share on team award fails results_verify and blocks settlement
    plant(
        "UPDATE results_finalisationaward SET share = 14 WHERE id = (SELECT id FROM results_finalisationaward ORDER BY registration_id DESC LIMIT 1)"
    )
    assert any("disagree with expected" in p for p in results_verify.problems())
    assert result_blockers.winner_rewards_incomplete(event)[0].kind == "results.winner_rewards_incomplete"
    plant("UPDATE results_finalisationaward SET share = 12 WHERE share = 14")

    # Spend part of leader1's prize, then unfinalise -> shortfall recorded cleanly on all 4 reversals
    with posting([leader1], Actor.participant(leader1.pk)) as session:
        session.debit(
            participant=leader1.pk,
            type="CHALLENGE_ACCEPT_FEE",
            amount=10,
            source=src(),
            correlation_id=cid(),
        )
    unfin_res = unfinalise(admin_client, event, "Correction required")
    assert unfin_res.status_code == 200, unfin_res.content
    unfin_body = unfin_res.json()
    assert unfin_body["shortfall_total"] == 10
    assert unfin_body["event"]["state"] == "RESULTS_PENDING"
    assert [balance_of(r.participant) for r in t1_rows] == [0, 0, 0, 0]
    assert ReversalRequest.objects.filter(state="APPLIED").count() == 4
    assert results_verify.problems() == []
    assert ledger_verify.problems(strict_corrections=True) == []


@pytest.mark.srs("FR-REG-41", scope="infrastructure")
def test_team_reward_splits_ten_over_three_and_zero_and_skips_removed_member():
    # R = 10 over 3 -> [4, 3, 3]
    leader, invitees, event, client, o1, t1_ref = build(2, reward=0, lock_in=timedelta(days=2))
    RegisterableEvent.objects.filter(pk=event.pk).update(winner_coin_reward=10)
    pay(client, o1)
    admin = _admin()
    # Remove invitee[1] above min (3 -> 2 remaining confirmed >= min 2) -> R = 10 over 2 = [5, 5]
    assert (
        send(
            admin,
            "POST",
            f"/api/admin/teams/{t1_ref}/members/{slot_of_ref(t1_ref, invitees[1]).ref}/remove",
            {"reason": "Ineligible"},
        ).status_code
        == 200
    )
    _move_live_past_lock(event)
    assert _submit_teams(admin, event, [t1_ref]).status_code == 201
    assert finalise(admin, event, reward=10).status_code == 200
    assert (balance_of(leader), balance_of(invitees[0]), balance_of(invitees[1])) == (5, 5, 0)
    assert results_verify.problems() == []

    # Unremoved 3-member team with R = 10 -> [4, 3, 3]
    l2, i2, ev2, c2, o2, t2_ref = build(2, reward=0, lock_in=timedelta(days=2))
    RegisterableEvent.objects.filter(pk=ev2.pk).update(winner_coin_reward=10)
    pay(c2, o2)
    _move_live_past_lock(ev2)
    assert _submit_teams(admin, ev2, [t2_ref]).status_code == 201
    assert finalise(admin, ev2, reward=10).status_code == 200
    assert (balance_of(l2), balance_of(i2[0]), balance_of(i2[1])) == (4, 3, 3)

    # R = 0 -> 0 coins, 0 entries, 0 winner emails
    l3, i3, ev3, c3, o3, t3_ref = build(2, reward=0, lock_in=timedelta(days=2))
    RegisterableEvent.objects.filter(pk=ev3.pk).update(winner_coin_reward=0)
    pay(c3, o3)
    _move_live_past_lock(ev3)
    assert _submit_teams(admin, ev3, [t3_ref]).status_code == 201
    res0 = finalise(admin, ev3, reward=0)
    assert res0.status_code == 200 and res0.json()["total_issued"] == 0
    fn0 = EventFinalisation.objects.get(event_id=ev3.pk)
    assert LedgerEntry.objects.filter(source_id=fn0.ref).count() == 0
    assert EmailLog.objects.filter(template="event_winner", purpose=fn0.ref).count() == 0
    assert results_verify.problems() == []


def test_b5_cancelled_placed_team_blocks_finalisation_and_reports_verify_notice():
    leader, invitees, event, client, o1, t1_ref = build(1, reward=0, lock_in=timedelta(days=2))
    RegisterableEvent.objects.filter(pk=event.pk).update(winner_coin_reward=40)
    pay(client, o1)
    _l2, _i2, c2, o2, t2_ref = _join_existing_event(event, 1)
    pay(c2, o2)
    _move_live_past_lock(event)
    admin = _admin()
    assert _submit_teams(admin, event, [t1_ref, t2_ref]).status_code == 201

    # Simulate t1 cancelled after submission -> blocks finalise with B-5 PLACEMENT_NOT_LIVE
    t1 = Team.objects.get(ref=t1_ref)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CANCELLED', "
                "cancelled_at = statement_timestamp(), cancelled_by_id = participant_id, "
                "cancellation_reason = 'Cancelled' WHERE team_id = %s",
                [t1.pk],
            )
        ]
    )
    refused = finalise(admin, event, reward=40)
    assert refused.status_code == 409 and refused.json()["code"] == "ELIGIBILITY_FAILED"
    body = refused.json()
    assert body["reason"] == "PLACEMENT_NOT_LIVE"
    assert body["blockers"] == [
        {
            "kind": "results.placement_not_live",
            "count": 1,
            "message": "A placed team is no longer confirmed. Resubmit the results without it.",
            "refs": [t1_ref],
            "link": f"/events/{event.pk}/results",
        }
    ]
    assert any(t1_ref in n for n in results_verify.notices())
    # Resubmit with remaining live team t2 -> finalisation succeeds
    assert (
        _submit_teams(admin, event, [t2_ref], revision=1, reason="Remove cancelled team").status_code == 201
    )
    assert finalise(admin, event, revision=2, reward=40).status_code == 200
    assert results_verify.notices() == []


# --- H-5 (RL-23(b)): real-edge team blockers & void_held_at_end -------------------------------------------


@pytest.mark.srs("FR-CFG-17", "FR-REG-42", scope="infrastructure")
def test_h5_real_pending_team_confirmations_blocks_finalise_and_settle_and_submit_voids_held():
    # 1. Submit -> LIVE with a rewardless PENDING_TEAM_CONFIRMATION team voids it EVENT_ENDED via hook (RL-23(a))
    leader_h, _i_h, event, c_h, o_h, t_h_ref = build(
        2, reward=0, min_size=2, accept=False, lock_in=timedelta(days=2)
    )
    pay(c_h, o_h)
    _l_live, _i_live, c_live, o_live, t_live_ref = _join_existing_event(event, 1)
    pay(c_live, o_live)
    # Pre-create a second unpaid team before leaving REGISTRATION_OPEN so we can plant a newly arriving
    # PENDING_TEAM_CONFIRMATION row after RESULTS_PENDING to prove H-5 RL-23(b) on finalise & settle.
    l_pend, _i_pend, c_p, o_p, _t_p_ref = _join_existing_event(event, 1)
    _move_live_past_lock(event)
    RegisterableEvent.objects.filter(pk=event.pk).update(winner_coin_reward=20)
    admin = _admin()

    assert Registration.objects.get(order__ref=o_h).state == "PENDING_TEAM_CONFIRMATION"
    taken_before = RegisterableEvent.objects.get(pk=event.pk).places_taken
    sub = _submit_teams(admin, event, [t_live_ref])
    assert sub.status_code == 201, sub.content
    reg_h = Registration.objects.get(order__ref=o_h)
    assert (reg_h.state, reg_h.void_reason) == ("VOID", "EVENT_ENDED")
    assert RegisterableEvent.objects.get(pk=event.pk).places_taken == taken_before - 1
    assert audit_rows(AuditAction.RESULTS_SUBMITTED, event).get().metadata["voided_held"] == 1
    assert AuditLog.objects.filter(
        action=AuditAction.REGISTRATION_VOIDED, target_id=reg_h.ref, actor_role="SYSTEM"
    ).exists()

    # 2. A newly arrived/planted PENDING_TEAM_CONFIRMATION row in RESULTS_PENDING blocks finalise (`ADMIN_FINALIZED`)
    reg_p = Registration.objects.get(order__ref=o_p, participant=l_pend)
    planted(
        [
            (
                "UPDATE registrations_registrationorder SET state = 'PAID', paid_at = statement_timestamp() WHERE ref = %s",
                [o_p],
            ),
            (
                "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', is_paid = true, "
                "paid_at = statement_timestamp(), held_reason = 'TEAM_SIZE', held_at = statement_timestamp() "
                "WHERE id = %s",
                [reg_p.pk],
            ),
        ]
    )
    blocked_fin = finalise(admin, event, reward=20)
    assert blocked_fin.status_code == 400 and blocked_fin.json()["reason"] == "BLOCKED"
    blocker_fin = blocked_fin.json()["blockers"][0]
    assert blocker_fin["kind"] == "registrations.pending_confirmations"
    assert reg_p.ref in blocker_fin["refs"]
    assert blocker_fin["link"] == f"/events/{event.pk}/registrations"

    # Once voided/resolved, finalisation succeeds; if another PENDING_TEAM_CONFIRMATION exists in ADMIN_FINALIZED,
    # settle (RF-12) re-runs ADMIN_FINALIZED providers and blocks SETTLED too.
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'VOID', void_reason = 'ORDER_FAILED', "
                "voided_at = statement_timestamp(), held_reason = NULL, held_at = NULL WHERE id = %s",
                [reg_p.pk],
            )
        ]
    )
    assert finalise(admin, event, reward=20).status_code == 200
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'PENDING_TEAM_CONFIRMATION', void_reason = NULL, "
                "voided_at = NULL, held_reason = 'TEAM_SIZE', held_at = statement_timestamp() WHERE id = %s",
                [reg_p.pk],
            )
        ]
    )
    blocked_settle = settle(admin, event)
    assert blocked_settle.status_code == 400 and blocked_settle.json()["reason"] == "BLOCKED"
    assert [b["kind"] for b in blocked_settle.json()["blockers"]] == ["registrations.pending_confirmations"]


def test_h5_held_rows_with_rewards_blocks_live_to_results_pending_submission():
    leader, invitees, event, client, o1, t1_ref = build(
        2, reward=30, min_size=2, max_size=4, lock_in=timedelta(days=2)
    )
    pay(client, o1)
    # Remove 1 accepted member of a 3-person confirmed team when size == 2 -> let's build a 2-person min=2 team
    l_hold, inv_hold, c_hold, o_hold, t_hold_ref = _join_existing_event(event, 1)
    pay(c_hold, o_hold)
    # Participant removes invited member below min 2 (ED-C19(c) + ED-37): leader stays PENDING_TEAM_CONFIRMATION with unreversed base_coins_awarded > 0!
    rem = send(
        client_for(l_hold),
        "DELETE",
        f"/api/teams/{t_hold_ref}/members/{slot_of_ref(t_hold_ref, inv_hold[0]).ref}",
    )
    assert rem.status_code == 200, rem.content
    reg_held = Registration.objects.get(order__ref=o_hold, participant=l_hold)
    assert reg_held.state == "PENDING_TEAM_CONFIRMATION" and reg_held.base_coins_awarded > 0

    _move_live_past_lock(event)
    # Release active capacity reservation assertions / try submitting results while demoted row keeps reward:
    admin = _admin()
    refused = _submit_teams(admin, event, [t1_ref])
    assert refused.status_code == 400 and refused.json()["reason"] == "BLOCKED"
    blocker = refused.json()["blockers"][0]
    assert blocker["kind"] == "registrations.held_rows_with_rewards"
    assert reg_held.ref in blocker["refs"]
    assert blocker["link"] == f"/events/{event.pk}/registrations"
    assert CapacityReservation.objects.filter(order__ref=o1).exists()

    # FR-REG-38, the other half: placed participants of a solo event, in order, with notes
    solo = live_event()
    (_, first), (_, second) = confirmed_in(solo), confirmed_in(solo)
    placed = submit(client_for(coordinator_of(solo)), solo, [second, first], notes="Solo standings")
    assert placed.status_code == 201, placed.content
    stored = EventResult.objects.get(event_id=solo.pk)
    assert stored.notes == "Solo standings"
    in_order = ResultPlacement.objects.filter(result=stored).order_by("position")
    assert [(p.registration.ref, p.position) for p in in_order] == [(second.ref, 1), (first.ref, 2)]
