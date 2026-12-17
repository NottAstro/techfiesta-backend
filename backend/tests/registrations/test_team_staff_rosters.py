# ruff: noqa: E501, S101
"""4.6c2 staff team rosters and at-risk report (plan §21; FR-TEAM-45, AT-TEAM-19, FR-TEAM-52, ED-08)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.events.models import EventStaffAssignment, StaffKind
from apps.registrations.models import TeamMembership
from tests.registrations.helpers import (
    client_for,
    make_account,
    refused,
    send,
)
from tests.registrations.team_world import make_team, new_sap, person, submit_team, team_event
from tests.registrations.test_team_confirmation import pay, slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def _coordinator(admin, *events):
    account = make_account(Role.EVENT_COORDINATOR)
    for event in events:
        EventStaffAssignment.objects.create(
            event=event, account=account, kind=StaffKind.EVENT_COORDINATOR, assigned_by=admin
        )
    return account, client_for(account)


@pytest.fixture
def world():
    admin = make_account(Role.ADMIN)
    mine = team_event(min_size=2, max_size=4, base_coin_reward=40)
    other = team_event(min_size=2, max_size=4, base_coin_reward=20)
    leader = person(full_name="Leader One")
    member = person(full_name="Member Two")
    sap = new_sap()
    team, lead_client = make_team(leader, mine, [member.sap_id, sap], name="Vector Squad")
    other_leader, other_member = person(), person()
    other_team, _ = make_team(other_leader, other, [other_member.sap_id], name="Foreign Squad")
    coord_acc, coord_client = _coordinator(admin, mine)
    return {
        "admin_acc": admin,
        "admin": client_for(admin),
        "coord_acc": coord_acc,
        "coord": coord_client,
        "mine": mine,
        "other": other,
        "team": team,
        "other_team": other_team,
        "leader": leader,
        "lead_client": lead_client,
        "member": member,
        "sap": sap,
    }


@pytest.mark.srs("FR-TEAM-52", "FR-RBAC-6", "ED-08")
def test_admin_and_assigned_coordinator_read_rosters_with_minimal_identity_only(world):
    mine = world["mine"]
    res = world["coord"].get(f"/api/admin/events/{mine.pk}/teams")
    assert res.status_code == 200, res.content
    body = res.json()
    assert body["ok"] is True and body["count"] == 1
    row = body["results"][0]
    assert row["team_id"] == world["team"].ref and row["state"] == "AWAITING_PAYMENT"
    assert row["size"]["current"] == 3 and row["size"]["min"] == 2 and row["size"]["max"] == 4

    # Detail route works for assigned Coordinator and Admin
    detail = world["coord"].get(f"/api/admin/teams/{world['team'].ref}")
    assert detail.status_code == 200 and detail.json()["team"]["team_id"] == world["team"].ref

    # 4.6a2/I2 (17 December 2026): no order reference in any staff team shape
    for resp in (res, detail, world["admin"].get(f"/api/admin/teams/{world['team'].ref}")):
        assert "order_id" not in resp.content.decode() and '"OR-' not in resp.content.decode()

    # Live name edit appears immediately (FR-TEAM-52)
    world["member"].full_name = "Member Two Renamed"
    world["member"].save(update_fields=["full_name"])
    names = [
        m["name"]
        for m in world["coord"].get(f"/api/admin/teams/{world['team'].ref}").json()["team"]["members"]
    ]
    assert "Member Two Renamed" in names

    # No SAP ID, email or mobile leaks anywhere; held slot hides SAP key
    for resp in (res, detail):
        raw = resp.content.decode()
        for secret in (
            world["sap"],
            world["leader"].sap_id,
            world["leader"].email,
            world["member"].sap_id,
            world["member"].email,
        ):
            assert secret not in raw
    held = [m for m in detail.json()["team"]["members"] if m["account_state"] == "NOT_ACTIVATED"]
    assert len(held) == 1 and held[0]["name"] is None and held[0]["unique_user_id"] is None


@pytest.mark.srs("FR-RBAC-6", "ED-08")
def test_coordinator_scope_and_other_roles_refused(world):
    mine, other = world["mine"], world["other"]
    # Coordinator is refused on unassigned event's list & at-risk, and 404 on foreign team detail
    assert world["coord"].get(f"/api/admin/events/{other.pk}/teams").status_code == 403
    assert world["coord"].get(f"/api/admin/events/{other.pk}/teams/at-risk").status_code == 403
    assert world["coord"].get(f"/api/admin/teams/{world['other_team'].ref}").status_code == 404

    # Coordinator cannot perform any 4.6d2 intervention write (ED-08 read-only)
    member_ref = TeamMembership.objects.filter(team=world["team"], role="MEMBER").first().ref
    assert (
        send(
            world["coord"], "POST", f"/api/admin/teams/{world['team'].ref}/cancel", {"reason": "No"}
        ).status_code
        == 403
    )
    assert (
        send(
            world["coord"],
            "POST",
            f"/api/admin/teams/{world['team'].ref}/members/{member_ref}/remove",
            {"reason": "No"},
        ).status_code
        == 403
    )

    # All other roles + anonymous refused 403 / 401
    for role in (Role.COIN_MANAGER, Role.SIDEQUEST_MANAGER, Role.VOLUNTEER, Role.VENDOR, Role.PARTICIPANT):
        client = client_for(make_account(role))
        for url in (
            f"/api/admin/events/{mine.pk}/teams",
            f"/api/admin/events/{mine.pk}/teams/at-risk",
            f"/api/admin/teams/{world['team'].ref}",
        ):
            assert client.get(url).status_code == 403, (role, url)
    assert Client().get(f"/api/admin/events/{mine.pk}/teams").status_code in (401, 403)

    # Degraded Coordinator standing loses access immediately
    Account.objects.filter(pk=world["coord_acc"].pk).update(security_state=SecurityState.MUST_CHANGE_PASSWORD)
    assert world["coord"].get(f"/api/admin/events/{mine.pk}/teams").status_code in (401, 403)


def test_enum_filters_and_single_snapshot_readonly(world):
    mine = world["mine"]
    admin = world["admin"]
    assert admin.get(f"/api/admin/events/{mine.pk}/teams?state=AWAITING_PAYMENT").json()["count"] == 1
    assert admin.get(f"/api/admin/events/{mine.pk}/teams?state=CONFIRMED").json()["count"] == 0
    for bad in ("state=NOPE", "state=confirmed", "state=a%00b", "held_reason=BOGUS", "held_reason=a%00b"):
        body = refused(admin.get(f"/api/admin/events/{mine.pk}/teams?{bad}"))
        assert body["errors"]
    assert admin.get(f"/api/admin/events/{mine.pk}/teams?page=9").status_code == 404

    with CaptureQueriesContext(connection) as queries:
        r = admin.get(f"/api/admin/events/{mine.pk}/teams/at-risk")
        assert r.status_code == 200
    writes = [
        q["sql"].upper() for q in queries if q["sql"].upper().startswith(("INSERT", "UPDATE", "DELETE"))
    ]
    assert not [s for s in writes if "REGISTRATIONS_" in s or "AUDIT" in s]


@pytest.mark.srs("FR-TEAM-45", "AT-TEAM-19")
def test_at_risk_report_surfaces_every_live_blocker_and_ready_at_lock():
    admin = make_account(Role.ADMIN)
    event = team_event(min_size=3, max_size=4, base_coin_reward=40)
    event.eligible_years = ["3", "4"]
    event.save(update_fields=["eligible_years"])

    # Team A: 1 leader (year 3), 1 invited bound inactive, 1 accepted then edited to ineligible year "1",
    # 1 held SAP pending -> hits OUTSTANDING_INVITATIONS, ACCOUNT_NOT_ACTIVE, TEAM_SIZE, INELIGIBLE.
    leader_a = person(year="3")
    inelig = person(year="3")
    inact = person(year="3")
    held_sap = new_sap()
    res_a = submit_team(
        client_for(leader_a), event, [inelig.sap_id, inact.sap_id, held_sap], name="At Risk A"
    )
    assert res_a.status_code == 201
    team_a = res_a.json()["order"]["line_items"][0]["team_id"]
    send(client_for(inelig), "POST", f"/api/invitations/{slot_of_ref(team_a, inelig).ref}/accept", {})
    Account.objects.filter(pk=inact.pk).update(state=AccountState.SUSPENDED)
    Account.objects.filter(pk=inelig.pk).update(year_of_study="1")

    # Team B: 3 eligible accepted members, paid while invite was open, then invite declined ->
    # ready to confirm at lock ("READY_CONFIRMS_AT_LOCK").
    b_lead = person(year="3")
    b1 = person(year="3")
    b2 = person(year="3")
    b3 = person(year="3")
    res_b = submit_team(client_for(b_lead), event, [b1.sap_id, b2.sap_id, b3.sap_id], name="Ready B")
    assert res_b.status_code == 201
    order_b = res_b.json()["order"]["order_id"]
    team_b = res_b.json()["order"]["line_items"][0]["team_id"]
    send(client_for(b1), "POST", f"/api/invitations/{slot_of_ref(team_b, b1).ref}/accept", {})
    send(client_for(b2), "POST", f"/api/invitations/{slot_of_ref(team_b, b2).ref}/accept", {})
    pay(client_for(b_lead), order_b)
    send(client_for(b3), "POST", f"/api/invitations/{slot_of_ref(team_b, b3).ref}/decline", {})

    r = client_for(admin).get(f"/api/admin/events/{event.pk}/teams/at-risk")
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["count"] == 2 and body["roster_locked"] is False
    by_id = {row["team_id"]: row for row in body["results"]}

    row_a = by_id[team_a]
    codes_a = {item["code"]: item for item in row_a["reasons"]}
    assert set(codes_a) == {"OUTSTANDING_INVITATIONS", "ACCOUNT_NOT_ACTIVE", "TEAM_SIZE", "INELIGIBLE"}
    assert codes_a["OUTSTANDING_INVITATIONS"]["count"] == 2  # inact INVITED + held_sap INVITED
    assert codes_a["ACCOUNT_NOT_ACTIVE"]["count"] == 1
    assert codes_a["ACCOUNT_NOT_ACTIVE"]["members"][0]["unique_user_id"] == inact.unique_user_id
    assert codes_a["TEAM_SIZE"]["current"] == 2 and codes_a["TEAM_SIZE"]["min"] == 3
    assert codes_a["INELIGIBLE"]["count"] == 1
    assert codes_a["INELIGIBLE"]["members"][0]["unique_user_id"] == inelig.unique_user_id

    row_b = by_id[team_b]
    assert row_b["ready_to_confirm"] is True
    assert [item["code"] for item in row_b["reasons"]] == ["READY_CONFIRMS_AT_LOCK"]

    # Zero secret leaks in at-risk payload
    raw = r.content.decode()
    for secret in (held_sap, leader_a.sap_id, inact.email, inelig.sap_id):
        assert secret not in raw

    # Past roster lock, pre-lock report is empty and reports roster_locked = True
    event.roster_lock_at = timezone.now() - timedelta(minutes=1)
    event.save(update_fields=["roster_lock_at"])
    after = client_for(admin).get(f"/api/admin/events/{event.pk}/teams/at-risk").json()
    assert after["roster_locked"] is True and after["count"] == 0


def test_staff_team_list_uses_slot_registration_id_batches_queries_and_rechecks_actor():
    admin = make_account(Role.ADMIN)
    event = team_event(min_size=2, max_size=4)
    l1, m1 = person(), person()
    l2, m2 = person(), person()
    l3, m3 = person(), person()

    team1, lead1_client = make_team(l1, event, [m1.sap_id], name="Team One")
    make_team(l2, event, [m2.sap_id], name="Team Two")
    make_team(l3, event, [m3.sap_id], name="Team Three")
    ref1 = team1.ref

    # m1 declines first slot, is re-invited, accepts -> historical DECLINED slot must stay reg_id=None
    first_slot = slot_of_ref(ref1, m1)
    assert send(client_for(m1), "POST", f"/api/invitations/{first_slot.ref}/decline", {}).status_code == 200
    assert (
        send(
            lead1_client,
            "POST",
            f"/api/teams/{ref1}/members",
            {"key": m1.sap_id},
        ).status_code
        == 201
    )
    second_slot = TeamMembership.objects.filter(team__ref=ref1, account=m1, state="INVITED").get()
    assert send(client_for(m1), "POST", f"/api/invitations/{second_slot.ref}/accept", {}).status_code == 200

    api = client_for(admin)
    with CaptureQueriesContext(connection) as ctx:
        res = api.get(f"/api/admin/events/{event.pk}/teams")
    assert res.status_code == 200, res.content
    assert len(ctx) <= 20  # batched slots/registrations/leader_regs across all 3 teams

    row1 = next(item for item in res.json()["results"] if item["team_id"] == ref1)
    by_slot = {m["member_id"]: m for m in row1["members"]}
    assert by_slot[first_slot.ref]["invitation_state"] == "DECLINED"
    assert by_slot[first_slot.ref]["registration_id"] is None
    assert by_slot[first_slot.ref]["registration_state"] is None
    assert by_slot[second_slot.ref]["invitation_state"] == "ACCEPTED"
    assert by_slot[second_slot.ref]["registration_id"] is not None

    # AUD-30: suspended admin gets 403 on team_for even via single-team endpoint
    staff_c = make_account(Role.ADMIN)
    c = client_for(staff_c)
    Account.objects.filter(pk=staff_c.pk).update(state=AccountState.SUSPENDED)
    assert c.get(f"/api/admin/teams/{ref1}").status_code == 403
