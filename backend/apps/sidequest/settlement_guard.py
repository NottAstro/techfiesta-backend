"""IC-4: until 4.8d exists, no day is settled. 4.8d replaces `refuse_if_settled` (a start or an import for a
settled day is refused 409 `DAY_SETTLED`)."""

from __future__ import annotations


def refuse_if_settled(day: int) -> None:  # noqa: ARG001  (4.8d replaces this)
    return None
