"""Accommodation refusals as `ApiError`s (AC-15: existing catalogue codes only; CONVENTIONS section 3)."""

from __future__ import annotations

from apps.core.errors import ApiError, ErrorCode

MESSAGE = "The request is invalid."


class InvariantBreach(Exception):
    """A state the locks and constraints make impossible was observed: the transaction rolls back and the
    request is a 500. Never mapped to a client error."""


def invalid(field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors={field: message})


def invalid_many(errors: dict[str, str]) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, MESSAGE, status=400, errors=dict(errors))


def conflict(field: str, message: str) -> ApiError:
    """409 `VALIDATION_FAILED` with the field at fault (CONVENTIONS 3.1: no conflict code exists)."""
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={field: message})


def coded(code: ErrorCode, field: str, message: str) -> ApiError:
    """409 with a catalogue code and the field at fault."""
    return ApiError(code, message, status=409, errors={field: message})


def not_found(message: str = "There is no such application.") -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)
