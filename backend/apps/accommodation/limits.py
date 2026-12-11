"""The per-Admin limit on emergency welfare lookups (owner access policy, 11 December 17:30): 30 lookups in 15
minutes, fixed clock-aligned windows, fail closed (SD-40). The numbers are code constants here, not Admin
settings: loosening access to welfare data is not an Admin-editable value."""

from __future__ import annotations

import math

from apps.accounts.throttles import AttemptLimiter, Scope, hashed

LOOKUPS = Scope("welfare-lookup", "", "")  # sized by the constants below, never by a settings column
LIMIT = 30
WINDOW_MINUTES = 15


class LookupLimiter(AttemptLimiter):
    """`AttemptLimiter` with constant limits: `reserve(admin_id)` before the read, 429 once over."""

    def __init__(self, **kwargs) -> None:
        super().__init__(LOOKUPS, **kwargs)

    def _window(self, identifier: object) -> tuple[str, int, int, int]:
        seconds = WINDOW_MINUTES * 60
        now = self.clock()
        start = int(now // seconds) * seconds
        retry_after = max(1, math.ceil(start + seconds - now))
        key = f"rl:{self.scope.name}:{seconds}:{start}:{hashed(self.scope.name, identifier)}"
        return key, LIMIT, seconds, retry_after
