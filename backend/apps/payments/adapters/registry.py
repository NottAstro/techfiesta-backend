"""Choosing the adapter (PY-3). `TF_PAYMENT_PROVIDER` names it; production refuses `fake` (`prod.py` and the
`payments.E001` system check). A provider with no adapter built (the live one is a follow-up, OD-01) is
`AdapterUnavailable`, so initiation answers 503 and every webhook fails verification (fail closed)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from django.conf import settings

from .base import GatewayAdapter

_override: GatewayAdapter | None = None


class AdapterUnavailable(Exception):
    """No adapter is configured for the provider."""


def provider_name() -> str:
    return str(getattr(settings, "PAYMENT_PROVIDER", "none"))


def fake_allowed() -> bool:
    """The fake gateway may be used only when DEBUG is true or the test settings allow it (the `payments.E001`
    system check refuses to start anywhere else)."""
    return bool(settings.DEBUG or getattr(settings, "PAYMENT_FAKE_ALLOWED", False))


def get_adapter() -> GatewayAdapter:
    if _override is not None:
        return _override
    provider = provider_name()
    if provider == "fake":
        if not fake_allowed():  # owner requirement: no simulated success outside DEBUG and the test settings
            raise AdapterUnavailable("The fake payment gateway is not allowed with these settings.")
        from .fake import FakeAdapter

        return FakeAdapter()
    raise AdapterUnavailable(f"No payment adapter is available for provider {provider!r}.")


@contextmanager
def override(adapter: GatewayAdapter) -> Iterator[None]:
    """Replace the adapter for the duration of the block (tests)."""
    global _override
    previous = _override
    _override = adapter
    try:
        yield
    finally:
        _override = previous
