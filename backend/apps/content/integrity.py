"""The constraint-name -> field map for a concurrent duplicate (plan §9, CS-17; SD-87).

Matched by constraint name only, never by message text. Anything else is re-raised (a 500), so an unrelated
database fault is never reported as a field error."""

from __future__ import annotations

from collections.abc import Callable

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.events import validation

FIELD_BY_CONSTRAINT: dict[str, tuple[str, str]] = {
    "content_tier_name_ci_key": ("name", "A sponsor tier with this name already exists."),
    "content_sponsor_name_ci_key": ("name", "A sponsor with this name already exists."),
    # 4.7b1: the announcement CHECKs that a service rule also covers; the database is the last layer
    # (AN-7, AN-8).
    "content_ann_email_scope_4_7b1": (
        "email_dispatch",
        "Email for event announcements is not available yet.",
    ),
    "content_ann_email_ack": (
        "acknowledge_email_irrevocable",
        "Confirm that email cannot be recalled once sent.",
    ),
    "content_ann_window": ("expires_at", "Must be after the publication time."),
    "content_ann_text": ("title", "The title or the body is outside its allowed length."),
}


def refusal_for(exc: IntegrityError):
    """The `ApiError` for a violated constraint that has a field, or None."""
    entry = FIELD_BY_CONSTRAINT.get(constraint_name(exc) or "")
    return validation.field_error(entry[0], entry[1]) if entry else None


def guarded[T](write: Callable[[], T]) -> T:
    """Run `write` in a savepoint; a violated mapped constraint becomes its field error, anything else is
    re-raised."""
    try:
        with transaction.atomic():
            return write()
    except IntegrityError as exc:
        refusal = refusal_for(exc)
        if refusal is None:
            raise
        raise refusal from exc
