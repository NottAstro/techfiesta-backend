# ruff: noqa: E501, S608  (long documentation lines and fixed SQL text)
"""Reconciliation refusals as `ApiError`s (existing catalogue codes only; CONVENTIONS section 3).

The plan names refusals such as `RUN_ACTIVE` and `CHECKS_FAILED`. The catalogue has no such codes, so each is
a 409 `VALIDATION_FAILED` that names the field at fault and carries the plan's name as `detail_code` (an
additive top-level key, like 4.6a1's `blocking`)."""

from __future__ import annotations

from apps.core.errors import ApiError, ErrorCode

MESSAGE = "The request is invalid."


def invalid(field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors={field: message})


def invalid_many(errors: dict[str, str]) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, MESSAGE, status=400, errors=dict(errors))


def conflict(field: str, message: str, detail_code: str, extra: dict | None = None) -> ApiError:
    """409 `VALIDATION_FAILED`, with the plan's refusal name as `detail_code`."""
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        message,
        status=409,
        errors={field: message},
        extra={"detail_code": detail_code, **(extra or {})},
    )


def not_found(message: str = "Not found.") -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)


class Invariant(Exception):
    """A state the locks and constraints make impossible was observed: the transaction rolls back and the
    request is a 500. Never mapped to a client error."""
