"""The Phase 2 email templates (FR-CNT-13 identity triggers; TB-12: templates live in code until the content
module makes them Admin-editable, FR-CNT-15).

A template renders an `EmailLog` row into a subject and a plain-text body at send time, in the worker.
Credential templates mint their OTP or setup token there (TB-47), so the plaintext exists only in this process
and in the sent email: never in the database, the broker, a log or an audit record (FR-DATA-25, FR-DATA-29).
Bodies are never stored.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from django.utils import timezone


class Template(StrEnum):
    SIGNUP_OTP = "signup_otp"  # FR-TEAM-4, FR-TEAM-8a
    RESET_OTP = "reset_otp"  # FR-TEAM-15c
    PROFILE_OTP = "profile_otp"  # FR-TEAM-50 (OD-28)
    STAFF_SETUP_LINK = "staff_setup_link"  # FR-RBAC-14a
    EXTERNAL_APPROVED = "external_approved"  # FR-TEAM-12
    EXTERNAL_REJECTED = "external_rejected"  # FR-TEAM-13
    PASSWORD_CHANGED = "password_changed"  # noqa: S105  (a template name) FR-TEAM-15h


@dataclass(frozen=True)
class Rendered:
    subject: str
    body: str


def _local(when) -> str:
    return timezone.localtime(when).strftime("%d %b %Y, %H:%M %Z")


def _greeting(row) -> str:
    name = row.account.full_name if row.account_id else ""
    return f"Hello {name}," if name else "Hello,"


def _otp(row, heading: str, use: str) -> Rendered:
    from apps.accounts import credentials  # the worker mints the code (TB-47)

    code, minutes = credentials.mint_otp_for_email(row)
    body = (
        f"{_greeting(row)}\n\n"
        f"Your Techfiesta '26 {use} code is: {code}\n\n"
        f"It is valid for {minutes} minutes and can be used once. "
        "If you did not ask for it, ignore this email.\n"
    )
    return Rendered(f"Techfiesta '26: {heading}", body)


def _signup_otp(row) -> Rendered:
    return _otp(row, "verify your email", "email verification")


def _reset_otp(row) -> Rendered:
    return _otp(row, "password reset code", "password reset")


def _profile_otp(row) -> Rendered:
    return _otp(row, "confirm your profile change", "profile change confirmation")


def _setup_link(row) -> Rendered:
    from apps.accounts import credentials

    link, hours = credentials.mint_setup_link_for_email(row)
    body = (
        f"{_greeting(row)}\n\n"
        "A Techfiesta '26 staff account has been created for you. Set your password here:\n\n"
        f"{link}\n\n"
        f"The link works once and expires in {hours} hours. "
        "If you were not expecting it, ignore this email.\n"
    )
    return Rendered("Techfiesta '26: set up your staff account", body)


def _approved(row) -> Rendered:
    body = (
        f"{_greeting(row)}\n\n"
        "Your Techfiesta '26 account has been approved. You can now sign in.\n\n"
        f"Your Unique User ID is {row.account.unique_user_id}.\n"
    )
    return Rendered("Techfiesta '26: your account is approved", body)


def _rejected(row) -> Rendered:
    body = (
        f"{_greeting(row)}\n\n"
        "Your Techfiesta '26 account application was not approved.\n\n"
        f"Reason: {row.account.approval_reason}\n\n"
        "You may reapply with corrected details.\n"
    )
    return Rendered("Techfiesta '26: your account application", body)


def _password_changed(row) -> Rendered:
    body = (
        f"{_greeting(row)}\n\n"
        f"The password of your Techfiesta '26 account was changed on {_local(row.created_at)}.\n\n"
        "If you did not change it, reset your password immediately and contact the organisers.\n"
    )
    return Rendered("Techfiesta '26: your password was changed", body)


RENDERERS: dict[Template, Callable] = {
    Template.SIGNUP_OTP: _signup_otp,
    Template.RESET_OTP: _reset_otp,
    Template.PROFILE_OTP: _profile_otp,
    Template.STAFF_SETUP_LINK: _setup_link,
    Template.EXTERNAL_APPROVED: _approved,
    Template.EXTERNAL_REJECTED: _rejected,
    Template.PASSWORD_CHANGED: _password_changed,
}

# Templates whose rendering mints a credential (TB-47): they need the account row and a purpose.
CREDENTIAL_TEMPLATES = frozenset(
    {Template.SIGNUP_OTP, Template.RESET_OTP, Template.PROFILE_OTP, Template.STAFF_SETUP_LINK}
)


# Templates rendered from the live account's decision data: sent only while current (AUD-20).
DECISION_TEMPLATES = frozenset({Template.EXTERNAL_APPROVED, Template.EXTERNAL_REJECTED})


def render(row) -> Rendered:
    return RENDERERS[Template(row.template)](row)
