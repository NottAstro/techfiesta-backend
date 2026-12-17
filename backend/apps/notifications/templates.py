"""The email templates (FR-CNT-13 triggers; FR-CNT-15 Admin-editable; 4.7a plan §3, §5; ET-1, ET-2).

A `TemplateSpec` in the code registry names one email: its trigger, its kind, the placeholders its text may
use (and which it must use), the built-in subject and body (the Phase 2 wording, rewritten with
`{{ placeholder }}` tokens) and the value providers. An Admin's edits are append-only versions in
`EmailTemplateVersion` (`template_versions.py`); the built-in text is the fallback (ET-13).

A template renders an `EmailLog` row into a subject and a plain-text body at send time, in the worker.
Credential templates mint their OTP or setup token there (TB-47), so the plaintext exists only in this process
and in the sent email: never in the database, the broker, a log or an audit record (FR-DATA-25, FR-DATA-29).
A spec may also carry a code-owned statement and subject prefix, added around whatever text is in effect,
so an Admin edit cannot remove them (N-7: the notice about an Admin-issued temporary password).
Bodies are never stored. Substitution is one pass over a placeholder allowlist (`rendering.py`, ET-3): Admin
text is never evaluated, and a value is never expanded again.

This module imports no model and no validator at import time: `apps.accounts.credentials` imports `Template`
from here while the accounts app is loading. `rendering` and `template_versions` are imported inside the
functions that need them.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from django.conf import settings
from django.utils import timezone

logger = logging.getLogger("apps.notifications")


class Template(StrEnum):
    SIGNUP_OTP = "signup_otp"  # FR-TEAM-4, FR-TEAM-8a
    RESET_OTP = "reset_otp"  # FR-TEAM-15c
    PROFILE_OTP = "profile_otp"  # FR-TEAM-50 (OD-28)
    STAFF_SETUP_LINK = "staff_setup_link"  # FR-RBAC-14a
    EXTERNAL_APPROVED = "external_approved"  # FR-TEAM-12
    EXTERNAL_REJECTED = "external_rejected"  # FR-TEAM-13
    PASSWORD_CHANGED = "password_changed"  # noqa: S105  (a template name) FR-TEAM-15h
    ACCOMMODATION_CONFIRMED = "accommodation_confirmed"  # FR-ACM-17 (4.13a)
    ACCOMMODATION_REJECTED = "accommodation_rejected"  # FR-ACM-16 (4.13a)
    ACCOMMODATION_PAID = "accommodation_paid"  # 4.13a: payment received, awaiting review
    REGISTRATION_CONFIRMED = "registration_confirmed"  # FR-REG-20 (4.6b)
    REGISTRATION_PAYMENT_CONFIRMED = "registration_payment_confirmed"  # 4.6b: the payment was received
    REGISTRATION_CANCELLED = "registration_cancelled"  # FR-CNT-13 "Registration cancelled by Admin" (4.6d1)
    REGISTRATION_VOIDED = "registration_voided"  # FR-CNT-13 "Registration voided at roster lock" (4.6d2)
    TEAM_CHANGED_BY_ADMIN = "team_changed_by_admin"  # 4.6d2 RL-18 (ED-09): Admin removal or leader transfer
    TEAM_INVITED = "team_invited"  # 4.6c2 (FR-CNT-13): team invitation to a bound invitee
    TEAM_INVITATION_RESPONDED = "team_invitation_responded"  # 4.6c2 (FR-CNT-13): invitee accepted/declined
    TEAM_MEMBER_REMOVED = "team_member_removed"  # 4.6c2 (FR-CNT-13): leader removed member from team
    EMAIL_CHANGED = "email_changed"  # OD-42 (ED-02): the security notice to the OLD address
    TOPUP_CONFIRMED = "topup_confirmed"  # FR-TOP-12 (4.11a TU-17); spec registered by `apps.topups.emails`
    TOPUP_NOT_CREDITED = "topup_not_credited"  # ED-C10: registered by `apps.topups.emails`
    ANNOUNCEMENT = "announcement"  # 4.7b1 AN-11 (FR-CNT-8, FR-CNT-13): registered by the content app
    ACCOMMODATION_EXPORT_NOTICE = "accommodation_export_notice"  # 4.13b WX-15: to the OTHER Admin
    ACCOMMODATION_SHEET_NOTICE = "accommodation_sheet_notice"  # emergency sheet: to the OTHER Admin
    ACCOMMODATION_ADDED = "accommodation_added"  # to each person named on someone else's booking
    RECONCILIATION_CLOSEOUT_NOTICE = "reconciliation_closeout_notice"  # 4.14b1 RC-8: to the OTHER Admin
    PRIVACY_PURGE_NOTICE = "privacy_purge_notice"  # 4.15b PG-20: to the OTHER Admin
    CHALLENGE_ASSIGNED = "challenge_assigned"  # FR-CNT-13 (4.9b): registered by `apps.challenges.emails`
    CHALLENGE_DEADLINE_REMINDER = "challenge_deadline_reminder"  # FR-CNT-13 (4.9b): the same
    EVENT_WINNER = "event_winner"  # FR-CNT-13 "Winner notification on finalisation" (4.6f RF-17); `results`
    TEMPORARY_PASSWORD_NOTICE = "temporary_password_notice"  # noqa: S105  (N-7: to the affected Admin)


class Kind(StrEnum):
    CREDENTIAL = "CREDENTIAL"  # carries a code or link: the full credential guards (ET-7)
    SECURITY = "SECURITY"  # the takeover alarm (FR-TEAM-15h): the link rule, no credential (4.7a M-1 (c))
    NOTICE = "NOTICE"  # everything else


@dataclass(frozen=True)
class Attachment:
    filename: str
    content: bytes
    mimetype: str


AttachmentProvider = Callable[["RenderContext"], tuple[Attachment, ...]]


@dataclass(frozen=True)
class Rendered:
    subject: str
    body: str
    template_version: int | None = None  # the version in effect for this rendering (ET-14)
    attachments: tuple[Attachment, ...] = ()


@dataclass(frozen=True)
class Placeholder:
    name: str
    description: str
    sample: str | Callable[[], str]  # the fixed value the preview shows (M-2): never read from a provider
    required: bool = False  # ET-6: must appear in the body
    in_subject: bool = False  # ET-8: only `name` may appear in a subject
    credential: bool = False  # ET-7: the code or link the worker mints
    alone_on_line: bool = False  # ET-7 (b): a link stands alone on its line (a code needs only spaces around)
    # The value can show digits (a code, a count, a date): the digit rule treats it as a number that must not
    # touch other digits (4.7a implementation review, H M-1).
    numeric: bool = False
    # 4.7b1 AN-12: the value keeps its line breaks (LF only, at most two blank lines in a row); every other
    # control character still becomes a space. Body only: `register()` refuses it in a subject placeholder.
    multiline: bool = False


class RenderContext:
    """What a value provider can see: the email row, and one memo so a mint happens at most once."""

    def __init__(self, row) -> None:
        self.row = row
        self._memo: dict[str, object] = {}

    def once(self, key: str, make: Callable[[], object]):
        if key not in self._memo:
            self._memo[key] = make()
        return self._memo[key]


Provider = Callable[[RenderContext], str]


@dataclass(frozen=True)
class TemplateSpec:
    key: str
    label: str
    trigger: str  # the SRS text, shown to the Admin
    kind: Kind
    placeholders: tuple[Placeholder, ...]
    subject: str  # the built-in subject
    body: str  # the built-in body
    providers: dict[str, Provider] = field(default_factory=dict)
    attachments: AttachmentProvider | None = None
    attachment_note: str | None = None
    # ET-17: later slices add checks, each `(spec, subject, body) -> {field: message}`.
    extra_checks: tuple[Callable[[TemplateSpec, str, str], dict[str, str]], ...] = ()
    # 4.7b1 AN-14: `current(row)` is called by `deliver()` inside its savepoint, with plain reads; False
    # ends the
    # row `FAILED` / `not-current` with no attempt used (the F1 path, generalised). None: always current.
    current: Callable[[object], bool] | None = None
    # Code-owned text no version can change or remove: `fixed_subject_prefix` goes before the subject and the
    # statement above the body. `fixed_sample` is what the preview shows in place of `fixed_statement`.
    fixed_subject_prefix: str = ""
    fixed_statement: Provider | None = None
    fixed_sample: str = ""

    def with_fixed_text(self, subject: str, body: str, statement: str) -> tuple[str, str]:
        if statement:
            body = f"{statement}\n\n{body}"
        return f"{self.fixed_subject_prefix}{subject}", body

    def sample_values(self) -> dict[str, str]:
        return {p.name: p.sample() if callable(p.sample) else p.sample for p in self.placeholders}

    def placeholder(self, name: str) -> Placeholder | None:
        return next((p for p in self.placeholders if p.name == name), None)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.placeholders)

    @property
    def subject_names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.placeholders if p.in_subject)

    @property
    def required_names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.placeholders if p.required)

    @property
    def credential_names(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.placeholders if p.credential)


# --- value providers ----------------------------------------------------------------------------------------


def _stored_name(ctx: RenderContext) -> str:
    """The stored name, cleaned; empty when blank or when it holds a link-like token (4.7a M-1 (b))."""
    from . import rendering

    row = ctx.row
    name = row.account.full_name if row.account_id else ""
    return rendering.safe_name(name)


def _greeting(ctx: RenderContext) -> str:
    name = _stored_name(ctx)
    return f"Hello {name}," if name else "Hello,"


def _otp(ctx: RenderContext) -> tuple[str, int]:
    from apps.accounts import credentials  # the worker mints the code (TB-47)

    return ctx.once("otp", lambda: credentials.mint_otp_for_email(ctx.row))  # type: ignore[return-value]


def _link(ctx: RenderContext) -> tuple[str, int]:
    from apps.accounts import credentials

    return ctx.once("link", lambda: credentials.mint_setup_link_for_email(ctx.row))  # type: ignore[return-value]


def _local(when) -> str:
    return timezone.localtime(when).strftime("%d %b %Y, %H:%M %Z")


COMMON: dict[str, Provider] = {"greeting": _greeting, "name": _stored_name}
OTP_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "code": lambda ctx: str(_otp(ctx)[0]),
    "validity_minutes": lambda ctx: str(_otp(ctx)[1]),
}
LINK_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "setup_link": lambda ctx: _link(ctx)[0],
    "validity_hours": lambda ctx: str(_link(ctx)[1]),
}

# --- the registry -------------------------------------------------------------------------------------------

GREETING = Placeholder(
    "greeting", 'Hello and the name, or just "Hello," when no name is stored.', "Hello Sample Name,"
)
NAME = Placeholder("name", "The recipient's stored name, or nothing.", "Sample Name", in_subject=True)


def _otp_spec(key: Template, label: str, trigger: str, subject: str, use: str) -> TemplateSpec:
    body = (
        "{{ greeting }}\n\n"
        f"Your Techfiesta '26 {use} code is: {{{{ code }}}}\n\n"
        "It is valid for {{ validity_minutes }} minutes and can be used once. "
        "If you did not ask for it, ignore this email.\n"
    )
    return TemplateSpec(
        key=str(key),
        label=label,
        trigger=trigger,
        kind=Kind.CREDENTIAL,
        placeholders=(
            GREETING,
            NAME,
            Placeholder(
                "code",
                "The one-time code, minted when the email is sent.",
                "000000",
                required=True,
                credential=True,
                numeric=True,
            ),
            Placeholder("validity_minutes", "How long the code works, in minutes.", "10", numeric=True),
        ),
        subject=subject,
        body=body,
        providers=OTP_PROVIDERS,
    )


SETUP_BODY = (
    "{{ greeting }}\n\n"
    "A Techfiesta '26 staff account has been created for you. Set your password here:\n\n"
    "{{ setup_link }}\n\n"
    "The link works once and expires in {{ validity_hours }} hours. "
    "If you were not expecting it, ignore this email.\n"
)
APPROVED_BODY = (
    "{{ greeting }}\n\n"
    "Your Techfiesta '26 account has been approved. You can now sign in.\n\n"
    "Your Unique User ID is {{ unique_user_id }}.\n"
)
REJECTED_BODY = (
    "{{ greeting }}\n\n"
    "Your Techfiesta '26 account application was not approved.\n\n"
    "Reason: {{ reason }}\n\n"
    "You may reapply with corrected details.\n"
)
ALARM_BODY = (
    "{{ greeting }}\n\n"
    "The password of your Techfiesta '26 account was changed on {{ changed_at }}.\n\n"
    "If you did not change it, reset your password immediately and contact the organisers.\n"
)

EMAIL_CHANGED_BODY = (
    "The email address of your Techfiesta '26 account was changed on {{ changed_at }}.\n\n"
    "Messages for the account now go to the new address.\n\n"
    "If you did not make this change, contact the organisers immediately.\n"
)

REGISTRY: dict[str, TemplateSpec] = {}


def register(spec: TemplateSpec) -> TemplateSpec:
    """Add a template (each later slice registers its own, ET-1, ET-17). Keys are unique and stable."""
    if spec.key in REGISTRY:
        raise ValueError(f"Template {spec.key!r} is already registered.")
    for placeholder in spec.placeholders:  # 4.7b1 AN-12: a subject is one line
        if placeholder.multiline and placeholder.in_subject:
            raise ValueError(f"Placeholder {placeholder.name!r} cannot be both multiline and in the subject.")
    REGISTRY[spec.key] = spec
    return spec


register(
    _otp_spec(
        Template.SIGNUP_OTP,
        "Signup verification code",
        "OTP for signup, NMIMS and external (FR-TEAM-4, FR-TEAM-8a)",
        "Techfiesta '26: verify your email",
        "email verification",
    )
)
register(
    _otp_spec(
        Template.RESET_OTP,
        "Password reset code",
        "OTP for password reset (FR-TEAM-15c)",
        "Techfiesta '26: password reset code",
        "password reset",
    )
)
register(
    _otp_spec(
        Template.PROFILE_OTP,
        "Profile change confirmation code",
        "Email or SAP ID change confirmation (FR-TEAM-50)",
        "Techfiesta '26: confirm your profile change",
        "profile change confirmation",
    )
)
register(
    TemplateSpec(
        key=str(Template.STAFF_SETUP_LINK),
        label="Staff account setup link",
        trigger="Staff initial credentials (FR-RBAC-14a)",
        kind=Kind.CREDENTIAL,
        placeholders=(
            GREETING,
            NAME,
            Placeholder(
                "setup_link",
                "The one-time setup link, minted when the email is sent.",
                lambda: f"{settings.SETUP_LINK_BASE_URL}?token=example",
                required=True,
                credential=True,
                alone_on_line=True,
            ),
            Placeholder("validity_hours", "How long the link works, in hours.", "24", numeric=True),
        ),
        subject="Techfiesta '26: set up your staff account",
        body=SETUP_BODY,
        providers=LINK_PROVIDERS,
    )
)
register(
    TemplateSpec(
        key=str(Template.EXTERNAL_APPROVED),
        label="External account approved",
        trigger="External account approval (FR-TEAM-12)",
        kind=Kind.NOTICE,
        placeholders=(
            GREETING,
            NAME,
            Placeholder("unique_user_id", "The participant's Unique User ID.", "TF26-SAMPLE01", numeric=True),
        ),
        subject="Techfiesta '26: your account is approved",
        body=APPROVED_BODY,
        providers={**COMMON, "unique_user_id": lambda ctx: ctx.row.account.unique_user_id or ""},
    )
)
register(
    TemplateSpec(
        key=str(Template.EXTERNAL_REJECTED),
        label="External account rejected",
        trigger="External account rejection (FR-TEAM-13)",
        kind=Kind.NOTICE,
        placeholders=(
            GREETING,
            NAME,
            Placeholder(
                "reason", "The Admin's reason and note for the rejection.", "Sample reason.", required=True
            ),
        ),
        subject="Techfiesta '26: your account application",
        body=REJECTED_BODY,
        providers={**COMMON, "reason": lambda ctx: ctx.row.account.approval_reason},
    )
)
register(
    TemplateSpec(
        key=str(Template.PASSWORD_CHANGED),
        label="Password changed",
        trigger="Password changed confirmation (FR-TEAM-15h)",
        kind=Kind.SECURITY,
        placeholders=(
            GREETING,
            NAME,
            Placeholder(
                "changed_at",
                "When the password was changed (Asia/Kolkata).",
                "01 Jan 2027, 10:00 IST",
                required=True,
                numeric=True,
            ),
        ),
        subject="Techfiesta '26: your password was changed",
        body=ALARM_BODY,
        providers={**COMMON, "changed_at": lambda ctx: _local(ctx.row.created_at)},
    )
)


def _issuing_admin_name(ctx: RenderContext) -> str:
    from apps.accounts.models import Account

    return Account.objects.values_list("full_name", flat=True).get(pk=int(ctx.row.purpose))


def _temporary_password_statement(when: str, name: str, email: str, number: object) -> str:
    """N-7: the facts the affected Admin always gets, first, so edited text cannot bury them. The issuer can
    choose their own name, so the sign-in email and the account number identify them too."""
    return (
        "SYSTEM SECURITY STATEMENT (added by Techfiesta; it cannot be edited)\n"
        f"A temporary password was issued for your Admin account on {when}.\n"
        f"Issued by the Admin: {name}, sign-in email {email}, account number {number}.\n"
        "Your earlier password no longer works. If you did not ask for this, contact the organisers "
        "immediately: the Admin named here can now sign in as you.\n"
        "Any text below can be edited by an Admin and does not change or cancel this statement.\n"
        "END OF SYSTEM STATEMENT"
    )


def _temporary_password_fixed(ctx: RenderContext) -> str:
    from apps.accounts.models import Account

    from . import rendering

    number = int(ctx.row.purpose)
    name, email = Account.objects.values_list("full_name", "email").get(pk=number)
    return _temporary_password_statement(
        _local(ctx.row.created_at),
        rendering.safe_name(name) or "(name not shown)",
        rendering.clean_value(email),
        number,
    )


register(
    TemplateSpec(
        key=str(Template.TEMPORARY_PASSWORD_NOTICE),
        label="Temporary password issued to an Admin",
        trigger="An Admin was issued a temporary password by the other Admin (N-7; not an FR-CNT-13 row)",
        kind=Kind.SECURITY,
        placeholders=(
            GREETING,
            NAME,
            Placeholder("admin_name", "The Admin who issued it.", "Sample Admin"),
            Placeholder(
                "happened_at",
                "When it was issued (Asia/Kolkata).",
                "01 Jan 2027, 10:00 IST",
                required=True,
                numeric=True,
            ),
        ),
        subject="Techfiesta '26: security notice for your Admin account",
        body=(
            "{{ greeting }}\n\n"
            "This notice is about the temporary password issued on {{ happened_at }}. "
            "The statement above says who issued it.\n"
        ),
        providers={
            **COMMON,
            "admin_name": _issuing_admin_name,
            "happened_at": lambda ctx: _local(ctx.row.created_at),
        },
        fixed_subject_prefix="[Temporary password issued] ",
        fixed_statement=_temporary_password_fixed,
        fixed_sample=_temporary_password_statement(
            "01 Jan 2027, 10:00 IST", "Sample Admin", "sample.admin (at the college)", 1
        ),
    )
)

register(
    TemplateSpec(
        key=str(Template.EMAIL_CHANGED),
        label="Email address changed",
        trigger="Email change confirmed: notice to the previous address (OD-42; not an FR-CNT-13 row)",
        kind=Kind.SECURITY,
        # Only `changed_at`: no greeting or name (an attacker who holds the account can set the name), and no
        # part of either address, link or code.
        placeholders=(
            Placeholder(
                "changed_at",
                "When the email address was changed (Asia/Kolkata).",
                "01 Jan 2027, 10:00 IST",
                required=True,
                numeric=True,
            ),
        ),
        subject="Techfiesta '26: your email address was changed",
        body=EMAIL_CHANGED_BODY,
        providers={"changed_at": lambda ctx: _local(ctx.row.created_at)},
    )
)

# Templates whose rendering mints a credential (TB-47): they need the account row and a purpose.
CREDENTIAL_TEMPLATES = frozenset(
    {Template.SIGNUP_OTP, Template.RESET_OTP, Template.PROFILE_OTP, Template.STAFF_SETUP_LINK}
)

# Templates rendered from the live account's decision data: sent only while current (AUD-20).
DECISION_TEMPLATES = frozenset({Template.EXTERNAL_APPROVED, Template.EXTERNAL_REJECTED})

# FR-CNT-13's 18 trigger rows, in SRS order, each with the registered templates that send it (ET-19). An empty
# tuple is a trigger whose slice has not been built. FR-CNT-13 is held at Partial until every row names one.
FR_CNT_13_TRIGGERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("OTP for signup (NMIMS and external)", (str(Template.SIGNUP_OTP),)),
    ("OTP for password reset", (str(Template.RESET_OTP),)),
    ("Password changed confirmation", (str(Template.PASSWORD_CHANGED),)),
    ("Staff initial credentials", (str(Template.STAFF_SETUP_LINK),)),
    (
        "External account approval or rejection",
        (str(Template.EXTERNAL_APPROVED), str(Template.EXTERNAL_REJECTED)),
    ),
    ("Team invitation", (str(Template.TEAM_INVITED),)),
    ("Team invitation accepted or declined (to the leader)", (str(Template.TEAM_INVITATION_RESPONDED),)),
    ("Removal from a team", (str(Template.TEAM_MEMBER_REMOVED),)),
    ("Registration confirmed, with the per-event QR code", (str(Template.REGISTRATION_CONFIRMED),)),
    ("Registration voided at roster lock", (str(Template.REGISTRATION_VOIDED),)),  # 4.6d2 RL-18
    ("Registration cancelled by Admin", (str(Template.REGISTRATION_CANCELLED),)),  # 4.6d1
    (
        "Payment confirmed (registration, top-up or accommodation)",
        (
            str(Template.REGISTRATION_PAYMENT_CONFIRMED),
            str(Template.TOPUP_CONFIRMED),
            str(Template.ACCOMMODATION_PAID),
        ),
    ),
    ("Top-up confirmed, with terms", (str(Template.TOPUP_CONFIRMED),)),  # 4.11a TU-17
    # 4.13a (adoption L-5): the "Payment confirmed" row stays empty, because registration and top-up have no
    # such email yet; `accommodation_paid` exists but does not claim the shared row.
    (
        "Accommodation confirmed or rejected",
        (str(Template.ACCOMMODATION_CONFIRMED), str(Template.ACCOMMODATION_REJECTED)),
    ),
    ("Challenge assigned", (str(Template.CHALLENGE_ASSIGNED),)),  # 4.9b: registered by `challenges`
    ("Challenge completion deadline approaching", (str(Template.CHALLENGE_DEADLINE_REMINDER),)),
    ("Announcements marked for email", (str(Template.ANNOUNCEMENT),)),  # 4.7b1: registered by `content`
    ("Winner notification on finalisation", (str(Template.EVENT_WINNER),)),  # 4.6f: registered by `results`
)


# --- selecting and rendering --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Selection:
    """The text one rendering uses and the version to record for it (ET-13, ET-14)."""

    subject: str
    body: str
    version: int | None  # None: the built-in text with no valid Admin version in effect (or never rendered)


def after_template_selected() -> None:
    """Called after the version was read and chosen. A no-op; race tests replace it to pause the worker."""


def select(key: str) -> Selection:
    """One plain read of the latest version, then the text to use (ET-13) and the version to record (ET-14):
    no Admin version, or a valid Admin version, or a reset (built-in text, the reset's version), or an Admin
    version this release no longer accepts (built-in text, NULL, one warning naming the key and version)."""
    from . import rendering, template_versions

    spec = REGISTRY[key]
    latest = template_versions.latest(key)
    if latest is None:
        chosen = Selection(spec.subject, spec.body, None)
    elif latest.uses_default:
        chosen = Selection(spec.subject, spec.body, latest.version)
    elif not rendering.validate(spec, latest.subject, latest.body):
        chosen = Selection(latest.subject, latest.body, latest.version)
    else:
        logger.warning(
            "Email template %s version %s fails validation; the built-in text is used.", key, latest.version
        )
        chosen = Selection(spec.subject, spec.body, None)
    after_template_selected()
    return chosen


def render_selection(row, selection: Selection) -> Rendered:
    from . import rendering

    spec = REGISTRY[row.template]
    ctx = RenderContext(row)

    def value(name: str) -> str:
        return spec.providers[name](ctx)

    multiline = frozenset(p.name for p in spec.placeholders if p.multiline)  # 4.7b1 AN-12: the body only
    attachments = spec.attachments(ctx) if spec.attachments is not None else ()
    subject, body = spec.with_fixed_text(
        rendering.substitute(selection.subject, value),
        rendering.substitute(selection.body, value, multiline=multiline),
        spec.fixed_statement(ctx) if spec.fixed_statement is not None else "",
    )
    return Rendered(
        subject,
        body,
        selection.version,
        attachments,
    )


def render(row) -> Rendered:
    return render_selection(row, select(row.template))
