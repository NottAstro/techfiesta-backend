"""Challenge pools, definitions and the approved version snapshots (slice 4.9a; SRS §8.2 to §8.4, §16.2;
FR-CHL-1 to 7f, FR-DATA-11d).

A pool is one festival day's set of challenges. Admin approves the pool with every reward and fee as one
package (FR-CHL-7a); each approval writes an append-only `ChallengePoolVersion`. The `is_free` invariant is
a CHECK for what a row may never say, plus triggers (migration 0001) for what an APPROVED or ACTIVE pool may
not hold."""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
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


# --- 4.9b: the assignment outbox and the assignment (FR-CHL-8 to 18, FR-CHL-23, FR-DATA-11, 12) -------------


class TriggerState(models.TextChoices):
    PENDING = "PENDING", "Pending"
    ASSIGNED = "ASSIGNED", "Assigned"
    SKIPPED = "SKIPPED", "Skipped"


class SkipReason(models.TextChoices):
    NO_ACTIVE_POOL = "NO_ACTIVE_POOL", "No active pool"
    NO_ELIGIBLE_CHALLENGE = "NO_ELIGIBLE_CHALLENGE", "No eligible challenge"
    WINDOW_TOO_SHORT = "WINDOW_TOO_SHORT", "Window too short"
    ALLOWANCE_USED = "ALLOWANCE_USED", "Allowance used"
    ERROR_LIMIT = "ERROR_LIMIT", "Too many processing errors"


class AssignmentState(models.TextChoices):
    """SRS §8.6. ACCEPTED and PAYMENT_CONFIRMED are passed through inside one transaction, never stored."""

    ASSIGNED = "ASSIGNED", "Assigned"
    PAYMENT_PENDING = "PAYMENT_PENDING", "Payment pending"
    COMPLETION_PENDING = "COMPLETION_PENDING", "Completion pending"
    UNDER_REVIEW = "UNDER_REVIEW", "Under review"
    COMPLETED = "COMPLETED", "Completed"
    REWARDED = "REWARDED", "Rewarded"
    REJECTED = "REJECTED", "Rejected"
    EXPIRED = "EXPIRED", "Expired"
    FAILED = "FAILED", "Failed"


TERMINAL_STATES = (
    AssignmentState.REWARDED,
    AssignmentState.REJECTED,
    AssignmentState.EXPIRED,
    AssignmentState.FAILED,
)
# Accepted and not yet completed or under review: what a participant may withdraw from (ED-13) and what the
# completion deadline ends (FR-CHL-23; CL-12 leaves UNDER_REVIEW alone).
ACCEPTED_OPEN_STATES = (AssignmentState.PAYMENT_PENDING, AssignmentState.COMPLETION_PENDING)


class ChallengeTrigger(models.Model):
    """The outbox row the 4.8c approval hook inserts: one per participant, festival day and sequence (ED-17).
    A worker turns it into at most one assignment."""

    participant = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    festival_day = models.PositiveSmallIntegerField()
    seq = models.PositiveSmallIntegerField(default=1)
    attempt = models.ForeignKey("sidequest.Attempt", on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=10, choices=TriggerState, default=TriggerState.PENDING)
    skip_reason = models.CharField(max_length=24, blank=True, default="", db_default="")
    created_at = models.DateTimeField(db_default=Now())
    processed_at = models.DateTimeField(null=True)
    next_try_at = models.DateTimeField(db_default=Now())
    tries = models.PositiveIntegerField(default=0, db_default=0)  # waits for an ACTIVE pool
    errors = models.PositiveIntegerField(default=0, db_default=0)  # failed attempts to process

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["participant", "festival_day", "seq"], name="challenges_trigger_key"
            ),
            models.CheckConstraint(
                condition=Q(state__in=[s.value for s in TriggerState]), name="challenges_trigger_state"
            ),
            models.CheckConstraint(
                condition=(
                    Q(state=TriggerState.SKIPPED, skip_reason__in=[r.value for r in SkipReason])
                    | ~Q(state=TriggerState.SKIPPED) & Q(skip_reason="")
                ),
                name="challenges_trigger_skip_reason",
            ),
        ]
        indexes = [
            models.Index(
                fields=["next_try_at"], condition=Q(state="PENDING"), name="challenges_trigger_due_idx"
            )
        ]
        ordering = ["pk"]

    def __str__(self) -> str:
        return f"trigger {self.participant_id} day {self.festival_day} #{self.seq}"


