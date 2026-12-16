# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""Acknowledgements (RC-3, RC-3a, B-7): an immutable, audited note that explains one outstanding discrepancy.

* A key is `PAYMENT:<klass>:<ref>`, `ORDER:<check>:<OR-ref>`, `SHORTFALL:<TX-ref>` or a `VENDOR:` key
  (`vendors.py`); it names the money, not a run, so the note survives re-runs. `OTHER:` is reserved.
* A key is accepted only while it is OUTSTANDING: it appears in the latest current run of a flow, the order
  checks, the shortfalls or the vendor divergences (400 otherwise). One note per key, never edited (a unique key and an append-only
  table); a second is 409 `ALREADY_ACKNOWLEDGED`.
* A wrong note is corrected only after a reopen, by a superseding `<base>#n` (n >= 2) row (RC-3a): accepted when
  the base key is outstanding, the previous row exists, no row for `#n` exists and the close-out is OPEN
  (409 `NOT_SUPERSEDABLE` otherwise). The EFFECTIVE note of a base key is its highest-n row; a check treats a
  key as acknowledged when its base row exists.
* A circulation imbalance and an integrity problem can never be acknowledged: those checks (L-1, I-1) read no
  acknowledgement at all.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from django.db import IntegrityError, connection, transaction

from apps.accounts.models import Account, Role
from apps.audit import service as audit
from apps.audit.actions import AuditAction
from apps.ledger.models import LedgerEntry

from . import orders, runs, vendors
from .errors import conflict, invalid
from .models import Acknowledgement, Item
from .types import FLOWS, ORDER_CHECKS, CloseState, Disposition, Kind

_KEY = re.compile(
    r"^(?P<kind>PAYMENT|ORDER|SHORTFALL|VENDOR|OTHER):(?P<body>[^#\s]+)(?:#(?P<n>[2-9]|[1-9][0-9]+))?\Z",
    re.ASCII,
)
SUPPORTED_KINDS = (Kind.PAYMENT, Kind.ORDER, Kind.SHORTFALL, Kind.VENDOR)


@dataclass(frozen=True)
class ParsedKey:
    kind: str
    base: str
    n: int | None  # None for a base key; >= 2 for a superseding key

    @property
    def previous(self) -> str:
        return self.base if self.n == 2 else f"{self.base}#{(self.n or 2) - 1}"


def parse_key(raw: object) -> ParsedKey:
    if not isinstance(raw, str) or len(raw) > 160 or (match := _KEY.match(raw)) is None:
        raise invalid("subject_key", "Not a discrepancy key.")
    n = match["n"]
    base = f"{match['kind']}:{match['body']}"
    return ParsedKey(match["kind"], base, int(n) if n else None)


def current_runs() -> list:
    """The latest DONE run of each flow that is still current (nothing changed since it started)."""
    found = []
    for flow in FLOWS:
        run = runs.latest_done_run(flow)
        if run is not None and runs.is_current(run):
            found.append(run)
    return found


def is_outstanding(base: str) -> bool:
    """Whether `base` is a discrepancy that exists right now."""
    kind, _, body = base.partition(":")
    if kind == Kind.PAYMENT:
        run_ids = [run.pk for run in current_runs()]
        return bool(run_ids) and Item.objects.filter(run_id__in=run_ids, subject_key=base).exists()
    if kind == Kind.ORDER:
        check, _, order = body.partition(":")
        if check not in ORDER_CHECKS or not order:
            return False
        return any(f.order == order for f in orders.findings(check=check))
    if kind == Kind.SHORTFALL:
        return LedgerEntry.objects.filter(ref=body, shortfall__gt=0).exists()
    if kind == Kind.VENDOR:
        return base in vendors.collect().keys
    return False  # OTHER: reserved


def effective_map() -> dict[str, Acknowledgement]:
    """base key -> its effective (highest-n) acknowledgement. One query; the table holds one row per explained
    discrepancy, so it stays small."""
    effective: dict[str, tuple[int, Acknowledgement]] = {}
    for row in Acknowledgement.objects.order_by("id"):
        base, _, suffix = row.subject_key.partition("#")
        n = int(suffix) if suffix else 1
        if base not in effective or n > effective[base][0]:
            effective[base] = (n, row)
    return {base: row for base, (_, row) in effective.items()}


def acknowledged_bases() -> set[str]:
    return set(effective_map())


def acknowledge(
    *, actor_id: int, subject_key: object, disposition: object, reason: str, correlation_id: uuid.UUID
) -> Acknowledgement:
    """Record one acknowledgement in the caller's transaction (validated before any write)."""
    parsed = parse_key(subject_key)
    if not isinstance(disposition, str) or disposition not in {d.value for d in Disposition}:
        raise invalid("disposition", "Choose a disposition from the list.")
    if parsed.kind not in {k.value for k in SUPPORTED_KINDS}:
        raise invalid("subject_key", "This discrepancy is not outstanding.")
    admin = Account.objects.get(pk=actor_id, role=Role.ADMIN)
    with connection.cursor() as cursor:  # serialise two acknowledgements of one key (R-3)
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [f"recon-ack:{parsed.base}"])
    if not is_outstanding(parsed.base):
        raise invalid("subject_key", "This discrepancy is not outstanding.")
    if parsed.n is None:
        if Acknowledgement.objects.filter(subject_key=parsed.base).exists():
            raise conflict("subject_key", "This discrepancy is already explained.", "ALREADY_ACKNOWLEDGED")
    else:
        _check_supersede(parsed)
    try:
        with transaction.atomic():
            row = Acknowledgement.objects.create(
                subject_key=str(subject_key),
                kind=parsed.kind,
                disposition=disposition,
                reason=reason,
                actor=admin,
                correlation_id=correlation_id,
            )
    except IntegrityError as exc:
        if "recon_ack_key" in str(exc):
            raise conflict(
                "subject_key", "This discrepancy is already explained.", "ALREADY_ACKNOWLEDGED"
            ) from None
        raise
    audit.record(
        AuditAction.RECONCILIATION_ACKNOWLEDGED,
        actor=admin,
        correlation_id=correlation_id,
        target=("reconciliation_subject", row.subject_key[:64]),
        reason=reason,
        metadata={
            "subject_key": row.subject_key,
            "kind": row.kind,
            "disposition": disposition,
            "superseding": parsed.n is not None,
        },
    )
    return row


def _check_supersede(parsed: ParsedKey) -> None:
    """RC-3a: only after a reopen, over an existing row, once."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT state FROM reconciliation_closeoutstate WHERE id = 1 FOR SHARE")
        current = cursor.fetchone()[0]
    previous_missing = not Acknowledgement.objects.filter(subject_key=parsed.previous).exists()
    exists = Acknowledgement.objects.filter(subject_key=f"{parsed.base}#{parsed.n}").exists()
    if current != CloseState.OPEN or previous_missing or exists:
        raise conflict(
            "subject_key",
            "A note can be replaced only after reconciliation is reopened, once, over an existing note.",
            "NOT_SUPERSEDABLE",
        )
