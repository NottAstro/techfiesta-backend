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

from apps.accommodation.texts import CAMPUS_ENTRY_NOTICE
from apps.audit.actions import AuditAction
from apps.audit.models import AuditLog
from apps.notifications import rendering
from apps.notifications.service import CredentialNotCurrent
from apps.notifications.templates import (
    COMMON,
    GREETING,
    NAME,
    Attachment,
    Kind,
    Placeholder,
    Provider,
    RenderContext,
    Template,
    TemplateSpec,
    register,
)

from . import qr
from .models import OrderLineItem, Registration, RegistrationOrder, Team, TeamMembership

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
    "Keep it private and show it at the event.\n\n"
    f"{CAMPUS_ENTRY_NOTICE}\n"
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


def _qr_attachments(ctx: RenderContext) -> tuple[Attachment, ...]:
    reg = _registration(ctx)
    if reg.qr_token is None or reg.qr_invalidated_at is not None:
        raise CredentialNotCurrent
    return (
        Attachment(
            filename=f"qr-{reg.ref}.png",
            content=qr.render_png(event_ref=reg.event.ref, token=reg.qr_token),
            mimetype="image/png",
        ),
    )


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
        attachments=_qr_attachments,
        attachment_note="QR code attached",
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

TEAM_REF = Placeholder("team_ref", "The team reference.", "TM-SAMPLE01", required=True)
SUMMARY = Placeholder(
    "summary",
    "What the Admin changed on the team.",
    "The team leader was changed by the organisers.",
    required=True,
)

_HELD_REASON_TEXT = {
    "OUTSTANDING_INVITATIONS": "Some team invitations were not accepted before the roster lock.",
    "TEAM_SIZE": "The team did not meet the required minimum size at the roster lock.",
    "ACCOUNT_NOT_ACTIVE": "A team member's account was not active at the roster lock.",
    "INELIGIBLE": "The team did not meet the event's eligibility requirements at the roster lock.",
    "ROSTER_LOCKED": "Payment settled after the roster lock time had passed.",
    "LOCK_SET_STALE": "The team had not completed confirmation before the roster lock.",
    "EVENT_CLOSED": "The event was no longer open when roster lock arrived.",
}
_DEFAULT_VOIDED_REASON = "The team did not complete confirmation before the roster lock."


def _voided(ctx: RenderContext) -> Registration:
    registration = ctx.once(
        "voided",
        lambda: (
            Registration.objects.select_related("event")
            .filter(ref=ctx.row.purpose, participant_id=ctx.row.account_id, state="VOID")
            .first()
        ),
    )
    if registration is None:
        raise CredentialNotCurrent  # no longer VOID: not sent
    return registration  # type: ignore[return-value]


def _voided_reason(ctx: RenderContext) -> str:
    reg = _voided(ctx)
    row = (
        AuditLog.objects.filter(
            correlation_id=ctx.row.correlation_id,
            action=AuditAction.REGISTRATION_VOIDED,
            target_id=reg.ref,
        )
        .order_by("created_at")
        .first()
    )
    held = (row.metadata or {}).get("held_reason") if row else None
    if isinstance(held, str) and held in _HELD_REASON_TEXT:
        return _HELD_REASON_TEXT[held]
    if reg.void_reason == "EVENT_ENDED":
        return "The event ended before the registration was confirmed."
    return _DEFAULT_VOIDED_REASON


def _team_change(ctx: RenderContext) -> tuple[Team, str, str]:
    cached = ctx.once(
        "team_change",
        lambda: _load_team_change(ctx),
    )
    if cached is None:
        raise CredentialNotCurrent
    return cached  # type: ignore[return-value]


def _load_team_change(ctx: RenderContext) -> tuple[Team, str, str] | None:
    team = Team.objects.select_related("event").filter(ref=ctx.row.purpose).first()
    if team is None:
        return None
    if not TeamMembership.objects.filter(team_id=team.pk, account_id=ctx.row.account_id).exists():
        return None
    row = (
        AuditLog.objects.filter(
            correlation_id=ctx.row.correlation_id,
            action__in=(
                AuditAction.REGISTRATION_TEAM_MEMBER_REMOVED,
                AuditAction.REGISTRATION_TEAM_LEADER_TRANSFERRED,
            ),
        )
        .order_by("-created_at")
        .first()
    )
    if row is None:
        return (team, "The organisers updated the team roster.", "Updated by the organisers.")
    if row.action == AuditAction.REGISTRATION_TEAM_LEADER_TRANSFERRED:
        summary = "The team leader was changed by the organisers."
    else:
        summary = "A team member was removed by the organisers."
    cleaned = rendering.clean_value(row.reason or "")
    if not cleaned.strip() or rendering.link_finding(cleaned):
        cleaned = "Please check your team page for details."
    return team, summary, cleaned


