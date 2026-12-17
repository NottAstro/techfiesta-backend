"""Saving, resetting, reading and previewing email template versions (4.7a plan §9, §10, §11; ET-9 to ET-12).

`save` and `reset` are each one transaction: the acting Admin is re-read under `FOR SHARE` first (ET-11, G1),
then plain reads, then the version insert (G12) decided by `UNIQUE (template_key, version)` (ET-10), then the
audit record. No row or advisory lock is taken on templates. A request names the version it edited: a stale
one is refused (`StaleVersion`), and so is the loser of a race, mapped by constraint name (SD-87 pattern). A
change of nothing is refused (SD-43). Everything commits together or not at all.

The *effective* text of a template, as the audit record shows it, is the stored state: the built-in text when
there is no version or the current version is a reset, otherwise the Admin's text. (At send time a version the
running release no longer accepts is also replaced by the built-in text, ET-13; `current` reports that as
`valid: false`.)
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from django.db import IntegrityError, transaction

from apps.accounts.integrity import constraint_name
from apps.accounts.models import Account, Role
from apps.accounts.services.actors import current_actor
from apps.audit import service as audit
from apps.audit.actions import AuditAction

from . import rendering
from .models import EmailTemplateVersion
from .templates import REGISTRY, TemplateSpec

VERSION_CONSTRAINT = "notif_tplv_key_version_key"
AUDIT_TARGET_TYPE = "email_template"
BUILT_IN, ADMIN, RESET = "BUILT_IN", "ADMIN", "RESET"
NO_CHANGE = "The request changes nothing."


class UnknownTemplate(LookupError):
    """No registered template has this key."""


class StaleVersion(Exception):
    """The request edited an older version than the current one (or lost a race for the next one)."""

    def __init__(self, current: int) -> None:
        super().__init__("stale template version")
        self.current = current


class Invalid(Exception):
    """The text is refused (`errors` by field), or the request changes nothing (no errors, a message)."""

    def __init__(self, errors: dict[str, str], message: str = "The request is invalid.") -> None:
        super().__init__(message)
        self.errors = errors
        self.message = message


@dataclass(frozen=True)
class State:
    """What the stored versions say a template is now."""

    version: int  # 0: never edited
    source: str
    subject: str
    body: str
    row: EmailTemplateVersion | None = field(default=None, compare=False)


def spec_for(key: str) -> TemplateSpec:
    spec = REGISTRY.get(key)
    if spec is None:
        raise UnknownTemplate(key)
    return spec


def latest(key: str) -> EmailTemplateVersion | None:
    """One plain read: the highest version of the template, or None (R5)."""
    return EmailTemplateVersion.objects.filter(template_key=key).order_by("-version").first()


def state_of(spec: TemplateSpec, row: EmailTemplateVersion | None) -> State:
    if row is None:
        return State(0, BUILT_IN, spec.subject, spec.body)
    if row.uses_default:
        return State(row.version, RESET, spec.subject, spec.body, row)
    return State(row.version, ADMIN, row.subject, row.body, row)


def current_state(key: str) -> State:
    spec = spec_for(key)
    return state_of(spec, latest(key))


def history(key: str):
    """The versions of one template, newest first (a queryset, for the paginator)."""
    spec_for(key)
    return (
        EmailTemplateVersion.objects.filter(template_key=key)
        .select_related("changed_by")
        .order_by("-version")
    )


def problems_of(spec: TemplateSpec, state: State) -> dict[str, str]:
    """Why this release would not use the current text (ET-13); empty for built-in and valid text."""
    if state.source != ADMIN:
        return {}
    return rendering.validate(spec, state.subject, state.body)


def checked(spec: TemplateSpec, subject, body) -> tuple[str, str]:
    """The text as it would be stored, or `Invalid` with every refusal: one check for a save and a preview."""
    errors = rendering.validate(spec, subject, body)
    if errors:
        raise Invalid(errors)
    stored_subject, stored_body, _ = rendering.normalise(subject, body)
    return stored_subject, stored_body


def preview(key: str, subject, body) -> dict[str, str]:
    """The text as it would look, with fixed sample values. It validates like a save, reads no provider, mints
    nothing and writes nothing (M-2). Raises `Invalid` with the same errors a save would give."""
    spec = spec_for(key)
    subject, body = checked(spec, subject, body)
    shown_subject, shown_body = spec.with_fixed_text(
        *rendering.sample_render(spec, subject, body), spec.fixed_sample
    )
    if spec.attachment_note:
        shown_body = f"{shown_body}\n\n[{spec.attachment_note}]"
    return {"subject": shown_subject, "body": shown_body}


def save(
    key: str,
    *,
    expected_version: int,
    subject,
    body,
    reason: str,
    actor_id: int,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> State:
    """Insert version n+1 holding the Admin's text."""
    return _write(
        key,
        expected_version=expected_version,
        subject=subject,
        body=body,
        uses_default=False,
        reason=reason,
        actor_id=actor_id,
        correlation_id=correlation_id,
        source_address=source_address,
    )


