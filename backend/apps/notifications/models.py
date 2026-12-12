"""The email log (FR-CNT-14; TB-12), which doubles as the email outbox (TB-65 narrowed).

Every email is recorded with recipient, template, trigger, timestamps and delivery outcome. There is no body
column: an email's content never persists, and credentials (OTPs, setup tokens) are minted at send time by the
worker (TB-47), so they never appear here (FR-DATA-25, FR-DATA-29).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Length, Now
from django.db.models.lookups import LessThanOrEqual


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
    # 4.7a ET-14: the template version in effect at the last rendering attempt (a reset version included).
    # NULL: the built-in text with no valid Admin version in effect, or never rendered (attempts = 0). The
    # composite foreign key (template, template_version) -> EmailTemplateVersion is migration SQL (RunSQL, as
    # events.0002 does for config_version): Django has no field for a composite key.
    template_version = models.IntegerField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=["state", "next_attempt_at"], name="notif_email_due_idx")]
        constraints = [
            # 4.7b1 AN-10: one announcement email per recipient per dispatch is a database fact.
            models.UniqueConstraint(
                fields=["correlation_id", "account"],
                condition=Q(template="announcement"),
                name="notif_email_announcement_once",
            ),
            models.CheckConstraint(condition=Q(state__in=EmailState.values), name="notif_email_state_valid"),
            models.CheckConstraint(condition=Q(attempts__gte=0), name="notif_email_attempts_non_negative"),
            models.CheckConstraint(
                condition=Q(template_version__isnull=True) | Q(template_version__gte=1),
                name="notif_email_template_version_positive",
            ),
            models.CheckConstraint(
                condition=Q(template_version__isnull=True) | Q(attempts__gte=1),
                name="notif_email_version_needs_attempt",
            ),
        ]

    def __str__(self) -> str:
        return f"EmailLog {self.pk}"


class EmailTemplateVersion(models.Model):
    """One saved version of an email template's text (4.7a ET-2, ET-9; FR-CNT-15, FR-DATA-18 pattern).

    Append-only by privilege (SD-14): the runtime role has SELECT and INSERT only, so every version and its
    author are kept. The current version of a template is the highest `version`; 0 (no row) means the built-in
    text. A row holds the template text with its placeholders, never a rendered email. `UNIQUE (template_key,
    version)` is the arbiter of two saves at the same version (ET-10) and the target of the email log's
    composite foreign key (ET-14)."""

    template_key = models.CharField(max_length=64)
    version = models.IntegerField()
    uses_default = models.BooleanField()  # true: a reset to the built-in text (subject and body NULL)
    # NULL (not "") on a reset: the CHECK `notif_tplv_text_shape` ties NULL to `uses_default` exactly.
    subject = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001
    body = models.TextField(null=True, blank=True)  # noqa: DJ001
    reason = models.TextField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["template_key", "version"], name="notif_tplv_key_version_key"),
            models.CheckConstraint(condition=Q(version__gte=1), name="notif_tplv_version_positive"),
            models.CheckConstraint(
                condition=Q(template_key__regex=r"^[a-z][a-z0-9_]*$"), name="notif_tplv_key_format"
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="notif_tplv_reason_not_blank"),
            models.CheckConstraint(
                # `Length` is not a registered TextField transform, so the lookup is built as an expression.
                condition=Q(body__isnull=True) | Q(LessThanOrEqual(Length("body"), 10000)),
                name="notif_tplv_body_cap",
            ),
            # Every comparison is guarded by IS NOT NULL: a NULL never lets a row slip through a CHECK.
            models.CheckConstraint(
                condition=Q(uses_default=True, subject__isnull=True, body__isnull=True)
                | (
                    Q(uses_default=False, subject__isnull=False, body__isnull=False)
                    & ~Q(subject="")
                    & ~Q(body="")
                ),
                name="notif_tplv_text_shape",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.template_key} v{self.version}"


class NotificationPreference(models.Model):
    """A participant's email preferences (4.7b1 AN-15; FR-CNT-16; TB-13, TB-40). One row per account; no row
    means "receive" (B-3). Only the announcement path reads it: a signup or reset code, a password-changed
    notice and every other transactional email ignore it (an AST guard enforces the three reading modules)."""

    account = models.OneToOneField(
        settings.AUTH_USER_MODEL, primary_key=True, on_delete=models.PROTECT, related_name="+"
    )
    announcement_email = models.BooleanField()
    updated_at = models.DateTimeField(db_default=Now())

    def __str__(self) -> str:
        return f"preferences of account {self.account_id}"
