"""The explicit holds registry (PG-27, G-6). A hold that is on refuses every purge action. A test fails when
any model gains a `*_purge_hold` or `*_legal_hold` field that is not registered here, so a new hold cannot
fail open."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from django.apps import apps

PLANNED, BUILT = "PLANNED", "BUILT"


@dataclass(frozen=True)
class Hold:
    name: str
    model: str
    field: str
    status: str
    reader: Callable[[], bool]


def _column_reader(model: str, field: str) -> Callable[[], bool]:
    def held() -> bool:
        cls = apps.get_model(model)
        if field not in {f.name for f in cls._meta.concrete_fields}:
            return False  # not built yet (PLANNED)
        return cls.objects.filter(**{field: True}).exists()

    return held


HOLDS: list[Hold] = [
    # CADO section 4: planned for 4.13w, not built.
    Hold(
        "welfare_purge_hold",
        "accommodation.Settings",
        "welfare_purge_hold",
        PLANNED,
        _column_reader("accommodation.Settings", "welfare_purge_hold"),
    ),
]


def active() -> list[str]:
    return [hold.name for hold in HOLDS if hold.reader()]


def unregistered_fields(models=None) -> list[str]:
    """Every `*_purge_hold` / `*_legal_hold` field that no registry entry reads."""
    known = {(h.model.lower(), h.field) for h in HOLDS}
    found = []
    for model in models if models is not None else apps.get_models():
        for field in model._meta.concrete_fields:
            if field.name.endswith(("_purge_hold", "_legal_hold")):
                if (model._meta.label_lower, field.name) not in known:
                    found.append(f"{model._meta.label}.{field.name}")
    return found