def reset(
    key: str,
    *,
    expected_version: int,
    reason: str,
    actor_id: int,
    correlation_id: uuid.UUID,
    source_address: str | None = None,
) -> State:
    """Insert a version that says "use the built-in text" (ET-9)."""
    return _write(
        key,
        expected_version=expected_version,
        subject=None,
        body=None,
        uses_default=True,
        reason=reason,
        actor_id=actor_id,
        correlation_id=correlation_id,
        source_address=source_address,
    )


def _write(
    key: str,
    *,
    expected_version: int,
    subject,
    body,
    uses_default: bool,
    reason: str,
    actor_id: int,
    correlation_id: uuid.UUID,
    source_address: str | None,
) -> State:
    spec = spec_for(key)
    with transaction.atomic():
        actor: Account = current_actor(actor_id, roles={Role.ADMIN}, lock="share")  # G1 first (ET-11)
        if not uses_default:
            subject, body = checked(spec, subject, body)
        before = state_of(spec, latest(key))
        if expected_version != before.version:
            raise StaleVersion(before.version)
        after_source = RESET if uses_default else ADMIN
        after_subject, after_body = (spec.subject, spec.body) if uses_default else (subject, body)
        # SD-43. A reset of a template already on its built-in text (never edited, or reset) changes nothing:
        # BUILT_IN and RESET send the same text. Saving the built-in text as Admin text does change something
        # (it pins the wording against a later release's built-in change), and so does resetting an Admin
        # version, valid or not.
        unchanged_source = after_source == before.source or (uses_default and before.source == BUILT_IN)
        if unchanged_source and (after_subject, after_body) == (before.subject, before.body):
            raise Invalid({}, NO_CHANGE)
        try:
            with transaction.atomic():  # a savepoint: the loser of a race is mapped, not left aborted
                row = EmailTemplateVersion.objects.create(
                    template_key=key,
                    version=before.version + 1,
                    uses_default=uses_default,
                    subject=None if uses_default else subject,
                    body=None if uses_default else body,
                    reason=reason,
                    changed_by=actor,
                )
        except IntegrityError as exc:
            if constraint_name(exc) != VERSION_CONSTRAINT:
                raise
            winner = latest(key)
            raise StaleVersion(winner.version if winner else 0) from exc
        changes = []
        if after_source != before.source:
            changes.append({"field": "source", "before": before.source, "after": after_source})
        if after_subject != before.subject:
            changes.append({"field": "subject", "before": before.subject, "after": after_subject})
        if after_body != before.body:
            changes.append({"field": "body", "before": before.body, "after": after_body})
        audit.record(
            AuditAction.EMAIL_TEMPLATE_CHANGED,
            actor=actor,
            correlation_id=correlation_id,
            target=(AUDIT_TARGET_TYPE, key),
            reason=reason,
            source_address=source_address,
            new_status=f"v{row.version}",
            previous_status=f"v{before.version}" if before.version else "",
            metadata={
                "template": key,
                "operation": "reset" if uses_default else "edit",
                "version": {"before": before.version, "after": row.version},
                "changes": changes,
            },
        )
        return state_of(spec, row)
