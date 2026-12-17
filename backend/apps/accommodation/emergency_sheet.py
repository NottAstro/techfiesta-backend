"""The offline emergency sheet (4.13d). Owner decision D5 (17 December 2026) replaces ED-C18's "no offline
copy": an Admin may download one file to keep or print for use when the network fails.

It carries welfare data, so it is kept apart from the warden export (which carries none):

* accepted stays only (the warden export's states), and only declarations that have not been purged;
* built in memory from one snapshot, released only after its audit row commits, stored nowhere here;
* text cells are inline strings, never formulas (`xlsx`);
* the first line says who downloaded it, when, and to delete it after 180 days.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Account
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.core.db.snapshot import read_snapshot
from apps.core.db.timeouts import local_timeouts

from . import clock, welfare, xlsx
from .warden_export import EXPORTED_STATES, STATEMENT_SECONDS

DELETE_AFTER_DAYS = 180
HEADERS = (
    "Application ID",
    "Participant name",
    "Unique User ID",
    "Gender",
    "Mobile number",
    "Arrival date",
    "Arrival time",
    "Departure date",
    "Departure time",
    "Emergency contact name",
    "Relationship",
    "Emergency contact phone",
    "Medical",
    "Accessibility",
)
WIDTHS = (14, 28, 16, 12, 14, 12, 8, 12, 8, 24, 14, 16, 40, 40)


@dataclass(frozen=True)
class Built:
    content: bytes
    filename: str
    snapshot_at: datetime
    applications: int
    people: int


def _declared(status: str, description: str | None) -> str:
    return (description or "Declared") if status == "DECLARED" else "None declared"


def _row(item) -> list:
    occupant = item.occupant
    application, account = occupant.application, occupant.account
    times = (application.arrival_time, application.departure_time)
    arrival_time, departure_time = (t.strftime("%H:%M") if t else None for t in times)
    return [
        application.ref,
        account.full_name,
        account.unique_user_id,
        application.gender.label,
        account.mobile or None,
        application.arrival_date,
        arrival_time,
        application.departure_date,
        departure_time,
        item.contact_name,
        item.contact_relationship,
        item.contact_phone,
        _declared(item.medical_status, item.medical_description),
        _declared(item.accessibility_status, item.accessibility_description),
    ]


def build(*, admin_name: str) -> Built:
    """Read one snapshot and build the workbook. Writes nothing."""
    with read_snapshot(), local_timeouts(statement=STATEMENT_SECONDS):
        snapshot_at = clock.instant()
        items = welfare.emergency_rows(EXPORTED_STATES)
        items.sort(key=lambda i: (i.occupant.account.full_name.casefold(), i.occupant.pk))
        rows = [_row(item) for item in items]
        applications = len({item.occupant.application_id for item in items})
    local = timezone.localtime(snapshot_at)
    notice = (
        "CONFIDENTIAL: emergency contacts and health declarations. "
        f"Downloaded {local.strftime('%Y-%m-%d %H:%M')} IST by {admin_name}. "
        f"Use only in an emergency, keep it secure and delete after {DELETE_AFTER_DAYS} days."
    )
    sheet = xlsx.Sheet("Emergency sheet", [[notice], list(HEADERS), *rows], widths=WIDTHS, header=False)
    return Built(
        content=xlsx.write_workbook([sheet], timestamp=local.replace(tzinfo=None)),
        filename=f"emergency-sheet-{local.strftime('%Y%m%d-%H%M')}.xlsx",
        snapshot_at=snapshot_at,
        applications=applications,
        people=len(rows),
    )


def record_download(built: Built, *, actor: Account, reason: str, correlation_id) -> None:
    """The audit row: who, why and how many; never a value from the file."""
    with transaction.atomic():
        audit.record(
            AuditAction.ACCOMMODATION_EMERGENCY_SHEET_DOWNLOADED,
            actor=actor,
            correlation_id=correlation_id,
            target=("accommodation_emergency_sheet", str(correlation_id)),
            reason=reason,
            metadata={
                "applications": built.applications,
                "people": built.people,
                "snapshot_at": built.snapshot_at.isoformat(),
            },
        )
