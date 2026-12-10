"""The constraint-name -> field map for a concurrent duplicate or a violated invariant (plan §6.5, SD-87).

Matched by constraint name only, never by message text. Anything else is re-raised (a 500), so an unrelated
database fault is never reported as a field error."""

from __future__ import annotations

from collections.abc import Callable

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name

from . import slugs, validation

FIELD_BY_CONSTRAINT: dict[str, tuple[str, str]] = {
    "events_event_slug_key": ("slug", slugs.SLUG_TAKEN),
    "events_alias_slug_key": ("slug", slugs.SLUG_RESERVED),
    "events_exhibit_slug_key": ("slug", slugs.SLUG_TAKEN),
    "events_assign_live_key": ("account_id", "This account is already assigned to the event."),
    "events_option_event_title_ci_unique": ("options", "Option titles must be different, ignoring case."),
    "events_event_capacity_respected": (
        "capacity_limit",
        "Capacity cannot go below the places taken or reserved. To stop sign-ups, close registration.",
    ),
    # CP-6 (grants): the exclusion constraint added by `access.0002`; mapped here so one table serves both.
    "access_grant_one_live_per_scope": ("permission", "This account already holds this permission."),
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
