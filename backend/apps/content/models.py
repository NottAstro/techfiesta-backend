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

from django.db import models
from django.db.models import Func, Q, Value
from django.db.models.functions import Length, Lower, Now, Trim
from django.db.models.lookups import Exact, LessThanOrEqual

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
