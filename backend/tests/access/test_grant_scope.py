# ruff: noqa: S101  (test assertions)
"""Grant scope, FR-RBAC-3c (slice 4.3 CP-6; plan 4.3 sections 3.9, 6.4, 6.5, 8, 12; E-19, E-29, E-30;
SD-106 (5); H H-1, H H-2, C 4.3-6).

Through the real endpoints and the real services. FR-RBAC-3c stays Partial: the lab-session scope arrives
with 4.8. Events are made by the event service (`tests.access.helpers`), never by a bare INSERT.
"""

from __future__ import annotations

import ast
from datetime import timedelta
from pathlib import Path

import pytest
from django.utils import timezone

from apps.access import selectors, services
from apps.access.models import PermissionGrant
from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.events import scope as event_scope
from apps.events.models import EventStaffAssignment, RegisterableEvent
from tests.access.helpers import (
    archive_event,
    assign_coordinator,
    assigned_sidequest_event,
    do_grant,
    do_revoke,
    grant_audits,
    lapsed_grant,
    make_grant,
    sidequest_event,
    signed_in,
    staff,
)
from tests.accounts.auth_api import refused

pytestmark = pytest.mark.django_db

APPS = Path(__file__).resolve().parents[2] / "apps"
OWN_GRANT = "You may grant Proctor only on your own events."
OWN_REVOKE = "You may revoke Proctor grants only on your own events."
NEEDS_SCOPE = "Name one of your events: an Event Coordinator's Proctor grants are always for a single event."


def on(event) -> dict:
    return {"type": "EVENT", "event_id": event.pk}


def setup_coordinator():
    """(coordinator, signed-in client, an assigned SideQuest event)."""
    coordinator = staff(Role.EVENT_COORDINATOR)
    return coordinator, signed_in(coordinator), assigned_sidequest_event(coordinator)


