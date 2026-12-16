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

Added in Phase 2 Task 2 (accounts.0002): campus (FK to festival.Campus; TB-01), id_document_ref (OD-03 decides
production storage; the column only holds a system-generated name, FR-DATA-23), consent_at / consent_version
(TB-64), and the SD-17 integrity CHECKs. Still deferred: gender (OD-15, Phase 4.13).

Also in this module (Phase 2 Task 2): AccountSession (TB-10, SD-16), EmailOtp, CredentialSetupToken,
PasswordResetToken (§16.2; SD-19) and PendingProfileChange (TB-29, OD-28). Credentials are stored only as
64-character lowercase hex hashes (FR-DATA-25, FR-DATA-29); minting and verification are Task 6.
"""

from __future__ import annotations

from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.sessions.base_session import AbstractBaseSession
from django.db import models
from django.db.models import Q
from django.db.models.functions import Lower, Now

from .managers import AccountManager

# Unique User ID: "TF26-" + 8 Crockford base32 characters (TB-53; SD-17).
UNIQUE_USER_ID_PATTERN = r"^TF26-[0-9A-HJKMNP-TV-Z]{8}$"
# A credential hash: hex HMAC-SHA256 (FR-DATA-25, FR-DATA-29).
HASH_PATTERN = r"^[0-9a-f]{64}$"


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

    # Phase 2 Task 2 additions.
    campus = models.ForeignKey(  # NMIMS only (FR-TEAM-3); list content from OD-14
        "festival.Campus", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # OD-14 (owner, 2026-12-10): an NMIMS student whose campus is not on the list chooses "Other" and types
    # its name here (Team A's `campusOther`); `campus` is then empty. Empty for every other account. Also a
    # database default, so rows inserted outside the ORM (raw-SQL test probes, or the previous release during
    # a deploy) stay valid.
    campus_other = models.CharField(max_length=100, blank=True, default="", db_default="")
    id_document_ref = models.CharField(max_length=255, blank=True, default="")  # external only (FR-TEAM-9/10)
    consent_at = models.DateTimeField(null=True, blank=True)  # TB-64 (NFR-PRIV-2)
    consent_version = models.CharField(max_length=32, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # 4.15b (NFR-PRIV-3): set once by the personal-data purge; a trigger then freezes every cleared column.
    # `reconciliation_purge_begun()` (reconciliation.0001) reads this column by name.
    personal_data_purged_at = models.DateTimeField(null=True, blank=True, editable=False)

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
            # Phase 2 Task 2 (FR-TEAM-16, FR-TEAM-17; SD-17).
            models.CheckConstraint(
                condition=Q(sap_id__isnull=True) | Q(participant_type=ParticipantType.NMIMS),
                name="accounts_account_sap_only_nmims",
            ),
            models.CheckConstraint(
                condition=~Q(role=Role.PARTICIPANT)
                | ~Q(state__in=[AccountState.ACTIVE, AccountState.SUSPENDED])
                | Q(unique_user_id__isnull=False),
                name="accounts_account_active_participant_has_uid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(role=Role.PARTICIPANT)
                    & Q(participant_type__in=[ParticipantType.NMIMS, ParticipantType.EXTERNAL])
                )
                | (~Q(role=Role.PARTICIPANT) & Q(participant_type=ParticipantType.STAFF)),
                name="accounts_account_role_matches_type",
            ),
            models.CheckConstraint(
                condition=Q(campus__isnull=True) | Q(participant_type=ParticipantType.NMIMS),
                name="accounts_account_campus_only_nmims",
            ),
            # OD-14: a typed campus name only for an NMIMS student without a listed campus.
            models.CheckConstraint(
                condition=Q(campus_other="")
                | (Q(participant_type=ParticipantType.NMIMS) & Q(campus__isnull=True)),
                name="accounts_account_campus_other_only_unlisted_nmims",
            ),
            models.CheckConstraint(
                condition=Q(unique_user_id__isnull=True) | Q(unique_user_id__regex=UNIQUE_USER_ID_PATTERN),
                name="accounts_account_uid_format",
            ),
            # 4.15b PG-25: the database proves the shape of a purged account. An unusable ("!") password can
            # never match, and `.invalid` (RFC 2606) can never be delivered to.
            models.CheckConstraint(
                condition=Q(personal_data_purged_at__isnull=True)
                | Q(
                    full_name="",
                    sap_id__isnull=True,
                    mobile="",
                    institution_name="",
                    city="",
                    programme="",
                    year_of_study="",
                    campus__isnull=True,
                    campus_other="",
                    id_document_ref="",
                    approval_reason="",
                    password__startswith="!",  # noqa: S106
                    email__regex=r"^purged-[0-9]+@purged\.invalid$",
                ),
                name="accounts_account_purged_shape",
            ),
        ]
        indexes = [
            models.Index(
                fields=["id"],
                condition=Q(personal_data_purged_at__isnull=True, role=Role.PARTICIPANT),
                name="accounts_unpurged_part_idx",
            )
        ]

    def __str__(self) -> str:
        # Deliberately free of personal data so it is safe in logs (NFR-PRIV-1).
        return f"Account {self.pk}"


# --- Server-side sessions (NFR-SEC-2, NFR-SEC-2a, NFR-SEC-3; TB-10 trimmed; SD-16) ------------------------


class SessionKind(models.TextChoices):
    STAFF = "STAFF", "Staff"
    PARTICIPANT = "PARTICIPANT", "Participant"


class AccountSession(AbstractBaseSession):
    """A database session that always belongs to an account, so one DELETE ends all of its sessions."""

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="sessions")
    kind = models.CharField(max_length=16, choices=SessionKind.choices)
    created_at = models.DateTimeField(db_default=Now())
    last_activity_at = models.DateTimeField(db_default=Now())

    @classmethod
    def get_session_store_class(cls):
        from .session_store import SessionStore  # the engine (Phase 2 Task 3; SESSION_ENGINE)

        return SessionStore

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=SessionKind.values), name="accounts_session_kind_valid"
            ),
        ]


# --- Credentials (§16.2; FR-DATA-25–30) -------------------------------------------------------------------


class OtpPurpose(models.TextChoices):
    """FR-TEAM-15j: purposes are distinct and not interchangeable. SAP_CHANGE added by OD-28."""

    SIGNUP_VERIFICATION = "SIGNUP_VERIFICATION", "Signup verification"
    PASSWORD_RESET = "PASSWORD_RESET", "Password reset"
    EMAIL_CHANGE = "EMAIL_CHANGE", "Email change"
    SAP_CHANGE = "SAP_CHANGE", "SAP ID change"


class EmailOtp(models.Model):
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")
    purpose = models.CharField(max_length=24, choices=OtpPurpose.choices)
    code_hash = models.CharField(max_length=64)  # never the code itself (FR-DATA-25)
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.IntegerField(default=0)
    # SD-98: the durable copy of the failure run (survives the loss of the Redis counter). A failure continues
    # the run while it is less than one cooldown after `last_failed_at`; NULL means no failure in the run.
    last_failed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())
    source_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(last_failed_at__isnull=True) | Q(attempt_count__gte=1),
                name="accounts_emailotp_failed_at_has_count",
            ),
            models.CheckConstraint(
                condition=Q(purpose__in=OtpPurpose.values), name="accounts_emailotp_purpose_valid"
            ),
            models.CheckConstraint(
                condition=Q(code_hash__regex=HASH_PATTERN), name="accounts_emailotp_code_hash_hex"
            ),
            models.CheckConstraint(
                condition=Q(attempt_count__gte=0), name="accounts_emailotp_attempts_non_negative"
            ),
            # FR-DATA-26: at most one live OTP per (account, purpose).
            models.UniqueConstraint(
                fields=["account", "purpose"],
                condition=Q(consumed_at__isnull=True),
                name="accounts_emailotp_one_live_per_purpose",
            ),
        ]

    def __str__(self) -> str:
        return f"EmailOtp {self.pk}"


class CredentialKind(models.TextChoices):
    SETUP_LINK = "SETUP_LINK", "Setup link"
    TEMPORARY_PASSWORD = "TEMPORARY_PASSWORD", "Temporary password"


class CredentialSetupToken(models.Model):
    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")
    kind = models.CharField(max_length=24, choices=CredentialKind.choices)
    token_hash = models.CharField(max_length=64, unique=True)  # FR-DATA-29; FR-RBAC-14f (never repeats)
    issued_by = models.ForeignKey(  # NULL = SYSTEM (first-Admin bootstrap, TB-52)
        Account, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    superseded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=CredentialKind.values), name="accounts_cst_kind_valid"
            ),
            models.CheckConstraint(
                condition=Q(token_hash__regex=HASH_PATTERN), name="accounts_cst_token_hash_hex"
            ),
            models.CheckConstraint(
                condition=Q(consumed_at__isnull=True) | Q(superseded_at__isnull=True),
                name="accounts_cst_not_consumed_and_superseded",
            ),
            # FR-DATA-30: at most one live setup token per account.
            models.UniqueConstraint(
                fields=["account"],
                condition=Q(consumed_at__isnull=True, superseded_at__isnull=True),
                name="accounts_cst_one_live_per_account",
            ),
        ]

    def __str__(self) -> str:
        return f"CredentialSetupToken {self.pk}"


class PasswordResetToken(models.Model):
    """No relationship to EmailOtp (SD-19): completion consumes the account's single live reset OTP."""

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")
    token_hash = models.CharField(max_length=64, unique=True)  # FR-DATA-27
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(token_hash__regex=HASH_PATTERN), name="accounts_prt_token_hash_hex"
            ),
            models.UniqueConstraint(
                fields=["account"],
                condition=Q(consumed_at__isnull=True),
                name="accounts_prt_one_live_per_account",
            ),
        ]

    def __str__(self) -> str:
        return f"PasswordResetToken {self.pk}"


# --- Profile re-verification (FR-TEAM-50; TB-29; OD-28) ----------------------------------------------------


class ProfileField(models.TextChoices):
    EMAIL = "EMAIL", "Email"
    SAP = "SAP", "SAP ID"


class PendingProfileChange(models.Model):
    """An email or SAP ID change held until its OTP is verified (OD-28); applied by the Task 12 service."""

    account = models.ForeignKey(Account, on_delete=models.CASCADE, related_name="+")
    field = models.CharField(max_length=8, choices=ProfileField.choices)
    new_value = models.CharField(max_length=254)
    created_at = models.DateTimeField(db_default=Now())
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(field__in=ProfileField.values), name="accounts_ppc_field_valid"
            ),
            models.CheckConstraint(condition=~Q(new_value=""), name="accounts_ppc_new_value_not_empty"),
            models.UniqueConstraint(
                fields=["account", "field"],
                condition=Q(consumed_at__isnull=True),
                name="accounts_ppc_one_live_per_field",
            ),
        ]

    def __str__(self) -> str:
        return f"PendingProfileChange {self.pk}"
