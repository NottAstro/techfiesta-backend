"""The attendance record (plan 4.6e CI-2, section 3; SRS section 16.1, TB-08; FR-REG-26, 28).

One row per registration, written only by `service.py` in the same transaction that moves the registration
`CONFIRMED -> CHECKED_IN`. Append-only by privilege (`register_append_only`). Every CHECK, the composite
foreign key to the registration and the deferred trigger that a `CHECKED_IN` registration has its record are
SQL in `0001_initial`; the schema tests prove each. No unique column uses `unique=True`: every key is named.
"""

from __future__ import annotations

from django.db import models
from django.db.models.functions import Now

from apps.accounts.models import Account
from apps.events.models import RegisterableEvent
from apps.registrations.models import Registration


class AttendanceRecord(models.Model):
    ref = models.CharField(max_length=11)  # CI-XXXXXXXX
    registration = models.ForeignKey(Registration, on_delete=models.PROTECT, related_name="+", db_index=False)
    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+", db_index=False)
    participant = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    staff = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+", db_index=False)
    method = models.CharField(max_length=6)  # QR, KEY or MANUAL (a CHECK)
    key_reason = models.CharField(max_length=20, null=True)  # noqa: DJ001  (NULL unless method = KEY, a CHECK)
    reason = models.CharField(max_length=500, null=True)  # noqa: DJ001  (NULL unless method = MANUAL, a CHECK)
    attended_at = models.DateTimeField()
    recorded_at = models.DateTimeField(db_default=Now())  # statement_timestamp() in the table (0001)
    staff_session_id = models.CharField(max_length=64, null=True)  # noqa: DJ001  (a key hash; no FK, CI-2)
    device_label = models.CharField(max_length=40, null=True)  # noqa: DJ001
    correlation_id = models.UUIDField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="attendance_record_ref_key"),
            models.UniqueConstraint(fields=["registration"], name="attendance_record_registration_key"),
        ]
        indexes = [models.Index(fields=["event", "method"], name="attendance_record_event_idx")]

    def __str__(self) -> str:
        return self.ref
