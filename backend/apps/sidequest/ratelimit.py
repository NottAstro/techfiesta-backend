"""The lab lookup rate limit (SQ-8, SD-40, A.12): per operator, fixed clock-aligned windows, FAIL CLOSED (a
store outage refuses the request with 503, never allows it). It reuses the `AttemptLimiter` store and key
hashing of `apps.accounts.throttles`, but is sized by `SideQuestSettings` (`lookup_limit_per_window`,
`lookup_window_minutes`), read on every check so an Admin's change applies to the very next request."""

from __future__ import annotations

import math

from apps.accounts.throttles import AttemptLimiter, Scope, hashed

from .models import SideQuestSettings

LAB_LOOKUPS = Scope("sidequest-lookup", "lookup_limit_per_window", "lookup_window_minutes")
PARTICIPANT_UPLOADS = Scope("participant-upload", "upload_limit", "upload_window")
PARTICIPANT_UPLOAD_LIMIT = 10
PARTICIPANT_UPLOAD_SECONDS = 3600


class LookupLimiter(AttemptLimiter):
    def __init__(self, **kwargs) -> None:
        super().__init__(LAB_LOOKUPS, **kwargs)

    def _window(self, identifier: object) -> tuple[str, int, int, int]:
        row = SideQuestSettings.objects.get(pk=1)
        limit = row.lookup_limit_per_window
        seconds = row.lookup_window_minutes * 60
        now = self.clock()
        start = int(now // seconds) * seconds
        retry_after = max(1, math.ceil(start + seconds - now))
        key = f"rl:{self.scope.name}:{seconds}:{start}:{hashed(self.scope.name, identifier)}"
        return key, limit, seconds, retry_after


class ParticipantUploadLimiter(AttemptLimiter):
    """4.8e / 4.9 (§5.5): 10 uploads per participant per hour across Mystery PHOTO & Challenge evidence,
    fail-closed (SD-40; 429 RATE_LIMITED / 503 STORE_UNAVAILABLE)."""

    def __init__(self, **kwargs) -> None:
        super().__init__(PARTICIPANT_UPLOADS, **kwargs)

    def _window(self, identifier: object) -> tuple[str, int, int, int]:
        limit = PARTICIPANT_UPLOAD_LIMIT
        seconds = PARTICIPANT_UPLOAD_SECONDS
        now = self.clock()
        start = int(now // seconds) * seconds
        retry_after = max(1, math.ceil(start + seconds - now))
        key = f"rl:{self.scope.name}:{seconds}:{start}:{hashed(self.scope.name, identifier)}"
        return key, limit, seconds, retry_after


def enforce_lookup(operator_id: int) -> None:
    """Count one lookup for the operator; 429 past the limit, 503 when the store is unavailable."""
    LookupLimiter().consume(operator_id).enforce()


def enforce_participant_upload(participant_id: int) -> None:
    """Count one participant upload (Mystery PHOTO or Challenge evidence); fail-closed."""
    ParticipantUploadLimiter().consume(participant_id).enforce()
