"""The error catalogue and the error envelope (FR-API-4, FR-API-5, FR-API-28).

Every error response has one shape:

    {"ok": false, "message": "<general message>", "code": "<ErrorCode>",
     "errors": {"<payload path>": "<message>"}}

`errors` is always present (empty when no field is at fault) and is keyed by the request payload's own field
paths, e.g. "members[1].sap" (FR-API-4).
"""

from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    # --- SRS §15.5 (FR-API-28: "at least these") -----------------------------------------------------------
    VALIDATION_FAILED = "VALIDATION_FAILED"
    ACCOUNT_NOT_ACTIVE = "ACCOUNT_NOT_ACTIVE"
    OTP_INVALID = "OTP_INVALID"
    OTP_EXPIRED = "OTP_EXPIRED"
    OTP_PURPOSE_MISMATCH = "OTP_PURPOSE_MISMATCH"
    PASSWORD_MISMATCH = "PASSWORD_MISMATCH"
    RESET_TOKEN_INVALID = "RESET_TOKEN_INVALID"
    RESET_TOKEN_EXPIRED = "RESET_TOKEN_EXPIRED"
    PASSWORD_CHANGE_REQUIRED = "PASSWORD_CHANGE_REQUIRED"
    PASSWORD_SETUP_PENDING = "PASSWORD_SETUP_PENDING"
    SETUP_TOKEN_INVALID = "SETUP_TOKEN_INVALID"
    SETUP_TOKEN_EXPIRED = "SETUP_TOKEN_EXPIRED"
    TEMPORARY_PASSWORD_EXPIRED = "TEMPORARY_PASSWORD_EXPIRED"
    APPROVAL_PENDING = "APPROVAL_PENDING"
    APPROVAL_REJECTED = "APPROVAL_REJECTED"
    DUPLICATE_REGISTRATION = "DUPLICATE_REGISTRATION"
    EVENT_FULL = "EVENT_FULL"
    CHECKOUT_BLOCKED = "CHECKOUT_BLOCKED"
    RESERVATION_EXPIRED = "RESERVATION_EXPIRED"
    ORDER_ALREADY_PAID = "ORDER_ALREADY_PAID"
    REGISTRATION_CLOSED = "REGISTRATION_CLOSED"
    ELIGIBILITY_FAILED = "ELIGIBILITY_FAILED"
    TEAM_SIZE_INVALID = "TEAM_SIZE_INVALID"
    MEMBER_NOT_FOUND = "MEMBER_NOT_FOUND"
    MEMBER_NOT_ACTIVE = "MEMBER_NOT_ACTIVE"
    MEMBER_ALREADY_ON_TEAM = "MEMBER_ALREADY_ON_TEAM"
    TEAM_TYPE_MISMATCH = "TEAM_TYPE_MISMATCH"
    ROSTER_LOCKED = "ROSTER_LOCKED"
    NOT_TEAM_LEADER = "NOT_TEAM_LEADER"
    PAYMENT_REQUIRED = "PAYMENT_REQUIRED"
    PAYMENT_NOT_CONFIRMED = "PAYMENT_NOT_CONFIRMED"
    INSUFFICIENT_COINS = "INSUFFICIENT_COINS"
    COIN_SPENDING_CLOSED = "COIN_SPENDING_CLOSED"
    OUT_OF_STOCK = "OUT_OF_STOCK"
    VENDOR_SUSPENDED = "VENDOR_SUSPENDED"
    ATTEMPT_LIMIT_REACHED = "ATTEMPT_LIMIT_REACHED"
    OUTSIDE_OPERATING_WINDOW = "OUTSIDE_OPERATING_WINDOW"
    TERMINAL_MISMATCH = "TERMINAL_MISMATCH"
    DUPLICATE_SUBMISSION = "DUPLICATE_SUBMISSION"
    CHALLENGE_DEADLINE_PASSED = "CHALLENGE_DEADLINE_PASSED"
    CHALLENGE_ALREADY_RESOLVED = "CHALLENGE_ALREADY_RESOLVED"
    MARKET_CLOSED = "MARKET_CLOSED"
    STAKE_LIMIT_EXCEEDED = "STAKE_LIMIT_EXCEEDED"
    ALREADY_ACCOMMODATED = "ALREADY_ACCOMMODATED"
    GENDER_MIX_NOT_ALLOWED = "GENDER_MIX_NOT_ALLOWED"
    FORBIDDEN = "FORBIDDEN"
    RATE_LIMITED = "RATE_LIMITED"
    # --- Approved TB-37 extension (owner, 2026-12-06): failures §15.5 has no code for --------------------
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    SERVER_ERROR = "SERVER_ERROR"
    # --- Approved TB-67 (owner, 2026-12-06): a failed sign-in, the same for an unknown identifier and a ----
    # wrong password (401, field "password")
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"

    @classmethod
    def values(cls) -> frozenset[str]:
        return frozenset(member.value for member in cls)


TB37_CODES = frozenset({"NOT_FOUND", "METHOD_NOT_ALLOWED", "AUTHENTICATION_REQUIRED", "SERVER_ERROR"})
TB67_CODES = frozenset({"INVALID_CREDENTIALS"})

# Authentication endpoints also carry Team A's `{ok, error, field}` (FR-API-11; TB-38): the error envelope
# there is the union {ok, message, code, errors, error, field}.
AUTH_PATH_PREFIX = "/api/auth/"


class ApiError(Exception):
    """Raise from a view or service to return a specific catalogue code.

    The HTTP status is chosen by the raiser: the SRS fixes only 409 for CHECKOUT_BLOCKED, and the TB-41 status
    conventions remain an unapproved proposal.
    """

    def __init__(
        self,
        code: ErrorCode,
        message: str,
        *,
        status: int,
        errors: dict[str, str] | None = None,
        extra: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.code = ErrorCode(code)
        self.message = message
        self.status = status
        self.errors = dict(errors or {})
        # 4.6a1 CK-22 (FR-API-20a): additional top-level keys of the body, for example `blocking`. They never
        # replace the four envelope keys.
        self.extra = dict(extra or {})


def error_body(code: ErrorCode | str, message: str, errors: dict[str, str] | None = None) -> dict:
    return {"ok": False, "message": message, "code": str(ErrorCode(code)), "errors": dict(errors or {})}


def with_auth_shape(body: dict, path: str) -> dict:
    """On `/api/auth/*`, add `error` (the first field's message, else the message) and `field` (the first
    field's path, else null) to an error envelope (FR-API-11, TB-38). Other paths are unchanged."""
    if not path.startswith(AUTH_PATH_PREFIX) or body.get("ok") is not False:
        return body
    field = next(iter(body.get("errors") or {}), None)
    return {**body, "error": body["errors"][field] if field else body["message"], "field": field}
