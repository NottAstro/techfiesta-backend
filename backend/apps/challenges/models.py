"""Challenge pools, definitions and the approved version snapshots (slice 4.9a; SRS §8.2 to §8.4, §16.2;
FR-CHL-1 to 7f, FR-DATA-11d).

A pool is one festival day's set of challenges. Admin approves the pool with every reward and fee as one
package (FR-CHL-7a); each approval writes an append-only `ChallengePoolVersion`. The `is_free` invariant is
a CHECK for what a row may never say, plus triggers (migration 0001) for what an APPROVED or ACTIVE pool may
not hold."""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Now

ACCOUNT = settings.AUTH_USER_MODEL


class PoolState(models.TextChoices):
    DRAFT = "DRAFT", "Draft"
    PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
    APPROVED = "APPROVED", "Approved"
    ACTIVE = "ACTIVE", "Active"
    RETIRED = "RETIRED", "Retired"


APPROVED_STATES = (PoolState.APPROVED, PoolState.ACTIVE)


class VerificationMethod(models.TextChoices):
    AUTOMATIC = "AUTOMATIC", "Automatic"
    STAFF_VERIFIED = "STAFF_VERIFIED", "Staff verified"
    EVIDENCE_REVIEWED = "EVIDENCE_REVIEWED", "Evidence reviewed"


class ChallengePool(models.Model):
    ref = models.CharField(max_length=11, unique=True)
    name = models.CharField(max_length=120)
    festival_day = models.PositiveSmallIntegerField()
    version = models.PositiveIntegerField(default=1)
    state = models.CharField(max_length=20, choices=PoolState, default=PoolState.DRAFT)
    created_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    submitted_by = models.ForeignKey(ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    submitted_at = models.DateTimeField(null=True)
    approved_by = models.ForeignKey(ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField(null=True)
    activated_by = models.ForeignKey(ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    activated_at = models.DateTimeField(null=True)
    retired_by = models.ForeignKey(ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+")
    retired_at = models.DateTimeField(null=True)
    rejection_reason = models.CharField(max_length=1000, blank=True, default="")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(state__in=[s.value for s in PoolState]), name="challenges_pool_state"
            ),
            models.CheckConstraint(
                condition=~Q(state__in=[s.value for s in APPROVED_STATES])
                | (Q(approved_by__isnull=False) & Q(approved_at__isnull=False)),
                name="challenges_pool_approval_recorded",
            ),
            models.UniqueConstraint(
                fields=["festival_day"],
                condition=Q(state=PoolState.ACTIVE),
                name="challenges_pool_one_active_per_day",
            ),
        ]
        ordering = ["festival_day", "pk"]

    def __str__(self) -> str:
        return self.ref


class ChallengeDefinition(models.Model):
    ref = models.CharField(max_length=11, unique=True)
    pool = models.ForeignKey(ChallengePool, on_delete=models.PROTECT, related_name="definitions")
    name = models.CharField(max_length=120)
    description = models.TextField()
    failure_conditions = models.TextField()
    eligibility_rules = models.JSONField()  # the event eligibility object (SRS §4.4)
    acceptance_offset_minutes = models.PositiveIntegerField()  # ED-14: from assignment
    completion_offset_minutes = models.PositiveIntegerField()
    required_event = models.ForeignKey(
        "events.RegisterableEvent", null=True, on_delete=models.PROTECT, related_name="+"
    )
    requires_registration = models.BooleanField(default=False)
    requires_payment = models.BooleanField(default=False)
    requires_evidence = models.BooleanField(default=False)
    verification_method = models.CharField(max_length=20, choices=VerificationMethod)
    # FR-CHL-7e/7f: no default. NULL means "not yet decided" and is storable only outside an approved pool.
    is_free = models.BooleanField(null=True)
    acceptance_fee = models.BigIntegerField(null=True)  # whole coins (FR-CHL-7d)
    reward_coins = models.BigIntegerField()
    active = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    created_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(acceptance_offset_minutes__gt=0)
                & Q(completion_offset_minutes__gte=F("acceptance_offset_minutes")),
                name="challenges_def_offsets",
            ),
            models.CheckConstraint(condition=Q(reward_coins__gte=1), name="challenges_def_reward"),
            models.CheckConstraint(
                condition=Q(acceptance_fee__isnull=True) | Q(acceptance_fee__gte=0),
                name="challenges_def_fee_not_negative",
            ),
            models.CheckConstraint(
                condition=Q(is_free__isnull=True)
                | Q(acceptance_fee__isnull=True)
                | Q(is_free=True, acceptance_fee=0)
                | Q(is_free=False, acceptance_fee__gt=0),
                name="challenges_def_fee_matches_is_free",
            ),
            models.CheckConstraint(
                condition=Q(requires_payment=False) | Q(requires_registration=True),
                name="challenges_def_payment_needs_registration",
            ),
            models.CheckConstraint(
                condition=Q(requires_registration=False) | Q(required_event__isnull=False),
                name="challenges_def_registration_needs_event",
            ),
            models.CheckConstraint(
                condition=Q(verification_method__in=[m.value for m in VerificationMethod]),
                name="challenges_def_method",
            ),
            models.CheckConstraint(
                condition=Q(requires_evidence=True, verification_method=VerificationMethod.EVIDENCE_REVIEWED)
                | Q(requires_evidence=False) & ~Q(verification_method=VerificationMethod.EVIDENCE_REVIEWED),
                name="challenges_def_evidence_method",
            ),
            models.CheckConstraint(
                condition=~Q(verification_method=VerificationMethod.AUTOMATIC)
                | Q(requires_registration=True),
                name="challenges_def_automatic_has_condition",
            ),
        ]
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.ref


