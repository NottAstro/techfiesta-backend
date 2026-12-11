"""Payloads of the permission-grant endpoints (Task 11, C-6; FR-RBAC-3d)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from django.utils import timezone
from rest_framework import serializers

from .models import GrantablePermission, PermissionGrant
from .selectors import grant_status, scope_payload

NOT_ACCEPTED = "This field is not accepted."


class _StrictSerializer(serializers.Serializer):
    """Refuses every field it does not declare."""

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: NOT_ACCEPTED for name in unknown})
        return attrs


LAB_SESSION_LATER = "Lab-session scope arrives with SideQuest."


class ScopeSerializer(serializers.Serializer):
    """`scope`: `{"type": "EVENT", "event_id": <int>}` (plan 6.4). Shape only; the event itself is judged by
    the service under its locks. Unknown keys are refused, as at the top level."""

    type = serializers.CharField(max_length=40)
    event_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)

    def validate_type(self, value):
        if value != "EVENT":
            raise serializers.ValidationError(LAB_SESSION_LATER)  # LAB_SESSION: 4.8; nothing else exists
        return value

    def to_internal_value(self, data):
        unknown = sorted(set(data) - set(self.fields)) if isinstance(data, Mapping) else []
        try:
            value = super().to_internal_value(data)
        except serializers.ValidationError as exc:
            if not unknown or not isinstance(exc.detail, dict):
                raise
            raise serializers.ValidationError(
                {**exc.detail, **dict.fromkeys(unknown, [NOT_ACCEPTED])}
            ) from exc
        if unknown:
            raise serializers.ValidationError(dict.fromkeys(unknown, [NOT_ACCEPTED]))
        return value


class GrantSerializer(_StrictSerializer):
    """`POST /api/admin/permissions/grant`: `{account_id, permission, reason, expires_at?, scope?}`.
    `EVENT_MANAGE` and every unknown permission fail the choice check (FR-RBAC-3a).
    `scope` is null or an event (FR-RBAC-3c)."""

    account_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    permission = serializers.ChoiceField(choices=GrantablePermission.values)
    reason = serializers.CharField(max_length=2000)  # ED-C17 (SD-123): required, as for every account action
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)
    scope = ScopeSerializer(required=False, allow_null=True, default=None)

    def validate_expires_at(self, value):
        if value is not None and value <= timezone.now():
            raise serializers.ValidationError("The expiry must be in the future.")
        return value


class RevokeSerializer(_StrictSerializer):
    """`POST /api/admin/permissions/revoke`: `{grant_id, reason}` (ED-C17: required)."""

    grant_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    reason = serializers.CharField(max_length=2000)


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def grant_payload(grant: PermissionGrant, *, now: datetime, effective: bool | None = None) -> dict:
    """The `grant` object (plan §3). `scope` is null, or the event the grant is limited to (plan 4.3 6.4;
    FR-RBAC-3c stays Partial until the lab-session scope of 4.8).

    `effective` (M-1, additive) is added only when the caller computed it from the effective-grant selector:
    it says whether the grant counts now, which `status` (the row alone) does not (a suspended holder, a role
    that may no longer hold the permission, an unfinished Volunteer setup)."""
    payload = {
        "id": grant.pk,
        "account_id": grant.account_id,
        "permission": grant.permission,
        "scope": scope_payload(grant),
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
