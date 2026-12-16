# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""The audited export (RC-6, FR-ANL-21, FR-ANL-22), following `audit.export.export_csv`.

In one transaction: read `cap + 1` rows under a 120 s statement timeout, refuse above the cap (400, no audit row
and no file), record `reconciliation.exported` (kind, filters, row count, columns version; never a value from
the file), and commit. Only then is the file rendered, so a render failure leaves an audit row for a file never
sent: the accepted, safe direction (the log may over-report an export, never under-report one)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.timeouts import local_timeouts
from apps.core.errors import ApiError, ErrorCode

from ..errors import invalid, not_found
from . import csvfile, kinds

TOO_MANY = "Too many rows to export at once; narrow the filters or the dates."


@dataclass(frozen=True)
class Export:
    filename: str
    content: bytes
    rows: int


def parse(kind: str, params: Mapping[str, str]) -> tuple[kinds.Kind, dict[str, object]]:
    spec = kinds.KINDS.get(kind)
    if spec is None:
        raise not_found("There is no such export.")
    unknown = sorted(name for name in params if name not in spec.allowed)
    if unknown:
        raise invalid(unknown[0], "Not a parameter of this export.")
    return spec, spec.parse(dict(params))


def _collect(spec: kinds.Kind, filters: dict[str, object], limit: int) -> list:
    if spec.rows is not None:
        return spec.rows(filters, limit)
    sql, args = spec.query(filters, limit)
    with connection.cursor() as cursor:
        cursor.execute(sql, args)  # cap + 1 rows in one query: no COUNT a concurrent insert could skew
        return cursor.fetchall()


def export(kind: str, params: Mapping[str, str], *, actor: Account, source_address: str | None) -> Export:
    spec, filters = parse(kind, params)
    cap = settings.RECONCILIATION_EXPORT_MAX_ROWS
    with transaction.atomic():
        with local_timeouts(statement=120):
            rows = _collect(spec, filters, cap + 1)
        if len(rows) > cap:
            raise ApiError(
                ErrorCode.VALIDATION_FAILED,
                TOO_MANY,
                status=400,
                errors={"filters": TOO_MANY},
                extra={"detail_code": "TOO_MANY_ROWS"},
            )
        audit.record(
            AuditAction.RECONCILIATION_EXPORTED,
            actor=actor,
            correlation_id=audit.new_correlation_id(),
            source_address=source_address,
            target=("reconciliation_export", kind),
            metadata={
                "kind": kind,
                "filters": kinds.describe(filters),
                "row_count": len(rows),
                "columns_version": kinds.COLUMNS_VERSION,
            },
        )
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M")
    return Export(f"tf-{kind}-{stamp}.csv", csvfile.render(spec.columns, rows), len(rows))
