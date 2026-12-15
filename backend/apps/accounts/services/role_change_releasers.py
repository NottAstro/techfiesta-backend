"""Registry of cross-module releasers run inside `staff_accounts.change_role` (4.12b2 §D.4, O-9).

Keeps `apps.accounts` free of imports from downstream modules. Every
registered releaser runs inside the `change_role` transaction under the locked target account row, so a
role-change rollback rolls the releaser's writes back with it.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable

from apps.accounts.models import Account

Releaser = Callable[..., None]
_REGISTRY: dict[str, Releaser] = {}


def register(name: str, releaser: Releaser) -> None:
    _REGISTRY[name] = releaser


def unregister(name: str) -> None:
    _REGISTRY.pop(name, None)


def registered() -> tuple[str, ...]:
    return tuple(sorted(_REGISTRY))


def run_all(
    target: Account,
    *,
    previous_role: str,
    new_role: str,
    actor: Account,
    correlation_id: uuid.UUID,
    reason: str,
    source_address: str | None,
) -> None:
    for name in sorted(_REGISTRY):
        _REGISTRY[name](
            target,
            previous_role=previous_role,
            new_role=new_role,
            actor=actor,
            correlation_id=correlation_id,
            reason=reason,
            source_address=source_address,
        )
