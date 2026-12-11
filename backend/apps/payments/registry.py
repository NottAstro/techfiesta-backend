"""The handler registry: one payable per target type (PY-2, S-1).

Business apps register from `AppConfig.ready` through `apps.payments.api.register`. Tests replace the
registry's contents with `override()`; nothing in production code registers a test handler.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager

from django.core.exceptions import ImproperlyConfigured

from .payables import Payable
from .types import TargetType

_HANDLERS: dict[str, Payable] = {}


def register(handler: Payable) -> None:
    target_type = getattr(handler, "target_type", None)
    if target_type not in {t.value for t in TargetType}:
        raise ImproperlyConfigured(f"{target_type!r} is not a payment target type.")
    key = str(target_type)
    if key in _HANDLERS:
        raise ImproperlyConfigured(f"A payable is already registered for {key}.")
    _HANDLERS[key] = handler


def get(target_type: str) -> Payable | None:
    return _HANDLERS.get(str(target_type))


def registered() -> frozenset[str]:
    return frozenset(_HANDLERS)


@contextmanager
def override(handlers: Mapping[str, Payable] | None = None) -> Iterator[None]:
    """Replace the registry for the duration of the block (tests)."""
    previous = dict(_HANDLERS)
    _HANDLERS.clear()
    for key, handler in (handlers or {}).items():
        _HANDLERS[str(key)] = handler
    try:
        yield
    finally:
        _HANDLERS.clear()
        _HANDLERS.update(previous)
