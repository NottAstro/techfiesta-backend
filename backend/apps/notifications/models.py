"""The email log (FR-CNT-14; TB-12), which doubles as the email outbox (TB-65 narrowed).

Every email is recorded with recipient, template, trigger, timestamps and delivery outcome. There is no body
column: an email's content never persists, and credentials (OTPs, setup tokens) are minted at send time by the
worker (TB-47), so they never appear here (FR-DATA-25, FR-DATA-29).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now


class EmailState(models.TextChoices):
    PENDING = "PENDING", "Pending"
    SENT = "SENT", "Sent"
    FAILED = "FAILED", "Failed"


class EmailLog(models.Model):
    recipient = models.CharField(max_length=254)
    template = models.CharField(max_length=64)
    trigger = models.CharField(max_length=64)
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    purpose = models.CharField(max_length=24, blank=True, default="")
    state = models.CharField(max_length=12, choices=EmailState.choices, default=EmailState.PENDING)
    attempts = models.IntegerField(default=0)
    next_attempt_at = models.DateTimeField(db_default=Now())
    last_error = models.TextField(blank=True, default="")
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "next_attempt_at"], name="notif_email_due_idx")]
        constraints = [
            models.CheckConstraint(condition=Q(state__in=EmailState.values), name="notif_email_state_valid"),
            models.CheckConstraint(condition=Q(attempts__gte=0), name="notif_email_attempts_non_negative"),
        ]

    def __str__(self) -> str:
        return f"EmailLog {self.pk}"
