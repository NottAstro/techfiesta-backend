"""Redemption refusals as `ApiError`s (RD-14: existing codes only; CONVENTIONS section 3)."""

from __future__ import annotations

from apps.core.errors import ApiError, ErrorCode


class InvariantBreach(Exception):
    """A state the locks and constraints make impossible was observed (adoption M-2): the transaction rolls
    back and the request is a 500. Never mapped."""


def invalid(field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors={field: message})


def conflict(field: str, message: str) -> ApiError:
    """409 `VALIDATION_FAILED` with the offending field (CONVENTIONS 3.1: no conflict code exists)."""
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={field: message})


def not_found(message: str, field: str = "") -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404, errors={field: message} if field else None)


def forbidden(message: str = "Your account may not do this.") -> ApiError:
    return ApiError(ErrorCode.FORBIDDEN, message, status=403)


def vendor_suspended() -> ApiError:
    return ApiError(ErrorCode.VENDOR_SUSPENDED, "This stall is not taking redemptions.", status=409)


def out_of_stock() -> ApiError:
    return ApiError(
        ErrorCode.OUT_OF_STOCK,
        "That item is out of stock.",
        status=409,
        errors={"item": "That item is out of stock."},
    )


class CodeMiss(ApiError):
    """A typed redemption code that does not match: it stays counted against the stall's miss limit (RD-15,
    adoption L-2)."""

    def __init__(self, message: str = "That code does not match this redemption.") -> None:
        super().__init__(ErrorCode.VALIDATION_FAILED, message, status=409, errors={"code": message})
