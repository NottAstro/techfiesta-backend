"""The coin ledger: SRS section 3.3, section 16.2 "Ledger entry" and "Hold"; plan sections 3 and 4.

* `LedgerEntry` (FR-LDG-3): append-only for every role (privileges and triggers, LG-3). Besides the FR-LDG-3
  fields it carries what makes the ledger check itself (LG-2, LG-4): a per-participant `seq`, the effect of
  the
  entry on the balance and on the held amount, the balances after it, and its predecessor's values. CHECKs
  (migration `0001`) and composite foreign keys (`0002`) prove that every entry continues its predecessor.
* `Hold` (LG-6; FR-LDG-19, 20): changes once, from ACTIVE to SETTLED or RELEASED, under a guard trigger.
* `Balance` (LG-5, TB-16): the per-participant cache and the FR-LDG-9 lock target. A composite foreign key
ties
  it to its head entry, so it always equals a real ledger state.

All CHECK constraints that need more than a column comparison, the triggers and the composite foreign keys are
written in the migrations as SQL (the effects CHECK is generated from `types.py`, LG-11). Only the engine
creates entries and holds (`engine.py`); only the engine and `locks.py` write `ledger_balance`.
"""

from __future__ import annotations

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Now

from apps.accounts.models import Account

from .types import LINK_OPTIONAL_TYPES, RELEASE_TYPE, REVERSAL_TYPES, SETTLE_TYPE, linked_types

_RESOLUTION_TYPES = sorted(t.value for t in (*SETTLE_TYPE.values(), *RELEASE_TYPE.values()))
_LINKED_TYPES = sorted(t.value for t in linked_types())
_OPTIONAL_TYPES = sorted(t.value for t in LINK_OPTIONAL_TYPES)
# `ledger_entry_linked_shape` (ledger.0005, 4.10 review L-5: declared in Meta; ledger.0006, 4.11b: an EXPIRY
# may link the release or bonus it follows, ED-12, and then only with the source type `after`). The database
# text is written in the migration as SQL and compared with `types.linked_shape_check_sql()` by a test.
LINKED_SHAPE = (
    (Q(type__in=_OPTIONAL_TYPES, linked_entry__isnull=True) & ~Q(source_type="after"))
    | Q(type__in=_OPTIONAL_TYPES, linked_entry__isnull=False, source_type="after")
    | (
        ~Q(type__in=_OPTIONAL_TYPES)
        & (
            Q(type__in=_LINKED_TYPES, linked_entry__isnull=False)
            | (~Q(type__in=_LINKED_TYPES) & Q(linked_entry__isnull=True))
        )
    )
) & (Q(linked_entry__isnull=True) | ~Q(linked_entry=F("id")))


