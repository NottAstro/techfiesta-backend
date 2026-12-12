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
from apps.events.models import RegisterableEvent
from tests.access.helpers import (
    archive_event,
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
    """Mutation caught: accept a LAB_SESSION scope that names an event, or ignore an unknown scope key."""
    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    api = signed_in(admin)
    event = sidequest_event(admin)
    body = refused(
        do_grant(api, holder, scope={"type": "LAB_SESSION", "event_id": event.pk}), 400, "VALIDATION_FAILED"
    )
    # Deliberate change (4.8a, SQB-15): LAB_SESSION is a scope now; it names a session, not an event.
    assert body["errors"] == {"scope.session_ref": "Name the lab session (session_ref) and nothing else."}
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


# Deliberate change, ED-C17 (SD-123, 2026-12-11): only an Admin grants or revokes PROCTOR. The tests of the
# SideQuest Manager's unscoped grant (TD-39) and of the Event Coordinator's scope rules (SD-106
# (5), H H-1: own
# events only, byte-identical 403s, assignment re-checked under the locks) proved delegations that no longer
# exist; they are replaced by refusal tests. The Coordinator branches in `services.py` stay as unreachable
# defence in depth (`_require_actor` refuses the role first).


def _event_for(caller, admin):
    """A SideQuest event the caller is assigned to when a Coordinator, else one made by the Admin."""
    if caller.role == Role.EVENT_COORDINATOR:
        return assigned_sidequest_event(caller)
    return sidequest_event(admin)


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
@pytest.mark.parametrize("role", [Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR])
def test_a_sidequest_manager_or_coordinator_is_refused_a_grant_scoped_or_not(role):
    """ED-C17: 403 from the route permission, before the body is read; nothing is written or audited."""
    caller = staff(role)
    api = signed_in(caller)
    event = _event_for(caller, staff(Role.ADMIN))
    volunteer = staff(Role.VOLUNTEER)
    for extra in ({}, {"scope": on(event)}):
        refused(do_grant(api, volunteer, **extra), 403, "FORBIDDEN")
    assert not PermissionGrant.objects.filter(account=volunteer).exists()
    assert AuditLog.objects.filter(action=AuditAction.PERMISSION_GRANTED).count() == 0


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
@pytest.mark.parametrize("role", [Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR])
def test_a_sidequest_manager_or_coordinator_is_refused_a_revoke_and_the_grant_stays_live(role):
    admin, caller = staff(Role.ADMIN), staff(role)
    api = signed_in(caller)
    event = _event_for(caller, admin)
    holder = staff(Role.VOLUNTEER)
    grant = make_grant(holder, admin, scope_event=event)
    refused(do_revoke(api, grant.pk), 403, "FORBIDDEN")
    grant.refresh_from_db()
    assert grant.revoked_at is None
    assert not AuditLog.objects.filter(action=AuditAction.PERMISSION_REVOKED).exists()


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_the_service_refuses_a_non_admin_grant_that_bypasses_the_view():
    """ED-C17: the service decides too, before any lock or write (the actor's role can never grant)."""
    coordinator, _, event = setup_coordinator()
    volunteer = staff(Role.VOLUNTEER)
    for scope_event_id in (None, event.pk):
        with pytest.raises(ApiError) as refusal:
            services.grant_permission(
                volunteer.pk,
                "PROCTOR",
                reason="Needed",
                expires_at=None,
                scope_event_id=scope_event_id,
                actor=coordinator,
                source_address=None,
            )
        assert (refusal.value.status, str(refusal.value.code)) == (403, "FORBIDDEN")
    assert not PermissionGrant.objects.exists()


# --- Listing: /me and the grants view -----------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3d", "FR-RBAC-3c", scope="infrastructure")
def test_only_an_admin_sees_the_grants_view_and_it_shows_every_grant():
    """ED-C17 (SD-123), deliberate change: was "a Coordinator viewer sees unscoped grants and
    grants on their own
    events only" (C-6). The view is Admin only now, so the filtered viewer no longer exists."""
    admin = staff(Role.ADMIN)
    own = sidequest_event(admin)
    foreign = sidequest_event(admin, title="Hidden Foreign Title")
    holder = staff(Role.VOLUNTEER)
    unscoped = make_grant(holder, admin)
    mine = make_grant(holder, admin, scope_event=own)
    theirs = make_grant(holder, admin, scope_event=foreign)
    for role in (Role.EVENT_COORDINATOR, Role.SIDEQUEST_MANAGER):
        refused(signed_in(staff(role)).get(f"/api/admin/accounts/{holder.pk}/grants"), 403, "FORBIDDEN")
    everything = signed_in(admin).get(f"/api/admin/accounts/{holder.pk}/grants").json()["results"]
    assert {r["id"] for r in everything} == {unscoped.pk, mine.pk, theirs.pk}
    by_id = {r["id"]: r for r in everything}
    assert by_id[unscoped.pk]["scope"] is None
    assert by_id[mine.pk]["scope"] == {
        "type": "EVENT",
        "event_id": own.pk,
        "event_ref": own.ref,
        "title": own.title,
    }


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
