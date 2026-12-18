"""Hostel accommodation requests: one per participant, reviewed by an Admin in the Admin Portal.

A participant asks for a hostel room for the festival: gender (for the hostel), AC or non-AC, the nights,
arrival, an emergency contact, and food and health notes. An Admin approves, waitlists or rejects it, with an
optional note the participant sees. Nothing here is billed: the module records requests and decisions only.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Now


class Gender(models.TextChoices):
    MALE = "MALE", "Male"
    FEMALE = "FEMALE", "Female"


class RoomType(models.TextChoices):
    AC = "AC", "AC"
    NON_AC = "NON_AC", "Non-AC"


class Food(models.TextChoices):
    VEG = "VEG", "Vegetarian"
    JAIN = "JAIN", "Jain"


class Travel(models.TextChoices):
    BUS = "BUS", "Bus"
    TRAIN = "TRAIN", "Train"
    OWN = "OWN_VEHICLE", "Own vehicle"
    OTHER = "OTHER", "Other"


class Arrival(models.TextChoices):
    MORNING = "MORNING", "Morning (before 12 PM)"
    AFTERNOON = "AFTERNOON", "Afternoon (12–5 PM)"
    EVENING = "EVENING", "Evening (5–9 PM)"
    NIGHT = "NIGHT", "Late night (after 9 PM)"


class RequestStatus(models.TextChoices):
    PENDING = "PENDING", "Waiting for review"
    APPROVED = "APPROVED", "Approved"
    WAITLISTED = "WAITLISTED", "Waitlisted"
    REJECTED = "REJECTED", "Not approved"


class HostelRequest(models.Model):
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="hostel_request"
    )
    gender = models.CharField(max_length=8, choices=Gender.choices)
    room_type = models.CharField(max_length=8, choices=RoomType.choices)
    check_in = models.DateField()
    check_out = models.DateField()
    arrival = models.CharField(max_length=12, choices=Arrival.choices)
    travel_mode = models.CharField(max_length=12, choices=Travel.choices)
    travelling_from = models.CharField(max_length=100)
    emergency_name = models.CharField(max_length=120)
    emergency_relation = models.CharField(max_length=60)
    emergency_phone = models.CharField(max_length=10)
    food = models.CharField(max_length=8, choices=Food.choices)
    medical = models.TextField(blank=True, default="")
    accessibility = models.TextField(blank=True, default="")
    roommates = models.CharField(max_length=300, blank=True, default="")
    status = models.CharField(max_length=12, choices=RequestStatus.choices, default=RequestStatus.PENDING)
    decision_note = models.CharField(max_length=500, blank=True, default="")  # shown to the participant
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["status", "created_at"], name="accommodation_status_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(check_out__gt=F("check_in")), name="accommodation_checkout_after_in"
            ),
        ]

    def __str__(self) -> str:
        return f"HostelRequest({self.account_id}, {self.status})"


# --- The paid booking (SRS section 12; 4.13a plan section 3 and 4.13a-CP0-ADOPTION.md) ----------------------
# Every CHECK, trigger and the append-only REVOKE is migration SQL (`0002_booking`, `0003_composite_keys`), so
# the database proves what the services promise: a historic row's charge formula (FR-ACM-12), the date window
# (FR-ACM-12b), one active application per person (FR-DATA-14), one gender per group (FR-DATA-15, composite
# key in `0003`), no overbooking (FR-ACM-12d) and no opening without a gender option. Services are the only
# writers: `configuration.py` (settings), `genders.py` (options and recorded genders), `submission.py`
# (applications and occupants), `review.py` and `expiry.py` (decisions and releases), `preference.py`.


class Settings(models.Model):
    """The singleton configuration row (AC-2; FR-ACM-10, 11). `id` is always 1; seeded closed by `0001`."""

    id = models.SmallIntegerField(primary_key=True)
    version = models.IntegerField()
    # ED-34: which intake the participant API answers (CLOSED, REQUESTS or BOOKING); seeded CLOSED.
    intake_mode = models.CharField(max_length=10)
    charge_per_person_paise = models.BigIntegerField(null=True)
    first_night = models.DateField(null=True)
    last_night = models.DateField(null=True)
    opens_at = models.DateTimeField(null=True)
    closes_at = models.DateTimeField(null=True)
    capacity = models.IntegerField(null=True)
    nmims_eligible = models.BooleanField()
    # 4.13d: the university campuses whose students may apply (with `nmims_eligible` on).
    eligible_campus_ids = models.JSONField(default=list, db_default=models.Value([], models.JSONField()))
    instructions = models.TextField()
    review_required = models.BooleanField()
    # ED-33 launch gate: BOOKING cannot open while either is empty (ED-C14: the institution's approval).
    privacy_approval_ref = models.TextField()
    welfare_retention_days = models.IntegerField(null=True)
    updated_at = models.DateTimeField(db_default=Now())
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "accommodation_settings"

    def __str__(self) -> str:
        return f"Accommodation settings v{self.version}"


class GenderOption(models.Model):
    """The Admin-maintained gender option list (AC-3); each option has its own limit of persons (4.13d)."""

    code = models.CharField(max_length=24, primary_key=True)
    label = models.CharField(max_length=60)
    display_order = models.IntegerField()
    active = models.BooleanField()
    version = models.IntegerField()
    capacity = models.IntegerField(null=True)  # persons; NULL accepts nobody (4.13d)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_genderoption"

    def __str__(self) -> str:
        return self.code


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

    def __str__(self) -> str:
        return f"Recorded gender of account {self.account_id}"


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

    def __str__(self) -> str:
        return f"Preference of account {self.account_id}"


class Application(models.Model):
    ref = models.CharField(max_length=11)
    applicant = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    state = models.CharField(max_length=15)
    occupant_count = models.SmallIntegerField()
    gender = models.ForeignKey(
        GenderOption, to_field="code", db_column="gender_code", on_delete=models.PROTECT, related_name="+"
    )
    # 4.13d: NULL on every application since 17 December 2026 (no payment, no amount); historic rows keep
    # them.
    charge_per_person_paise = models.BigIntegerField(null=True)
    total_paise = models.BigIntegerField(null=True)
    arrival_date = models.DateField()
    departure_date = models.DateField()
    # 4.13c A1: NULL only for applications made before 0008.
    arrival_time = models.TimeField(null=True)
    departure_time = models.TimeField(null=True)
    nights = models.SmallIntegerField()
    covered_first_night = models.DateField()
    covered_last_night = models.DateField()
    settings_version = models.IntegerField()
    hold_expires_at = models.DateTimeField(null=True)  # NULL with the amounts: nothing to lapse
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
    rejection_reason = models.TextField(null=True)  # noqa: DJ001  (NULL until a rejection: CHECK-tied)
    expired_at = models.DateTimeField(null=True)
    completed_at = models.DateTimeField(null=True)
    # 4.13b WX-6: the permanent group number the warden knows the group by. Assigned once by a trigger when
    # the application first enters CONFIRMED (`0007_group_number`), never changed, never reused.
    group_no = models.IntegerField(null=True)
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

    def __str__(self) -> str:
        return self.ref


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
            models.UniqueConstraint(
                fields=["application", "account"], name="accommodation_occupant_person_key"
            ),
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

    def __str__(self) -> str:
        return f"Occupant {self.pk}"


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

    def __str__(self) -> str:
        return f"Payment link {self.pk}"


class WelfareAccessNote(models.Model):
    """The free-text note an Admin typed with a welfare read, lookup or disclosure (security review M-4).

    A note can carry health details, and the audit log is append-only, so the note is NOT copied into audit
    metadata: it lives here, keyed by the audit row's `audit_id`, and is purged with the welfare retention.
    The audit row itself keeps ids and the purpose only."""

    audit_id = models.UUIDField(unique=True)
    note = models.CharField(max_length=120)
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_welfareaccessnote"

    def __str__(self) -> str:
        return f"Access note {self.audit_id}"


class OccupantWelfare(models.Model):
    """One occupant's welfare declaration (ED-33, owner ACC-2): medical information, accessibility
    requirements and an emergency contact. All four parts are required.

    A separate table on purpose: never on the profile, never append-only (it is purged after the retention
    period, `welfare.py`), never in a list, an email, a log line or an audit row. Only one dedicated Admin
    endpoint reads it, and every read is audited with ids only. `entered_by` is the applicant at submission
    and
    the occupant after their own correction."""

    occupant = models.OneToOneField(Occupant, on_delete=models.PROTECT, related_name="welfare")
    medical_status = models.CharField(max_length=8)  # NONE | DECLARED
    medical_description = models.TextField(null=True)  # noqa: DJ001  (NULL exactly when the status is NONE)
    accessibility_status = models.CharField(max_length=8)
    accessibility_description = models.TextField(null=True)  # noqa: DJ001  (NULL exactly when NONE)
    contact_name = models.CharField(max_length=100)
    contact_relationship = models.CharField(max_length=50)
    contact_phone = models.CharField(max_length=10)
    # 4.13c A3: the city, here so the welfare purge deletes it. NULL only for rows made before 0008.
    travelling_from = models.CharField(max_length=100, null=True)  # noqa: DJ001
    notice_version = models.SmallIntegerField()  # the purpose disclosure the applicant accepted
    attested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    attested_at = models.DateTimeField()
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        db_table = "accommodation_occupantwelfare"

    def __str__(self) -> str:
        return f"Welfare of occupant {self.occupant_id}"


class CashEntry(models.Model):
    """One cash record of the hostel warden's money (4.13e; owner decision ED-C51).

    The portal takes no accommodation payment and computes no amount. An external participant pays the warden
    in cash and the warden decides the amount; an Admin records, on the warden's behalf, the amount the warden
    confirmed. A row is never changed or deleted (trigger and REVOKE): its later life is in `CashEvent`. A
    wrong entry is cancelled with a reason, then a corrected entry is made (`corrects`)."""

    ref = models.CharField(max_length=11)
    application = models.ForeignKey(Application, on_delete=models.PROTECT, related_name="+")
    account = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=10)  # COLLECTION | REFUND
    amount_paise = models.BigIntegerField()
    status = models.CharField(max_length=13)  # at recording: NOT_COLLECTED | COLLECTED | RECORDED (a refund)
    collection_date = models.DateField(null=True)  # the day the cash changed hands (COLLECTED, REFUND)
    warden_name = models.CharField(max_length=120)  # the warden who confirmed the amount
    responsible_name = models.CharField(max_length=120, blank=True, default="")  # a refund: who paid it out
    reason = models.CharField(max_length=500, blank=True, default="")  # a refund: why
    corrects = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="+")
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField(db_default=Now())
    correlation_id = models.UUIDField()

    class Meta:
        db_table = "accommodation_cashentry"
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="accommodation_cash_ref_key"),
            models.CheckConstraint(condition=Q(amount_paise__gt=0), name="accommodation_cash_amount_ck"),
            models.CheckConstraint(
                condition=Q(kind="COLLECTION", status__in=["NOT_COLLECTED", "COLLECTED"])
                | Q(kind="REFUND", status="RECORDED"),
                name="accommodation_cash_status_ck",
            ),
            models.CheckConstraint(
                condition=Q(collection_date__isnull=False) | Q(status="NOT_COLLECTED"),
                name="accommodation_cash_date_ck",
            ),
            models.CheckConstraint(
                condition=Q(kind="COLLECTION") | (~Q(reason="") & ~Q(responsible_name="")),
                name="accommodation_cash_refund_ck",
            ),
        ]
        indexes = [
            models.Index(fields=["application", "account", "id"], name="accom_cash_person_idx"),
            models.Index(fields=["-id"], name="accom_cash_recent_idx"),
        ]

    def __str__(self) -> str:
        return self.ref


class CashEvent(models.Model):
    """What happened to a `CashEntry` after it was recorded: it was collected, or it was cancelled (with a
    reason). Append-only, like the entry. The entry's present status is its last event (`cash.status_of`)."""

    entry = models.ForeignKey(CashEntry, on_delete=models.PROTECT, related_name="events")
    event = models.CharField(max_length=9)  # COLLECTED | CANCELLED
    collection_date = models.DateField(null=True)
    reason = models.CharField(max_length=500, blank=True, default="")
    by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    at = models.DateTimeField(db_default=Now())
    correlation_id = models.UUIDField()

    class Meta:
        db_table = "accommodation_cashevent"
        constraints = [
            models.UniqueConstraint(fields=["entry", "event"], name="accommodation_cashevent_once_key"),
            models.CheckConstraint(
                condition=Q(event="COLLECTED", collection_date__isnull=False)
                | Q(event="CANCELLED", collection_date__isnull=True, reason__gt=""),
                name="accommodation_cashevent_ck",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.entry_id} {self.event}"
