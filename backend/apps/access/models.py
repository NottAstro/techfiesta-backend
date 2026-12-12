"""Permission grants: SRS §16.2 "PermissionGrant" (FR-RBAC-3a, 3c, 9).

The catalogue (FR-RBAC-3a) has four permissions. `EVENT_MANAGE` is implicit in the Event Coordinator role and
is never granted, so the table stores only the three grantable ones (SD-15). Scope columns (event, lab
session) arrive with those entities: `scope_event` in Phase 4.3 (access.0002), the lab session in 4.8a
(access.0003, SQB-15). The scope is read only through the two selectors of `selectors.py`
(E-29).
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
    # FR-RBAC-3c (slice 4.3, plan 3.9, E-19): null means platform-wide. `db_index=False`: the partial index
    # below replaces Django's default full index (C 4.3-7).
    scope_event = models.ForeignKey(
        "events.RegisterableEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_column="scope_event_id",
        db_index=False,
    )
    # 4.8a (SQB-15): a PROCTOR grant may be limited to one lab session. At most one scope per grant (CHECK).
    scope_lab_session = models.ForeignKey(
        "sidequest.LabSession",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_column="scope_lab_session_id",
        db_index=False,
    )

    class Meta:
        indexes = [
            models.Index(fields=["account", "permission"], name="access_grant_acct_perm_idx"),
            models.Index(
                fields=["scope_event"],
                condition=Q(scope_event__isnull=False),
                name="access_grant_scope_event_idx",
            ),
            models.Index(
                fields=["scope_lab_session"],
                condition=Q(scope_lab_session__isnull=False),
                name="access_grant_scope_session_idx",
            ),
        ]
        # The exclusion constraint `access_grant_one_live_per_scope` (E-30) is created by `RunSQL` in
        # access.0002 and rebuilt with the lab-session column in access.0003: Django cannot declare its
        # time-range expression, so it is not in this list.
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
            models.CheckConstraint(
                condition=Q(scope_event__isnull=True) | Q(scope_lab_session__isnull=True),
                name="access_grant_one_scope",
            ),
            models.CheckConstraint(
                condition=Q(scope_lab_session__isnull=True) | Q(permission="PROCTOR"),
                name="access_grant_session_scope_proctor",
            ),
        ]

    def __str__(self) -> str:
        return f"PermissionGrant {self.pk}"