# --- Granting with a scope (Admin) -----------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_an_admin_grants_a_scoped_proctor_and_the_response_audit_and_me_show_the_scope():
    """Mutation caught: drop the scope from the stored row, the response, the audit row or `/me`."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event = sidequest_event(admin, title="Scoped Quiz")
    response = do_grant(signed_in(admin), holder, scope=on(event))
    assert response.status_code == 201, response.content
    grant = response.json()["grant"]
    shown = {"type": "EVENT", "event_id": event.pk, "event_ref": event.ref, "title": "Scoped Quiz"}
    assert grant["scope"] == shown
    assert PermissionGrant.objects.get(pk=grant["id"]).scope_event_id == event.pk
    entry = grant_audits(grant["id"], AuditAction.PERMISSION_GRANTED).get()
    assert entry.event_ref == event.ref  # plan 8: the row carries the event's public reference
    assert entry.metadata["scope"] == {"type": "EVENT", "event_id": event.pk, "event_ref": event.ref}
    me = signed_in(holder).get("/api/auth/me").json()["account"]
    assert me["permissions"] == [{"permission": "PROCTOR", "expires_at": None, "scope": shown}]


def test_an_unscoped_grant_keeps_an_empty_event_ref_and_no_scope_in_its_audit_row():
    """Mutation caught: stamp an event reference on a platform-wide grant."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    grant = do_grant(signed_in(admin), holder, scope=None).json()["grant"]  # `null` is the same as absent
    assert grant["scope"] is None
    entry = grant_audits(grant["id"], AuditAction.PERMISSION_GRANTED).get()
    assert entry.event_ref == "" and "scope" not in entry.metadata


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_the_c4_key_includes_the_scope_unscoped_and_scoped_grants_coexist():
    """Mutation caught: leave the scope out of the C-4 key (a scoped grant would block, or be blocked by, any
    other)."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    api = signed_in(admin)
    one, two = sidequest_event(admin), sidequest_event(admin)
    assert do_grant(api, holder, scope=on(one)).status_code == 201
    body = refused(do_grant(api, holder, scope=on(one)), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"permission": "This account already holds this permission."}
    assert do_grant(api, holder, scope=on(two)).status_code == 201  # another event
    assert do_grant(api, holder).status_code == 201  # unscoped beside the scoped ones
    refused(do_grant(api, holder), 400, "VALIDATION_FAILED")  # a second unscoped one is still refused
    assert PermissionGrant.objects.filter(account=holder).count() == 3


def test_a_revoked_or_lapsed_scoped_grant_does_not_block_a_new_one_for_the_same_event():
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    api = signed_in(admin)
    event = sidequest_event(admin)
    first = do_grant(api, holder, scope=on(event)).json()["grant"]
    assert do_revoke(api, first["id"]).status_code == 200
    assert do_grant(api, holder, scope=on(event)).status_code == 201
    PermissionGrant.objects.filter(account=holder, revoked_at__isnull=True).delete()
    make_grant(
        holder,
        admin,
        scope_event=event,
        granted_at=timezone.now() - timedelta(hours=2),
        expires_at=timezone.now() - timedelta(hours=1),
    )
    assert do_grant(api, holder, scope=on(event)).status_code == 201


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_an_unknown_archived_or_non_sidequest_event_is_refused_for_an_admin():
    """Mutation caught: skip the archive check, or the SideQuest-linkage check."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    api = signed_in(admin)
    archived = sidequest_event(admin)
    archive_event(archived, admin=admin)
    plain = sidequest_event(admin, requires_sidequest_linkage=False)
    for event_id, text in (
        (99999999, "There is no such event."),
        (archived.pk, "This event is archived."),
        (plain.pk, "This event does not use SideQuest"),
    ):
        body = refused(
            do_grant(api, holder, scope={"type": "EVENT", "event_id": event_id}), 400, "VALIDATION_FAILED"
        )
        assert list(body["errors"]) == ["scope.event_id"] and text in body["errors"]["scope.event_id"]
    assert not PermissionGrant.objects.exists()


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_a_lab_session_or_malformed_scope_is_refused_and_nothing_is_written():
    """Mutation caught: accept `LAB_SESSION` before 4.8, or ignore an unknown scope key."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    api = signed_in(admin)
    event = sidequest_event(admin)
    body = refused(
        do_grant(api, holder, scope={"type": "LAB_SESSION", "event_id": event.pk}), 400, "VALIDATION_FAILED"
    )
    assert body["errors"] == {"scope.type": "Lab-session scope arrives with SideQuest."}
    for bad in (0, -1, "x", True, None, 1.5):
        body = refused(
            do_grant(api, holder, scope={"type": "EVENT", "event_id": bad}), 400, "VALIDATION_FAILED"
        )
        assert list(body["errors"]) == ["scope.event_id"], bad
    body = refused(
        do_grant(api, holder, scope={"type": "EVENT", "event_id": event.pk, "x": 1}), 400, "VALIDATION_FAILED"
    )
    assert body["errors"] == {"scope.x": "This field is not accepted."}
    assert "scope" in refused(do_grant(api, holder, scope="EVENT"), 400, "VALIDATION_FAILED")["errors"]
    assert not PermissionGrant.objects.exists()


def test_a_sidequest_manager_grants_unscoped_proctor_only():
    """TD-39 (4.3 security review L-4): plan 3.9 keeps the SideQuest Manager's Phase 2 rule unchanged, and it
    has no scope. Mutation caught: let a SideQuest Manager scope (it would read events it cannot view)."""
    manager, admin = staff(Role.SIDEQUEST_MANAGER), staff(Role.ADMIN)
    api = signed_in(manager)
    event = sidequest_event(admin)
    target = staff(Role.VOLUNTEER)
    body = refused(do_grant(api, target, scope=on(event)), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"scope": services.SCOPE_NOT_FOR_ROLE}
    assert event.title not in str(body) and event.ref not in str(body)  # nothing about the event
    assert not PermissionGrant.objects.filter(account=target).exists()
    assert do_grant(api, target).status_code == 201


# --- An Event Coordinator (SD-106 (5), H H-1) ---------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_a_coordinator_grants_proctor_scoped_to_their_own_event_only():
    """Mutation caught: allow an unscoped Coordinator grant (SD-106 (5)), or one outside their events."""
    coordinator, api, event = setup_coordinator()
    volunteer = staff(Role.VOLUNTEER)
    assert do_grant(api, volunteer, scope=on(event)).status_code == 201
    other = staff(Role.VOLUNTEER)
    for missing in ({}, {"scope": None}):
        body = refused(do_grant(api, other, **missing), 400, "VALIDATION_FAILED")
        assert body["errors"] == {"scope": NEEDS_SCOPE}
    assert PermissionGrant.objects.filter(account=other).count() == 0


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_every_event_the_coordinator_is_not_assigned_to_gets_one_byte_identical_403():
    """H H-1. Mutation caught: read the event (and so say 'archived' or 'no such event') before the
    assignment check, or put the title or reference in the refusal."""
    admin = staff(Role.ADMIN)
    coordinator, api, own = setup_coordinator()
    volunteer = staff(Role.VOLUNTEER)
    foreign_live = sidequest_event(admin, title="Hidden Foreign Title")
    foreign_archived = sidequest_event(admin, title="Hidden Archived Title")
    archive_event(foreign_archived, admin=admin)
    foreign_plain = sidequest_event(admin, requires_sidequest_linkage=False, title="Hidden Plain Title")
    ids = [foreign_live.pk, foreign_archived.pk, foreign_plain.pk, 99999999]
    responses = [do_grant(api, volunteer, scope={"type": "EVENT", "event_id": i}) for i in ids]
    for response in responses:
        assert refused(response, 403, "FORBIDDEN")["message"] == OWN_GRANT
    assert len({r.content for r in responses}) == 1  # byte-identical
    for event in (foreign_live, foreign_archived, foreign_plain):
        assert event.title.encode() not in responses[0].content
        assert event.ref.encode() not in responses[0].content
    assert not PermissionGrant.objects.exists()
    assert not AuditLog.objects.filter(action=AuditAction.PERMISSION_GRANTED).exists()
    # The same Coordinator still grants on their own event.
    assert do_grant(api, volunteer, scope=on(own)).status_code == 201


def test_a_coordinator_on_their_own_archived_or_non_sidequest_event_gets_a_400_naming_the_field():
    """Once the assignment is proved the event's state may be named (it reveals nothing new)."""
    admin = staff(Role.ADMIN)
    coordinator = staff(Role.EVENT_COORDINATOR)
    api = signed_in(coordinator)
    archived = sidequest_event(admin)
    assign_coordinator(archived, coordinator, by=admin)
    archive_event(archived, admin=admin)  # the assignment row stays live
    plain = sidequest_event(admin, requires_sidequest_linkage=False)
    assign_coordinator(plain, coordinator, by=admin)
    volunteer = staff(Role.VOLUNTEER)
    for event in (archived, plain):
        body = refused(do_grant(api, volunteer, scope=on(event)), 400, "VALIDATION_FAILED")
        assert list(body["errors"]) == ["scope.event_id"]


