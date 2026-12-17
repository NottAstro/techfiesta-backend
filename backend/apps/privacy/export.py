"""The pre-purge export (PG-8, B-3): account profile fields and the non-welfare hostel-request fields only. No
welfare, emergency-contact, gender, `food` or ID-document value. It is written to private storage under a
generated name and leaves only through the Admin download."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import uuid
from datetime import datetime

from apps.accommodation.models import HostelRequest
from apps.accounts.models import Account, Role
from apps.accounts.storage import private_storage
from apps.audit.csv_export import safe_cell

from .types import EXPORT_DIR

GENERATED_NAME = re.compile(r"privacy-exports/[0-9a-f]{32}\.csv\Z")
ACCOUNT_COLUMNS = (
    "unique_user_id",
    "account_id",
    "participant_type",
    "state",
    "full_name",
    "email",
    "sap_id",
    "mobile",
    "institution_name",
    "city",
    "programme",
    "year_of_study",
    "campus",
    "campus_other",
    "consent_at",
    "consent_version",
    "created_at",
)
HOSTEL_COLUMNS = (
    "hostel_request_status",
    "check_in",
    "check_out",
    "room_type",
    "travelling_from",
    "arrival",
    "travel_mode",
)
HANDLING_LINE = (
    "Download only on an institution-managed device; delete every copy within 30 days of the export."
)


def population():
    """PG-4: every participant not yet purged, in every state. Staff are never included."""
    return Account.objects.filter(role=Role.PARTICIPANT, personal_data_purged_at__isnull=True)


def _account_cells(account: Account) -> list:
    values = {
        "account_id": account.pk,
        "campus": account.campus.name if account.campus_id else "",
    }
    return [values[name] if name in values else getattr(account, name) for name in ACCOUNT_COLUMNS]


def cells(account: Account, request: HostelRequest | None) -> list[str]:
    """One person's row, as the text the CSV holds."""
    hostel = [""] * len(HOSTEL_COLUMNS)
    if request is not None:
        hostel = [
            request.status,
            request.check_in,
            request.check_out,
            request.room_type,
            request.travelling_from,
            request.arrival,
            request.travel_mode,
        ]
    values = [*_account_cells(account), *hostel]
    return [str(safe_cell("" if value is None else value)) for value in values]


def digest(row: list[str]) -> str:
    return hashlib.sha256(json.dumps(row).encode()).hexdigest()


def digests(data: bytes) -> dict[int, str]:
    """account id -> digest of that person's row in the export."""
    column = ACCOUNT_COLUMNS.index("account_id")
    width = len(ACCOUNT_COLUMNS) + len(HOSTEL_COLUMNS)
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig"), newline=""))
    next(rows, None)  # the header
    return {int(row[column]): digest(row) for row in rows if len(row) == width}


def live_digests(ids) -> dict[int, str]:
    """The same digests from the database as it is now."""
    requests = {r.account_id: r for r in HostelRequest.objects.filter(account_id__in=ids)}
    people = Account.objects.filter(pk__in=ids).select_related("campus")
    return {a.pk: digest(cells(a, requests.get(a.pk))) for a in people}


def build(*, run_ref: str, snapshot_at: datetime, max_account_id: int) -> tuple[bytes, int]:
    """The CSV bytes and the number of people. Call inside one read snapshot."""
    requests = {
        r.account_id: r for r in HostelRequest.objects.filter(account_id__lte=max_account_id).iterator()
    }
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(ACCOUNT_COLUMNS + HOSTEL_COLUMNS)
    rows = 0
    people = population().filter(pk__lte=max_account_id).select_related("campus").order_by("pk")
    for account in people.iterator(chunk_size=500):
        writer.writerow(cells(account, requests.get(account.pk)))
        rows += 1
    writer.writerow([f"# run {run_ref}, taken {snapshot_at.isoformat()}. {HANDLING_LINE}"])
    return out.getvalue().encode("utf-8-sig"), rows


def write(data: bytes) -> str:
    name = f"{EXPORT_DIR}/{uuid.uuid4().hex}.csv"
    path = private_storage().path(name)
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as out:
        out.write(data)
    return name


def read_verified(name: str, sha256: str) -> bytes | None:
    """The bytes, or None when the file is missing or no longer matches."""
    if not GENERATED_NAME.fullmatch(name):
        return None
    try:
        with open(private_storage().path(name), "rb") as handle:
            data = handle.read()
    except FileNotFoundError:
        return None
    return data if hashlib.sha256(data).hexdigest() == sha256 else None


def delete(name: str) -> bool:
    """False when already absent; any other error is raised."""
    if not GENERATED_NAME.fullmatch(name):
        raise ValueError("Not a generated export name.")
    try:
        os.remove(private_storage().path(name))
    except FileNotFoundError:
        return False
    return True


def stray_names(*, known: set[str], older_than: datetime) -> list[str]:
    """Export files no run names (a create that died between writing and committing)."""
    root = private_storage().path(EXPORT_DIR)
    if not os.path.isdir(root):
        return []
    with os.scandir(root) as entries:
        found = [
            f"{EXPORT_DIR}/{e.name}"
            for e in entries
            if e.is_file(follow_symlinks=False) and e.stat().st_mtime < older_than.timestamp()
        ]
    return sorted(n for n in found if n not in known and GENERATED_NAME.fullmatch(n))
