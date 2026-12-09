"""Reads of the Admin-maintained lists (4.1 plan 6.1)."""

from __future__ import annotations

from django.db.models import QuerySet

from .models import Campus, EventCategory


def active_campuses() -> QuerySet[Campus]:
    """Campuses a participant may choose now: display order, name, then id (S-11)."""
    return Campus.objects.filter(is_active=True).order_by("display_order", "name", "id")


def active_categories() -> QuerySet[EventCategory]:
    """Categories an event may newly use (consumed by 4.3)."""
    return EventCategory.objects.filter(is_active=True).order_by("display_order", "name", "id")
