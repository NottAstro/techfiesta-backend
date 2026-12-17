"""The configuration stamp (4.1 plan S-4; FR-CFG-14, FR-CFG-15).

A record that is governed by the platform settings stores `config_stamp().version` in a column named
`settings_version` (a foreign key to `PlatformSettingsHistory.version`) together with the effective values it
used. The stamp is one unlocked read of the settings row: the version and the values come from the same
statement, so they never disagree. FR-CFG-14 asks for provenance, not serialisation against Admin edits, so no
lock is taken. `day_labels` live in another table and are not part of the stamp.

Convention for every later slice (mapping of SRS 16.2 `config_version`, plan 3.6):

    settings_version = models.ForeignKey(
        "festival.PlatformSettingsHistory", to_field="version", db_column="settings_version",
        on_delete=models.PROTECT, related_name="+")
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from . import registry
from .models import (
    CHALLENGE_SETTING_FIELDS,
    COIN_SETTING_FIELDS,
    FESTIVAL_SETTING_FIELDS,
    SETTING_FIELDS,
    SIDEQUEST_SETTING_FIELDS,
    PlatformSettings,
)


@dataclass(frozen=True)
class ConfigStamp:
    version: int
    values: dict[str, Any]  # JSON-native (S-2): the integers, the 4.1 fields and the 4.4a coin settings


def config_stamp() -> ConfigStamp:
    columns = (*SETTING_FIELDS, *FESTIVAL_SETTING_FIELDS, *COIN_SETTING_FIELDS, *SIDEQUEST_SETTING_FIELDS)
    columns += CHALLENGE_SETTING_FIELDS
    row = PlatformSettings.objects.values("version", *columns).get(pk=1)
    return ConfigStamp(
        version=row["version"], values={name: registry.to_json(name, row[name]) for name in columns}
    )
