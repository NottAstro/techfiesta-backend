"""Payloads of the authentication endpoints (SRS §15.2; Phase 2 Task 7).

Field names follow Team A's `src/lib/auth.js` (FR-API-11, TB-38): `name`, `email`, `phone`, `sap`, `campus`,
`campusOther`, `program`, `year`; sign-in takes `id` + `password`. Every rule Team A's form checks is checked
again here (FR-API-29, NFR-SEC-6); §16 column names (`mobile`, `programme`, `full_name`) stay internal (C-24).
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from rest_framework import serializers

from apps.access.selectors import permission_entries
from apps.audit.service import client_address
from apps.festival import registry
from apps.festival.models import Campus

from .email_domain import college_email_required, is_college_email
from .models import Account, AccountState, OtpPurpose, ParticipantType, Role, YearOfStudy
from .passwords import password_problems

PHONE_PATTERN = re.compile(r"^[6-9]\d{9}$")  # FR-TEAM-3: 10-digit Indian mobile, first digit 6–9
SAP_PATTERN = re.compile(r"^\d{8,12}$")  # FR-TEAM-3
EMAIL_TAKEN = "An account with this email already exists."
SAP_TAKEN = "That SAP ID already has an account."
CAMPUS_NOT_LISTED = "Choose your campus from the list."
# OD-14 (owner, 2026-12-10): besides the Admin-maintained list, the form always offers "Other" (SRS §4.5,
# "campuses + Other"); the student then types the campus name in `campusOther`. "Other" is a fixed choice and
# never a list entry (apps.festival.catalogue refuses that name for a campus).
CAMPUS_OTHER = "Other"
TYPE_CAMPUS = "Type your campus name."
CAMPUS_OTHER_MAX_LENGTH = 100


def is_campus_other(value: str) -> bool:
    return value.strip().casefold() == CAMPUS_OTHER.casefold()


def resolve_campus(attrs: dict) -> dict:
    """Turn `campus` (a listed Campus, or CAMPUS_OTHER) and `campusOther` into the account's `campus` and
    `campus_other`. A typed name is used only with "Other"; a typed name that is itself an active listed
    campus files the student under that campus. Without `campus`, `campusOther` alone is dropped."""
    typed = attrs.pop("campusOther", None)
    if "campus" not in attrs:
        return attrs
    if isinstance(attrs["campus"], Campus):
        attrs["campus_other"] = ""
        return attrs
    if typed is None or len(typed.strip()) < 2:
        raise serializers.ValidationError({"campusOther": TYPE_CAMPUS})
    try:
        name = registry.clean_text("campusOther", typed, max_length=CAMPUS_OTHER_MAX_LENGTH)
    except registry.ValueProblems as problem:
        raise serializers.ValidationError(problem.errors) from None
    listed = Campus.objects.filter(name__iexact=name, is_active=True).first()
    attrs["campus"], attrs["campus_other"] = (listed, "") if listed else (None, name)
    return attrs


def normalise_phone(raw: str) -> str:
    """Digits only; a leading country code 91 or trunk 0 is dropped, as Team A's form does."""
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 12 and digits.startswith("91"):
        return digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        return digits[1:]
    return digits


class StrictTrueField(serializers.Field):
    """Explicit consent (NFR-PRIV-2): only the JSON value `true` is accepted."""

    default_error_messages = {"required_true": "You must agree before signing up."}

    def to_internal_value(self, data):
        if data is not True:
            self.fail("required_true")
        return True

    def to_representation(self, value):
        return value


class NmimsSignupSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=254)
    sap = serializers.CharField(max_length=32)
    phone = serializers.CharField(max_length=32)
    campus = serializers.CharField(max_length=100)
    campusOther = serializers.CharField(max_length=200, required=False, allow_blank=True)  # noqa: N815
    program = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    year = serializers.ChoiceField(choices=YearOfStudy.values)
    password = serializers.CharField(trim_whitespace=False, write_only=True, max_length=4096)
    consent = StrictTrueField()

    def validate_name(self, value: str) -> str:
        if len(value) < 2:
            raise serializers.ValidationError("Your full name, please.")
        return value

    def validate_email(self, value: str) -> str:
        if not is_college_email(value):  # D1: judged before the lookup, so it says nothing about accounts
            raise serializers.ValidationError(college_email_required())
        value = value.strip().lower()
        if Account.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(EMAIL_TAKEN)  # FR-TEAM-7, AT-ACC-06
        return value

    def validate_sap(self, value: str) -> str:
        if not SAP_PATTERN.fullmatch(value):
            raise serializers.ValidationError("Your SAP ID: 8 to 12 digits, numbers only.")  # AT-ACC-08
        if Account.objects.filter(sap_id=value).exists():
            raise serializers.ValidationError(SAP_TAKEN)  # FR-TEAM-7, AT-ACC-07
        return value

    def validate_phone(self, value: str) -> str:
        phone = normalise_phone(value)
        if not PHONE_PATTERN.fullmatch(phone):
            raise serializers.ValidationError("A 10-digit Indian mobile number.")
        return phone

    def validate_campus(self, value: str) -> Campus | str:
        # FR-TEAM-3: "From the Admin-maintained campus list", or "Other" with a typed name (OD-14, resolved in
        # `validate`). Any other name not on the active list is refused.
        if is_campus_other(value):
            return CAMPUS_OTHER
        campus = Campus.objects.filter(name__iexact=value, is_active=True).first()
        if campus is None:
            raise serializers.ValidationError(CAMPUS_NOT_LISTED)
        return campus

    def validate_password(self, value: str) -> str:
        problems = password_problems(value)
        if problems:
            raise serializers.ValidationError(problems[0])
        return value

    def validate(self, attrs):
        return resolve_campus(attrs)


class LoginSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=254)
    password = serializers.CharField(trim_whitespace=False, max_length=4096)


class OtpVerifySerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)
    otp = serializers.CharField(max_length=32)
    purpose = serializers.ChoiceField(
        choices=[OtpPurpose.SIGNUP_VERIFICATION], required=False, default=OtpPurpose.SIGNUP_VERIFICATION
    )


class OtpResendSerializer(serializers.Serializer):
    email = serializers.CharField(max_length=254)


def account_payload(account: Account) -> dict:
    """`GET /api/auth/me` (FR-API-12): who the caller is, their role, live permissions and states."""
    return {
        "unique_user_id": account.unique_user_id,
        "role": account.role,
        "permissions": permission_entries(
            account
        ),  # the listing selector (Task 11, C-3; 4.3 E-29: adds `scope`)
        "state": account.state,
        "security_state": account.security_state,
        "participant_type": account.participant_type,
        "name": account.full_name,
        "email": account.email,
        "sap": account.sap_id,
        "phone": account.mobile,
        # OD-14: "Other" plus the typed name when the campus is not on the list (the shape the form sends).
        "campus": CAMPUS_OTHER
        if account.campus_other
        else (account.campus.name if account.campus_id else None),
        "campusOther": account.campus_other,
        "institution": account.institution_name,
        "city": account.city,
        "program": account.programme,
        "year": account.year_of_study,
    }


# --- External participants (FR-TEAM-8–14; Phase 2 Task 8) --------------------------------------------------


class MultipartTrueField(StrictTrueField):
    """Consent sent as a multipart form field: only the text `true` (or a JSON `true`) is accepted."""

    def to_internal_value(self, data):
        if data is True or (isinstance(data, str) and data.strip().lower() == "true"):
            return True
        self.fail("required_true")


