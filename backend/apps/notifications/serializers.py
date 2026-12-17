"""Payloads of the email template and email log routes (4.7a plan §6, §8; ET-10, ET-18).

Request bodies are strict: a field that is not declared is refused ("This field is not accepted."), `version`
must be a JSON integer of 0 or more (a boolean, float or string is refused, L-3), and `reason` follows the
TD-42 rules. The text rules (placeholders, links, length) are `rendering.validate`'s, run by the service so
they hold for every caller.
"""

from __future__ import annotations

from rest_framework import serializers

from apps.audit.serializers import KOLKATA, OwnHistoryFilterSerializer
from apps.core.errors import ApiError
from apps.core.fields import StrictIntegerField
from apps.events import validation
from apps.festival.service import MAX_STORABLE

from . import template_versions
from .models import EmailLog, EmailState
from .templates import Kind, TemplateSpec

NOT_ACCEPTED = validation.NOT_ACCEPTED


def _iso(moment) -> str:
    return moment.astimezone(KOLKATA).isoformat()


class _Strict(serializers.Serializer):
    """Refuses every field it does not declare."""

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: NOT_ACCEPTED for name in unknown})
        return attrs


def _reason(raw) -> str:
    try:
        return validation.reason(raw, required=True)
    except ApiError as refused:
        raise serializers.ValidationError(refused.message) from refused


class TemplateSaveSerializer(_Strict):
    """`PUT /api/admin/email-templates/:key`: `version`, `subject`, `body`, `reason`."""

    version = StrictIntegerField(min_value=0, max_value=MAX_STORABLE)
    subject = serializers.JSONField()  # typed by rendering.normalise ("Must be text.")
    body = serializers.JSONField()
    reason = serializers.JSONField()

    def validate_reason(self, raw):
        return _reason(raw)


class TemplateResetSerializer(_Strict):
    version = StrictIntegerField(min_value=0, max_value=MAX_STORABLE)
    reason = serializers.JSONField()

    def validate_reason(self, raw):
        return _reason(raw)


class TemplatePreviewSerializer(_Strict):
    subject = serializers.JSONField()
    body = serializers.JSONField()


class EmailLogFilterSerializer(OwnHistoryFilterSerializer):
    """Filters of `GET /api/admin/email-log` (`from` and `to` as the audit log reads them, C-16)."""

    template = serializers.CharField(required=False, max_length=64)
    state = serializers.ChoiceField(choices=EmailState.values, required=False)
    trigger = serializers.CharField(required=False, max_length=64)
    recipient = serializers.CharField(required=False, max_length=254)
    account = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    correlation_id = serializers.UUIDField(required=False)


# --- responses ----------------------------------------------------------------------------------------------


def _who(state: template_versions.State):
    row = state.row
    return {"id": row.changed_by_id, "full_name": row.changed_by.full_name} if row else None


def rules_for(spec: TemplateSpec) -> list[str]:
    """The rules the editor shows (what `rendering.validate` enforces for this kind)."""
    rules = [
        "Plain text: nothing is evaluated, and HTML or code is sent exactly as typed.",
        "Write placeholders as {{ name }}; only the placeholders listed here are allowed.",
        "The subject is one line of at most 200 characters, may use only {{ name }}, and may not contain =?.",
        "The body is at most 10,000 characters.",
    ]
    if spec.required_names:
        rules.append(
            "The body must contain: " + ", ".join("{{ " + n + " }}" for n in spec.required_names) + "."
        )
    if spec.kind in (Kind.CREDENTIAL, Kind.SECURITY):
        rules.append(
            "No links, web addresses, domain names, IP addresses or @ signs; only the sender adds a link."
        )
        rules.append(
            "No run of four or more digits, and no digits right next to a placeholder that shows a number."
        )
    if spec.kind == Kind.CREDENTIAL:
        rules.append("The code or link appears exactly once, in the body only.")
        rules.append("A code has a space or a line break on both sides; a link stands alone on its line.")
    if spec.fixed_statement is not None:
        rules.append(
            "The system always adds a fixed security statement above the body and "
            f'"{spec.fixed_subject_prefix.strip()}" before the subject; the preview shows both.'
        )
    return rules


def list_row(spec: TemplateSpec, state: template_versions.State) -> dict:
    return {
        "key": spec.key,
        "label": spec.label,
        "trigger": spec.trigger,
        "kind": spec.kind,
        "version": state.version,
        "source": state.source,
        "valid": not template_versions.problems_of(spec, state),
        "changed_at": _iso(state.row.created_at) if state.row else None,
        "changed_by": _who(state),
    }


def detail(spec: TemplateSpec, state: template_versions.State) -> dict:
    problems = template_versions.problems_of(spec, state)
    return {
        "key": spec.key,
        "label": spec.label,
        "trigger": spec.trigger,
        "kind": spec.kind,
        "placeholders": [
            {"name": p.name, "description": p.description, "required": p.required, "in_subject": p.in_subject}
            for p in spec.placeholders
        ],
        "rules": rules_for(spec),
        "built_in": {"subject": spec.subject, "body": spec.body},
        "current": {
            "version": state.version,
            "source": state.source,
            "subject": state.subject,
            "body": state.body,
            "valid": not problems,
            "problems": problems,
            "changed_at": _iso(state.row.created_at) if state.row else None,
            "changed_by": _who(state),
            "reason": state.row.reason if state.row else "",
        },
    }


def version_row(row) -> dict:
    return {
        "version": row.version,
        "uses_default": row.uses_default,
        "subject": row.subject,
        "body": row.body,
        "reason": row.reason,
        "changed_by": {"id": row.changed_by_id, "full_name": row.changed_by.full_name},
        "created_at": _iso(row.created_at),
    }


def email_log_row(row: EmailLog) -> dict:
    """The log's allowlist: the FR-CNT-14 fields and the outbox's bookkeeping. There is no body column."""
    return {
        "id": row.pk,
        "recipient": row.recipient,
        "template": row.template,
        "template_version": row.template_version,
        "trigger": row.trigger,
        "purpose": row.purpose,
        "state": row.state,
        "attempts": row.attempts,
        "last_error": row.last_error,
        "correlation_id": str(row.correlation_id),
        "account_id": row.account_id,
        "created_at": _iso(row.created_at),
        "sent_at": _iso(row.sent_at) if row.sent_at else None,
        "next_attempt_at": _iso(row.next_attempt_at),
    }
