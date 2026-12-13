"""The winner email (plan 4.6f RF-17; FR-CNT-13 row "Winner notification on finalisation").

One template, `event_winner` (NOTICE), queued by `notifications.service.queue_email` inside the finalisation's
own transaction (the outbox), one per recipient whose award is above 0, with the `FN-` ref as its purpose. The
text is read at SEND time from the award (no body is stored), and an email whose finalisation was reversed
since
is `not-current` and not sent. No email goes out on an unfinalisation (an Admin tells people outside the
system, RF-17). Names, e-mail addresses and SAP IDs are never a placeholder beyond the greeting's
stored name.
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

from .models import FinalisationAward

EVENT_TITLE = Placeholder("event_title", "The event's title.", "Sample Event", required=True)
POSITION = Placeholder("position", "The placing the participant achieved.", "1", numeric=True)
COINS = Placeholder("coins", "The winner reward added to the coin balance.", "30", numeric=True)


def _award(ctx: RenderContext) -> FinalisationAward:
    award = ctx.once(
        "award",
        lambda: (
            FinalisationAward.objects.select_related("event", "finalisation")
            .filter(
                finalisation__ref=ctx.row.purpose,
                finalisation__reversed_at__isnull=True,
                participant_id=ctx.row.account_id,
                share__gt=0,
            )
            .first()
        ),
    )
    if award is None:
        raise CredentialNotCurrent  # reversed since, or not this account's award: not sent
    return award  # type: ignore[return-value]


BODY = (
    "{{ greeting }}\n\n"
    "Congratulations. You placed {{ position }} in {{ event_title }}.\n\n"
    "A winner reward of {{ coins }} coins has been added to your coin balance.\n"
)
PROVIDERS: dict[str, Provider] = {
    **COMMON,
    "event_title": lambda ctx: rendering.safe_name(_award(ctx).event.title) or "your event",
    "position": lambda ctx: str(_award(ctx).position),
    "coins": lambda ctx: str(_award(ctx).share),
}

WINNER = register(
    TemplateSpec(
        key=str(Template.EVENT_WINNER),
        label="Winner notification",
        trigger="Winner notification on finalisation (FR-CNT-13)",
        kind=Kind.NOTICE,
        placeholders=(GREETING, NAME, EVENT_TITLE, POSITION, COINS),
        subject="Techfiesta: congratulations on your result",
        body=BODY,
        providers=PROVIDERS,
    )
)
