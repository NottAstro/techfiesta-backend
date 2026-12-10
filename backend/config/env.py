"""Environment access for settings.

Secrets and deployment values come only from the environment (NFR-SEC-4). This is a deliberately small,
stdlib-only helper: no third-party env library is needed because `uv run --env-file` loads `.env` locally and
the deployment platform injects variables in production.
"""

from __future__ import annotations

import os

from django.core.exceptions import ImproperlyConfigured

_REQUIRED = object()


def env(name: str, default: str | object = _REQUIRED) -> str:
    """Return the variable's value; raise ImproperlyConfigured if it is required and missing or empty."""
    value = os.environ.get(name, "")
    if value != "":
        return value
    if default is _REQUIRED:
        raise ImproperlyConfigured(f"Required environment variable {name} is not set.")
    return str(default)


def env_list(name: str, default: str = "") -> list[str]:
    """Comma-separated list; blanks are dropped."""
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]