class ExternalSignupSerializer(serializers.Serializer):
    """`POST /api/auth/signup/external` (multipart; FR-TEAM-9). The ID document is mandatory (FR-TEAM-10)."""

    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=254)
    phone = serializers.CharField(max_length=32)
    institution = serializers.CharField(max_length=200)
    city = serializers.CharField(max_length=100)
    year = serializers.ChoiceField(choices=YearOfStudy.values)
    program = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    password = serializers.CharField(trim_whitespace=False, write_only=True, max_length=4096)
    consent = MultipartTrueField()
    id_document = serializers.FileField(allow_empty_file=True, use_url=False)

    validate_name = NmimsSignupSerializer.validate_name
    validate_phone = NmimsSignupSerializer.validate_phone
    validate_password = NmimsSignupSerializer.validate_password

    def validate_email(self, value: str) -> str:
        return value.strip().lower()

    def validate(self, attrs):
        # OD-12 (b): a REJECTED applicant reapplies with the same email and the account's current password.
        # Anyone else whose email is taken gets the ordinary per-field refusal (FR-TEAM-7), so nothing leaks.
        from .services.approval import (
            ReapplicationRefused,
            reapplication_candidate,
        )  # lazy: services import this module

        # The password check (limited, audited and timing-equalised, C-12) lives in the service.
        try:
            existing = reapplication_candidate(
                attrs["email"],
                attrs["password"],
                source_address=client_address(self.context["request"]),
            )
        except ReapplicationRefused:
            raise serializers.ValidationError({"email": EMAIL_TAKEN}) from None
        if existing is not None:
            attrs["reapplying"] = existing
        return attrs


class DecisionSerializer(serializers.Serializer):
    """`POST /api/admin/accounts/external/:id/decision`: both decisions need a reason (I-12, FR-TEAM-14)."""

    decision = serializers.ChoiceField(choices=["APPROVE", "REJECT"])
    reason = serializers.CharField(max_length=2000)


def external_request_payload(account: Account) -> dict:
    """One entry of the Admin approval queue: every submitted detail and the ID document link (FR-TEAM-11)."""
    return {
        "id": account.pk,
        "name": account.full_name,
        "email": account.email,
        "phone": account.mobile,
        "institution": account.institution_name,
        "city": account.city,
        "year": account.year_of_study,
        "program": account.programme,
        "state": account.state,
        "submitted_at": account.created_at.isoformat(),
        "id_document": f"/api/admin/accounts/{account.pk}/id-document" if account.id_document_ref else None,
    }


# --- Passwords and staff credentials (Phase 2 Task 9) -------------------------------------------------------


class PasswordChangeSerializer(serializers.Serializer):
    """`current` + `next` (Team A's `changePassword`, I-10)."""

    current = serializers.CharField(trim_whitespace=False, max_length=4096)
    next = serializers.CharField(trim_whitespace=False, max_length=4096)

    validate_next = NmimsSignupSerializer.validate_password


class ResetRequestSerializer(serializers.Serializer):
    id = serializers.CharField(max_length=254)


class ResetVerifySerializer(serializers.Serializer):
    id = serializers.CharField(max_length=254)
    otp = serializers.CharField(max_length=32)


class _NewPasswordSerializer(serializers.Serializer):
    # Rules and the confirmation check run in the service, before any token is touched (FR-TEAM-15d).
    new_password = serializers.CharField(trim_whitespace=False, max_length=4096)
    new_password_confirm = serializers.CharField(trim_whitespace=False, max_length=4096)


class ResetCompleteSerializer(_NewPasswordSerializer):
    reset_token = serializers.CharField(max_length=256)


class PasswordSetupSerializer(_NewPasswordSerializer):
    setup_token = serializers.CharField(max_length=256)


class CredentialSetupSerializer(serializers.Serializer):
    """Only the mechanism: an Admin can never supply a password (FR-RBAC-14e, IMP-24)."""

    mechanism = serializers.ChoiceField(choices=["SETUP_LINK", "TEMPORARY_PASSWORD"])

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: "This field is not accepted." for name in unknown})
        return attrs


class ForceResetSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=2000)


# --- Staff accounts (Phase 2 Task 10) ---------------------------------------------------------------------


STAFF_ROLES = [role for role in Role.values if role != Role.PARTICIPANT]


