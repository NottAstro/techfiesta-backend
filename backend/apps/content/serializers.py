"""Admin payloads of the content API (plan §6.1; CS-6). Public payloads are in `public.py`.

Every response body is built by one function from reads inside the caller's `read_snapshot()`, so a body never
mixes two states. Images are described without reading their bytes. Timestamps are ISO 8601 in Asia/Kolkata
(FR-API-8).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from django.utils import timezone

from apps.events.models import RegisterableEvent

from .models import ContentImage, FaqEntry, Speaker, Sponsor, SponsorTier
from .public import ADMIN_IMAGE_URL


def local_iso(moment) -> str | None:
    return None if moment is None else timezone.localtime(moment).isoformat()


def image_map(column: str, owner_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
    """The stored image of each owner as the Admin sees it (no bytes read)."""
    rows = ContentImage.objects.filter(**{f"{column}_id__in": list(owner_ids)}).values(
        f"{column}_id", "name", "content_type", "byte_size", "width", "height", "created_at"
    )
    return {
        row[f"{column}_id"]: {
            "name": row["name"],
            "url": f"{ADMIN_IMAGE_URL}{row['name']}",
            "content_type": row["content_type"],
            "byte_size": row["byte_size"],
            "width": row["width"],
            "height": row["height"],
            "uploaded_at": local_iso(row["created_at"]),
        }
        for row in rows
    }


def tier_payload(tier: SponsorTier, sponsor_count: int) -> dict[str, Any]:
    return {
        "id": tier.pk,
        "name": tier.name,
        "description": tier.description,
        "display_order": tier.display_order,
        "sponsor_count": sponsor_count,
        "version": tier.version,
        "created_at": local_iso(tier.created_at),
        "updated_at": local_iso(tier.updated_at),
    }


def sponsor_payload(
    sponsor: Sponsor, logo: dict[str, Any] | None, tier_names: dict[int, str] | None = None
) -> dict[str, Any]:
    tier_name = (tier_names or {}).get(sponsor.tier_id)
    if tier_name is None:
        tier_name = SponsorTier.objects.filter(pk=sponsor.tier_id).values_list("name", flat=True).first()
    return {
        "id": sponsor.pk,
        "name": sponsor.name,
        "tier": {"id": sponsor.tier_id, "name": tier_name},
        "website_url": sponsor.website_url,
        "display_order": sponsor.display_order,
        "is_active": sponsor.is_active,
        "logo": logo,
        "version": sponsor.version,
        "created_at": local_iso(sponsor.created_at),
        "updated_at": local_iso(sponsor.updated_at),
    }


def speaker_payload(
    speaker: Speaker, photo: dict[str, Any] | None, events: dict[int, dict[str, Any]] | None = None
) -> dict[str, Any]:
    event = None
    if speaker.event_id is not None:
        found = (events or {}).get(speaker.event_id)
        if found is None:
            found = (
                RegisterableEvent.objects.filter(pk=speaker.event_id)
                .values("pk", "slug", "title", "archived_at")
                .first()
            )
        if found is not None:
            event = {
                "id": found["pk"],
                "slug": found["slug"],
                "title": found["title"],
                "archived": found["archived_at"] is not None,
            }
    return {
        "id": speaker.pk,
        "kind": speaker.kind,
        "name": speaker.name,
        "title": speaker.title,
        "organisation": speaker.organisation,
        "biography": speaker.biography,
        "event": event,
        "session_title": speaker.session_title,
        "session_time": local_iso(speaker.session_time),
        "display_order": speaker.display_order,
        "is_active": speaker.is_active,
        "photo": photo,
        "version": speaker.version,
        "created_at": local_iso(speaker.created_at),
        "updated_at": local_iso(speaker.updated_at),
    }


def faq_payload(entry: FaqEntry) -> dict[str, Any]:
    return {
        "id": entry.pk,
        "question": entry.question,
        "answer": entry.answer,
        "keywords": list(entry.keywords),
        "category": entry.category,
        "display_order": entry.display_order,
        "is_published": entry.is_published,
        "version": entry.version,
        "created_at": local_iso(entry.created_at),
        "updated_at": local_iso(entry.updated_at),
    }


def sponsors_payloads(rows: list[Sponsor]) -> list[dict[str, Any]]:
    logos = image_map("sponsor", (s.pk for s in rows))
    names = dict(SponsorTier.objects.filter(pk__in={s.tier_id for s in rows}).values_list("pk", "name"))
    return [sponsor_payload(s, logos.get(s.pk), names) for s in rows]


def speakers_payloads(rows: list[Speaker]) -> list[dict[str, Any]]:
    photos = image_map("speaker", (s.pk for s in rows))
    event_ids = {s.event_id for s in rows if s.event_id is not None}
    events = {
        e["pk"]: e
        for e in RegisterableEvent.objects.filter(pk__in=event_ids).values(
            "pk", "slug", "title", "archived_at"
        )
    }
    return [speaker_payload(s, photos.get(s.pk), events) for s in rows]
