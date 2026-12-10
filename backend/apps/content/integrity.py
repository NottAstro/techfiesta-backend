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
