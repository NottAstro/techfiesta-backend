"""Hooks from `accounts` into higher apps (4.6c1 TM-17, ED-07; plan section 5.8).

`accounts` is below `registrations` in the import direction (ARCHITECTURE section 4), so it cannot call a
team service. A higher app registers a function here from its `AppConfig.ready()`; the two account events that
give a person a SAP ID that can already be named by a team slot (a verified NMIMS activation, a confirmed
SAP ID change) call every registered function INSIDE their own transaction, after the change is saved.

A hook that raises fails the whole transaction (the activation or the change rolls back, its OTP is not
consumed, and the user may retry): a held slot must never be left unbound by a silent fault. The functions
are expected to be tiny, never to send anything outside the database, and to take only locks that sort after
the account row the caller already holds `FOR UPDATE`.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from .models import Account

SapAcquiredHook = Callable[..., None]
ProfileChangedHook = Callable[..., None]

ACTIVATION = "ACTIVATION"
SAP_CHANGE = "SAP_CHANGE"

_sap_acquired: list[SapAcquiredHook] = []
_profile_changed: list[ProfileChangedHook] = []


def register_on_sap_acquired(fn: SapAcquiredHook) -> None:
    """Register `fn(*, account, correlation_id, cause)`; registering the same function twice is a no-op."""
    if fn not in _sap_acquired:
        _sap_acquired.append(fn)


def run_sap_acquired(*, account: Account, correlation_id: uuid.UUID, cause: str) -> None:
    """Call every registered function; an exception propagates (fail closed)."""
    for fn in tuple(_sap_acquired):
        fn(account=account, correlation_id=correlation_id, cause=cause)


def register_on_profile_changed(fn: ProfileChangedHook) -> None:
    """Register `fn(*, account, changed_fields, correlation_id, source_address)` (4.6c2 FR-TEAM-51)."""
    if fn not in _profile_changed:
        _profile_changed.append(fn)


def run_profile_changed(
    *, account: Account, changed_fields: list[str], correlation_id: uuid.UUID, source_address: str | None
) -> None:
    """Call every registered profile-changed hook inside the update transaction (fail closed)."""
    for fn in tuple(_profile_changed):
        fn(
            account=account,
            changed_fields=changed_fields,
            correlation_id=correlation_id,
            source_address=source_address,
        )
