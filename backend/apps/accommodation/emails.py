"""The accommodation email templates (4.7a ET-1, ET-17; FR-ACM-16, FR-ACM-17, FR-ACM-19).

Three templates, all NOTICE kind. The text is read from the application at SEND time (the email row carries
only the application's `AC-` ref as its purpose), so no body is ever stored. `wording.template_check` refuses,
in an Admin's edit too, any refund wording (FR-ACM-19 (3)); the built-in text has none, and a test renders
every template and searches it.

Each provider checks the application is still in the state the email announces (adoption L-7, the
`_decision_is_current` pattern): an email about a decision that no longer holds is marked `not-current` and
not
sent. No gender, identity key, mobile or welfare value is ever a placeholder (FR-ACM-9, ED-33).
"""

from __future__ import annotations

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


def _amount(application: Application) -> str:
    return f"Rs {application.total_paise // 100:,}"


_CONFIRMED_STATES = ("CONFIRMED", "COMPLETED")
CONFIRMED_BODY = (
    "{{ greeting }}\n\n"
    "Your Techfiesta accommodation booking {{ booking_ref }} is confirmed.\n\n"
    "Covered nights: {{ first_night }} to {{ last_night }} ({{ nights }} nights).\n"
    "Your stay: arrival {{ arrival_date }}, departure {{ departure_date }}.\n"
    "Amount paid: {{ amount }}.\n"
    "Group: {{ members }}.\n"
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
    "amount": lambda ctx: _amount(_application(ctx, *_CONFIRMED_STATES)),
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
    "Your payment for accommodation application {{ booking_ref }} has been received. The organisers will "
    "review it, and you will be emailed when it is decided.\n"
)
PAID_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "booking_ref": lambda ctx: _application(ctx, "PAID", "CONFIRMED", "COMPLETED", "REJECTED").ref,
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
            Placeholder("nights", "How many nights the charge covers.", "3", numeric=True),
            Placeholder("arrival_date", "The arrival date.", "10 Feb 2027", numeric=True),
            Placeholder("departure_date", "The departure date.", "13 Feb 2027", numeric=True),
            Placeholder("amount", "The amount paid for the whole group.", "Rs 3,000", numeric=True),
            Placeholder("members", "The names of everyone on the application.", "Sample Name, Other Name"),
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
        label="Accommodation payment received",
        trigger="Accommodation payment verified, awaiting organiser review (applicant)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, BOOKING_REF),
        subject="Techfiesta: accommodation payment received",
        body=PAID_BODY,
        providers=PAID_PROVIDERS,
        extra_checks=(wording.template_check,),
    )
)
