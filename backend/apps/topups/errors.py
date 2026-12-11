"""Top-up refusals as `ApiError`s (TU-22: existing codes only; CONVENTIONS section 3)."""

from __future__ import annotations

from apps.core.errors import ApiError, ErrorCode


class TopupInvariant(Exception):
    """A state the locks and constraints make impossible was observed (for example the ledger replaying a
    credit this record did not make): the transaction rolls back and the request, or the gateway's webhook, is
    a 500; the receipt stays RECEIVED (4.6b-4.11a adoption L-7). Never mapped."""


class TopupMisuse(Exception):
    """The handler was used outside the seam's rules (a dead or missing ledger session). A programming error:
    500, rolled back."""


def invalid(field: str, message: str) -> ApiError:
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=400, errors={field: message})


def conflict(field: str, message: str) -> ApiError:
    """409 `VALIDATION_FAILED` with the offending field (CONVENTIONS 3.1: no conflict code exists)."""
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={field: message})


def not_found(message: str = "There is no such top-up.") -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)


def not_active() -> ApiError:
    return ApiError(ErrorCode.ACCOUNT_NOT_ACTIVE, "Your account cannot buy coins.", status=403)


def spending_closed() -> ApiError:
    return ApiError(
        ErrorCode.COIN_SPENDING_CLOSED,
        "Coin spending has closed, so coins are no longer sold.",
        status=409,
    )
