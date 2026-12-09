"""The one rule for who may hold a grantable permission (C-2, FR-RBAC-8, OD-31).

A holder is eligible when all of these hold: the role may hold the permission (`role_may_hold`), the
account is `ACTIVE`, and a Volunteer has security state `NONE` (OD-31: "approved Volunteer"). The same rule
is used as a queryset filter (`eligible_holders`, grant candidates), as a Q over a related account
(`holder_q`, effective grants) and as a per-object check (`ineligibility`, the grant service), so the
three cannot drift.
"""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.accounts.models import Account, AccountState, Role, SecurityState

from .capabilities import role_may_hold

NOT_ACTIVE = "not_active"
ROLE_CANNOT_HOLD = "role_cannot_hold"
VOLUNTEER_NOT_APPROVED = "volunteer_not_approved"


def holder_q(permission: str, prefix: str = "") -> Q:
    """Q for an account row (or, with `prefix="account__"`, the account joined to another row) that may hold
    `permission`."""
    roles = [r for r in Role.values if role_may_hold(r, permission)]
    unrestricted_volunteer = ~Q(**{f"{prefix}role": Role.VOLUNTEER}) | Q(
        **{f"{prefix}security_state": SecurityState.NONE}
    )
    return Q(**{f"{prefix}state": AccountState.ACTIVE, f"{prefix}role__in": roles}) & unrestricted_volunteer


def eligible_holders(permission: str) -> QuerySet[Account]:
    return Account.objects.filter(holder_q(permission))


def ineligibility(target: Account, permission: str) -> str | None:
    """None if `target` may hold `permission`, else the first reason (a constant above)."""
    if target.state != AccountState.ACTIVE:
        return NOT_ACTIVE
    if not role_may_hold(target.role, permission):
        return ROLE_CANNOT_HOLD
    if target.role == Role.VOLUNTEER and target.security_state != SecurityState.NONE:
        return VOLUNTEER_NOT_APPROVED
    return None
