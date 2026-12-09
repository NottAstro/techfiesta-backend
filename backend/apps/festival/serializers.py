"""Payloads of the Admin configuration endpoint (SRS §15.4a `GET`/`PATCH /api/admin/config`; TB-02, TB-54).

`PATCH` carries the `version` the Admin edited (SD-38), a mandatory `reason` (FR-AUD-2, FR-CFG-13) and any
subset of the 19 Phase 2 settings. Values must be JSON integers: floats, numeric strings and booleans are
refused rather than coerced. Unknown fields are refused, so a misspelt setting never silently does nothing.
Value rules beyond the type (greater than zero, staff inactivity shorter than participant inactivity) are the
service's, so they hold for every caller.
"""

from __future__ import annotations

from rest_framework import serializers

from apps.core.fields import StrictIntegerField

from .models import SETTING_FIELDS
from .service import MAX_STORABLE


class ConfigUpdateSerializer(serializers.Serializer):
    version = StrictIntegerField(min_value=1, max_value=MAX_STORABLE)
    reason = serializers.CharField(max_length=2000, trim_whitespace=True)

    def get_fields(self):
        fields = super().get_fields()
        for name in SETTING_FIELDS:
            fields[name] = StrictIntegerField(required=False, min_value=None)
        return fields

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: "Not an editable setting." for name in unknown})
        return attrs

    @property
    def changes(self) -> dict[str, int]:
        return {name: value for name, value in self.validated_data.items() if name in SETTING_FIELDS}


def config_payload(settings_row) -> dict:
    """The response body's `config` and `version`: every editable setting, nothing else."""
    return {
        "config": {name: getattr(settings_row, name) for name in SETTING_FIELDS},
        "version": settings_row.version,
    }
