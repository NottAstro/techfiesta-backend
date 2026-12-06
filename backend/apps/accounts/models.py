"""The Account model — SRS §16.2 "Account".

This model must exist in the very first migration (AUTH_USER_MODEL cannot change afterwards; SRS_ANALYSIS §7
item 1). Field-to-SRS mapping:

  id, unique_user_id, role, participant_type, state, full_name, email, sap_id, mobile,
  institution_name, city, programme, year_of_study, security_state, security_state_set_at,
  security_state_set_by, password_changed_at, approved_by, approved_at, approval_reason,
  created_at, updated_at
      -> §16.2 columns of the same names
  password (inherited)
      -> §16.2 password_hash + password_salt: Django stores algorithm, parameters, salt and hash in one
         encoded column (Phase 1 assumption A4)
  last_login (inherited from AbstractBaseUser)
      -> framework field, not in §16.2

Deferred to Phase 2 as additive migrations, each waiting on an open decision:
  campus (OD-14), gender (OD-15), id_document_ref (OD-03).
"""

from __future__ import annotations

from django.contrib.auth.base_user import AbstractBaseUser
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower

from .managers import AccountManager


class Role(models.TextChoices):
    """Exactly one role per account (FR-RBAC-1); the seven roles of SRS §2.1."""

    ADMIN = "ADMIN", "Admin"
    COIN_MANAGER = "COIN_MANAGER", "Coin Manager"
    SIDEQUEST_MANAGER = "SIDEQUEST_MANAGER", "SideQuest Manager"
    EVENT_COORDINATOR = "EVENT_COORDINATOR", "Event Coordinator"
    VOLUNTEER = "VOLUNTEER", "Volunteer"
    VENDOR = "VENDOR", "Vendor"
    PARTICIPANT = "PARTICIPANT", "Participant"


class ParticipantType(models.TextChoices):
    """§16.2 participant_type."""

    NMIMS = "NMIMS", "NMIMS"
    EXTERNAL = "EXTERNAL", "External"
    STAFF = "STAFF", "Staff"


class AccountState(models.TextChoices):
    """Account lifecycle states (SRS §6.1)."""

    PENDING_OTP = "PENDING_OTP", "Pending OTP"
    PENDING_APPROVAL = "PENDING_APPROVAL", "Pending approval"
    ACTIVE = "ACTIVE", "Active"
    REJECTED = "REJECTED", "Rejected"
    SUSPENDED = "SUSPENDED", "Suspended"


class SecurityState(models.TextChoices):
    """Account security states (FR-RBAC-14n). Enforcement is built in Phase 2."""

    NONE = "NONE", "None"
    PENDING_PASSWORD_SETUP = "PENDING_PASSWORD_SETUP", "Pending password setup"
    MUST_CHANGE_PASSWORD = "MUST_CHANGE_PASSWORD", "Must change password"
    FORCE_PASSWORD_RESET = "FORCE_PASSWORD_RESET", "Force password reset"


class YearOfStudy(models.TextChoices):
    """FR-TEAM-3: 1st–5th year or Postgraduate."""

    FIRST = "1", "1st year"
    SECOND = "2", "2nd year"
    THIRD = "3", "3rd year"
    FOURTH = "4", "4th year"
    FIFTH = "5", "5th year"
    POSTGRADUATE = "PG", "Postgraduate"


def _in_choices(field: str, choices: type[models.TextChoices]) -> Q:
    return Q(**{f"{field}__in": choices.values})


class Account(AbstractBaseUser):
    # Issued on activation (FR-TEAM-17), hence nullable until then (SRS_ANALYSIS G-19). Format and generator
    # are Phase 2 work (TB-53 is an unapproved proposal). Must be non-sequential (FR-TEAM-19).
    unique_user_id = models.CharField(max_length=32, unique=True, null=True, blank=True)  # noqa: DJ001
    role = models.CharField(max_length=32, choices=Role.choices)
    participant_type = models.CharField(max_length=16, choices=ParticipantType.choices)
    state = models.CharField(max_length=24, choices=AccountState.choices)

    full_name = models.CharField(max_length=200)
    # unique=True satisfies Django's USERNAME_FIELD check; the Lower(email) constraint in Meta adds the
    # case-insensitive uniqueness of FR-TEAM-7 (Phase 1 assumption A3).
    email = models.EmailField(max_length=254, unique=True)
    # NMIMS only; unique platform-wide (FR-TEAM-7); NULL for external participants and staff.
    sap_id = models.CharField(max_length=12, unique=True, null=True, blank=True)  # noqa: DJ001
    mobile = models.CharField(max_length=15, blank=True, default="")
    institution_name = models.CharField(max_length=200, blank=True, default="")  # external participants
    city = models.CharField(max_length=100, blank=True, default="")  # external participants
    programme = models.CharField(max_length=120, blank=True, default="")
    year_of_study = models.CharField(max_length=2, choices=YearOfStudy.choices, blank=True, default="")

    security_state = models.CharField(
        max_length=32, choices=SecurityState.choices, default=SecurityState.NONE
    )
    security_state_set_at = models.DateTimeField(null=True, blank=True)
    security_state_set_by = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    password_changed_at = models.DateTimeField(null=True, blank=True)

    # External approval record (FR-TEAM-11 to FR-TEAM-14).
    approved_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_reason = models.TextField(blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = AccountManager()

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_account_email_ci_unique"),
            models.CheckConstraint(
                condition=Q(sap_id__isnull=True) | Q(sap_id__regex=r"^[0-9]{8,12}$"),
                name="accounts_account_sap_id_format",
            ),
            models.CheckConstraint(condition=_in_choices("role", Role), name="accounts_account_role_valid"),
            models.CheckConstraint(
                condition=_in_choices("participant_type", ParticipantType),
                name="accounts_account_participant_type_valid",
            ),
            models.CheckConstraint(
                condition=_in_choices("state", AccountState), name="accounts_account_state_valid"
            ),
            models.CheckConstraint(
                condition=_in_choices("security_state", SecurityState),
                name="accounts_account_security_state_valid",
            ),
            models.CheckConstraint(
                condition=Q(year_of_study="") | _in_choices("year_of_study", YearOfStudy),
                name="accounts_account_year_of_study_valid",
            ),
        ]

    def __str__(self) -> str:
        # Deliberately free of personal data so it is safe in logs (NFR-PRIV-1).
        return f"Account {self.pk}"
