"""Payloads of the Admin configuration endpoint (SRS §15.4a `GET`/`PATCH /api/admin/config`; TB-02, TB-54).

`PATCH` carries the `version` the Admin edited (SD-38), a mandatory `reason` (FR-AUD-2, FR-CFG-13) and any
subset of the editable settings: the 19 Phase 2 integers, the 4.1 calendar, info and social-link fields, and
`day_labels` (4.1 plan 5.4). The 19 must be JSON integers: floats, numeric strings and booleans are refused
rather than coerced. The 4.1 fields arrive as raw JSON and are typed strictly by the registry
(`registry.py`). Unknown fields (`days` included, it is derived) are refused, so a misspelt setting never
silently does nothing. Value rules beyond the type are the service's, so they hold for every caller.

The catalogue serializers (campuses, event categories; 4.1 S-10) are strict in the same way.
"""

from __future__ import annotations

from rest_framework import serializers

from apps.core.fields import StrictIntegerField

from . import days, registry
from .models import (
    CHALLENGE_SETTING_FIELDS,
    COIN_SETTING_FIELDS,
    FESTIVAL_SETTING_FIELDS,
    PRIVACY_SETTING_FIELDS,
    SETTING_FIELDS,
    SIDEQUEST_SETTING_FIELDS,
    Campus,
    EventCategory,
)
from .service import MAX_STORABLE, snapshot


class ConfigUpdateSerializer(serializers.Serializer):
    version = StrictIntegerField(min_value=1, max_value=MAX_STORABLE)
    reason = serializers.CharField(max_length=2000, trim_whitespace=True)

    def get_fields(self):
        fields = super().get_fields()
        for name in SETTING_FIELDS:
            fields[name] = StrictIntegerField(required=False, min_value=None)
        for name in (
            *FESTIVAL_SETTING_FIELDS,
            *COIN_SETTING_FIELDS,
            *SIDEQUEST_SETTING_FIELDS,
            *PRIVACY_SETTING_FIELDS,
            *CHALLENGE_SETTING_FIELDS,
            registry.DAY_LABELS,
        ):
            fields[name] = serializers.JSONField(required=False, allow_null=True)  # typed by the registry
        return fields

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: "Not an editable setting." for name in unknown})
        return attrs

    @property
    def changes(self) -> dict[str, object]:
        return {name: value for name, value in self.validated_data.items() if name in registry.EDITABLE}


def config_payload(settings_row) -> dict:
    """The response body (5.4): `config` (every editable setting, JSON-native), the derived read-only `days`
    and `version`."""
    labels = days.stored_labels()
    start, end = settings_row.festival_start_date, settings_row.festival_end_date
    count = days.day_count(start, end)
    config = snapshot(settings_row, [(labels[i] if i < len(labels) else None) for i in range(count)])
    return {"config": config, "days": days.day_entries(start, end, labels), "version": settings_row.version}


class CatalogueCreateSerializer(serializers.Serializer):
    """`POST /api/admin/campuses` and `/event-categories`: `name`, optional `display_order`, `reason`; nothing
    else (5.4). Value rules (length, control characters, duplicates) are the service's."""

    name = serializers.JSONField()
    display_order = serializers.JSONField(required=False)
    reason = serializers.CharField(max_length=2000, trim_whitespace=True)

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: "Not an editable field." for name in unknown})
        return attrs


class CatalogueUpdateSerializer(serializers.Serializer):
    """`PATCH .../:id`: `reason` plus any of `name`, `display_order`, `is_active`."""

    name = serializers.JSONField(required=False)
    display_order = serializers.JSONField(required=False)
    is_active = serializers.JSONField(required=False)
    reason = serializers.CharField(max_length=2000, trim_whitespace=True)

    def validate(self, attrs):
        unknown = sorted(set(self.initial_data) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({name: "Not an editable field." for name in unknown})
        return attrs

    @property
    def changes(self) -> dict[str, object]:
        return {k: v for k, v in self.validated_data.items() if k != "reason"}


def catalogue_payload(entry: Campus | EventCategory) -> dict:
    return {
        "id": entry.pk,
        "name": entry.name,
        "display_order": entry.display_order,
        "is_active": entry.is_active,
        "created_at": entry.created_at.isoformat(),
        "updated_at": entry.updated_at.isoformat(),
    }
