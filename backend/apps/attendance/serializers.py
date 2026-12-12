"""Response shapes of the check-in API (plan 4.6e section 6). Fixed key sets; no internal id but the event's
(`event_id`, as the events API already exposes it), no payload, token, email, mobile or SAP ID."""

from __future__ import annotations

from apps.accounts.models import Account
from apps.events.models import RegisterableEvent

from .models import AttendanceRecord


def attendance_rows(rows: list[AttendanceRecord]) -> list[dict]:
    people = {
        a.pk: a
        for a in Account.objects.filter(pk__in={r.participant_id for r in rows} | {r.staff_id for r in rows})
    }
    return [
        {
            "ref": r.ref,
            "participant_name": people[r.participant_id].full_name,
            "unique_user_id": people[r.participant_id].unique_user_id,
            "method": r.method,
            "key_reason": r.key_reason,
            "attended_at": r.attended_at.isoformat(),
            "staff_name": people[r.staff_id].full_name,
        }
        for r in rows
    ]


def event_head(event: RegisterableEvent) -> dict:
    return {"event_id": event.pk, "ref": event.ref, "title": event.title, "state": event.state}
