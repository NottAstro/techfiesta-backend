# ruff: noqa: S101
"""The PROCTOR lab-session scope (4.8a; FR-RBAC-3c, 8, 9, 10; SQB-1, SQB-15, SQB-18; ED-C16, ED-C17)."""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from apps.access import selectors
from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.sidequest import configuration, scope
from apps.sidequest.models import SideQuestSettings
from tests.access.helpers import make_grant, signed_in
from tests.sidequest.world import LAB, call, do_checkin, ist, person

pytestmark = pytest.mark.django_db
GRANT = "/api/admin/permissions/grant"


def ctx(world, at_moment=None):
    session = world.reload_session()
    return scope.grant_context(session, event=world.event, now=at_moment or ist(1, 10, 0))


def holds(world, who, at_moment=None) -> bool:
    return selectors.has_permission(
        who, "PROCTOR", context=ctx(world, at_moment), now=at_moment or ist(1, 10, 0)
    )


@pytest.mark.srs("FR-RBAC-3c", "FR-RBAC-8")
def test_an_admin_grants_proctor_scoped_to_a_session_and_it_is_audited(world):
    api = signed_in(world.admin)
    r = call(
        api,
        "POST",
        GRANT,
        {
            "account_id": world.volunteer.pk,
            "permission": "PROCTOR",
            "reason": "Shift 1",
            "scope": {"type": "LAB_SESSION", "session_ref": world.session.ref},
        },
    )
    assert r.status_code == 201, r.content
    body = r.json()["grant"]["scope"]
    assert body["type"] == "LAB_SESSION" and body["session_ref"] == world.session.ref
    row = AuditLog.objects.get(action="access.permission_granted")
    assert row.event_ref == world.event.ref and row.metadata["scope"]["session_ref"] == world.session.ref
    assert holds(world, world.volunteer)


def test_the_scope_shape_is_checked(world):
    api = signed_in(world.admin)
    base = {"account_id": world.volunteer.pk, "permission": "PROCTOR", "reason": "x"}
    for scope_body in (
        {"type": "LAB_SESSION"},
        {"type": "LAB_SESSION", "session_ref": "LS-00000000"},
        {"type": "LAB_SESSION", "session_ref": world.session.ref, "event_id": 1},
        {"type": "LAB_SESSION", "session_ref": "nope"},
        {"type": "EVENT"},
    ):
        assert call(api, "POST", GRANT, {**base, "scope": scope_body}).status_code == 400, scope_body
    r = call(
        api,
        "POST",
        GRANT,
        {
            "account_id": world.coordinator.pk,
            "permission": "SIDEQUEST_REVIEW",
            "reason": "x",
            "scope": {"type": "LAB_SESSION", "session_ref": world.session.ref},
        },
    )
    assert r.status_code == 400  # only PROCTOR may carry a lab-session scope


def test_ed_c17_only_an_admin_grants_proctor_so_no_manager_or_coordinator_reaches_the_scope(world):
    for who in (world.sqm, world.coordinator, world.volunteer):
        r = call(
            signed_in(who),
            "POST",
            GRANT,
            {
                "account_id": world.volunteer.pk,
                "permission": "PROCTOR",
                "reason": "x",
                "scope": {"type": "LAB_SESSION", "session_ref": world.session.ref},
            },
        )
        assert r.status_code == 403


def test_a_second_live_grant_for_the_same_session_is_refused_but_another_session_is_fine(world):
    api = signed_in(world.admin)
    body = {
        "account_id": world.volunteer.pk,
        "permission": "PROCTOR",
        "reason": "x",
        "scope": {"type": "LAB_SESSION", "session_ref": world.session.ref},
    }
    assert call(api, "POST", GRANT, body).status_code == 201
    assert call(api, "POST", GRANT, body).status_code == 400
    other, _ = configuration.open_session(
        actor=world.sqm,
        activity_id=world.activity.pk,
        day_number=2,
        label="Day 2",
        correlation_id=uuid.uuid4(),
    )
    body["scope"] = {"type": "LAB_SESSION", "session_ref": other.ref}
    assert call(api, "POST", GRANT, body).status_code == 201