class LedgerEntry(models.Model):
    ref = models.CharField(max_length=11)  # TX-XXXXXXXX (LG-8): the public transaction id
    participant = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    seq = models.IntegerField()  # from 1, per participant (FR-DATA-7)
    prev_seq = models.IntegerField(null=True)
    type = models.CharField(max_length=24)
    # CREDIT or DEBIT; REVERSAL and ADJUSTMENT only (NULL means "not applicable", as in the CHECKs)
    direction = models.CharField(max_length=6, null=True)  # noqa: DJ001
    amount = models.BigIntegerField()  # positive (FR-LDG-4)
    shortfall = models.BigIntegerField()  # a clamped reversal's unrecovered part (LG-14)
    balance_effect = models.BigIntegerField()
    held_effect = models.BigIntegerField()
    abs_effect = (
        models.BigIntegerField()
    )  # abs(balance_effect): the target of a reversal's composite FK (M-5)
    balance_after = models.BigIntegerField()
    held_after = models.BigIntegerField()
    prev_balance_after = models.BigIntegerField(null=True)
    prev_held_after = models.BigIntegerField(null=True)
    idempotency_key = models.CharField(max_length=200)
    correlation_id = models.UUIDField()
    source_type = models.CharField(max_length=32)
    source_id = models.CharField(max_length=64)
    actor_type = models.CharField(max_length=11)  # PARTICIPANT, STAFF or SYSTEM
    actor = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    linked_entry = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="+")
    reverses_id = models.BigIntegerField(null=True)  # = linked_entry_id for REVERSAL and TOPUP_REVERSAL (M-5)
    settings_version = models.ForeignKey(
        "festival.PlatformSettingsHistory",
        to_field="version",
        db_column="settings_version",
        on_delete=models.PROTECT,
        related_name="+",
    )
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="ledger_entry_ref_key"),
            models.UniqueConstraint(fields=["idempotency_key"], name="ledger_entry_idempotency_key"),
            models.UniqueConstraint(fields=["participant", "seq"], name="ledger_entry_seq_key"),
            models.UniqueConstraint(
                fields=["participant", "seq", "balance_after", "held_after"], name="ledger_entry_chain_key"
            ),
            models.UniqueConstraint(fields=["id", "participant"], name="ledger_entry_owner_key"),
            models.UniqueConstraint(
                fields=["id", "participant", "amount"], name="ledger_entry_owner_amount_key"
            ),
            models.UniqueConstraint(fields=["id", "abs_effect"], name="ledger_entry_abs_key"),
            models.UniqueConstraint(
                fields=["linked_entry"],
                condition=Q(type__in=_RESOLUTION_TYPES),
                name="ledger_entry_one_resolution",
            ),
            models.UniqueConstraint(
                fields=["linked_entry"],
                condition=Q(type__in=sorted(t.value for t in REVERSAL_TYPES)),
                name="ledger_entry_one_reversal",
            ),
            # ledger.0005 (4.10 PR-14): one bonus per hold entry, and the linked shape with the bonus type.
            models.UniqueConstraint(
                fields=["linked_entry"],
                condition=Q(type="PREDICTION_BONUS"),
                name="ledger_entry_one_bonus",
            ),
            # ledger.0006 (4.11b ED-12): at most one linked EXPIRY per release or bonus entry.
            models.UniqueConstraint(
                fields=["linked_entry"],
                condition=Q(type="EXPIRY"),
                name="ledger_entry_one_linked_expiry",
            ),
            models.CheckConstraint(condition=LINKED_SHAPE, name="ledger_entry_linked_shape"),
        ]
        indexes = [
            models.Index(fields=["correlation_id"], name="ledger_entry_correlation_idx"),
            models.Index(fields=["type", "created_at"], name="ledger_entry_type_created_idx"),
            models.Index(fields=["source_type", "source_id"], name="ledger_entry_source_idx"),
            # ledger.0006 (4.14b1, FR-ANL-19): the shortfall report lists the clamped reversals without a
            # scan of the whole ledger.
            models.Index(
                fields=["created_at", "id"], condition=Q(shortfall__gt=0), name="ledger_entry_shortfall_idx"
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class Hold(models.Model):
    ref = models.CharField(max_length=11)  # HD-XXXXXXXX
    participant = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10)  # PREDICTION or REDEMPTION
    amount = models.BigIntegerField()
    state = models.CharField(max_length=8)  # ACTIVE, SETTLED or RELEASED
    hold_entry = models.ForeignKey(LedgerEntry, on_delete=models.PROTECT, related_name="+")
    resolution_entry = models.ForeignKey(LedgerEntry, null=True, on_delete=models.PROTECT, related_name="+")
    source_type = models.CharField(max_length=32)
    source_id = models.CharField(max_length=64)
    expires_at = models.DateTimeField(null=True)  # REDEMPTION only (FR-LDG-19)
    created_at = models.DateTimeField(db_default=Now())
    resolved_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="ledger_hold_ref_key"),
            models.UniqueConstraint(fields=["hold_entry"], name="ledger_hold_entry_key"),
            models.UniqueConstraint(fields=["resolution_entry"], name="ledger_hold_resolution_key"),
            models.UniqueConstraint(fields=["source_type", "source_id"], name="ledger_hold_source_key"),
        ]
        indexes = [
            models.Index(fields=["participant"], condition=Q(state="ACTIVE"), name="ledger_hold_active_idx"),
            models.Index(
                fields=["expires_at", "id"],
                condition=Q(state="ACTIVE", kind="REDEMPTION"),
                name="ledger_hold_due_idx",
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class _RequestBase(models.Model):
    """The columns a manual adjustment and a reversal request share (4.4b plan section 3; AJ-2, AJ-3).

    Not append-only: a request changes once, from PENDING_APPROVAL to a terminal state, under the trigger
    `ledger_request_guard` for every role (migration `0003`). Like `ledger_hold`, the runtime role keeps DML.
    Every CHECK is SQL in `0003` and every composite foreign key is SQL in `0004` (TD-41 (a)); the models
    declare the columns, the named unique constraints and the indexes."""

    ref = models.CharField(max_length=11)  # AJ-XXXXXXXX or RV-XXXXXXXX: the public reference
    participant = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    amount = models.BigIntegerField()
    reason = models.TextField()  # the staff reason; the participant sees it on the entry (SD-116)
    state = models.CharField(max_length=16)
    approval_required = models.BooleanField()
    settings_version = models.ForeignKey(
        "festival.PlatformSettingsHistory",
        to_field="version",
        db_column="settings_version",
        on_delete=models.PROTECT,
        related_name="+",
    )
    requested_role = models.CharField(max_length=16)  # ADMIN, COIN_MANAGER, or SYSTEM (H-c)
    request_key = models.CharField(max_length=64)  # the Idempotency-Key (AJ-12)
    request_hash = models.CharField(max_length=64)  # SHA-256 of the canonical validated body
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    decided_by = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True)
    decision_reason = models.TextField()  # '' until decided; never shown to a participant (SD-116)
    applied_entry = models.ForeignKey(LedgerEntry, null=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        abstract = True

    def __str__(self) -> str:
        return self.ref


class AdjustmentRequest(_RequestBase):
    """MANUAL_CREDIT, MANUAL_DEBIT or a linked ADJUSTMENT (FR-LDG-13, 16; AJ-2)."""

    kind = models.CharField(max_length=13)
    direction = models.CharField(max_length=6, null=True)  # noqa: DJ001  (ADJUSTMENT only; NULL = n/a)
    linked_entry = models.ForeignKey(LedgerEntry, null=True, on_delete=models.PROTECT, related_name="+")
    threshold_seen = models.BigIntegerField(null=True)  # NULL = the setting was unset (AJ-6)
    requested_by = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="ledger_adjreq_ref_key"),
            models.UniqueConstraint(fields=["requested_by", "request_key"], name="ledger_adjreq_request_key"),
            # M-1 (review round 1): partial, so setting the column is a non-key update (FOR NO KEY UPDATE).
            models.UniqueConstraint(
                fields=["applied_entry"],
                condition=Q(applied_entry__isnull=False),
                name="ledger_adjreq_applied_key",
            ),
        ]
        indexes = [
            models.Index(
                fields=["created_at", "id"],
                condition=Q(state="PENDING_APPROVAL"),
                name="ledger_adjreq_pending_idx",
            ),
            models.Index(fields=["requested_by", "created_at", "id"], name="ledger_adjreq_requester_idx"),
            models.Index(fields=["participant", "created_at"], name="ledger_adjreq_participant_idx"),
        ]


