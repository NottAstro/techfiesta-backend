"""The accommodation email templates (4.7a ET-1, ET-17; FR-ACM-16, FR-ACM-17, FR-ACM-19).

Four templates, all NOTICE kind. The text is read from the application at SEND time (the email row carries
only the application's `AC-` ref as its purpose), so no body is ever stored. `wording.template_check` refuses,
in an Admin's edit too, any refund wording (FR-ACM-19 (3)); the built-in text has none, and a test renders
every template and searches it.

Each provider checks the application is still in the state the email announces (adoption L-7, the
`_decision_is_current` pattern): an email about a decision that no longer holds is marked `not-current` and
not
sent. No gender, identity key, mobile or welfare value is ever a placeholder (FR-ACM-9, ED-33).
"""

from __future__ import annotations

from apps.accounts.models import Account
from apps.notifications import rendering
from apps.notifications.service import CredentialNotCurrent
from apps.notifications.templates import (
    COMMON,
    GREETING,
    NAME,
    Kind,
    Placeholder,
    Provider,
    RenderContext,
    Template,
    TemplateSpec,
    register,
)

from . import wording
from .models import Application, Occupant
from .texts import CAMPUS_ENTRY_NOTICE, CAMPUS_FEE_NOTICE, fee_notice

BOOKING_REF = Placeholder("booking_ref", "The booking reference.", "AC-SAMPLE01", required=True)


def _application(ctx: RenderContext, *states: str) -> Application:
    application = ctx.once(
        "application",
        lambda: Application.objects.select_related("rejected_by").filter(ref=ctx.row.purpose).first(),
    )
    if application is None or (states and application.state not in states):
        raise CredentialNotCurrent  # the email no longer describes the application: not sent
    return application  # type: ignore[return-value]


def _day(value) -> str:
    return value.strftime("%d %b %Y")


def _members(application: Application) -> str:
    names = Occupant.objects.filter(application=application).select_related("account").order_by("position")
    return ", ".join(rendering.safe_name(o.account.full_name) or "A named person" for o in names)


def _fee_note(ctx: RenderContext) -> str:
    """By recipient: an external participant pays the warden in cash; a university student pays nothing."""
    kind = Account.objects.filter(pk=ctx.row.account_id).values_list("participant_type", flat=True).first()
    return fee_notice(kind)


FEE_NOTE = Placeholder(
    "fee_note", "What the recipient is told about the fee: cash to the warden, or none.", CAMPUS_FEE_NOTICE
)


_CONFIRMED_STATES = ("CONFIRMED", "COMPLETED")
CONFIRMED_BODY = (
    "{{ greeting }}\n\n"
    "Your Techfiesta accommodation booking {{ booking_ref }} is confirmed.\n\n"
    "Covered nights: {{ first_night }} to {{ last_night }} ({{ nights }} nights).\n"
    "Your stay: arrival {{ arrival_date }}, departure {{ departure_date }}.\n"
    "Group: {{ members }}.\n\n"
    "{{ fee_note }}\n\n"
    f"{CAMPUS_ENTRY_NOTICE}\n"
)
CONFIRMED_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "booking_ref": lambda ctx: _application(ctx, *_CONFIRMED_STATES).ref,
    "first_night": lambda ctx: _day(_application(ctx, *_CONFIRMED_STATES).covered_first_night),
    "last_night": lambda ctx: _day(_application(ctx, *_CONFIRMED_STATES).covered_last_night),
    "nights": lambda ctx: str(
        (
            _application(ctx, *_CONFIRMED_STATES).covered_last_night
            - _application(ctx, *_CONFIRMED_STATES).covered_first_night
        ).days
        + 1
    ),
    "arrival_date": lambda ctx: _day(_application(ctx, *_CONFIRMED_STATES).arrival_date),
    "departure_date": lambda ctx: _day(_application(ctx, *_CONFIRMED_STATES).departure_date),
    "fee_note": _fee_note,
    "members": lambda ctx: _members(_application(ctx, *_CONFIRMED_STATES)),
}

