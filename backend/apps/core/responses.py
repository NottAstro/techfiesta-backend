"""Success responses: {"ok": true, ...}, following the shape of FR-API-20's example."""

from __future__ import annotations

from rest_framework.response import Response


def ok(payload: dict | None = None, *, status: int = 200) -> Response:
    return Response({"ok": True, **(payload or {})}, status=status)
