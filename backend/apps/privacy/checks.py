"""System check `privacy.E001`: every model is in the personal-data inventory (PG-3)."""

from __future__ import annotations

from django.core.checks import Error, register

from . import inventory


@register()
def personal_data_inventory(app_configs, **kwargs):
    return [
        Error(
            f"Personal-data inventory: {problem}",
            hint="Classify it in apps/privacy/inventory.py (PURGE, KEEP or NOT_PERSONAL).",
            id="privacy.E001",
        )
        for problem in inventory.problems()
    ]
