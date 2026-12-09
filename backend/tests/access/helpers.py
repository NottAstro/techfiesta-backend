"""TEST-ONLY helpers for the Task 11 tests."""

from __future__ import annotations

from datetime import timedelta

from django.utils import timezone

from apps.access.models import PermissionGrant
from apps.accounts.models import Account
from apps.audit.models import AuditLog
from tests.accounts.auth_api import PASSWORD, Api, account


def signed_in(person: Account) -> Api:
    api = Api()
    assert api.login(person.email, PASSWORD).status_code == 200
    return api


def staff(role: str) -> Account:
    return account(role=role)


def grant_body(target: Account, permission: str = "PROCTOR", **extra) -> dict:
    return {"account_id": target.pk, "permission": permission, **extra}


def do_grant(api: Api, target: Account, permission: str = "PROCTOR", **extra):
    return api.post("/api/admin/permissions/grant", grant_body(target, permission, **extra))


def do_revoke(api: Api, grant_id: int, **extra):
    return api.post("/api/admin/permissions/revoke", {"grant_id": grant_id, **extra})


def make_grant(holder: Account, by: Account, permission: str = "PROCTOR", **fields) -> PermissionGrant:
    """A grant written directly (bypassing the service), for setting up states the API cannot create."""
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
