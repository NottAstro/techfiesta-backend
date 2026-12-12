"""A cheap per-Admin ceiling on the analytics routes (review L7). The reports aggregate large tables, so a
runaway client (a refresh loop) must not load the database. 120 requests a minute per Admin is well above
the Home page's nine group calls plus refreshes. It FAILS CLOSED like every limiter here (SD-40): if
the store is unavailable the request is refused with 503, never let through."""

from __future__ import annotations

import math

from apps.accounts.throttles import AttemptLimiter, Scope, hashed

SCOPE = Scope("analytics-read", "", "")
LIMIT = 120
WINDOW_SECONDS = 60


class AnalyticsLimiter(AttemptLimiter):
    def __init__(self, **kwargs) -> None:
        super().__init__(SCOPE, **kwargs)

    def _window(self, identifier: object) -> tuple[str, int, int, int]:
        now = self.clock()
        start = int(now // WINDOW_SECONDS) * WINDOW_SECONDS
        key = f"rl:{self.scope.name}:{WINDOW_SECONDS}:{start}:{hashed(self.scope.name, identifier)}"
        return key, LIMIT, WINDOW_SECONDS, max(1, math.ceil(start + WINDOW_SECONDS - now))
