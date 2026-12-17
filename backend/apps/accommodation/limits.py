"""The per-Admin limit on emergency welfare lookups (owner access policy, 11 December 17:30): 30 lookups in 15
minutes, fixed clock-aligned windows, fail closed (SD-40). The numbers are code constants here, not Admin
settings: loosening access to welfare data is not an Admin-editable value."""

from __future__ import annotations

import math

from apps.accounts.throttles import AttemptLimiter, Scope, hashed

LOOKUPS = Scope("welfare-lookup", "", "")  # sized by the constants below, never by a settings column
LIMIT = 30
WINDOW_MINUTES = 15


SHEETS = Scope("welfare-sheet", "", "")
SHEET_LIMIT = 5  # 4.13d: the emergency sheet carries every accepted stay's welfare data
SHEET_WINDOW_MINUTES = 60

EXPORTS = Scope("warden-export", "", "")
EXPORT_LIMIT = 5  # the warden export carries every accepted stay's personal data
EXPORT_WINDOW_MINUTES = 60


class LookupLimiter(AttemptLimiter):
    """`AttemptLimiter` with constant limits: `reserve(admin_id)` before the read, 429 once over."""

    def _limits(self) -> tuple[int, int]:
        return LIMIT, WINDOW_MINUTES  # read at call time

    def __init__(self, scope: Scope = LOOKUPS, **kwargs) -> None:
        super().__init__(scope, **kwargs)

    def _window(self, identifier: object) -> tuple[str, int, int, int]:
        limit, window_minutes = self._limits()
        seconds = window_minutes * 60
        now = self.clock()
        start = int(now // seconds) * seconds
        retry_after = max(1, math.ceil(start + seconds - now))
        key = f"rl:{self.scope.name}:{seconds}:{start}:{hashed(self.scope.name, identifier)}"
        return key, limit, seconds, retry_after


class SheetLimiter(LookupLimiter):
    """Emergency sheet downloads: 5 per Admin per hour, fail closed."""

    def _limits(self) -> tuple[int, int]:
        return SHEET_LIMIT, SHEET_WINDOW_MINUTES

    def __init__(self, **kwargs) -> None:
        super().__init__(SHEETS, **kwargs)


class ExportLimiter(LookupLimiter):
    """Warden exports: 5 per Admin per hour, fail closed."""

    def _limits(self) -> tuple[int, int]:
        return EXPORT_LIMIT, EXPORT_WINDOW_MINUTES

    def __init__(self, **kwargs) -> None:
        super().__init__(EXPORTS, **kwargs)
