"""Privacy refusals as `ApiError`s (existing catalogue codes only; CONVENTIONS section 3). The plan's refusal
name travels as `detail_code`, as reconciliation does."""

from __future__ import annotations

from apps.core.errors import ApiError, ErrorCode


def invalid(field: str, message: str, detail_code: str = "") -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        message,
        status=400,
        errors={field: message},
        extra={"detail_code": detail_code} if detail_code else None,
    )


def refused(detail_code: str, message: str, *, status: int = 409, extra: dict | None = None) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        message,
        status=status,
        errors={"privacy": message},
        extra={"detail_code": detail_code, **(extra or {})},
    )


def not_found() -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, "There is no such purge run.", status=404)


def export_expired() -> ApiError:
    return ApiError(
        ErrorCode.NOT_FOUND,
        "The export is no longer available.",
        status=410,
        errors={"privacy": "The export is no longer available."},
        extra={"detail_code": "EXPORT_EXPIRED"},
    )
