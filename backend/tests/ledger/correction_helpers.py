"""TEST-ONLY helpers for the 4.4b correction tests. Test modules import these absolutely
(`from tests.ledger.correction_helpers import ...`): `tests/` has no `__init__.py` files."""

from __future__ import annotations

import json
import uuid

import pytest
from django.conf import settings
from django.test import Client

from apps.accounts.models import Account, Role
from apps.audit.models import AuditLog
from apps.core.errors import ApiError
from apps.festival import service as festival_service
from apps.festival.models import PlatformSettings
from apps.ledger import corrections
from apps.ledger.corrections import Kind
from apps.ledger.models import AdjustmentRequest, Hold, LedgerEntry, ReversalRequest
from tests.ledger.helpers import cid, make_staff

THRESHOLD = "manual_adjustment_approval_threshold"
ADJUST = "/api/admin/coins/adjust"
REVERSALS = "/api/admin/coins/reversals"
ADJUSTMENTS = "/api/admin/coins/adjustments"


def new_key() -> str:
    return "key-" + uuid.uuid4().hex[:20]


def admin() -> Account:
    return make_staff(Role.ADMIN)


def manager() -> Account:
    return make_staff(Role.COIN_MANAGER)


def set_threshold(by: Account, value: int | None) -> None:
    """The threshold through the real configuration path, so its history snapshot exists (`ledger_verify`
    checks each request's `threshold_seen` against it, review M-2)."""
    row = PlatformSettings.objects.get(pk=1)
    if getattr(row, THRESHOLD) == value:
        return
    festival_service.update_settings(
        {THRESHOLD: value},
        expected_version=row.version,
        actor=by,
        reason="Threshold for the test",
        correlation_id=cid(),
    )


def adjust(
    actor: Account,
    participant: Account,
    *,
    kind: str = "MANUAL_CREDIT",
    amount: int = 50,
    reason: str | None = "Goodwill gesture",
    direction: str | None = None,
    linked: str | None = None,
    key: str | None = None,
    correlation=None,
):
    return corrections.request_adjustment(
        actor_id=actor.pk,
        unique_user_id=participant.unique_user_id,
        kind=kind,
        amount=amount,
        reason=reason,
        direction=direction,
        linked_transaction_id=linked,
        request_key=key if key is not None else new_key(),
        correlation_id=correlation or cid(),
    )


def reverse(
    actor: Account, entry_ref: str, *, reason: str | None = "Entered in error", key: str | None = None
):
    return corrections.request_reversal(
        actor_id=actor.pk,
        transaction_id=entry_ref,
        reason=reason,
        request_key=key if key is not None else new_key(),
        correlation_id=cid(),
    )


def approve(actor: Account, outcome_or_row, *, note: str | None = None, table: Kind | None = None):
    row = getattr(outcome_or_row, "request", outcome_or_row)
    return corrections.approve(
        actor_id=actor.pk, table=table or table_of(row), ref=row.ref, note=note, correlation_id=cid()
    )


def reject(
    actor: Account, outcome_or_row, *, reason: str | None = "Not justified", table: Kind | None = None
):
    row = getattr(outcome_or_row, "request", outcome_or_row)
    return corrections.reject(
        actor_id=actor.pk, table=table or table_of(row), ref=row.ref, reason=reason, correlation_id=cid()
    )


def cancel(actor: Account, outcome_or_row, *, reason: str | None = "No longer needed", table=None):
    row = getattr(outcome_or_row, "request", outcome_or_row)
    return corrections.cancel(
        actor_id=actor.pk, table=table or table_of(row), ref=row.ref, reason=reason, correlation_id=cid()
    )


def table_of(row) -> Kind:
    return Kind.ADJUSTMENT if isinstance(row, AdjustmentRequest) else Kind.REVERSAL


def refused(call) -> ApiError:
    """Run `call`, which must raise an `ApiError`; return it."""
    with pytest.raises(ApiError) as raised:
        call()
    return raised.value


def fresh(row):
    """The request row as stored now."""
    return type(row).objects.get(pk=row.pk)


class Snapshot:
    """Everything a refused or pending call must leave alone: entries, holds, request rows, audit rows and the
    participant's balance (FR-LDG-16: a pending request moves no coin and holds none)."""

    def __init__(self, participant: Account) -> None:
        self.participant = participant
        self.before = self._read()

    def _read(self) -> tuple:
        from tests.ledger.helpers import state_of

        return (
            LedgerEntry.objects.count(),
            Hold.objects.count(),
            AdjustmentRequest.objects.count(),
            ReversalRequest.objects.count(),
            AuditLog.objects.count(),
            state_of(self.participant),
        )

    def unchanged(self) -> bool:
        return self._read() == self.before


def entry_audits(participant: Account) -> int:
    return AuditLog.objects.filter(action="coins.entry_written", participant=participant).count()


# --- HTTP ---------------------------------------------------------------------------------------------------


def call(client: Client, method: str, url: str, body=None, *, key: str | None = None, raw: bool = False):
    """One request with the CSRF header and, when given, an Idempotency-Key. `raw` sends `body` as text."""
    headers = {"HTTP_X_CSRFTOKEN": client.cookies[settings.CSRF_COOKIE_NAME].value}
    if key is not None:
        headers["HTTP_IDEMPOTENCY_KEY"] = key
    if method == "GET":
        return client.get(url)
    payload = body if raw else json.dumps({} if body is None else body)
    return client.generic(method, url, payload, "application/json", **headers)


def restore_leaf(executor) -> None:
    """Bring the schema back to its leaf migrations after a test unapplied some (the leaves come from the
    loader, so a later migration needs no edit here). Deliberate change (4.12a plan section 13.2): every app,
    not only `ledger`, because `redemption` and `predictions` (4.10 review M-5) depend on `ledger`."""
    executor.loader.build_graph()
    executor.migrate(executor.loader.graph.leaf_nodes())
