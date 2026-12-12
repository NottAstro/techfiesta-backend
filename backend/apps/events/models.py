"""The event catalogue (SRS §4.1, §4.6, §16.2; slice 4.3 plan §3; E-2 to E-9, E-16).

* `ParentExhibit` (TB-30), `RegisterableEvent` (FR-CFG-5), `EventOption` (TB-61), `ScheduleSlot` (TB-05).
* `EventConfigVersion`: one append-only snapshot per governing-configuration version (E-6, FR-CFG-15).
* Eligibility join tables (TB-06), `EventStaffAssignment` (TB-07), `EventSlugAlias` (E-16, append-only) and
  `EventGate` (the per-event blocker gate, E-31).

Every constraint has an explicit name: the integrity mapping (`integrity.py`) matches names, never text.
No unique column uses `unique=True` for the same reason (C 4.3-7). The `events_event_current_config_fk`
composite foreign key, the `ref` trigger and the array CHECKs are created by `RunSQL` in `0001_initial`.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.db import models
from django.db.models import F, Func, Q
from django.db.models.functions import Length, Lower, Now
from django.db.models.lookups import Exact, GreaterThanOrEqual, LessThanOrEqual

SLUG_PATTERN = r"^[a-z0-9]+(-[a-z0-9]+)*$"
REF_PATTERN = r"^EV-[0-9A-HJKMNP-TV-Z]{8}$"
MAX_SLUG_LENGTH = 80
MAX_CANCEL_REASON_LENGTH = 500  # the marker's reason (ED-10, 4.6d RL-3)
# The states an event can be cancelled from (4.6d RL-2): PUBLISHED up to LIVE. DRAFT is archived instead.
CANCELLABLE_STATES = ("PUBLISHED", "REGISTRATION_OPEN", "REGISTRATION_CLOSED", "LIVE")


class EventState(models.TextChoices):
    """The 8 states of SRS §4.6. Archiving is the separate `archived_at` column, not a ninth state."""

    DRAFT = "DRAFT"
    PUBLISHED = "PUBLISHED"
    REGISTRATION_OPEN = "REGISTRATION_OPEN"
    REGISTRATION_CLOSED = "REGISTRATION_CLOSED"
    LIVE = "LIVE"
    RESULTS_PENDING = "RESULTS_PENDING"
    ADMIN_FINALIZED = "ADMIN_FINALIZED"
    SETTLED = "SETTLED"


class ParticipationMode(models.TextChoices):
    SOLO = "SOLO"
    TEAM = "TEAM"


class FeeType(models.TextChoices):
    FREE = "FREE"
    PAID = "PAID"


class StaffKind(models.TextChoices):
    EVENT_COORDINATOR = "EVENT_COORDINATOR"
    VOLUNTEER = "VOLUNTEER"


YEAR_CHOICES = ("1", "2", "3", "4", "5", "PG")

# C 4.3-1: the TEAM branch names both sizes NOT NULL; a bare `min_team_size__gte=1` compares NULL and passes.
TEAM_SIZES_OK = Q(participation_mode="SOLO", min_team_size__isnull=True, max_team_size__isnull=True) | (
    Q(participation_mode="TEAM", min_team_size__isnull=False, max_team_size__isnull=False)
    & Q(min_team_size__gte=1, max_team_size__gte=2)
    & Q(max_team_size__gte=F("min_team_size"))
)


def _both_or_neither(first: str, second: str) -> Q:
    return (Q(**{f"{first}__isnull": True}) & Q(**{f"{second}__isnull": True})) | (
        Q(**{f"{first}__isnull": False}) & Q(**{f"{second}__isnull": False})
    )


class ParentExhibit(models.Model):
    title = models.CharField(max_length=200)
    slug = models.CharField(max_length=MAX_SLUG_LENGTH)
    description = models.TextField(blank=True, default="", db_default="")  # Markdown source (E-22)
    display_order = models.IntegerField(default=0, db_default=0)
    version = models.IntegerField(default=1, db_default=1)
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["slug"], name="events_exhibit_slug_key"),
            models.CheckConstraint(condition=Q(slug__regex=SLUG_PATTERN), name="events_exhibit_slug_format"),
            models.CheckConstraint(condition=~Q(title=""), name="events_exhibit_title_not_empty"),
            models.CheckConstraint(condition=Q(version__gte=1), name="events_exhibit_version_positive"),
            models.CheckConstraint(
                condition=_both_or_neither("archived_at", "archived_by"),
                name="events_exhibit_archive_complete",
            ),
        ]

    def __str__(self) -> str:
        return self.title


class RegisterableEvent(models.Model):
    ref = models.CharField(max_length=11)  # immutable (trigger, E-5)
    parent_exhibit = models.ForeignKey(
        ParentExhibit, null=True, blank=True, on_delete=models.PROTECT, related_name="events"
    )
    title = models.CharField(max_length=200)
    slug = models.CharField(max_length=MAX_SLUG_LENGTH)
    category = models.ForeignKey(
        "festival.EventCategory", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    organising_club = models.CharField(max_length=200, blank=True, default="", db_default="")
    description = models.TextField(
        blank=True, default="", db_default=""
    )  # Markdown source, at most 10,000 characters
    participation_mode = models.CharField(
        max_length=4, choices=ParticipationMode.choices, default=ParticipationMode.SOLO, db_default="SOLO"
    )
    min_team_size = models.SmallIntegerField(null=True, blank=True)
    max_team_size = models.SmallIntegerField(null=True, blank=True)
    fee_type = models.CharField(
        max_length=4, choices=FeeType.choices, default=FeeType.FREE, db_default="FREE"
    )
    fee_amount = models.IntegerField(default=0, db_default=0)  # integer paise (FR-API-9)
    capacity_limit = models.IntegerField(null=True, blank=True)
    places_taken = models.IntegerField(default=0, db_default=0)  # written only by 4.6a services
    places_reserved = models.IntegerField(default=0, db_default=0)
    base_coin_reward = models.IntegerField(default=0, db_default=0)
    winner_coin_reward = models.IntegerField(default=0, db_default=0)
    registration_opens_at = models.DateTimeField(null=True, blank=True)
    registration_closes_at = models.DateTimeField(null=True, blank=True)
    roster_lock_at = models.DateTimeField(null=True, blank=True)  # independent of the window (SD-106 (3))
    state = models.CharField(
        max_length=20, choices=EventState.choices, default=EventState.DRAFT, db_default="DRAFT"
    )
    first_published_at = models.DateTimeField(null=True, blank=True)  # set once (trigger, C 4.3-8)
    requires_sidequest_linkage = models.BooleanField(default=False, db_default=False)
    option_required = models.BooleanField(default=False, db_default=False)
    allow_nmims = models.BooleanField(default=True, db_default=True)
    allow_external = models.BooleanField(default=True, db_default=True)
    eligible_years = ArrayField(models.CharField(max_length=2), null=True, blank=True)
    eligible_programmes = ArrayField(models.CharField(max_length=120), null=True, blank=True)
    config_version = models.IntegerField(
        default=1, db_default=1
    )  # SRS §16.2 name; composite FK in 0001 (C 4.3-5)
    version = models.IntegerField(default=1, db_default=1)
    archived_at = models.DateTimeField(null=True, blank=True)
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # 4.6d1 (ED-10, RL-2): event cancellation is a terminal marker, not a ninth state. The three columns are
    # set together once, only by `events.cancellation`; `cancellation_completed_at` is set once after them,
    # when the registrations cascade is finished. A trigger (`events_cancellation_guard`) keeps all of it.
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cancel_reason = models.TextField(null=True, blank=True)  # noqa: DJ001  (NULL = not cancelled, a CHECK)
    cancellation_completed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["state"], condition=Q(archived_at__isnull=True), name="events_event_state_live_idx"
            ),
            models.Index(  # the cascade's worklist (4.6d RL-4)
                fields=["id"],
                condition=Q(cancelled_at__isnull=False, cancellation_completed_at__isnull=True),
                name="events_event_cancel_open_idx",
            ),
        ]
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="events_event_ref_key"),
            models.CheckConstraint(condition=Q(ref__regex=REF_PATTERN), name="events_event_ref_format"),
            models.UniqueConstraint(fields=["slug"], name="events_event_slug_key"),
            models.CheckConstraint(condition=Q(slug__regex=SLUG_PATTERN), name="events_event_slug_format"),
            models.CheckConstraint(condition=~Q(title=""), name="events_event_title_not_empty"),
            models.CheckConstraint(
                condition=Q(participation_mode__in=ParticipationMode.values), name="events_event_mode_valid"
            ),
            models.CheckConstraint(condition=TEAM_SIZES_OK, name="events_event_team_sizes"),
            models.CheckConstraint(
                condition=Q(fee_type="FREE", fee_amount=0) | Q(fee_type="PAID", fee_amount__gt=0),
                name="events_event_fee_valid",
            ),
            models.CheckConstraint(
                condition=Q(capacity_limit__isnull=True) | Q(capacity_limit__gte=1),
                name="events_event_capacity_positive",
            ),
            models.CheckConstraint(
                condition=Q(places_taken__gte=0, places_reserved__gte=0), name="events_event_counters_nonneg"
            ),
            models.CheckConstraint(
                condition=Q(capacity_limit__isnull=True)
                | Q(LessThanOrEqual(F("places_taken") + F("places_reserved"), F("capacity_limit"))),
                name="events_event_capacity_respected",
            ),
            models.CheckConstraint(
                condition=Q(base_coin_reward__gte=0, winner_coin_reward__gte=0),
                name="events_event_rewards_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(base_coin_reward__lte=1_000_000_000, winner_coin_reward__lte=1_000_000_000),
                name="events_event_coin_reward_bound",  # 4.6b CF-9: the ledger's MAX_AMOUNT
            ),
            models.CheckConstraint(
                condition=Q(registration_opens_at__isnull=True)
                | Q(registration_closes_at__isnull=True)
                | Q(registration_opens_at__lt=F("registration_closes_at")),
                name="events_event_window_order",
            ),  # no roster-lock ordering CHECK: SD-106 (3)
            models.CheckConstraint(condition=Q(state__in=EventState.values), name="events_event_state_valid"),
            models.CheckConstraint(
                condition=Q(state="DRAFT") | Q(first_published_at__isnull=False),
                name="events_event_published_stamped",
            ),
            models.CheckConstraint(
                condition=Q(state="DRAFT") | Q(category__isnull=False),
                name="events_event_category_when_public",
            ),
            models.CheckConstraint(
                condition=Q(allow_nmims=True) | Q(allow_external=True),
                name="events_event_some_participant_type",
            ),
            models.CheckConstraint(
                condition=Q(version__gte=1, config_version__gte=1), name="events_event_versions_positive"
            ),
            models.CheckConstraint(
                condition=_both_or_neither("archived_at", "archived_by"), name="events_event_archive_complete"
            ),
            models.CheckConstraint(
                condition=Q(archived_at__isnull=True) | Q(state__in=["DRAFT", "PUBLISHED"]),
                name="events_event_archive_state",
            ),
            # 4.6d1 (RL-2): every branch tests the nullable columns with IS [NOT] NULL.
            models.CheckConstraint(
                condition=_both_or_neither("cancelled_at", "cancelled_by")
                & _both_or_neither("cancelled_at", "cancel_reason"),
                name="events_event_cancel_complete",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True) | Q(state__in=CANCELLABLE_STATES),
                name="events_event_cancel_state",
            ),
            models.CheckConstraint(
                condition=Q(cancellation_completed_at__isnull=True)
                | (Q(cancelled_at__isnull=False) & Q(cancellation_completed_at__gte=F("cancelled_at"))),
                name="events_event_cancel_done",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True) | Q(archived_at__isnull=True),
                name="events_event_cancel_not_archived",
            ),
            models.CheckConstraint(
                condition=Q(cancel_reason__isnull=True)
                | (
                    Q(GreaterThanOrEqual(Length("cancel_reason"), 1))
                    & Q(LessThanOrEqual(Length("cancel_reason"), MAX_CANCEL_REASON_LENGTH))
                ),
                name="events_event_cancel_reason_len",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.ref} {self.title}"


class EventConfigVersion(models.Model):
    """One snapshot of an event's governing configuration (E-6). Append-only by privilege (SD-14 pattern)."""

    event = models.ForeignKey(
        RegisterableEvent, on_delete=models.PROTECT, related_name="config_versions", db_index=False
    )
    version = models.IntegerField()
    snapshot = models.JSONField()
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField(blank=True, default="", db_default="")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "version"], name="events_ecv_event_version_key"),
            models.CheckConstraint(condition=Q(version__gte=1), name="events_ecv_version_positive"),
            models.CheckConstraint(
                condition=Q(
                    Exact(
                        Func(F("snapshot"), function="jsonb_typeof", output_field=models.CharField()),
                        "object",
                    )
                ),
                name="events_ecv_snapshot_object",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_id} v{self.version}"


