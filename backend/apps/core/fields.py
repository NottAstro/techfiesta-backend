"""Money and coin serializer fields (FR-API-9, FR-DATA-19, FR-LDG-4).

Money is an integer number of paise and coins are whole numbers. Only JSON integers are accepted: floats
(even 12.0), decimals, numeric strings and booleans are refused rather than coerced, so no fractional value
can slip in.
"""

from __future__ import annotations

from rest_framework import serializers


class StrictIntegerField(serializers.IntegerField):
    default_error_messages = {"not_integer": "A whole number is required."}

    def __init__(self, **kwargs):
        kwargs.setdefault("min_value", 0)
        super().__init__(**kwargs)

    def to_internal_value(self, data):
        if isinstance(data, bool) or not isinstance(data, int):
            self.fail("not_integer")
        return super().to_internal_value(data)


class PaiseField(StrictIntegerField):
    """An amount of money in integer paise (FR-API-9, FR-DATA-19)."""


class CoinField(StrictIntegerField):
    """A whole number of coins (FR-API-9, FR-LDG-4)."""
