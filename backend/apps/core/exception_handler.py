"""DRF exception handler: every API error leaves as the envelope (FR-API-4, FR-API-5).

The HTTP status is DRF's own; this handler only replaces the body. Unhandled exceptions are logged with their
traceback and returned as SERVER_ERROR with no internal detail.
"""

from __future__ import annotations

import logging
from typing import Any

from rest_framework import exceptions as drf
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler as drf_exception_handler
from rest_framework.views import set_rollback

from .errors import ApiError, ErrorCode, error_body, with_auth_shape

logger = logging.getLogger("apps.core.api")

_CODE_BY_EXCEPTION: tuple[tuple[type[Exception], ErrorCode], ...] = (
    (drf.ValidationError, ErrorCode.VALIDATION_FAILED),
    (drf.ParseError, ErrorCode.VALIDATION_FAILED),
    (drf.UnsupportedMediaType, ErrorCode.VALIDATION_FAILED),
    (drf.NotAuthenticated, ErrorCode.AUTHENTICATION_REQUIRED),
    (drf.AuthenticationFailed, ErrorCode.AUTHENTICATION_REQUIRED),
    (drf.PermissionDenied, ErrorCode.FORBIDDEN),
    (drf.NotFound, ErrorCode.NOT_FOUND),
    (drf.MethodNotAllowed, ErrorCode.METHOD_NOT_ALLOWED),
    (drf.Throttled, ErrorCode.RATE_LIMITED),
)
_CODE_BY_STATUS = {
    401: ErrorCode.AUTHENTICATION_REQUIRED,
    403: ErrorCode.FORBIDDEN,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    429: ErrorCode.RATE_LIMITED,
}
_GENERIC_INVALID = "The request is invalid."
_GENERIC_SERVER_ERROR = "An unexpected error occurred."


def handle_exception(exc: Exception, context: dict[str, Any]) -> Response:
    request = context.get("request")
    path = getattr(request, "path", "") or ""
    if isinstance(exc, ApiError):
        set_rollback()
        response = Response(
            with_auth_shape(error_body(exc.code, exc.message, exc.errors), path), status=exc.status
        )
        if exc.status == 401:
            response["WWW-Authenticate"] = "Session"  # as DRF does for its own 401 (TB-41)
        return response

    response = drf_exception_handler(exc, context)  # APIException, Http404, Django PermissionDenied
    if response is None:
        view = context.get("view")
        logger.error("Unhandled exception in API view %s", type(view).__name__ if view else "?", exc_info=exc)
        set_rollback()
        return Response(
            with_auth_shape(error_body(ErrorCode.SERVER_ERROR, _GENERIC_SERVER_ERROR), path), status=500
        )

    if isinstance(exc, drf.ValidationError):
        message, errors = _flatten_validation(exc.detail)
    else:
        message, errors = _message_of(exc), {}
    response.data = with_auth_shape(error_body(_code_for(exc, response.status_code), message, errors), path)
    return response


def _code_for(exc: Exception, status: int) -> ErrorCode:
    for exc_type, code in _CODE_BY_EXCEPTION:
        if isinstance(exc, exc_type):
            return code
    if status >= 500:
        return ErrorCode.SERVER_ERROR
    return _CODE_BY_STATUS.get(status, ErrorCode.VALIDATION_FAILED)


def _message_of(exc: Exception) -> str:
    detail = getattr(exc, "detail", None)
    if isinstance(detail, str) and detail:
        return str(detail)
    if detail:
        message, errors = _flatten_validation(detail)
        return message if message != _GENERIC_INVALID else " ".join(errors.values()) or message
    return str(exc) or _GENERIC_INVALID


def _flatten_validation(detail: Any) -> tuple[str, dict[str, str]]:
    """DRF's nested error detail -> (general message, {payload path: message}).

    Paths use the request payload's own names: nested objects join with ".", list items use "[i]"
    ("members[1].sap"). Errors not tied to a field (non_field_errors at the top level) become the message.
    """
    collected: dict[str, list[str]] = {}
    _collect(detail, "", collected)
    general = collected.pop("", [])
    errors = {path: " ".join(messages) for path, messages in collected.items()}
    return (" ".join(general) or _GENERIC_INVALID), errors


def _collect(detail: Any, path: str, out: dict[str, list[str]]) -> None:
    non_field_key = api_settings.NON_FIELD_ERRORS_KEY
    if isinstance(detail, dict):
        for key, value in detail.items():
            if key == non_field_key:
                child = path
            elif isinstance(key, int):
                child = f"{path}[{key}]"
            else:
                child = f"{path}.{key}" if path else str(key)
            _collect(value, child, out)
    elif isinstance(detail, list):
        if all(not isinstance(item, dict | list) for item in detail):
            out.setdefault(path, []).extend(str(item) for item in detail)
            return
        for index, item in enumerate(detail):
            if item in ({}, [], None, ""):  # many=True: valid items appear as empty dicts
                continue
            _collect(item, f"{path}[{index}]", out)
    else:
        out.setdefault(path, []).append(str(detail))