class EventOption(models.Model):
    event = models.ForeignKey(
        RegisterableEvent, on_delete=models.PROTECT, related_name="options", db_index=False
    )
    title = models.CharField(max_length=120)
    display_order = models.IntegerField(default=0, db_default=0)
    is_active = models.BooleanField(default=True, db_default=True)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint("event", Lower("title"), name="events_option_event_title_ci_unique"),
            # 4.6a1 (plan section 4): the target of the registration's composite key (option_id, event_id).
            models.UniqueConstraint(fields=["id", "event"], name="events_option_owner_key"),
            models.CheckConstraint(condition=~Q(title=""), name="events_option_title_not_empty"),
        ]

    def __str__(self) -> str:
        return self.title


class ScheduleSlot(models.Model):
    event = models.ForeignKey(
        RegisterableEvent, on_delete=models.PROTECT, related_name="slots", db_index=False
    )
    day = models.ForeignKey(  # the festival day number (4.1 S-3)
        "festival.FestivalDay",
        to_field="day_number",
        db_column="day_number",
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    starts_at = models.TimeField()  # local wall-clock (E-7)
    ends_at = models.TimeField(null=True, blank=True)  # null = "onwards" (FR-CFG-7)
    venue = models.CharField(max_length=200, null=True, blank=True)  # noqa: DJ001  (NULL = no venue, a CHECK)
    note = models.CharField(max_length=300, null=True, blank=True)  # noqa: DJ001
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [
            models.Index(fields=["event", "day", "starts_at"], name="events_slot_event_day_idx"),
            models.Index(fields=["day"], name="events_slot_day_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(ends_at__isnull=True) | Q(ends_at__gt=F("starts_at")),
                name="events_slot_end_after_start",
            ),
            models.CheckConstraint(
                condition=Q(venue__isnull=True) | ~Q(venue=""), name="events_slot_venue_not_blank"
            ),
            models.CheckConstraint(
                condition=Q(note__isnull=True) | ~Q(note=""), name="events_slot_note_not_blank"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_id} day {self.day_id} {self.starts_at}"


class EventEligibleCampus(models.Model):
    event = models.ForeignKey(
        RegisterableEvent, on_delete=models.PROTECT, related_name="eligible_campuses", db_index=False
    )
    campus = models.ForeignKey("festival.Campus", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())  # join rows are inserted and deleted, never updated

    class Meta:
        constraints = [models.UniqueConstraint(fields=["event", "campus"], name="events_eligcampus_key")]

    def __str__(self) -> str:
        return f"{self.event_id} campus {self.campus_id}"


class EventPrerequisite(models.Model):
    event = models.ForeignKey(
        RegisterableEvent, on_delete=models.PROTECT, related_name="prerequisites", db_index=False
    )
    required_event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "required_event"], name="events_prereq_key"),
            models.CheckConstraint(condition=~Q(event=F("required_event")), name="events_prereq_not_self"),
        ]

    def __str__(self) -> str:
        return f"{self.event_id} requires {self.required_event_id}"


