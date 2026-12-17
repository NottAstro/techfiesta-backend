"""Owner decision of 17 December 2026, N-6: suspending a staff account revokes its permission grants."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.access.models import PermissionGrant
from apps.accounts.models import Role
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from tests.access.helpers import grant_audits, lapsed_grant, make_grant, signed_in, staff
from tests.accounts.auth_api import refused

pytestmark = pytest.mark.django_db


def _suspend(api, target):
    return api.post(f"/api/admin/accounts/{target.pk}/suspend", {"reason": "Left the team"})


@pytest.mark.srs("FR-RBAC-9", scope="infrastructure")
def test_suspension_revokes_every_live_grant_and_reinstatement_does_not_revive_it():
    admin, holder, other = staff(Role.ADMIN), staff(Role.EVENT_COORDINATOR), staff(Role.EVENT_COORDINATOR)
    live = [make_grant(holder, admin, "PROCTOR"), make_grant(holder, admin, "SIDEQUEST_REVIEW")]
    expiring = make_grant(holder, admin, "SIDEQUEST_MANAGE", expires_at=timezone.now() + timedelta(days=1))
    lapsed = lapsed_grant(holder, admin, "PROCTOR")
    kept = make_grant(other, admin, "PROCTOR")
    api, holder_api = signed_in(admin), signed_in(holder)

    assert _suspend(api, holder).status_code == 200

    for grant in (*live, expiring):
        grant.refresh_from_db()
        assert grant.revoked_at is not None and grant.revoked_by_id == admin.pk
    assert PermissionGrant.objects.get(pk=lapsed.pk).revoked_at is None  # already dead: history unchanged
    assert PermissionGrant.objects.get(pk=kept.pk).revoked_at is None
    suspended = AuditLog.objects.get(action=AuditAction.ACCOUNT_SUSPENDED)
    for grant in (*live, expiring):
        row = grant_audits(grant.pk, AuditAction.PERMISSION_REVOKED).get()
        assert row.correlation_id == suspended.correlation_id and row.reason == "Left the team"
        assert row.metadata["cause"] == "suspension"
    refused(holder_api.get("/api/auth/me"), 401, "AUTHENTICATION_REQUIRED")

    response = api.post(f"/api/admin/accounts/{holder.pk}/reinstate", {"reason": "Returned"})
    assert response.status_code == 200
    assert not PermissionGrant.objects.filter(account=holder, revoked_at__isnull=True).exclude(pk=lapsed.pk)


@pytest.mark.parametrize("role", [r for r in Role.values if r != Role.ADMIN])
def test_no_other_role_can_suspend_so_no_grant_is_touched(role):
    admin, holder = staff(Role.ADMIN), staff(Role.EVENT_COORDINATOR)
    grant = make_grant(holder, admin)
    refused(_suspend(signed_in(staff(role)), holder), 403, "FORBIDDEN")
    assert PermissionGrant.objects.get(pk=grant.pk).revoked_at is None
    assert not AuditLog.objects.filter(action=AuditAction.PERMISSION_REVOKED).exists()
