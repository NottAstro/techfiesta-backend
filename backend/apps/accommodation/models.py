"""Accommodation tables (4.13a plan section 3; SRS section 12, section 16.2 Application and Occupant).

Every CHECK, trigger and the append-only REVOKE is migration SQL (`0001_initial`, `0002_composite_keys`), so the
database proves what the services promise: the charge formula (FR-ACM-12), the date window (FR-ACM-12b), one
active application per person (FR-DATA-14), one gender per group (FR-DATA-15, composite key in `0002`), no
overbooking (FR-ACM-12d) and no opening without a gender option. Services are the only writers:
`configuration.py` (settings), `genders.py` (options and recorded genders), `submission.py` (applications and
occupants), `review.py` and `expiry.py` (decisions and releases), `preference.py` (the preference).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.db.models.functions import Now


class Settings(models.Model):
    """The singleton configuration row (AC-2; FR-ACM-10, 11). `id` is always 1; seeded closed by `0001`."""

    id = models.SmallIntegerField(primary_key=True)
    version = models.IntegerField()
    open = models.BooleanField()
    charge_per_person_paise = models.BigIntegerField(null=True)
    first_night = models.DateField(null=True)
    last_night = models.DateField(null=True)
    opens_at = models.DateTimeField(null=True)
    closes_at = models.DateTimeField(null=True)
    capacity = models.IntegerField(null=True)
    nmims_eligible = models.BooleanField()
    instructions = models.TextField()
    review_required = models.BooleanField()
    updated_at = models.DateTimeField(db_default=Now())
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "accommodation_settings"


class GenderOption(models.Model):
    """The Admin-maintained gender option list (AC-3; ED-C5). Nothing is seeded: the values are the owner's."""

    code = models.CharField(max_length=24, primary_key=True)
    label = models.CharField(max_length=60)
    display_order = models.IntegerField()
    active = models.BooleanField()
    version = models.IntegerField()
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_genderoption"


class ParticipantGender(models.Model):
    """A person's recorded gender (AC-4; FR-ACM-8): restricted data in a side table, never on Account."""

    account = models.OneToOneField(
        settings.AUTH_USER_MODEL, primary_key=True, on_delete=models.PROTECT, related_name="+"
    )
    gender = models.ForeignKey(
        GenderOption, to_field="code", db_column="gender_code", on_delete=models.PROTECT, related_name="+"
    )
    source = models.CharField(max_length=8)
    set_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    set_at = models.DateTimeField()

    class Meta:
        db_table = "accommodation_participantgender"


class AccommodationPreference(models.Model):
    """The participant's answer to "Do you require accommodation?" (ED-27). One row per account; it never
    creates, cancels or changes an application."""

    account = models.OneToOneField(
        settings.AUTH_USER_MODEL, primary_key=True, on_delete=models.PROTECT, related_name="+"
    )
    answer = models.CharField(max_length=3)
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_preference"


class Application(models.Model):
    ref = models.CharField(max_length=11)
    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=15)
    occupant_count = models.SmallIntegerField()
    gender = models.ForeignKey(
        GenderOption, to_field="code", db_column="gender_code", on_delete=models.PROTECT, related_name="+"
    )
    charge_per_person_paise = models.BigIntegerField()
    total_paise = models.BigIntegerField()
    arrival_date = models.DateField()
    departure_date = models.DateField()
    nights = models.SmallIntegerField()
    covered_first_night = models.DateField()
    covered_last_night = models.DateField()
    settings_version = models.IntegerField()
    hold_expires_at = models.DateTimeField()
    consent_notice_version = models.SmallIntegerField()
    consented_at = models.DateTimeField()
    paid_at = models.DateTimeField(null=True)
    confirmed_at = models.DateTimeField(null=True)
    confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    rejected_at = models.DateTimeField(null=True)
    rejected_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )
    rejection_reason = models.TextField(null=True)
    expired_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    correlation_id = models.UUIDField()
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_application"
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="accommodation_app_ref_key"),
            models.UniqueConstraint(fields=["id", "gender"], name="accommodation_app_gender_key"),
        ]
        indexes = [
            models.Index(
                fields=["hold_expires_at", "id"],
                name="accom_app_due_idx",
                condition=Q(state="SUBMITTED"),
            ),
            models.Index(fields=["applicant", "-created_at"], name="accom_app_applicant_idx"),
            models.Index(fields=["state", "-created_at"], name="accom_app_state_idx"),
            models.Index(
                fields=["confirmed_at", "id"],
                name="accom_app_confirmed_idx",
                condition=Q(confirmed_at__isnull=False),
            ),
        ]


class Occupant(models.Model):
    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="occupants")
    account = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    position = models.SmallIntegerField()
    is_applicant = models.BooleanField()
    gender_code = models.CharField(max_length=24)  # equals the application's: composite key in 0002
    identity_kind = models.CharField(max_length=4)
    released_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_occupant"
        constraints = [
            models.UniqueConstraint(fields=["application", "account"], name="accommodation_occupant_person_key"),
            models.UniqueConstraint(
                fields=["application", "position"], name="accommodation_occupant_position_key"
            ),
            # FR-DATA-14: one active application per person. Partial, so releasing a person is a non-key
            # update (every UPDATE of an occupant is `FOR NO KEY UPDATE`).
            models.UniqueConstraint(
                fields=["account"],
                condition=Q(released_at__isnull=True),
                name="accommodation_occupant_one_active",
            ),
        ]


class ApplicationPayment(models.Model):
    """The link of an application to its payments (adoption section 2). Append-only (REVOKE plus triggers);
    the composite key to the payment table is added with the payment handler (Phase 2)."""

    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="+")
    payment_id = models.BigIntegerField()
    target_type = models.CharField(max_length=25)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_applicationpayment"
        constraints = [models.UniqueConstraint(fields=["payment_id"], name="accommodation_ap_payment_key")]
        indexes = [models.Index(fields=["application", "id"], name="accom_ap_application_idx")]