class StaffAccountCreateSerializer(serializers.Serializer):
    """`POST /api/admin/accounts`: `name, email, role, phone?` and nothing else, so a password, a state or a
    second role can never be sent (FR-RBAC-1, FR-RBAC-14a, TB-32). Which roles the caller may create is
    decided by the service from the signed-in account (OD-11)."""

    name = serializers.CharField(max_length=200)
    email = serializers.EmailField(max_length=254)
    role = serializers.ChoiceField(choices=STAFF_ROLES)
    phone = serializers.CharField(max_length=32, required=False, allow_blank=True)

    validate_name = NmimsSignupSerializer.validate_name

    def validate_email(self, value: str) -> str:
        value = value.strip().lower()
        if Account.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(EMAIL_TAKEN)
        return value

    def validate_phone(self, value: str) -> str:
        return NmimsSignupSerializer.validate_phone(self, value) if value else ""  # D-9: optional, same rule

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: "This field is not accepted." for name in unknown})
        return attrs


class AccountListFilterSerializer(serializers.Serializer):
    """`GET /api/admin/accounts` filters (D-5). Paging parameters are read by the paginator."""

    role = serializers.ChoiceField(choices=Role.values, required=False)
    state = serializers.ChoiceField(choices=AccountState.values, required=False)
    q = serializers.CharField(max_length=254, required=False, allow_blank=True)


class AccountLookupSerializer(serializers.Serializer):
    """`GET /api/admin/accounts/lookup` (N-8, TD-25): the text is trimmed, 2 to 100 characters."""

    q = serializers.CharField(min_length=2, max_length=100)


def lookup_result(account: Account) -> dict:
    """Minimal disclosure (NFR-PRIV-1): exactly these four fields."""
    return {"id": account.pk, "name": account.full_name, "role": account.role, "email": account.email}


SUMMARY_FIELDS = (
    "id", "name", "email", "phone", "role", "participant_type", "state", "security_state", "unique_user_id",
    "created_at",
)  # fmt: skip


def account_summary(account: Account, *, viewer: Account | None = None) -> dict:
    """The strict allowlist of D-5: never a password or credential hash, a temporary credential, an ID
    document, consent data or private security metadata (who set a state, and when).

    `is_self` (R-7 / SD-97) is computed on the server: true only when `viewer` is this very account, so the
    portal can hide self-actions without ever being given the signed-in account's internal id elsewhere."""
    return {
        "is_self": viewer is not None and viewer.pk == account.pk,
        "id": account.pk,
        "name": account.full_name,
        "email": account.email,
        "phone": account.mobile,
        "role": account.role,
        "participant_type": account.participant_type,
        "state": account.state,
        "security_state": account.security_state,
        "unique_user_id": account.unique_user_id,
        "created_at": account.created_at.isoformat(),
    }


class ReasonSerializer(serializers.Serializer):
    """Suspend and reinstate: a reason is mandatory (OD-29, D-3, FR-AUD-2)."""

    reason = serializers.CharField(max_length=2000)


class RoleChangeSerializer(serializers.Serializer):
    """`POST /api/admin/accounts/:id/role`: one staff role and a reason (TB-32, FR-RBAC-1)."""

    role = serializers.ChoiceField(choices=STAFF_ROLES)
    reason = serializers.CharField(max_length=2000)


class AccountRecoverySerializer(serializers.Serializer):
    """`POST /api/admin/accounts/:id/recover` (ED-C4). The document *type* only, never its number or image.
    The domain and uniqueness rules depend on the target and are judged by the service, under its lock."""

    email = serializers.EmailField(max_length=254)
    identity_document = serializers.ChoiceField(choices=["NMIMS_ID_CARD", "GOVERNMENT_PHOTO_ID"])
    reason = serializers.CharField(max_length=2000)


# --- Profile (Phase 2 Task 12; FR-TEAM-50, FR-TEAM-52; OD-28) --------------------------------------------