class EventStaffAssignment(models.Model):
    """TB-07. `event` and `account` are never updated; removal sets only `removed_at`/`removed_by` (§3.7)."""

    event = models.ForeignKey(
        RegisterableEvent, on_delete=models.PROTECT, related_name="assignments", db_index=False
    )
    account = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    kind = models.CharField(max_length=20, choices=StaffKind.choices)
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    assigned_at = models.DateTimeField(db_default=Now())
    removed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["account"],
                condition=Q(removed_at__isnull=True),
                name="events_assign_account_live_idx",
            )
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "account"],
                condition=Q(removed_at__isnull=True),
                name="events_assign_live_key",
            ),
            models.CheckConstraint(condition=Q(kind__in=StaffKind.values), name="events_assign_kind_valid"),
            models.CheckConstraint(
                condition=_both_or_neither("removed_at", "removed_by"), name="events_assign_removal_complete"
            ),
            models.CheckConstraint(
                condition=Q(removed_at__isnull=True) | Q(removed_at__gte=F("assigned_at")),
                name="events_assign_removed_after",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.event_id} {self.kind} {self.account_id}"


class EventSlugAlias(models.Model):
    """A retired published slug, reserved for its event (E-16). Append-only by privilege (C 4.3-8)."""

    event = models.ForeignKey(RegisterableEvent, on_delete=models.PROTECT, related_name="slug_aliases")
    slug = models.CharField(max_length=MAX_SLUG_LENGTH)
    retired_at = models.DateTimeField(db_default=Now())
    retired_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["slug"], name="events_alias_slug_key"),
            models.CheckConstraint(condition=Q(slug__regex=SLUG_PATTERN), name="events_alias_slug_format"),
        ]

    def __str__(self) -> str:
        return self.slug


class EventGate(models.Model):
    """The per-event blocker gate (E-31): one row per event, created with it, never updated or deleted. It
    exists only to be locked, so blocker creators never lock the event row (the capacity counter)."""

    event = models.OneToOneField(
        RegisterableEvent, primary_key=True, on_delete=models.PROTECT, related_name="gate"
    )
    created_at = models.DateTimeField(db_default=Now())

    def __str__(self) -> str:
        return f"gate {self.pk}"
