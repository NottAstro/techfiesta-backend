"""TEST-ONLY helpers for the Task 11 tests."""

from __future__ import annotations

import itertools
from datetime import timedelta

from django.utils import timezone

from apps.access.models import PermissionGrant
from apps.accounts.models import Account
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account

_event_ids = itertools.count(1)


def signed_in(person: Account) -> Api:
    api = Api()
    assert api.login(person.email, PASSWORD).status_code == 200
    return api


def staff(role: str) -> Account:
    return account(role=role)


def grant_body(target: Account, permission: str = "PROCTOR", **extra) -> dict:
    # ED-C17 (SD-123): a grant carries a reason; the default keeps the older tests readable.
    return {"account_id": target.pk, "permission": permission, "reason": "Needed for the event", **extra}


def do_grant(api: Api, target: Account, permission: str = "PROCTOR", **extra):
    return api.post("/api/admin/permissions/grant", grant_body(target, permission, **extra))


def do_revoke(api: Api, grant_id: int, **extra):
    # ED-C17 (SD-123): a revocation carries a reason; pass `reason=...` to override the default.
    return api.post(
        "/api/admin/permissions/revoke", {"grant_id": grant_id, "reason": "No longer needed", **extra}
    )


def make_grant(holder: Account, by: Account, permission: str = "PROCTOR", **fields) -> PermissionGrant:
    """A grant written directly (bypassing the service), for setting up states the API cannot create.

    A grant given `revoked_at` and no `granted_at` is granted at that same instant (a grant revoked the moment
    it was made): its live period is empty. Plan 4.3 E-30 (`access_grant_one_live_per_scope`) refuses two
    overlapping live periods for one (account, permission, scope), and the database default `granted_at` (the
    transaction start) would otherwise overlap a live grant made in the same test."""
    if fields.get("revoked_at") is not None and "granted_at" not in fields:
        fields["granted_at"] = fields["revoked_at"]
    return PermissionGrant.objects.create(account=holder, permission=permission, granted_by=by, **fields)


def lapsed_grant(holder: Account, by: Account, permission: str = "PROCTOR", *, ago_minutes: int = 30):
    now = timezone.now()
    return make_grant(
        holder,
        by,
        permission,
        granted_at=now - timedelta(minutes=ago_minutes + 60),
        expires_at=now - timedelta(minutes=ago_minutes),
    )


def grant_audits(grant_id: int, action: str | None = None):
    rows = AuditLog.objects.filter(target_type="permission_grant", target_id=str(grant_id))
    return rows.filter(action=action) if action else rows


# --- 4.3 CP-6: events for scoped grants (created through the real services) -------------------------------


def sidequest_event(admin: Account | None = None, **fields):
    """An event with SideQuest linkage (the one kind a Proctor grant may be scoped to), made by the event
    service as an Admin. Extra `fields` are event fields (for example `requires_sidequest_linkage=False`)."""
    import uuid

    from apps.events import service

    n = next(_event_ids)
    data = {
        "title": f"Scoped Event {n}",
        "slug": f"scoped-event-{n}",
        "requires_sidequest_linkage": True,
        **fields,
    }
    return service.create_event(data, actor=admin or staff("ADMIN"), correlation_id=uuid.uuid4())


def assign_coordinator(event, coordinator: Account, *, by: Account | None = None):
    """Assign `coordinator` to `event` through the staff service (a live, effective assignment)."""
    import uuid

    from apps.events import staff as event_staff

    return event_staff.assign(
        event.pk, coordinator.pk, actor=by or staff("ADMIN"), correlation_id=uuid.uuid4()
    )


def assigned_sidequest_event(coordinator: Account, **fields):
    """A SideQuest event the Coordinator is effectively assigned to."""
    event = sidequest_event(**fields)
    assign_coordinator(event, coordinator)
    return event


def archive_event(event, *, admin: Account | None = None):
    import uuid

    from apps.events import service
    from apps.events.models import RegisterableEvent

    current = RegisterableEvent.objects.get(pk=event.pk)
    return service.archive_event(
        event.pk,
        version=current.version,
        reason="Test archive",
        actor=admin or staff("ADMIN"),
        correlation_id=uuid.uuid4(),
    )
