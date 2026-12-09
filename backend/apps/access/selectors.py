"""The one place that decides which grants count (Task 11, C-3; FR-RBAC-16, FR-DATA-28).

Read on every request and never cached, so a revocation, an expiry, a suspension, a role change or a security
state applies to the very next request. A grant counts only if all of these hold, in one statement:
- it is not revoked;
- `expires_at` is null or after the current time (a grant is refused exactly at `expires_at`; FR-RBAC-9);
- the holder's current role may hold the permission (FR-RBAC-8, C-2);
- the holder is `ACTIVE`;
- a Volunteer holder has security state `NONE` (OD-31: "approved Volunteer").
"""

from __future__ import annotations

from datetime import datetime

from django.db.models import Case, IntegerField, Q, QuerySet, Value, When
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role, SecurityState

from .capabilities import HOLDER_ROLES, Capability, grantable_by, in_authority, role_has
from .models import PermissionGrant

STATUS_ACTIVE = "ACTIVE"
STATUS_EXPIRED = "EXPIRED"
STATUS_REVOKED = "REVOKED"


def live_q(now: datetime) -> Q:
    """Not revoked and not expired at `now`: the state of the grant row alone."""
    return Q(revoked_at__isnull=True) & (Q(expires_at__isnull=True) | Q(expires_at__gt=now))


def _holder_may_hold() -> Q:
    """The holder's current role may hold the grant's permission (joined on the account row)."""
    allowed = Q(pk__in=[])
    for permission, roles in HOLDER_ROLES.items():
        allowed |= Q(permission=permission, account__role__in=roles)
    return allowed


def effective_grants(account: Account, *, now: datetime | None = None) -> QuerySet[PermissionGrant]:
    """The grants that count for `account` at `now` (default: the current time), judged against the account
    row as stored, not against the instance passed."""
    now = now or timezone.now()
    volunteer_unrestricted = ~Q(account__role=Role.VOLUNTEER) | Q(account__security_state=SecurityState.NONE)
    return (
        PermissionGrant.objects.filter(account_id=account.pk, account__state=AccountState.ACTIVE)
        .filter(live_q(now), _holder_may_hold(), volunteer_unrestricted)
        .order_by("permission", "pk")
    )


def effective_grant_ids(account: Account, *, now: datetime) -> set[int]:
    """The ids of the grants that count for `account` at `now`: `effective_grants`, no second rule (M-1)."""
    return set(effective_grants(account, now=now).values_list("pk", flat=True))


def has_permission(account: Account, permission: str, *, now: datetime | None = None) -> bool:
    return effective_grants(account, now=now).filter(permission=permission).exists()


def permission_entries(account: Account, *, now: datetime | None = None) -> list[dict]:
    """`GET /api/auth/me` shape: `[{"permission", "expires_at"}]`, one entry per effective grant."""
    return [
        {"permission": g.permission, "expires_at": g.expires_at.isoformat() if g.expires_at else None}
        for g in effective_grants(account, now=now)
    ]


def grant_status(grant: PermissionGrant, now: datetime) -> str:
    if grant.revoked_at is not None:
        return STATUS_REVOKED
    if grant.expires_at is not None and grant.expires_at <= now:
        return STATUS_EXPIRED
    return STATUS_ACTIVE


def grants_of(account_id: int, *, permissions: frozenset[str] | None, now: datetime) -> QuerySet:
    """Every grant of an account (any status), live first, then newest first (AT-RBAC-20). `permissions`
    narrows the list to those permissions (a non-Admin sees `PROCTOR` only); `None` means all."""
    grants = PermissionGrant.objects.filter(account_id=account_id)
    if permissions is not None:
        grants = grants.filter(permission__in=permissions)
    return grants.order_by(
        Case(When(live_q(now), then=Value(0)), default=Value(1), output_field=IntegerField()),
        "-granted_at",
        "-pk",
    )


OUT_OF_AUTHORITY = object()  # `visible_permissions`: the target is outside the viewer's authority


def visible_permissions(viewer: Account, target: Account):
    """Which permissions of `target` the viewer may list (C-6): `None` for every grant (GRANT_ANY, an Admin);
    otherwise the permissions the viewer may grant, provided the target is within the viewer's authority, else
    `OUT_OF_AUTHORITY`."""
    if role_has(viewer.role, Capability.GRANT_ANY):
        return None
    if not in_authority(viewer.role, target.role):
        return OUT_OF_AUTHORITY
    return grantable_by(viewer.role)
