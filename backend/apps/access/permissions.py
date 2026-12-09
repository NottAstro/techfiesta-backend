"""DRF permission classes for role-based access (FR-RBAC-1, FR-RBAC-3).

Every decision is made on the server from the account loaded fresh for this request (FR-RBAC-16, FR-DATA-28);
nothing about the role is cached in the session.

- `HasCapability`: a role-level capability of the §2.4 table (`apps.access.capabilities`, Task 11, C-8). It
  replaces the old `IsAdminOrEventCoordinator` with the same admitted roles; the services still decide scope.
- `HasGrantedPermission`: a named permission held through an effective grant (FR-RBAC-3a, FR-RBAC-16), read
  per request through `apps.access.selectors`. Used by Proctor-gated endpoints (Phase 4.8).
- `IsAdmin` is the minimal Admin-role check of SD-35 (Task 4), kept where no capability row fits.
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission

from apps.accounts.models import Role

from . import selectors
from .capabilities import Capability, role_has


class HasCapability(BasePermission):
    """Admits a signed-in account whose role holds `capability`; every other role is refused FORBIDDEN.
    Subclass through `requires(...)`."""

    capability: Capability
    message = "You may not do this."

    def has_permission(self, request, view) -> bool:
        account = request.user
        return bool(account and account.is_authenticated and role_has(account.role, self.capability))


def requires(capability: Capability, message: str | None = None) -> type[HasCapability]:
    """A permission class for one capability, with an optional refusal message."""
    attrs: dict = {"capability": capability}
    if message:
        attrs["message"] = message
    return type(f"Has_{capability.value}", (HasCapability,), attrs)


class HasGrantedPermission(BasePermission):
    """Admits a signed-in account holding an effective grant of `permission` right now. Subclass through
    `granted(...)`."""

    permission: str
    message = "You do not hold the permission this needs."

    def has_permission(self, request, view) -> bool:
        account = request.user
        # H H-2: a view has no event row read under a lock, so it decides with NO_CONTEXT: a grant scoped to
        # an event never counts here, whatever the URL or body names.
        return bool(
            account
            and account.is_authenticated
            and selectors.has_permission(account, self.permission, context=selectors.NO_CONTEXT)
        )


def granted(permission: str, message: str | None = None) -> type[HasGrantedPermission]:
    attrs: dict = {"permission": str(permission)}
    if message:
        attrs["message"] = message
    return type(f"Granted_{permission}", (HasGrantedPermission,), attrs)


class IsAdmin(BasePermission):
    """Allows only a signed-in account whose role is Admin; every other role is refused FORBIDDEN."""

    message = "Only an Admin may do this."

    def has_permission(self, request, view) -> bool:
        account = request.user
        return bool(account and account.is_authenticated and account.role == Role.ADMIN)