class ReversalRequest(_RequestBase):
    """A reversal of one entry (FR-LDG-14, 17; AJ-2). `amount` is the target's absolute effect, which the
    composite foreign key `ledger_revreq_magnitude_fk` proves."""

    target_entry = models.ForeignKey(LedgerEntry, on_delete=models.PROTECT, related_name="+")
    requested_by = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="+")
    gateway_reason = models.CharField(max_length=16, null=True)  # noqa: DJ001  (4.11a2: top-up reversals)
    evidence_ref = models.CharField(max_length=11, null=True)  # noqa: DJ001  (PY- ref; no FK to payments)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="ledger_revreq_ref_key"),
            models.UniqueConstraint(fields=["requested_by", "request_key"], name="ledger_revreq_request_key"),
            # 4.6d2 H-c: PostgreSQL treats NULLs as distinct in `ledger_revreq_request_key`.
            models.UniqueConstraint(
                fields=["request_key"],
                condition=Q(requested_by__isnull=True),
                name="ledger_revreq_system_request_key",
            ),
            models.UniqueConstraint(
                fields=["applied_entry"],
                condition=Q(applied_entry__isnull=False),
                name="ledger_revreq_applied_key",
            ),
            # AJ-11: at most one open or applied request per target entry.
            models.UniqueConstraint(
                fields=["target_entry"],
                condition=Q(state__in=["APPLIED", "PENDING_APPROVAL"]),
                name="ledger_revreq_one_open",
            ),
        ]
        indexes = [
            models.Index(
                fields=["created_at", "id"],
                condition=Q(state="PENDING_APPROVAL"),
                name="ledger_revreq_pending_idx",
            ),
            models.Index(fields=["requested_by", "created_at", "id"], name="ledger_revreq_requester_idx"),
            models.Index(fields=["participant", "created_at"], name="ledger_revreq_participant_idx"),
        ]


