"""The audited export (FR-AUD-4; TB-33; C-14). Read, record `audit.exported`, commit, then respond."""

from __future__ import annotations

from django.conf import settings
from django.db import transaction
from rest_framework.exceptions import ValidationError

from apps.core.db.timeouts import local_timeouts

from . import csv_export, selectors, service
from .actions import AuditAction

TOO_MANY = "Too many rows to export at once; narrow the range with from and to."


def _describe(filters: dict) -> dict:
    """The filters as plain strings: ids and dates only, never personal data."""
    return {
        name: value.isoformat() if hasattr(value, "isoformat") else str(value)
        for name, value in filters.items()
    }


def export_csv(filters: dict, *, actor, source_address: str | None) -> bytes:
    cap = settings.AUDIT_EXPORT_MAX_ROWS
    with transaction.atomic():
        # cap + 1 rows in one query: no separate COUNT that a concurrent insert could skew.
        # TD-22 statement inventory (4.4a review L-9): the one statement in the application that can plausibly
        # pass the runtime role's 30 s `statement_timeout` (up to 50,001 wide rows, sorted, under whatever
        # filter the Admin chose), so it alone gets 120 s, for this transaction only.
        with local_timeouts(statement=120):
            rows = list(selectors.export_queryset(filters)[: cap + 1])
        if len(rows) > cap:
            raise ValidationError({"from": [TOO_MANY], "to": [TOO_MANY]})
        service.record(
            AuditAction.EXPORTED,
            actor=actor,
            correlation_id=service.new_correlation_id(),
            source_address=source_address,
            metadata={"filters": _describe(filters), "row_count": len(rows)},
        )
    # Rendered after the commit. A render failure would leave an `audit.exported` row for a file never sent:
    # the accepted, safe direction (the log may over-report an export, never under-report one).
    return csv_export.render(rows)