REJECTED_BODY = (
    "{{ greeting }}\n\n"
    "The organisers did not accept your accommodation application {{ booking_ref }}.\n\n"
    "Reason: {{ reason }}\n"
)
REJECTED_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "booking_ref": lambda ctx: _application(ctx, "REJECTED").ref,
    "reason": lambda ctx: _application(ctx, "REJECTED").rejection_reason or "",
}

PAID_BODY = (
    "{{ greeting }}\n\n"
    "We have received your accommodation application {{ booking_ref }}. The organisers will review it, and "
    "you will be emailed when it is decided.\n\n"
    "{{ fee_note }}\n\n"
    f"{CAMPUS_ENTRY_NOTICE}\n"
)
PAID_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "booking_ref": lambda ctx: (
        _application(ctx, "SUBMITTED", "PAID", "CONFIRMED", "COMPLETED", "REJECTED").ref
    ),
    "fee_note": _fee_note,
}

ADDED_BODY = (
    "{{ greeting }}\n\n"
    "You were added to the Techfiesta accommodation booking {{ booking_ref }}.\n\n"
    "The person who made the booking entered details for you, including an emergency contact, health "
    "information (medical and accessibility) and the city you travel from.\n\n"
    "To see your own declaration, sign in to your Techfiesta account and open your accommodation booking. "
    "You can correct it there until your stay ends.\n\n"
    "If you did not agree to be added, or to these details being entered, contact the organisers.\n"
)
ADDED_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    # no state filter: that the details were entered stays true whatever happens to the booking
    "booking_ref": lambda ctx: _application(ctx).ref,
}

CONFIRMED = register(
    TemplateSpec(
        key=str(Template.ACCOMMODATION_CONFIRMED),
        label="Accommodation confirmed",
        trigger="Accommodation confirmed, to the applicant and every occupant (FR-ACM-17)",
        kind=Kind.NOTICE,
        placeholders=(
            GREETING,
            NAME,
            BOOKING_REF,
            Placeholder("first_night", "The first covered night.", "10 Feb 2027", numeric=True),
            Placeholder("last_night", "The last covered night.", "12 Feb 2027", numeric=True),
            Placeholder("nights", "How many covered nights.", "3", numeric=True),
            Placeholder("arrival_date", "The arrival date.", "10 Feb 2027", numeric=True),
            Placeholder("departure_date", "The departure date.", "13 Feb 2027", numeric=True),
            Placeholder("members", "The names of everyone on the application.", "Sample Name, Other Name"),
            FEE_NOTE,
        ),
        subject="Techfiesta: your accommodation is confirmed",
        body=CONFIRMED_BODY,
        providers=CONFIRMED_PROVIDERS,
        extra_checks=(wording.template_check,),
    )
)
REJECTED = register(
    TemplateSpec(
        key=str(Template.ACCOMMODATION_REJECTED),
        label="Accommodation rejected",
        trigger="Accommodation rejected by an Admin, to the applicant (FR-ACM-16)",
        kind=Kind.NOTICE,
        placeholders=(
            GREETING,
            NAME,
            BOOKING_REF,
            Placeholder("reason", "The organisers' reason.", "Sample reason.", required=True),
        ),
        subject="Techfiesta: your accommodation application",
        body=REJECTED_BODY,
        providers=REJECTED_PROVIDERS,
        extra_checks=(wording.template_check,),
    )
)
PAID = register(
    TemplateSpec(
        key=str(Template.ACCOMMODATION_PAID),
        label="Accommodation application received",
        trigger="Accommodation application submitted, awaiting organiser review (applicant)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, BOOKING_REF, FEE_NOTE),
        subject="Techfiesta: accommodation application received",
        body=PAID_BODY,
        providers=PAID_PROVIDERS,
        extra_checks=(wording.template_check,),
    )
)
ADDED = register(
    TemplateSpec(
        key=str(Template.ACCOMMODATION_ADDED),
        label="Added to an accommodation booking",
        trigger="A person was named on someone else's accommodation booking (not an FR-CNT-13 row)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, BOOKING_REF),
        subject="Techfiesta: you were added to an accommodation booking",
        body=ADDED_BODY,
        providers=ADDED_PROVIDERS,
        extra_checks=(wording.template_check,),
    )
)