def test_a_removed_assignment_or_a_demoted_coordinator_no_longer_scopes_a_grant():
    """E-10: the assignment must be effective now. Mutation caught: judge a live-looking assignment only."""
    admin = staff(Role.ADMIN)
    coordinator, api, event = setup_coordinator()
    volunteer = staff(Role.VOLUNTEER)
    EventStaffAssignment.objects.filter(account=coordinator).update(
        removed_at=timezone.now(), removed_by=admin
    )
    assert refused(do_grant(api, volunteer, scope=on(event)), 403, "FORBIDDEN")["message"] == OWN_GRANT


def test_the_assignment_is_checked_again_under_the_locks(monkeypatch):
    """The unlocked pre-check passes, then the assignment ends before the locks are taken (H H-1, G9).
    Mutation caught: trust the pre-check."""
    admin = staff(Role.ADMIN)
    coordinator, api, event = setup_coordinator()
    volunteer = staff(Role.VOLUNTEER)
    monkeypatch.setattr(
        services,
        "after_locks",
        lambda: EventStaffAssignment.objects.filter(account=coordinator).update(
            removed_at=timezone.now(), removed_by=admin
        ),
    )
    assert refused(do_grant(api, volunteer, scope=on(event)), 403, "FORBIDDEN")["message"] == OWN_GRANT
    assert not PermissionGrant.objects.exists()


def test_a_coordinator_demoted_after_the_precheck_is_refused_under_the_locks(monkeypatch):
    """The actor is judged as stored once the locks are held (AUD-30). Mutation caught: use the request-start
    instance."""
    coordinator, api, event = setup_coordinator()
    volunteer = staff(Role.VOLUNTEER)
    original = services._lock_actor_and_target

    def demoted_first(actor_id, target_id):
        type(coordinator).objects.filter(pk=coordinator.pk).update(role=Role.VOLUNTEER)
        return original(actor_id, target_id)

    monkeypatch.setattr(services, "_lock_actor_and_target", demoted_first)
    refused(do_grant(api, volunteer, scope=on(event)), 403, "FORBIDDEN")
    assert not PermissionGrant.objects.exists()


