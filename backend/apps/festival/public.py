"""The public festival payload (`GET /api/fest`; SRS 15.3, FR-API-16/17, FR-CNT-4/5; 4.1 S-7, S-9, S-11).

The body is identical for every caller. The strong ETag is computed from the canonical JSON of the body (S-7),
so any change to the settings, a day label or the campus list changes it with no invalidation bookkeeping.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import days, selectors
from .models import PlatformSettings


def fest_payload() -> dict[str, Any]:
    row = PlatformSettings.objects.get(pk=1)
    start, end = row.festival_start_date, row.festival_end_date
    count = days.day_count(start, end)  # 0 until both dates are set (DP-1, FR-API-17)
    entries = days.day_entries(start, end, days.stored_labels())
    return {
        "name": row.festival_name,
        "edition": row.edition,
        "theme": row.theme,
        "tagline": row.tagline,
        "former_name": row.former_name,
        "host": row.host,
        "city": row.city,
        "email": row.contact_email,
        "socials": list(row.social_links),
        "campuses": [{"id": c.pk, "name": c.name} for c in selectors.active_campuses()],
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "provisional": row.provisional_timings,
        "day_count": count or None,
        "days": [{"day": e["day"], "label": e["label"], "date": e["date"]} for e in entries],
    }


def etag_for(payload: dict[str, Any]) -> str:
    """A strong ETag, quoted: the first 128 bits of the SHA-256 of the canonical JSON of the body."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return f'"{hashlib.sha256(canonical.encode()).hexdigest()[:32]}"'
