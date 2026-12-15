"""Event results, finalisation and awards (plan 4.6f RF-2, section 3; SRS section 16.1 `EventResult`, TB-09;
FR-REG-38 to FR-REG-43).

* `EventResult`: one row per submitted revision, immutable except `superseded_at` (NULL -> a time, once).
* `ResultPlacement`: append-only by privilege. A SOLO placement names a registration; a TEAM placement
  (`results.0002_team_placements`, CP-5, built after 4.6c1) names a team. Until then `team` does not exist.
* `EventFinalisation`: one per finalisation, immutable except the four reversal columns (set together, once).
* `FinalisationAward`: one per recipient per finalisation, immutable except `reversal_entry` (NULL -> value).

Every CHECK, the composite foreign keys and the guard triggers are SQL in `0001_initial`; the schema tests
prove each. No unique column uses `unique=True`: every key is named.
"""

from __future__ import annotations

from django.db import models
from django.db.models import Q
from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.events.models import RegisterableEvent
from apps.ledger.models import LedgerEntry
from apps.registrations.models import Registration


class EventResult(models.Model):
    ref = models.CharField(max_length=11)  # ER-XXXXXXXX
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    revision = models.IntegerField()  # from 1, per event
    participation_mode = models.CharField(max_length=4)  # SOLO or TEAM: the event's, as it was
    notes = models.TextField(blank=True, default="")  # staff text, at most 1,000 characters (a CHECK)
    submitted_by = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    submitted_at = models.DateTimeField(db_default=Now())
    reason = models.CharField(max_length=500)  # required on every revision (SD-106 (6))
    superseded_at = models.DateTimeField(null=True)  # NULL = the current revision
    correlation_id = models.UUIDField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="results_result_ref_key"),
            models.UniqueConstraint(fields=["event", "revision"], name="results_result_revision_key"),
            models.UniqueConstraint(fields=["id", "event"], name="results_result_owner_key"),
            models.UniqueConstraint(
                fields=["event"], condition=Q(superseded_at__isnull=True), name="results_result_current_key"
            ),
        ]

    def __str__(self) -> str:
        return self.ref


class ResultPlacement(models.Model):  # noqa: DJ008
    result = models.ForeignKey(EventResult, on_delete=models.PROTECT, related_name="+", db_index=False)
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    position = models.SmallIntegerField()  # 1..50
    registration = models.ForeignKey(
        Registration, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    team = models.ForeignKey(
        "registrations.Team", null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    participant = models.ForeignKey(
        Account, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )  # the registration's participant (composite foreign key); NULL only for a team placement (CP-5)
    checked_in_at_submission = (
        models.BooleanField()
    )  # C-2: a snapshot for the warning, not an eligibility rule

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["result", "position"], name="results_placement_position_key"),
            models.UniqueConstraint(fields=["result", "registration"], name="results_placement_entrant_key"),
            models.UniqueConstraint(fields=["result", "team"], name="results_placement_team_key"),
        ]


class EventFinalisation(models.Model):
    ref = models.CharField(max_length=11)  # FN-XXXXXXXX
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    result = models.ForeignKey(EventResult, on_delete=models.PROTECT, related_name="+", db_index=False)
    finalised_by = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    finalised_at = models.DateTimeField(db_default=Now())
    reward = models.IntegerField()  # R: the event's winner coin reward at that instant (FR-DATA-18)
    event_config_version = models.IntegerField()
    rewarded_positions = models.CharField(max_length=40)  # e.g. "1" (C-1)
    reason = models.CharField(max_length=500)  # the finalisation reason (SD-106 (6): every move states one)
    correlation_id = models.UUIDField()
    reversed_at = models.DateTimeField(null=True)
    reversed_by = models.ForeignKey(
        Account, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    reversal_reason = models.CharField(max_length=500, null=True)  # noqa: DJ001  (NULL = not reversed)
    reversal_correlation_id = models.UUIDField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="results_finalisation_ref_key"),
            models.UniqueConstraint(fields=["id", "event"], name="results_finalisation_owner_key"),
            models.UniqueConstraint(
                fields=["event"], condition=Q(reversed_at__isnull=True), name="results_finalisation_live_key"
            ),
        ]
        indexes = [models.Index(fields=["event", "id"], name="results_finalisation_event_idx")]

    def __str__(self) -> str:
        return self.ref


class FinalisationAward(models.Model):  # noqa: DJ008
    finalisation = models.ForeignKey(
        EventFinalisation, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    position = models.SmallIntegerField()
    registration = models.ForeignKey(Registration, on_delete=models.PROTECT, related_name="+", db_index=False)
    participant = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    team_size = models.SmallIntegerField()  # 1 for SOLO
    share = models.IntegerField()  # coins; 0 posts nothing
    entry = models.ForeignKey(
        LedgerEntry, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    reversal_entry = models.ForeignKey(
        LedgerEntry, null=True, on_delete=models.PROTECT, related_name="+", db_index=False
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["finalisation", "participant"], name="results_award_participant_key"
            ),
            models.UniqueConstraint(
                fields=["finalisation", "registration"], name="results_award_registration_key"
            ),
            models.UniqueConstraint(
                fields=["entry"], condition=Q(entry__isnull=False), name="results_award_entry_key"
            ),
            models.UniqueConstraint(
                fields=["reversal_entry"],
                condition=Q(reversal_entry__isnull=False),
                name="results_award_reversal_key",
            ),
        ]