class Balance(models.Model):
    participant = models.OneToOneField(Account, primary_key=True, on_delete=models.PROTECT, related_name="+")
    balance = models.BigIntegerField()
    held = models.BigIntegerField()
    last_seq = models.IntegerField(null=True)
    updated_at = models.DateTimeField(db_default=Now())

    def __str__(self) -> str:
        return f"Balance of {self.participant_id}"


class ExpiryCohort(models.Model):
    """ED-C6: an Admin-defined cohort of participants by stored attributes (participant type, campus), never a
    list of people (FR-TOP-20 "campaign or coin group"). Immutable once created (4.11b plan A-4)."""

    ref = models.CharField(max_length=11)  # XC-XXXXXXXX
    name = models.CharField(max_length=100)
    participant_type = models.CharField(max_length=16, null=True)  # noqa: DJ001  (NULL = any type)
    campus = models.ForeignKey("festival.Campus", null=True, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="ledger_expcohort_ref_key"),
            models.UniqueConstraint(fields=["name"], name="ledger_expcohort_name_key"),
        ]

    def __str__(self) -> str:
        return self.ref


class ExpiryRun(models.Model):
    """One application of an expiry: the scheduled GLOBAL sweep at the Admin-set timestamp (FR-TOP-18) or a
    COHORT expiry an Admin applied (ED-C6). Processed in batches by a cursor over participant ids; every
    entry is keyed by the run, so a rerun writes nothing twice."""

    ref = models.CharField(max_length=11)  # XR-XXXXXXXX
    kind = models.CharField(max_length=6)  # GLOBAL or COHORT
    expiry_at = models.DateTimeField(null=True)  # GLOBAL: the settings timestamp this run applies
    cohort = models.ForeignKey(ExpiryCohort, null=True, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=10)  # RUNNING, DONE or SUPERSEDED
    last_participant_id = models.BigIntegerField(default=0)
    reason = models.TextField()
    requested_by = models.ForeignKey(Account, null=True, on_delete=models.PROTECT, related_name="+")
    request_key = models.CharField(max_length=64, null=True)  # noqa: DJ001
    request_hash = models.CharField(max_length=64, null=True)  # noqa: DJ001
    preview_count = models.IntegerField(null=True)  # the confirmed dry run (COHORT)
    preview_total = models.BigIntegerField(null=True)
    affected_count = models.IntegerField(null=True)  # set at completion, from the entries
    total_expired = models.BigIntegerField(null=True)
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    completed_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="ledger_exprun_ref_key"),
            # M-2: a SUPERSEDED run no longer holds its timestamp, so a reverted timestamp can run again.
            models.UniqueConstraint(
                fields=["expiry_at"],
                condition=Q(kind="GLOBAL") & ~Q(state="SUPERSEDED"),
                name="ledger_exprun_global_key",
            ),
            models.UniqueConstraint(
                fields=["requested_by", "request_key"],
                condition=Q(request_key__isnull=False),
                name="ledger_exprun_request_key",
            ),
            models.CheckConstraint(
                condition=(
                    Q(kind="GLOBAL", expiry_at__isnull=False, cohort__isnull=True)
                    | Q(kind="COHORT", expiry_at__isnull=True, cohort__isnull=False)
                )
                & Q(state__in=["DONE", "RUNNING", "SUPERSEDED"]),
                name="ledger_exprun_shape",
            ),
        ]
        indexes = [
            models.Index(fields=["id"], condition=Q(state="RUNNING"), name="ledger_exprun_running_idx")
        ]

    def __str__(self) -> str:
        return self.ref


class HoldExpiryMark(models.Model):
    """ED-12: the hold was ACTIVE when the run swept its participant, so a later release, stake return
    or bonus
    from it triggers one linked EXPIRY. Written in the sweep's transaction, under the participant lock."""

    hold = models.ForeignKey(Hold, on_delete=models.PROTECT, related_name="+")
    run = models.ForeignKey(ExpiryRun, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [models.UniqueConstraint(fields=["hold", "run"], name="ledger_holdmark_key")]
        indexes = [models.Index(fields=["hold"], name="ledger_holdmark_hold_idx")]

    def __str__(self) -> str:
        return f"Mark of hold {self.hold_id} by run {self.run_id}"
