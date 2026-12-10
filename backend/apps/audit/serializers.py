"""Audit read filters and row payloads (Task 13; FR-AUD-4, FR-AUD-5; P-2, P-3, P-5)."""

from __future__ import annotations

import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from rest_framework import serializers

from .actions import AuditAction
from .models import ANONYMOUS_ACTOR, SYSTEM_ACTOR, AuditLog

NOT_ACCEPTED = "This field is not accepted."
PAGING_PARAMETERS = frozenset({"page", "page_size"})
KOLKATA = ZoneInfo("Asia/Kolkata")
_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
ACTION_CODES = [action.value for action in AuditAction]
MODULES = sorted({code.split(".")[0] for code in ACTION_CODES})


REPEATED = "Send this parameter only once."


class BoundField(serializers.CharField):
    """An ISO 8601 instant with an offset, or an Asia/Kolkata calendar date (P-5, committee ruling).

    Both bounds are `[from, to)`. A date-only `from` is that day's 00:00; a date-only `to` means "through the
    end of that day", so its exclusive bound is 00:00 of the next day. `from=D&to=D` is all of day D, and
    consecutive date chunks neither overlap nor leave a gap. A datetime `to` is an exclusive instant.
    """

    def __init__(self, *args, end_of_day: bool = False, **kwargs):
        super().__init__(*args, **kwargs)
        self.end_of_day = end_of_day

    def to_internal_value(self, data):
        text = super().to_internal_value(data).strip()
        try:
            if _DATE_ONLY.match(text):
                day = date.fromisoformat(text) + timedelta(days=1 if self.end_of_day else 0)
                return datetime.combine(day, time.min, tzinfo=KOLKATA)
            parsed = datetime.fromisoformat(text)
        except (ValueError, OverflowError):  # a malformed value, or a day past 9999-12-31
            self.fail("space" if " " in text and "T" in text.upper() else "invalid")
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            self.fail("invalid")
        return parsed

    default_error_messages = {
        "invalid": "Use an ISO 8601 date, or a date and time with an offset.",
        "space": "Use an ISO 8601 date, or a date and time with an offset. A `+` in an offset must be sent "
        "as %2B, or use Z.",
    }


class ActorField(serializers.CharField):
    def to_internal_value(self, data):
        text = super().to_internal_value(data).strip()
        if text in (SYSTEM_ACTOR, ANONYMOUS_ACTOR):
            return text
        if text.isascii() and text.isdigit() and 0 < int(text) < 2**63:
            return int(text)
        self.fail("invalid")

    default_error_messages = {"invalid": "Use an account id, SYSTEM or ANONYMOUS."}


class _StrictFilters(serializers.Serializer):
    """Refuses every query parameter it does not declare, except paging (P-5)."""

    def to_internal_value(self, data):
        try:
            attrs = super().to_internal_value(data)
            errors: dict = {}
        except serializers.ValidationError as exc:
            attrs, errors = None, dict(exc.detail)
        for name in sorted(set(data) - set(self.fields) - PAGING_PARAMETERS):
            errors[name] = [NOT_ACCEPTED]
        getlist = getattr(data, "getlist", None)
        if getlist is not None:
            for name in sorted(set(data)):
                if len(getlist(name)) > 1:
                    errors[name] = [REPEATED]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    def validate(self, attrs):
        raw = getattr(self, "initial_data", {})
        raw_from, raw_to = (str(raw.get(name, "")).strip() for name in ("from", "to"))
        if _DATE_ONLY.match(raw_from) and _DATE_ONLY.match(raw_to):
            # two dates: compare the dates as written, not the exclusive end-of-day bound
            if date.fromisoformat(raw_from) > date.fromisoformat(raw_to):
                raise serializers.ValidationError({"from": ["`from` must not be later than `to`."]})
        elif attrs.get("from") and attrs.get("to") and attrs["from"] > attrs["to"]:
            raise serializers.ValidationError({"from": ["`from` must not be later than `to`."]})
        return attrs


class OwnHistoryFilterSerializer(_StrictFilters):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["from"] = BoundField(required=False)
        self.fields["to"] = BoundField(required=False, end_of_day=True)


class AuditFilterSerializer(OwnHistoryFilterSerializer):
    actor = ActorField(required=False)
    participant = serializers.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    action = serializers.ChoiceField(choices=ACTION_CODES, required=False)
    module = serializers.ChoiceField(choices=MODULES, required=False)
    correlation_id = serializers.UUIDField(required=False)


# Target types whose id /audit/mine may show (default-deny). Empty in Phase 2: the only types written so far
# are `account` (an internal account id) and `permission_grant` (an internal grant id); neither is useful or
# safe to give every role. Add a type here only after reviewing what its id reveals.
OWN_HISTORY_TARGET_ID_TYPES: frozenset[str] = frozenset()


def stamp(row: AuditLog) -> str:
    return row.created_at.astimezone(KOLKATA).isoformat()


def admin_row(row: AuditLog) -> dict:
    """P-2 (a): every FR-AUD-2 column; accounts by id and role only, never a name or email."""
    return {
        "audit_id": str(row.audit_id),
        "created_at": stamp(row),
        "actor": {"id": row.actor_id, "role": row.actor_role, "permission": row.actor_permission},
        "participant": (
            {"id": row.participant_id, "unique_user_id": row.participant.unique_user_id}
            if row.participant_id
            else None
        ),
        "event_ref": row.event_ref,
        "target": {"type": row.target_type, "id": row.target_id} if row.target_type else None,
        "terminal_ref": row.terminal_ref,
        "action": row.action,
        "module": row.module,
        "reason": row.reason,
        "previous_status": row.previous_status,
        "new_status": row.new_status,
        "correlation_id": str(row.correlation_id),
        "source_address": row.source_address,
        "metadata": row.metadata,
    }


def own_row(row: AuditLog) -> dict:
    """P-3: no metadata, no source address, and no internal account id (the participant appears by Unique User
    ID). A target id is shown only for a type on `OWN_HISTORY_TARGET_ID_TYPES`; every other type, known or
    future, has its id withheld."""
    target = None
    if row.target_type:
        shown = row.target_type in OWN_HISTORY_TARGET_ID_TYPES
        target = {"type": row.target_type, "id": row.target_id if shown else None}
    return {
        "audit_id": str(row.audit_id),
        "created_at": stamp(row),
        "actor": {"role": row.actor_role, "permission": row.actor_permission},
        "participant": {"unique_user_id": row.participant.unique_user_id} if row.participant_id else None,
        "event_ref": row.event_ref,
        "target": target,
        "terminal_ref": row.terminal_ref,
        "action": row.action,
        "module": row.module,
        "reason": row.reason,
        "previous_status": row.previous_status,
        "new_status": row.new_status,
        "correlation_id": str(row.correlation_id),
    }
