"""Platform configuration: SRS §4.5 (FR-CFG-12–15), §16.2 "Configuration" (FR-DATA-18).

* `Campus` (TB-01): the Admin-maintained campus list (FR-TEAM-3, FR-CFG-12). Ships empty; content comes only
  from the owner's authoritative list (OD-14, SD-13).
* `PlatformSettings` (TB-02, Phase 2 subset): a versioned singleton holding the TB-54 security values that the
  SRS makes Admin-configurable. Later phases add their own fields.
* `PlatformSettingsHistory`: one append-only row per settings version (FR-CFG-15, FR-DATA-18). Protected by
  privilege removal only (SD-14).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower, Now

# The editable TB-54 values (decision 1.12), as stored on PlatformSettings. Code constants are not columns.
SETTING_FIELDS: tuple[str, ...] = (
    "otp_validity_minutes",
    "otp_max_failed_verifications",
    "otp_cooldown_minutes",
    "otp_requests_per_window",
    "otp_request_window_minutes",
    "setup_link_validity_hours",
    "temporary_password_validity_hours",
    "reset_token_validity_minutes",
    "session_inactivity_staff_minutes",
    "session_inactivity_participant_minutes",
    "login_failures_per_account",
    "login_failures_per_ip",
    "login_failure_window_minutes",
    "reset_requests_per_account",
    "reset_requests_per_ip",
    "reset_request_window_minutes",
    "signups_per_ip",
    "signup_window_minutes",
    "id_document_max_bytes",
)


class Campus(models.Model):
    name = models.CharField(max_length=100)
    display_order = models.IntegerField(default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "campuses"
        constraints = [
            models.UniqueConstraint(Lower("name"), name="festival_campus_name_ci_unique"),
            models.CheckConstraint(condition=~Q(name=""), name="festival_campus_name_not_empty"),
        ]

    def __str__(self) -> str:
        return self.name


class PlatformSettings(models.Model):
    """The single settings row (id = 1). Every change bumps `version` and writes a history row (Task 4)."""

    id = models.BigIntegerField(primary_key=True, default=1)
    version = models.IntegerField(default=1)

    otp_validity_minutes = models.IntegerField(db_default=10)  # SRS §4.5
    otp_max_failed_verifications = models.IntegerField(db_default=5)
    otp_cooldown_minutes = models.IntegerField(db_default=15)
    otp_requests_per_window = models.IntegerField(db_default=3)
    otp_request_window_minutes = models.IntegerField(db_default=15)
    setup_link_validity_hours = models.IntegerField(db_default=24)  # FR-RBAC-14b recommendation
    temporary_password_validity_hours = models.IntegerField(db_default=24)
    reset_token_validity_minutes = models.IntegerField(db_default=10)
    session_inactivity_staff_minutes = models.IntegerField(db_default=30)
    session_inactivity_participant_minutes = models.IntegerField(db_default=1440)
    login_failures_per_account = models.IntegerField(db_default=5)
    login_failures_per_ip = models.IntegerField(db_default=100)
    login_failure_window_minutes = models.IntegerField(db_default=15)
    reset_requests_per_account = models.IntegerField(db_default=3)
    reset_requests_per_ip = models.IntegerField(db_default=30)
    reset_request_window_minutes = models.IntegerField(db_default=15)
    signups_per_ip = models.IntegerField(db_default=50)
    signup_window_minutes = models.IntegerField(db_default=60)
    id_document_max_bytes = models.IntegerField(db_default=5_242_880)

    updated_at = models.DateTimeField(db_default=Now())
    updated_by = models.ForeignKey(  # NULL = SYSTEM
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        verbose_name_plural = "platform settings"
        constraints = [
            models.CheckConstraint(condition=Q(id=1), name="festival_ps_singleton"),
            models.CheckConstraint(condition=Q(version__gte=1), name="festival_ps_version_positive"),
            models.CheckConstraint(
                condition=Q(**{f"{field}__gt": 0 for field in SETTING_FIELDS}),
                name="festival_ps_values_positive",
            ),
            # NFR-SEC-3: staff sessions time out sooner than participant sessions.
            models.CheckConstraint(
                condition=Q(session_inactivity_staff_minutes__lt=F("session_inactivity_participant_minutes")),
                name="festival_ps_staff_timeout_shorter",
            ),
        ]

    def __str__(self) -> str:
        return f"PlatformSettings v{self.version}"


class PlatformSettingsHistory(models.Model):
    version = models.IntegerField(unique=True)
    changed_at = models.DateTimeField(db_default=Now(), db_index=True)
    changed_by = models.ForeignKey(  # NULL = SYSTEM
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reason = models.TextField()
    before = models.JSONField(null=True, blank=True)
    after = models.JSONField()

    class Meta:
        verbose_name_plural = "platform settings history"
        constraints = [
            models.CheckConstraint(condition=Q(version__gte=1), name="festival_psh_version_positive"),
            models.CheckConstraint(condition=~Q(reason=""), name="festival_psh_reason_not_empty"),
        ]

    def __str__(self) -> str:
        return f"PlatformSettingsHistory v{self.version}"