# --- Revoking (H H-1) ---------------------------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_a_coordinator_revokes_a_grant_scoped_to_their_own_event():
    """H H-1. Mutation caught: let a Coordinator revoke a grant scoped elsewhere, or an unscoped one."""
    admin = staff(Role.ADMIN)
    coordinator, api, own = setup_coordinator()
    mine = make_grant(staff(Role.VOLUNTEER), admin, scope_event=own)
    assert do_revoke(api, mine.pk, reason="Shift over").status_code == 200
    revoked = grant_audits(mine.pk, AuditAction.PERMISSION_REVOKED).get()
    assert (revoked.event_ref, revoked.metadata["scope"]["event_id"]) == (own.ref, own.pk)
    assert PermissionGrant.objects.get(pk=mine.pk).revoked_at is not None


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_a_coordinator_refused_a_revoke_gets_one_byte_identical_403_that_names_no_event():
    """H H-1. Mutation caught: a different message for an archived event, or the title or reference in it."""
    admin = staff(Role.ADMIN)
    coordinator, api, own = setup_coordinator()
    live = sidequest_event(admin, title="Hidden Live Title")
    archived = sidequest_event(admin, title="Hidden Archived Title")
    foreign = [
        make_grant(staff(Role.VOLUNTEER), admin, scope_event=live),
        make_grant(staff(Role.VOLUNTEER), admin, scope_event=archived),
    ]
    archive_event(archived, admin=admin)
    unscoped = make_grant(staff(Role.VOLUNTEER), admin)
    responses = [do_revoke(api, grant.pk) for grant in (*foreign, unscoped)]
    for response in responses:
        assert refused(response, 403, "FORBIDDEN")["message"] == OWN_REVOKE
    assert len({r.content for r in responses}) == 1
    for event in (live, archived):
        assert event.title.encode() not in responses[0].content
        assert event.ref.encode() not in responses[0].content
    assert not PermissionGrant.objects.filter(revoked_at__isnull=False).exists()
    refused(do_revoke(api, 99999999), 404, "NOT_FOUND")  # an unknown grant stays 404, as in Phase 2
    # An Admin and a SideQuest Manager still revoke every one of them.
    assert do_revoke(signed_in(admin), unscoped.pk).status_code == 200
    assert do_revoke(signed_in(staff(Role.SIDEQUEST_MANAGER)), foreign[0].pk).status_code == 200


def test_the_revoke_assignment_check_is_repeated_under_the_locks(monkeypatch):
    """Mutation caught: trust the unlocked pre-check when revoking."""
    admin = staff(Role.ADMIN)
    coordinator, api, own = setup_coordinator()
    grant = make_grant(staff(Role.VOLUNTEER), admin, scope_event=own)
    monkeypatch.setattr(
        services,
        "after_locks",
        lambda: EventStaffAssignment.objects.filter(account=coordinator).update(
            removed_at=timezone.now(), removed_by=admin
        ),
    )
    assert refused(do_revoke(api, grant.pk), 403, "FORBIDDEN")["message"] == OWN_REVOKE
    assert PermissionGrant.objects.get(pk=grant.pk).revoked_at is None


# --- Listing: /me and the grants view -----------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3d", "FR-RBAC-3c", scope="infrastructure")
def test_a_coordinator_viewer_sees_unscoped_grants_and_grants_on_their_own_events_only():
    """C-6, plan 3.9. Mutation caught: skip the viewer filter (a foreign event's title would leak)."""
    admin = staff(Role.ADMIN)
    coordinator, api, own = setup_coordinator()
    foreign = sidequest_event(admin, title="Hidden Foreign Title")
    holder = staff(Role.VOLUNTEER)
    unscoped = make_grant(holder, admin)
    mine = make_grant(holder, admin, scope_event=own)
    theirs = make_grant(holder, admin, scope_event=foreign)
    body = api.get(f"/api/admin/accounts/{holder.pk}/grants").json()
    assert {r["id"] for r in body["results"]} == {unscoped.pk, mine.pk}
    assert b"Hidden Foreign Title" not in api.get(f"/api/admin/accounts/{holder.pk}/grants").content
    by_id = {r["id"]: r for r in body["results"]}
    assert by_id[unscoped.pk]["scope"] is None
    assert by_id[mine.pk]["scope"] == {
        "type": "EVENT",
        "event_id": own.pk,
        "event_ref": own.ref,
        "title": own.title,
    }
    everything = signed_in(admin).get(f"/api/admin/accounts/{holder.pk}/grants").json()["results"]
    assert {r["id"] for r in everything} == {unscoped.pk, mine.pk, theirs.pk}  # an Admin sees all
    manager = signed_in(staff(Role.SIDEQUEST_MANAGER))
    assert len(manager.get(f"/api/admin/accounts/{holder.pk}/grants").json()["results"]) == 3


