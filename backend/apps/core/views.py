"""Health endpoint and the JSON error handlers used outside DRF."""

from __future__ import annotations

import logging

import redis
from django.conf import settings
from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from .errors import ErrorCode, error_body, with_auth_shape

logger = logging.getLogger("apps.core.health")


def _ping_database() -> None:
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")


def _ping_broker() -> None:
    redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2, socket_timeout=2).ping()


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request):
    """Liveness of the database and the Celery broker. Public; exposes no data (Phase 1 assumption A6)."""
    probes = (
        ("database", _ping_database, (DatabaseError,)),
        ("broker", _ping_broker, (redis.RedisError, OSError)),
    )
    checks: dict[str, str] = {}
    for name, probe, failures in probes:
        try:
            probe()
            checks[name] = "ok"
        except failures:
            logger.warning("Health check %s failed", name, exc_info=True)
            checks[name] = "unavailable"
    if all(state == "ok" for state in checks.values()):
        return Response({"ok": True, "checks": checks})
    body = error_body(ErrorCode.SERVER_ERROR, "A required service is unavailable.")
    return Response({**body, "checks": checks}, status=503)


# --- Errors raised outside DRF (routing, CSRF, crashes in plain Django views) keep the envelope -------------


def bad_request(request, exception=None):
    # SD-28: e.g. Django's SessionInterrupted (the session was deleted while this request was using it).
    return JsonResponse(error_body(ErrorCode.VALIDATION_FAILED, "The request is invalid."), status=400)


def not_found(request, exception=None):
    return JsonResponse(error_body(ErrorCode.NOT_FOUND, "Not found."), status=404)


@csrf_exempt  # it changes nothing; exempt so an unknown POST gets 404 (as handler404 gives), not a CSRF 403
def unknown_api_path(request, *args, **kwargs):
    """Every unrouted /api/* path. Routed explicitly because Django skips handler404 when DEBUG is on."""
    body = with_auth_shape(error_body(ErrorCode.NOT_FOUND, "Not found."), request.path)  # FR-API-11
    return JsonResponse(body, status=404)


def server_error(request):
    return JsonResponse(error_body(ErrorCode.SERVER_ERROR, "An unexpected error occurred."), status=500)


def csrf_failure(request, reason=""):
    return JsonResponse(error_body(ErrorCode.FORBIDDEN, "CSRF verification failed."), status=403)