class ChallengeAssignment(models.Model):
    """One challenge given to one participant (SRS §16.2). The columns under "4.9c" are declared here as the
    contract between the two slices; 4.9b never writes them."""

    ref = models.CharField(max_length=11, unique=True)  # CA-XXXXXXXX
    participant = models.ForeignKey(ACCOUNT, on_delete=models.PROTECT, related_name="+")
    definition = models.ForeignKey(ChallengeDefinition, on_delete=models.PROTECT, related_name="+")
    pool_version = models.ForeignKey(ChallengePoolVersion, on_delete=models.PROTECT, related_name="+")
    definition_version = models.PositiveIntegerField()
    trigger = models.OneToOneField(ChallengeTrigger, on_delete=models.PROTECT, related_name="assignment")
    festival_day = models.PositiveSmallIntegerField()
    state = models.CharField(max_length=20, choices=AssignmentState, default=AssignmentState.ASSIGNED)
    terms_snapshot = models.JSONField()  # FR-DATA-11: what governs this assignment
    candidate_ids = ArrayField(models.BigIntegerField())  # FR-CHL-13: what the draw chose from
    assigned_at = models.DateTimeField()
    acceptance_deadline = models.DateTimeField()  # absolute and immutable (ED-14)
    completion_deadline = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True)
    closed_at = models.DateTimeField(null=True)  # when it became REJECTED, EXPIRED or FAILED
    rejected_after_accept = models.BooleanField(default=False, db_default=False)
    failure_reason = models.CharField(max_length=40, blank=True, default="", db_default="")
    acceptance_fee_entry = models.ForeignKey(
        "ledger.LedgerEntry", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    assigned_email = models.ForeignKey(
        "notifications.EmailLog", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    reminder_email = models.ForeignKey(
        "notifications.EmailLog", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    reminded_at = models.DateTimeField(null=True)
    sweep_deferred_at = models.DateTimeField(null=True)
    # --- 4.9c: conditions, evidence, verification and reward ---
    registration = models.ForeignKey(
        "registrations.Registration", null=True, on_delete=models.PROTECT, related_name="+"
    )
    payment = models.ForeignKey("payments.Payment", null=True, on_delete=models.PROTECT, related_name="+")
    payment_confirmed_at = models.DateTimeField(null=True)  # our server's verified receipt time (CL-13)
    evidence_submitted_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    verified_by = models.ForeignKey(
        ACCOUNT, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )  # NULL with completed_at set means SYSTEM
    reward_entry = models.ForeignKey(
        "ledger.LedgerEntry", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    reward_blocked_reason = models.CharField(max_length=40, blank=True, default="", db_default="")
    # The instant the registration condition was judged on (CL-17), the one submission of evidence (CL-22)
    # and the reviewer's reason. `completed_at` is the SRS `verified_at`. Each is written once (0007).
    registration_confirmed_at = models.DateTimeField(null=True)
    evidence_ref = models.CharField(max_length=11, null=True)  # noqa: DJ001  (CE-; unique)
    verification_reason = models.CharField(max_length=500, blank=True, default="", db_default="")

    class Meta:
        constraints = [
            # FR-CHL-12, 17: never assigned to the same participant twice.
            models.UniqueConstraint(fields=["participant", "definition"], name="challenges_assignment_once"),
            models.UniqueConstraint(fields=["reward_entry"], name="challenges_assignment_reward_key"),
            models.UniqueConstraint(fields=["acceptance_fee_entry"], name="challenges_assignment_fee_key"),
            models.CheckConstraint(
                condition=Q(state__in=[s.value for s in AssignmentState]), name="challenges_assignment_state"
            ),
            models.CheckConstraint(
                condition=Q(acceptance_deadline__gt=F("assigned_at"))
                & Q(completion_deadline__gte=F("acceptance_deadline")),
                name="challenges_assignment_deadlines",
            ),
            # FR-CHL-8, ED-13: an acceptance is recorded exactly in the states that follow one.
            models.CheckConstraint(
                condition=Q(state__in=["ASSIGNED", "EXPIRED"], accepted_at__isnull=True)
                | Q(state="REJECTED", accepted_at__isnull=True, rejected_after_accept=False)
                | Q(state="REJECTED", accepted_at__isnull=False, rejected_after_accept=True)
                | Q(
                    state__in=[
                        "PAYMENT_PENDING",
                        "COMPLETION_PENDING",
                        "UNDER_REVIEW",
                        "COMPLETED",
                        "REWARDED",
                        "FAILED",
                    ],
                    accepted_at__isnull=False,
                ),
                name="challenges_assignment_accepted",
            ),
            models.CheckConstraint(
                condition=Q(rejected_after_accept=False) | Q(state="REJECTED"),
                name="challenges_assignment_withdrawn",
            ),
            # FR-CHL-8: a fee entry belongs to an acceptance, and an accepted fee challenge has one.
            models.CheckConstraint(
                condition=Q(acceptance_fee_entry__isnull=True) | Q(accepted_at__isnull=False),
                name="challenges_assignment_fee_accepted",
            ),
            models.CheckConstraint(
                condition=Q(accepted_at__isnull=True)
                | Q(terms_snapshot__is_free=True)
                | Q(acceptance_fee_entry__isnull=False),
                name="challenges_assignment_fee_recorded",
            ),
            # FR-CHL-26: REWARDED exactly when a reward entry is recorded.
            models.CheckConstraint(
                condition=Q(state=AssignmentState.REWARDED, reward_entry__isnull=False)
                | ~Q(state=AssignmentState.REWARDED) & Q(reward_entry__isnull=True),
                name="challenges_assignment_rewarded_entry",
            ),
            models.UniqueConstraint(fields=["evidence_ref"], name="challenges_assignment_evidence_ref"),
            models.CheckConstraint(
                condition=Q(evidence_ref__isnull=True) | Q(evidence_submitted_at__isnull=False),
                name="challenges_assignment_evidence_time",
            ),
        ]
        indexes = [
            models.Index(
                fields=["acceptance_deadline"],
                condition=Q(state="ASSIGNED"),
                name="challenges_assign_expire_idx",
            ),
            models.Index(
                fields=["completion_deadline"],
                condition=Q(state__in=["PAYMENT_PENDING", "COMPLETION_PENDING"]),
                name="challenges_assign_fail_idx",
            ),
        ]
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.ref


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


# --- 4.9c: submitted evidence -------------------------------------------------------------------------------


class ChallengeEvidence(models.Model):
    """One file of an assignment's single submission. Append-only; the bytes are a `files.StoredFile`."""

    assignment = models.ForeignKey(
        ChallengeAssignment, on_delete=models.PROTECT, related_name="evidence", db_index=False
    )
    stored_file = models.ForeignKey(
        "files.StoredFile", on_delete=models.PROTECT, related_name="+", db_index=False
    )
    position = models.PositiveSmallIntegerField()
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["assignment", "position"], name="challenges_evidence_position"),
            models.UniqueConstraint(fields=["stored_file"], name="challenges_evidence_file"),
            models.CheckConstraint(
                condition=Q(position__gte=1) & Q(position__lte=3), name="challenges_evidence_count"
            ),
        ]
        ordering = ["assignment_id", "position"]

    def __str__(self) -> str:
        return f"{self.assignment_id}/{self.position}"