NOT_ACCEPTED = "This field is not accepted."
PROFILE_DIRECT_FIELDS = ("name", "phone", "program", "year", "campus")  # applied at once (FR-TEAM-52)
PROFILE_HELD_FIELDS = ("email", "sap")  # held until an OTP is verified (FR-TEAM-50, OD-28)
_NMIMS_ONLY_PROFILE_FIELDS = frozenset({"campus", "sap"})


def _refuse_unknown(serializer: serializers.Serializer, *, extra_refused=()) -> dict:
    if not isinstance(serializer.initial_data, Mapping):
        return {}  # not a JSON object: the field machinery refuses it with its own 400
    unknown = sorted((set(serializer.initial_data) - set(serializer.fields)) | set(extra_refused))
    return {name: NOT_ACCEPTED for name in unknown}


class ProfileUpdateSerializer(serializers.Serializer):
    """`PATCH /api/auth/profile`: Team A's names. `institution` and `city` are not self-editable (P-3
    interim), nor is anything else not listed. `campusOther` is the typed campus name with `campus: "Other"`
    (OD-14), as at signup; sent without `campus` it means nothing and is dropped."""

    name = serializers.CharField(max_length=200, required=False)
    phone = serializers.CharField(max_length=32, required=False)
    program = serializers.CharField(max_length=120, required=False, allow_blank=True)
    year = serializers.ChoiceField(choices=YearOfStudy.values, required=False)
    campus = serializers.CharField(max_length=100, required=False)
    campusOther = serializers.CharField(max_length=200, required=False, allow_blank=True)  # noqa: N815
    email = serializers.EmailField(max_length=254, required=False)
    sap = serializers.CharField(max_length=32, required=False)
    current = serializers.CharField(trim_whitespace=False, max_length=4096, required=False, write_only=True)

    validate_name = NmimsSignupSerializer.validate_name
    validate_phone = NmimsSignupSerializer.validate_phone
    validate_campus = NmimsSignupSerializer.validate_campus

    def validate_email(self, value: str) -> str:
        return value.strip().lower()

    def validate_sap(self, value: str) -> str:
        if not SAP_PATTERN.fullmatch(value):
            raise serializers.ValidationError("Your SAP ID: 8 to 12 digits, numbers only.")
        return value

    def to_internal_value(self, data):
        # Fields that cannot be sent at all are refused first, before any value is looked at. Applicability
        # follows the participant type: campus and SAP ID exist for NMIMS students only (FR-TEAM-3, 8).
        if not isinstance(data, Mapping):  # a body that is not a JSON object is a 400, never a 500
            return super().to_internal_value(data)
        user = self.context["request"].user
        inapplicable = ()
        if getattr(user, "participant_type", None) != ParticipantType.NMIMS:
            inapplicable = _NMIMS_ONLY_PROFILE_FIELDS & set(self.initial_data)
        errors = _refuse_unknown(self, extra_refused=inapplicable)
        if errors:
            raise serializers.ValidationError(errors)
        return super().to_internal_value(data)

    def validate(self, attrs):
        held = any(name in attrs for name in PROFILE_HELD_FIELDS)
        if held and "current" not in attrs:
            raise serializers.ValidationError({"current": "Enter your current password."})
        if not held and "current" in attrs:  # it only authorises an email or SAP ID change: refuse it alone
            raise serializers.ValidationError({"current": NOT_ACCEPTED})
        return resolve_campus(attrs)  # OD-14: "Other" plus a typed name, or a listed campus


class ProfileOtpVerifySerializer(serializers.Serializer):
    """`POST /api/auth/otp/verify` for a profile change: the account comes from the session, so `email` (or
    anything else) in the body is refused."""

    purpose = serializers.ChoiceField(choices=[OtpPurpose.EMAIL_CHANGE, OtpPurpose.SAP_CHANGE])
    otp = serializers.CharField(max_length=32)

    def validate(self, attrs):
        errors = _refuse_unknown(self)
        if errors:
            raise serializers.ValidationError(errors)
        return attrs