def test_a_grant_on_an_archived_event_is_listed_with_its_status_but_does_not_count_or_show_in_me():
    """Plan 3.9: omitted from `/me` (it confers nothing); the grants view shows it, not effective."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event = sidequest_event(admin)
    grant = make_grant(holder, admin, scope_event=event)
    me = signed_in(holder)
    assert len(me.get("/api/auth/me").json()["account"]["permissions"]) == 1
    archive_event(event, admin=admin)
    assert me.get("/api/auth/me").json()["account"]["permissions"] == []
    row = signed_in(admin).get(f"/api/admin/accounts/{holder.pk}/grants").json()["results"][0]
    assert (row["id"], row["status"], row["effective"]) == (grant.pk, "ACTIVE", False)


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_the_expiry_sweep_row_of_a_scoped_grant_carries_the_event_ref_and_scope():
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event = sidequest_event(admin)
    grant = lapsed_grant(holder, admin)
    PermissionGrant.objects.filter(pk=grant.pk).update(scope_event=event)
    assert services.record_expired_grants() == 1
    entry = grant_audits(grant.pk, AuditAction.PERMISSION_EXPIRED).get()
    assert entry.event_ref == event.ref and entry.metadata["scope"]["event_id"] == event.pk


# --- The deciding selector (E-29, H H-2) --------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_has_permission_needs_a_context_and_only_the_two_known_kinds_are_accepted():
    """Mutation caught: give `context` a default, or accept any object."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    make_grant(holder, admin)
    with pytest.raises(TypeError):
        selectors.has_permission(holder, "PROCTOR")  # no default
    for bad in (None, 1, {"event_id": 1}, selectors.EventContext):
        with pytest.raises(TypeError):
            selectors.has_permission(holder, "PROCTOR", context=bad)
    assert selectors.has_permission(holder, "PROCTOR", context=selectors.NO_CONTEXT) is True


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_no_context_counts_only_unscoped_grants_and_an_event_context_counts_its_own_event():
    """Mutation caught: let a scoped grant count with no context, or for another event."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event, other = sidequest_event(admin), sidequest_event(admin)
    make_grant(holder, admin, scope_event=event)
    row = RegisterableEvent.objects.get(pk=event.pk)
    assert selectors.has_permission(holder, "PROCTOR", context=selectors.NO_CONTEXT) is False
    assert selectors.has_permission(holder, "PROCTOR", context=event_scope.grant_context(row)) is True
    other_row = RegisterableEvent.objects.get(pk=other.pk)
    assert selectors.has_permission(holder, "PROCTOR", context=event_scope.grant_context(other_row)) is False
    assert (
        selectors.has_permission(holder, "SIDEQUEST_REVIEW", context=event_scope.grant_context(row)) is False
    )
    unscoped_holder = staff(Role.VOLUNTEER)
    make_grant(unscoped_holder, admin)
    for context in (selectors.NO_CONTEXT, event_scope.grant_context(row)):
        assert selectors.has_permission(unscoped_holder, "PROCTOR", context=context) is True


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_an_archived_event_stops_a_scoped_grant_counting_even_with_a_stale_context():
    """Mutation caught: trust `context.archived` alone (a context built before the archive)."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event = sidequest_event(admin)
    make_grant(holder, admin, scope_event=event)
    before = event_scope.grant_context(RegisterableEvent.objects.get(pk=event.pk))
    assert selectors.has_permission(holder, "PROCTOR", context=before) is True
    archive_event(event, admin=admin)
    assert selectors.has_permission(holder, "PROCTOR", context=before) is False  # stale context, fresh DB
    after = event_scope.grant_context(RegisterableEvent.objects.get(pk=event.pk))
    assert after.archived is True
    assert selectors.has_permission(holder, "PROCTOR", context=after) is False


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
@pytest.mark.urls("tests.access.probe_urls")
def test_has_granted_permission_refuses_a_holder_whose_only_grant_is_scoped_whatever_the_request_names():
    """H H-2. Mutation caught: let `HasGrantedPermission` count a scoped grant, or take a context from the
    URL or body."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event = sidequest_event(admin)
    make_grant(holder, admin, scope_event=event)
    api = signed_in(holder)
    refused(api.get("/probe/proctor"), 403, "FORBIDDEN")
    refused(api.get(f"/probe/proctor?event_id={event.pk}&scope_event={event.pk}"), 403, "FORBIDDEN")
    # 4.3 review H L-2: DRF judges permissions before the method, so a body naming the event is still a 403.
    assert (
        api.client.post("/probe/proctor", {"event_id": event.pk}, content_type="application/json").status_code
        == 403
    )
    make_grant(holder, admin)  # an unscoped grant beside it does count
    assert api.get("/probe/proctor").status_code == 200


def test_the_listing_selectors_list_scoped_grants_but_authorise_nothing():
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    event = sidequest_event(admin)
    grant = make_grant(holder, admin, scope_event=event)
    assert [g.pk for g in selectors.listed_grants(holder)] == [grant.pk]
    assert [g.pk for g in selectors.effective_grants(holder)] == [grant.pk]
    assert selectors.effective_grant_ids(holder, now=timezone.now()) == {grant.pk}
    assert selectors.permission_entries(holder)[0]["scope"]["event_id"] == event.pk


# --- Structure: who may build a context, and what access may import -----------------------------------------


def _names_event_context(node: ast.AST) -> bool:
    """`EventContext` written as a bare name or as an attribute (`selectors.EventContext`)."""
    return (isinstance(node, ast.Name) and node.id == "EventContext") or (
        isinstance(node, ast.Attribute) and node.attr == "EventContext"
    )


def _is_dataclass_replace(func: ast.AST) -> bool:
    """`dataclasses.replace`: the other way to make a context with a different event id."""
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "replace"
        and isinstance(func.value, ast.Name)
        and func.value.id == "dataclasses"
    )


def test_only_events_scope_builds_an_event_context():
    """E-29: `grant_context` is the only constructor. Hardened after the 4.3 review (H L-1): a call through an
    attribute (`selectors.EventContext(...)`), `dataclasses.replace` on a context, or any import of the name
    outside its two modules counts too. Mutation caught: build a context from a request in a view, however it
    is spelled."""
    builders, importers = set(), set()
    for path in APPS.rglob("*.py"):
        where = path.relative_to(APPS).as_posix()
        if "/migrations/" in where:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and (
                _names_event_context(node.func) or _is_dataclass_replace(node.func)
            ):
                builders.add(where)
            if isinstance(node, ast.ImportFrom) and any(alias.name == "EventContext" for alias in node.names):
                importers.add(where)
            if isinstance(node, ast.ImportFrom) and node.module == "dataclasses":
                if any(alias.name == "replace" for alias in node.names):
                    builders.add(where)  # a bare `replace(...)` could copy a context with another event id
    assert builders == {"events/scope.py"}
    assert importers <= {"events/scope.py"}, (
        importers
    )  # `access/selectors.py` defines it; nobody else imports it


def _imported(node: ast.stmt) -> list[str]:
    if isinstance(node, ast.ImportFrom):
        return [node.module or ""]
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    return []


def test_apps_access_never_imports_apps_events_at_module_level():
    """Plan 11 / CP-6: access and events must not form an import cycle at load. Mutation caught: a
    module-level `from apps.events ...` in access."""
    for path in (APPS / "access").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:  # module level only: function-level imports are the lazy ones
            assert not any(n.startswith("apps.events") for n in _imported(node)), (path.name, node.lineno)


def test_the_scope_checks_refuse_a_service_call_that_bypasses_the_view():
    """The service enforces SD-106 (5) itself, not only the serializer."""
    coordinator, _, event = setup_coordinator()
    volunteer = staff(Role.VOLUNTEER)
    with pytest.raises(ApiError) as missing:
        services.grant_permission(
            volunteer.pk,
            "PROCTOR",
            expires_at=None,
            scope_event_id=None,
            actor=coordinator,
            source_address=None,
        )
    assert (missing.value.status, list(missing.value.errors)) == (400, ["scope"])
