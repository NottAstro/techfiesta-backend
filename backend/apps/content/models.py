"""Sponsors, speakers and the FAQ (SRS §13.5 to §13.7, §16.2; slice 4.2a plan §3, §4; CS-1, CS-2, CS-10 to
CS-17).

* `SponsorTier` (FR-CNT-18), `Sponsor` (FR-CNT-17), `Speaker` (FR-CNT-21, FR-CNT-22) and `FaqEntry` (FR-CNT-24
  to FR-CNT-26). Each row has a `version` for optimistic locking (CS-17). Nothing is append-only, so no
  privilege is removed; content rows are hard-deleted (CS-16).
* `ContentImage` (CS-2): the bytes of one sponsor logo or speaker photo, stored in PostgreSQL after the image
  walk of `images.py` has stripped its metadata. At most one image per owner, and the database enforces that
  exactly one owner is set.

Every constraint has an explicit name: `integrity.py` maps a violated one to its field by name, never by text.
No unique rule uses `unique=True` (C 4.3-7). The keyword CHECK of `FaqEntry` is created by `RunSQL` in
`0001_initial` (a `CASE`, because `AND` does not short-circuit and `jsonb_array_length` raises on a scalar).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Func, Q, Value
from django.db.models.functions import Length, Lower, Now, Trim
from django.db.models.lookups import Exact, GreaterThanOrEqual, LessThanOrEqual

MAX_DISPLAY_ORDER = 100_000
MAX_IMAGE_BYTES = 1_048_576  # CS-3: 1 MiB
MAX_IMAGE_SIDE = 4096
IMAGE_NAME_PATTERN = r"^[0-9a-f]{32}\.(jpg|png)$"


def _not_blank(column: str) -> Q:
    return ~Q(Exact(Trim(column), ""))


def _at_most(column: str, limit: int) -> Q:
    return Q(LessThanOrEqual(Length(column), limit))


def _order_range() -> Q:
    return Q(display_order__range=(0, MAX_DISPLAY_ORDER))


class SpeakerKind(models.TextChoices):
    SPEAKER = "SPEAKER"
    JUDGE = "JUDGE"


class SponsorTier(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default="", db_default="")
    display_order = models.IntegerField(default=0, db_default=0)
    version = models.IntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.UniqueConstraint(Lower("name"), name="content_tier_name_ci_key"),  # SD-87 -> errors.name
            models.CheckConstraint(condition=_not_blank("name"), name="content_tier_name_not_blank"),
            models.CheckConstraint(
                condition=_at_most("description", 1000), name="content_tier_description_cap"
            ),
            models.CheckConstraint(condition=_order_range(), name="content_tier_order_range"),
            models.CheckConstraint(condition=Q(version__gte=1), name="content_tier_version_positive"),
        ]

    def __str__(self) -> str:
        return self.name


class Sponsor(models.Model):
    tier = models.ForeignKey(SponsorTier, on_delete=models.PROTECT, related_name="sponsors", db_index=False)
    name = models.CharField(max_length=200)
    website_url = models.CharField(max_length=500, null=True, blank=True)  # noqa: DJ001  (NULL = no website)
    display_order = models.IntegerField(default=0, db_default=0)
    is_active = models.BooleanField(default=False, db_default=False)  # CS-10: draft first
    version = models.IntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        indexes = [models.Index(fields=["tier"], name="content_sponsor_tier_idx")]
        constraints = [
            models.UniqueConstraint(Lower("name"), name="content_sponsor_name_ci_key"),
            models.CheckConstraint(condition=_not_blank("name"), name="content_sponsor_name_not_blank"),
            models.CheckConstraint(
                condition=Q(website_url__isnull=True) | Q(website_url__startswith="https://"),
                name="content_sponsor_url_https",
            ),
            models.CheckConstraint(condition=_order_range(), name="content_sponsor_order_range"),
            models.CheckConstraint(condition=Q(version__gte=1), name="content_sponsor_version_positive"),
        ]

    def __str__(self) -> str:
        return self.name


class Speaker(models.Model):
    kind = models.CharField(max_length=8, choices=SpeakerKind.choices)
    name = models.CharField(max_length=200)
    title = models.CharField(max_length=200, blank=True, default="", db_default="")
    organisation = models.CharField(max_length=200, blank=True, default="", db_default="")
    biography = models.TextField(blank=True, default="", db_default="")  # Markdown source (OQ-1, SD-112)
    session_title = models.CharField(max_length=200, blank=True, default="", db_default="")
    event = models.ForeignKey(
        "events.RegisterableEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    session_time = models.DateTimeField(null=True, blank=True)
    display_order = models.IntegerField(default=0, db_default=0)
    is_active = models.BooleanField(default=False, db_default=False)  # CS-10
    version = models.IntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        indexes = [models.Index(fields=["event"], name="content_speaker_event_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=SpeakerKind.values), name="content_speaker_kind_valid"
            ),
            models.CheckConstraint(condition=_not_blank("name"), name="content_speaker_name_not_blank"),
            models.CheckConstraint(condition=_at_most("biography", 5000), name="content_speaker_bio_cap"),
            models.CheckConstraint(condition=_order_range(), name="content_speaker_order_range"),
            models.CheckConstraint(condition=Q(version__gte=1), name="content_speaker_version_positive"),
        ]

    def __str__(self) -> str:
        return self.name


class FaqEntry(models.Model):
    question = models.CharField(max_length=300)
    answer = models.TextField()  # Markdown source (OQ-1, SD-112)
    # A JSON list of 0 to 30 strings (CS-15). A published entry needs at least one: the CHECK
    # `content_faq_keywords_shape` is created by RunSQL in 0001 (it is not a model constraint).
    keywords = models.JSONField(default=list, db_default=Value([], output_field=models.JSONField()))
    category = models.CharField(max_length=60, blank=True, default="", db_default="")
    display_order = models.IntegerField(default=0, db_default=0)
    is_published = models.BooleanField(default=False, db_default=False)  # CS-10: draft first (FR-CNT-26)
    version = models.IntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(db_default=Now())
    updated_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(condition=_not_blank("question"), name="content_faq_question_not_blank"),
            models.CheckConstraint(
                condition=_not_blank("answer") & _at_most("answer", 5000), name="content_faq_answer_bounds"
            ),
            models.CheckConstraint(condition=_order_range(), name="content_faq_order_range"),
            models.CheckConstraint(condition=Q(version__gte=1), name="content_faq_version_positive"),
        ]

    def __str__(self) -> str:
        return self.question


class ContentImage(models.Model):
    """One stored image (CS-2). Immutable: a replacement deletes the row and inserts a new one."""

    sponsor = models.ForeignKey(
        Sponsor, null=True, blank=True, on_delete=models.PROTECT, related_name="images", db_index=False
    )
    speaker = models.ForeignKey(
        Speaker, null=True, blank=True, on_delete=models.PROTECT, related_name="images", db_index=False
    )
    name = models.CharField(max_length=40)  # generated: 32 hex digits and the extension (FR-DATA-23)
    content_type = models.CharField(max_length=10)
    byte_size = models.IntegerField()
    width = models.IntegerField()
    height = models.IntegerField()
    sha256 = models.CharField(max_length=64)
    data = models.BinaryField()
    created_at = models.DateTimeField(db_default=Now())

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(sponsor__isnull=False) & Q(speaker__isnull=True))
                | (Q(sponsor__isnull=True) & Q(speaker__isnull=False)),
                name="content_image_one_owner",
            ),
            models.UniqueConstraint(
                fields=["sponsor"], name="content_image_sponsor_key"
            ),  # NULLs are distinct
            models.UniqueConstraint(fields=["speaker"], name="content_image_speaker_key"),
            models.UniqueConstraint(fields=["name"], name="content_image_name_key"),
            models.CheckConstraint(
                condition=Q(name__regex=IMAGE_NAME_PATTERN), name="content_image_name_format"
            ),
            models.CheckConstraint(
                condition=(Q(content_type="image/png") & Q(name__endswith=".png"))
                | (Q(content_type="image/jpeg") & Q(name__endswith=".jpg")),
                name="content_image_type_matches",
            ),
            models.CheckConstraint(
                condition=Q(byte_size__range=(1, MAX_IMAGE_BYTES))
                & Q(byte_size=Func("data", function="octet_length", output_field=models.IntegerField())),
                name="content_image_size",
            ),
            models.CheckConstraint(
                condition=Q(width__range=(1, MAX_IMAGE_SIDE), height__range=(1, MAX_IMAGE_SIDE)),
                name="content_image_dimensions",
            ),
            models.CheckConstraint(
                condition=Q(sha256__regex=r"^[0-9a-f]{64}$"), name="content_image_sha_format"
            ),
        ]

    def __str__(self) -> str:
        return self.name


# --- Announcements (slice 4.7b1; plan docs/phase-4/4.7b1-ANNOUNCEMENTS-CP0-PLAN.md AN-1 to AN-19) -----------

ANNOUNCEMENT_REF_PREFIX = "AN-"
ANNOUNCEMENT_REF_PATTERN = r"^AN-[0-9A-HJKMNP-TV-Z]{8}$"
MAX_ANNOUNCEMENT_TITLE = 150
MAX_ANNOUNCEMENT_BODY = 5000
MAX_PUBLISH_AHEAD_DAYS = 90  # AN-19
MAX_EXPIRY_DAYS = 180  # AN-19: after the publication time
MAX_OPEN_ANNOUNCEMENTS = 200  # AN-19: non-terminal announcements
MAX_PINNED_ANNOUNCEMENTS = 10  # AN-19


class AnnouncementSeverity(models.TextChoices):
    INFO = "INFO"
    IMPORTANT = "IMPORTANT"
    URGENT = "URGENT"


class DispatchState(models.TextChoices):
    FANNING_OUT = "FANNING_OUT"
    QUEUED = "QUEUED"
    CANCELLED = "CANCELLED"


class DispatchAudience(models.TextChoices):
    ALL_PARTICIPANTS = "ALL_PARTICIPANTS"
    EVENT_CONFIRMED = "EVENT_CONFIRMED"  # 4.7b2 (FR-CNT-9)


class Announcement(models.Model):
    """One announcement (FR-CNT-7; SRS 16.2). The state is derived, never stored (AN-3): DRAFT (no
    `published_at`), SCHEDULED (in the future), LIVE, EXPIRED (`expires_at` passed) or UNPUBLISHED (terminal).
    There is no DELETE: the audit trail and the dispatch need the row. Triggers (migration 0002) make
    `ref`, `created_by` and `created_at` immutable, freeze an unpublished row, keep `email_dispatch` and
    `event` fixed once a dispatch exists, and require each update to raise `version` by one."""

    ref = models.CharField(max_length=11)
    title = models.CharField(max_length=MAX_ANNOUNCEMENT_TITLE)
    body = models.TextField()  # Markdown source (AN-6; SD-112 (1))
    severity = models.CharField(max_length=9, choices=AnnouncementSeverity.choices)
    event = models.ForeignKey(
        "events.RegisterableEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    published_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    is_pinned = models.BooleanField()
    email_dispatch = models.BooleanField()
    email_acknowledged_at = models.DateTimeField(null=True, blank=True)  # AN-7
    unpublished_at = models.DateTimeField(null=True, blank=True)
    unpublished_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
    )
    unpublish_reason = models.TextField(null=True, blank=True)  # noqa: DJ001  (NULL = never unpublished)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    created_at = models.DateTimeField(db_default=Now())
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+", db_index=False
    )
    updated_at = models.DateTimeField(db_default=Now())
    version = models.IntegerField()

    class Meta:
        indexes = [
            models.Index(
                models.F("is_pinned").desc(),
                models.F("published_at").desc(),
                models.F("id").desc(),
                name="content_ann_active_idx",
                condition=Q(unpublished_at__isnull=True, published_at__isnull=False),
            ),
            models.Index(
                fields=["published_at", "id"],
                name="content_ann_due_email_idx",
                condition=Q(email_dispatch=True, unpublished_at__isnull=True),
            ),
            models.Index(fields=["event"], name="content_ann_event_idx", condition=Q(event__isnull=False)),
        ]
        constraints = [
            models.UniqueConstraint(fields=["ref"], name="content_ann_ref_key"),
            models.CheckConstraint(
                condition=Q(ref__regex=ANNOUNCEMENT_REF_PATTERN), name="content_ann_ref_format"
            ),
            models.CheckConstraint(
                condition=Q(GreaterThanOrEqual(Length(Trim("title")), 2))
                & Q(LessThanOrEqual(Length("title"), MAX_ANNOUNCEMENT_TITLE))
                & ~Q(title__contains="=?")
                & Q(GreaterThanOrEqual(Length("body"), 1))
                & Q(LessThanOrEqual(Length("body"), MAX_ANNOUNCEMENT_BODY)),
                name="content_ann_text",
            ),
            models.CheckConstraint(
                condition=Q(severity__in=AnnouncementSeverity.values), name="content_ann_severity"
            ),
            # A draft may carry an expiry (the service bounds it); a published row's expiry follows its start.
            models.CheckConstraint(
                condition=Q(expires_at__isnull=True)
                | (Q(published_at__isnull=False) & Q(expires_at__gt=models.F("published_at")))
                | Q(published_at__isnull=True),
                name="content_ann_window",
            ),
            models.CheckConstraint(
                condition=Q(email_dispatch=False) | Q(email_acknowledged_at__isnull=False),
                name="content_ann_email_ack",
            ),
            # 4.7b2: composite-FK target for AnnouncementDispatch (V-5); `content_ann_email_scope_4_7b1` gone.
            models.UniqueConstraint(fields=["id", "event"], name="content_ann_id_event_key"),
            models.CheckConstraint(
                condition=(
                    Q(unpublished_at__isnull=True, unpublished_by__isnull=True, unpublish_reason__isnull=True)
                    | (
                        Q(
                            unpublished_at__isnull=False,
                            unpublished_by__isnull=False,
                            unpublish_reason__isnull=False,
                            published_at__isnull=False,
                        )
                        & ~Q(Exact(Trim("unpublish_reason"), ""))
                    )
                ),
                name="content_ann_unpublish_shape",
            ),
            models.CheckConstraint(condition=Q(version__gte=1), name="content_ann_version_positive"),
        ]

    def __str__(self) -> str:
        return self.ref


class AnnouncementDispatch(models.Model):
    """The one email dispatch of an announcement (AN-8, AN-9, AN-13). The snapshot (`title`, `body`,
    `severity`), the audience, the rate and the correlation id are fixed when it starts; every recipient
    gets this text, whatever is edited later. Triggers allow only the forward state edges FANNING_OUT to
    QUEUED or CANCELLED and QUEUED to CANCELLED, counters that never decrease, and no DELETE."""

    announcement = models.ForeignKey(Announcement, on_delete=models.PROTECT, related_name="+", db_index=False)
    correlation_id = models.UUIDField()
    title = models.CharField(max_length=MAX_ANNOUNCEMENT_TITLE)
    body = models.TextField()
    severity = models.CharField(max_length=9)
    audience = models.CharField(max_length=20, choices=DispatchAudience.choices)
    # 4.7b2 (V-5): the audience's event snapshot (`content_dispatch_event_fk` binds it to Announcement).
    event = models.ForeignKey(
        "events.RegisterableEvent",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        db_index=False,
        db_constraint=False,
    )
    rate_per_minute = models.IntegerField()
    state = models.CharField(max_length=12, choices=DispatchState.choices)
    cursor_account_id = models.BigIntegerField(null=True, blank=True)
    queued_count = models.IntegerField()
    suppressed_count = models.IntegerField()
    started_at = models.DateTimeField()
    fanned_out_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["announcement"], name="content_dispatch_announcement_key"),
            models.UniqueConstraint(fields=["correlation_id"], name="content_dispatch_correlation_key"),
            models.CheckConstraint(
                condition=Q(audience__in=DispatchAudience.values)
                & Q(rate_per_minute__gte=1, rate_per_minute__lte=100)
                & Q(queued_count__gte=0, suppressed_count__gte=0)
                & Q(severity__in=AnnouncementSeverity.values)
                & Q(state__in=DispatchState.values)
                & (~Q(state=DispatchState.QUEUED) | Q(fanned_out_at__isnull=False))
                & (
                    Q(state=DispatchState.CANCELLED, cancelled_at__isnull=False)
                    | (~Q(state=DispatchState.CANCELLED) & Q(cancelled_at__isnull=True))
                ),
                name="content_dispatch_shape",
            ),
            models.CheckConstraint(
                condition=(
                    Q(audience=DispatchAudience.ALL_PARTICIPANTS, event__isnull=True)
                    | Q(audience=DispatchAudience.EVENT_CONFIRMED, event__isnull=False)
                ),
                name="content_dispatch_audience_event",
            ),
        ]

    def __str__(self) -> str:
        return f"dispatch of announcement {self.announcement_id}"