VOIDED_BODY = (
    "{{ greeting }}\n\n"
    "Your registration {{ registration_ref }} for {{ event_title }} is now void.\n\n"
    "Reason: {{ reason }}\n\n"
    "If you had an entry QR code for it, it no longer works. Any Base Coins previously awarded "
    "for this registration have been reversed, and no fee refund is issued.\n"
)
VOIDED_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "registration_ref": lambda ctx: _voided(ctx).ref,
    "event_title": lambda ctx: rendering.safe_name(_voided(ctx).event.title) or "your event",
    "reason": _voided_reason,
}

TEAM_CHANGED_BODY = (
    "{{ greeting }}\n\n{{ summary }}\n\nTeam: {{ team_ref }} ({{ event_title }})\nReason: {{ reason }}\n"
)
TEAM_CHANGED_PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "team_ref": lambda ctx: _team_change(ctx)[0].ref,
    "event_title": lambda ctx: rendering.safe_name(_team_change(ctx)[0].event.title) or "your event",
    "summary": lambda ctx: _team_change(ctx)[1],
    "reason": lambda ctx: _team_change(ctx)[2],
}

VOIDED = register(
    TemplateSpec(
        key=str(Template.REGISTRATION_VOIDED),
        label="Registration voided at roster lock",
        trigger="Team registration voided at roster lock or post-lock capture (FR-TEAM-44)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, REGISTRATION_REF, EVENT_TITLE, REASON),
        subject="Techfiesta: your team registration was voided",
        body=VOIDED_BODY,
        providers=VOIDED_PROVIDERS,
    )
)

TEAM_CHANGED = register(
    TemplateSpec(
        key=str(Template.TEAM_CHANGED_BY_ADMIN),
        label="Team changed by an Admin",
        trigger="Admin removed a team member or transferred team leadership (ED-09)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, TEAM_REF, EVENT_TITLE, SUMMARY, REASON),
        subject="Techfiesta: your team was updated by the organisers",
        body=TEAM_CHANGED_BODY,
        providers=TEAM_CHANGED_PROVIDERS,
    )
)

RESPONSE = Placeholder(
    "response",
    "Whether the invitee accepted or declined the invitation.",
    "accepted",
    required=True,
)


def _invited_slot(ctx: RenderContext):
    from apps.accounts.models import AccountState

    from . import teams
    from .models import TeamMembership

    slot = ctx.once(
        "invited_slot",
        lambda: (
            TeamMembership.objects.select_related("event", "team", "account")
            .filter(ref=ctx.row.purpose, account_id=ctx.row.account_id, state="INVITED")
            .first()
        ),
    )
    if (
        slot is None
        or slot.account is None
        or slot.account.state != AccountState.ACTIVE
        or teams.leader_registration(slot.team).state in teams.ENDED_ROW_STATES
    ):
        raise CredentialNotCurrent
    return slot


def _responded_slot(ctx: RenderContext):
    from apps.accounts.models import AccountState

    from . import teams
    from .models import TeamMembership

    def _load():
        slot_ref, _, expected_state = ctx.row.purpose.partition(":")
        if expected_state not in ("ACCEPTED", "DECLINED"):
            return None
        return (
            TeamMembership.objects.select_related("event", "team")
            .filter(ref=slot_ref, state=expected_state, team__leader_id=ctx.row.account_id)
            .first()
        )

    slot = ctx.once("responded_slot", _load)
    if (
        slot is None
        or ctx.row.account is None
        or ctx.row.account.state != AccountState.ACTIVE
        or teams.leader_registration(slot.team).state in teams.ENDED_ROW_STATES
    ):
        raise CredentialNotCurrent
    return slot


def _removed_slot(ctx: RenderContext):
    from apps.accounts.models import AccountState

    from .models import TeamMembership

    slot = ctx.once(
        "removed_slot",
        lambda: (
            TeamMembership.objects.select_related("event", "team")
            .filter(ref=ctx.row.purpose, account_id=ctx.row.account_id, state="REMOVED")
            .first()
        ),
    )
    if slot is None or ctx.row.account is None or ctx.row.account.state != AccountState.ACTIVE:
        raise CredentialNotCurrent
    return slot


