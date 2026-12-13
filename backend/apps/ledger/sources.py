"""Typed source references (LG-9; ARCHITECTURE section 5; FR-LDG-3 "source reference").

An entry names the business event that caused it as `(source_type, source_id)`. The set of source types is a
registry that each consumer slice extends when it is built (`register`); a posting that names an unregistered
type raises `LedgerMisuse`. `hold` and `entry` are built in: a settlement or release is keyed by its hold, a
reversal by the entry it reverses (plan section 5.4). Tests register `probe`.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .errors import LedgerMisuse

TYPE_PATTERN = re.compile(r"^[a-z_]{1,32}$", re.ASCII)
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$", re.ASCII)

_REGISTRY: dict[str, str] = {
    "hold": "A ledger hold (settlement and release keys)",
    "entry": "A ledger entry (reversals)",
}


def register(source_type: str, description: str) -> None:
    """Called by a consumer slice (from its AppConfig.ready()) for each kind of business event it posts
    for."""
    if not TYPE_PATTERN.fullmatch(source_type):
        raise LedgerMisuse("A source type is lower-case letters and underscores, at most 32 characters.")
    _REGISTRY[source_type] = description


# 4.6f RF-13 / ED-11: which event, if any, a source belongs to. A consumer slice registers one resolver per
# source type that is tied to an event; a correction that touches an entry of a SETTLED event is refused
# (`corrections.guard_event_not_settled`). The ledger imports nothing from `events`: the resolver does it.
_EVENT_RESOLVERS: dict[str, Callable[[str], int | None]] = {}


def register_event_resolver(source_type: str, resolver: Callable[[str], int | None]) -> None:
    """`resolver(source_id) -> event id | None` for a registered source type. Idempotent per type."""
    describe(source_type)  # unregistered -> LedgerMisuse
    _EVENT_RESOLVERS[source_type] = resolver


def unregister_event_resolver(source_type: str) -> None:
    _EVENT_RESOLVERS.pop(source_type, None)


def resolve_event(source_type: str, source_id: str) -> int | None:
    """The event id the source belongs to, or None (no resolver registered, or the source has no event)."""
    resolver = _EVENT_RESOLVERS.get(source_type)
    return None if resolver is None else resolver(source_id)


def describe(source_type: str) -> str:
    try:
        return _REGISTRY[source_type]
    except KeyError:
        raise LedgerMisuse(f"The source type {source_type!r} is not registered.") from None


def is_registered(source_type: str) -> bool:
    return source_type in _REGISTRY


@dataclass(frozen=True)
class Source:
    type: str
    id: str

    def __post_init__(self) -> None:
        if not isinstance(self.type, str) or not isinstance(self.id, str):
            raise LedgerMisuse("A source is a pair of strings.")
        describe(self.type)  # unregistered -> LedgerMisuse
        if not ID_PATTERN.fullmatch(self.id):
            raise LedgerMisuse(
                "A source id is letters, digits, underscore and hyphen, at most 64 characters."
            )
