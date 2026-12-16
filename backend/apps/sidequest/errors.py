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


# --- result import (4.8b) ---------------------------------------------------------------------------------
def file_refused(refusal: str) -> ApiError:
    """400: the file is not a clean `.xlsx` (plan B.5). `details.refusal` is one constant reason code; the
    message never repeats anything from the file."""
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "This file cannot be imported. Upload a plain .xlsx workbook.",
        status=400,
        errors={"file": "This is not an accepted .xlsx workbook."},
        extra={"reason": "FILE_TYPE_REFUSED", "details": {"refusal": refusal}},
    )


def file_too_large(limit_bytes: int) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "This file is larger than the limit.",
        status=413,
        errors={"file": f"The file may be at most {limit_bytes} bytes."},
        extra={"reason": "FILE_TOO_LARGE", "details": {"limit_bytes": limit_bytes}},
    )


def sheet_too_large(refusal: str) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "This workbook has more rows, columns or text than the limit.",
        status=400,
        errors={"file": "The workbook is over the row, column or text limit."},
        extra={"reason": "FILE_TOO_LARGE", "details": {"refusal": refusal}},
    )


def missing_columns(names: list[str]) -> ApiError:
    """FR-SQ-30b: a file missing a minimum field is rejected with that field named."""
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "The file is missing required columns: " + ", ".join(names) + ".",
        status=400,
        errors={f"columns[{name}]": "This column is required." for name in names},
        extra={"reason": "MISSING_COLUMNS", "details": {"columns": list(names)}},
    )


def ambiguous_column(name: str) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        f"Two columns of the file both mean {name}. Keep one.",
        status=400,
        errors={f"columns[{name}]": "More than one column has this meaning."},
        extra={"reason": "AMBIGUOUS_COLUMN"},
    )


def upload_shape() -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "Send one file part named file and one session field, and nothing else.",
        status=400,
        errors={"file": "Send exactly one file and the session."},
        extra={"reason": "UPLOAD_SHAPE"},
    )


def row_not_unmatched() -> ApiError:
    return conflict("row", "This row is not waiting to be matched.", reason="ROW_NOT_UNMATCHED")


def attempt_not_bindable(reason: str = "ATTEMPT_NOT_BINDABLE") -> ApiError:
    return conflict("attempt", "This attempt cannot take this result.", reason=reason)


def duplicate_submission() -> ApiError:
    return coded(
        ErrorCode.DUPLICATE_SUBMISSION,
        "This attempt already has a result.",
        reason="ATTEMPT_HAS_RESULT",
    )


# --- flags, review and rewards (4.8c) ---------------------------------------------------------------------


def stale_attempt() -> ApiError:
    return conflict(
        "version",
        "This attempt changed since you loaded it. Reload and try again.",
        reason="STALE_VERSION",
    )


def state_changed(message: str = "This attempt cannot be changed in its current state.") -> ApiError:
    return conflict("state", message, reason="STATE_CHANGED")


def escalation_required() -> ApiError:
    return forbidden("This escalated attempt may only be decided by an Admin.")


def no_result() -> ApiError:
    return conflict("state", "This attempt has no submitted result yet.", reason="NO_RESULT")


def threshold_uncheckable(field: str) -> ApiError:
    return conflict(
        "threshold",
        f"Cannot approve: tier threshold {field} was not reported.",
        reason="THRESHOLD_UNCHECKABLE",
    )


def bulk_limit() -> ApiError:
    return invalid("attempts", "Bulk approve accepts between 1 and 50 attempt references.")


def evidence_too_large(limit_bytes: int) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "This evidence file is larger than the limit.",
        status=413,
        errors={"evidence": f"Each evidence file may be at most {limit_bytes} bytes."},
        extra={"reason": "FILE_TOO_LARGE", "details": {"limit_bytes": limit_bytes}},
    )


def evidence_refused(message: str = "Upload a JPEG, PNG or PDF file.") -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        message,
        status=400,
        errors={"evidence": message},
        extra={"reason": "FILE_TYPE_REFUSED"},
    )


def evidence_limit() -> ApiError:
    return invalid("evidence", "At most 3 evidence files may be attached.")


def evidence_shape() -> ApiError:
    return invalid("evidence", "Send fields cleanly; only `evidence` file parts are allowed here.")


def event_finalized() -> ApiError:
    return conflict(
        "event",
        "The SideQuest event is already finalised; no new flag can be created.",
        reason="EVENT_FINALIZED",
    )


def flag_already_resolved() -> ApiError:
    return conflict("flag", "This flag has already been resolved.", reason="FLAG_ALREADY_RESOLVED")


def flag_not_decided() -> ApiError:
    return conflict(
        "flag",
        "Flags on undecided attempts are resolved through attempt review.",
        reason="ATTEMPT_UNDECIDED",
    )


def reversal_due_closed() -> ApiError:
    return conflict(
        "reversal_due",
        "This reversal-due record has already been filed or waived.",
        reason="ALREADY_DECIDED",
    )


def reversal_blocked(reason_code: str, message: str) -> ApiError:
    return conflict("transaction_id", message, reason=reason_code)


# --- leaderboards and day settlement (4.8d) ---------------------------------------------------------------


def day_settlement_blocked(code: str, message: str, *, details: dict | None = None) -> ApiError:
    return coded(ErrorCode.VALIDATION_FAILED, message, reason=code, status=409, details=details)


def stale_leaderboard_config() -> ApiError:
    return conflict(
        "version",
        "This leaderboard configuration changed since you loaded it. Reload and try again.",
        reason="STALE_VERSION",
    )


# --- Mystery Quest (4.8e) ---------------------------------------------------------------------------------


def stale_mystery_config() -> ApiError:
    return conflict(
        "version",
        "This Mystery Quest configuration changed since you loaded it. Reload and try again.",
        reason="STALE_VERSION",
    )


def mystery_not_available() -> ApiError:
    return conflict(
        "mystery",
        "Today's Mystery Quest is not currently open or available to you.",
        reason="MYSTERY_NOT_AVAILABLE",
    )


def mystery_limit_reached(message: str = "Daily Mystery Quest attempt limit reached.") -> ApiError:
    return coded(ErrorCode.ATTEMPT_LIMIT_REACHED, message, reason="ATTEMPT_LIMIT_REACHED")


def mystery_wrong_kind(message: str = "This action does not apply to today's Mystery Quest.") -> ApiError:
    return invalid("mystery", message)


def mystery_photo_too_large(limit_bytes: int) -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        "This photo is larger than the limit.",
        status=413,
        errors={"photo": f"The photo may be at most {limit_bytes} bytes."},
        extra={"reason": "FILE_TOO_LARGE", "details": {"limit_bytes": limit_bytes}},
    )


def mystery_photo_refused(message: str = "Upload a valid JPEG or PNG photo.") -> ApiError:
    return ApiError(
        ErrorCode.VALIDATION_FAILED,
        message,
        status=400,
        errors={"photo": message},
        extra={"reason": "FILE_TYPE_REFUSED"},
    )


def file_purged() -> ApiError:
    """4.15b D-8: the bytes were deleted by the personal-data purge."""
    return coded(ErrorCode.NOT_FOUND, "This file has been removed.", reason="FILE_PURGED", status=410)