TEAM_INVITED_BODY = (
    "{{ greeting }}\n\n"
    "You have been invited to join team {{ team_ref }} for {{ event_title }}.\n\n"
    "Sign in to the Techfiesta website to view the invitation and respond before the roster lock.\n"
)

TEAM_RESPONDED_BODY = (
    "{{ greeting }}\n\n"
    "An invited member has {{ response }} your invitation to team {{ team_ref }} for {{ event_title }}.\n"
)

TEAM_REMOVED_BODY = (
    "{{ greeting }}\n\n"
    "You have been removed from team {{ team_ref }} for {{ event_title }}.\n\n"
    "If you already held a registration on this team, it is no longer active.\n"
)

TEAM_INVITED = register(
    TemplateSpec(
        key=str(Template.TEAM_INVITED),
        label="Team invitation",
        trigger="Participant invited to a team, to an active invitee (FR-TEAM-23, FR-TEAM-26)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, TEAM_REF, EVENT_TITLE),
        subject="Techfiesta: team invitation",
        body=TEAM_INVITED_BODY,
        providers={
            **COMMON,
            "team_ref": lambda ctx: _invited_slot(ctx).team.ref,
            "event_title": lambda ctx: rendering.safe_name(_invited_slot(ctx).event.title) or "your event",
        },
    )
)

TEAM_INVITATION_RESPONDED = register(
    TemplateSpec(
        key=str(Template.TEAM_INVITATION_RESPONDED),
        label="Team invitation response",
        trigger="Team invitation accepted or declined, to the leader (FR-TEAM-29)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, TEAM_REF, EVENT_TITLE, RESPONSE),
        subject="Techfiesta: team invitation update",
        body=TEAM_RESPONDED_BODY,
        providers={
            **COMMON,
            "team_ref": lambda ctx: _responded_slot(ctx).team.ref,
            "event_title": lambda ctx: rendering.safe_name(_responded_slot(ctx).event.title) or "your event",
            "response": lambda ctx: "accepted" if _responded_slot(ctx).state == "ACCEPTED" else "declined",
        },
    )
)

TEAM_MEMBER_REMOVED = register(
    TemplateSpec(
        key=str(Template.TEAM_MEMBER_REMOVED),
        label="Removed from team",
        trigger="Participant removed from a team by its leader (FR-TEAM-37)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, TEAM_REF, EVENT_TITLE),
        subject="Techfiesta: removed from team",
        body=TEAM_REMOVED_BODY,
        providers={
            **COMMON,
            "team_ref": lambda ctx: _removed_slot(ctx).team.ref,
            "event_title": lambda ctx: rendering.safe_name(_removed_slot(ctx).event.title) or "your event",
        },
    )
)


def queue_team_invited(account, slot, *, correlation_id) -> None:
    """Outbox notice to an active bound invitee (FR-TEAM-23, FR-TEAM-26); skips held/inactive accounts."""
    from apps.accounts.models import AccountState
    from apps.notifications.service import queue_email

    if account is None or account.state != AccountState.ACTIVE:
        return
    queue_email(
        Template.TEAM_INVITED,
        account=account,
        trigger="team.invited",
        correlation_id=correlation_id,
        purpose=slot.ref,
    )


def queue_team_responded(leader_id: int, slot, *, response_state: str, correlation_id) -> None:
    """Outbox notice to the team leader when an invitee accepts or declines (FR-TEAM-29)."""
    from apps.accounts.models import Account, AccountState
    from apps.notifications.service import queue_email

    leader = Account.objects.filter(pk=leader_id, state=AccountState.ACTIVE).first()
    if leader is None:
        return
    trigger = "team.invitation_accepted" if response_state == "ACCEPTED" else "team.invitation_declined"
    queue_email(
        Template.TEAM_INVITATION_RESPONDED,
        account=leader,
        trigger=trigger,
        correlation_id=correlation_id,
        purpose=f"{slot.ref}:{response_state}",
    )


def queue_team_removed(account_id: int | None, slot, *, correlation_id) -> None:
    """Outbox notice to a bound member removed by the leader (FR-TEAM-37)."""
    from apps.accounts.models import Account, AccountState
    from apps.notifications.service import queue_email

    if account_id is None:
        return
    account = Account.objects.filter(pk=account_id, state=AccountState.ACTIVE).first()
    if account is None:
        return
    queue_email(
        Template.TEAM_MEMBER_REMOVED,
        account=account,
        trigger="team.member_removed",
        correlation_id=correlation_id,
        purpose=slot.ref,
    )