def test_a_session_scoped_grant_counts_only_for_its_session(world):
    other, _ = configuration.open_session(
        actor=world.sqm,
        activity_id=world.activity.pk,
        day_number=1,
        label="Lab B",
        correlation_id=uuid.uuid4(),
    )
    world.proctor(session=True)
    assert holds(world, world.volunteer)
    other_ctx = scope.grant_context(other, event=world.event, now=ist(1, 10, 0))
    assert not selectors.has_permission(world.volunteer, "PROCTOR", context=other_ctx, now=ist(1, 10, 0))
    assert not selectors.has_permission(world.volunteer, "PROCTOR", context=selectors.NO_CONTEXT)


def test_an_event_scoped_grant_counts_for_that_events_sessions_only(world):
    from tests.access.helpers import sidequest_event

    world.proctor(scope_event=world.event)
    assert holds(world, world.volunteer)
    elsewhere = sidequest_event(world.admin)
    from apps.sidequest.models import LabSession, QuestActivity

    activity = QuestActivity.objects.create(quest_type="MYSTERY", event=elsewhere, title="Elsewhere")
    foreign = LabSession.objects.create(
        ref="LS-FFFFFFFF", activity=activity, day_id=1, label="x", opened_by=world.admin
    )
    foreign_ctx = scope.grant_context(foreign, event=elsewhere, now=ist(1, 10, 0))
    assert not selectors.has_permission(world.volunteer, "PROCTOR", context=foreign_ctx, now=ist(1, 10, 0))


def test_sqb18_the_grant_keeps_counting_for_the_upload_window_after_the_session_closes(world):
    world.proctor(session=True)
    SideQuestSettings.objects.filter(pk=1).update(result_upload_window_minutes=10)
    configuration.close_session(actor=world.admin, ref=world.session.ref, correlation_id=uuid.uuid4())
    session = world.reload_session()
    closed = session.closed_at
    assert closed is not None
    assert holds(world, world.volunteer, closed + timedelta(minutes=9, seconds=59))
    assert not holds(world, world.volunteer, closed + timedelta(minutes=10))
    # ... but never for check-in or start on a closed session (the desk refuses from the session row).
    p = world.registered()
    r = do_checkin(signed_in(world.volunteer), world, p)
    assert r.status_code == 409 and r.json()["reason"] == "SESSION_CLOSED"


@pytest.mark.srs("FR-RBAC-9")
def test_proctor_expires_exactly_at_expires_at(world):
    grant = world.proctor(session=True, expires_at=ist(1, 10, 0) + timedelta(minutes=30))
    assert holds(world, world.volunteer, ist(1, 10, 29))
    assert not holds(world, world.volunteer, grant.expires_at)


@pytest.mark.srs("AT-RBAC-10")
def test_a_revoked_grant_stops_the_lab_desk_at_the_next_request(world):
    grant = world.proctor(session=True)
    api = signed_in(world.volunteer)
    p = world.registered()
    assert do_checkin(api, world, p).status_code == 201
    r = call(
        signed_in(world.admin),
        "POST",
        "/api/admin/permissions/revoke",
        {"grant_id": grant.pk, "reason": "End of shift"},
    )
    assert r.status_code == 200
    assert call(signed_in(world.volunteer), "GET", f"{LAB}/sessions").json()["results"] == []
    # the session opened before the revocation is refused at the desk too (no new sign-in needed)
    refused_now = do_checkin(api, world, world.registered())
    assert refused_now.status_code in (401, 403), refused_now.content


def test_sqb1_a_coordinator_uses_the_lab_desk_only_while_holding_proctor(world):
    p = world.registered()
    api = signed_in(world.coordinator)
    assert do_checkin(api, world, p).status_code == 403
    make_grant(world.coordinator, world.admin, "SIDEQUEST_MANAGE")
    make_grant(world.coordinator, world.admin, "SIDEQUEST_REVIEW")
    assert do_checkin(api, world, p).status_code == 403  # configuring and reviewing confer no lab desk
    world.proctor(world.coordinator, session=True)
    assert do_checkin(api, world, p).status_code == 201


def test_a_suspended_proctor_holds_nothing(world):
    from apps.accounts.models import Account, AccountState

    world.proctor(session=True)
    Account.objects.filter(pk=world.volunteer.pk).update(state=AccountState.SUSPENDED)
    assert not holds(world, world.reload(world.volunteer))


def test_a_volunteer_who_is_not_approved_holds_nothing(world):
    from apps.accounts.models import Account, SecurityState

    world.proctor(session=True)
    Account.objects.filter(pk=world.volunteer.pk).update(security_state=SecurityState.PENDING_PASSWORD_SETUP)
    assert not holds(world, world.reload(world.volunteer))
    assert person(Role.VOLUNTEER) is not None
