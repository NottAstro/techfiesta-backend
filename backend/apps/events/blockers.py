"""The FR-CFG-17 blocker registry (plan §5.5; E-18, E-31).

Later slices register read-only providers per target state (4.6d the pending team confirmations, 4.8c
`sidequest.unresolved_flags`; all for ADMIN_FINALIZED; 4.6f `results.open_orders` for RESULTS_PENDING and the
ED-11 set for SETTLED). Slice 4.10
corrects the 4.3 table (4.10 plan F-2, SD-120 C3): prediction holds are NOT unsettled holds, because a
market settles only once the event is ADMIN_FINALIZED, so a `predictions.active_holds` provider for
ADMIN_FINALIZED would deadlock every event with a staked market. Instead `predictions.unresolved_markets` is
registered for SETTLED, and the event's move to RESULTS_PENDING closes every OPEN market through
`events.transition_hooks`. Providers are evaluated inside the transition, under the event row lock and the
event's gate row, and fail closed.

Provider contract (each provider slice proves it with a shared contract test):
1. Read-only: a provider writes nothing and takes no lock beyond what reading needs.
2. Serialised with the check: any operation that can *create* a blocker for event E first calls
   `lock_gate_for_creation(E)` (gate row `FOR SHARE`, then the event state is re-read in a new statement and
   the caller refuses to create a blocker for an event that has reached the target state). The transition
   holds the event `FOR NO KEY UPDATE` and then the gate `FOR NO KEY UPDATE` while it runs the providers. The
   two gate locks conflict, so a blocker cannot appear between the check and the commit, and the event row
   (the capacity counter) is never locked by a creator for this purpose.
3. Bounded and private: at most 50 refs plus a total count; public refs or ids only, no personal data.
4. Fail closed: a provider exception aborts the transition (`BlockerProviderError`; the endpoint answers
   SERVER_ERROR and logs the provider's key).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from . import locks
from .models import RegisterableEvent

logger = logging.getLogger(__name__)
MAX_REFS = 50


@dataclass(frozen=True)
class Blocker:
    kind: str  # e.g. "sidequest.unresolved_flags"
    count: int
    message: str  # names the blocking items; no personal data
    refs: tuple[str, ...] = ()  # public refs only, at most MAX_REFS
    link: str | None = None  # portal path to resolve them

    def as_json(self) -> dict:
        return {
            "kind": self.kind,
            "count": self.count,
            "message": self.message,
            "refs": list(self.refs[:MAX_REFS]),
            "link": self.link,
        }


Provider = Callable[[RegisterableEvent], Iterable[Blocker]]
_PROVIDERS: dict[str, list[Provider]] = {}


class BlockerProviderError(Exception):
    """A provider raised: the transition is refused (fail closed)."""


def register(target_state: str, provider: Provider) -> Provider:
    """Register `provider` for `target_state`. Idempotent."""
    providers = _PROVIDERS.setdefault(target_state, [])
    if provider not in providers:
        providers.append(provider)
    return provider


def unregister(target_state: str, provider: Provider) -> None:
    if provider in _PROVIDERS.get(target_state, []):
        _PROVIDERS[target_state].remove(provider)


def has_providers(target_state: str) -> bool:
    return bool(_PROVIDERS.get(target_state))


def blockers_for(event: RegisterableEvent, target_state: str) -> list[Blocker]:
    found: list[Blocker] = []
    for provider in list(_PROVIDERS.get(target_state, [])):
        key = f"{getattr(provider, '__module__', '?')}.{getattr(provider, '__qualname__', repr(provider))}"
        try:
            found.extend(provider(event))
        except Exception as exc:  # noqa: BLE001  (fail closed: any provider fault refuses the move)
            logger.error("FR-CFG-17 blocker provider %s failed", key, exc_info=exc)
            raise BlockerProviderError(key) from exc
    return found


def lock_gate_for_creation(event_id: int) -> str | None:
    """For a blocker creator: take the event's gate row `FOR SHARE`, then re-read the event's state in a new
    statement and return it (None when the event or its gate does not exist). The caller refuses to create a
    blocker for an event that has already reached the target state."""
    if not locks.lock_gate(event_id, locks.SHARE):
        return None
    return RegisterableEvent.objects.filter(pk=event_id).values_list("state", flat=True).first()


def lock_gate_for_check(event: RegisterableEvent) -> None:
    """For `lifecycle.transition`, after its event (G8) lock: the gate `FOR NO KEY UPDATE` (G8g)."""
    locks.lock_gate(event.pk, locks.NO_KEY_UPDATE)
