"""Payloads of the permission-grant endpoints (Task 11, C-6; FR-RBAC-3d)."""

from __future__ import annotations

from datetime import datetime

from django.utils import timezone
from rest_framework import serializers

from .models import GrantablePermission, PermissionGrant
from .selectors import grant_status

NOT_ACCEPTED = "This field is not accepted."


class _StrictSerializer(serializers.Serializer):
    """Refuses every field it does not declare, a `scope` included (scope arrives with Phase 4.3 / 4.8)."""

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: NOT_ACCEPTED for name in unknown})
        return attrs


class GrantSerializer(_StrictSerializer):
    """`POST /api/admin/permissions/grant`: `{account_id, permission, expires_at?}`. `EVENT_MANAGE` and every
    unknown permission fail the choice check (FR-RBAC-3a)."""

    account_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    permission = serializers.ChoiceField(choices=GrantablePermission.values)
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)

    def validate_expires_at(self, value):
        if value is not None and value <= timezone.now():
            raise serializers.ValidationError("The expiry must be in the future.")
        return value


class RevokeSerializer(_StrictSerializer):
    """`POST /api/admin/permissions/revoke`: `{grant_id, reason?}`."""

    grant_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def grant_payload(grant: PermissionGrant, *, now: datetime, effective: bool | None = None) -> dict:
    """The `grant` object (plan §3). `scope` is null until the scope columns exist (FR-RBAC-3c, Partial).

    `effective` (M-1, additive) is added only when the caller computed it from the effective-grant selector:
    it says whether the grant counts now, which `status` (the row alone) does not (a suspended holder, a role
    that may no longer hold the permission, an unfinished Volunteer setup)."""
    payload = {
        "id": grant.pk,
        "account_id": grant.account_id,
        "permission": grant.permission,
        "scope": None,
        "granted_by": grant.granted_by_id,
        "granted_at": _iso(grant.granted_at),
        "expires_at": _iso(grant.expires_at),
        "revoked_by": grant.revoked_by_id,
        "revoked_at": _iso(grant.revoked_at),
        "status": grant_status(grant, now),
    }
    if effective is not None:
        payload["effective"] = effective
    return payload
