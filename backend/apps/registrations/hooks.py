"""A read-only seam for the analytics reports (4.14a1): facts about the registrations module that a report may
ask without importing its services."""

from __future__ import annotations


def payment_path_registered() -> bool:
    """True once 4.6b1 has registered its payment transitions (so Paid and Confirmed registrations exist)."""
    from . import payable

    return "success" in payable.TRANSITIONS
