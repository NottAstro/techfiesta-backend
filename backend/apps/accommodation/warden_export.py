"""The warden Excel export (4.13b; FR-ACM-20 to FR-ACM-25, FR-ACM-9 export half; ED-33, ED-35, CADO-13).

What leaves the system, and how:
* Exactly the 14 columns of FR-ACM-21, in its order. NEVER a welfare value: medical, accessibility or
  emergency-contact data (CADO-13). This module reads no welfare table and imports nothing from `welfare`
  (a test walks the syntax tree to prove it). No SAP ID, no gender code (the label only), no internal id.
* One REPEATABLE READ snapshot reads the applications, the people, the payments and the Admin's labels, so a
  concurrent confirmation or rejection is wholly in the file or wholly out (WX-10).
* The workbook is built in memory. The audit row (and the notices to the other Admin) is committed by the
  caller BEFORE the bytes are released (WX-11); nothing is written to disk, a cache or a log.

Selection (WX-8, B-1): FULL is every CONFIRMED or COMPLETED application; DELTA is those whose `confirmed_at`
is on or after `since` (inclusive). A DELTA also lists, in a third sheet, the applications confirmed earlier
and rejected since (B-2): only the reference, the permanent group number and the rejection date.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Account, AccountState, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts
from apps.notifications.service import queue_email
from apps.notifications.templates import Template

from . import clock, selectors, xlsx
from .errors import conflict
from .models import Application, Occupant
from .types import ApplicationState

logger = logging.getLogger("apps.accommodation")

FULL = "FULL"
DELTA = "DELTA"
SCOPES = (FULL, DELTA)

# FR-ACM-21's columns, in its order, with its text (the SRS abridges the two long ones; WX-4).
HEADERS = (
    "Application ID",
    "Group number",
    "Participant name",
    "Unique User ID",
    "Gender",
    "College / institution",
    "Mobile number",
    "Email",
    "Arrival date",
    "Departure date",
    "Nights",
    "Amount paid",
    "Payment Transaction ID",
    "Applicant / group leader",
)
SHEET_ROWS = "Warden export"
SHEET_DETAILS = "Export details"
SHEET_REMOVED = "Removed since"
REMOVED_HEADERS = ("Application ID", "Group number", "Rejected on")
EXPORTED_STATES = (ApplicationState.CONFIRMED.value, ApplicationState.COMPLETED.value)
WARNING = (
    "Personal data for hostel allocation. Give this file only to the warden. Do not forward, upload or "
    "print more copies than needed. It contains no medical or emergency information."
)
CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_LOOKBACK_DAYS = 365
STATEMENT_SECONDS = 120  # TD-36: a larger read than an interactive one, still bounded


@dataclass(frozen=True)
class Built:
    """A built workbook and what the audit row records about it. `content` is released only after the audit
    row commits (`release`)."""

    content: bytes
    filename: str
    sha256: str
    scope: str
    since: datetime | None
    snapshot_at: datetime
    applications: int
    rows: int
    removed: int


def college(account: Account) -> str:
    """The "College / institution" text (WX-5, B-3): an external participant's institution; for NMIMS,
    "NMIMS, " and the Admin's campus name. A campus typed under "Other" is never copied (SD-119)."""
    if account.participant_type == "NMIMS":
        if account.campus_id:
            return f"NMIMS, {account.campus.name}"
        return "NMIMS, other campus" if account.campus_other else "NMIMS"
    return account.institution_name or ""


def _amount(paise: int) -> Decimal:
    return (Decimal(paise) / 100).quantize(Decimal("0.01"))


def _local_day(value: datetime) -> date:
    return timezone.localtime(value).date()


def _payment_for(application: Application):
    """The application's SUCCESS payment, or the data defect that stops the export (WX-10): a bad file never
    leaves."""
    payment = selectors.paid_payment(application)
    if payment is None or payment.amount_paise != application.total_paise:
        raise conflict(
            "export",
            f"Application {application.ref} has no matching payment. Run accommodation_verify, then retry.",
        )
    return payment


def _rows(applications: list[Application]) -> list[list]:
    """One row per occupant, sorted by gender label, then group number, then position (WX-7)."""
    by_id = {a.pk: a for a in applications}
    occupants = (
        Occupant.objects.filter(application_id__in=list(by_id))
        .select_related("account", "account__campus")
        .order_by("application_id", "position")
    )
    payments = {a.pk: _payment_for(a) for a in applications}
    keyed: list[tuple[tuple, list]] = []
    for occupant in occupants:
        application, account = by_id[occupant.application_id], occupant.account
        payment = payments[application.pk]
        leader = occupant.is_applicant
        row = [
            application.ref,
            application.group_no,
            account.full_name,
            account.unique_user_id,
            application.gender.label,
            college(account),
            account.mobile or None,
            account.email,
            application.arrival_date,
            application.departure_date,
            application.nights,
            _amount(payment.amount_paise) if leader else None,
            (payment.gateway_payment_id or payment.ref) if leader else None,
            "Yes" if leader else "No",
        ]
        keyed.append(((application.gender.label, application.group_no, occupant.position), row))
    keyed.sort(key=lambda item: item[0])
    return [row for _, row in keyed]


