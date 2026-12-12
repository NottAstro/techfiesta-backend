"""Granting, revoking and viewing permissions (Phase 2 Task 11; FR-RBAC-3a-3d, 8, 9, AT-RBAC-20, FR-AUD-1).

Through the real endpoints. FR-RBAC-3b is Tested at grant level only (AT-RBAC-18/19 need the SideQuest
endpoints of Phase 4.8) and FR-RBAC-3c is Partial: the event scope arrived with Phase 4.3 (see
`test_grant_scope.py`); the lab-session scope arrives with 4.8.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.db import DatabaseError, transaction
from django.utils import timezone

from apps.access.models import PermissionGrant
from apps.accounts.models import AccountState, Role, SecurityState
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from tests.access.helpers import (
    assigned_sidequest_event,
    do_grant,
    do_revoke,
    grant_audits,
    lapsed_grant,
    make_grant,
    signed_in,
    staff,
)
from tests.accounts.auth_api import Api, account, refused

pytestmark = pytest.mark.django_db

PERMISSIONS = ("PROCTOR", "SIDEQUEST_MANAGE", "SIDEQUEST_REVIEW")
TARGET_ROLES = (
    Role.ADMIN,
    Role.COIN_MANAGER,
    Role.SIDEQUEST_MANAGER,
    Role.EVENT_COORDINATOR,
    Role.VOLUNTEER,
    Role.VENDOR,
    Role.PARTICIPANT,
)
GRANT_KEYS = {
    "id", "account_id", "permission", "scope", "granted_by", "granted_at", "expires_at", "revoked_by",
    "revoked_at", "status",
}  # fmt: skip


def expected(grantor: str, permission: str, target_role: str, *, scoped: bool = True) -> int:
    """The Task 11 plan §2, written out independently of the code under test. `scoped`: whether the request
    names an event (plan 4.3 section 12.1, SD-106 (5): an Event Coordinator's grant needs one)."""
    # Who may grant / revoke what. Deliberate change, ED-C17 (SD-123): the SideQuest Manager and the Event
    # Coordinator lose the PROCTOR delegation (FR-RBAC-8); only an Admin grants or revokes.
    may_grant = {Role.ADMIN: set(PERMISSIONS)}.get(grantor, set())
    if permission not in may_grant:
        return 403
    # Authority over the target.
    if grantor == Role.EVENT_COORDINATOR and target_role != Role.VOLUNTEER:
        return 403
    proctor_roles = {Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR, Role.VOLUNTEER}
    if grantor == Role.SIDEQUEST_MANAGER and target_role not in proctor_roles:
        return 403
    # Who may hold what.
    holders = {"PROCTOR": proctor_roles, "SIDEQUEST_MANAGE": {Role.EVENT_COORDINATOR}}
    holders["SIDEQUEST_REVIEW"] = holders["SIDEQUEST_MANAGE"]
    if target_role not in holders[permission]:
        return 400
    # Plan 4.3 section 12.1 (SD-106 (5)): an Event Coordinator's Proctor grant without a scope is 400.
    return 400 if grantor == Role.EVENT_COORDINATOR and not scoped else 201


@pytest.mark.parametrize("grantor", Role.values)
@pytest.mark.srs("FR-RBAC-3a", "FR-RBAC-8")
@pytest.mark.srs("FR-RBAC-3b", scope="infrastructure")  # grant level only: AT-RBAC-18/19 need Phase 4.8
def test_the_grantor_by_permission_by_target_role_matrix(grantor):
    person = staff(grantor)
    api = signed_in(person)
    # Plan 4.3 section 12.1: a Coordinator names an event they are assigned to (here and in the next test).
    extra = {}
    if grantor == Role.EVENT_COORDINATOR:
        extra = {"scope": {"type": "EVENT", "event_id": assigned_sidequest_event(person).pk}}
    for permission in PERMISSIONS:
        for target_role in TARGET_ROLES:
            target = staff(target_role)
            response = do_grant(api, target, permission, **extra)
            want = expected(grantor, permission, target_role)
            assert response.status_code == want, (grantor, permission, target_role, response.content)
            assert PermissionGrant.objects.filter(account=target).exists() is (want == 201)
            if want == 201:
                grant = response.json()["grant"]
                assert (grant["permission"], grant["account_id"], grant["status"]) == (
                    permission,
                    target.pk,
                    "ACTIVE",
                )
            elif want == 400:
                assert response.json()["code"] == "VALIDATION_FAILED"
            elif grantor in (Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR):
                assert response.json()["code"] == "FORBIDDEN"


def test_the_grant_object_has_exactly_the_documented_fields_and_iso_offsets():
    admin = staff(Role.ADMIN)
    holder = staff(Role.VOLUNTEER)
    expiry = (timezone.now() + timedelta(hours=3)).replace(microsecond=0)
    response = do_grant(signed_in(admin), holder, expires_at=expiry.isoformat())
    assert response.status_code == 201
    grant = response.json()["grant"]
    assert response.json()["ok"] is True and set(grant) == GRANT_KEYS
    assert (grant["scope"], grant["granted_by"], grant["revoked_by"], grant["revoked_at"]) == (
        None,
        admin.pk,
        None,
        None,
    )
    assert grant["granted_at"].endswith("+00:00") and grant["expires_at"].endswith("+00:00")
    assert PermissionGrant.objects.get(pk=grant["id"]).expires_at == expiry


@pytest.mark.srs("FR-RBAC-3a", scope="infrastructure")
def test_event_manage_and_unknown_permissions_are_refused_by_the_api_and_the_database():
    api = signed_in(staff(Role.ADMIN))
    holder = staff(Role.EVENT_COORDINATOR)
    for name in ("EVENT_MANAGE", "SUPERUSER", "", "proctor"):
        body = refused(do_grant(api, holder, name), 400, "VALIDATION_FAILED")
        assert "permission" in body["errors"], name
    assert not PermissionGrant.objects.exists()
    with pytest.raises(DatabaseError), transaction.atomic():  # the CHECK is the last line of defence
        make_grant(holder, holder, "EVENT_MANAGE")


@pytest.mark.srs("FR-RBAC-3c", scope="infrastructure")
def test_a_malformed_scope_or_any_unknown_field_is_refused_and_nothing_is_written():
    api = signed_in(staff(Role.ADMIN))
    holder = staff(Role.VOLUNTEER)
    # Plan 4.3 section 12.1: `scope` is now accepted; this body is refused for its own shape.
    body = refused(do_grant(api, holder, scope={"event": 1}), 400, "VALIDATION_FAILED")
    # Deliberate change (4.8a): `event_id` is required only for an EVENT scope (a LAB_SESSION names
    # `session_ref`).
    assert body["errors"] == {
        "scope.type": "This field is required.",
        "scope.event": "This field is not accepted.",
    }
    body = refused(do_grant(api, holder, granted_by=1, role="ADMIN"), 400, "VALIDATION_FAILED")
    assert set(body["errors"]) == {"granted_by", "role"}
    grant = do_grant(api, holder).json()["grant"]
    body = refused(do_revoke(api, grant["id"], force=True), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"force": "This field is not accepted."}
    assert PermissionGrant.objects.get().revoked_at is None


@pytest.mark.srs("FR-RBAC-9", scope="infrastructure")
def test_an_expiry_must_be_in_the_future_and_well_formed():
    api = signed_in(staff(Role.ADMIN))
    holder = staff(Role.VOLUNTEER)
    for value in (timezone.now() - timedelta(seconds=1), timezone.now()):
        body = refused(do_grant(api, holder, expires_at=value.isoformat()), 400, "VALIDATION_FAILED")
        assert "expires_at" in body["errors"]
    assert (
        "expires_at" in refused(do_grant(api, holder, expires_at="soon"), 400, "VALIDATION_FAILED")["errors"]
    )
    assert not PermissionGrant.objects.exists()
    assert do_grant(api, holder, expires_at=None).status_code == 201  # null means no expiry


def test_invalid_requests_name_the_field():
    api = signed_in(staff(Role.ADMIN))
    for body in (
        {},
        {"permission": "PROCTOR"},
        {"account_id": "x", "permission": "PROCTOR"},
        {"account_id": 0},
    ):
        assert refused(api.post("/api/admin/permissions/grant", body), 400, "VALIDATION_FAILED")["errors"]
    assert refused(api.post("/api/admin/permissions/revoke", {}), 400, "VALIDATION_FAILED")["errors"]


@pytest.mark.parametrize("role", [Role.ADMIN, Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR])
def test_nobody_grants_or_revokes_their_own_permission(role):
    me = staff(role)
    api = signed_in(me)
    refused(do_grant(api, me), 403, "FORBIDDEN")
    own = make_grant(me, staff(Role.ADMIN))
    refused(do_revoke(api, own.pk), 403, "FORBIDDEN")
    assert PermissionGrant.objects.get(pk=own.pk).revoked_at is None
    assert not AuditLog.objects.filter(target_type="permission_grant").exists()


@pytest.mark.parametrize("role", [Role.COIN_MANAGER, Role.VOLUNTEER, Role.VENDOR, Role.PARTICIPANT])
def test_roles_outside_the_grant_capability_are_refused_and_anonymous_is_401(role):
    holder = staff(Role.VOLUNTEER)
    grant = make_grant(holder, staff(Role.ADMIN))
    api = signed_in(staff(role))
    refused(do_grant(api, holder), 403, "FORBIDDEN")
    refused(do_revoke(api, grant.pk), 403, "FORBIDDEN")
    refused(api.get(f"/api/admin/accounts/{holder.pk}/grants"), 403, "FORBIDDEN")
    refused(do_grant(Api(), holder), 401, "AUTHENTICATION_REQUIRED")
    refused(do_revoke(Api(), grant.pk), 401, "AUTHENTICATION_REQUIRED")
    refused(Api().get(f"/api/admin/accounts/{holder.pk}/grants"), 401, "AUTHENTICATION_REQUIRED")


def test_event_coordinator_can_no_longer_grant_proctor():
    # Deliberate change, ED-C17 (SD-123): was "grants Proctor to Volunteers only" (scoped to an
    # assigned event).
    coordinator = staff(Role.EVENT_COORDINATOR)
    api = signed_in(coordinator)
    scope = {"type": "EVENT", "event_id": assigned_sidequest_event(coordinator).pk}
    for other in (
        Role.VOLUNTEER,
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        Role.COIN_MANAGER,
        Role.ADMIN,
    ):
        refused(do_grant(api, staff(other), scope=scope), 403, "FORBIDDEN")
    refused(do_grant(api, staff(Role.VOLUNTEER), "SIDEQUEST_MANAGE", scope=scope), 403, "FORBIDDEN")
    assert not PermissionGrant.objects.exists()
    assert not AuditLog.objects.filter(action=AuditAction.PERMISSION_GRANTED).exists()


@pytest.mark.parametrize(
    "state", [AccountState.SUSPENDED, AccountState.PENDING_OTP, AccountState.PENDING_APPROVAL]
)
def test_only_an_active_account_can_hold_a_grant(state):
    api = signed_in(staff(Role.ADMIN))
    holder = account(role=Role.EVENT_COORDINATOR, state=state)
    body = refused(do_grant(api, holder), 400, "VALIDATION_FAILED")
    assert "account_id" in body["errors"] and not PermissionGrant.objects.exists()


@pytest.mark.parametrize(
    "security",
    [
        SecurityState.PENDING_PASSWORD_SETUP,
        SecurityState.MUST_CHANGE_PASSWORD,
        SecurityState.FORCE_PASSWORD_RESET,
    ],
)
def test_a_volunteer_must_have_security_state_none_to_be_granted_proctor(security):
    """OD-31: only an approved Volunteer may hold Proctor."""
    api = signed_in(staff(Role.ADMIN))
    volunteer = account(role=Role.VOLUNTEER, security=security)
    assert "account_id" in refused(do_grant(api, volunteer), 400, "VALIDATION_FAILED")["errors"]
    assert not PermissionGrant.objects.exists()


@pytest.mark.srs("FR-RBAC-8", scope="infrastructure")
def test_a_second_live_grant_is_refused_but_a_lapsed_or_revoked_one_does_not_block():
    admin = staff(Role.ADMIN)
    api = signed_in(admin)
    holder = staff(Role.VOLUNTEER)
    first = do_grant(api, holder).json()["grant"]
    body = refused(do_grant(api, holder), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"permission": "This account already holds this permission."}
    assert do_grant(api, staff(Role.VOLUNTEER)).status_code == 201  # another account is unaffected
    assert do_revoke(api, first["id"]).status_code == 200
    assert do_grant(api, holder).status_code == 201  # revoked: a new grant is fine
    PermissionGrant.objects.filter(account=holder, revoked_at__isnull=True).delete()
    lapsed_grant(holder, admin)
    assert do_grant(api, holder).status_code == 201  # lapsed: also fine


def test_unknown_accounts_and_grants_are_404():
    api = signed_in(staff(Role.ADMIN))
    refused(
        api.post(
            "/api/admin/permissions/grant", {"account_id": 99999999, "permission": "PROCTOR", "reason": "x"}
        ),
        404,
        "NOT_FOUND",
    )
    refused(do_revoke(api, 99999999), 404, "NOT_FOUND")
    refused(api.get("/api/admin/accounts/99999999/grants"), 404, "NOT_FOUND")


# --- Revocation (FR-RBAC-8, FR-RBAC-16) ---------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-8")
def test_revoking_a_grant_marks_it_and_a_non_live_grant_cannot_be_revoked_again():
    admin = staff(Role.ADMIN)
    api = signed_in(admin)
    holder = staff(Role.VOLUNTEER)
    grant_id = do_grant(api, holder).json()["grant"]["id"]
    response = do_revoke(api, grant_id, reason="Shift ended")
    assert response.status_code == 200
    grant = response.json()["grant"]
    assert (grant["status"], grant["revoked_by"]) == ("REVOKED", admin.pk) and grant["revoked_at"]
    body = refused(do_revoke(api, grant_id), 400, "VALIDATION_FAILED")
    assert body["errors"] == {"grant_id": "This grant is not live: it was revoked or has expired."}
    expired = lapsed_grant(staff(Role.VOLUNTEER), admin)
    assert "grant_id" in refused(do_revoke(api, expired.pk), 400, "VALIDATION_FAILED")["errors"]
    assert PermissionGrant.objects.get(pk=expired.pk).revoked_at is None


@pytest.mark.srs("FR-RBAC-8", scope="infrastructure")
@pytest.mark.parametrize("role", [Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR])
def test_a_sidequest_manager_or_coordinator_can_no_longer_revoke_any_grant(role):
    # Deliberate change, ED-C17 (SD-123): were "a SideQuest Manager revokes any Proctor grant
    # within authority"
    # and "an Event Coordinator revokes Volunteer Proctor grants"; nothing is written or audited now.
    admin = staff(Role.ADMIN)
    caller = staff(role)
    api = signed_in(caller)
    grants = [
        make_grant(staff(Role.VOLUNTEER), admin),
        make_grant(staff(Role.EVENT_COORDINATOR), admin),
        make_grant(
            staff(Role.VOLUNTEER), admin, scope_event=assigned_sidequest_event(staff(Role.EVENT_COORDINATOR))
        ),
    ]
    for grant in grants:
        refused(do_revoke(api, grant.pk), 403, "FORBIDDEN")
        assert PermissionGrant.objects.get(pk=grant.pk).revoked_at is None
    assert not AuditLog.objects.filter(action=AuditAction.PERMISSION_REVOKED).exists()


def test_a_revocation_is_allowed_for_a_suspended_holder():
    admin = staff(Role.ADMIN)
    holder = account(role=Role.VOLUNTEER, state=AccountState.SUSPENDED)
    grant = make_grant(holder, admin)
    assert do_revoke(signed_in(admin), grant.pk).status_code == 200


# --- Audit (FR-AUD-1 "permission grants, revocations, expiry") ------------------------------------------


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_grant_and_revoke_are_audited_with_participant_metadata_and_reason():
    admin = staff(Role.ADMIN)
    api = signed_in(admin)
    holder = staff(Role.EVENT_COORDINATOR)
    expiry = (timezone.now() + timedelta(hours=2)).replace(microsecond=0)
    grant_id = do_grant(api, holder, "SIDEQUEST_REVIEW", expires_at=expiry.isoformat()).json()["grant"]["id"]
    entry = grant_audits(grant_id, AuditAction.PERMISSION_GRANTED).get()
    # N-9: a staff holder is not the audit participant; the holder is in metadata
    assert (entry.actor_id, entry.actor_role, entry.participant_id) == (admin.pk, "ADMIN", None)
    assert entry.metadata == {
        "holder_account_id": holder.pk,
        "account_id": holder.pk,
        "permission": "SIDEQUEST_REVIEW",
        "expires_at": expiry.isoformat(),
    }
    assert (entry.reason, entry.created_at is not None) == ("Needed for the event", True)  # ED-C17 (SD-123)
    do_revoke(api, grant_id, reason="Not needed")
    revoked = grant_audits(grant_id, AuditAction.PERMISSION_REVOKED).get()
    assert (revoked.reason, revoked.participant_id, revoked.actor_id) == ("Not needed", None, admin.pk)  # N-9
    assert revoked.metadata["holder_account_id"] == holder.pk
    assert revoked.metadata["permission"] == "SIDEQUEST_REVIEW"
    assert grant_audits(grant_id).count() == 2


def test_a_refused_grant_or_revoke_writes_nothing():
    admin = staff(Role.ADMIN)
    api = signed_in(admin)
    holder = staff(Role.COIN_MANAGER)
    refused(do_grant(api, holder), 400, "VALIDATION_FAILED")
    refused(do_revoke(api, 99999999), 404, "NOT_FOUND")
    assert not AuditLog.objects.filter(target_type="permission_grant").exists()
    assert not PermissionGrant.objects.exists()


# --- /api/auth/me uses the selector (C-3) -------------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-16", scope="infrastructure")
def test_me_lists_only_effective_grants():
    admin = staff(Role.ADMIN)
    volunteer = staff(Role.VOLUNTEER)
    make_grant(volunteer, admin)
    # Plan 4.3 section 12.1 (H M-1): the entry gains `scope`.
    assert signed_in(volunteer).get("/api/auth/me").json()["account"]["permissions"] == [
        {"permission": "PROCTOR", "expires_at": None, "scope": None}
    ]
    # A grant the role may not hold (stored directly), and a lapsed one, are never listed.
    vendor = staff(Role.VENDOR)
    make_grant(vendor, admin)
    lapsed_grant(volunteer, admin, "PROCTOR")
    assert signed_in(vendor).get("/api/auth/me").json()["account"]["permissions"] == []
    me = signed_in(volunteer).get("/api/auth/me").json()["account"]
    assert [p["permission"] for p in me["permissions"]] == ["PROCTOR"]


def test_me_hides_the_grant_of_a_volunteer_whose_security_state_is_not_none():
    admin = staff(Role.ADMIN)
    volunteer = staff(Role.VOLUNTEER)
    make_grant(volunteer, admin)
    api = signed_in(volunteer)
    type(volunteer).objects.filter(pk=volunteer.pk).update(security_state=SecurityState.MUST_CHANGE_PASSWORD)
    assert api.get("/api/auth/me").json()["account"]["permissions"] == []  # OD-31, read per request


# --- The grants view (FR-RBAC-3d, AT-RBAC-20) ---------------------------------------------------------------


@pytest.mark.srs("FR-RBAC-3d", "AT-RBAC-20")
def test_AT_RBAC_20_admin_sees_every_grant_with_scope_expiry_and_status_live_first():
    admin = staff(Role.ADMIN)
    api = signed_in(admin)
    holder = staff(Role.EVENT_COORDINATOR)
    old_revoked = make_grant(holder, admin, "SIDEQUEST_MANAGE", revoked_by=admin, revoked_at=timezone.now())
    lapsed = lapsed_grant(holder, admin, "PROCTOR")
    review = make_grant(holder, admin, "SIDEQUEST_REVIEW", expires_at=timezone.now() + timedelta(days=1))
    manage = make_grant(holder, admin, "SIDEQUEST_MANAGE")
    make_grant(staff(Role.VOLUNTEER), admin)  # another account's grant is not listed
    body = api.get(f"/api/admin/accounts/{holder.pk}/grants").json()
    assert body["ok"] is True and body["count"] == 4 and body["next"] is None and body["previous"] is None
    results = body["results"]
    # live first (newest first), then the rest (newest first)
    assert [r["id"] for r in results] == [manage.pk, review.pk, old_revoked.pk, lapsed.pk]
    assert {r["id"]: r["status"] for r in results} == {
        manage.pk: "ACTIVE",
        review.pk: "ACTIVE",
        old_revoked.pk: "REVOKED",
        lapsed.pk: "EXPIRED",
    }
    for entry in results:
        assert set(entry) == GRANT_KEYS | {"effective"} and entry["scope"] is None  # M-1: additive
    assert next(r for r in results if r["id"] == review.pk)["expires_at"] is not None


def test_the_grants_view_is_paginated():
    admin = staff(Role.ADMIN)
    holder = staff(Role.EVENT_COORDINATOR)
    for _ in range(3):
        make_grant(holder, admin, revoked_by=admin, revoked_at=timezone.now())
    body = signed_in(admin).get(f"/api/admin/accounts/{holder.pk}/grants?page_size=2").json()
    assert (body["count"], len(body["results"])) == (3, 2) and body["next"]


@pytest.mark.srs("FR-RBAC-3d", "AT-RBAC-20")
def test_non_admins_see_no_grants_at_all():
    # Deliberate change, ED-C17 (SD-123): was "non-admins see only Proctor grants on targets within
    # authority".
    admin = staff(Role.ADMIN)
    holder = staff(Role.EVENT_COORDINATOR)
    make_grant(holder, admin, "PROCTOR")
    volunteer = make_grant(staff(Role.VOLUNTEER), admin)
    for role in (Role.SIDEQUEST_MANAGER, Role.EVENT_COORDINATOR):
        api = signed_in(staff(role))
        for target in (holder.pk, volunteer.account_id, admin.pk):
            refused(api.get(f"/api/admin/accounts/{target}/grants"), 403, "FORBIDDEN")


def test_every_grant_route_is_refused_to_an_account_that_must_change_its_password():
    holder = staff(Role.VOLUNTEER)
    grant = make_grant(holder, staff(Role.ADMIN))
    restricted = account(role=Role.ADMIN, security=SecurityState.MUST_CHANGE_PASSWORD)
    api = signed_in(restricted)
    refused(do_grant(api, holder), 403, "PASSWORD_CHANGE_REQUIRED")
    refused(do_revoke(api, grant.pk), 403, "PASSWORD_CHANGE_REQUIRED")
    refused(api.get(f"/api/admin/accounts/{holder.pk}/grants"), 403, "PASSWORD_CHANGE_REQUIRED")


# --- Review conditions (security L-2, L-3; code review I-4; nits N2, N3) ------------------------------------


def test_an_expiry_sent_with_an_offset_is_stored_and_returned_as_the_same_instant():
    from datetime import datetime
    from datetime import timezone as dt_timezone

    api = signed_in(staff(Role.ADMIN))
    holder = staff(Role.VOLUNTEER)
    instant = (timezone.now() + timedelta(days=2)).replace(microsecond=0)
    local = instant.astimezone(dt_timezone(timedelta(hours=5, minutes=30)))
    assert local.isoformat().endswith("+05:30")
    created = do_grant(api, holder, expires_at=local.isoformat())
    assert created.status_code == 201
    assert PermissionGrant.objects.get().expires_at == instant
    returned = datetime.fromisoformat(created.json()["grant"]["expires_at"])
    assert returned == instant
    listed = api.get(f"/api/admin/accounts/{holder.pk}/grants").json()["results"][0]["expires_at"]
    assert datetime.fromisoformat(listed) == instant


def test_a_suspended_holders_grant_is_not_effective():
    from apps.access import selectors

    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    make_grant(holder, admin)
    # Plan 4.3 section 12.1 (H H-2): `has_permission` requires a context; NO_CONTEXT keeps the old meaning.
    no_context = selectors.NO_CONTEXT
    assert selectors.has_permission(holder, "PROCTOR", context=no_context) is True
    type(holder).objects.filter(pk=holder.pk).update(state=AccountState.SUSPENDED)
    assert selectors.has_permission(holder, "PROCTOR", context=no_context) is False
    assert selectors.effective_grants(holder).count() == 0
    assert selectors.permission_entries(holder) == []
    assert PermissionGrant.objects.get().revoked_at is None  # the row stays; the selector refuses it


@pytest.mark.parametrize(
    "security",
    [
        SecurityState.PENDING_PASSWORD_SETUP,
        SecurityState.MUST_CHANGE_PASSWORD,
        SecurityState.FORCE_PASSWORD_RESET,
    ],
)
def test_an_actor_whose_stored_security_state_is_restricted_is_refused_by_the_service(security):
    """L-2: the actor is re-checked after the locks and must be unrestricted, as the gate requires."""
    from apps.access import services

    restricted = account(role=Role.ADMIN, security=security)
    holder = staff(Role.VOLUNTEER)
    with pytest.raises(ApiError) as grant_refused:
        services.grant_permission(
            holder.pk, "PROCTOR", reason="x", expires_at=None, actor=restricted, source_address=None
        )
    assert (grant_refused.value.status, str(grant_refused.value.code)) == (403, "FORBIDDEN")
    existing = make_grant(holder, staff(Role.ADMIN))
    with pytest.raises(ApiError) as revoke_refused:
        services.revoke_permission(existing.pk, reason="x", actor=restricted, source_address=None)
    assert (revoke_refused.value.status, str(revoke_refused.value.code)) == (403, "FORBIDDEN")
    assert PermissionGrant.objects.filter(revoked_at__isnull=True).count() == 1
    assert PermissionGrant.objects.count() == 1


def test_an_actor_restricted_after_the_request_began_is_refused_under_the_locks(monkeypatch):
    """The stale `request.user` still looks unrestricted; the row as locked decides."""
    from apps.access import services

    admin, holder = staff(Role.ADMIN), staff(Role.VOLUNTEER)
    original = services._lock_actor_and_target

    def restricted_first(actor_id, target_id):
        type(admin).objects.filter(pk=admin.pk).update(security_state=SecurityState.MUST_CHANGE_PASSWORD)
        return original(actor_id, target_id)

    monkeypatch.setattr(services, "_lock_actor_and_target", restricted_first)
    with pytest.raises(ApiError) as refused_:
        services.grant_permission(
            holder.pk, "PROCTOR", reason="x", expires_at=None, actor=admin, source_address=None
        )
    assert refused_.value.status == 403
    assert not PermissionGrant.objects.exists()


def test_a_request_the_actors_role_can_never_make_is_refused_before_any_row_lock(monkeypatch):
    """L-3: the unlocked pre-check refuses without queueing behind, or crossing, another operation's locks."""
    from apps.access import services

    def no_locks(*args, **kwargs):
        raise AssertionError("a row lock was taken")

    monkeypatch.setattr(services, "_lock_actor_and_target", no_locks)
    admin = staff(Role.ADMIN)
    sqm, ec, coin = staff(Role.SIDEQUEST_MANAGER), staff(Role.EVENT_COORDINATOR), staff(Role.COIN_MANAGER)
    volunteer = staff(Role.VOLUNTEER)
    held_by_admin = make_grant(staff(Role.EVENT_COORDINATOR), admin, "SIDEQUEST_MANAGE")
    held_by_coin = make_grant(coin, admin, "PROCTOR")  # stored directly: a Coin Manager cannot hold it
    cases = [
        (sqm, admin.pk, "PROCTOR"),  # target outside authority
        (sqm, coin.pk, "PROCTOR"),
        (ec, sqm.pk, "PROCTOR"),
        (sqm, volunteer.pk, "SIDEQUEST_MANAGE"),  # permission not theirs to grant
        (ec, volunteer.pk, "SIDEQUEST_REVIEW"),
        (sqm, sqm.pk, "PROCTOR"),  # self
        (admin, admin.pk, "PROCTOR"),
    ]
    for actor, target_id, permission in cases:
        with pytest.raises(ApiError) as grant_refused:
            services.grant_permission(
                target_id, permission, reason="x", expires_at=None, actor=actor, source_address=None
            )
        assert (grant_refused.value.status, str(grant_refused.value.code)) == (403, "FORBIDDEN"), (
            actor.role,
            permission,
        )
    for actor, grant in ((sqm, held_by_admin), (ec, held_by_coin), (sqm, held_by_coin)):
        with pytest.raises(ApiError) as revoke_refused:
            services.revoke_permission(grant.pk, reason="x", actor=actor, source_address=None)
        assert (revoke_refused.value.status, str(revoke_refused.value.code)) == (403, "FORBIDDEN")
    assert PermissionGrant.objects.filter(revoked_at__isnull=False).count() == 0


def test_a_grant_that_changed_between_the_read_and_the_lock_is_refused_not_revoked(monkeypatch):
    """I-4: the locked row must be the grant the locks and checks were taken for."""
    from apps.access import services

    admin, holder = staff(Role.ADMIN), staff(Role.EVENT_COORDINATOR)
    grant = make_grant(holder, admin, "PROCTOR")
    monkeypatch.setattr(
        services,
        "after_locks",
        lambda: PermissionGrant.objects.filter(pk=grant.pk).update(permission="SIDEQUEST_REVIEW"),
    )
    with pytest.raises(ApiError) as refused_:
        services.revoke_permission(grant.pk, reason="x", actor=admin, source_address=None)
    assert (refused_.value.status, str(refused_.value.code)) == (400, "VALIDATION_FAILED")
    assert "grant_id" in refused_.value.errors
    assert PermissionGrant.objects.get(pk=grant.pk).revoked_at is None
    assert not grant_audits(grant.pk).exists()


# --- ED-C17 (SD-123): Admin only, with a reason on both ----------------------------------------------------


@pytest.mark.parametrize(
    "role",
    [
        Role.SIDEQUEST_MANAGER,
        Role.EVENT_COORDINATOR,
        *[r for r in (Role.COIN_MANAGER, Role.VOLUNTEER, Role.VENDOR, Role.PARTICIPANT)],
    ],
)
def test_every_non_admin_role_is_refused_on_grant_and_revoke_of_proctor_and_nothing_is_written(role):
    admin = staff(Role.ADMIN)
    holder = staff(Role.VOLUNTEER)
    existing = make_grant(holder, admin)
    api = signed_in(staff(role))
    refused(do_grant(api, staff(Role.VOLUNTEER)), 403, "FORBIDDEN")
    refused(do_revoke(api, existing.pk), 403, "FORBIDDEN")
    assert PermissionGrant.objects.count() == 1 and PermissionGrant.objects.get().revoked_at is None
    assert not AuditLog.objects.filter(
        action__in=[AuditAction.PERMISSION_GRANTED, AuditAction.PERMISSION_REVOKED]
    ).exists()


@pytest.mark.srs("FR-AUD-1", scope="infrastructure")
def test_an_admin_grant_and_revoke_succeed_and_the_audit_rows_carry_actor_target_time_and_reason():
    admin = staff(Role.ADMIN)
    api = signed_in(admin)
    holder = staff(Role.VOLUNTEER)
    grant_id = do_grant(api, holder, reason="Covers the registration desk").json()["grant"]["id"]
    granted = grant_audits(grant_id, AuditAction.PERMISSION_GRANTED).get()
    assert granted.actor_id == admin.pk and granted.actor_role == "ADMIN"
    assert granted.metadata["holder_account_id"] == holder.pk  # the affected user
    assert granted.reason == "Covers the registration desk" and granted.created_at is not None
    assert do_revoke(api, grant_id, reason="Desk closed").status_code == 200
    revoked = grant_audits(grant_id, AuditAction.PERMISSION_REVOKED).get()
    assert revoked.actor_id == admin.pk and revoked.metadata["holder_account_id"] == holder.pk
    assert revoked.reason == "Desk closed" and revoked.created_at is not None


@pytest.mark.parametrize("reason", [None, "", "   "])
def test_a_grant_and_a_revoke_need_a_reason_and_nothing_is_written_without_one(reason):
    admin = staff(Role.ADMIN)
    api = signed_in(admin)
    holder = staff(Role.VOLUNTEER)
    body = {"account_id": holder.pk, "permission": "PROCTOR"}
    revoke_body = {"grant_id": make_grant(staff(Role.VOLUNTEER), admin).pk}
    if reason is not None:
        body["reason"], revoke_body["reason"] = reason, reason
    assert (
        "reason"
        in refused(api.post("/api/admin/permissions/grant", body), 400, "VALIDATION_FAILED")["errors"]
    )
    assert (
        "reason"
        in refused(api.post("/api/admin/permissions/revoke", revoke_body), 400, "VALIDATION_FAILED")["errors"]
    )
    assert not PermissionGrant.objects.filter(account=holder).exists()
    assert PermissionGrant.objects.get(pk=revoke_body["grant_id"]).revoked_at is None
    assert not AuditLog.objects.filter(
        action__in=[AuditAction.PERMISSION_GRANTED, AuditAction.PERMISSION_REVOKED]
    ).exists()
