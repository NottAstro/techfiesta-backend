# ruff: noqa: E501, S101
"""4.6c2 team emails (FR-CNT-13; AT-TEAM-03, 10, 13) and eligibility review flags (FR-TEAM-51)."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta

import pytest
from django.core import mail
from django.db import IntegrityError, InternalError, connection, transaction
from django.test import Client
from django.utils import timezone

from apps.accounts.models import AccountState, Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications import service as mail_service
from apps.notifications.models import EmailLog, EmailState
from apps.notifications.templates import Template
from apps.registrations import binding
from apps.registrations.models import RegistrationReviewFlag, Team, TeamMembership
from tests.accounts.profile_api import campus_named, patch, signed_in, student
from tests.registrations.helpers import (
    client_for,
    make_account,
    make_event,
    make_participant,
    refused,
    send,
    set_confirmed,
)
from tests.registrations.team_world import make_team, new_sap, person, submit_team, team_event
from tests.registrations.test_team_confirmation import slot_of_ref

pytestmark = [
    pytest.mark.django_db,
    pytest.mark.urls("tests.security.probe_urls"),
    pytest.mark.usefixtures("settled", "team_on"),
]


def _deliver_all():
    for row in EmailLog.objects.filter(state=EmailState.PENDING).order_by("id"):
        EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=row.created_at)
        assert mail_service.deliver(row.pk, now=timezone.now() + timedelta(seconds=1)) == EmailState.SENT


@pytest.mark.srs(
    "AT-TEAM-03", "AT-TEAM-10", "AT-TEAM-13", "FR-TEAM-23", "FR-TEAM-26", "FR-TEAM-29", "FR-TEAM-37"
)
def test_team_lifecycle_queues_renders_and_guards_all_three_team_emails():
    leader = person(full_name="Leader Alpha")
    bound_mate = person(full_name="Bound Beta")
    late_mate = person(full_name="Late Gamma")
    held_sap = new_sap()
    event = team_event(title="Code Relay", min_size=2, max_size=4)
    lead_client = client_for(leader)

    # Checkout queues TEAM_INVITED only for active bound invitees (never held_sap).
    res = submit_team(lead_client, event, [bound_mate.sap_id, held_sap], name="Phish https://bad.example.com")
    assert res.status_code == 201
    team = Team.objects.get(ref=res.json()["order"]["line_items"][0]["team_id"])
    assert EmailLog.objects.filter(template=Template.TEAM_INVITED, account=bound_mate).count() == 1
    assert EmailLog.objects.filter(template=Template.TEAM_INVITED).count() == 1

    # Adding late_mate queues TEAM_INVITED; replay queues nothing extra.
    add = send(lead_client, "POST", f"/api/teams/{team.ref}/members", {"key": late_mate.sap_id})
    assert add.status_code == 201
    add_replay = send(lead_client, "POST", f"/api/teams/{team.ref}/members", {"key": late_mate.sap_id})
    assert add_replay.status_code == 200
    assert EmailLog.objects.filter(template=Template.TEAM_INVITED, account=late_mate).count() == 1

    _deliver_all()
    assert len(mail.outbox) == 2
    for sent in mail.outbox:
        assert team.ref in sent.body and "Code Relay" in sent.body
        for secret in (held_sap, bound_mate.sap_id, late_mate.sap_id, "bad.example.com"):
            assert secret not in sent.body

    mail.outbox.clear()

    # Held slot bound on activation queues TEAM_INVITED once.
    new_member = make_participant(sap_id=held_sap, state=AccountState.ACTIVE)
    bound_count = binding.bind_for_account(
        account=new_member, correlation_id=uuid.uuid4(), cause="ACTIVATION"
    )
    assert bound_count == 1
    assert EmailLog.objects.filter(template=Template.TEAM_INVITED, account=new_member).count() == 1

    # Invitee decline notifies leader; replay does not duplicate.
    slot_late = slot_of_ref(team.ref, late_mate)
    assert (
        send(client_for(late_mate), "POST", f"/api/invitations/{slot_late.ref}/decline", {}).status_code
        == 200
    )
    assert (
        send(client_for(late_mate), "POST", f"/api/invitations/{slot_late.ref}/decline", {}).status_code
        == 200
    )
    assert (
        EmailLog.objects.filter(
            template=Template.TEAM_INVITATION_RESPONDED, account=leader, purpose=f"{slot_late.ref}:DECLINED"
        ).count()
        == 1
    )

    # Invitee accept notifies leader; replay does not duplicate.
    slot_bound = slot_of_ref(team.ref, bound_mate)
    assert (
        send(client_for(bound_mate), "POST", f"/api/invitations/{slot_bound.ref}/accept", {}).status_code
        == 200
    )
    assert (
        send(client_for(bound_mate), "POST", f"/api/invitations/{slot_bound.ref}/accept", {}).status_code
        == 200
    )
    assert (
        EmailLog.objects.filter(
            template=Template.TEAM_INVITATION_RESPONDED, account=leader, purpose=f"{slot_bound.ref}:ACCEPTED"
        ).count()
        == 1
    )

    _deliver_all()
    assert len(mail.outbox) == 3  # new_member invite, declined, accepted
    bodies = [m.body for m in mail.outbox]
    assert any("declined" in b for b in bodies)
    assert any("accepted" in b for b in bodies)
    mail.outbox.clear()

    # Removing bound_mate notifies bound_mate; replay does not duplicate.
    assert send(lead_client, "DELETE", f"/api/teams/{team.ref}/members/{slot_bound.ref}").status_code == 200
    assert send(lead_client, "DELETE", f"/api/teams/{team.ref}/members/{slot_bound.ref}").status_code == 200
    assert EmailLog.objects.filter(template=Template.TEAM_MEMBER_REMOVED, account=bound_mate).count() == 1

    _deliver_all()
    assert len(mail.outbox) == 1
    assert "removed from team" in mail.outbox[0].body


def test_rollback_queues_no_team_email_and_stale_invite_ends_not_current():
    leader = person()
    mate = person()
    event = team_event(min_size=2, max_size=4)
    before = EmailLog.objects.count()
    with pytest.raises(RuntimeError):
        with transaction.atomic():
            team, _ = make_team(leader, event, [mate.sap_id])
            assert EmailLog.objects.count() > before
            raise RuntimeError("boom")
    assert EmailLog.objects.count() == before

    # If the invitation becomes DECLINED before worker sends, TEAM_INVITED ends not-current cleanly.
    team, _ = make_team(leader, event, [mate.sap_id])
    row = EmailLog.objects.filter(template=Template.TEAM_INVITED, account=mate).latest("id")
    slot = TeamMembership.objects.get(team=team, account=mate)
    send(client_for(mate), "POST", f"/api/invitations/{slot.ref}/decline", {})
    EmailLog.objects.filter(pk=row.pk).update(next_attempt_at=row.created_at)
    assert mail_service.deliver(row.pk, now=timezone.now() + timedelta(seconds=1)) == EmailState.FAILED
    row.refresh_from_db()
    assert row.last_error == "not-current"


@pytest.mark.srs("FR-TEAM-51")
def test_profile_edit_flags_ineligible_confirmed_registration_without_altering_it_and_admin_resolves():
    admin = make_account(Role.ADMIN)
    participant = student()
    campus_named("Test Campus South")
    ev_elig = make_event(title="Year 4 Track")
    ev_elig.eligible_years = ["4"]
    ev_elig.save(update_fields=["eligible_years"])
    ev_open = make_event(title="Open Track")
    reg_flag = set_confirmed(participant, ev_elig)
    reg_ok = set_confirmed(participant, ev_open)
    qr_before = reg_flag.qr_token

    api = signed_in(participant)
    # No-flag change when eligible fields don't break rules (name edit)
    assert patch(api, {"name": "Asha Updated"}).status_code == 200
    assert RegistrationReviewFlag.objects.count() == 0

    # Changing year from "2" to "1" triggers FR-TEAM-51 review flag ONLY for ev_elig
    resp = patch(api, {"year": "1", "campus": "Test Campus South"})
    assert resp.status_code == 200, resp.content
    assert RegistrationReviewFlag.objects.count() == 1
    flag = RegistrationReviewFlag.objects.get()
    assert flag.registration_id == reg_flag.pk and flag.state == "OPEN"
    assert set(flag.changed_fields) == {"year", "campus"}
    assert flag.reasons[0]["constraint"] == "year"

    # Repeated profile edit while an OPEN flag already exists does not duplicate the flag or audit row
    assert patch(api, {"program": "MCA"}).status_code == 200
    assert RegistrationReviewFlag.objects.filter(registration=reg_flag, state="OPEN").count() == 1
    assert AuditLog.objects.filter(action=AuditAction.REGISTRATION_REVIEW_FLAGGED).count() == 1

    # Confirmed registration stays CONFIRMED with original QR & coins intact
    reg_flag.refresh_from_db()
    reg_ok.refresh_from_db()
    assert reg_flag.state == "CONFIRMED" and reg_flag.qr_token == qr_before
    assert reg_ok.state == "CONFIRMED"

    # Flag audit contains field names only, zero profile values
    flagged_audit = AuditLog.objects.get(action=AuditAction.REGISTRATION_REVIEW_FLAGGED)
    audit_blob = json.dumps(flagged_audit.metadata)
    assert "Test Campus South" not in audit_blob and "Asha Updated" not in audit_blob
    assert set(flagged_audit.metadata["fields"]) <= {"year", "campus", "program"}

    # DB triggers enforce append-only OPEN -> RESOLVED and no delete/fact mutation
    for sql, params in (
        ("DELETE FROM registrations_registrationreviewflag WHERE id = %s", [flag.pk]),
        (
            "UPDATE registrations_registrationreviewflag SET changed_fields = '[\"program\"]'::jsonb WHERE id = %s",
            [flag.pk],
        ),
    ):
        with pytest.raises((IntegrityError, InternalError)), transaction.atomic(), connection.cursor() as cur:
            cur.execute(sql, params)

    # Admin only for listing and resolving; every non-Admin role refused 403
    for role in (
        Role.EVENT_COORDINATOR,
        Role.COIN_MANAGER,
        Role.SIDEQUEST_MANAGER,
        Role.VOLUNTEER,
        Role.VENDOR,
        Role.PARTICIPANT,
    ):
        c = client_for(make_account(role))
        assert c.get("/api/admin/registrations/review-flags").status_code == 403
        assert (
            send(
                c, "POST", f"/api/admin/registrations/review-flags/{flag.ref}/resolve", {"reason": "x"}
            ).status_code
            == 403
        )
    assert Client().get("/api/admin/registrations/review-flags").status_code in (401, 403)

    admin_c = client_for(admin)
    listing = admin_c.get("/api/admin/registrations/review-flags?state=OPEN").json()
    assert listing["count"] == 1 and listing["results"][0]["flag_id"] == flag.ref
    assert participant.sap_id not in json.dumps(listing) and participant.email not in json.dumps(listing)

    # Missing/blank reason refused 400; invalid state refused 400
    assert refused(admin_c.get("/api/admin/registrations/review-flags?state=NOPE"))["errors"]
    assert refused(send(admin_c, "POST", f"/api/admin/registrations/review-flags/{flag.ref}/resolve", {}))[
        "errors"
    ]
    assert refused(
        send(admin_c, "POST", f"/api/admin/registrations/review-flags/{flag.ref}/resolve", {"reason": "   "})
    )["errors"]

    # Resolve succeeds, preserves CONFIRMED registration, and replays idempotently
    ok = send(
        admin_c,
        "POST",
        f"/api/admin/registrations/review-flags/{flag.ref}/resolve",
        {"reason": "Approved exception by committee."},
    )
    assert (
        ok.status_code == 200 and ok.json()["replayed"] is False and ok.json()["flag"]["state"] == "RESOLVED"
    )
    replay = send(
        admin_c,
        "POST",
        f"/api/admin/registrations/review-flags/{flag.ref}/resolve",
        {"reason": "Duplicate click."},
    )
    assert replay.status_code == 200 and replay.json()["replayed"] is True
    assert replay.json()["flag"]["resolution_reason"] == "Approved exception by committee."

    # DB refuses re-opening RESOLVED flag
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic(), connection.cursor() as cur:
        cur.execute("UPDATE registrations_registrationreviewflag SET state = 'OPEN' WHERE id = %s", [flag.pk])
    reg_flag.refresh_from_db()
    assert reg_flag.state == "CONFIRMED" and reg_flag.qr_token == qr_before
    assert AuditLog.objects.filter(action=AuditAction.REGISTRATION_REVIEW_FLAG_RESOLVED).count() == 1


@pytest.mark.django_db
def test_review_flag_no_truncate_trigger():
    with pytest.raises((IntegrityError, InternalError)), transaction.atomic(), connection.cursor() as cur:
        cur.execute("TRUNCATE TABLE registrations_registrationreviewflag")
