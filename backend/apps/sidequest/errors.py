"""SideQuest refusals as `ApiError`s. The error catalogue is pinned to SRS section 15.5 (CONVENTIONS 3.2),
so a
refusal with no catalogue code uses the nearest one and names the plan's own code in `reason` (a top-level
key of the body, `ApiError.extra`), for example `{"code": "VALIDATION_FAILED", "reason": "TERMINAL_IN_USE"}`.
A refusal never carries a name, a SAP ID, a Unique User ID or a handle (SQ-8, SD-88)."""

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


def not_found(message: str = "There is no such record.") -> ApiError:
    return ApiError(ErrorCode.NOT_FOUND, message, status=404)


def forbidden(message: str = "You may not do this.") -> ApiError:
    return ApiError(ErrorCode.FORBIDDEN, message, status=403)


def conflict(field: str, message: str, *, reason: str = "") -> ApiError:
    """409 `VALIDATION_FAILED` with the field at fault (CONVENTIONS 3.1: no conflict code exists)."""
    extra = {"reason": reason} if reason else None
    return ApiError(ErrorCode.VALIDATION_FAILED, message, status=409, errors={field: message}, extra=extra)


def coded(
    code: ErrorCode, message: str, *, reason: str = "", status: int = 409, details: dict | None = None
) -> ApiError:
    """A catalogue code with the plan's own name in `reason` and, for a limit, `details.limit` (FR-SQ-15)."""
    extra: dict = {}
    if reason:
        extra["reason"] = reason
    if details:
        extra["details"] = dict(details)
    return ApiError(code, message, status=status, extra=extra or None)


# The refusals of the lab desk. Each maps the plan's name (A.3 "Error codes") to a catalogue code.
def outside_window() -> ApiError:
    return coded(
        ErrorCode.OUTSIDE_OPERATING_WINDOW,
        "The lab is not open at this time.",
        reason="OUTSIDE_OPERATING_WINDOW",
    )


def not_registered() -> ApiError:
    return coded(
        ErrorCode.ELIGIBILITY_FAILED,
        "This participant has no confirmed registration for SideQuest.",
        reason="NOT_REGISTERED",
    )


def not_active() -> ApiError:
    # ELIGIBILITY_FAILED, not ACCOUNT_NOT_ACTIVE: the portal signs the CALLER out on that code (SRS 15.5
    # names the
    # caller's own account), and this is the participant's account.
    return coded(
        ErrorCode.ELIGIBILITY_FAILED,
        "This participant's account cannot take part now.",
        reason="ACCOUNT_NOT_ACTIVE",
    )


def limit_reached(label: str) -> ApiError:
    return coded(
        ErrorCode.ATTEMPT_LIMIT_REACHED,
        "This participant has reached an attempt limit.",
        reason="ATTEMPT_LIMIT_REACHED",
        details={"limit": label},
    )


def terminal_in_use() -> ApiError:
    return conflict(
        "terminal", "That terminal already hosts an attempt in progress.", reason="TERMINAL_IN_USE"
    )


def terminal_out_of_service() -> ApiError:
    return conflict("terminal", "That terminal is out of service.", reason="TERMINAL_OUT_OF_SERVICE")


def session_closed() -> ApiError:
    return conflict("session", "This lab session is closed.", reason="SESSION_CLOSED")


def attempt_in_progress() -> ApiError:
    return conflict(
        "participant", "This participant already has an attempt in progress.", reason="ATTEMPT_IN_PROGRESS"
    )


def event_settled() -> ApiError:
    return conflict(
        "event", "The SideQuest event is settled; no attempt can be created.", reason="EVENT_SETTLED"
    )


def day_settled() -> ApiError:
    return conflict("day", "This festival day is settled.", reason="DAY_SETTLED")
