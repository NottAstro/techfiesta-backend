"""The Admin-maintained lists: campuses and event categories (4.1 S-10, TB-36, DP-11, DP-16; FR-CFG-12/13).

One implementation for both models. There is no delete (DP-16): an entry is deactivated. There is no version
column (S-10): the edited row is locked `FOR NO KEY UPDATE` (S-6, level G6) and both writes are audited with
before and after values, the acting Admin and the reason, so the last writer wins visibly. A change of nothing
is refused. A duplicate name (ignoring case) is refused on `name`, including one that loses a race, matched by
constraint name (SD-87 pattern). Editing a list never bumps the settings version (DP-11).

Each operation is one transaction; the actor is re-read without a lock after the row lock (AUD-30).
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from typing import Any

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from . import registry
from .models import Campus, EventCategory

MAX_DISPLAY_ORDER = 100_000
MAX_REASON_LENGTH = 2000
NAME_TAKEN = "That name is already in use."
ENTITY = {Campus: "campus", EventCategory: "event_category"}
NAME_CONSTRAINT = {
    Campus: "festival_campus_name_ci_unique",
    EventCategory: "festival_eventcategory_name_ci_unique",
}
EDITABLE = ("name", "display_order", "is_active")


class CatalogueError(Exception):
    """Base class for refusals of a list change."""


class CatalogueValidationError(CatalogueError):
    def __init__(self, errors: Mapping[str, str] | None = None, message: str = "The change is invalid."):
        super().__init__(message)
        self.message = message
        self.errors = dict(errors or {})


class NoCatalogueChange(CatalogueValidationError):
    def __init__(self) -> None:
        super().__init__({}, "The request changes nothing.")


class CatalogueNotFound(CatalogueError):
    """No entry has that id (404)."""


def _parse(changes: Mapping[str, Any], reason: Any, *, creating: bool) -> dict[str, Any]:
    errors: dict[str, str] = {}
    parsed: dict[str, Any] = {}
    for field, value in changes.items():
        if field == "name":
            try:
                parsed[field] = registry.clean_text("name", value, max_length=registry.NAME_MAX_LENGTH)
            except registry.ValueProblems as problem:
                errors.update(problem.errors)
        elif field == "display_order":
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_DISPLAY_ORDER:
                errors[field] = f"Must be a whole number from 0 to {MAX_DISPLAY_ORDER}."
            else:
                parsed[field] = value
        elif field == "is_active" and not creating:
            if not isinstance(value, bool):
                errors[field] = "Must be true or false."
            else:
                parsed[field] = value
        else:
            errors[field] = "Not an editable field."
    if creating and "name" not in changes:
        errors["name"] = "A name is required."
    if not isinstance(reason, str) or not reason.strip():
        errors["reason"] = "A reason is required."
    elif len(reason) > MAX_REASON_LENGTH:
        errors["reason"] = f"At most {MAX_REASON_LENGTH} characters."
    if errors:
        raise CatalogueValidationError(errors)
    return parsed


CAMPUS_OTHER_RESERVED = "“Other” is always offered on its own; choose another name."


def _refuse_reserved(model, parsed: Mapping[str, Any]) -> None:
    """OD-14 (owner, 2026-12-10): the sign-up form always offers "Other" beside the campus list, with a box
    for the campus name, so no campus may be called "Other" (any case). Event categories are not affected."""
    if model is Campus and "name" in parsed and parsed["name"].casefold() == "other":
        raise CatalogueValidationError({"name": CAMPUS_OTHER_RESERVED})


def _values(entry) -> dict[str, Any]:
    return {field: getattr(entry, field) for field in EDITABLE}


def _name_taken(model, name: str, *, excluding: int | None = None) -> bool:
    found = model.objects.filter(name__iexact=name)
    return (found.exclude(pk=excluding) if excluding else found).exists()


def _save_unique(model, save) -> None:
    """Run `save` in a savepoint; a lost duplicate race is the same refusal as the pre-check (SD-87)."""
    try:
        with transaction.atomic():
            save()
    except IntegrityError as exc:
        if constraint_name(exc) != NAME_CONSTRAINT[model]:
            raise  # an unrelated database fault is not reported as a duplicate
        raise CatalogueValidationError({"name": NAME_TAKEN}) from exc


def _record(model, entry, *, actor, operation, changes, reason, correlation_id, source_address) -> None:
    status = {}
    if any(change["field"] == "is_active" for change in changes) and operation == "update":
        status = {
            "previous_status": "inactive" if entry.is_active else "active",
            "new_status": "active" if entry.is_active else "inactive",
        }
    audit.record(
        AuditAction.CONFIG_CHANGED,
        actor=actor,
        correlation_id=correlation_id,
        target=(ENTITY[model], str(entry.pk)),
        reason=reason,
        source_address=source_address,
        metadata={"entity": ENTITY[model], "operation": operation, "changes": changes},
        **status,
    )


def _only_catalogue(model) -> None:
    """The generic service writes the two Admin-maintained lists and nothing else (never an Account)."""
    if model not in ENTITY:
        raise TypeError(f"{model!r} is not an Admin-maintained list")


def create_entry(
    model,
    *,
    name: Any,
    display_order: Any = 0,
    reason: str,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
):
    _only_catalogue(model)
    parsed = _parse({"name": name, "display_order": display_order}, reason, creating=True)
    _refuse_reserved(model, parsed)
    if not isinstance(actor, Account) or actor.pk is None:
        raise CatalogueValidationError({}, "The change must be made by a saved account.")
    with transaction.atomic():
        actor = current_actor(actor.pk, roles={Role.ADMIN})  # AUD-30: as stored now
        if _name_taken(model, parsed["name"]):
            raise CatalogueValidationError({"name": NAME_TAKEN})
        entry = model(name=parsed["name"], display_order=parsed["display_order"])
        _save_unique(model, entry.save)
        entry.refresh_from_db()
        changes = [{"field": f, "before": None, "after": getattr(entry, f)} for f in EDITABLE]
        _record(
            model,
            entry,
            actor=actor,
            operation="create",
            changes=changes,
            reason=reason,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    return entry


def update_entry(
    model,
    pk: int,
    *,
    changes: Mapping[str, Any],
    reason: str,
    actor: Account,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
):
    _only_catalogue(model)
    parsed = _parse(changes, reason, creating=False)
    _refuse_reserved(model, parsed)
    if not isinstance(actor, Account) or actor.pk is None:
        raise CatalogueValidationError({}, "The change must be made by a saved account.")
    with transaction.atomic():
        entry = (
            model.objects.select_for_update(no_key=True).filter(pk=pk).first()
        )  # G6: one row, no other lock
        if entry is None:
            raise CatalogueNotFound
        actor = current_actor(actor.pk, roles={Role.ADMIN})
        before = _values(entry)
        changed = [f for f in EDITABLE if f in parsed and parsed[f] != before[f]]
        if not changed:
            raise NoCatalogueChange
        if "name" in changed and _name_taken(model, parsed["name"], excluding=entry.pk):
            raise CatalogueValidationError({"name": NAME_TAKEN})
        for field in changed:
            setattr(entry, field, parsed[field])
        _save_unique(model, lambda: entry.save(update_fields=[*changed, "updated_at"]))
        report = [{"field": f, "before": before[f], "after": parsed[f]} for f in changed]
        _record(
            model,
            entry,
            actor=actor,
            operation="update",
            changes=report,
            reason=reason,
            correlation_id=correlation_id,
            source_address=source_address,
        )
    entry.refresh_from_db()
    return entry
