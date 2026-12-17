"""The fail-closed gates (plan 5.1 and 5.4). Every gate that applies to a stage is evaluated; any failure
refuses the request, and inside a batch halts the run.

| stage    | used by                                                              |
|----------|----------------------------------------------------------------------|
| preview  | the dry run (reports, never refuses)                                 |
| create   | the export, which is the first copy of real people's data            |
| download | releasing that copy                                                  |
| start    | the Admin's start                                                    |
| begin    | the end of the cooling-off                                           |
| resume   | the other Admin's resume                                             |
| batch    | every batch and FINALISE, under the run lock                         |

G-0 (the kill switch) and G-11 (the institution's approval) apply to every stage that creates, releases or
destroys anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.accommodation import purge_hooks as accommodation_hooks
from apps.accounts.models import Account, AccountState, Role, SecurityState
from apps.festival.models import PlatformSettings
from apps.reconciliation.closeout import closed_at

from . import errors, holds
from .models import Attestation, PurgeRun
from .types import ACTIVE_STATES, AttestationKind

ALL = frozenset({"preview", "create", "start", "begin", "resume", "batch"})
STAGES = {
    "G-0": ALL | {"download"},
    "G-1": ALL,
    "G-2": ALL,
    "G-3": ALL,
    "G-4": ALL,
    "G-5": frozenset({"preview", "create"}),
    "G-6": ALL,
    "G-7": ALL,
    "G-8": ALL,
    "G-9": frozenset({"preview", "start", "begin", "resume", "batch"}),
    "G-10": frozenset({"begin", "resume", "batch"}),
    "G-11": ALL | {"download"},
}

MESSAGES = {
    "PURGE_DISABLED": "The personal-data purge is switched off on this deployment.",
    "RETENTION_UNSET": "The personal-data retention period is not set.",
    "RETENTION_CHANGED": "The retention period changed after the purge was started.",
    "FESTIVAL_NOT_ENDED": "The festival has not ended.",
    "RECONCILIATION_NOT_CLOSED": "Reconciliation is not closed.",
    "RETENTION_NOT_ELAPSED": "The retention period has not passed.",
    "RUN_ACTIVE": "Another purge run is still active.",
    "PURGE_HELD": "A purge hold is on.",
    "WELFARE_RETENTION_PENDING": "The welfare retention period is unset or has not passed.",
    "ATTESTATION_MISSING": "The statement that no institutional hold applies is not recorded.",
    "NO_OTHER_ADMIN": "Another active Admin is needed.",
    "STARTER_INACTIVE": "The Admin who started the run is no longer an active Admin.",
    "INSTITUTIONAL_APPROVAL_MISSING": "The institution's approval is not recorded.",
    "APPROVAL_BY_STARTER": (
        "The institution's approval must be recorded by an Admin other than the one who starts the purge."
    ),
}
# Where the approval must come from a different Admin (owner decision 35): every stage that leads to deleting.
OTHER_ADMIN_APPROVAL_STAGES = frozenset({"start", "begin", "resume", "batch"})


@dataclass(frozen=True)
class Gate:
    id: str
    code: str
    ok: bool

    def as_dict(self) -> dict:
        return {"id": self.id, "code": self.code, "ok": self.ok, "message": MESSAGES[self.code]}


def today() -> date:
    return timezone.localdate()


def enabled() -> bool:
    return getattr(settings, "PRIVACY_PURGE_ENABLED", False) is True


def active_admins():
    return Account.objects.filter(
        role=Role.ADMIN, state=AccountState.ACTIVE, security_state=SecurityState.NONE
    )


def retention_days() -> int | None:
    return PlatformSettings.objects.values_list("personal_data_retention_days", flat=True).get(pk=1)


def due_date(closed, days) -> date | None:
    if closed is None or days is None:
        return None
    return timezone.localtime(closed).date() + timedelta(days=days)


def _latest_word(kind, ref: str) -> Attestation | None:
    return (
        Attestation.objects.filter(
            Q(kind=kind, run_ref=ref)
            | Q(kind=AttestationKind.REVOCATION, revokes=kind, run_ref__in={"", ref})
        )
        .order_by("-id")
        .first()
    )


def standing(kind, run: PurgeRun | None, closed: datetime | None = None) -> bool:
    """Is the latest word on `kind` a statement? For a run, only a statement naming it counts. Before a run
    exists (dry run, create) it is a statement naming no run, given since the last run was created and since
    the current reconciliation close-out. A withdrawal naming no run counts in both cases."""
    latest = _latest_word(kind, run.ref if run is not None else "")
    if latest is None or latest.kind != kind:
        return False
    if run is None:
        if closed is not None and latest.created_at <= closed:
            return False
        last = PurgeRun.objects.order_by("-id").values_list("created_at", flat=True).first()
        return last is None or latest.created_at > last
    return True


def evaluate(
    stage: str, *, run: PurgeRun | None = None, actor_id: int | None = None, lock: bool = False
) -> list[Gate]:
    """`lock=True` (inside a write transaction) holds the reconciliation close-out against a reopen."""
    days = retention_days()
    end = PlatformSettings.objects.values_list("festival_end_date", flat=True).get(pk=1)
    closed = closed_at(lock=lock)
    due = due_date(closed, days)
    starter = run.started_by_id if run is not None else None

    def retention() -> tuple[str, bool]:
        if days is None:
            return "RETENTION_UNSET", False
        if run is not None and run.retention_days_at_start not in (None, days):
            return "RETENTION_CHANGED", False
        return "RETENTION_UNSET", True

    def welfare() -> bool:
        return accommodation_hooks.retention_pending(today()) == 0

    def other_admin() -> bool:
        me = starter if starter is not None else actor_id
        return active_admins().exclude(pk=me).exists()

    def attested(kind) -> bool:
        return standing(kind, run, closed)

    def approval() -> tuple[str, bool]:
        kind = AttestationKind.INSTITUTIONAL_PURGE_APPROVAL
        if not attested(kind):
            return "INSTITUTIONAL_APPROVAL_MISSING", False
        me = starter if starter is not None else actor_id
        if stage in OTHER_ADMIN_APPROVAL_STAGES and _latest_word(kind, run.ref).actor_id == me:
            return "APPROVAL_BY_STARTER", False
        return "INSTITUTIONAL_APPROVAL_MISSING", True

    checks = {
        "G-0": lambda: ("PURGE_DISABLED", enabled()),
        "G-1": retention,
        "G-2": lambda: ("FESTIVAL_NOT_ENDED", end is not None and today() > end),
        "G-3": lambda: ("RECONCILIATION_NOT_CLOSED", closed is not None),
        "G-4": lambda: ("RETENTION_NOT_ELAPSED", due is not None and today() >= due),
        "G-5": lambda: ("RUN_ACTIVE", not PurgeRun.objects.filter(state__in=ACTIVE_STATES).exists()),
        "G-6": lambda: ("PURGE_HELD", not holds.active()),
        "G-7": lambda: ("WELFARE_RETENTION_PENDING", welfare()),
        "G-8": lambda: ("ATTESTATION_MISSING", attested(AttestationKind.SD92_NO_INSTITUTIONAL_HOLD)),
        "G-9": lambda: ("NO_OTHER_ADMIN", other_admin()),
        "G-10": lambda: ("STARTER_INACTIVE", active_admins().filter(pk=starter).exists()),
        "G-11": approval,
    }
    # G-5 is read last. Each check is its own statement, and a run another Admin creates in between also
    # makes the statements (G-8, G-11) read as missing: reading "active run" afterwards reports RUN_ACTIVE,
    # which comes first in the list, and not the misleading second reason.
    results = {
        ident: checks[ident]()
        for ident in sorted(checks, key=lambda ident: ident == "G-5")
        if stage in STAGES[ident]
    }
    return [Gate(ident, *results[ident]) for ident in checks if ident in results]


def failures(stage: str, **kwargs) -> list[Gate]:
    return [gate for gate in evaluate(stage, **kwargs) if not gate.ok]


def require(stage: str, **kwargs) -> None:
    """409 with the first failing gate's code (and every failing code)."""
    failed = failures(stage, **kwargs)
    if failed:
        raise errors.refused(
            failed[0].code, MESSAGES[failed[0].code], extra={"gates": [g.code for g in failed]}
        )