def _removed(since: datetime) -> list[list]:
    gone = (
        Application.objects.filter(
            state=ApplicationState.REJECTED.value, confirmed_at__isnull=False, rejected_at__gte=since
        )
        .only("ref", "group_no", "rejected_at")
        .order_by("group_no", "id")
    )
    return [[a.ref, a.group_no, _local_day(a.rejected_at)] for a in gone]


def _details(
    *, scope: str, since: datetime | None, snapshot_at: datetime, applications: int, rows: int, removed: int
) -> list[list]:
    stamp = timezone.localtime(snapshot_at)
    lines: list[list] = [
        ["Export", "Warden export, " + ("full list" if scope == FULL else "changes since a date")],
        ["Generated", stamp.strftime("%Y-%m-%d %H:%M %Z")],
        ["Scope", scope],
    ]
    if since is not None:
        lines.append(
            ["Applications confirmed since", timezone.localtime(since).strftime("%Y-%m-%d %H:%M %Z")]
        )
    lines += [["Applications", applications], ["People (rows)", rows]]
    if scope == DELTA:
        lines.append(["Removed since (sheet 3)", removed])
    lines += [
        ["Group numbers", "Group numbers are permanent and may skip."],
        ["Handling", WARNING],
    ]
    return lines


def build(*, scope: str, since: datetime | None) -> Built:
    """Read one snapshot and build the workbook (WX-8 to WX-12). Raises the 409 `errors.export` on a payment
    defect. Writes nothing."""
    with read_snapshot(), local_timeouts(statement=STATEMENT_SECONDS):
        snapshot_at = clock.instant()  # the first statement: the snapshot's own time
        chosen = Application.objects.filter(state__in=EXPORTED_STATES).select_related("gender")
        if scope == DELTA:
            chosen = chosen.filter(confirmed_at__gte=since)
        applications = list(chosen.order_by("group_no", "id"))
        rows = _rows(applications)
        removed = _removed(since) if scope == DELTA and since is not None else []
    local = timezone.localtime(snapshot_at)
    sheets = [
        xlsx.Sheet(
            SHEET_ROWS,
            [list(HEADERS), *rows],
            widths=(14, 8, 28, 16, 18, 30, 14, 32, 12, 12, 8, 12, 24, 12),
        ),
        xlsx.Sheet(
            SHEET_DETAILS,
            _details(
                scope=scope,
                since=since,
                snapshot_at=snapshot_at,
                applications=len(applications),
                rows=len(rows),
                removed=len(removed),
            ),
            widths=(30, 100),
            header=False,
        ),
    ]
    if scope == DELTA:
        sheets.append(xlsx.Sheet(SHEET_REMOVED, [list(REMOVED_HEADERS), *removed], widths=(14, 14, 14)))
    content = xlsx.write_workbook(sheets, timestamp=local.replace(tzinfo=None))
    return Built(
        content=content,
        filename=f"warden-export-{scope.lower()}-{local.strftime('%Y%m%d-%H%M')}.xlsx",
        sha256=hashlib.sha256(content).hexdigest(),
        scope=scope,
        since=since,
        snapshot_at=snapshot_at,
        applications=len(applications),
        rows=len(rows),
        removed=len(removed),
    )


def notice_purpose(built: Built, actor: Account) -> str:
    """The email row's purpose (24 characters at most): scope, number of people and the exporting Admin. The
    notice reads these at send time; it carries no participant value (WX-15)."""
    return f"{built.scope}:{built.rows}:{actor.pk}"


def record_release(built: Built, *, actor: Account, reason: str, correlation_id) -> None:
    """The audit row and the notices to every OTHER active Admin, in one short transaction (WX-11, WX-15).
    The caller returns the bytes only after this commits."""
    with transaction.atomic():
        audit.record(
            AuditAction.ACCOMMODATION_WARDEN_EXPORTED,
            actor=actor,
            correlation_id=correlation_id,
            target=("accommodation_export", built.sha256[:16]),
            reason=reason,
            metadata={
                "scope": built.scope,
                "since": built.since.isoformat() if built.since else None,
                "snapshot_at": built.snapshot_at.isoformat(),
                "applications": built.applications,
                "rows": built.rows,
                "removed": built.removed if built.scope == DELTA else None,
                "sha256": built.sha256,
                "filename": built.filename,
            },
        )
        others = Account.objects.filter(role=Role.ADMIN, state=AccountState.ACTIVE).exclude(pk=actor.pk)
        for admin in others.order_by("pk"):
            queue_email(
                Template.ACCOMMODATION_EXPORT_NOTICE,
                account=admin,
                trigger="accommodation_export",
                correlation_id=correlation_id,
                purpose=notice_purpose(built, actor),
            )
