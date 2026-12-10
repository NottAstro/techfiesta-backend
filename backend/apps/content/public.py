"""The anonymous reads of sponsors, speakers, the FAQ and images (plan §6.2, §5.2; CS-4, CS-6, CS-10, CS-12).

Every function runs inside the caller's `read_snapshot()` (`core.public_content`), so a body is one committed
state. Only active sponsors and speakers and published entries appear; tiers with no active sponsor are left
out. No payload carries an internal id, a timestamp, a `version` or a `display_order` (review Low): lists are
ordered, and images are addressed by their random generated name. A speaker's event link, `session_title` and
`session_time` are shown only while the linked event is publicly visible (`events.public`)."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.db.models import Q, QuerySet
from django.utils import timezone

from apps.core.public_content import PublicFile
from apps.events import slugs
from apps.events.models import RegisterableEvent
from apps.events.public import publicly_visible, resolve_public_slug
from apps.festival.registry import ValueProblems

from .models import ContentImage, FaqEntry, Speaker, SpeakerKind, Sponsor, SponsorTier

IMAGE_URL = "/api/content/images/"
ADMIN_IMAGE_URL = "/api/admin/content/images/"
IMAGE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; sandbox",
    "Cross-Origin-Resource-Policy": "cross-origin",
}


def after_tiers_read() -> None:
    """Called between the tier read and the sponsor read of `sponsors_payload`. A no-op; the race test
    replaces it to commit a change in between (race 7: the body must still be one committed state)."""


def image_headers(name: str) -> dict[str, str]:
    """CS-4: nosniff, a sandboxing CSP, cross-origin embedding allowed, shown inline under its generated
    name."""
    return {**IMAGE_HEADERS, "Content-Disposition": f'inline; filename="{name}"'}


def _logos(column: str, owner_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """The image of each owner, without reading its bytes."""
    rows = ContentImage.objects.filter(**{f"{column}_id__in": list(owner_ids)}).values(
        f"{column}_id", "name", "width", "height"
    )
    return {row[f"{column}_id"]: row for row in rows}


def _image(row: dict[str, Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return {"url": f"{IMAGE_URL}{row['name']}", "width": row["width"], "height": row["height"]}


# --- sponsors (FR-CNT-19, AT-CNT-08) --------------------------------------------------------------


def sponsors_payload() -> dict[str, Any]:
    tiers = list(
        SponsorTier.objects.order_by("display_order", "name", "id").values("pk", "name", "description")
    )
    after_tiers_read()
    sponsors = list(
        Sponsor.objects.filter(is_active=True)
        .order_by("display_order", "name", "id")
        .values("pk", "tier_id", "name", "website_url")
    )
    logos = _logos("sponsor", (s["pk"] for s in sponsors))
    by_tier: dict[int, list[dict[str, Any]]] = {}
    for sponsor in sponsors:
        by_tier.setdefault(sponsor["tier_id"], []).append(
            {
                "name": sponsor["name"],
                "website_url": sponsor["website_url"],
                "logo": _image(logos.get(sponsor["pk"])),
            }
        )
    return {
        "tiers": [
            {"name": tier["name"], "description": tier["description"], "sponsors": by_tier[tier["pk"]]}
            for tier in tiers
            if tier["pk"] in by_tier  # a tier with no active sponsor is left out
        ]
    }


# --- speakers (FR-CNT-21, FR-CNT-22) --------------------------------------------------------------


def speakers_queryset(*, kind: str | None, event_slug: str | None) -> QuerySet[Speaker]:
    """Active speakers, in display order. A hidden or unknown `event_slug` gives an empty list."""
    rows = Speaker.objects.filter(is_active=True)
    if kind is not None:
        rows = rows.filter(kind=kind)
    if event_slug is not None:
        event = resolve_public_slug(event_slug)
        rows = rows.none() if event is None else rows.filter(event_id=event.pk)
    return rows.order_by("display_order", "name", "id")


def speaker_rows(speakers: list[Speaker]) -> list[dict[str, Any]]:
    event_ids = {s.event_id for s in speakers if s.event_id is not None}
    visible = {
        event["pk"]: event
        for event in publicly_visible(RegisterableEvent.objects.filter(pk__in=event_ids)).values(
            "pk", "slug", "title"
        )
    }
    photos = _logos("speaker", (s.pk for s in speakers))
    rows = []
    for speaker in speakers:
        # A link to an event that is not public is shown as no link, with no session either (review Low).
        hidden = speaker.event_id is not None and speaker.event_id not in visible
        event = visible.get(speaker.event_id)
        rows.append(
            {
                "kind": speaker.kind,
                "name": speaker.name,
                "title": speaker.title,
                "organisation": speaker.organisation,
                "biography": speaker.biography,
                "photo": _image(photos.get(speaker.pk)),
                "event": None if event is None else {"slug": event["slug"], "title": event["title"]},
                "session_title": None if hidden or not speaker.session_title else speaker.session_title,
                "session_time": _local_iso(None if hidden else speaker.session_time),
            }
        )
    return rows


def _local_iso(moment) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


# --- FAQ (FR-CNT-25, AT-CNT-09) -------------------------------------------------------------------


def faq_queryset(*, category: str | None) -> QuerySet[FaqEntry]:
    rows = FaqEntry.objects.filter(is_published=True)
    if category is not None:
        rows = rows.filter(category__iexact=category)
    return rows.order_by("display_order", "id")


def faq_rows(entries: list[FaqEntry]) -> list[dict[str, Any]]:
    return [
        {
            "question": e.question,
            "answer": e.answer,
            "keywords": list(e.keywords),
            "category": e.category,
        }
        for e in entries
    ]


# --- images (CS-4) --------------------------------------------------------------------------------


def image_file(name: str, *, public: bool) -> PublicFile | None:
    """The image `name`: for the public route only while its owner is active; for the Admin route any stored
    image. Reads the validator and type first; the bytes are read by `load`, only when a body is sent."""
    rows = ContentImage.objects.filter(name=name)
    if public:
        rows = rows.filter(Q(sponsor__is_active=True) | Q(speaker__is_active=True))
    head = rows.values("content_type", "sha256").first()
    if head is None:
        return None

    def load() -> bytes:
        return bytes(ContentImage.objects.filter(name=name).values_list("data", flat=True).get())

    return PublicFile(
        content_type=head["content_type"],
        etag=head["sha256"][:32],
        load=load,
        headers=image_headers(name),
    )


def parse_event_filter(raw: str | None) -> str | None:
    """`?event=`: a slug in the 4.3 pattern, else `ValueProblems` (400 `errors.event`)."""
    if raw is None:
        return None
    return slugs.parse("event", raw)


def parse_kind_filter(raw: str | None) -> str | None:
    if raw is None:
        return None
    if raw not in SpeakerKind.values:
        raise ValueProblems({"kind": f"Must be one of: {', '.join(SpeakerKind.values)}."})
    return raw
