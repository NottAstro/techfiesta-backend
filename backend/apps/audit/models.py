"""The audit log: SRS §3.4.2 (FR-AUD-2) and §16.2 "AuditLog".

FR-AUD-2 field to column:
  Audit ID ............................. audit_id (opaque, unique; the internal id never leaves the API)
  Actor ID ............................. actor (FK, PROTECT); NULL for SYSTEM (scheduled jobs) or ANONYMOUS
                                         (an unidentified caller, e.g. a failed login for an unknown id)
  Actor type ........................... actor_role (role at the time of acting, SYSTEM or ANONYMOUS)
                                         + actor_permission (any permission exercised)
  Participant ID ....................... participant (FK, PROTECT)
  Event ID ............................. event_ref (public reference; events arrive in Phase 4.3)
  Attempt / challenge / registration /
  payment ID ........................... target_type + target_id (typed reference, decision D-AUD / I-16)
  Terminal ID .......................... terminal_ref (terminals arrive in Phase 4.8)
  Action ............................... action (apps.audit.actions.AuditAction) + module (generated)
  Reason, Previous status, New status .. reason, previous_status, new_status
  Correlation ID ....................... correlation_id
  Timestamp ............................ created_at (database time, now())
  Source address ....................... source_address
  (non-personal facts) ................. metadata — never credentials (FR-RBAC-14m), enforced by the service

Rows are append-only (FR-AUD-3, FR-DATA-16): the runtime role has INSERT and SELECT only, and a row trigger
(migration 0002, TB-49) refuses UPDATE and DELETE for every role. Corrections are new `audit.correction` rows.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Func, Q, Value
from django.db.models.functions import Now

from apps.accounts.models import Role

SYSTEM_ACTOR = "SYSTEM"
ANONYMOUS_ACTOR = "ANONYMOUS"
NON_ACCOUNT_ACTORS = (SYSTEM_ACTOR, ANONYMOUS_ACTOR)


class AuditLog(models.Model):
    audit_id = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    actor_role = models.CharField(max_length=32)
    actor_permission = models.CharField(max_length=32, blank=True, default="")

    participant = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    event_ref = models.CharField(max_length=64, blank=True, default="")
    target_type = models.CharField(max_length=32, blank=True, default="")
    target_id = models.CharField(max_length=64, blank=True, default="")
    terminal_ref = models.CharField(max_length=64, blank=True, default="")

    action = models.CharField(max_length=64)
    module = models.GeneratedField(
        expression=Func(
            F("action"), Value("."), Value(1), function="split_part", output_field=models.CharField()
        ),
        output_field=models.CharField(max_length=64),
        db_persist=True,
    )
    reason = models.TextField(blank=True, default="")
    previous_status = models.CharField(max_length=32, blank=True, default="")
    new_status = models.CharField(max_length=32, blank=True, default="")

    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    source_address = models.GenericIPAddressField(null=True, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        # actor and participant are indexed as foreign keys; these complete FR-DATA-17's retrieval paths.
        indexes = [
            models.Index(fields=["correlation_id"], name="audit_correlation_idx"),
            models.Index(fields=["action"], name="audit_action_idx"),
            models.Index(fields=["module"], name="audit_module_idx"),
            models.Index(fields=["created_at"], name="audit_created_at_idx"),
            # 4.1 S-5: per-target history in time order (campus and category history, grant-expiry scans).
            models.Index(
                fields=["target_type", "target_id", "created_at"],
                condition=~Q(target_type=""),
                name="audit_target_idx",
            ),
            # 4.3 E-20: the per-event history, in time order (event_ref is the public reference, E-5).
            models.Index(
                fields=["event_ref", "created_at"],
                condition=~Q(event_ref=""),
                name="audit_event_ref_idx",
            ),
            # 4.14a1 (AN-1, FR-ANL-8): staff activity per actor over a period, newest first.
            models.Index(
                fields=["actor", "created_at"],
                condition=Q(actor__isnull=False),
                name="audit_actor_created_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(action__regex=r"^[a-z_]+\.[a-z_]+$"), name="audit_auditlog_action_format"
            ),
            models.CheckConstraint(
                condition=Q(actor_role__in=[*Role.values, *NON_ACCOUNT_ACTORS]),
                name="audit_auditlog_actor_role_valid",
            ),
            # An account actor carries its role; SYSTEM and ANONYMOUS have no account.
            models.CheckConstraint(
                condition=(Q(actor__isnull=True) & Q(actor_role__in=NON_ACCOUNT_ACTORS))
                | (Q(actor__isnull=False) & ~Q(actor_role__in=NON_ACCOUNT_ACTORS)),
                name="audit_auditlog_actor_consistent",
            ),
            models.CheckConstraint(
                condition=(Q(target_type="") & Q(target_id="")) | (~Q(target_type="") & ~Q(target_id="")),
                name="audit_auditlog_target_complete",
            ),
        ]

    def __str__(self) -> str:
        return f"AuditLog {self.audit_id}"
