"""Permission grants: SRS §16.2 "PermissionGrant" (FR-RBAC-3a, 3c, 9).

The catalogue (FR-RBAC-3a) has four permissions. `EVENT_MANAGE` is implicit in the Event Coordinator role and
is never granted, so the table stores only the three grantable ones (SD-15). Scope columns (event, lab
session) arrive with those entities in Phases 4.3 and 4.8; until then FR-RBAC-3c is Partial.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Now


class Permission(models.TextChoices):
    """The full catalogue (FR-RBAC-3a)."""

    PROCTOR = "PROCTOR", "Proctor"
    SIDEQUEST_MANAGE = "SIDEQUEST_MANAGE", "SideQuest manage"
    SIDEQUEST_REVIEW = "SIDEQUEST_REVIEW", "SideQuest review"
    EVENT_MANAGE = "EVENT_MANAGE", "Event manage (implicit in Event Coordinator; never granted)"


class GrantablePermission(models.TextChoices):
    """The permissions a grant may carry (SD-15)."""

    PROCTOR = Permission.PROCTOR.value, Permission.PROCTOR.label
    SIDEQUEST_MANAGE = Permission.SIDEQUEST_MANAGE.value, Permission.SIDEQUEST_MANAGE.label
    SIDEQUEST_REVIEW = Permission.SIDEQUEST_REVIEW.value, Permission.SIDEQUEST_REVIEW.label


class PermissionGrant(models.Model):
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="permission_grants"
    )
    permission = models.CharField(max_length=24, choices=GrantablePermission.choices)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    granted_at = models.DateTimeField(db_default=Now())
    expires_at = models.DateTimeField(null=True, blank=True)  # FR-RBAC-9
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["account", "permission"], name="access_grant_acct_perm_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(permission__in=GrantablePermission.values),
                name="access_grant_permission_grantable",
            ),
            models.CheckConstraint(
                condition=(Q(revoked_by__isnull=True) & Q(revoked_at__isnull=True))
                | (Q(revoked_by__isnull=False) & Q(revoked_at__isnull=False)),
                name="access_grant_revocation_complete",
            ),
            models.CheckConstraint(
                condition=Q(expires_at__isnull=True) | Q(expires_at__gt=F("granted_at")),
                name="access_grant_expires_after_grant",
            ),
        ]

    def __str__(self) -> str:
        return f"PermissionGrant {self.pk}"
