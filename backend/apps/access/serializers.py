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


SCOPE_TYPES = ("EVENT", "LAB_SESSION")


class ScopeSerializer(serializers.Serializer):
    """`scope`: `{"type": "EVENT", "event_id": <int>}` (plan 6.4) or `{"type": "LAB_SESSION", "session_ref":
    "LS-..."}` (4.8a, SQB-15). Shape only; the event or session itself is judged by the service under its
    locks. Unknown keys are refused, as at the top level."""

    type = serializers.ChoiceField(choices=SCOPE_TYPES)
    event_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    session_ref = serializers.RegexField(r"^LS-[0-9A-HJKMNP-TV-Z]{8}\Z", required=False)

    def validate(self, attrs):
        if attrs["type"] == "EVENT":
            if "event_id" not in attrs or "session_ref" in attrs:
                raise serializers.ValidationError(
                    {"event_id": ["Name the event (event_id) and nothing else."]}
                )
        elif "session_ref" not in attrs or "event_id" in attrs:
            raise serializers.ValidationError(
                {"session_ref": ["Name the lab session (session_ref) and nothing else."]}
            )
        return attrs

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
    `scope` is null, an event or a lab session (FR-RBAC-3c)."""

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
    or the lab session (4.8a).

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
