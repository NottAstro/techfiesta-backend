"""Read-only account queries."""

from __future__ import annotations

from django.db.models import Q, QuerySet

from apps.access.capabilities import grantable_by, in_authority
from apps.access.models import GrantablePermission

from .models import Account, Role

LOOKUP_LIMIT = 20


def proctor_grant_candidates(actor: Account) -> QuerySet[Account]:
    """Accounts `actor` may grant PROCTOR to, by the same rules the grant service applies: the actor's role
    may grant it (`grantable_by`), the target role is in the actor's authority (`in_authority`) and may hold
    it (`role_may_hold`), and the target is ACTIVE, with a Volunteer additionally approved, that is, security
    state NONE (OD-31). Never the actor themself."""
    from apps.access.eligibility import eligible_holders  # lazy: access imports accounts models

    permission = GrantablePermission.PROCTOR
    if permission.value not in grantable_by(actor.role):
        return Account.objects.none()
    roles = [r for r in Role.values if in_authority(actor.role, r)]
    return eligible_holders(permission).filter(role__in=roles).exclude(pk=actor.pk)


def lookup_proctor_candidates(actor: Account, query: str) -> tuple[list[Account], bool]:
    """Up to LOOKUP_LIMIT matches by name or email (case-insensitive contains), ordered by name then id, and
    whether more existed."""
    matches = proctor_grant_candidates(actor).filter(
        Q(full_name__icontains=query) | Q(email__icontains=query)
    )
    rows = list(matches.order_by("full_name", "pk")[: LOOKUP_LIMIT + 1])
    return rows[:LOOKUP_LIMIT], len(rows) > LOOKUP_LIMIT
