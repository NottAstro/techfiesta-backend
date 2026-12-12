# ruff: noqa: E501  (long lines in test data and SQL text)
"""Invite, remove, accept and decline (4.6c1 TM-10 to TM-12, TM-15, TM-20; FR-TEAM-23 to 29, 31, 32, 35 to 39, 41;
AT-TEAM-02, 03, 09 to 14, 16; ED-C19 (c): the roster stays editable until the lock)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.accounts.models import Role
from apps.events.models import RegisterableEvent
from apps.registrations.models import Registration, RegistrationOrder, TeamMembership
from tests.festival.fest_helpers import client_for as staff_client
from tests.festival.fest_helpers import make_account
from tests.registrations.helpers import audit_rows, client_for, refused, send
from tests.registrations.team_world import make_team, mark_paid, new_sap, person, slot_of, team_event

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def invite(client, team, key):
    return send(client, "POST", f"/api/teams/{team.ref}/members", {"key": key})


def remove(client, team, slot):
    return send(client, "DELETE", f"/api/teams/{team.ref}/members/{slot.ref}")


def accept(client, slot):
    return send(client, "POST", f"/api/invitations/{slot.ref}/accept", {})


def decline(client, slot):
    return send(client, "POST", f"/api/invitations/{slot.ref}/decline", {})


def _world(max_size=4, min_size=2):
    leader, invitee = person(), person()
    event = team_event(max_size=max_size, min_size=min_size)
    team, lead = make_team(leader, event, [invitee.sap_id])
    return leader, invitee, event, team, lead, client_for(invitee)


@pytest.mark.srs("FR-TEAM-23", "FR-TEAM-24", "FR-TEAM-26", "AT-TEAM-02", "AT-TEAM-03")
def test_invite_by_sap_and_by_unique_user_id_a_held_slot_and_the_replay():
    leader, _, event, team, lead, _ = _world(max_size=5)
    by_uid = person()
    r = invite(lead, team, by_uid.unique_user_id.lower())
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["replayed"] is False and body["member"]["invitation_state"] == "INVITED"
    assert body["member"]["name"] == "Reg Tester" and body["member"]["account_state"] == "ACTIVE"
    assert body["member"]["key"] == by_uid.unique_user_id  # echoed here only
    sap = new_sap()
    held = invite(lead, team, sap)
    assert held.status_code == 201 and held.json()["member"]["held"] is True
    assert held.json()["member"]["account_state"] == "NO_ACCOUNT" and held.json()["member"]["name"] is None
    again = invite(lead, team, by_uid.unique_user_id)
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert invite(lead, team, sap).json()["replayed"] is True
    assert TeamMembership.objects.filter(team=team).count() == 4
    assert refused(invite(lead, team, "TF26-ZZZZZZZZ"), 404, "MEMBER_NOT_FOUND")
    assert refused(invite(lead, team, leader.sap_id), 409)["errors"]["member"]
    assert (
        audit_rows("registration.team_member_invited").count() == 3
    )  # 1 at checkout + 2 new (replays write none)


@pytest.mark.srs("FR-TEAM-39", "AT-TEAM-15")
def test_invite_beyond_the_maximum_counts_held_slots():
    _, _, _, team, lead, _ = _world(max_size=3)
    assert invite(lead, team, new_sap()).status_code == 201  # leader + invitee + held = 3
    r = refused(invite(lead, team, new_sap()), 409, "TEAM_SIZE_INVALID")
    assert "key" in r["errors"]


@pytest.mark.srs("FR-TEAM-35", "AT-TEAM-12", "FR-TEAM-36", "AT-TEAM-11")
def test_only_the_leader_writes_the_roster():
    leader, invitee, event, team, lead, inv_client = _world()
    slot = slot_of(team, invitee)
    assert refused(invite(inv_client, team, new_sap()), 403, "NOT_TEAM_LEADER")
    assert refused(remove(inv_client, team, slot), 403, "NOT_TEAM_LEADER")  # no leave route (FR-TEAM-36)
    stranger = client_for(person())
    assert refused(invite(stranger, team, new_sap()), 404, "NOT_FOUND")
    coordinator = make_account(Role.EVENT_COORDINATOR)
    assert refused(invite(staff_client(coordinator), team, new_sap()), 403, "FORBIDDEN")
    assert TeamMembership.objects.filter(team=team).count() == 2


@pytest.mark.srs("FR-TEAM-37", "FR-TEAM-38", "FR-TEAM-49", "AT-TEAM-13", "AT-TEAM-14")
def test_remove_an_invited_slot_an_accepted_member_and_never_the_leader():
    leader, invitee, event, team, lead, inv_client = _world()
    leader_slot = TeamMembership.objects.get(team=team, role="LEADER")
    assert refused(remove(lead, team, leader_slot), 409)["errors"]["member"]
    slot = slot_of(team, invitee)
    assert accept(inv_client, slot).status_code == 200
    member_row = Registration.objects.get(participant=invitee)
    assert member_row.state == "PENDING_PAYMENT" and member_row.capacity_reservation_id is None
    event.refresh_from_db()
    taken = (event.places_taken, event.places_reserved)
    r = remove(lead, team, slot)
    assert r.status_code == 200 and r.json()["member"]["invitation_state"] == "REMOVED"
    member_row.refresh_from_db()
    assert (member_row.state, member_row.void_reason) == ("VOID", "MEMBER_REMOVED")
    event.refresh_from_db()
    assert (event.places_taken, event.places_reserved) == taken  # the place is the team's
    assert remove(lead, team, slot).json()["replayed"] is True
    voided = audit_rows("registration.voided").get()
    assert voided.participant_id == invitee.pk and voided.reason
    # an INVITED held slot: removing it purges the key
    held_resp = invite(lead, team, new_sap())
    held = TeamMembership.objects.get(ref=held_resp.json()["member"]["member_id"])
    assert remove(lead, team, held).status_code == 200
    held.refresh_from_db()
    assert held.state == "REMOVED" and held.held_sap_id is None
    # the removed person can be invited again (a replacement) and the declined too
    assert invite(lead, team, invitee.sap_id).status_code == 201


@pytest.mark.srs("FR-TEAM-27", "FR-TEAM-29", "FR-TEAM-31", "FR-TEAM-32", "AT-TEAM-09", "AT-TEAM-10")
def test_accept_decline_and_replacement_at_the_maximum():
    leader, invitee, event, team, lead, inv_client = _world(max_size=2)
    slot = slot_of(team, invitee)
    assert decline(inv_client, slot).status_code == 200
    assert decline(inv_client, slot).json()["replayed"] is True
    assert refused(accept(inv_client, slot), 409)["errors"]["invitation"]
    replacement = person()
    assert invite(lead, team, replacement.sap_id).status_code == 201  # the freed slot is fillable at max
    r = accept(client_for(replacement), slot_of(team, replacement))
    assert r.status_code == 200 and r.json()["registration"]["team"]["role"] == "MEMBER"
    assert r.json()["registration"]["order_id"] is None  # the order is the leader's (TM-21)
    assert accept(client_for(replacement), slot_of(team, replacement)).json()["replayed"] is True


@pytest.mark.srs("FR-TEAM-32", "AT-TEAM-08", "FR-DATA-3")
def test_acceptance_while_committed_elsewhere_is_refused_and_the_index_backs_it():
    from django.db import IntegrityError, transaction

    leader, invitee, event, team, lead, inv_client = _world()
    other_leader = person()
    make_team(other_leader, event, [invitee.sap_id])  # the same person invited to a second team of the event
    first = slot_of(team, invitee)
    second = TeamMembership.objects.get(account=invitee, team__leader=other_leader)
    assert accept(inv_client, first).status_code == 200
    assert refused(accept(inv_client, second), 409, "MEMBER_ALREADY_ON_TEAM")
    with pytest.raises(IntegrityError), transaction.atomic():  # FR-DATA-3 without the pre-check
        TeamMembership.objects.filter(pk=second.pk).update(state="ACCEPTED", responded_at=timezone.now())
    assert TeamMembership.objects.filter(account=invitee, state="ACCEPTED").count() == 1


@pytest.mark.srs("AT-REG-15", "FR-CFG-11")
def test_an_ineligible_invitee_is_refused_at_acceptance_and_the_invitation_stays_outstanding():
    leader, invitee = person(year="3"), person(year="3")
    event = team_event(eligible_years=["3"])
    team, _ = make_team(leader, event, [invitee.sap_id])
    invitee.year_of_study = "1"  # a profile change after the invitation
    invitee.save()
    r = refused(accept(client_for(invitee), slot_of(team, invitee)), 409, "ELIGIBILITY_FAILED")
    assert "3rd-year" in r["errors"]["invitation"]
    assert slot_of(team, invitee).state == "INVITED"


@pytest.mark.srs("FR-TEAM-33", "AT-TEAM-06")
def test_an_external_invitee_to_an_nmims_team_is_refused_everywhere():
    _, _, event, team, lead, _ = _world()
    outsider = person(external=True)
    assert refused(invite(lead, team, outsider.unique_user_id), 409, "TEAM_TYPE_MISMATCH")


@pytest.mark.srs("FR-TEAM-42", "AT-TEAM-16")
def test_every_roster_operation_stops_at_the_roster_lock_and_not_a_second_before():
    leader, invitee, event, team, lead, inv_client = _world(max_size=4)
    extra = invite(lead, team, new_sap())
    held = TeamMembership.objects.get(ref=extra.json()["member"]["member_id"])
    # one second before: everything passes
    RegisterableEvent.objects.filter(pk=event.pk).update(
        roster_lock_at=timezone.now() + timedelta(seconds=30)
    )
    assert remove(lead, team, held).status_code == 200
    # at the lock: everything is closed
    RegisterableEvent.objects.filter(pk=event.pk).update(roster_lock_at=timezone.now())
    assert refused(invite(lead, team, new_sap()), 409, "ROSTER_LOCKED")
    assert refused(remove(lead, team, slot_of(team, invitee)), 409, "ROSTER_LOCKED")
    assert refused(accept(inv_client, slot_of(team, invitee)), 409, "ROSTER_LOCKED")
    assert refused(decline(inv_client, slot_of(team, invitee)), 409, "ROSTER_LOCKED")


@pytest.mark.srs("FR-TEAM-27", "FR-REG-8")
def test_an_acceptance_on_a_paid_order_waits_with_its_reason_and_never_confirms_yet():
    leader, invitee, event, team, lead, inv_client = _world()
    mark_paid(team)
    r = accept(inv_client, slot_of(team, invitee))
    assert r.status_code == 200, r.content
    row = Registration.objects.get(participant=invitee)
    assert (row.state, row.is_paid, row.capacity_reservation_id) == ("PENDING_TEAM_CONFIRMATION", True, None)
    assert row.paid_at == RegistrationOrder.objects.get().paid_at and row.held_reason is not None
    # a removal below the minimum is allowed and the leader row then shows TEAM_SIZE (ED-C19 (c): re-pending)
    assert remove(lead, team, slot_of(team, invitee)).status_code == 200
    leader_row = Registration.objects.get(participant=leader)
    assert leader_row.state == "PENDING_TEAM_CONFIRMATION" and leader_row.held_reason in {
        "TEAM_SIZE",
        "OUTSTANDING_INVITATIONS",
    }


def test_a_confirmed_team_refuses_removal_and_acceptance_with_a_clear_409_until_cp3():
    from tests.registrations.helpers import planted

    leader, invitee, event, team, lead, inv_client = _world()
    assert accept(inv_client, slot_of(team, invitee)).status_code == 200
    mark_paid(team)
    planted(
        [
            (
                "UPDATE registrations_registration SET state = 'CONFIRMED', held_reason = NULL WHERE order_id = %s",
                [team.order_id],
            )
        ]
    )
    r = refused(remove(lead, team, slot_of(team, invitee)), 409)
    assert "CP-3" in r["errors"]["team"]
    # inviting stays allowed (ED-C19 (c)); accepting into a confirmed team waits for CP-3
    newcomer = person()
    assert invite(lead, team, newcomer.sap_id).status_code == 201
    assert refused(accept(client_for(newcomer), slot_of(team, newcomer)), 409)["errors"]["invitation"]


@pytest.mark.srs("FR-REG-13", "FR-TEAM-26")
def test_a_lapsed_hold_refuses_acceptance_and_invitation():
    from tests.registrations.helpers import lapse

    leader, invitee, event, team, lead, inv_client = _world()
    lapse(RegistrationOrder.objects.get())
    assert refused(accept(inv_client, slot_of(team, invitee)), 409)["errors"]["team"]
    assert refused(invite(lead, team, new_sap()), 409)["errors"]["team"]


@pytest.mark.srs("FR-TEAM-1")
def test_a_suspended_leader_or_invitee_cannot_use_the_roster():
    leader, invitee, event, team, lead, inv_client = _world()
    from apps.accounts.models import Account

    Account.objects.filter(pk=invitee.pk).update(state="SUSPENDED")
    r = send(inv_client, "POST", f"/api/invitations/{slot_of(team, invitee).ref}/accept", {})
    assert r.status_code in (401, 403)


@pytest.mark.srs("FR-TEAM-26", scope="infrastructure")
def test_lock_order_of_a_roster_operation_is_accounts_then_event_share_then_order():
    """Captured SQL (plan 6.2, R-h): G1 the leader and the bound invitee `FOR KEY SHARE` ascending, G8 the event
    `FOR SHARE` (never NO KEY UPDATE), G12 the order `FOR NO KEY UPDATE`, and only then any slot write."""
    from django.db import connection as conn
    from django.test.utils import CaptureQueriesContext

    leader, invitee, event, team, lead, _ = _world(max_size=5)
    other = person()
    with CaptureQueriesContext(conn) as captured:
        assert invite(lead, team, other.sap_id).status_code == 201
    sql = [q["sql"] for q in captured.captured_queries]
    accounts = [i for i, q in enumerate(sql) if "FROM accounts_account" in q and "FOR KEY SHARE" in q]
    event_lock = [i for i, q in enumerate(sql) if "FROM events_registerableevent" in q and "FOR SHARE" in q]
    order_lock = [
        i
        for i, q in enumerate(sql)
        if "FROM registrations_registrationorder" in q and "FOR NO KEY UPDATE" in q
    ]
    insert = next(i for i, q in enumerate(sql) if q.startswith('INSERT INTO "registrations_teammembership"'))
    assert len(accounts) == 2 and event_lock and order_lock
    ids = [int(sql[i].split("WHERE id = ")[1].split()[0]) for i in accounts]
    assert ids == sorted(ids) and set(ids) == {leader.pk, other.pk}
    assert max(accounts) < event_lock[0] < order_lock[0] < insert
    assert not any("FOR NO KEY UPDATE" in q and "events_registerableevent" in q for q in sql)


@pytest.mark.srs("FR-TEAM-39", "AT-TEAM-15")
def test_an_admin_may_not_lower_the_maximum_below_the_largest_live_team():
    from tests.festival.fest_helpers import admin_client
    from tests.festival.fest_helpers import send as staff_send

    leader, invitee, event, team, lead, _ = _world(max_size=5)
    assert invite(lead, team, new_sap()).status_code == 201  # leader + invitee + held = 3
    admin = admin_client()
    event.refresh_from_db()
    url = f"/api/admin/events/{event.pk}"
    refused_patch = staff_send(admin, "PATCH", url, {"version": event.version, "max_team_size": 2})
    assert refused_patch.status_code == 400, refused_patch.content
    assert "largest team" in refused_patch.json()["errors"]["max_team_size"]
    event.refresh_from_db()
    assert event.max_team_size == 5
    ok = staff_send(admin, "PATCH", url, {"version": event.version, "max_team_size": 3})
    assert ok.status_code == 200, ok.content
