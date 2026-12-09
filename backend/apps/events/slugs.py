"""Event slugs (FR-DATA-1, FR-API-19; plan §3.8; E-16).

Format `^[a-z0-9]+(-[a-z0-9]+)*$`, at most 80 characters, unique. Free while the event has never been
published. Once `first_published_at` is set a change needs `confirm_slug_change` and a reason, and the refusal
text is the FR-API-19 warning. A retired published slug is reserved in `EventSlugAlias` for its event: no
other event may claim it. One `UNIQUE` constraint cannot span two tables, so claims run under the transaction
advisory lock `events.slug_claim` (G0, taken by the caller via `locks.advisory`).
"""

from __future__ import annotations

import re
from typing import Any

from apps.accounts.models import Account
from apps.festival.registry import ValueProblems

from .models import MAX_SLUG_LENGTH, SLUG_PATTERN, EventSlugAlias, RegisterableEvent

_FORMAT = re.compile(SLUG_PATTERN)
SLUG_FORMAT_MESSAGE = (
    "Use lower-case letters and digits, separated by single hyphens (for example open-quiz)."
)
SLUG_TAKEN = "That slug is already in use."
SLUG_RESERVED = "That slug belongs to another event that used it before. Choose another."
# FR-API-19: shown to the Admin before a published slug changes.
SLUG_WARNING = (
    "This event has been published. Changing its slug breaks the link that the public site uses to attach "
    "editorial content (the event's name, hook and illustration) to it. Confirm the slug change to continue."
)
CONFIRM_REASON_MESSAGE = "A reason is required to change the slug of a published event."


def parse(path: str, raw: Any) -> str:
    if not isinstance(raw, str):
        raise ValueProblems({path: "Must be text."})
    if not raw or len(raw) > MAX_SLUG_LENGTH:
        raise ValueProblems({path: f"Must be 1 to {MAX_SLUG_LENGTH} characters."})
    if not _FORMAT.fullmatch(raw):
        raise ValueProblems({path: SLUG_FORMAT_MESSAGE})
    return raw


def availability_problem(slug: str, *, event_id: int | None) -> str | None:
    """Why `slug` cannot be claimed by this event (None = free), judged under the `slug_claim` lock: another
    event's current slug, or an alias of another event. An event may take back one of its own aliases."""
    taken = RegisterableEvent.objects.filter(slug=slug)
    if event_id is not None:
        taken = taken.exclude(pk=event_id)
    if taken.exists():
        return SLUG_TAKEN
    alias = EventSlugAlias.objects.filter(slug=slug).first()
    if alias is not None and alias.event_id != event_id:
        return SLUG_RESERVED
    return None


def retire(event: RegisterableEvent, old_slug: str, *, actor: Account) -> None:
    """Reserve `old_slug` for `event` (a confirmed change of a published slug). `INSERT ... ON CONFLICT DO
    NOTHING`: the alias table is append-only, so retiring a reclaimed slug again leaves its row in place. The
    row is read back and must belong to this event: under the `slug_claim` lock another event's alias cannot
    be there, so a mismatch is a bug, never a silent success."""
    EventSlugAlias.objects.bulk_create(
        [EventSlugAlias(event=event, slug=old_slug, retired_by=actor)], ignore_conflicts=True
    )
    alias = EventSlugAlias.objects.get(slug=old_slug)
    if alias.event_id != event.pk:
        raise RuntimeError("A retired slug is reserved for another event.")
