"""What the public may see of an event (4.2a CS-12; 4.2b reuses it).

An event is publicly visible once it is past DRAFT and is not archived (SRS §4.6; 4.3: only a DRAFT or a
PUBLISHED event can be archived, and an archived one leaves the public feed). A DRAFT event, and every
archived one, is invisible: nothing public may name it, link to it or reveal that it exists."""

from __future__ import annotations

from django.db.models import QuerySet

from .models import EventSlugAlias, EventState, RegisterableEvent


def publicly_visible(queryset: QuerySet[RegisterableEvent]) -> QuerySet[RegisterableEvent]:
    return queryset.exclude(state=EventState.DRAFT).filter(archived_at__isnull=True)


def resolve_public_slug(slug: str) -> RegisterableEvent | None:
    """The publicly visible event that has `slug` as its current slug, or else as a retired one (an alias,
    FR-API-19); None when the slug is unknown or the event is hidden, so the two cannot be told apart."""
    visible = publicly_visible(RegisterableEvent.objects.all())
    event = visible.filter(slug=slug).first()
    if event is not None:
        return event
    alias = EventSlugAlias.objects.filter(slug=slug).first()
    if alias is None:
        return None
    return visible.filter(pk=alias.event_id).first()
