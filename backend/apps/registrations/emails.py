"""The registration email templates (slice 4.6b, plan section 21; 4.7a ET-1, ET-17; FR-CNT-13 rows
"Registration confirmed" and "Payment confirmed" for the registration flow; FR-REG-20 email half).

Two templates, both NOTICE (4.6d1 adds a third, `registration_cancelled`, below). The text is read from the
registration or the order at SEND time (the
email row carries only the `RG-` or `OR-` ref as its purpose), so no body is stored. Each provider
checks the row is still what the email announces (the `not-current` pattern of 4.7a): an email about
a registration that is no longer CONFIRMED, or an order no longer PAID, is marked not-current and
not sent. Neither the QR token nor the payload is ever a placeholder or a body value (CF-10); the QR
image attachment arrives with the attachment hook of 4.6b2, so the text points to the registration
page, where the QR is shown to the signed-in owner. Neither template claims an FR-CNT-13 row yet
(the precedent of `accommodation_paid`): "Registration confirmed, with the per-event QR code" needs
the image, and "Payment confirmed" is shared with top-up (4.11a).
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

from .models import OrderLineItem, Registration, RegistrationOrder

REGISTRATION_REF = Placeholder(
    "registration_ref", "The registration reference.", "RG-SAMPLE01", required=True
)
EVENT_TITLE = Placeholder("event_title", "The event's title.", "Sample Event", required=True)
ORDER_REF = Placeholder("order_ref", "The order reference.", "OR-SAMPLE01", required=True)
AMOUNT = Placeholder("amount", "The amount paid.", "Rs 500", numeric=True)
EVENTS = Placeholder("events", "The titles of the events in the order.", "Sample Event, Other Event")


def _registration(ctx: RenderContext) -> Registration:
    registration = ctx.once(
        "registration",
        lambda: (
            Registration.objects.select_related("event")
            .filter(
                ref=ctx.row.purpose, participant_id=ctx.row.account_id, state__in=("CONFIRMED", "CHECKED_IN")
            )
            .first()
        ),
    )
    if registration is None:
        raise CredentialNotCurrent  # no longer a confirmed registration of this account: not sent
    return registration  # type: ignore[return-value]


def _cancelled(ctx: RenderContext) -> Registration:
    registration = ctx.once(
        "cancelled",
        lambda: (
            Registration.objects.select_related("event")
            .filter(ref=ctx.row.purpose, participant_id=ctx.row.account_id, state="CANCELLED")
            .first()
        ),
    )
    if registration is None:
        raise CredentialNotCurrent  # no longer a cancelled registration of this account: not sent
    return registration  # type: ignore[return-value]


def _order(ctx: RenderContext) -> RegistrationOrder:
    order = ctx.once(
        "order",
        lambda: RegistrationOrder.objects.filter(
            ref=ctx.row.purpose, payer_id=ctx.row.account_id, state__in=("PAID", "COMPLETED")
        ).first(),
    )
    if order is None:
        raise CredentialNotCurrent
    return order  # type: ignore[return-value]


def _rupees(paise: int) -> str:
    """Rupees and paise, two decimals (review L-2): 49,950 paise is "Rs 499.50"."""
    return f"Rs {paise // 100:,}.{paise % 100:02d}"


def _titles(order: RegistrationOrder) -> str:
    items = OrderLineItem.objects.filter(order_id=order.pk).select_related("event").order_by("position")
    return ", ".join(rendering.safe_name(item.event.title) or "An event" for item in items)


CONFIRMED_BODY = (
    "{{ greeting }}\n\n"
    "Your registration {{ registration_ref }} for {{ event_title }} is confirmed.\n\n"
    "Your entry QR code is on your registration page when you sign in to the Techfiesta website. "
    "Keep it private and show it at the event.\n"
)
CONFIRMED_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "registration_ref": lambda ctx: _registration(ctx).ref,
    "event_title": lambda ctx: rendering.safe_name(_registration(ctx).event.title) or "your event",
}

PAYMENT_BODY = (
    "{{ greeting }}\n\n"
    "Your payment of {{ amount }} for order {{ order_ref }} has been received.\n\n"
    "Events: {{ events }}.\n"
)
PAYMENT_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "order_ref": lambda ctx: _order(ctx).ref,
    "amount": lambda ctx: _rupees(_order(ctx).total_amount),
    "events": lambda ctx: _titles(_order(ctx)),
}

REASON = Placeholder(
    "reason",
    "The reason the Admin gave for the cancellation.",
    "The venue is unavailable.",
    required=True,
    numeric=True,  # a reason may show a date or a count
)


def _reason(registration: Registration) -> str:
    """The Admin's one-line reason, cleaned; a reason with a link in it is not forwarded (a staff typo
    must not put a link in a genuine email)."""
    cleaned = rendering.clean_value(registration.cancellation_reason or "")
    if not cleaned.strip() or rendering.link_finding(cleaned):
        return "Please contact the organisers for details."
    return cleaned


CANCELLED_BODY = (
    "{{ greeting }}\n\n"
    "Your registration {{ registration_ref }} for {{ event_title }} has been cancelled by the organisers.\n\n"
    "Reason: {{ reason }}\n\n"
    "If you had an entry QR code for it, it no longer works. If you were given Base Coins for this "
    "registration, they have been taken back.\n"
)
CANCELLED_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "registration_ref": lambda ctx: _cancelled(ctx).ref,
    "event_title": lambda ctx: rendering.safe_name(_cancelled(ctx).event.title) or "your event",
    "reason": lambda ctx: _reason(_cancelled(ctx)),
}

CONFIRMED = register(
    TemplateSpec(
        key=str(Template.REGISTRATION_CONFIRMED),
        label="Registration confirmed",
        trigger="Registration confirmed, to the participant (FR-REG-20)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, REGISTRATION_REF, EVENT_TITLE),
        subject="Techfiesta: your registration is confirmed",
        body=CONFIRMED_BODY,
        providers=CONFIRMED_PROVIDERS,
    )
)
PAYMENT = register(
    TemplateSpec(
        key=str(Template.REGISTRATION_PAYMENT_CONFIRMED),
        label="Registration payment received",
        trigger="Registration payment verified, to the payer (FR-CNT-13)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, ORDER_REF, AMOUNT, EVENTS),
        subject="Techfiesta: payment received",
        body=PAYMENT_BODY,
        providers=PAYMENT_PROVIDERS,
    )
)


CANCELLED = register(
    TemplateSpec(
        key=str(Template.REGISTRATION_CANCELLED),
        label="Registration cancelled by Admin",
        trigger="Registration cancelled by an Admin or by the cancellation of its event (FR-REG-35, B-5)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, REGISTRATION_REF, EVENT_TITLE, REASON),
        subject="Techfiesta: your registration was cancelled",
        body=CANCELLED_BODY,
        providers=CANCELLED_PROVIDERS,
    )
)
