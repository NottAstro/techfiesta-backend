"""The constraint-name -> field map for concurrent operator conflicts (SD-87; 4.12b2 §D.2).

Matched by constraint name only, never by message text. Anything else is re-raised (a 500).
"""

from __future__ import annotations

from django.db import IntegrityError

from apps.accounts.integrity import constraint_name

from .errors import conflict

CONFLICT_BY_CONSTRAINT: dict[str, tuple[str, str]] = {
    "redemption_operator_one_live": ("account_id", "This Volunteer already has a live stall assignment."),
    "redemption_vendor_account_key": ("account_id", "That account already has a stall."),
}


def refusal_for(exc: IntegrityError):
    """The 409 `ApiError` for a mapped constraint, or None."""
    entry = CONFLICT_BY_CONSTRAINT.get(constraint_name(exc) or "")
    return conflict(entry[0], entry[1]) if entry else None