class ChallengePoolVersion(models.Model):
    """What Admin approved: the pool and every active definition, as they were. Append-only."""

    pool = models.ForeignKey(ChallengePool, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    snapshot = models.JSONField()
    approved_by = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["pool", "version"], name="challenges_poolversion_key"),
        ]

    def __str__(self) -> str:
        return f"pool {self.pool_id} v{self.version}"


# --- 4.9c: the condition signal (plan section 4) ------------------------------------------------------------


class SignalState(models.TextChoices):
    PENDING = "PENDING", "Pending"
    PROCESSED = "PROCESSED", "Processed"
    IGNORED = "IGNORED", "Ignored"


class SignalCause(models.TextChoices):
    PAYMENT = "PAYMENT", "Payment"
    ZERO_TOTAL = "ZERO_TOTAL", "Zero total"
    TEAM = "TEAM", "Team"
    REINSTATEMENT = "REINSTATEMENT", "Reinstatement"


class ChallengeConditionSignal(models.Model):
    """The outbox of "a registration was confirmed", one per registration, inserted inside the confirming
    transaction and worked later. `participant_id` and `event_id` are copies without a foreign key, so the
    insert locks nothing more there."""

    registration = models.ForeignKey(
        "registrations.Registration", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    participant_id = models.BigIntegerField()
    event_id = models.BigIntegerField()
    registration_confirmed_at = models.DateTimeField()
    cause = models.CharField(max_length=13, choices=SignalCause)
    state = models.CharField(
        max_length=9, choices=SignalState, default=SignalState.PENDING, db_default=SignalState.PENDING.value
    )
    processed_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["registration"], name="challenges_signal_registration"),
            models.CheckConstraint(
                condition=Q(state__in=[s.value for s in SignalState]), name="challenges_signal_state"
            ),
            models.CheckConstraint(
                condition=Q(cause__in=[c.value for c in SignalCause]), name="challenges_signal_cause"
            ),
            models.CheckConstraint(
                condition=Q(state=SignalState.PENDING, processed_at__isnull=True)
                | ~Q(state=SignalState.PENDING) & Q(processed_at__isnull=False),
                name="challenges_signal_processed",
            ),
        ]
        indexes = [
            models.Index(fields=["id"], condition=Q(state="PENDING"), name="challenges_signal_pending_idx")
        ]
        ordering = ["pk"]

    def __str__(self) -> str:
        return f"signal for registration {self.registration_id}"
